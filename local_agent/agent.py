"""YonderX Local Agent — main entry point."""
import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

from core.config import AgentConfig
from core.client import ServerClient
from core.runner import TaskRunner
from core.discovery import discover_agents
import argparse
import logging
import time
import threading

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('yonderx_agent.log', encoding='utf-8'),
    ],
)
logger = logging.getLogger('yonderx_agent')


def cmd_pair(args):
    """Pair this device with a YonderX server."""
    import platform, secrets
    config = AgentConfig()
    client = ServerClient(args.server, device_token=None, device_id=None)

    result = client.pair(
        pairing_code=args.code,
        device_name=args.name or platform.node(),
        operating_system=platform.system() + ' ' + platform.release(),
        agent_version='1.0.0',
    )
    if not result:
        print('Pairing failed. Check the code and server address.')
        sys.exit(1)

    config.set('server_url', args.server)
    config.set('device_token', result['device_token'])
    config.set('device_id', result['device_id'])
    config.save()
    print(f"Paired successfully!")
    print(f"Device ID : {result['device_id']}")
    print(f"Server    : {args.server}")
    print(f"Config saved to: {config.config_path}")

    authed_client = _make_client(config)
    if getattr(args, 'root', None):
        _save_and_sync_root(config, authed_client, args.root)
    elif not (config.get('workspace_roots') or []) and sys.stdin.isatty():
        _prompt_for_workspace_root(config, authed_client)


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
    default_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    # Suggest parent of YonderX (e.g. C:\Anirudh\Coding)
    suggested = os.path.dirname(default_root)
    print('\nPick your main projects folder (where new project subfolders will be created).')
    raw = input(f'Main workspace directory [{suggested}]: ').strip()
    chosen = raw or suggested
    _save_and_sync_root(config, client, chosen)


def cmd_status(args):
    config = AgentConfig()
    if not config.get('device_token'):
        print('Not paired. Run: python agent.py pair --code <CODE> --server <URL>')
        return
    client = ServerClient(config.get('server_url'), config.get('device_token'), config.get('device_id'))
    if client.heartbeat() is not None:
        print(f"Connected to {config.get('server_url')} as device {config.get('device_id')}")
    else:
        print('Cannot reach server or authentication failed.')

    agents = discover_agents(config=config)
    print(f"\nDetected agents ({len(agents)}):")
    for a in agents:
        print(f"  {a['provider']}: {a['executable_path']} v{a.get('version','?')}")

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
        return
    if not os.path.isdir(path):
        print(f'Directory does not exist: {path}')
        sys.exit(1)
    roots.append(path)
    config.set('workspace_roots', roots)
    config.save()
    print(f'Added workspace root: {path}')

    # Notify server
    client = _make_client(config)
    if client:
        client.add_workspace_root(path)


def cmd_run(args):
    config = AgentConfig()
    if not config.get('device_token'):
        print('Not paired. Run: python agent.py pair --code <CODE> --server <URL>')
        sys.exit(1)

    client = _make_client(config)
    runner = TaskRunner(client, config)

    # Ensure at least one workspace root is configured & synced to server
    roots = config.get('workspace_roots') or []
    if not roots and sys.stdin.isatty():
        _prompt_for_workspace_root(config, client)
        roots = config.get('workspace_roots') or []
    if roots:
        client.sync_workspace_roots(roots)

    logger.info('YonderX Local Agent started. Polling for tasks...')
    logger.info(f"Server  : {config.get('server_url')}")
    logger.info(f"Device  : {config.get('device_id')}")

    # Report detected agents and initial quota
    agents = discover_agents(config=config)
    logger.info(f"Detected {len(agents)} agent(s)")
    client.report_agents(agents)
    _refresh_quota(client, agents)

    # Main loop
    heartbeat_interval = 15  # seconds
    poll_interval = 5         # seconds
    last_heartbeat = 0

    while True:
        now = time.time()
        if now - last_heartbeat >= heartbeat_interval:
            hb = client.heartbeat()
            if hb is not None:
                last_heartbeat = now
                for cmd in (hb.get('commands') or []):
                    if cmd == 'refresh_models':
                        logger.info('Server requested model refresh')
                        agents = discover_agents(config=config)
                        client.report_agents(agents)
                    elif cmd == 'refresh_quota':
                        logger.info('Server requested quota refresh')
                        _refresh_quota(client, agents)
            else:
                logger.warning('Heartbeat failed — server unreachable')

        # Poll for tasks
        tasks = client.get_pending_tasks()
        for task in tasks:
            # Claim and execute in a thread
            t = threading.Thread(target=runner.run_task, args=(task,), daemon=True)
            t.start()

        time.sleep(poll_interval)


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


