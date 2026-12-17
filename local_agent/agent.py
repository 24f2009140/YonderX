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


def _build_gmail_listener(config: AgentConfig, runner: TaskRunner):
    """Build a GmailTaskListener from local config if gmail_dispatch.enabled is True."""
    gd = config.get('gmail_dispatch') or {}
    if not gd.get('enabled'):
        return None

    from gmail_dispatch.allowlist import AllowlistManager
    from gmail_dispatch.gmail_client import GmailClient
    from gmail_dispatch.listener import GmailTaskListener
    from gmail_dispatch.logger_jsonl import StructuredLogger
    from gmail_dispatch.notifier import EmailNotifier
    from gmail_dispatch.store import LocalTaskStore

    repo_root = os.path.dirname(AGENT_DIR)
    data_dir = os.path.abspath(gd.get('data_dir') or os.path.join(repo_root, 'data'))
    slogger = StructuredLogger(data_dir)
    store = LocalTaskStore(os.path.join(data_dir, 'yonderx.db'))
    allowlist = AllowlistManager(
        gd.get('allowlist_path') or os.path.join(data_dir, 'allowlist.json'),
        audit_callback=lambda ev: slogger.log_event(ev.get('event_type', 'ALLOWLIST_UPDATED'), extra=ev),
    )
    gmail_client = GmailClient(
        credentials_path=gd.get('credentials_path') or os.path.join(data_dir, 'gmail_credentials.json'),
        token_path=gd.get('token_path') or os.path.join(data_dir, 'gmail_token.json'),
    )
    notifier = EmailNotifier(
        gmail_client,
        allowlist,
        store,
        slogger,
        preference=gd.get('notification_preference', 'important_only'),
    )

    hmac_secret = gd.get('hmac_secret') or os.environ.get('YONDERX_HMAC_SECRET', '')
    import platform
    local_device_name = gd.get('device_name') or platform.node()
    registered_projects = gd.get('registered_projects') or {}
    workspace_roots = config.get('workspace_roots') or []

    allowed_agents = {x.strip().lower() for x in (gd.get('registered_agents') or []) if x and x.strip()}

    def _get_agents():
        agents = discover_agents(config=config)
        for a in agents:
            prov = (a.get('provider') or '').strip().lower()
            a['is_registered'] = prov in allowed_agents
        return agents

    return GmailTaskListener(
        gmail_client=gmail_client,
        store=store,
        allowlist=allowlist,
        notifier=notifier,
        structured_logger=slogger,
        task_runner=runner,
        hmac_secret=hmac_secret,
        local_device_name=local_device_name,
        registered_projects=registered_projects,
        workspace_roots=workspace_roots,
        get_registered_agents=_get_agents,
        poll_interval=int(gd.get('poll_interval', 30)),
        expiration_seconds=int(gd.get('expiration_seconds', 86400)),
        execution_enabled=bool(gd.get('execution_enabled', False)),
    )


