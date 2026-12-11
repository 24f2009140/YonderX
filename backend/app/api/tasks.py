from flask import Blueprint, request, jsonify, Response, stream_with_context
from flask_jwt_extended import jwt_required, get_jwt_identity
from app import db
from app.models import Task, TaskExecution, ExecutionLog, ExecutionEvent, ProjectLocation, DeviceAgent, Device, Notification
from app.core.notifications import emit_notification
from datetime import datetime, timezone
import json

tasks_bp = Blueprint('tasks', __name__)

VALID_STATUSES = {
    'PENDING', 'QUEUED', 'CLAIMED', 'RUNNING',
    'WAITING_FOR_APPROVAL', 'REVIEW', 'COMPLETED',
    'FAILED', 'CANCELLED', 'PAUSED'
}
VALID_MODES = {'plan', 'approval', 'execute'}
VALID_PRIORITIES = {'low', 'normal', 'high', 'urgent'}


def _require_task(task_id, user_id):
    task = db.session.get(Task, task_id)
    if not task or task.user_id != user_id:
        return None
    return task


@tasks_bp.route('/', methods=['GET'])
@jwt_required()
def list_tasks():
    user_id = get_jwt_identity()
    q = Task.query.filter_by(user_id=user_id)
    status = request.args.get('status')
    device_id = request.args.get('device_id')
    if status and status in VALID_STATUSES:
        q = q.filter_by(status=status)
    if device_id:
        q = q.filter_by(selected_device_id=device_id)
    tasks = q.order_by(Task.created_at.desc()).all()
    return jsonify([t.to_dict() for t in tasks]), 200


@tasks_bp.route('/', methods=['POST'])
@jwt_required()
def create_task():
    user_id = get_jwt_identity()
    data = request.get_json(silent=True) or {}

    title = (data.get('title') or '').strip()
    description = (data.get('description') or '').strip()
    device_id = data.get('selected_device_id')
    location_id = data.get('project_location_id')
    agent_id = data.get('selected_agent_id')
    mode = (data.get('execution_mode') or 'plan').lower()
    model = (data.get('selected_model') or '').strip()
    effort = (data.get('selected_effort') or '').strip() or None

    if not title:
        return jsonify({'error': 'Title required'}), 400
    if not description:
        return jsonify({'error': 'Description required'}), 400
    if mode not in VALID_MODES:
        return jsonify({'error': f'execution_mode must be one of {list(VALID_MODES)}'}), 400

    # Validate relations
    device = db.session.get(Device, device_id)
    if not device or device.user_id != user_id or device.is_revoked:
        return jsonify({'error': 'Invalid device'}), 400

    location = db.session.get(ProjectLocation, location_id)
    if not location or location.device_id != device_id:
        return jsonify({'error': 'Invalid project location for this device'}), 400

    agent = db.session.get(DeviceAgent, agent_id)
    if not agent or agent.device_id != device_id or not agent.is_registered:
        return jsonify({'error': 'Agent not registered on this device'}), 400

    if effort:
        supported_efforts = agent.supported_efforts or []
        if supported_efforts and effort not in supported_efforts:
            return jsonify({'error': f'Unsupported effort "{effort}". Supported: {supported_efforts}'}), 400

    queue_when_offline = bool(data.get('queue_when_offline', False))
    is_online = device.status == 'online'

    if not is_online and not queue_when_offline:
        return jsonify({
            'error': 'Device is offline. Set queue_when_offline=true to queue the task.',
            'device_status': device.status,
        }), 409

    initial_status = 'QUEUED' if (not is_online and queue_when_offline) else 'PENDING'

    task = Task(
        user_id=user_id,
        title=title,
        description=description,
        additional_instructions=(data.get('additional_instructions') or '').strip(),
        category=(data.get('category') or '').strip(),
        priority=data.get('priority', 'normal') if data.get('priority') in VALID_PRIORITIES else 'normal',
        status=initial_status,
        selected_device_id=device_id,
        project_location_id=location_id,
        selected_agent_id=agent_id,
        selected_model=model or None,
        selected_effort=effort,
        execution_mode=mode,
        queue_when_offline=queue_when_offline,
    )
    db.session.add(task)
    db.session.commit()

    emit_notification(user_id, 'task_accepted', f'Task "{title}" accepted', task_id=task.id)
    if task.status == 'PENDING':
        from app import socketio
        socketio.emit('new_task', task.to_dict(), room=f'device:{device_id}')
    return jsonify(task.to_dict()), 201


