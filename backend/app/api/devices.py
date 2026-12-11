from flask import Blueprint, request, jsonify, current_app
from flask_jwt_extended import jwt_required, get_jwt_identity
from werkzeug.security import generate_password_hash, check_password_hash
from app import db
from app.models import Device, WorkspaceRoot, DeviceQuota
from app.core.notifications import emit_notification
from datetime import datetime, timezone, timedelta
import uuid, secrets, hashlib, string, random

devices_bp = Blueprint('devices', __name__)

AGY_EXE = r'C:\Users\HP\.gemini\bin\agy.exe'


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _require_device(device_id, user_id):
    device = db.session.get(Device, device_id)
    if not device or device.user_id != user_id or device.is_revoked:
        return None
    return device


# ── User-facing endpoints ─────────────────────────────────────────────────────

@devices_bp.route('/', methods=['GET'])
@jwt_required()
def list_devices():
    user_id = get_jwt_identity()
    devices = Device.query.filter_by(user_id=user_id, is_revoked=False).all()
    return jsonify([d.to_dict() for d in devices]), 200


@devices_bp.route('/initiate-pairing', methods=['POST'])
@jwt_required()
def initiate_pairing():
    """Generate a pairing code the Local Agent uses to register."""
    user_id = get_jwt_identity()
    # Pairing code: 8 uppercase alphanumeric chars
    code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=8))
    expires = datetime.now(timezone.utc) + timedelta(minutes=10)

    device = Device(
        user_id=user_id,
        device_name='Pending',
        token_hash='pending',
        pairing_code=code,
        pairing_code_expires_at=expires,
        is_paired=False,
    )
    db.session.add(device)
    db.session.commit()

    return jsonify({
        'pairing_code': code,
        'expires_at': expires.isoformat(),
        'device_id': device.id,
        'instructions': (
            'Install the YonderX Local Agent on the target computer, '
            'then run: python agent.py pair --code ' + code +
            ' --server http://<your-server>:5000'
        ),
    }), 201


@devices_bp.route('/<device_id>', methods=['GET'])
@jwt_required()
def get_device(device_id):
    user_id = get_jwt_identity()
    device = _require_device(device_id, user_id)
    if not device:
        return jsonify({'error': 'Device not found'}), 404
    result = device.to_dict()
    result['workspace_roots'] = [r.to_dict() for r in device.workspace_roots.filter_by(is_active=True)]
    return jsonify(result), 200


@devices_bp.route('/<device_id>', methods=['PATCH'])
@jwt_required()
def update_device(device_id):
    user_id = get_jwt_identity()
    device = _require_device(device_id, user_id)
    if not device:
        return jsonify({'error': 'Device not found'}), 404
    data = request.get_json(silent=True) or {}
    if 'device_name' in data:
        name = data['device_name'].strip()
        if name:
            device.device_name = name
    db.session.commit()
    return jsonify(device.to_dict()), 200


@devices_bp.route('/<device_id>/revoke', methods=['POST'])
@jwt_required()
def revoke_device(device_id):
    user_id = get_jwt_identity()
    device = _require_device(device_id, user_id)
    if not device:
        return jsonify({'error': 'Device not found'}), 404
    device.is_revoked = True
    db.session.commit()
    return jsonify({'message': 'Device revoked'}), 200


@devices_bp.route('/<device_id>/workspace-roots', methods=['GET'])
@jwt_required()
def list_roots(device_id):
    user_id = get_jwt_identity()
    device = _require_device(device_id, user_id)
    if not device:
        return jsonify({'error': 'Device not found'}), 404
    roots = device.workspace_roots.filter_by(is_active=True).all()
    return jsonify([r.to_dict() for r in roots]), 200


@devices_bp.route('/<device_id>/workspace-roots', methods=['POST'])
@jwt_required()
def add_root(device_id):
    user_id = get_jwt_identity()
    device = _require_device(device_id, user_id)
    if not device:
        return jsonify({'error': 'Device not found'}), 404
    data = request.get_json(silent=True) or {}
    path = (data.get('path') or '').strip()
    if not path:
        return jsonify({'error': 'Path is required'}), 400
    root = WorkspaceRoot(
        device_id=device_id,
        path=path,
        display_name=data.get('display_name', '').strip() or path,
    )
    db.session.add(root)
    db.session.commit()
    return jsonify(root.to_dict()), 201


@devices_bp.route('/<device_id>/workspace-roots/<root_id>', methods=['DELETE'])
@jwt_required()
def remove_root(device_id, root_id):
    user_id = get_jwt_identity()
    device = _require_device(device_id, user_id)
    if not device:
        return jsonify({'error': 'Device not found'}), 404
    root = db.session.get(WorkspaceRoot, root_id)
    if not root or root.device_id != device_id:
        return jsonify({'error': 'Root not found'}), 404
    root.is_active = False
    db.session.commit()
    return jsonify({'message': 'Workspace root removed'}), 200


# ── Local Agent endpoints ─────────────────────────────────────────────────────

