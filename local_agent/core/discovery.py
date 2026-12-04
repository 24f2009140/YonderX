"""Agent discovery — detects installed coding agents on this machine."""
import os
import subprocess
import logging
from datetime import datetime, timezone

from adapters.antigravity import AntigravityAdapter

logger = logging.getLogger(__name__)

AGY_PATHS = [
    r'C:\Users\HP\.gemini\bin\agy.exe',
    os.path.expanduser(r'~\.gemini\bin\agy.exe'),
]


def discover_agents(config=None):
    """Return list of detected agent dicts. Caches model list with timestamp in config if provided."""
    agents = []

    agy = _discover_antigravity(config=config)
    if agy:
        agents.append(agy)

    return agents


def _discover_antigravity(config=None):
    exe_path = None
    for path in AGY_PATHS:
        if os.path.isfile(path):
            exe_path = path
            break

    if not exe_path:
        try:
            result = subprocess.run(['agy', '--version'], capture_output=True, text=True, timeout=5)
            if result.returncode == 0:
                exe_path = 'agy'
        except Exception:
            return None

    if not exe_path:
        return None

    version = _get_agy_version(exe_path)
    adapter = AntigravityAdapter(exe_path)
    models, models_error = adapter.fetch_models()

    # Cache models with timestamp locally if fetched successfully; if failed, keep cached models if available
    if config is not None:
        cache = config.get('cached_models') or {}
        if models:
            cache['antigravity'] = {
                'models': models,
                'refreshed_at': datetime.now(timezone.utc).isoformat(),
            }
            config.set('cached_models', cache)
            config.save()
        elif 'antigravity' in cache and not models:
            models = cache['antigravity'].get('models', [])

    return {
        'provider': 'antigravity',
        'display_name': 'Antigravity',
        'executable_path': exe_path,
        'version': version,
        'capabilities': ['plan', 'approval', 'execute'],
        'supported_models': models,
        'supported_efforts': AntigravityAdapter.SUPPORTED_EFFORTS,
        'models_error': models_error,
    }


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