@tasks_bp.route('/<task_id>', methods=['GET'])
@jwt_required()
def get_task(task_id):
    user_id = get_jwt_identity()
    task = _require_task(task_id, user_id)
    if not task:
        return jsonify({'error': 'Not found'}), 404
    result = task.to_dict()
    result['executions'] = [e.to_dict() for e in task.executions.order_by(TaskExecution.created_at.desc()).all()]
    return jsonify(result), 200


@tasks_bp.route('/<task_id>/cancel', methods=['POST'])
@jwt_required()
def cancel_task(task_id):
    user_id = get_jwt_identity()
    task = _require_task(task_id, user_id)
    if not task:
        return jsonify({'error': 'Not found'}), 404
    if task.status in {'COMPLETED', 'FAILED', 'CANCELLED'}:
        return jsonify({'error': f'Cannot cancel a task in status {task.status}'}), 400
    task.status = 'CANCELLED'
    db.session.commit()
    return jsonify({'message': 'Task cancelled', 'task': task.to_dict()}), 200


@tasks_bp.route('/<task_id>/retry', methods=['POST'])
@jwt_required()
def retry_task(task_id):
    user_id = get_jwt_identity()
    task = _require_task(task_id, user_id)
    if not task:
        return jsonify({'error': 'Not found'}), 404
    if task.status not in {'FAILED', 'CANCELLED'}:
        return jsonify({'error': 'Only failed or cancelled tasks can be retried'}), 400
    task.status = 'PENDING'
    task.updated_at = datetime.now(timezone.utc)
    db.session.commit()
    from app import socketio
    socketio.emit('new_task', task.to_dict(), room=f'device:{task.selected_device_id}')
    return jsonify(task.to_dict()), 200


# ── Local Agent task endpoints ────────────────────────────────────────────────

def _auth_device(request):
    auth = request.headers.get('X-Device-Token', '')
    device_id = request.headers.get('X-Device-ID', '')
    if not auth or not device_id:
        return None
    from app.api.devices import _hash_token
    device = db.session.get(Device, device_id)
    if not device or device.is_revoked or device.token_hash != _hash_token(auth):
        return None
    return device


@tasks_bp.route('/agent/pending', methods=['GET'])
def agent_get_pending():
    """Local Agent polls for PENDING tasks assigned to its device."""
    device = _auth_device(request)
    if not device:
        return jsonify({'error': 'Unauthorized'}), 401
    tasks = Task.query.filter_by(selected_device_id=device.id, status='PENDING').all()
    return jsonify([t.to_dict() for t in tasks]), 200


@tasks_bp.route('/agent/<task_id>/claim', methods=['POST'])
def agent_claim_task(task_id):
    """Atomic claim: sets PENDING → CLAIMED. Only one agent can claim."""
    device = _auth_device(request)
    if not device:
        return jsonify({'error': 'Unauthorized'}), 401

    # Atomic: only claim if still PENDING
    task = db.session.get(Task, task_id)
    if not task or task.selected_device_id != device.id:
        return jsonify({'error': 'Not found'}), 404
    if task.status != 'PENDING':
        return jsonify({'error': f'Task is {task.status}, cannot claim'}), 409

    task.status = 'CLAIMED'
    task.updated_at = datetime.now(timezone.utc)

    # Create execution record
    execution = TaskExecution(
        task_id=task.id,
        device_id=device.id,
        agent_provider=task.selected_agent.provider if task.selected_agent else '',
        model=task.selected_model,
        effort=task.selected_effort,
        execution_mode=task.execution_mode,
        working_directory=task.project_location.absolute_path if task.project_location else '',
        status='CLAIMED',
    )
    db.session.add(execution)
    db.session.commit()

    return jsonify({'task': task.to_dict(), 'execution_id': execution.id}), 200


