"""Gmail API OAuth 2.0 client for polling YonderX task emails, labelling, and sending status emails."""
import base64
import logging
import os
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

logger = logging.getLogger(__name__)

GMAIL_SCOPES = [
    'https://www.googleapis.com/auth/gmail.modify',
    'https://www.googleapis.com/auth/gmail.send',
]

LABEL_PENDING = 'YONDERX_PENDING'
LABEL_PROCESSED = 'YONDERX_PROCESSED'
LABEL_REJECTED = 'YONDERX_REJECTED'


class GmailAuthError(RuntimeError):
    """Raised when OAuth credentials are missing, expired, or invalid."""


class GmailClient:
    def __init__(self, credentials_path: str, token_path: str):
        self.credentials_path = os.path.abspath(credentials_path)
        self.token_path = os.path.abspath(token_path)
        self._service = None
        self._label_cache: dict[str, str] = {}

    def authenticate_interactive(self):
        """Run user-approved OAuth 2.0 InstalledAppFlow and persist token securely."""
        from google_auth_oauthlib.flow import InstalledAppFlow
        if not os.path.exists(self.credentials_path):
            raise GmailAuthError(f'OAuth client secrets file not found: {self.credentials_path}')
        flow = InstalledAppFlow.from_client_secrets_file(self.credentials_path, GMAIL_SCOPES)
        creds = flow.run_local_server(port=0)
        self._save_token(creds)
        self._service = self._build_service(creds)
        logger.info('Gmail OAuth authentication succeeded and token saved.')

    def _save_token(self, creds):
        os.makedirs(os.path.dirname(self.token_path), exist_ok=True)
        with open(self.token_path, 'w', encoding='utf-8') as f:
            f.write(creds.to_json())
        # Restrict permissions on Unix; no-op on Windows
        try:
            os.chmod(self.token_path, 0o600)
        except OSError:
            pass

    def _load_credentials(self):
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        if not os.path.exists(self.token_path):
            raise GmailAuthError(
                f'Gmail OAuth token not found at {self.token_path}. '
                'Run: python agent.py gmail-auth'
            )
        creds = Credentials.from_authorized_user_file(self.token_path, GMAIL_SCOPES)
        if not creds.valid:
            if creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                    self._save_token(creds)
                except Exception as e:
                    raise GmailAuthError(f'Failed to refresh Gmail OAuth token: {e}') from e
            else:
                raise GmailAuthError('Gmail OAuth token is invalid and has no refresh token.')
        return creds

    @staticmethod
    def _build_service(creds):
        from googleapiclient.discovery import build
        return build('gmail', 'v1', credentials=creds, cache_discovery=False)

    def get_service(self):
        creds = self._load_credentials()
        if self._service is None:
            self._service = self._build_service(creds)
        return self._service

    def ensure_labels(self, names: list[str] = None) -> dict[str, str]:
        """Ensure required YonderX Gmail labels exist and return {name: label_id}."""
        targets = names or [LABEL_PENDING, LABEL_PROCESSED, LABEL_REJECTED]
        service = self.get_service()
        resp = service.users().labels().list(userId='me').execute()
        for lbl in resp.get('labels', []):
            self._label_cache[lbl['name']] = lbl['id']

        for name in targets:
            if name not in self._label_cache:
                created = service.users().labels().create(
                    userId='me',
                    body={
                        'name': name,
                        'labelListVisibility': 'labelShow',
                        'messageListVisibility': 'show',
                    },
                ).execute()
                self._label_cache[name] = created['id']
        return dict(self._label_cache)

    def fetch_pending_task_messages(self, max_results: int = 20) -> list[dict]:
        """Search ONLY intended YonderX task messages not yet processed or rejected."""
        service = self.get_service()
        self.ensure_labels()
        query = f'subject:"[YONDERX_TASK]" -label:{LABEL_PROCESSED} -label:{LABEL_REJECTED}'
        resp = service.users().messages().list(userId='me', q=query, maxResults=max_results).execute()
        messages = []
        for item in resp.get('messages', []):
            msg_id = item['id']
            full = service.users().messages().get(userId='me', id=msg_id, format='full').execute()
            messages.append(self._parse_gmail_message(full))
        return messages

    @staticmethod
    def _parse_gmail_message(raw_msg: dict) -> dict:
        payload = raw_msg.get('payload', {})
        headers = {h['name'].lower(): h['value'] for h in payload.get('headers', [])}
        body = _extract_plain_text(payload)
        return {
            'id': raw_msg['id'],
            'thread_id': raw_msg.get('threadId'),
            'subject': headers.get('subject', ''),
            'from_header': headers.get('from', ''),
            'body': body,
        }

    def apply_label(self, message_id: str, add_label: str, remove_labels: list[str] = None):
        service = self.get_service()
        labels = self.ensure_labels()
        add_ids = [labels[add_label]] if add_label in labels else []
        remove_ids = [labels[r] for r in (remove_labels or []) if r in labels]
        service.users().messages().modify(
            userId='me',
            id=message_id,
            body={'addLabelIds': add_ids, 'removeLabelIds': remove_ids},
        ).execute()

    def send_email(self, to_email: str, subject: str, text_body: str, html_body: str):
        service = self.get_service()
        msg = MIMEMultipart('alternative')
        msg['To'] = to_email
        msg['Subject'] = subject
        msg.attach(MIMEText(text_body, 'plain', 'utf-8'))
        msg.attach(MIMEText(html_body, 'html', 'utf-8'))
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode('ascii')
        service.users().messages().send(userId='me', body={'raw': raw}).execute()


def _extract_plain_text(payload: dict) -> str:
    mime_type = payload.get('mimeType', '')
    body_data = (payload.get('body') or {}).get('data')
    if mime_type == 'text/plain' and body_data:
        return base64.urlsafe_b64decode(body_data).decode('utf-8', errors='replace')
    for part in payload.get('parts') or []:
        text = _extract_plain_text(part)
        if text:
            return text
    if body_data and not payload.get('parts'):
        return base64.urlsafe_b64decode(body_data).decode('utf-8', errors='replace')
    return ''
