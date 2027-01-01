import os
import traceback
from functools import wraps

import jwt
from jwt.algorithms import ECAlgorithm
from flask import Blueprint, g, jsonify, request

from config import Config
from ..core.database.postgres_db import PostgresDB
from ..core.feature_flags import Viewer
from ..core.notifications import NotificationPreferences

user_settings_bp = Blueprint('user_settings', __name__)


def is_admin(user_id: str | None, email: str | None = None) -> bool:
    """True when the Supabase user id (or email) is on the admin allowlist (see config)."""
    if user_id and user_id in Config.ADMIN_USER_IDS:
        return True
    if email and email.lower() in Config.ADMIN_EMAILS:
        return True
    return False


def require_auth(f):
    """Validate Supabase JWT in Authorization header, set g.user_id on success.

    Supports both ES256 (P-256, set SUPABASE_JWT_PUBLIC_KEY) and
    HS256 (set SUPABASE_JWT_SECRET) — auto-detected from the token header.
    """
    @wraps(f)
    def decorated(*args, **kwargs):
        auth_header = request.headers.get('Authorization', '')
        if not auth_header.startswith('Bearer '):
            return jsonify({'error': 'Missing Authorization header'}), 401
        token = auth_header.split(' ', 1)[1].strip()

        try:
            unverified_header = jwt.get_unverified_header(token)
        except jwt.InvalidTokenError as exc:
            return jsonify({'error': f'Malformed token: {exc}'}), 401

        alg = unverified_header.get('alg', '')

        if alg == 'ES256':
            raw_key = os.getenv('SUPABASE_JWT_PUBLIC_KEY', '')
            if not raw_key:
                return jsonify({'error': 'Server misconfiguration: SUPABASE_JWT_PUBLIC_KEY not set'}), 500
            try:
                key = ECAlgorithm.from_jwk(raw_key)
            except Exception as exc:
                return jsonify({'error': f'Invalid SUPABASE_JWT_PUBLIC_KEY: {exc}'}), 500
            algorithms = ['ES256']
        elif alg == 'HS256':
            key = os.getenv('SUPABASE_JWT_SECRET', '')
            if not key:
                return jsonify({'error': 'Server misconfiguration: SUPABASE_JWT_SECRET not set'}), 500
            algorithms = ['HS256']
        else:
            return jsonify({'error': f'Unsupported JWT algorithm: {alg}'}), 401

        try:
            payload = jwt.decode(
                token,
                key,
                algorithms=algorithms,
                audience='authenticated',
                options={'verify_exp': True},
            )
        except jwt.ExpiredSignatureError:
            return jsonify({'error': 'Token expired'}), 401
        except jwt.InvalidTokenError as exc:
            return jsonify({'error': f'Invalid token: {exc}'}), 401

        user_id = payload.get('sub')
        if not user_id:
            return jsonify({'error': 'Token missing sub claim'}), 401
        g.user_id = user_id
        g.user_email = payload.get('email')
        g.is_admin = is_admin(user_id, g.user_email)
        return f(*args, **kwargs)
    return decorated


def require_admin(f):
    """Like require_auth, but 403s unless the caller is on the admin allowlist."""
    @wraps(f)
    @require_auth
    def decorated(*args, **kwargs):
        if not getattr(g, 'is_admin', False):
            return jsonify({'error': 'Admin access required'}), 403
        return f(*args, **kwargs)
    return decorated


def optional_user_id() -> str | None:
    """Return the verified user_id from the JWT if present and valid, else None.

    Use this on endpoints that work anonymously but want to attribute actions
    to a logged-in user. Never trust user_id from the request body/params.
    """
    return optional_viewer().user_id


def optional_viewer() -> Viewer:
    """Who's asking, signed out when there's no valid JWT. See `optional_user_id`."""
    claims = _optional_claims() or {}
    user_id = claims.get('sub') or None
    return Viewer(user_id=user_id, is_admin=bool(user_id) and is_admin(user_id, claims.get('email')))


