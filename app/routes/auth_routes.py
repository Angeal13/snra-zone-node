# zone_node/app/routes/auth_routes.py
import jwt
from datetime import datetime, timedelta
from functools import wraps
from flask import Blueprint, request, jsonify, g, current_app
from ..models import db, LocalUser

auth_bp = Blueprint('auth', __name__, url_prefix='/api/auth')

ROLES = ['school_viewer', 'grade_staff', 'zone_admin']
ROLE_LEVEL = {r: i for i, r in enumerate(ROLES)}


def generate_token(user):
    payload = {
        'sub':       user.id,
        'username':  user.username,
        'role':      user.role,
        'school_id': user.school_id,
        'exp':       datetime.utcnow() + timedelta(hours=8),
    }
    return jwt.encode(payload, current_app.config['JWT_SECRET_KEY'], algorithm='HS256')


def get_current_user():
    auth = request.headers.get('Authorization', '')
    if not auth.startswith('Bearer '):
        return None
    try:
        payload = jwt.decode(
            auth[7:], current_app.config['JWT_SECRET_KEY'], algorithms=['HS256']
        )
        user = LocalUser.query.get(payload['sub'])
        if user and user.is_active:
            return user
    except Exception:
        pass
    return None


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        user = get_current_user()
        if not user:
            return jsonify({'error': 'Authentication required'}), 401
        g.current_user = user
        return f(*args, **kwargs)
    return decorated


def role_required(minimum_role):
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            user = get_current_user()
            if not user:
                return jsonify({'error': 'Authentication required'}), 401
            if ROLE_LEVEL.get(user.role, -1) < ROLE_LEVEL.get(minimum_role, 999):
                return jsonify({'error': f'Requires role: {minimum_role}'}), 403
            g.current_user = user
            return f(*args, **kwargs)
        return decorated
    return decorator


@auth_bp.route('/login', methods=['POST'])
def login():
    data = request.get_json()
    user = LocalUser.query.filter(
        (LocalUser.username == data.get('username')) |
        (LocalUser.email    == data.get('username'))
    ).first()
    if not user or not user.check_password(data.get('password', '')):
        return jsonify({'error': 'Invalid credentials'}), 401
    if not user.is_active:
        return jsonify({'error': 'Account disabled'}), 401
    user.last_login_at = datetime.utcnow()
    db.session.commit()
    return jsonify({'token': generate_token(user), 'user': user.to_dict()}), 200


@auth_bp.route('/me', methods=['GET'])
@login_required
def me():
    return jsonify(g.current_user.to_dict()), 200


@auth_bp.route('/change-password', methods=['POST'])
@login_required
def change_password():
    data   = request.get_json()
    old_pw = data.get('old_password')
    new_pw = data.get('new_password')
    if not old_pw or not new_pw:
        return jsonify({'error': 'old_password and new_password required'}), 400
    if not g.current_user.check_password(old_pw):
        return jsonify({'error': 'Current password incorrect'}), 401
    if len(new_pw) < 8:
        return jsonify({'error': 'Password must be at least 8 characters'}), 400
    g.current_user.set_password(new_pw)
    db.session.commit()
    return jsonify({'message': 'Password updated'}), 200
