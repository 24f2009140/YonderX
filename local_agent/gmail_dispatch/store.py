"""Local SQLite queue, execution history, and notification deduplication store."""
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS email_tasks (
    task_id TEXT PRIMARY KEY,
    gmail_message_id TEXT UNIQUE NOT NULL,
    submitted_at TEXT NOT NULL,
    requester TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    prompt_with_policy TEXT NOT NULL,
    device TEXT NOT NULL,
    project TEXT NOT NULL,
    project_path TEXT NOT NULL,
    agent TEXT NOT NULL,
    executable_path TEXT,
    model TEXT,
    effort TEXT,
    execution_mode TEXT NOT NULL,
    priority TEXT NOT NULL DEFAULT 'normal',
    status TEXT NOT NULL DEFAULT 'PENDING',
    validation_result TEXT NOT NULL DEFAULT 'valid',
    attempt_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    error_details TEXT
);

CREATE TABLE IF NOT EXISTS email_task_executions (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES email_tasks(task_id),
    agent_provider TEXT NOT NULL,
    model TEXT,
    effort TEXT,
    execution_mode TEXT NOT NULL,
    working_directory TEXT NOT NULL,
    git_branch TEXT,
    cli_invocation TEXT,
    status TEXT NOT NULL DEFAULT 'CLAIMED',
    started_at TEXT,
    completed_at TEXT,
    exit_code INTEGER,
    error_message TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS email_execution_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    execution_id TEXT NOT NULL REFERENCES email_task_executions(id),
    stream_type TEXT NOT NULL,
    content TEXT NOT NULL,
    timestamp TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS email_notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    recipient TEXT NOT NULL,
    subject TEXT,
    text_body TEXT,
    html_body TEXT,
    status TEXT NOT NULL DEFAULT 'PENDING',
    attempt_count INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    sent_at TEXT,
    UNIQUE(task_id, event_type)
);
"""


class LocalTaskStore:
    def __init__(self, db_path: str):
        self.db_path = os.path.abspath(db_path)
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys = ON')
        conn.execute('PRAGMA journal_mode = WAL')
        return conn

    def _init_db(self):
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(SCHEMA_SQL)
                # Ensure new notification columns exist if upgrading an older DB
                cols = {r['name'] for r in conn.execute('PRAGMA table_info(email_notifications)').fetchall()}
                for col_name, col_def in [
                    ('subject', 'TEXT'),
                    ('text_body', 'TEXT'),
                    ('html_body', 'TEXT'),
                    ('status', "TEXT NOT NULL DEFAULT 'PENDING'"),
                    ('attempt_count', 'INTEGER NOT NULL DEFAULT 0'),
                    ('last_error', 'TEXT'),
                    ('created_at', "TEXT NOT NULL DEFAULT ''"),
                    ('updated_at', "TEXT NOT NULL DEFAULT ''"),
                ]:
                    if col_name not in cols:
                        conn.execute(f'ALTER TABLE email_notifications ADD COLUMN {col_name} {col_def}')
            finally:
                conn.close()

    def is_duplicate(self, task_id: str, gmail_message_id: str) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    'SELECT 1 FROM email_tasks WHERE task_id = ? OR gmail_message_id = ? LIMIT 1',
                    (task_id, gmail_message_id),
                ).fetchone()
                return row is not None
            finally:
                conn.close()

    def enqueue_task(
        self,
        gmail_message_id: str,
        submitted_at: str,
        requester: str,
        validated,
        *,
        initial_status: str = 'PENDING',
    ) -> dict:
        """Persist a validated task in SQLite atomically. Raises sqlite3.IntegrityError on duplicate."""
        now = _utcnow()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute('BEGIN IMMEDIATE')
                conn.execute(
                    """
                    INSERT INTO email_tasks (
                        task_id, gmail_message_id, submitted_at, requester,
                        title, description, prompt_with_policy,
                        device, project, project_path, agent, executable_path,
                        model, effort, execution_mode, priority,
                        status, validation_result, attempt_count, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'valid', 0, ?, ?)
                    """,
                    (
                        validated.task_id, gmail_message_id, submitted_at, requester,
                        validated.title, validated.description, validated.prompt_with_policy,
                        validated.device_name, validated.project_name, validated.project_path,
                        validated.agent_provider, validated.executable_path,
                        validated.model, validated.effort, validated.execution_mode, validated.priority,
                        initial_status, now, now,
                    ),
                )
                conn.execute('COMMIT')
            except Exception:
                conn.execute('ROLLBACK')
                conn.close()
                raise
            row = conn.execute('SELECT * FROM email_tasks WHERE task_id = ?', (validated.task_id,)).fetchone()
            conn.close()
            return dict(row)

    def get_pending_tasks(self) -> list[dict]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM email_tasks WHERE status = 'PENDING' ORDER BY created_at ASC"
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def list_queued_tasks(self) -> list[dict]:
        """Return tasks in QUEUED or PENDING state ordered by submission/creation time."""
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM email_tasks WHERE status IN ('QUEUED', 'PENDING') ORDER BY created_at ASC"
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def promote_queued_to_pending(self) -> int:
        """Promote QUEUED tasks to PENDING when execution is enabled. Returns count promoted."""
        now = _utcnow()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute('BEGIN IMMEDIATE')
                cur = conn.execute(
                    "UPDATE email_tasks SET status = 'PENDING', updated_at = ? WHERE status = 'QUEUED'",
                    (now,),
                )
                count = cur.rowcount
                conn.execute('COMMIT')
                return count
            except Exception:
                conn.execute('ROLLBACK')
                raise
            finally:
                conn.close()

    def get_task(self, task_id: str) -> dict | None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute('SELECT * FROM email_tasks WHERE task_id = ?', (task_id,)).fetchone()
                return dict(row) if row else None
            finally:
                conn.close()

    def get_execution(self, execution_id: str) -> dict | None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute('SELECT * FROM email_task_executions WHERE id = ?', (execution_id,)).fetchone()
                return dict(row) if row else None
            finally:
                conn.close()

    def get_execution_logs(self, execution_id: str) -> list[dict]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    'SELECT stream_type, content, timestamp FROM email_execution_logs WHERE execution_id = ? ORDER BY id ASC',
                    (execution_id,),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def claim_task(self, task_id: str) -> dict | None:
        """Atomically claim a PENDING task and create an execution attempt."""
        now = _utcnow()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute('BEGIN IMMEDIATE')
                task = conn.execute('SELECT * FROM email_tasks WHERE task_id = ?', (task_id,)).fetchone()
                if not task or task['status'] != 'PENDING':
                    conn.execute('ROLLBACK')
                    return None
                conn.execute(
                    "UPDATE email_tasks SET status = 'CLAIMED', attempt_count = attempt_count + 1, updated_at = ? WHERE task_id = ?",
                    (now, task_id),
                )
                exec_id = str(uuid.uuid4())
                conn.execute(
                    """
                    INSERT INTO email_task_executions (
                        id, task_id, agent_provider, model, effort, execution_mode,
                        working_directory, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'CLAIMED', ?)
                    """,
                    (
                        exec_id, task_id, task['agent'], task['model'],
                        task['effort'], task['execution_mode'], task['project_path'], now,
                    ),
                )
                conn.execute('COMMIT')
                return {'execution_id': exec_id, 'task': dict(task)}
            except Exception:
                conn.execute('ROLLBACK')
                raise
            finally:
                conn.close()

    def update_task_status(self, task_id: str, status: str, execution_id: str = None, **kwargs):
        now = _utcnow()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute('BEGIN IMMEDIATE')
                completed_at = now if status in ('COMPLETED', 'FAILED', 'CANCELLED') else None
                err = kwargs.get('error_message')
                conn.execute(
                    """
                    UPDATE email_tasks
                    SET status = ?, updated_at = ?,
                        completed_at = COALESCE(?, completed_at),
                        error_details = COALESCE(?, error_details)
                    WHERE task_id = ?
                    """,
                    (status, now, completed_at, err, task_id),
                )
                if execution_id:
                    started_at = now if status == 'RUNNING' else None
                    conn.execute(
                        """
                        UPDATE email_task_executions
                        SET status = ?,
                            started_at = COALESCE(started_at, ?),
                            completed_at = COALESCE(?, completed_at),
                            exit_code = COALESCE(?, exit_code),
                            error_message = COALESCE(?, error_message),
                            git_branch = COALESCE(?, git_branch),
                            cli_invocation = COALESCE(?, cli_invocation)
                        WHERE id = ?
                        """,
                        (
                            status, started_at, completed_at,
                            kwargs.get('exit_code'), kwargs.get('error_message'),
                            kwargs.get('git_branch'), kwargs.get('cli_invocation'),
                            execution_id,
                        ),
                    )
                conn.execute('COMMIT')
            except Exception:
                conn.execute('ROLLBACK')
                raise
            finally:
                conn.close()

    def append_logs(self, task_id: str, execution_id: str, entries: list[dict]):
        if not entries or not execution_id:
            return
        now = _utcnow()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute('BEGIN IMMEDIATE')
                conn.executemany(
                    'INSERT INTO email_execution_logs (execution_id, stream_type, content, timestamp) VALUES (?, ?, ?, ?)',
                    [(execution_id, e.get('stream_type', 'stdout'), e.get('content', ''), now) for e in entries],
                )
                conn.execute('COMMIT')
            except Exception:
                conn.execute('ROLLBACK')
                raise
            finally:
                conn.close()

    def recover_on_startup(self, *, execution_enabled: bool) -> dict:
        """
        Transactionally recover interrupted tasks on startup:
        - CLAIMED where execution demonstrably never started (started_at IS NULL):
          mark attempt CANCELLED and reset task to PENDING (if execution_enabled) or QUEUED.
        - RUNNING (ambiguous interruption):
          NEVER auto-re-execute; mark task and active execution as REVIEW for manual inspection.
        """
        now = _utcnow()
        reset_status = 'PENDING' if execution_enabled else 'QUEUED'
        recovered_claimed = []
        flagged_review = []

        with self._lock:
            conn = self._connect()
            try:
                conn.execute('BEGIN IMMEDIATE')

                # 1. Recover abandoned CLAIMED tasks whose execution never started
                claimed_rows = conn.execute(
                    "SELECT task_id FROM email_tasks WHERE status = 'CLAIMED'"
                ).fetchall()
                for crow in claimed_rows:
                    tid = crow['task_id']
                    running_exec = conn.execute(
                        "SELECT 1 FROM email_task_executions WHERE task_id = ? AND started_at IS NOT NULL AND status = 'RUNNING' LIMIT 1",
                        (tid,),
                    ).fetchone()
                    if running_exec:
                        # Ambiguous: an execution actually started
                        conn.execute(
                            "UPDATE email_tasks SET status = 'REVIEW', updated_at = ?, error_details = ? WHERE task_id = ?",
                            (now, 'Interrupted while execution was RUNNING; requires manual review.', tid),
                        )
                        conn.execute(
                            "UPDATE email_task_executions SET status = 'REVIEW', completed_at = ?, error_message = ? WHERE task_id = ? AND status = 'RUNNING'",
                            (now, 'Interrupted while RUNNING; requires manual review.', tid),
                        )
                        flagged_review.append(tid)
                    else:
                        conn.execute(
                            "UPDATE email_task_executions SET status = 'CANCELLED', completed_at = ?, error_message = ? WHERE task_id = ? AND status = 'CLAIMED' AND started_at IS NULL",
                            (now, 'Recovered abandoned CLAIMED attempt before execution started.', tid),
                        )
                        conn.execute(
                            'UPDATE email_tasks SET status = ?, updated_at = ? WHERE task_id = ?',
                            (reset_status, now, tid),
                        )
                        recovered_claimed.append(tid)

                # 2. Flag interrupted RUNNING tasks for manual review (never auto-re-execute)
                running_rows = conn.execute(
                    "SELECT task_id FROM email_tasks WHERE status = 'RUNNING'"
                ).fetchall()
                for rrow in running_rows:
                    tid = rrow['task_id']
                    conn.execute(
                        "UPDATE email_tasks SET status = 'REVIEW', updated_at = ?, error_details = ? WHERE task_id = ?",
                        (now, 'Interrupted while RUNNING; requires manual review.', tid),
                    )
                    conn.execute(
                        "UPDATE email_task_executions SET status = 'REVIEW', completed_at = ?, error_message = ? WHERE task_id = ? AND status = 'RUNNING'",
                        (now, 'Interrupted while RUNNING; requires manual review.', tid),
                    )
                    flagged_review.append(tid)

                conn.execute('COMMIT')
                return {'recovered_claimed': recovered_claimed, 'flagged_review': flagged_review}
            except Exception:
                conn.execute('ROLLBACK')
                raise
            finally:
                conn.close()

    def create_or_get_notification(
        self,
        task_id: str,
        event_type: str,
        recipient: str,
        subject: str,
        text_body: str,
        html_body: str,
        *,
        max_attempts: int = 5,
    ) -> tuple[dict, bool]:
        """
        Persist notification in PENDING state before sending.
        Returns (row, should_send). Never marks SENT until Gmail API confirms delivery.
        """
        now = _utcnow()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute('BEGIN IMMEDIATE')
                existing = conn.execute(
                    'SELECT * FROM email_notifications WHERE task_id = ? AND event_type = ?',
                    (task_id, event_type),
                ).fetchone()
                if existing:
                    row = dict(existing)
                    should_send = (
                        row['status'] in ('PENDING', 'FAILED')
                        and int(row['attempt_count']) < max_attempts
                    )
                    conn.execute('COMMIT')
                    return row, should_send

                cur = conn.execute(
                    """
                    INSERT INTO email_notifications (
                        task_id, event_type, recipient, subject, text_body, html_body,
                        status, attempt_count, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'PENDING', 0, ?, ?)
                    """,
                    (task_id, event_type, recipient, subject, text_body, html_body, now, now),
                )
                row = dict(conn.execute('SELECT * FROM email_notifications WHERE id = ?', (cur.lastrowid,)).fetchone())
                conn.execute('COMMIT')
                return row, True
            except Exception:
                conn.execute('ROLLBACK')
                raise
            finally:
                conn.close()

    def mark_notification_sent(self, notif_id: int):
        now = _utcnow()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    UPDATE email_notifications
                    SET status = 'SENT', attempt_count = attempt_count + 1,
                        sent_at = ?, updated_at = ?, last_error = NULL
                    WHERE id = ?
                    """,
                    (now, now, notif_id),
                )
            finally:
                conn.close()

    def mark_notification_failed(self, notif_id: int, error: str):
        now = _utcnow()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    UPDATE email_notifications
                    SET status = 'FAILED', attempt_count = attempt_count + 1,
                        last_error = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (str(error), now, notif_id),
                )
            finally:
                conn.close()

    def get_retryable_notifications(self, max_attempts: int = 5) -> list[dict]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM email_notifications WHERE status IN ('PENDING', 'FAILED') AND attempt_count < ? ORDER BY id ASC",
                    (max_attempts,),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def get_notification(self, task_id: str, event_type: str) -> dict | None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    'SELECT * FROM email_notifications WHERE task_id = ? AND event_type = ?',
                    (task_id, event_type),
                ).fetchone()
                return dict(row) if row else None
            finally:
                conn.close()


