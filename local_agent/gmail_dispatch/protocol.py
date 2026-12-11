"""Strict YONDERX_TASK_V1 email protocol parser and HMAC-SHA256 verifier."""
import base64
import hashlib
import hmac
import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

PROTOCOL_VERSION = 'YONDERX_TASK_V1'
SUBJECT_PREFIX = '[YONDERX_TASK]'
MAX_MESSAGE_BYTES = 256 * 1024  # 256 KB
DEFAULT_EXPIRATION_SECONDS = 24 * 3600  # 24 hours
DEFAULT_CLOCK_SKEW_SECONDS = 300  # 5 minutes

BODY_PATTERN = re.compile(
    r'^\s*YONDERX_TASK_V1\s*\r?\n'
    r'PAYLOAD:\s*\r?\n'
    r'(?P<payload>.+?)\r?\n'
    r'SIGNATURE:\s*\r?\n'
    r'(?P<signature>[A-Za-z0-9+/=_-]+)\s*\r?\n'
    r'END_YONDERX_TASK\s*$',
    re.DOTALL,
)


class ProtocolError(ValueError):
    """Raised when an incoming task email fails parsing or authentication."""


@dataclass
class ParsedTaskMessage:
    task_id: str
    submitted_at: datetime
    requester: str
    task: dict
    raw_payload: str
    subject: str


def _parse_iso_utc(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ProtocolError('Missing or invalid submitted_at timestamp')
    s = value.strip()
    if s.endswith('Z'):
        s = s[:-1] + '+00:00'
    try:
        dt = datetime.fromisoformat(s)
    except ValueError as e:
        raise ProtocolError(f'Malformed submitted_at timestamp: {e}') from e
    if dt.tzinfo is None:
        raise ProtocolError('submitted_at must include UTC timezone offset')
    return dt.astimezone(timezone.utc)


def _validate_uuid(value: str) -> str:
    if not isinstance(value, str):
        raise ProtocolError('task_id must be a string')
    try:
        parsed = uuid.UUID(value.strip())
    except ValueError as e:
        raise ProtocolError(f'Invalid task_id UUID: {e}') from e
    return str(parsed)


def compute_hmac_b64(payload_bytes: bytes, secret: str) -> str:
    """Compute Base64-encoded HMAC-SHA256 signature over exact payload bytes."""
    digest = hmac.new(secret.encode('utf-8'), payload_bytes, hashlib.sha256).digest()
    return base64.b64encode(digest).decode('ascii')


def verify_hmac_b64(payload_bytes: bytes, signature_b64: str, secret: str) -> bool:
    """Constant-time verification of Base64 HMAC-SHA256 signature over exact payload bytes."""
    if not secret or not signature_b64:
        return False
    expected = hmac.new(secret.encode('utf-8'), payload_bytes, hashlib.sha256).digest()
    try:
        provided = base64.b64decode(signature_b64.strip(), validate=True)
    except Exception:
        return False
    return hmac.compare_digest(expected, provided)


def parse_and_verify_email(
    subject: str,
    body: str,
    hmac_secret: str,
    *,
    now: datetime | None = None,
    max_age_seconds: int = DEFAULT_EXPIRATION_SECONDS,
    clock_skew_seconds: int = DEFAULT_CLOCK_SKEW_SECONDS,
    max_bytes: int = MAX_MESSAGE_BYTES,
) -> ParsedTaskMessage:
    """
    Parse and authenticate a YONDERX_TASK_V1 email.
    Verifies HMAC against the exact received payload bytes BEFORE JSON parsing.
    """
    if not isinstance(body, str) or not body.strip():
        raise ProtocolError('Empty email body')
    if len(body.encode('utf-8')) > max_bytes:
        raise ProtocolError(f'Oversized message (exceeds {max_bytes} bytes)')
    if not isinstance(subject, str) or not subject.strip().startswith(SUBJECT_PREFIX):
        raise ProtocolError(f'Invalid subject: must start with {SUBJECT_PREFIX}')
    if not hmac_secret:
        raise ProtocolError('HMAC secret is not configured')

    match = BODY_PATTERN.match(body)
    if not match:
        raise ProtocolError('Malformed YONDERX_TASK_V1 envelope')

    raw_payload = match.group('payload')
    signature_b64 = match.group('signature')

    # Verify HMAC against exact received payload bytes (never normalize/reserialize first)
    if not verify_hmac_b64(raw_payload.encode('utf-8'), signature_b64, hmac_secret):
        raise ProtocolError('Invalid HMAC signature')

    try:
        data = json.loads(raw_payload)
    except json.JSONDecodeError as e:
        raise ProtocolError(f'Malformed JSON payload: {e}') from e

    if not isinstance(data, dict):
        raise ProtocolError('JSON payload must be an object')

    if data.get('protocol') != PROTOCOL_VERSION:
        raise ProtocolError(f"Unsupported protocol version: {data.get('protocol')!r}")

    task_id = _validate_uuid(data.get('task_id'))
    submitted_at = _parse_iso_utc(data.get('submitted_at'))

    current_time = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    age = (current_time - submitted_at).total_seconds()
    if age > max_age_seconds:
        raise ProtocolError(f'Submission expired ({int(age)}s old, limit {max_age_seconds}s)')
    if age < -clock_skew_seconds:
        raise ProtocolError(f'Submission timestamp is too far in the future ({int(-age)}s ahead)')

    requester = data.get('requester')
    if not isinstance(requester, str) or '@' not in requester or not requester.strip():
        raise ProtocolError('Missing or invalid requester email')

    task_obj = data.get('task')
    if not isinstance(task_obj, dict):
        raise ProtocolError('Missing or invalid task object')

    required_str_fields = ('title', 'description', 'device', 'project', 'agent', 'mode')
    for field in required_str_fields:
        val = task_obj.get(field)
        if not isinstance(val, str) or not val.strip():
            raise ProtocolError(f'Missing or invalid task.{field}')

    for opt_field in ('model', 'effort', 'priority', 'additional_instructions'):
        if opt_field in task_obj and task_obj[opt_field] is not None and not isinstance(task_obj[opt_field], str):
            raise ProtocolError(f'task.{opt_field} must be a string or null')

    return ParsedTaskMessage(
        task_id=task_id,
        submitted_at=submitted_at,
        requester=requester.strip().lower(),
        task=task_obj,
        raw_payload=raw_payload,
        subject=subject.strip(),
    )
