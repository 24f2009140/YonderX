from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity
from app import db
from app.models import Project, ProjectLocation, Device

projects_bp = Blueprint('projects', __name__)


def _require_device(device_id, user_id):
    device = db.session.get(Device, device_id)
    if not device or device.user_id != user_id or device.is_revoked:
        return None
    return device


@projects_bp.route('/', methods=['GET'])
@jwt_required()
def list_projects():
    user_id = get_jwt_identity()
    projects = Project.query.filter_by(user_id=user_id).all()
    return jsonify([p.to_dict() for p in projects]), 200


@projects_bp.route('/', methods=['POST'])
@jwt_required()
def create_project():
    user_id = get_jwt_identity()
    data = request.get_json(silent=True) or {}
    name = (data.get('name') or '').strip()
    if not name:
        return jsonify({'error': 'Project name required'}), 400
    project = Project(user_id=user_id, name=name, description=data.get('description', '').strip())
    db.session.add(project)
    db.session.commit()
    return jsonify(project.to_dict()), 201


@projects_bp.route('/<project_id>', methods=['GET'])
@jwt_required()
def get_project(project_id):
    user_id = get_jwt_identity()
    project = db.session.get(Project, project_id)
    if not project or project.user_id != user_id:
        return jsonify({'error': 'Not found'}), 404
    result = project.to_dict()
    result['locations'] = [loc.to_dict() for loc in project.locations.all()]
    return jsonify(result), 200


@projects_bp.route('/by-device/<device_id>', methods=['GET'])
@jwt_required()
def projects_by_device(device_id):
    """Return all project locations registered on a specific device."""
    user_id = get_jwt_identity()
    device = _require_device(device_id, user_id)
    if not device:
        return jsonify({'error': 'Device not found'}), 404
    locations = ProjectLocation.query.filter_by(device_id=device_id).all()
    return jsonify([loc.to_dict() for loc in locations]), 200


@projects_bp.route('/locations', methods=['POST'])
@jwt_required()
def add_location():
    """Register a directory on a device as a project location."""
    user_id = get_jwt_identity()
    data = request.get_json(silent=True) or {}

    device_id = data.get('device_id')
    absolute_path = (data.get('absolute_path') or '').strip()
    project_id = data.get('project_id')  # may be None → auto-create project

    if not device_id or not absolute_path:
        return jsonify({'error': 'device_id and absolute_path are required'}), 400

    device = _require_device(device_id, user_id)
    if not device:
        return jsonify({'error': 'Device not found'}), 404

    if project_id:
        project = db.session.get(Project, project_id)
        if not project or project.user_id != user_id:
            return jsonify({'error': 'Project not found'}), 404
    else:
        # Create a new logical project from the directory name
        name = data.get('project_name') or absolute_path.split('\\')[-1] or absolute_path.split('/')[-1]
        project = Project(user_id=user_id, name=name.strip())
        db.session.add(project)
        db.session.flush()

    # Prevent duplicate registration
    existing = ProjectLocation.query.filter_by(
        project_id=project.id, device_id=device_id, absolute_path=absolute_path
    ).first()
    if existing:
        return jsonify({'error': 'Location already registered', 'location': existing.to_dict()}), 409

    location = ProjectLocation(
        project_id=project.id,
        device_id=device_id,
        absolute_path=absolute_path,
        is_git_repo=bool(data.get('is_git_repo', False)),
    )
    db.session.add(location)
    db.session.commit()
    return jsonify(location.to_dict()), 201


@projects_bp.route('/locations/<location_id>', methods=['DELETE'])
@jwt_required()
def remove_location(location_id):
    """Remove a project location registration (does not delete files)."""
    user_id = get_jwt_identity()
    loc = db.session.get(ProjectLocation, location_id)
    if not loc:
        return jsonify({'error': 'Not found'}), 404
    if loc.project.user_id != user_id:
        return jsonify({'error': 'Forbidden'}), 403
    db.session.delete(loc)
    db.session.commit()
    return jsonify({'message': 'Location removed'}), 200


@projects_bp.route('/locations/<location_id>/status', methods=['PATCH'])
def update_location_status(location_id):
    """Called by the Local Agent to report directory health."""
    from app.api.devices import _hash_token
    import hashlib
    auth = request.headers.get('X-Device-Token', '')
    device_id = request.headers.get('X-Device-ID', '')

    loc = db.session.get(ProjectLocation, location_id)
    if not loc or loc.device_id != device_id:
        return jsonify({'error': 'Not found'}), 404

    from app.models import Device
    device = db.session.get(Device, device_id)
    if not device or device.token_hash != _hash_token(auth):
        return jsonify({'error': 'Unauthorized'}), 401

    data = request.get_json(silent=True) or {}
    from datetime import datetime, timezone
    loc.path_status = data.get('status', 'ok')
    loc.is_git_repo = bool(data.get('is_git_repo', loc.is_git_repo))
    loc.last_verified_at = datetime.now(timezone.utc)
    db.session.commit()
    return jsonify({'ok': True}), 200
