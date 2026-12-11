from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity
from app import db
from app.models import DeviceAgent, Device

agents_bp = Blueprint('agents', __name__)


def _require_device(device_id, user_id):
    device = db.session.get(Device, device_id)
    if not device or device.user_id != user_id or device.is_revoked:
        return None
    return device


@agents_bp.route('/by-device/<device_id>', methods=['GET'])
@jwt_required()
def agents_by_device(device_id):
    user_id = get_jwt_identity()
    device = _require_device(device_id, user_id)
    if not device:
        return jsonify({'error': 'Device not found'}), 404
    registered = request.args.get('registered_only', 'false').lower() == 'true'
    q = DeviceAgent.query.filter_by(device_id=device_id)
    if registered:
        q = q.filter_by(is_registered=True)
    return jsonify([a.to_dict() for a in q.all()]), 200


@agents_bp.route('/by-device/<device_id>/refresh', methods=['POST'])
@jwt_required()
def refresh_device_agents(device_id):
    user_id = get_jwt_identity()
    device = _require_device(device_id, user_id)
    if not device:
        return jsonify({'error': 'Device not found'}), 404
    if device.status != 'online':
        return jsonify({'error': 'Device is offline. Cannot refresh models while offline.'}), 409
    cmds = list(device.pending_commands or [])
    if 'refresh_models' not in cmds:
        cmds.append('refresh_models')
        device.pending_commands = cmds
        db.session.commit()
    from app import socketio
    socketio.emit('command', {'command': 'refresh_models'}, room=f'device:{device_id}')
    return jsonify({'ok': True, 'message': 'Model refresh requested'}), 202


@agents_bp.route('/<agent_id>/register', methods=['POST'])
@jwt_required()
def register_agent(agent_id):
    user_id = get_jwt_identity()
    agent = db.session.get(DeviceAgent, agent_id)
    if not agent:
        return jsonify({'error': 'Not found'}), 404
    device = _require_device(agent.device_id, user_id)
    if not device:
        return jsonify({'error': 'Forbidden'}), 403
    agent.is_registered = True
    db.session.commit()
    return jsonify(agent.to_dict()), 200


@agents_bp.route('/<agent_id>/unregister', methods=['POST'])
@jwt_required()
def unregister_agent(agent_id):
    user_id = get_jwt_identity()
    agent = db.session.get(DeviceAgent, agent_id)
    if not agent:
        return jsonify({'error': 'Not found'}), 404
    device = _require_device(agent.device_id, user_id)
    if not device:
        return jsonify({'error': 'Forbidden'}), 403
    agent.is_registered = False
    db.session.commit()
    return jsonify(agent.to_dict()), 200


# ── Local Agent: report detected agents ──────────────────────────────────────

@agents_bp.route('/agent/report', methods=['POST'])
def agent_report():
    """Local Agent reports detected agents on the device."""
    from app.api.devices import _hash_token
    auth = request.headers.get('X-Device-Token', '')
    device_id = request.headers.get('X-Device-ID', '')
    if not auth or not device_id:
        return jsonify({'error': 'Missing headers'}), 401

    device = db.session.get(Device, device_id)
    if not device or device.is_revoked or device.token_hash != _hash_token(auth):
        return jsonify({'error': 'Unauthorized'}), 401

    data = request.get_json(silent=True) or {}
    agents_data = data.get('agents', [])

    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)

    for a in agents_data:
        provider = (a.get('provider') or '').strip()
        if not provider:
            continue
        existing = DeviceAgent.query.filter_by(device_id=device_id, provider=provider).first()
        if existing:
            existing.executable_path = a.get('executable_path', existing.executable_path)
            existing.version = a.get('version', existing.version)
            existing.is_detected = True
            existing.capabilities = a.get('capabilities', existing.capabilities)
            if a.get('supported_models') is not None:
                existing.supported_models = a.get('supported_models')
            if a.get('supported_efforts') is not None:
                existing.supported_efforts = a.get('supported_efforts')
            existing.models_refreshed_at = now
            existing.models_error = a.get('models_error')
            existing.display_name = a.get('display_name', existing.display_name)
        else:
            agent = DeviceAgent(
                device_id=device_id,
                provider=provider,
                display_name=a.get('display_name', provider),
                executable_path=a.get('executable_path'),
                version=a.get('version'),
                is_detected=True,
                is_registered=False,
                capabilities=a.get('capabilities', ['plan', 'approval', 'execute']),
                supported_models=a.get('supported_models', []),
                supported_efforts=a.get('supported_efforts', []),
                models_refreshed_at=now,
                models_error=a.get('models_error'),
            )
            db.session.add(agent)

    db.session.commit()
    return jsonify({'ok': True}), 200
