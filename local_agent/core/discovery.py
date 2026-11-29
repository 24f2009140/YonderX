"""Agent discovery — detects installed coding agents on this machine."""
import os
import subprocess
import logging

logger = logging.getLogger(__name__)

AGY_PATHS = [
    r'C:\Users\HP\.gemini\bin\agy.exe',
    os.path.expanduser(r'~\.gemini\bin\agy.exe'),
]


def discover_agents():
    """Return list of detected agent dicts."""
    agents = []

    # Antigravity
    agy = _discover_antigravity()
    if agy:
        agents.append(agy)

    return agents


def _discover_antigravity():
    for path in AGY_PATHS:
        if os.path.isfile(path):
            version = _get_agy_version(path)
            models = _get_agy_models(path)
            return {
                'provider': 'antigravity',
                'display_name': 'Antigravity',
                'executable_path': path,
                'version': version,
                'capabilities': ['plan', 'approval', 'execute'],
                'supported_models': models,
            }
    # Try PATH
    try:
        result = subprocess.run(['agy', '--version'], capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            return {
                'provider': 'antigravity',
                'display_name': 'Antigravity',
                'executable_path': 'agy',
                'version': result.stdout.strip(),
                'capabilities': ['plan', 'approval', 'execute'],
                'supported_models': [],
            }
    except Exception:
        pass
    return None


def _get_agy_version(exe):
    try:
        import json
        ver_file = os.path.join(os.path.dirname(exe), 'agy.version.json')
        if os.path.exists(ver_file):
            with open(ver_file) as f:
                data = json.load(f)
                return data.get('version', 'unknown')
    except Exception:
        pass
    return 'unknown'


def _get_agy_models(exe):
    """Fetch models from the AGY CLI."""
    try:
        result = subprocess.run(
            [exe, 'models'],
            capture_output=True, text=True, timeout=15,
        )
        models = []
        for line in result.stdout.splitlines():
            parts = line.strip().split('\t')
            if len(parts) >= 2:
                models.append({'id': parts[0], 'name': parts[1]})
            elif len(parts) == 1 and parts[0]:
                models.append({'id': parts[0], 'name': parts[0]})
        return models
    except Exception as e:
        logger.debug(f'Model fetch failed: {e}')
        return []