@devices_bp.route('/agent/pair', methods=['POST'])
def agent_pair():
    """Called by the Local Agent to complete pairing."""
    data = request.get_json(silent=True) or {}
    code = (data.get('pairing_code') or '').strip().upper()
    device_name = (data.get('device_name') or 'Unknown Device').strip()
    operating_system = (data.get('operating_system') or '').strip()
    agent_version = (data.get('agent_version') or '').strip()

    if not code:
        return jsonify({'error': 'Pairing code required'}), 400

    now = datetime.now(timezone.utc)
    device = Device.query.filter_by(pairing_code=code, is_paired=False).first()
    if not device:
        return jsonify({'error': 'Invalid pairing code'}), 404
    if device.pairing_code_expires_at and device.pairing_code_expires_at.replace(tzinfo=timezone.utc) < now:
        return jsonify({'error': 'Pairing code expired'}), 410

    # Issue a new device token
    token = secrets.token_urlsafe(48)
    device.token_hash = _hash_token(token)
    device.device_name = device_name
    device.operating_system = operating_system
    device.agent_version = agent_version
    device.is_paired = True
    device.pairing_code = None
    device.pairing_code_expires_at = None
    device.last_heartbeat = now
    db.session.commit()

    return jsonify({'device_token': token, 'device_id': device.id}), 200


@devices_bp.route('/agent/heartbeat', methods=['POST'])
def agent_heartbeat():
    """Called by the Local Agent periodically."""
    auth = request.headers.get('X-Device-Token', '')
    device_id = request.headers.get('X-Device-ID', '')
    if not auth or not device_id:
        return jsonify({'error': 'Missing auth headers'}), 401

    device = db.session.get(Device, device_id)
    if not device or device.is_revoked or not device.is_paired:
        return jsonify({'error': 'Unknown device'}), 401
    if device.token_hash != _hash_token(auth):
        return jsonify({'error': 'Invalid token'}), 401

    data = request.get_json(silent=True) or {}
    device.last_heartbeat = datetime.now(timezone.utc)
    if data.get('agent_version'):
        device.agent_version = data['agent_version']
    commands = list(device.pending_commands or [])
    device.pending_commands = []
    db.session.commit()
    return jsonify({'ok': True, 'commands': commands}), 200


@devices_bp.route('/<device_id>/quota', methods=['GET'])
@jwt_required()
def get_device_quota(device_id):
    user_id = get_jwt_identity()
    device = _require_device(device_id, user_id)
    if not device:
        return jsonify({'error': 'Device not found'}), 404
    provider = request.args.get('provider', 'antigravity')
    quota = DeviceQuota.query.filter_by(device_id=device_id, provider=provider).first()
    if not quota:
        return jsonify({
            'device_id': device_id,
            'provider': provider,
            'groups': [],
            'credits_data': None,
            'credits_error': None,
            'retrieval_error': 'No quota data retrieved yet. Click Refresh while device is online.',
            'refreshed_at': None,
            'freshness': 'unavailable' if device.status == 'online' else 'stale',
            'device_status': device.status,
        }), 200
    return jsonify(quota.to_dict(device.status)), 200


@devices_bp.route('/<device_id>/quota/refresh', methods=['POST'])
@jwt_required()
def request_quota_refresh(device_id):
    user_id = get_jwt_identity()
    device = _require_device(device_id, user_id)
    if not device:
        return jsonify({'error': 'Device not found'}), 404
    if device.status != 'online':
        return jsonify({'error': 'Device is offline. Cannot refresh quota while offline.'}), 409
    cmds = list(device.pending_commands or [])
    if 'refresh_quota' not in cmds:
        cmds.append('refresh_quota')
        device.pending_commands = cmds
        db.session.commit()
    from app import socketio
    socketio.emit('command', {'command': 'refresh_quota'}, room=f'device:{device_id}')
    return jsonify({'ok': True, 'message': 'Quota refresh requested'}), 202


@devices_bp.route('/agent/quota', methods=['POST'])
def agent_report_quota():
    """Called by the Local Agent to report Antigravity quota and credits."""
    auth = request.headers.get('X-Device-Token', '')
    device_id = request.headers.get('X-Device-ID', '')
    if not auth or not device_id:
        return jsonify({'error': 'Missing auth headers'}), 401

    device = db.session.get(Device, device_id)
    if not device or device.is_revoked or not device.is_paired or device.token_hash != _hash_token(auth):
        return jsonify({'error': 'Unauthorized'}), 401

    data = request.get_json(silent=True) or {}
    provider = (data.get('provider') or 'antigravity').strip()

    quota = DeviceQuota.query.filter_by(device_id=device_id, provider=provider).first()
    if not quota:
        quota = DeviceQuota(device_id=device_id, provider=provider)
        db.session.add(quota)

    quota.account_identity = data.get('account_identity')
    if 'groups' in data and data['groups'] is not None:
        quota.groups = data['groups']
    if 'credits_data' in data:
        quota.credits_data = data['credits_data']
    quota.credits_error = data.get('credits_error')
    quota.retrieval_error = data.get('retrieval_error')
    quota.refreshed_at = datetime.now(timezone.utc)
    db.session.commit()
    return jsonify({'ok': True}), 200


@devices_bp.route('/agent/workspace-roots', methods=['POST'])
def agent_sync_workspace_roots():
    """Local Agent syncs its configured workspace root directories to the server."""
    auth = request.headers.get('X-Device-Token', '')
    device_id = request.headers.get('X-Device-ID', '')
    if not auth or not device_id:
        return jsonify({'error': 'Missing auth headers'}), 401

    device = db.session.get(Device, device_id)
    if not device or device.is_revoked or not device.is_paired or device.token_hash != _hash_token(auth):
        return jsonify({'error': 'Unauthorized'}), 401

    data = request.get_json(silent=True) or {}
    paths = [p.strip() for p in (data.get('paths') or []) if p and p.strip()]

    existing = {r.path: r for r in device.workspace_roots.all()}
    for p in paths:
        if p in existing:
            existing[p].is_active = True
        else:
            db.session.add(WorkspaceRoot(device_id=device_id, path=p, display_name=p, is_active=True))

    db.session.commit()
    return jsonify({'ok': True, 'count': len(paths)}), 200
