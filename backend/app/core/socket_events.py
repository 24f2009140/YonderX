"""SocketIO event handlers — user notifications and persistent outbound device channels."""
from flask import request
from flask_socketio import join_room
from flask_jwt_extended import decode_token
from app import socketio, db
from datetime import datetime, timezone
import hashlib
import logging

logger = logging.getLogger(__name__)

# Active WebSocket connections per device_id: {device_id: set(sid)}
connected_devices: dict[str, set[str]] = {}
_sid_to_device: dict[str, str] = {}


def is_device_ws_connected(device_id: str) -> bool:
    return bool(connected_devices.get(device_id))


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@socketio.on('connect')
def on_connect(auth):
    auth = auth or {}

    # 1. Local Agent device connection
    device_id = auth.get('device_id')
    device_token = auth.get('device_token')
    if device_id and device_token:
        from app.models import Device, Task
        device = db.session.get(Device, device_id)
        if not device or device.is_revoked or not device.is_paired or device.token_hash != _hash_token(device_token):
            logger.warning(f'Device socket auth failed for {device_id}')
            return False

        sid = request.sid
        connected_devices.setdefault(device_id, set()).add(sid)
        _sid_to_device[sid] = device_id
        join_room(f'device:{device_id}')

        device.last_heartbeat = datetime.now(timezone.utc)
        # Promote any QUEUED tasks for this device now that it is online
        queued = Task.query.filter_by(selected_device_id=device_id, status='QUEUED').all()
        for t in queued:
            t.status = 'PENDING'
        db.session.commit()

        logger.info(f'Device connected via WebSocket: {device.device_name} ({device_id})')

        # Push any pending tasks immediately
        pending = Task.query.filter_by(selected_device_id=device_id, status='PENDING').all()
        for t in pending:
            socketio.emit('new_task', t.to_dict(), room=sid)
        return

    # 2. Browser user connection
    token = auth.get('token', '')
    if not token:
        return False
    try:
        data = decode_token(token)
        user_id = data['sub']
        join_room(f'user:{user_id}')
        logger.info(f'Socket connected for user {user_id}')
    except Exception as e:
        logger.warning(f'Socket auth failed: {e}')
        return False


@socketio.on('agent_ping')
def on_agent_ping(data=None):
    """Quiet WebSocket keepalive from Local Agent — updates last_heartbeat with zero HTTP log spam."""
    sid = request.sid
    device_id = _sid_to_device.get(sid)
    if not device_id:
        return
    from app.models import Device
    device = db.session.get(Device, device_id)
    if device and not device.is_revoked:
        device.last_heartbeat = datetime.now(timezone.utc)
        db.session.commit()


@socketio.on('disconnect')
def on_disconnect():
    sid = request.sid
    device_id = _sid_to_device.pop(sid, None)
    if device_id and device_id in connected_devices:
        connected_devices[device_id].discard(sid)
        if not connected_devices[device_id]:
            connected_devices.pop(device_id, None)
            logger.info(f'Device disconnected from WebSocket: {device_id}')
