"""HTML and plain-text status/result email notifications via Gmail API."""
import html
import logging
import time
from datetime import datetime

logger = logging.getLogger(__name__)

IMPORTANT_EVENTS = {
    'TASK_WAITING_FOR_APPROVAL',
    'TASK_COMPLETED',
    'TASK_FAILED',
    'TASK_REJECTED',
}

STATUS_STYLE = {
    'TASK_RECEIVED': ('#52525b', '#f4f4f5', 'RECEIVED'),
    'TASK_QUEUED': ('#b45309', '#fef3c7', 'QUEUED'),
    'TASK_STARTED': ('#52525b', '#f4f4f5', 'RUNNING'),
    'TASK_WAITING_FOR_APPROVAL': ('#b45309', '#fef3c7', 'WAITING FOR APPROVAL'),
    'TASK_COMPLETED': ('#15803d', '#dcfce7', 'COMPLETED'),
    'TASK_FAILED': ('#b91c1c', '#fee2e2', 'FAILED'),
    'TASK_REJECTED': ('#b91c1c', '#fee2e2', 'REJECTED'),
}


def _compute_duration(started_at: str | None, completed_at: str | None) -> str:
    if not started_at or not completed_at:
        return '—'
    try:
        s = datetime.fromisoformat(started_at.replace('Z', '+00:00'))
        e = datetime.fromisoformat(completed_at.replace('Z', '+00:00'))
        secs = max(0, int((e - s).total_seconds()))
        if secs < 60:
            return f'{secs}s'
        return f'{secs // 60}m {secs % 60}s'
    except Exception:
        return '—'


def render_status_email(
    event_type: str,
    *,
    task: dict,
    execution: dict | None = None,
    summary_text: str = '',
    error_summary: str = '',
) -> tuple[str, str, str]:
    """Return (subject, plain_text_body, html_body) with all user fields HTML-escaped."""
    fg, bg, badge_label = STATUS_STYLE.get(event_type, ('#52525b', '#f4f4f5', event_type))
    title = task.get('title') or 'Untitled Task'
    task_id = task.get('task_id') or ''
    submitted_at = task.get('submitted_at') or '—'
    device = task.get('device') or '—'
    project = task.get('project') or '—'
    agent = task.get('agent') or '—'
    model = task.get('model') or 'Default'
    effort = task.get('effort') or 'Default'
    mode = task.get('execution_mode') or '—'

    started_at = (execution or {}).get('started_at') or '—'
    completed_at = (execution or {}).get('completed_at') or '—'
    duration = _compute_duration((execution or {}).get('started_at'), (execution or {}).get('completed_at'))
    exit_code = (execution or {}).get('exit_code')
    exit_str = str(exit_code) if exit_code is not None else '—'
    git_branch = (execution or {}).get('git_branch') or '—'

    subject = f'[YonderX] {badge_label}: {title}'

    plain_lines = [
        f'YonderX Task Status: {badge_label}',
        f'Title            : {title}',
        f'Task ID          : {task_id}',
        f'Submitted        : {submitted_at}',
        f'Device           : {device}',
        f'Project          : {project}',
        f'Agent            : {agent}',
        f'Model            : {model}',
        f'Reasoning Effort : {effort}',
        f'Execution Mode   : {mode}',
        f'Git Branch       : {git_branch}',
        f'Started          : {started_at}',
        f'Completed        : {completed_at}',
        f'Duration         : {duration}',
        f'Exit Code        : {exit_str}',
    ]
    if summary_text:
        plain_lines.extend(['', 'Summary:', summary_text])
    if error_summary:
        plain_lines.extend(['', 'Error:', error_summary])
    plain_body = '\n'.join(plain_lines)

    def row(label: str, val: str) -> str:
        return (
            f'<tr>'
            f'<td style="padding:6px 12px 6px 0;color:#71717a;font-size:13px;white-space:nowrap">{html.escape(label)}</td>'
            f'<td style="padding:6px 0;color:#18181b;font-size:13px;font-family:ui-monospace,Consolas,monospace;word-break:break-word">{html.escape(val)}</td>'
            f'</tr>'
        )

    extra_html = ''
    if summary_text:
        extra_html += (
            f'<div style="margin-top:16px;padding:12px;background:#f4f4f5;border-radius:4px;font-size:13px;color:#18181b;white-space:pre-wrap">'
            f'<strong>Summary</strong><br>{html.escape(summary_text)}</div>'
        )
    if error_summary:
        extra_html += (
            f'<div style="margin-top:16px;padding:12px;background:#fee2e2;border-left:3px solid #b91c1c;border-radius:4px;font-size:13px;color:#7f1d1d;white-space:pre-wrap">'
            f'<strong>Error</strong><br>{html.escape(error_summary)}</div>'
        )

    html_body = f"""<!DOCTYPE html>
<html>
<body style="margin:0;padding:16px;background:#fafafa;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#18181b">
  <div style="max-width:600px;margin:0 auto;background:#ffffff;border:1px solid #e4e4e7;border-radius:6px;padding:20px">
    <div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #e4e4e7;padding-bottom:12px;margin-bottom:16px">
      <strong style="font-size:15px;letter-spacing:-0.2px">YonderX</strong>
      <span style="display:inline-block;padding:3px 10px;border-radius:999px;font-size:11px;font-weight:700;color:{fg};background:{bg}">{html.escape(badge_label)}</span>
    </div>
    <h2 style="margin:0 0 14px;font-size:17px;font-weight:600;color:#18181b">{html.escape(title)}</h2>
    <table style="width:100%;border-collapse:collapse">
      {row('Task ID', task_id)}
      {row('Submitted', submitted_at)}
      {row('Device', device)}
      {row('Project', project)}
      {row('Agent', agent)}
      {row('Model', model)}
      {row('Reasoning Effort', effort)}
      {row('Execution Mode', mode)}
      {row('Git Branch', git_branch)}
      {row('Started', started_at)}
      {row('Completed', completed_at)}
      {row('Duration', duration)}
      {row('Exit Code', exit_str)}
    </table>
    {extra_html}
  </div>
</body>
</html>"""

    return subject, plain_body, html_body


