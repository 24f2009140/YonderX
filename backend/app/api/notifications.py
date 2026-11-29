from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity
from app import db
from app.models import Notification, UserSettings

notifications_bp = Blueprint('notifications', __name__)


@notifications_bp.route('/', methods=['GET'])
@jwt_required()
def list_notifications():
    user_id = get_jwt_identity()
    unread_only = request.args.get('unread', 'false').lower() == 'true'
    q = Notification.query.filter_by(user_id=user_id)
    if unread_only:
        q = q.filter_by(is_read=False)
    notifications = q.order_by(Notification.created_at.desc()).limit(50).all()
    return jsonify([n.to_dict() for n in notifications]), 200


@notifications_bp.route('/<notif_id>/read', methods=['POST'])
@jwt_required()
def mark_read(notif_id):
    user_id = get_jwt_identity()
    n = db.session.get(Notification, notif_id)
    if not n or n.user_id != user_id:
        return jsonify({'error': 'Not found'}), 404
    n.is_read = True
    db.session.commit()
    return jsonify({'ok': True}), 200


@notifications_bp.route('/read-all', methods=['POST'])
@jwt_required()
def mark_all_read():
    user_id = get_jwt_identity()
    Notification.query.filter_by(user_id=user_id, is_read=False).update({'is_read': True})
    db.session.commit()
    return jsonify({'ok': True}), 200


@notifications_bp.route('/settings', methods=['GET', 'PATCH'])
@jwt_required()
def settings():
    user_id = get_jwt_identity()
    s = UserSettings.query.filter_by(user_id=user_id).first()
    if request.method == 'GET':
        return jsonify(s.to_dict() if s else {}), 200
    data = request.get_json(silent=True) or {}
    if s:
        if 'theme' in data:
            s.theme = data['theme']
        if 'default_execution_mode' in data:
            if data['default_execution_mode'] in ('plan', 'approval', 'execute'):
                s.default_execution_mode = data['default_execution_mode']
        if 'preferences' in data:
            s.preferences = data['preferences']
        db.session.commit()
    return jsonify(s.to_dict() if s else {}), 200
