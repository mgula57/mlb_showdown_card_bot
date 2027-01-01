"""Feature flags (`core/feature_flags.py`): what the viewer can use, the admin controls, and the guards
that keep other routes closed to people who don't have a feature."""

import traceback
from functools import wraps

from flask import Blueprint, g, jsonify, request

from ..core.database.postgres_db import PostgresDB
from ..core.feature_flags import FEATURE_DEFINITIONS, Feature, FeatureAudience, FeatureFlags
from ..core.utils.ttl_cache import TTLCache
from .user_settings import optional_viewer, require_admin

feature_flags_bp = Blueprint('feature_flags', __name__)

# GUARDED ROUTES CHECK ON EVERY REQUEST (A LIVE GAME POLLS). EACH WEB WORKER HAS ITS OWN COPY, SO A CHANGE
# REACHES THE OTHERS WITHIN THIS LONG.
_FLAGS_TTL_SECONDS = 30
_flags_cache: TTLCache[FeatureFlags] = TTLCache(ttl_seconds=_FLAGS_TTL_SECONDS, max_size=1)


def _load_flags() -> FeatureFlags:
    with PostgresDB() as db:
        return FeatureFlags(db.get_feature_flags())


def current_flags() -> FeatureFlags:
    """The flags, cached. If they can't be read, every feature falls back to its default audience."""
    flags = _flags_cache.get('flags')
    if flags is None:
        try:
            flags = _load_flags()
        except Exception:
            traceback.print_exc()
            flags = FeatureFlags([])
        _flags_cache.set('flags', flags)
    return flags


def feature_refusal(feature: Feature):
    """The response for a viewer who doesn't have `feature`, or None when they do."""
    if current_flags().is_enabled(feature, optional_viewer()):
        return None
    return jsonify({'error': f"{FEATURE_DEFINITIONS[feature].label} aren't open to your account yet.", 'feature': feature.value}), 403


def require_feature(feature: Feature):
    """403s a route unless the viewer has `feature`. Goes under `require_auth` where a route has both."""
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            return feature_refusal(feature) or f(*args, **kwargs)
        return decorated
    return decorator


def guard_blueprint(blueprint: Blueprint, feature: Feature) -> None:
    """`require_feature` for every route on a blueprint."""
    @blueprint.before_request
    def check_feature():
        # A CORS PREFLIGHT CARRIES NO TOKEN
        return None if request.method == 'OPTIONS' else feature_refusal(feature)


@feature_flags_bp.route('/features', methods=['GET'])
def get_features():
    """The features the viewer can use."""
    return jsonify({'features': current_flags().enabled_for(optional_viewer())}), 200


@feature_flags_bp.route('/admin/features', methods=['GET'])
@require_admin
def admin_get_features():
    try:
        return jsonify({'features': _load_flags().as_admin_json()}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@feature_flags_bp.route('/admin/features/<key>', methods=['PUT'])
@require_admin
def admin_set_feature(key: str):
    """Set who can use a feature, from `{"audience"}`. Returns every feature."""
    try:
        feature = Feature(key)
    except ValueError:
        return jsonify({'error': 'Feature not found'}), 404
    try:
        audience = FeatureAudience((request.get_json(silent=True) or {}).get('audience'))
    except ValueError:
        return jsonify({'error': f"audience must be one of {[a.value for a in FeatureAudience]}"}), 400
    try:
        with PostgresDB() as db:
            db.set_feature_flag(feature.value, audience.value, g.user_id)
            flags = FeatureFlags(db.get_feature_flags())
        _flags_cache.set('flags', flags)
        return jsonify({'features': flags.as_admin_json()}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500
