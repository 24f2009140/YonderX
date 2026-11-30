from app import create_app, socketio
from app.core import socket_events  # noqa: F401 — registers handlers
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))

app = create_app()


def _ensure_columns(db):
    """Add new columns to existing SQLite tables if missing."""
    from sqlalchemy import inspect, text
    inspector = inspect(db.engine)
    migrations = {
        'devices': [('pending_commands', 'JSON')],
        'device_agents': [
            ('supported_efforts', 'JSON'),
            ('models_refreshed_at', 'DATETIME'),
            ('models_error', 'TEXT'),
        ],
        'tasks': [('selected_effort', 'VARCHAR(32)')],
        'task_executions': [('effort', 'VARCHAR(32)')],
    }
    with db.engine.connect() as conn:
        for table, cols in migrations.items():
            if not inspector.has_table(table):
                continue
            existing = {c['name'] for c in inspector.get_columns(table)}
            for col_name, col_type in cols:
                if col_name not in existing:
                    conn.execute(text(f'ALTER TABLE {table} ADD COLUMN {col_name} {col_type}'))
        conn.commit()


if __name__ == '__main__':
    with app.app_context():
        from app import db
        db.create_all()
        _ensure_columns(db)
    host = app.config.get('HOST', '0.0.0.0')
    port = app.config.get('PORT', 5000)
    print(f'YonderX Backend starting on http://{host}:{port}')
    socketio.run(app, host=host, port=port, debug=app.config.get('FLASK_DEBUG', False), allow_unsafe_werkzeug=True)
