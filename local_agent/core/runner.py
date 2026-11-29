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
        description = task.get('description', '')
        additional = task.get('additional_instructions', '')

        logger.info(f'Starting task {task_id} | provider={agent_provider} | mode={mode} | dir={working_dir}')

        # Validate directory
        if not working_dir or not os.path.isdir(working_dir):
            msg = f'Working directory does not exist or is inaccessible: {working_dir!r}'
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
            cli_invocation=adapter.describe_invocation(prompt, mode, model, working_dir),
        )
        self.client.append_logs(task_id, execution_id, [
            {'stream_type': 'system', 'content': f'Task started. Directory: {working_dir}'},
            {'stream_type': 'system', 'content': f'Git branch: {git_branch or "not a git repo"}'},
        ])

        # Execute
        log_buffer = []
        exit_code = None

        def flush_logs():
            if log_buffer:
                self.client.append_logs(task_id, execution_id, list(log_buffer))
                log_buffer.clear()

        for event in adapter.execute(prompt, mode, model, working_dir):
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
