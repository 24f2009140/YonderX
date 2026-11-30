from app import db
from datetime import datetime, timezone
import uuid


def utcnow():
    return datetime.now(timezone.utc)


class User(db.Model):
    __tablename__ = 'users'
    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    username = db.Column(db.String(64), unique=True, nullable=False, index=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)

    devices = db.relationship('Device', backref='user', lazy='dynamic', cascade='all, delete-orphan')
    projects = db.relationship('Project', backref='user', lazy='dynamic', cascade='all, delete-orphan')
    tasks = db.relationship('Task', backref='user', lazy='dynamic', cascade='all, delete-orphan')
    settings = db.relationship('UserSettings', backref='user', uselist=False, cascade='all, delete-orphan')
    notifications = db.relationship('Notification', backref='user', lazy='dynamic', cascade='all, delete-orphan')

    def to_dict(self):
        return {
            'id': self.id,
            'username': self.username,
            'email': self.email,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class Device(db.Model):
    __tablename__ = 'devices'
    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=False, index=True)
    device_name = db.Column(db.String(128), nullable=False)
    operating_system = db.Column(db.String(64))
    agent_version = db.Column(db.String(32))
    # Device authentication: hashed token stored here
    token_hash = db.Column(db.String(255), nullable=False)
    # Pairing
    pairing_code = db.Column(db.String(16), nullable=True)
    pairing_code_expires_at = db.Column(db.DateTime, nullable=True)
    is_paired = db.Column(db.Boolean, default=False)
    last_heartbeat = db.Column(db.DateTime, nullable=True)
    is_revoked = db.Column(db.Boolean, default=False)
    pending_commands = db.Column(db.JSON, default=list)  # e.g. ['refresh_models', 'refresh_quota']
    created_at = db.Column(db.DateTime, default=utcnow)

    project_locations = db.relationship('ProjectLocation', backref='device', lazy='dynamic', cascade='all, delete-orphan')
    workspace_roots = db.relationship('WorkspaceRoot', backref='device', lazy='dynamic', cascade='all, delete-orphan')
    device_agents = db.relationship('DeviceAgent', backref='device', lazy='dynamic', cascade='all, delete-orphan')
    tasks = db.relationship('Task', backref='selected_device', lazy='dynamic', foreign_keys='Task.selected_device_id')

    @property
    def status(self):
        if self.is_revoked:
            return 'revoked'
        if not self.is_paired:
            return 'unpaired'
        if self.last_heartbeat is None:
            return 'offline'
        diff = (utcnow() - self.last_heartbeat.replace(tzinfo=timezone.utc)).total_seconds()
        from config import Config
        if diff <= Config.HEARTBEAT_TIMEOUT_SECONDS:
            return 'online'
        return 'offline'

    def to_dict(self):
        return {
            'id': self.id,
            'device_name': self.device_name,
            'operating_system': self.operating_system,
            'agent_version': self.agent_version,
            'is_paired': self.is_paired,
            'is_revoked': self.is_revoked,
            'last_heartbeat': self.last_heartbeat.isoformat() if self.last_heartbeat else None,
            'status': self.status,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class WorkspaceRoot(db.Model):
    __tablename__ = 'workspace_roots'
    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    device_id = db.Column(db.String(36), db.ForeignKey('devices.id'), nullable=False, index=True)
    path = db.Column(db.String(1024), nullable=False)
    display_name = db.Column(db.String(256))
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'device_id': self.device_id,
            'path': self.path,
            'display_name': self.display_name,
            'is_active': self.is_active,
        }


class Project(db.Model):
    __tablename__ = 'projects'
    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=False, index=True)
    name = db.Column(db.String(256), nullable=False)
    description = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=utcnow)

    locations = db.relationship('ProjectLocation', backref='project', lazy='dynamic', cascade='all, delete-orphan')

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'description': self.description,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class ProjectLocation(db.Model):
    __tablename__ = 'project_locations'
    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = db.Column(db.String(36), db.ForeignKey('projects.id'), nullable=False, index=True)
    device_id = db.Column(db.String(36), db.ForeignKey('devices.id'), nullable=False, index=True)
    absolute_path = db.Column(db.String(1024), nullable=False)
    is_git_repo = db.Column(db.Boolean, default=False)
    last_verified_at = db.Column(db.DateTime, nullable=True)
    # 'ok', 'missing', 'inaccessible', 'unverified'
    path_status = db.Column(db.String(32), default='unverified')
    created_at = db.Column(db.DateTime, default=utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'project_id': self.project_id,
            'device_id': self.device_id,
            'absolute_path': self.absolute_path,
            'is_git_repo': self.is_git_repo,
            'last_verified_at': self.last_verified_at.isoformat() if self.last_verified_at else None,
            'path_status': self.path_status,
            'project_name': self.project.name if self.project else None,
        }


