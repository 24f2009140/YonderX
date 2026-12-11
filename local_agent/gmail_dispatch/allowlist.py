"""Configurable local email allowlist and permission enforcement."""
import json
import os
from datetime import datetime, timezone

VALID_PERMISSIONS = {
    'submit_tasks',
    'receive_notifications',
    'receive_execution_results',
}


class AllowlistError(PermissionError):
    """Raised when a requester is not authorized."""


class AllowlistManager:
    def __init__(self, allowlist_path: str, audit_callback=None):
        self.path = os.path.abspath(allowlist_path)
        self.audit_callback = audit_callback

    def load(self) -> dict:
        if not os.path.exists(self.path):
            return {'allowed_senders': []}
        with open(self.path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, dict) or not isinstance(data.get('allowed_senders'), list):
            raise AllowlistError('Invalid allowlist configuration format')
        return data

    def save(self, data: dict, reason: str = 'manual_update'):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2)
        if self.audit_callback:
            self.audit_callback({
                'event_type': 'ALLOWLIST_UPDATED',
                'reason': reason,
                'sender_count': len(data.get('allowed_senders', [])),
                'emails': [e.get('email') for e in data.get('allowed_senders', [])],
            })

    def initialize_owner(self, owner_email: str, label: str = 'Owner'):
        """Create an initial owner-only allowlist if none exists."""
        if os.path.exists(self.path):
            return
        email_norm = owner_email.strip().lower()
        data = {
            'allowed_senders': [
                {
                    'email': email_norm,
                    'label': label,
                    'reason': 'Primary application owner',
                    'permissions': ['submit_tasks', 'receive_notifications', 'receive_execution_results'],
                    'enabled': True,
                    'date_added': datetime.now(timezone.utc).isoformat(),
                    'expires_at': None,
                }
            ]
        }
        self.save(data, reason='initial_owner_setup')

    def get_entry(self, email: str) -> dict | None:
        target = (email or '').strip().lower()
        if not target:
            return None
        data = self.load()
        for entry in data.get('allowed_senders', []):
            if (entry.get('email') or '').strip().lower() == target:
                return entry
        return None

    def check_permission(self, email: str, permission: str, *, now: datetime | None = None) -> dict:
        """Verify email is in allowlist, enabled, not expired, and holds `permission`."""
        if permission not in VALID_PERMISSIONS:
            raise AllowlistError(f'Unknown permission: {permission}')

        entry = self.get_entry(email)
        if not entry:
            raise AllowlistError(f'Requester {email!r} is not in the allowlist')

        if not entry.get('enabled', False):
            raise AllowlistError(f'Requester {email!r} is disabled in the allowlist')

        expires_at = entry.get('expires_at')
        if expires_at:
            s = str(expires_at).strip()
            if s.endswith('Z'):
                s = s[:-1] + '+00:00'
            exp_dt = datetime.fromisoformat(s)
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            cur = now or datetime.now(timezone.utc)
            if cur > exp_dt:
                raise AllowlistError(f'Allowlist entry for {email!r} expired at {expires_at}')

        perms = entry.get('permissions') or []
        if permission not in perms:
            raise AllowlistError(f'Requester {email!r} lacks {permission} permission')

        return entry

    def has_permission(self, email: str, permission: str, *, now: datetime | None = None) -> bool:
        try:
            self.check_permission(email, permission, now=now)
            return True
        except AllowlistError:
            return False
