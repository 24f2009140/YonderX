"""Structured JSONL event, execution, and rejection logging with rotation and secret redaction."""
import json
import os
import re
import threading
from datetime import datetime, timezone

MAX_LOG_BYTES = 5 * 1024 * 1024  # 5 MB per file rotation threshold
MAX_ROTATED_FILES = 5

_SECRET_PATTERN = re.compile(
    r'(refresh_token|access_token|client_secret|hmac_secret|password|Bearer\s+[A-Za-z0-9._-]+)',
    re.IGNORECASE,
)


def _redact(text: str) -> str:
    if not text:
        return ''
    return _SECRET_PATTERN.sub('[REDACTED]', str(text))


def _rotate_if_needed(path: str, max_bytes: int = MAX_LOG_BYTES):
    if not os.path.exists(path):
        return
    if os.path.getsize(path) < max_bytes:
        return
    for i in range(MAX_ROTATED_FILES - 1, 0, -1):
        src = f'{path}.{i}'
        dst = f'{path}.{i + 1}'
        if os.path.exists(src):
            os.replace(src, dst)
    os.replace(path, f'{path}.1')


class StructuredLogger:
    def __init__(self, data_dir: str):
        self.data_dir = os.path.abspath(data_dir)
        self.events_dir = os.path.join(self.data_dir, 'logs', 'events')
        self.executions_dir = os.path.join(self.data_dir, 'logs', 'executions')
        self.rejected_dir = os.path.join(self.data_dir, 'logs', 'rejected')
        os.makedirs(self.events_dir, exist_ok=True)
        os.makedirs(self.executions_dir, exist_ok=True)
        os.makedirs(self.rejected_dir, exist_ok=True)
        self._lock = threading.Lock()

    def log_event(
        self,
        event_type: str,
        *,
        task_id: str = None,
        gmail_message_id: str = None,
        requester: str = None,
        device: str = None,
        project: str = None,
        status: str = None,
        error: str = None,
        extra: dict = None,
    ):
        now = datetime.now(timezone.utc)
        day_file = os.path.join(self.events_dir, f"{now.strftime('%Y-%m-%d')}.jsonl")
        record = {
            'timestamp': now.isoformat(),
            'event_type': event_type,
            'task_id': task_id,
            'gmail_message_id': gmail_message_id,
            'requester': requester,
            'device': device,
            'project': project,
            'status': status,
            'error': _redact(error) if error else None,
        }
        if extra:
            record['extra'] = extra
        self._append_jsonl(day_file, record)

    def log_rejected(
        self,
        *,
        reason: str,
        gmail_message_id: str = None,
        task_id: str = None,
        requester: str = None,
        subject: str = None,
    ):
        now = datetime.now(timezone.utc)
        rej_file = os.path.join(self.rejected_dir, 'rejected-requests.jsonl')
        record = {
            'timestamp': now.isoformat(),
            'event_type': 'TASK_REJECTED',
            'task_id': task_id,
            'gmail_message_id': gmail_message_id,
            'requester': requester,
            'subject': _redact(subject) if subject else None,
            'reason': _redact(reason),
        }
        self._append_jsonl(rej_file, record)

    def write_execution_log(self, task: dict | None, execution: dict | None, logs: list[dict]):
        if not task or not execution:
            return
        task_id = task['task_id']
        log_file = os.path.join(self.executions_dir, f'{task_id}.log')
        lines = [
            f"Task ID          : {task_id}",
            f"Execution ID     : {execution['id']}",
            f"Title            : {task.get('title')}",
            f"Agent            : {execution.get('agent_provider')}",
            f"Model            : {execution.get('model') or 'default'}",
            f"Reasoning Effort : {execution.get('effort') or 'default'}",
            f"Execution Mode   : {execution.get('execution_mode')}",
            f"Started At       : {execution.get('started_at') or '—'}",
            f"Completed At     : {execution.get('completed_at') or '—'}",
            f"Exit Code        : {execution.get('exit_code')}",
            f"Status           : {execution.get('status')}",
            "-" * 60,
        ]
        for entry in logs:
            lines.append(f"[{entry.get('timestamp', '')}] [{entry.get('stream_type', 'stdout')}] {_redact(entry.get('content', ''))}")
        lines.append("=" * 60 + "\n")

        with self._lock:
            _rotate_if_needed(log_file)
            with open(log_file, 'a', encoding='utf-8') as f:
                f.write('\n'.join(lines))

    def _append_jsonl(self, path: str, record: dict):
        line = json.dumps(record, ensure_ascii=False)
        with self._lock:
            _rotate_if_needed(path)
            with open(path, 'a', encoding='utf-8') as f:
                f.write(line + '\n')
