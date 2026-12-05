"""YonderX Local Agent — main entry point and Windows background lifecycle manager."""
import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

from core.config import AgentConfig
from core.client import ServerClient
from core.runner import TaskRunner
from core.discovery import discover_agents
import argparse
import ctypes
import logging
import signal
import subprocess
import threading
import time

AGENT_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = os.path.join(AGENT_DIR, 'yonderx_agent.log')
PID_PATH = os.path.join(AGENT_DIR, 'yonderx_agent.pid')
STARTUP_TASK_NAME = 'YonderXLocalAgent'

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_PATH, encoding='utf-8'),
    ],
)
logger = logging.getLogger('yonderx_agent')


# ── Process & Singleton Helpers (Windows-safe) ───────────────────────────────

def _is_pid_running(pid: int) -> bool:
    if not pid or pid <= 0:
        return False
    if os.name == 'nt':
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == STILL_ACTIVE
            return False
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    else:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


def _read_running_pid() -> int | None:
    if not os.path.exists(PID_PATH):
        return None
    try:
        with open(PID_PATH, 'r', encoding='utf-8') as f:
            pid = int(f.read().strip())
        if _is_pid_running(pid):
            return pid
    except Exception:
        pass
    try:
        os.remove(PID_PATH)
    except OSError:
        pass
    return None


def _acquire_pid_lock() -> bool:
    existing = _read_running_pid()
    if existing and existing != os.getpid():
        return False
    with open(PID_PATH, 'w', encoding='utf-8') as f:
        f.write(str(os.getpid()))
    return True


def _release_pid_lock():
    try:
        if os.path.exists(PID_PATH):
            with open(PID_PATH, 'r', encoding='utf-8') as f:
                pid = int(f.read().strip())
            if pid == os.getpid():
                os.remove(PID_PATH)
    except Exception:
        pass


def _get_server_url(config: AgentConfig, override: str = None) -> str:
    return (override or os.environ.get('YONDERX_SERVER_URL') or config.get('server_url') or '').strip()


def _make_client(config: AgentConfig, server_override: str = None) -> ServerClient:
    return ServerClient(
        _get_server_url(config, server_override),
        config.get('device_token'),
        config.get('device_id'),
    )


# ── Workspace Root Helpers ───────────────────────────────────────────────────

def _save_and_sync_root(config, client, raw_path):
    path = os.path.abspath(os.path.expanduser(raw_path.strip().strip('"')))
    if not os.path.isdir(path):
        os.makedirs(path, exist_ok=True)
    roots = config.get('workspace_roots') or []
    if path not in roots:
        roots.append(path)
        config.set('workspace_roots', roots)
        config.save()
    if client:
        client.sync_workspace_roots(roots)
    print(f'Workspace root registered: {path}')


def _prompt_for_workspace_root(config, client):
    default_root = os.path.dirname(AGENT_DIR)
    suggested = os.path.dirname(default_root)
    print('\nPick your main projects folder (where new project subfolders will be created).')
    raw = input(f'Main workspace directory [{suggested}]: ').strip()
    chosen = raw or suggested
    _save_and_sync_root(config, client, chosen)


# ── Commands ─────────────────────────────────────────────────────────────────

def cmd_pair(args):
    """Pair this device with a YonderX server."""
    import platform
    config = AgentConfig()
    server_url = args.server.strip().rstrip('/')
    client = ServerClient(server_url, device_token=None, device_id=None)

    result = client.pair(
        pairing_code=args.code,
        device_name=args.name or platform.node(),
        operating_system=platform.system() + ' ' + platform.release(),
        agent_version='1.0.0',
    )
    if not result:
        print('Pairing failed. Check the code and server address.')
        sys.exit(1)

    config.set('server_url', server_url)
    config.set('device_token', result['device_token'])
    config.set('device_id', result['device_id'])
    config.save()
    print('Paired successfully!')
    print(f"Device ID : {result['device_id']}")
    print(f"Server    : {server_url}")
    print(f"Config    : {config.config_path}")

    authed_client = _make_client(config)
    if getattr(args, 'root', None):
        _save_and_sync_root(config, authed_client, args.root)
    elif not (config.get('workspace_roots') or []) and sys.stdin.isatty():
        _prompt_for_workspace_root(config, authed_client)