def _optional_claims() -> dict | None:
    """The verified JWT's claims, or None when it's missing or invalid."""
    auth_header = request.headers.get('Authorization', '')
    if not auth_header.startswith('Bearer '):
        return None
    token = auth_header.split(' ', 1)[1].strip()
    try:
        unverified_header = jwt.get_unverified_header(token)
    except jwt.InvalidTokenError:
        return None

    alg = unverified_header.get('alg', '')
    try:
        if alg == 'ES256':
            raw_key = os.getenv('SUPABASE_JWT_PUBLIC_KEY', '')
            if not raw_key:
                return None
            key = ECAlgorithm.from_jwk(raw_key)
            algorithms = ['ES256']
        elif alg == 'HS256':
            key = os.getenv('SUPABASE_JWT_SECRET', '')
            if not key:
                return None
            algorithms = ['HS256']
        else:
            return None

        return jwt.decode(
            token,
            key,
            algorithms=algorithms,
            audience='authenticated',
            options={'verify_exp': True},
        )
    except jwt.InvalidTokenError:
        return None


@user_settings_bp.route('/user/settings', methods=['GET'])
@require_auth
def get_user_settings():
    try:
        with PostgresDB() as db:
            settings = db.get_user_settings(g.user_id)
        return jsonify({**(settings or {}), 'is_admin': bool(getattr(g, 'is_admin', False))}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@user_settings_bp.route('/user/settings', methods=['PUT'])
@require_auth
def upsert_user_settings():
    try:
        payload = request.get_json(silent=True)
        if not payload or not isinstance(payload, dict):
            return jsonify({'error': 'Request body must be a JSON object'}), 400
        if 'notification_prefs' in payload:
            prefs = NotificationPreferences.clean(payload['notification_prefs'])
            if prefs is None:
                return jsonify({'error': 'notification_prefs must be an object'}), 400
            payload = {**payload, 'notification_prefs': prefs}
        with PostgresDB() as db:
            db.upsert_user_settings(g.user_id, payload)
        return jsonify({'success': True}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@user_settings_bp.route('/user/quick_filters', methods=['GET'])
@require_auth
def get_quick_filters():
    source = request.args.get('source', '').upper()
    if not source:
        return jsonify({'error': 'source query param is required'}), 400
    try:
        with PostgresDB() as db:
            filters = db.get_user_quick_filters(g.user_id, source)
        return jsonify(filters), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@user_settings_bp.route('/user/quick_filters', methods=['POST'])
@require_auth
def create_quick_filter():
    payload = request.get_json(silent=True)
    if not payload or not isinstance(payload, dict):
        return jsonify({'error': 'Request body must be a JSON object'}), 400
    id_ = payload.get('id')
    source = (payload.get('source') or '').upper()
    name = payload.get('name')
    filters = payload.get('filters')
    if not all([id_, source, name, isinstance(filters, dict)]):
        return jsonify({'error': 'id, source, name, and filters are required'}), 400
    try:
        with PostgresDB() as db:
            db.create_user_quick_filter(g.user_id, id_, source, name, filters)
        return jsonify({'success': True}), 201
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@user_settings_bp.route('/user/quick_filters/<filter_id>', methods=['PATCH'])
@require_auth
def update_quick_filter(filter_id: str):
    payload = request.get_json(silent=True)
    if not payload or not isinstance(payload, dict):
        return jsonify({'error': 'Request body must be a JSON object'}), 400
    name = payload.get('name')
    filters = payload.get('filters')
    if name is not None and not isinstance(name, str):
        return jsonify({'error': 'name must be a string'}), 400
    if filters is not None and not isinstance(filters, dict):
        return jsonify({'error': 'filters must be an object'}), 400
    if name is None and filters is None:
        return jsonify({'error': 'name or filters is required'}), 400
    try:
        with PostgresDB() as db:
            updated = db.update_user_quick_filter(g.user_id, filter_id, name=name, filters=filters)
        if not updated:
            return jsonify({'error': 'Not found'}), 404
        return jsonify({'success': True}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@user_settings_bp.route('/user/quick_filters/<filter_id>', methods=['DELETE'])
@require_auth
def delete_quick_filter(filter_id: str):
    try:
        with PostgresDB() as db:
            deleted = db.delete_user_quick_filter(g.user_id, filter_id)
        if not deleted:
            return jsonify({'error': 'Not found'}), 404
        return jsonify({'success': True}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500
