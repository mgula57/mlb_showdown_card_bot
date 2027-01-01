"""Offline checks for feature flags: audiences, defaults, and the route guards (no DB)."""
import pytest
from flask import Blueprint, Flask, jsonify

from mlb_showdown_bot.api import feature_flags as flags_api
from mlb_showdown_bot.core.feature_flags import Feature, FeatureAudience, FeatureFlags, Viewer

ADMIN, USER, SIGNED_OUT = Viewer('admin', True), Viewer('user'), Viewer()


def flags(**audiences: str) -> FeatureFlags:
    return FeatureFlags([{'feature_key': key, 'audience': audience} for key, audience in audiences.items()])


def test_defaults_release_nothing():
    assert flags().audience(Feature.LIVE_GAMES) == FeatureAudience.ADMINS
    assert flags().audience(Feature.FACEOFFS) == FeatureAudience.OFF
    assert flags().enabled_for(USER) == flags().enabled_for(SIGNED_OUT) == []


@pytest.mark.parametrize('audience, expected', [
    ('off', (False, False, False)), ('admins', (True, False, False)), ('everyone', (True, True, True)), ('bogus', (False, False, False)),
])
def test_audiences(audience, expected):
    stored = flags(live_games=audience)
    assert tuple(stored.is_enabled(Feature.LIVE_GAMES, viewer) for viewer in (ADMIN, USER, SIGNED_OUT)) == expected


def test_unknown_stored_feature_is_ignored():
    assert flags(retired_feature='everyone').enabled_for(USER) == []


@pytest.fixture
def client(monkeypatch):
    state = {'viewer': SIGNED_OUT, 'flags': flags()}
    monkeypatch.setattr(flags_api, 'optional_viewer', lambda: state['viewer'])
    monkeypatch.setattr(flags_api, 'current_flags', lambda: state['flags'])
    guarded = Blueprint('guarded', __name__)
    flags_api.guard_blueprint(guarded, Feature.LIVE_GAMES)
    guarded.route('/live', methods=['GET'])(lambda: jsonify({}))
    app = Flask(__name__)
    app.register_blueprint(guarded, url_prefix='/api')
    app.register_blueprint(flags_api.feature_flags_bp, url_prefix='/api')
    app.add_url_rule('/faceoff', 'faceoff', flags_api.require_feature(Feature.FACEOFFS)(lambda: jsonify({})))
    return app.test_client(), state


def test_guards(client):
    http, state = client
    assert http.get('/api/live').status_code == 403
    assert http.options('/api/live').status_code == 200
    assert http.get('/faceoff').status_code == 403
    state['viewer'] = ADMIN
    assert http.get('/api/live').status_code == 200
    assert http.get('/faceoff').status_code == 403
    assert http.get('/api/features').get_json() == {'features': ['live_games']}
    state.update(viewer=SIGNED_OUT, flags=flags(faceoffs='everyone'))
    assert http.get('/faceoff').status_code == 200


def test_admin_routes_need_a_sign_in(client):
    http, _ = client
    assert http.get('/api/admin/features').status_code == 401
    assert http.put('/api/admin/features/live_games', json={'audience': 'everyone'}).status_code == 401


def test_unreadable_flags_use_the_defaults(monkeypatch):
    def fail():
        raise ConnectionError('down')
    monkeypatch.setattr(flags_api, '_load_flags', fail)
    flags_api._flags_cache.clear()
    assert flags_api.current_flags().enabled_for(USER) == []
    flags_api._flags_cache.clear()