def cmd_run(args):
    config = AgentConfig()
    gd_enabled = bool((config.get('gmail_dispatch') or {}).get('enabled'))
    has_server = bool(config.get('device_token'))

    if not has_server and not gd_enabled:
        print('Not configured. Run either:\n  python agent.py gmail-setup --owner <EMAIL>\n  OR\n  python agent.py pair --code <CODE> --server <URL>')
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

    client = _make_client(config, server_override) if has_server else None
    runner = TaskRunner(client, config)

    try:
        roots = config.get('workspace_roots') or []
        if not roots and sys.stdin.isatty():
            _prompt_for_workspace_root(config, client)
            roots = config.get('workspace_roots') or []

        # Start Gmail listener thread if enabled (shares stop_event with Local Agent lifecycle)
        gmail_listener = _build_gmail_listener(config, runner)
        if gmail_listener:
            threading.Thread(
                target=gmail_listener.run_loop,
                args=(stop_event,),
                daemon=True,
                name='GmailTaskListener',
            ).start()

        if not has_server:
            logger.info(f'YonderX Local Agent started in Gmail-only mode (PID {os.getpid()}).')
            while not stop_event.is_set():
                stop_event.wait(5)
            return

        server_url = _get_server_url(config, server_override)
        logger.info(f'YonderX Local Agent started (PID {os.getpid()}).')
        logger.info(f"Server  : {server_url}")
        logger.info(f"Device  : {config.get('device_id')}")

        agents_lock = threading.Lock()
        agents_state = {'agents': []}

        def _sync_device_state():
            if roots:
                client.sync_workspace_roots(roots)
            discovered = discover_agents(config=config)
            logger.info(f"Detected {len(discovered)} agent(s)")
            client.report_agents(discovered)
            _refresh_quota(client, discovered)
            with agents_lock:
                agents_state['agents'] = discovered
            # Pick up any tasks queued while offline
            for t_obj in client.get_pending_tasks():
                threading.Thread(target=runner.run_task, args=(t_obj,), daemon=True).start()
            return discovered

        def _handle_command(cmd_name):
            if cmd_name == 'refresh_models':
                logger.info('Server requested model refresh')
                discovered = discover_agents(config=config)
                client.report_agents(discovered)
                with agents_lock:
                    agents_state['agents'] = discovered
            elif cmd_name == 'refresh_quota':
                logger.info('Server requested quota refresh')
                with agents_lock:
                    cur_agents = list(agents_state['agents'])
                _refresh_quota(client, cur_agents)

        # Persistent outbound WebSocket (event-driven push, zero HTTP polling spam)
        import socketio as sio_lib
        sio = sio_lib.Client(reconnection=True, reconnection_delay=2, reconnection_delay_max=30, logger=False, engineio_logger=False)
        ws_connected = threading.Event()

        @sio.event
        def connect():
            logger.info('WebSocket connected to server (event-driven push active)')
            ws_connected.set()
            threading.Thread(target=_sync_device_state, daemon=True).start()

        @sio.event
        def disconnect():
            if ws_connected.is_set():
                logger.warning('WebSocket disconnected — reconnecting automatically')
                ws_connected.clear()

        @sio.on('new_task')
        def on_new_task(task_data):
            logger.info(f"Received pushed task: {task_data.get('id')} ({task_data.get('title')})")
            threading.Thread(target=runner.run_task, args=(task_data,), daemon=True).start()

        @sio.on('command')
        def on_command(data):
            cmd_name = (data or {}).get('command')
            if cmd_name:
                threading.Thread(target=_handle_command, args=(cmd_name,), daemon=True).start()

        def _connect_ws():
            try:
                sio.connect(
                    server_url,
                    auth={
                        'device_id': config.get('device_id'),
                        'device_token': config.get('device_token'),
                    },
                    transports=['websocket', 'polling'],
                    wait_timeout=10,
                )
            except Exception as e:
                logger.warning(f'Initial WebSocket connect failed ({e}); will retry')

        _connect_ws()
        if not ws_connected.is_set():
            _sync_device_state()

        last_keepalive = time.time()
        last_fallback_poll = 0

        while not stop_event.is_set():
            now = time.time()
            if ws_connected.is_set():
                # Quiet WebSocket keepalive every 25s (no HTTP request logs)
                if now - last_keepalive >= 25:
                    try:
                        sio.emit('agent_ping', {})
                        last_keepalive = now
                    except Exception:
                        ws_connected.clear()
                stop_event.wait(2)
            else:
                # Fallback only when WebSocket is down: try reconnect + quiet 30s poll
                if now - last_fallback_poll >= 30:
                    last_fallback_poll = now
                    if not sio.connected:
                        _connect_ws()
                    hb = client.heartbeat()
                    if hb is not None:
                        for cmd_name in (hb.get('commands') or []):
                            _handle_command(cmd_name)
                        for t_obj in client.get_pending_tasks():
                            threading.Thread(target=runner.run_task, args=(t_obj,), daemon=True).start()
                stop_event.wait(5)

        try:
            if sio.connected:
                sio.disconnect()
        except Exception:
            pass
    finally:
        _release_pid_lock()
        logger.info('YonderX Local Agent stopped.')


def cmd_start(args):
    """Start the Local Agent as a detached background process independent of this terminal."""
    config = AgentConfig()
    gd_enabled = bool((config.get('gmail_dispatch') or {}).get('enabled'))
    if not config.get('device_token') and not gd_enabled:
        print('Not configured. Run `python agent.py gmail-setup --owner <EMAIL>` or `python agent.py pair ...`')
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