def cmd_status(args):
    config = AgentConfig()
    pid = _read_running_pid()
    print(f"Background agent : {'RUNNING (PID ' + str(pid) + ')' if pid else 'STOPPED'}")

    if not config.get('device_token'):
        print('Pairing          : NOT PAIRED. Run: python agent.py pair --code <CODE> --server <URL>')
        return

    server_url = _get_server_url(config, getattr(args, 'server', None))
    client = _make_client(config, getattr(args, 'server', None))
    hb = client.heartbeat()
    if hb is not None:
        print(f"Server           : CONNECTED ({server_url})")
    else:
        print(f"Server           : UNREACHABLE ({server_url})")
    print(f"Device ID        : {config.get('device_id')}")

    agents = discover_agents(config=config)
    print(f"\nDetected agents ({len(agents)}):")
    for a in agents:
        err = f" [error: {a['models_error']}]" if a.get('models_error') else ''
        print(f"  {a['provider']}: {a['executable_path']} v{a.get('version','?')} ({len(a.get('supported_models') or [])} model entries){err}")

    roots = config.get('workspace_roots') or []
    print(f"\nWorkspace roots ({len(roots)}):")
    for r in roots:
        exists = os.path.isdir(r)
        print(f"  {'OK' if exists else 'MISSING'} {r}")


def cmd_add_root(args):
    config = AgentConfig()
    roots = config.get('workspace_roots') or []
    path = os.path.abspath(args.path)
    if path in roots:
        print(f'Already registered: {path}')
        if config.get('device_token'):
            _make_client(config).sync_workspace_roots(roots)
        return
    if not os.path.isdir(path):
        print(f'Directory does not exist: {path}')
        sys.exit(1)
    roots.append(path)
    config.set('workspace_roots', roots)
    config.save()
    print(f'Added workspace root: {path}')

    if config.get('device_token'):
        _make_client(config).sync_workspace_roots(roots)


def _refresh_quota(client, agents):
    from adapters.antigravity import AntigravityAdapter
    agy = next((a for a in agents if a.get('provider') == 'antigravity'), None)
    if not agy:
        return
    adapter = AntigravityAdapter(agy.get('executable_path', ''))
    quota_data = adapter.fetch_quota_and_credits()
    client.report_quota(quota_data)
    if quota_data.get('retrieval_error'):
        logger.warning(f"Quota retrieval warning: {quota_data['retrieval_error']}")
    else:
        logger.info(f"Reported quota pools: {len(quota_data.get('groups') or [])}")


def cmd_run(args):
    config = AgentConfig()
    if not config.get('device_token'):
        print('Not paired. Run: python agent.py pair --code <CODE> --server <URL>')
        sys.exit(1)

    if not _acquire_pid_lock():
        existing = _read_running_pid()
        print(f'YonderX Local Agent is already running (PID {existing}). Refusing duplicate start.')
        sys.exit(0)

    stop_event = threading.Event()

    def _handle_signal(signum, frame):
        logger.info(f'Received signal {signum}, shutting down gracefully...')
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    server_override = getattr(args, 'server', None)
    if server_override:
        config.set('server_url', server_override.strip().rstrip('/'))
        config.save()

    client = _make_client(config, server_override)
    runner = TaskRunner(client, config)

    try:
        roots = config.get('workspace_roots') or []
        if not roots and sys.stdin.isatty():
            _prompt_for_workspace_root(config, client)
            roots = config.get('workspace_roots') or []

        logger.info(f'YonderX Local Agent started (PID {os.getpid()}).')
        logger.info(f"Server  : {_get_server_url(config, server_override)}")
        logger.info(f"Device  : {config.get('device_id')}")

        def _sync_device_state():
            if roots:
                client.sync_workspace_roots(roots)
            discovered = discover_agents(config=config)
            logger.info(f"Detected {len(discovered)} agent(s)")
            client.report_agents(discovered)
            _refresh_quota(client, discovered)
            return discovered

        agents = _sync_device_state()
        was_connected = True
        heartbeat_interval = 15
        poll_interval = 5
        last_heartbeat = 0

        while not stop_event.is_set():
            now = time.time()
            if now - last_heartbeat >= heartbeat_interval:
                hb = client.heartbeat()
                if hb is not None:
                    last_heartbeat = now
                    if not was_connected:
                        logger.info('Reconnected to server — re-syncing workspace roots, agents, and quota')
                        was_connected = True
                        agents = _sync_device_state()
                    for cmd in (hb.get('commands') or []):
                        if cmd == 'refresh_models':
                            logger.info('Server requested model refresh')
                            agents = discover_agents(config=config)
                            client.report_agents(agents)
                        elif cmd == 'refresh_quota':
                            logger.info('Server requested quota refresh')
                            _refresh_quota(client, agents)
                else:
                    if was_connected:
                        logger.warning('Server unreachable — will keep retrying automatically')
                        was_connected = False

            tasks = client.get_pending_tasks()
            for task in tasks:
                t = threading.Thread(target=runner.run_task, args=(task,), daemon=True)
                t.start()

            stop_event.wait(poll_interval)
    finally:
        _release_pid_lock()
        logger.info('YonderX Local Agent stopped.')


