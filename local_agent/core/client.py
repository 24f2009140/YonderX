"""HTTP client for communicating with the YonderX backend."""
import requests
import logging

logger = logging.getLogger(__name__)

TIMEOUT = 15


class ServerClient:
    def __init__(self, server_url: str, device_token: str, device_id: str):
        self.base = server_url.rstrip('/')
        self.token = device_token
        self.device_id = device_id

    @property
    def _headers(self):
        return {
            'X-Device-Token': self.token or '',
            'X-Device-ID': self.device_id or '',
            'Content-Type': 'application/json',
        }

    def pair(self, pairing_code, device_name, operating_system, agent_version):
        try:
            r = requests.post(
                f'{self.base}/api/devices/agent/pair',
                json={
                    'pairing_code': pairing_code,
                    'device_name': device_name,
                    'operating_system': operating_system,
                    'agent_version': agent_version,
                },
                timeout=TIMEOUT,
            )
            if r.ok:
                return r.json()
            logger.error(f'Pairing failed: {r.status_code} {r.text}')
            return None
        except Exception as e:
            logger.error(f'Pairing error: {e}')
            return None

    def heartbeat(self, agent_version='1.0.0'):
        try:
            r = requests.post(
                f'{self.base}/api/devices/agent/heartbeat',
                json={'agent_version': agent_version},
                headers=self._headers,
                timeout=TIMEOUT,
            )
            if r.ok:
                return r.json()
            return None
        except Exception as e:
            logger.debug(f'Heartbeat failed: {e}')
            return None

    def get_pending_tasks(self):
        try:
            r = requests.get(
                f'{self.base}/api/tasks/agent/pending',
                headers=self._headers,
                timeout=TIMEOUT,
            )
            if r.ok:
                return r.json()
            return []
        except Exception as e:
            logger.debug(f'Poll failed: {e}')
            return []

    def claim_task(self, task_id):
        try:
            r = requests.post(
                f'{self.base}/api/tasks/agent/{task_id}/claim',
                headers=self._headers,
                timeout=TIMEOUT,
            )
            if r.ok:
                return r.json()
            logger.warning(f'Claim failed for {task_id}: {r.status_code} {r.text}')
            return None
        except Exception as e:
            logger.error(f'Claim error: {e}')
            return None

    def update_task_status(self, task_id, status, execution_id=None, **kwargs):
        payload = {'status': status}
        if execution_id:
            payload['execution_id'] = execution_id
        payload.update(kwargs)
        try:
            r = requests.patch(
                f'{self.base}/api/tasks/agent/{task_id}/status',
                json=payload,
                headers=self._headers,
                timeout=TIMEOUT,
            )
            return r.ok
        except Exception as e:
            logger.error(f'Status update error: {e}')
            return False

    def append_logs(self, task_id, execution_id, entries):
        """entries: list of {stream_type, content}"""
        if not entries:
            return True
        try:
            r = requests.post(
                f'{self.base}/api/tasks/agent/{task_id}/logs',
                json={'execution_id': execution_id, 'logs': entries},
                headers=self._headers,
                timeout=TIMEOUT,
            )
            return r.ok
        except Exception as e:
            logger.error(f'Log append error: {e}')
            return False

    def report_agents(self, agents):
        try:
            r = requests.post(
                f'{self.base}/api/agents/agent/report',
                json={'agents': agents},
                headers=self._headers,
                timeout=TIMEOUT,
            )
            return r.ok
        except Exception as e:
            logger.error(f'Agent report error: {e}')
            return False

    def report_quota(self, quota_data):
        try:
            r = requests.post(
                f'{self.base}/api/devices/agent/quota',
                json=quota_data,
                headers=self._headers,
                timeout=TIMEOUT,
            )
            return r.ok
        except Exception as e:
            logger.error(f'Quota report error: {e}')
            return False

    def add_workspace_root(self, path):
        return self.sync_workspace_roots([path])

    def sync_workspace_roots(self, paths):
        if not paths:
            return True
        try:
            r = requests.post(
                f'{self.base}/api/devices/agent/workspace-roots',
                json={'paths': paths},
                headers=self._headers,
                timeout=TIMEOUT,
            )
            return r.ok
        except Exception as e:
            logger.error(f'Workspace root sync error: {e}')
            return False