def cmd_gmail_setup(args):
    """Configure Gmail + Google Forms task dispatch (owner-only allowlist, HMAC secret, device & projects)."""
    import platform
    import secrets
    from gmail_dispatch.allowlist import AllowlistManager
    from gmail_dispatch.logger_jsonl import StructuredLogger

    config = AgentConfig()
    repo_root = os.path.dirname(AGENT_DIR)
    data_dir = os.path.abspath(os.path.join(repo_root, 'data'))
    slogger = StructuredLogger(data_dir)
    allowlist_path = os.path.join(data_dir, 'allowlist.json')
    allowlist = AllowlistManager(
        allowlist_path,
        audit_callback=lambda ev: slogger.log_event(ev.get('event_type', 'ALLOWLIST_UPDATED'), extra=ev),
    )
    allowlist.initialize_owner(args.owner)

    gd = config.get('gmail_dispatch') or {}
    hmac_secret = gd.get('hmac_secret') or secrets.token_hex(32)
    device_name = args.device or gd.get('device_name') or platform.node()

    projects = gd.get('registered_projects') or {}
    for item in (args.project or []):
        if '=' not in item:
            print(f'Invalid --project {item!r}; use Name=AbsolutePath')
            sys.exit(1)
        pname, ppath = item.split('=', 1)
        projects[pname.strip()] = os.path.abspath(ppath.strip())

    gd.update({
        'enabled': True,
        'execution_enabled': False,
        'data_dir': data_dir,
        'allowlist_path': allowlist_path,
        'credentials_path': os.path.join(data_dir, 'gmail_credentials.json'),
        'token_path': os.path.join(data_dir, 'gmail_token.json'),
        'hmac_secret': hmac_secret,
        'device_name': device_name,
        'registered_projects': projects,
        'registered_agents': gd.get('registered_agents') or [],
        'poll_interval': args.poll_interval,
        'expiration_seconds': 86400,
        'notification_preference': args.notify_pref,
    })
    config.set('gmail_dispatch', gd)
    config.save()

    print('Gmail dispatch configured (queue-only mode: execution_enabled=false)!')
    print(f'  Owner allowlist   : {allowlist_path}')
    print(f'  Device name       : {device_name}')
    print(f'  Registered agents : {gd["registered_agents"] or ["(none — run register-agent)"]}')
    print(f'  Poll interval     : {args.poll_interval}s')
    print(f'  Execution enabled : {gd["execution_enabled"]}')
    print(f'  HMAC secret       : {hmac_secret}')
    print('  (Copy this HMAC secret into Apps Script Property YONDERX_HMAC_SECRET — do not commit it.)')


def cmd_gmail_auth(args):
    """Run interactive OAuth 2.0 flow to authorize Gmail API access."""
    from gmail_dispatch.gmail_client import GmailClient
    config = AgentConfig()
    gd = config.get('gmail_dispatch') or {}
    repo_root = os.path.dirname(AGENT_DIR)
    data_dir = os.path.abspath(gd.get('data_dir') or os.path.join(repo_root, 'data'))
    creds_path = args.credentials or gd.get('credentials_path') or os.path.join(data_dir, 'gmail_credentials.json')
    token_path = gd.get('token_path') or os.path.join(data_dir, 'gmail_token.json')

    client = GmailClient(creds_path, token_path)
    client.authenticate_interactive()
    print(f'Gmail OAuth token saved to: {token_path}')


def cmd_add_project(args):
    """Register a local project name -> directory for Gmail task dispatch."""
    config = AgentConfig()
    gd = config.get('gmail_dispatch') or {}
    abs_path = os.path.abspath(args.path)
    if not os.path.isdir(abs_path):
        print(f'Directory does not exist: {abs_path}')
        sys.exit(1)
    projects = gd.get('registered_projects') or {}
    projects[args.name.strip()] = abs_path
    gd['registered_projects'] = projects
    config.set('gmail_dispatch', gd)
    config.save()
    print(f'Registered project {args.name.strip()!r} -> {abs_path}')


def cmd_gmail_queue(args):
    """List queued and pending tasks from the local SQLite store."""
    from gmail_dispatch.store import LocalTaskStore
    config = AgentConfig()
    gd = config.get('gmail_dispatch') or {}
    repo_root = os.path.dirname(AGENT_DIR)
    data_dir = os.path.abspath(gd.get('data_dir') or os.path.join(repo_root, 'data'))
    db_path = os.path.join(data_dir, 'yonderx.db')
    if not os.path.exists(db_path):
        print('No queued tasks (database not initialized yet).')
        return
    store = LocalTaskStore(db_path)
    tasks = store.list_queued_tasks()
    if not tasks:
        print('No queued tasks.')
        return
    print(f'Queued tasks ({len(tasks)}):')
    for t in tasks:
        print(
            f"  [{t['status']}] {t['task_id']} | {t['title']} | "
            f"requester={t['requester']} | device={t['device']} | "
            f"project={t['project']} | submitted={t['submitted_at']}"
        )