def cmd_start(args):
    """Start the Local Agent as a detached background process independent of this terminal."""
    config = AgentConfig()
    if not config.get('device_token'):
        print('Not paired. Run: python agent.py pair --code <CODE> --server <URL>')
        sys.exit(1)

    existing = _read_running_pid()
    if existing:
        print(f'YonderX Local Agent is already running (PID {existing}).')
        return

    server_override = getattr(args, 'server', None)
    if server_override:
        config.set('server_url', server_override.strip().rstrip('/'))
        config.save()

    pythonw = os.path.join(os.path.dirname(sys.executable), 'pythonw.exe')
    exe = pythonw if os.path.exists(pythonw) else sys.executable
    agent_py = os.path.abspath(__file__)

    kwargs = {'cwd': AGENT_DIR, 'close_fds': True}
    if os.name == 'nt':
        DETACHED_PROCESS = 0x00000008
        CREATE_NEW_PROCESS_GROUP = 0x00000200
        CREATE_NO_WINDOW = 0x08000000
        kwargs['creationflags'] = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    else:
        kwargs['start_new_session'] = True

    kwargs['stdin'] = subprocess.DEVNULL
    kwargs['stdout'] = subprocess.DEVNULL
    kwargs['stderr'] = subprocess.DEVNULL

    subprocess.Popen([exe, agent_py, 'run'], **kwargs)

    for _ in range(25):
        pid = _read_running_pid()
        if pid:
            print(f'YonderX Local Agent started in background (PID {pid}).')
            return
        time.sleep(0.2)

    print('Agent launched, check yonderx_agent.log if it does not appear online.')


def cmd_stop(args):
    """Stop the running background Local Agent cleanly."""
    pid = _read_running_pid()
    if not pid:
        print('YonderX Local Agent is not running.')
        return

    if os.name == 'nt':
        subprocess.run(['taskkill', '/PID', str(pid), '/T'], capture_output=True)
        for _ in range(15):
            if not _is_pid_running(pid):
                break
            time.sleep(0.2)
        if _is_pid_running(pid):
            subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'], capture_output=True)
    else:
        os.kill(pid, signal.SIGTERM)
        for _ in range(15):
            if not _is_pid_running(pid):
                break
            time.sleep(0.2)

    try:
        if os.path.exists(PID_PATH):
            os.remove(PID_PATH)
    except OSError:
        pass
    print(f'YonderX Local Agent stopped (PID {pid}).')


def cmd_restart(args):
    cmd_stop(args)
    time.sleep(0.5)
    cmd_start(args)


def _startup_vbs_path() -> str:
    appdata = os.environ.get('APPDATA', os.path.expanduser(r'~\AppData\Roaming'))
    return os.path.join(appdata, 'Microsoft', 'Windows', 'Start Menu', 'Programs', 'Startup', 'YonderXLocalAgent.vbs')


def cmd_install_startup(args):
    """Install per-user Windows login startup (no admin rights required, runs in user session)."""
    pythonw = os.path.join(os.path.dirname(sys.executable), 'pythonw.exe')
    exe = pythonw if os.path.exists(pythonw) else sys.executable
    agent_py = os.path.abspath(__file__)
    vbs_path = _startup_vbs_path()
    os.makedirs(os.path.dirname(vbs_path), exist_ok=True)
    # WScript.Shell.Run with window style 0 (hidden), wait=False
    vbs_content = (
        'Set WshShell = CreateObject("WScript.Shell")\n'
        f'WshShell.CurrentDirectory = "{AGENT_DIR}"\n'
        f'WshShell.Run """{exe}"" ""{agent_py}"" run", 0, False\n'
    )
    with open(vbs_path, 'w', encoding='utf-8') as f:
        f.write(vbs_content)
    print(f'Installed Windows login startup: {vbs_path}')
    if not _read_running_pid():
        cmd_start(args)


