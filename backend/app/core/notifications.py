from app import db, socketio
from app.models import Notification


def emit_notification(user_id: str, event_type: str, title: str, body: str = '', task_id: str = None):
    """Persist a notification and push it via SocketIO."""
    n = Notification(
        user_id=user_id,
        event_type=event_type,
        title=title,
        body=body,
        task_id=task_id,
    )
    db.session.add(n)
    db.session.commit()
    # Push to any connected clients in the user's room
    socketio.emit('notification', n.to_dict(), room=f'user:{user_id}')
