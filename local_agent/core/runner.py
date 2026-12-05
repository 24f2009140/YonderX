"""Task runner — claims and executes tasks from the server."""
import os
import logging
import subprocess
import threading

from adapters.antigravity import AntigravityAdapter

logger = logging.getLogger(__name__)

ADAPTERS = {
    'antigravity': AntigravityAdapter,
}


class TaskRunner:
    def __init__(self, client, config):
        self.client = client
        self.config = config
        self._active_tasks = {}  # task_id -> thread

    def run_task(self, task):
        task_id = task['id']

        # Prevent duplicate execution
        if task_id in self._active_tasks:
            return

        # Claim atomically
        claim = self.client.claim_task(task_id)
        if not claim:
            logger.info(f'Task {task_id} already claimed by another agent or error.')
            return

        execution_id = claim['execution_id']
        self._active_tasks[task_id] = threading.current_thread()

        try:
            self._execute(task, execution_id)
        finally:
            self._active_tasks.pop(task_id, None)

    def _execute(self, task, execution_id):
        task_id = task['id']
        agent_provider = task.get('selected_agent', {}).get('provider', '')
        location = task.get('project_location', {})
        working_dir = location.get('absolute_path', '')
        mode = task.get('execution_mode', 'plan')
        model = task.get('selected_model') or None
        effort = task.get('selected_effort') or None
        description = task.get('description', '')
        additional = task.get('additional_instructions', '')

        logger.info(f'Starting task {task_id} | provider={agent_provider} | mode={mode} | dir={working_dir}')

        # Validate directory (create safely if it's a new project inside a registered workspace root)
        if not working_dir:
            msg = 'Working directory is empty.'
            logger.error(msg)
            self.client.update_task_status(task_id, 'FAILED', execution_id=execution_id, error_message=msg)
            self.client.append_logs(task_id, execution_id, [{'stream_type': 'system', 'content': msg}])
            return

        if not os.path.isdir(working_dir):
            roots = self.config.get('workspace_roots') or []
            abs_target = os.path.abspath(working_dir)
            allowed = False
            for r in roots:
                abs_root = os.path.abspath(r)
                try:
                    if os.path.commonpath([abs_root, abs_target]) == abs_root and abs_target != abs_root:
                        allowed = True
                        break
                except ValueError:
                    continue
            if allowed:
                try:
                    os.makedirs(abs_target, exist_ok=True)
                    logger.info(f'Created new project directory inside workspace root: {abs_target}')
                except Exception as e:
                    msg = f'Failed to create project directory {abs_target}: {e}'
                    logger.error(msg)
                    self.client.update_task_status(task_id, 'FAILED', execution_id=execution_id, error_message=msg)
                    return
            else:
                msg = f'Working directory does not exist or is outside registered workspace roots: {working_dir!r}'
                logger.error(msg)
                self.client.update_task_status(task_id, 'FAILED', execution_id=execution_id, error_message=msg)
                self.client.append_logs(task_id, execution_id, [{'stream_type': 'system', 'content': msg}])
                return

        # Get adapter
        AdapterClass = ADAPTERS.get(agent_provider)
        if not AdapterClass:
            msg = f'No adapter for provider: {agent_provider}'
            logger.error(msg)
            self.client.update_task_status(task_id, 'FAILED', execution_id=execution_id, error_message=msg)
            return

        # Find executable
        agent_data = task.get('selected_agent', {})
        exe = agent_data.get('executable_path', '')
        adapter = AdapterClass(exe)

        # Validate the agent is available
        ok, err = adapter.validate()
        if not ok:
            self.client.update_task_status(task_id, 'FAILED', execution_id=execution_id, error_message=err)
            self.client.append_logs(task_id, execution_id, [{'stream_type': 'system', 'content': err}])
            return

        # Build prompt
        prompt = description
        if additional:
            prompt += f'\n\n---\nAdditional instructions: {additional}'

        # Check git branch
        git_branch = _get_git_branch(working_dir)

        self.client.update_task_status(
            task_id, 'RUNNING',
            execution_id=execution_id,
            git_branch=git_branch,
            cli_invocation=adapter.describe_invocation(prompt, mode, model, working_dir, effort=effort),
        )
        self.client.append_logs(task_id, execution_id, [
            {'stream_type': 'system', 'content': f'Task started. Directory: {working_dir}'},
            {'stream_type': 'system', 'content': f'Model: {model or "default"} | Reasoning effort: {effort or "default"}'},
            {'stream_type': 'system', 'content': f'Git branch: {git_branch or "not a git repo"}'},
        ])

        # Execute
        log_buffer = []
        exit_code = None

        def flush_logs():
            if log_buffer:
                self.client.append_logs(task_id, execution_id, list(log_buffer))
                log_buffer.clear()

        for event in adapter.execute(prompt, mode, model, working_dir, effort=effort):
            etype = event.get('type', 'stdout')
            content = event.get('content', '')

            if content:
                log_buffer.append({'stream_type': etype, 'content': content})
                if len(log_buffer) >= 20:
                    flush_logs()

            if event.get('exit_code') is not None:
                exit_code = event['exit_code']

        flush_logs()

        final_status = 'COMPLETED' if exit_code == 0 else 'FAILED'
        self.client.update_task_status(
            task_id, final_status,
            execution_id=execution_id,
            exit_code=exit_code,
        )
        logger.info(f'Task {task_id} finished with status {final_status} (exit code {exit_code})')


def _get_git_branch(working_dir):
    try:
        result = subprocess.run(
            ['git', 'rev-parse', '--abbrev-ref', 'HEAD'],
            cwd=working_dir, capture_output=True, text=True, timeout=5,
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except Exception:
        pass
    return None