def cmd_uninstall_startup(args):
    vbs_path = _startup_vbs_path()
    removed = False
    if os.path.exists(vbs_path):
        os.remove(vbs_path)
        removed = True
    # Also clean up legacy Task Scheduler entry if present
    subprocess.run(['schtasks', '/Delete', '/TN', STARTUP_TASK_NAME, '/F'], capture_output=True, text=True)
    if removed:
        print(f'Removed Windows login startup: {vbs_path}')
    else:
        print('No Windows login startup entry found.')


def cmd_quota(args):
    """Fetch and print current Antigravity quota and credits."""
    import json as _json
    from adapters.antigravity import AntigravityAdapter
    config = AgentConfig()
    agents = discover_agents(config=config)
    agy = next((a for a in agents if a.get('provider') == 'antigravity'), None)
    if not agy:
        print('Antigravity CLI not found on this machine.')
        sys.exit(1)
    adapter = AntigravityAdapter(agy.get('executable_path', ''))
    data = adapter.fetch_quota_and_credits()
    print(_json.dumps(data, indent=2))
    if config.get('device_token'):
        client = _make_client(config)
        if client.report_quota(data):
            print('\nReported to server.')


def cmd_models(args):
    """Fetch and print available Antigravity models."""
    config = AgentConfig()
    agents = discover_agents(config=config)
    for a in agents:
        print(f"{a['display_name']} ({a['version']}):")
        if a.get('models_error'):
            print(f"  Error: {a['models_error']}")
        for m in (a.get('supported_models') or []):
            print(f"  - {m['id']}\t{m['name']}")
        print(f"  Efforts: {', '.join(a.get('supported_efforts') or [])}")


def main():
    parser = argparse.ArgumentParser(prog='agent', description='YonderX Local Agent')
    sub = parser.add_subparsers(dest='command')

    p_pair = sub.add_parser('pair', help='Pair this device with a YonderX server')
    p_pair.add_argument('--code', required=True, help='Pairing code from the YonderX web app')
    p_pair.add_argument('--server', required=True, help='YonderX server URL, e.g. http://localhost:5000 or https://your-domain.com')
    p_pair.add_argument('--name', help='Display name for this device (defaults to hostname)')
    p_pair.add_argument('--root', help='Main workspace directory for projects')

    p_status = sub.add_parser('status', help='Check agent status and connectivity')
    p_status.add_argument('--server', help='Override server URL')

    p_root = sub.add_parser('add-root', help='Register a workspace root directory')
    p_root.add_argument('--path', required=True, help='Absolute path to workspace root')

    p_start = sub.add_parser('start', help='Start the agent in the background (detached from terminal)')
    p_start.add_argument('--server', help='Override server URL')

    sub.add_parser('stop', help='Stop the background agent')

    p_restart = sub.add_parser('restart', help='Restart the background agent')
    p_restart.add_argument('--server', help='Override server URL')

    p_run = sub.add_parser('run', help='Run the agent in the foreground')
    p_run.add_argument('--server', help='Override server URL')

    sub.add_parser('quota', help='Fetch and display Antigravity quota & credits')
    sub.add_parser('models', help='Fetch and display Antigravity models & efforts')
    sub.add_parser('install-startup', help='Auto-start Local Agent in background on Windows login')
    sub.add_parser('uninstall-startup', help='Remove Local Agent from Windows startup')

    args = parser.parse_args()
    handlers = {
        'pair': cmd_pair,
        'status': cmd_status,
        'add-root': cmd_add_root,
        'start': cmd_start,
        'stop': cmd_stop,
        'restart': cmd_restart,
        'run': cmd_run,
        'quota': cmd_quota,
        'models': cmd_models,
        'install-startup': cmd_install_startup,
        'uninstall-startup': cmd_uninstall_startup,
    }
    fn = handlers.get(args.command)
    if fn:
        fn(args)
    else:
        parser.print_help()


if __name__ == '__main__':
    main()
