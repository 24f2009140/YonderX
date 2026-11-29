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


def cmd_status(args):
    config = AgentConfig()
    if not config.get('device_token'):
        print('Not paired. Run: python agent.py pair --code <CODE> --server <URL>')
        return
    client = ServerClient(config.get('server_url'), config.get('device_token'), config.get('device_id'))
    if client.heartbeat():
        print(f"Connected to {config.get('server_url')} as device {config.get('device_id')}")
    else:
        print('Cannot reach server or authentication failed.')

    agents = discover_agents()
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

    logger.info('YonderX Local Agent started. Polling for tasks...')
    logger.info(f"Server  : {config.get('server_url')}")
    logger.info(f"Device  : {config.get('device_id')}")

    # Report detected agents
    agents = discover_agents()
    logger.info(f"Detected {len(agents)} agent(s)")
    client.report_agents(agents)

    # Main loop
    heartbeat_interval = 15  # seconds
    poll_interval = 5         # seconds
    last_heartbeat = 0

    while True:
        now = time.time()
        if now - last_heartbeat >= heartbeat_interval:
            if client.heartbeat():
                last_heartbeat = now
            else:
                logger.warning('Heartbeat failed — server unreachable')

        # Poll for tasks
        tasks = client.get_pending_tasks()
        for task in tasks:
            # Claim and execute in a thread
            t = threading.Thread(target=runner.run_task, args=(task,), daemon=True)
            t.start()

        time.sleep(poll_interval)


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

    p_status = sub.add_parser('status', help='Check agent status and connectivity')

    p_root = sub.add_parser('add-root', help='Register a workspace root directory')
    p_root.add_argument('--path', required=True, help='Absolute path to workspace root')

    p_run = sub.add_parser('run', help='Start the agent (foreground)')

    args = parser.parse_args()
    if args.command == 'pair':
        cmd_pair(args)
    elif args.command == 'status':
        cmd_status(args)
    elif args.command == 'add-root':
        cmd_add_root(args)
    elif args.command == 'run':
        cmd_run(args)
    else:
        parser.print_help()


if __name__ == '__main__':
    main()