class LocalTaskClient:
    """Adapter exposing ServerClient's TaskRunner interface backed by LocalTaskStore + status callbacks."""

    def __init__(self, store: LocalTaskStore, on_status_change=None, execution_logger=None):
        self.store = store
        self.on_status_change = on_status_change
        self.execution_logger = execution_logger

    def to_runner_task(self, row: dict) -> dict:
        return {
            'id': row['task_id'],
            'description': row['prompt_with_policy'],
            'additional_instructions': '',
            'execution_mode': row['execution_mode'],
            'selected_model': row['model'],
            'selected_effort': row['effort'],
            'project_location': {'absolute_path': row['project_path']},
            'selected_agent': {
                'provider': row['agent'],
                'executable_path': row.get('executable_path') or '',
            },
        }

    def claim_task(self, task_id: str):
        return self.store.claim_task(task_id)

    def update_task_status(self, task_id: str, status: str, execution_id: str = None, **kwargs):
        self.store.update_task_status(task_id, status, execution_id=execution_id, **kwargs)
        if status in ('COMPLETED', 'FAILED', 'CANCELLED') and self.execution_logger and execution_id:
            task = self.store.get_task(task_id)
            execution = self.store.get_execution(execution_id)
            logs = self.store.get_execution_logs(execution_id)
            self.execution_logger.write_execution_log(task, execution, logs)
        if self.on_status_change:
            self.on_status_change(task_id, status, execution_id, kwargs)
        return True

    def append_logs(self, task_id: str, execution_id: str, entries: list[dict]):
        self.store.append_logs(task_id, execution_id, entries)
        return True
