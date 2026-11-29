from app import create_app, socketio
from app.core import socket_events  # noqa: F401 — registers handlers
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))

app = create_app()

if __name__ == '__main__':
    with app.app_context():
        from app import db
        db.create_all()
    host = app.config.get('HOST', '0.0.0.0')
    port = app.config.get('PORT', 5000)
    print(f'YonderX Backend starting on http://{host}:{port}')
    socketio.run(app, host=host, port=port, debug=app.config.get('FLASK_DEBUG', False), allow_unsafe_werkzeug=True)