def _make_client(config):
    return ServerClient(
        config.get('server_url'),
        config.get('device_token'),
        config.get('device_id'),
    )


def main():
    parser = argparse.ArgumentParser(prog='agent', description='YonderX Local Agent')
    sub = parser.add_subparsers(dest='command')

    p_pair = sub.add_parser('pair', help='Pair this device with a YonderX server')
    p_pair.add_argument('--code', required=True, help='Pairing code from the YonderX web app')
    p_pair.add_argument('--server', required=True, help='YonderX server URL, e.g. http://192.168.1.10:5000')
    p_pair.add_argument('--name', help='Display name for this device (defaults to hostname)')
    p_pair.add_argument('--root', help='Main workspace directory for projects')

    p_status = sub.add_parser('status', help='Check agent status and connectivity')

    p_root = sub.add_parser('add-root', help='Register a workspace root directory')
    p_root.add_argument('--path', required=True, help='Absolute path to workspace root')

    p_run = sub.add_parser('run', help='Start the agent (foreground)')
    sub.add_parser('quota', help='Fetch and display Antigravity quota & credits')
    sub.add_parser('models', help='Fetch and display Antigravity models & efforts')
    sub.add_parser('install-startup', help='Auto-start Local Agent in background on Windows login')
    sub.add_parser('uninstall-startup', help='Remove Local Agent from Windows startup')

    args = parser.parse_args()
    if args.command == 'pair':
        cmd_pair(args)
    elif args.command == 'status':
        cmd_status(args)
    elif args.command == 'add-root':
        cmd_add_root(args)
    elif args.command == 'run':
        cmd_run(args)
    elif args.command == 'quota':
        cmd_quota(args)
    elif args.command == 'models':
        cmd_models(args)
    elif args.command == 'install-startup':
        cmd_install_startup()
    elif args.command == 'uninstall-startup':
        cmd_uninstall_startup()
    else:
        parser.print_help()


def cmd_install_startup():
    """Create a Windows Task Scheduler entry to run the Local Agent silently on login."""
    import subprocess
    pythonw = os.path.join(os.path.dirname(sys.executable), 'pythonw.exe')
    if not os.path.exists(pythonw):
        pythonw = sys.executable
    agent_py = os.path.abspath(__file__)
    cmd = [
        'schtasks', '/Create', '/TN', 'YonderXLocalAgent',
        '/TR', f'"{pythonw}" "{agent_py}" run',
        '/SC', 'ONLOGON', '/F',
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode == 0:
        print('Installed Windows startup task "YonderXLocalAgent" (runs silently on login).')
        # Also start it immediately in the background
        subprocess.Popen([pythonw, agent_py, 'run'], cwd=os.path.dirname(agent_py))
        print('Local Agent started in the background.')
    else:
        print('Failed to create startup task:', r.stderr or r.stdout)


def cmd_uninstall_startup():
    import subprocess
    r = subprocess.run(['schtasks', '/Delete', '/TN', 'YonderXLocalAgent', '/F'], capture_output=True, text=True)
    if r.returncode == 0:
        print('Removed Windows startup task "YonderXLocalAgent".')
    else:
        print('Could not remove task:', r.stderr or r.stdout)


if __name__ == '__main__':
    main()