class DeviceAgent(db.Model):
    __tablename__ = 'device_agents'
    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    device_id = db.Column(db.String(36), db.ForeignKey('devices.id'), nullable=False, index=True)
    provider = db.Column(db.String(64), nullable=False)  # e.g. 'antigravity'
    display_name = db.Column(db.String(128))
    executable_path = db.Column(db.String(1024))
    version = db.Column(db.String(64))
    is_detected = db.Column(db.Boolean, default=False)
    is_registered = db.Column(db.Boolean, default=False)
    capabilities = db.Column(db.JSON)      # list of supported modes
    supported_models = db.Column(db.JSON)  # list of {id, name}
    supported_efforts = db.Column(db.JSON) # list of supported --effort values, e.g. ['low','medium','high','xhigh','max']
    models_refreshed_at = db.Column(db.DateTime, nullable=True)
    models_error = db.Column(db.Text, nullable=True)
    config_metadata = db.Column(db.JSON)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'device_id': self.device_id,
            'provider': self.provider,
            'display_name': self.display_name,
            'executable_path': self.executable_path,
            'version': self.version,
            'is_detected': self.is_detected,
            'is_registered': self.is_registered,
            'capabilities': self.capabilities,
            'supported_models': self.supported_models,
            'supported_efforts': self.supported_efforts or [],
            'models_refreshed_at': self.models_refreshed_at.isoformat() if self.models_refreshed_at else None,
            'models_error': self.models_error,
        }


class Task(db.Model):
    __tablename__ = 'tasks'
    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=False, index=True)
    title = db.Column(db.String(256), nullable=False)
    description = db.Column(db.Text, nullable=False)
    additional_instructions = db.Column(db.Text)
    category = db.Column(db.String(64))
    priority = db.Column(db.String(16), default='normal')  # low, normal, high, urgent
    status = db.Column(db.String(32), default='PENDING', index=True)
    # PENDING, QUEUED, CLAIMED, RUNNING, WAITING_FOR_APPROVAL, REVIEW, COMPLETED, FAILED, CANCELLED, PAUSED
    selected_device_id = db.Column(db.String(36), db.ForeignKey('devices.id'), nullable=False)
    project_location_id = db.Column(db.String(36), db.ForeignKey('project_locations.id'), nullable=False)
    selected_agent_id = db.Column(db.String(36), db.ForeignKey('device_agents.id'), nullable=False)
    selected_model = db.Column(db.String(128))
    selected_effort = db.Column(db.String(32), nullable=True)
    execution_mode = db.Column(db.String(32), nullable=False)  # plan, approval, execute
    queue_when_offline = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=utcnow, index=True)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    project_location = db.relationship('ProjectLocation', backref='tasks')
    selected_agent = db.relationship('DeviceAgent', backref='tasks')
    executions = db.relationship('TaskExecution', backref='task', lazy='dynamic', cascade='all, delete-orphan')

    def to_dict(self):
        return {
            'id': self.id,
            'title': self.title,
            'description': self.description,
            'additional_instructions': self.additional_instructions,
            'category': self.category,
            'priority': self.priority,
            'status': self.status,
            'selected_device_id': self.selected_device_id,
            'project_location_id': self.project_location_id,
            'selected_agent_id': self.selected_agent_id,
            'selected_model': self.selected_model,
            'selected_effort': self.selected_effort,
            'execution_mode': self.execution_mode,
            'queue_when_offline': self.queue_when_offline,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
            'project_location': self.project_location.to_dict() if self.project_location else None,
            'selected_agent': self.selected_agent.to_dict() if self.selected_agent else None,
        }


