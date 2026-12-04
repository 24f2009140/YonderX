from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_jwt_extended import JWTManager
from flask_cors import CORS
from flask_socketio import SocketIO

db = SQLAlchemy()
migrate = Migrate()
jwt = JWTManager()
socketio = SocketIO(cors_allowed_origins="*", async_mode='threading')


def create_app(config_object=None):
    app = Flask(__name__, static_folder='../../frontend/static', template_folder='../../frontend/templates')

    if config_object is None:
        from config import Config
        config_object = Config

    app.config.from_object(config_object)

    db.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)
    CORS(app, resources={r"/api/*": {"origins": "*"}})
    socketio.init_app(app)

    # Register blueprints
    from app.api.auth import auth_bp
    from app.api.devices import devices_bp
    from app.api.projects import projects_bp
    from app.api.tasks import tasks_bp
    from app.api.agents import agents_bp
    from app.api.notifications import notifications_bp
    from app.api.frontend import frontend_bp

    app.register_blueprint(auth_bp, url_prefix='/api/auth')
    app.register_blueprint(devices_bp, url_prefix='/api/devices')
    app.register_blueprint(projects_bp, url_prefix='/api/projects')
    app.register_blueprint(tasks_bp, url_prefix='/api/tasks')
    app.register_blueprint(agents_bp, url_prefix='/api/agents')
    app.register_blueprint(notifications_bp, url_prefix='/api/notifications')
    app.register_blueprint(frontend_bp)

    return app