class EmailNotifier:
    def __init__(
        self,
        gmail_client,
        allowlist,
        store,
        structured_logger,
        *,
        preference: str = 'important_only',  # 'all' or 'important_only'
        max_retries: int = 2,
    ):
        self.gmail = gmail_client
        self.allowlist = allowlist
        self.store = store
        self.logger = structured_logger
        self.preference = preference
        self.max_retries = max_retries

    def notify(
        self,
        event_type: str,
        *,
        task: dict,
        execution: dict | None = None,
        summary_text: str = '',
        error_summary: str = '',
    ) -> bool:
        """Send a status email if permitted, preferred, and not already sent. Never raises."""
        try:
            if self.preference == 'important_only' and event_type not in IMPORTANT_EVENTS:
                return False

            recipient = (task.get('requester') or '').strip().lower()
            task_id = task.get('task_id') or ''
            if not recipient or not task_id:
                return False

            required_perm = (
                'receive_execution_results'
                if event_type in ('TASK_COMPLETED', 'TASK_FAILED')
                else 'receive_notifications'
            )
            if not self.allowlist.has_permission(recipient, required_perm):
                logger.info(f'Skipping {event_type} email for {recipient}: missing {required_perm}')
                return False

            # Deduplicate per (task_id, event_type)
            if not self.store.record_notification_sent(task_id, event_type, recipient):
                return False

            subject, text_body, html_body = render_status_email(
                event_type,
                task=task,
                execution=execution,
                summary_text=summary_text,
                error_summary=error_summary,
            )

            last_err = None
            for attempt in range(self.max_retries + 1):
                try:
                    self.gmail.send_email(recipient, subject, text_body, html_body)
                    self.logger.log_event(
                        f'NOTIFICATION_SENT_{event_type}',
                        task_id=task_id,
                        requester=recipient,
                        status=event_type,
                    )
                    return True
                except Exception as e:
                    last_err = e
                    if attempt < self.max_retries:
                        time.sleep(min(2 ** attempt, 4))

            self.logger.log_event(
                'NOTIFICATION_FAILED',
                task_id=task_id,
                requester=recipient,
                status=event_type,
                error=str(last_err),
            )
            return False
        except Exception as e:
            logger.error(f'Unexpected notification error for {event_type}: {e}')
            return False