@tasks_bp.route('/agent/<task_id>/status', methods=['PATCH'])
def agent_update_status(task_id):
    """Local Agent reports execution progress."""
    device = _auth_device(request)
    if not device:
        return jsonify({'error': 'Unauthorized'}), 401

    task = db.session.get(Task, task_id)
    if not task or task.selected_device_id != device.id:
        return jsonify({'error': 'Not found'}), 404

    data = request.get_json(silent=True) or {}
    new_status = data.get('status', '').upper()
    execution_id = data.get('execution_id')

    if new_status and new_status in VALID_STATUSES:
        task.status = new_status
        task.updated_at = datetime.now(timezone.utc)

    if execution_id:
        execution = db.session.get(TaskExecution, execution_id)
        if execution and execution.task_id == task_id:
            if new_status:
                execution.status = new_status
            if new_status == 'RUNNING' and not execution.started_at:
                execution.started_at = datetime.now(timezone.utc)
            if new_status in {'COMPLETED', 'FAILED', 'CANCELLED'}:
                execution.completed_at = datetime.now(timezone.utc)
            if 'exit_code' in data:
                execution.exit_code = data['exit_code']
            if 'error_message' in data:
                execution.error_message = data['error_message']
            if 'git_branch' in data:
                execution.git_branch = data['git_branch']
            if 'cli_invocation' in data:
                execution.cli_invocation = data['cli_invocation']

    db.session.commit()

    # Emit notification for key transitions
    notify_map = {
        'RUNNING': ('task_started', f'Task "{task.title}" started'),
        'WAITING_FOR_APPROVAL': ('task_approval_needed', f'Task "{task.title}" needs your approval'),
        'COMPLETED': ('task_completed', f'Task "{task.title}" completed'),
        'FAILED': ('task_failed', f'Task "{task.title}" failed'),
    }
    if new_status in notify_map:
        event_type, msg = notify_map[new_status]
        emit_notification(task.user_id, event_type, msg, task_id=task.id)

    return jsonify({'ok': True}), 200


@tasks_bp.route('/agent/<task_id>/logs', methods=['POST'])
def agent_append_logs(task_id):
    """Local Agent streams execution log chunks."""
    device = _auth_device(request)
    if not device:
        return jsonify({'error': 'Unauthorized'}), 401

    task = db.session.get(Task, task_id)
    if not task or task.selected_device_id != device.id:
        return jsonify({'error': 'Not found'}), 404

    data = request.get_json(silent=True) or {}
    execution_id = data.get('execution_id')
    entries = data.get('logs', [])

    if not execution_id or not entries:
        return jsonify({'error': 'execution_id and logs required'}), 400

    execution = db.session.get(TaskExecution, execution_id)
    if not execution or execution.task_id != task_id:
        return jsonify({'error': 'Execution not found'}), 404

    for entry in entries:
        log = ExecutionLog(
            execution_id=execution_id,
            stream_type=entry.get('stream_type', 'stdout'),
            content=entry.get('content', ''),
        )
        db.session.add(log)

    db.session.commit()
    return jsonify({'ok': True}), 200


@tasks_bp.route('/<task_id>/logs', methods=['GET'])
@jwt_required()
def get_logs(task_id):
    user_id = get_jwt_identity()
    task = _require_task(task_id, user_id)
    if not task:
        return jsonify({'error': 'Not found'}), 404

    execution_id = request.args.get('execution_id')
    if execution_id:
        execution = db.session.get(TaskExecution, execution_id)
        if not execution or execution.task_id != task_id:
            return jsonify({'error': 'Execution not found'}), 404
        logs = execution.logs.order_by(ExecutionLog.timestamp).all()
    else:
        # Latest execution
        execution = task.executions.order_by(TaskExecution.created_at.desc()).first()
        logs = execution.logs.order_by(ExecutionLog.timestamp).all() if execution else []

    return jsonify([{
        'stream_type': l.stream_type,
        'content': l.content,
        'timestamp': l.timestamp.isoformat() if l.timestamp else None,
    } for l in logs]), 200