def cmd_gmail_enable_execution(args):
    """Explicitly enable local execution of Gmail-dispatched tasks after confirmation."""
    config = AgentConfig()
    gd = config.get('gmail_dispatch') or {}
    if not gd.get('enabled'):
        print('Gmail dispatch is not configured. Run `python agent.py gmail-setup --owner <EMAIL>` first.')
        sys.exit(1)
    if gd.get('execution_enabled'):
        print('execution_enabled is already true.')
        return

    if not getattr(args, 'yes', False):
        print('WARNING: Enabling execution allows validated email tasks to run coding agents on this computer.')
        ans = input('Type ENABLE to confirm: ').strip()
        if ans != 'ENABLE':
            print('Aborted. execution_enabled remains false.')
            return

    gd['execution_enabled'] = True
    config.set('gmail_dispatch', gd)
    config.save()
    print('execution_enabled set to true.')
    print('Restart the Local Agent for this change to take effect: python agent.py restart')


def cmd_gmail_disable_execution(args):
    """Disable local execution of Gmail-dispatched tasks (revert to queue-only mode)."""
    config = AgentConfig()
    gd = config.get('gmail_dispatch') or {}
    gd['execution_enabled'] = False
    config.set('gmail_dispatch', gd)
    config.save()
    print('execution_enabled set to false (queue-only mode).')
    print('Restart the Local Agent for this change to take effect: python agent.py restart')


def cmd_register_agent(args):
    """Explicitly register a coding agent provider for email-dispatched execution."""
    config = AgentConfig()
    gd = config.get('gmail_dispatch') or {}
    reg = [x.strip().lower() for x in (gd.get('registered_agents') or []) if x and x.strip()]
    prov = args.provider.strip().lower()
    if prov not in reg:
        reg.append(prov)
    gd['registered_agents'] = reg
    config.set('gmail_dispatch', gd)
    config.save()
    print(f'Registered agent {prov!r} for email dispatch: {reg}')
    print('Restart the Local Agent if it is currently running.')


def cmd_unregister_agent(args):
    """Remove a coding agent provider from email-dispatched execution."""
    config = AgentConfig()
    gd = config.get('gmail_dispatch') or {}
    prov = args.provider.strip().lower()
    reg = [x.strip().lower() for x in (gd.get('registered_agents') or []) if x and x.strip().lower() != prov]
    gd['registered_agents'] = reg
    config.set('gmail_dispatch', gd)
    config.save()
    print(f'Unregistered agent {prov!r}. Registered agents: {reg}')
    print('Restart the Local Agent if it is currently running.')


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

    p_gsetup = sub.add_parser('gmail-setup', help='Configure Gmail + Google Forms task dispatch')
    p_gsetup.add_argument('--owner', required=True, help='Owner Google account email for allowlist')
    p_gsetup.add_argument('--device', help='Local device name (defaults to hostname)')
    p_gsetup.add_argument('--project', action='append', help='Register project as Name=Path (repeatable)')
    p_gsetup.add_argument('--poll-interval', type=int, default=30, help='Gmail polling interval in seconds (default 30)')
    p_gsetup.add_argument('--notify-pref', choices=['all', 'important_only'], default='important_only')

    p_gauth = sub.add_parser('gmail-auth', help='Authorize Gmail API OAuth 2.0 token')
    p_gauth.add_argument('--credentials', help='Path to OAuth client_secrets JSON')

    p_proj = sub.add_parser('add-project', help='Register a project name -> local directory')
    p_proj.add_argument('--name', required=True, help='Project name (used in Google Form)')
    p_proj.add_argument('--path', required=True, help='Absolute path to local project directory')

    sub.add_parser('gmail-queue', help='List queued Gmail-dispatched tasks')

    p_en = sub.add_parser('gmail-enable-execution', help='Enable local execution of queued Gmail tasks (requires confirmation)')
    p_en.add_argument('--yes', action='store_true', help='Skip interactive confirmation (for automated scripts)')

    sub.add_parser('gmail-disable-execution', help='Switch Gmail dispatch back to queue-only mode')

    p_rega = sub.add_parser('register-agent', help='Explicitly register an agent provider for email dispatch')
    p_rega.add_argument('--provider', required=True, help='Provider ID (e.g. antigravity)')

    p_unrega = sub.add_parser('unregister-agent', help='Unregister an agent provider from email dispatch')
    p_unrega.add_argument('--provider', required=True, help='Provider ID (e.g. antigravity)')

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
        'gmail-setup': cmd_gmail_setup,
        'gmail-auth': cmd_gmail_auth,
        'add-project': cmd_add_project,
        'gmail-queue': cmd_gmail_queue,
        'gmail-enable-execution': cmd_gmail_enable_execution,
        'gmail-disable-execution': cmd_gmail_disable_execution,
        'register-agent': cmd_register_agent,
        'unregister-agent': cmd_unregister_agent,
    }
    fn = handlers.get(args.command)
    if fn:
        fn(args)
    else:
        parser.print_help()


if __name__ == '__main__':
    main()
