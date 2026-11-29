"""SocketIO event handlers — room management for per-user notifications."""
from flask_socketio import join_room, leave_room
from flask_jwt_extended import decode_token
from app import socketio
import logging

logger = logging.getLogger(__name__)


@socketio.on('connect')
def on_connect(auth):
    token = (auth or {}).get('token', '')
    if not token:
        return False  # reject
    try:
        data = decode_token(token)
        user_id = data['sub']
        join_room(f'user:{user_id}')
        logger.info(f'Socket connected for user {user_id}')
    except Exception as e:
        logger.warning(f'Socket auth failed: {e}')
        return False


@socketio.on('disconnect')
def on_disconnect():
    pass