class TaskExecution(db.Model):
    __tablename__ = 'task_executions'
    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    task_id = db.Column(db.String(36), db.ForeignKey('tasks.id'), nullable=False, index=True)
    device_id = db.Column(db.String(36), db.ForeignKey('devices.id'), nullable=False)
    agent_provider = db.Column(db.String(64))
    agent_version = db.Column(db.String(64))
    model = db.Column(db.String(128))
    effort = db.Column(db.String(32), nullable=True)
    execution_mode = db.Column(db.String(32))
    working_directory = db.Column(db.String(1024))
    git_branch = db.Column(db.String(256))
    cli_invocation = db.Column(db.Text)  # sanitised, no secrets
    status = db.Column(db.String(32), default='PENDING')
    started_at = db.Column(db.DateTime, nullable=True)
    completed_at = db.Column(db.DateTime, nullable=True)
    exit_code = db.Column(db.Integer, nullable=True)
    error_message = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow)

    logs = db.relationship('ExecutionLog', backref='execution', lazy='dynamic', cascade='all, delete-orphan')
    events = db.relationship('ExecutionEvent', backref='execution', lazy='dynamic', cascade='all, delete-orphan')

    def to_dict(self):
        return {
            'id': self.id,
            'task_id': self.task_id,
            'device_id': self.device_id,
            'agent_provider': self.agent_provider,
            'agent_version': self.agent_version,
            'model': self.model,
            'effort': self.effort,
            'execution_mode': self.execution_mode,
            'working_directory': self.working_directory,
            'git_branch': self.git_branch,
            'cli_invocation': self.cli_invocation,
            'status': self.status,
            'started_at': self.started_at.isoformat() if self.started_at else None,
            'completed_at': self.completed_at.isoformat() if self.completed_at else None,
            'exit_code': self.exit_code,
            'error_message': self.error_message,
        }


class ExecutionLog(db.Model):
    __tablename__ = 'execution_logs'
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    execution_id = db.Column(db.String(36), db.ForeignKey('task_executions.id'), nullable=False, index=True)
    stream_type = db.Column(db.String(16))  # stdout, stderr, system
    content = db.Column(db.Text)
    timestamp = db.Column(db.DateTime, default=utcnow)


class ExecutionEvent(db.Model):
    __tablename__ = 'execution_events'
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    execution_id = db.Column(db.String(36), db.ForeignKey('task_executions.id'), nullable=False, index=True)
    event_type = db.Column(db.String(64))
    event_data = db.Column(db.JSON)
    timestamp = db.Column(db.DateTime, default=utcnow)


class UserSettings(db.Model):
    __tablename__ = 'user_settings'
    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=False, unique=True)
    theme = db.Column(db.String(16), default='dark')  # dark, light, system
    default_execution_mode = db.Column(db.String(16), default='plan')
    preferences = db.Column(db.JSON, default=dict)

    def to_dict(self):
        return {
            'theme': self.theme,
            'default_execution_mode': self.default_execution_mode,
            'preferences': self.preferences or {},
        }


class Notification(db.Model):
    __tablename__ = 'notifications'
    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String(36), db.ForeignKey('users.id'), nullable=False, index=True)
    event_type = db.Column(db.String(64))
    title = db.Column(db.String(256))
    body = db.Column(db.Text)
    task_id = db.Column(db.String(36), nullable=True)
    is_read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'event_type': self.event_type,
            'title': self.title,
            'body': self.body,
            'task_id': self.task_id,
            'is_read': self.is_read,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class DeviceQuota(db.Model):
    __tablename__ = 'device_quotas'
    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    device_id = db.Column(db.String(36), db.ForeignKey('devices.id'), nullable=False, index=True)
    provider = db.Column(db.String(64), nullable=False, default='antigravity')
    account_identity = db.Column(db.String(256), nullable=True)
    # groups: list of quota pools returned by CLI:
    # [{name, description, buckets: [{id, name, description, window, remaining_fraction, reset_time, disabled}]}]
    groups = db.Column(db.JSON, nullable=True)
    credits_data = db.Column(db.JSON, nullable=True)
    credits_error = db.Column(db.Text, nullable=True)
    retrieval_error = db.Column(db.Text, nullable=True)
    refreshed_at = db.Column(db.DateTime, nullable=True)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    device = db.relationship('Device', backref=db.backref('quotas', lazy='dynamic', cascade='all, delete-orphan'))

    def freshness(self, device_status: str) -> str:
        if device_status != 'online':
            return 'stale'
        if self.retrieval_error and not self.groups:
            return 'error'
        if not self.refreshed_at:
            return 'unavailable'
        age_sec = (utcnow() - self.refreshed_at.replace(tzinfo=timezone.utc)).total_seconds()
        return 'live' if age_sec <= 900 else 'cached'

    def to_dict(self, device_status: str = 'offline'):
        return {
            'id': self.id,
            'device_id': self.device_id,
            'provider': self.provider,
            'account_identity': self.account_identity,
            'groups': self.groups or [],
            'credits_data': self.credits_data,
            'credits_error': self.credits_error,
            'retrieval_error': self.retrieval_error,
            'refreshed_at': self.refreshed_at.isoformat() if self.refreshed_at else None,
            'freshness': self.freshness(device_status),
            'device_status': device_status,
        }
