"""Gmail polling listener that authenticates, validates, persists, and executes email tasks."""
import logging
import threading
import time

from gmail_dispatch.allowlist import AllowlistError
from gmail_dispatch.gmail_client import LABEL_PROCESSED, LABEL_REJECTED, GmailAuthError
from gmail_dispatch.protocol import ProtocolError, parse_and_verify_email
from gmail_dispatch.store import LocalTaskClient
from gmail_dispatch.validator import ValidationError, validate_task_locally

logger = logging.getLogger(__name__)


class GmailTaskListener:
    def __init__(
        self,
        *,
        gmail_client,
        store,
        allowlist,
        notifier,
        structured_logger,
        task_runner,
        hmac_secret: str,
        local_device_name: str,
        registered_projects: dict[str, str],
        workspace_roots: list[str],
        get_registered_agents,
        poll_interval: int = 30,
        expiration_seconds: int = 86400,
        execution_enabled: bool = False,
    ):
        self.gmail = gmail_client
        self.store = store
        self.allowlist = allowlist
        self.notifier = notifier
        self.slogger = structured_logger
        self.runner = task_runner
        self.hmac_secret = hmac_secret
        self.local_device_name = local_device_name
        self.registered_projects = registered_projects
        self.workspace_roots = workspace_roots
        self.get_registered_agents = get_registered_agents
        self.poll_interval = max(5, int(poll_interval))
        self.expiration_seconds = int(expiration_seconds)
        # Captured at startup: requires Local Agent restart to change
        self.execution_enabled = bool(execution_enabled)

        self.local_client = LocalTaskClient(
            self.store,
            on_status_change=self._on_task_status_change,
            execution_logger=self.slogger,
        )
        self._exec_lock = threading.Lock()
        self._dispatched_ids: set[str] = set()

    def _on_task_status_change(self, task_id: str, status: str, execution_id: str | None, kwargs: dict):
        task = self.store.get_task(task_id)
        if not task:
            return
        execution = self.store.get_execution(execution_id) if execution_id else None
        self.slogger.log_event(
            f'TASK_{status}',
            task_id=task_id,
            gmail_message_id=task.get('gmail_message_id'),
            requester=task.get('requester'),
            device=task.get('device'),
            project=task.get('project'),
            status=status,
            error=kwargs.get('error_message'),
        )
        if status == 'RUNNING':
            self.notifier.notify('TASK_STARTED', task=task, execution=execution)
        elif status == 'COMPLETED':
            logs = self.store.get_execution_logs(execution_id) if execution_id else []
            stdout_lines = [l['content'] for l in logs if l.get('stream_type') == 'stdout' and l.get('content')]
            summary = '\n'.join(stdout_lines[-10:])[:1500] if stdout_lines else 'Execution exited with code 0.'
            self.notifier.notify('TASK_COMPLETED', task=task, execution=execution, summary_text=summary)
        elif status == 'FAILED':
            err = kwargs.get('error_message') or (execution or {}).get('error_message') or 'Execution failed.'
            self.notifier.notify('TASK_FAILED', task=task, execution=execution, error_summary=err)

    def process_message(self, msg: dict):
        msg_id = msg['id']
        subject = msg.get('subject', '')
        body = msg.get('body', '')

        # Fast deduplication by Gmail message ID
        if self.store.is_duplicate('', msg_id):
            logger.debug(f'Skipping already-stored Gmail message {msg_id}')
            return

        parsed = None
        try:
            parsed = parse_and_verify_email(
                subject,
                body,
                self.hmac_secret,
                max_age_seconds=self.expiration_seconds,
            )
            if self.store.is_duplicate(parsed.task_id, msg_id):
                logger.info(f'Duplicate task_id={parsed.task_id} or msg_id={msg_id}; labelling processed')
                self.gmail.apply_label(msg_id, LABEL_PROCESSED)
                return

            self.allowlist.check_permission(parsed.requester, 'submit_tasks')

            validated = validate_task_locally(
                parsed,
                local_device_name=self.local_device_name,
                registered_projects=self.registered_projects,
                workspace_roots=self.workspace_roots,
                registered_agents=self.get_registered_agents(),
            )
        except (ProtocolError, AllowlistError, ValidationError) as err:
            reason = str(err)
            task_id = parsed.task_id if parsed else None
            requester = parsed.requester if parsed else None
            self.slogger.log_rejected(
                reason=reason,
                gmail_message_id=msg_id,
                task_id=task_id,
                requester=requester,
                subject=subject,
            )
            if parsed and requester:
                self.notifier.notify(
                    'TASK_REJECTED',
                    task={
                        'task_id': parsed.task_id,
                        'title': parsed.task.get('title', 'Rejected Task'),
                        'submitted_at': parsed.submitted_at.isoformat(),
                        'requester': requester,
                        'device': parsed.task.get('device', '—'),
                        'project': parsed.task.get('project', '—'),
                        'agent': parsed.task.get('agent', '—'),
                        'model': parsed.task.get('model'),
                        'effort': parsed.task.get('effort'),
                        'execution_mode': parsed.task.get('mode', '—'),
                    },
                    error_summary=reason,
                )
            try:
                self.gmail.apply_label(msg_id, LABEL_REJECTED)
            except Exception as le:
                logger.warning(f'Failed to label rejected message {msg_id}: {le}')
            return

        # Persist to SQLite BEFORE labelling processed!
        initial_status = 'PENDING' if self.execution_enabled else 'QUEUED'
        try:
            task_row = self.store.enqueue_task(
                msg_id,
                parsed.submitted_at.isoformat(),
                parsed.requester,
                validated,
                initial_status=initial_status,
            )
        except Exception as db_err:
            # Leave Gmail message unlabelled so it remains eligible for retry!
            logger.error(f'SQLite persistence failed for {parsed.task_id} (leaving pending for retry): {db_err}')
            self.slogger.log_event(
                'PERSISTENCE_FAILED',
                task_id=parsed.task_id,
                gmail_message_id=msg_id,
                requester=parsed.requester,
                error=str(db_err),
            )
            return

        event_name = 'TASK_RECEIVED' if self.execution_enabled else 'TASK_QUEUED'
        self.slogger.log_event(
            event_name,
            task_id=task_row['task_id'],
            gmail_message_id=msg_id,
            requester=task_row['requester'],
            device=task_row['device'],
            project=task_row['project'],
            status=initial_status,
        )

        # Now safe to mark Gmail message as processed
        try:
            self.gmail.apply_label(msg_id, LABEL_PROCESSED)
        except Exception as le:
            logger.warning(f'Persisted {task_row["task_id"]} but failed to label Gmail message {msg_id}: {le}')

        self.notifier.notify(event_name, task=task_row)

    def poll_once(self) -> int:
        """Fetch and process any pending YonderX task messages. Returns count of messages inspected."""
        messages = self.gmail.fetch_pending_task_messages()
        for msg in messages:
            self.process_message(msg)
        return len(messages)

    def dispatch_pending_tasks(self):
        """Run PENDING tasks from SQLite via TaskRunner ONLY if execution_enabled is True."""
        if not self.execution_enabled:
            return
        self.store.promote_queued_to_pending()
        for row in self.store.get_pending_tasks():
            tid = row['task_id']
            with self._exec_lock:
                if tid in self._dispatched_ids:
                    continue
                self._dispatched_ids.add(tid)
            runner_task = self.local_client.to_runner_task(row)
            threading.Thread(
                target=self._run_with_local_client,
                args=(runner_task,),
                daemon=True,
            ).start()

    def _run_with_local_client(self, runner_task: dict):
        # Reuse existing TaskRunner with LocalTaskClient
        from core.runner import TaskRunner
        runner = TaskRunner(self.local_client, self.runner.config)
        runner.run_task(runner_task)

    def run_loop(self, stop_event: threading.Event):
        """Main polling loop integrated with Local Agent stop_event, with bounded backoff."""
        mode_str = 'EXECUTION ENABLED' if self.execution_enabled else 'QUEUE-ONLY (execution disabled)'
        logger.info(f'Gmail Task Listener started ({mode_str}, poll interval: {self.poll_interval}s).')
        # Recover any PENDING/QUEUED tasks persisted before a restart (only executes if execution_enabled=True)
        self.dispatch_pending_tasks()

        backoff = 0
        while not stop_event.is_set():
            try:
                self.poll_once()
                self.dispatch_pending_tasks()
                backoff = 0
                stop_event.wait(self.poll_interval)
            except GmailAuthError as e:
                logger.error(f'Gmail authentication error: {e}')
                self.slogger.log_event('GMAIL_AUTH_ERROR', error=str(e))
                backoff = min(max(backoff * 2, 30), 300)
                stop_event.wait(backoff)
            except Exception as e:
                logger.warning(f'Gmail poll error (retrying with backoff): {e}')
                self.slogger.log_event('GMAIL_POLL_ERROR', error=str(e))
                backoff = min(max(backoff * 2, 10), 120)
                stop_event.wait(backoff)
        logger.info('Gmail Task Listener stopped.')
