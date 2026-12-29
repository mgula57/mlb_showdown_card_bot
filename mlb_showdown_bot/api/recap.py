"""The yearly recap page's data. Read-only: `showdown_bot database build_yearly_recap` fills the tables
(see `core/database/recap.py`)."""

import traceback

from flask import Blueprint, g, jsonify

from ..core.database.postgres_db import PostgresDB
from ..core.database.recap import YearlyRecap
from ..core.set_builder.release_images import ReleaseImageStorage
from ..core.utils.ttl_cache import TTLCache
from .user_settings import require_auth

recap_bp = Blueprint('recap', __name__)

_community_cache: TTLCache[dict] = TTLCache(ttl_seconds=10 * 60, max_size=10)


@recap_bp.route('/recap/<int:year>/community', methods=['GET'])
def recap_community(year: int):
    """Site-wide trends for the year. Public."""
    try:
        community = _community_cache.get(str(year))
        if community is None:
            with PostgresDB() as db:
                community = YearlyRecap(db, year).community()
            if community is None:
                return jsonify({'error': f'No recap for {year}'}), 404
            _community_cache.set(str(year), community)
        return jsonify({'year': year, 'community': community}), 200
    except Exception:
        traceback.print_exc()
        return jsonify({'error': "Couldn't load the recap"}), 500


@recap_bp.route('/recap/<int:year>/me', methods=['GET'])
@require_auth
def recap_me(year: int):
    """The signed-in user's own year. `recap` is null if they didn't build a card, `gm` if they didn't
    build a team or play a season with one."""
    try:
        with PostgresDB() as db:
            yearly_recap = YearlyRecap(db, year)
            row = yearly_recap.user(g.user_id) or {}
            recap = row.get('payload')
            paths = yearly_recap.card_image_paths(g.user_id, recap) if recap else {}
        images = {
            build_id: {
                'url': ReleaseImageStorage.public_url(row['storage_path']),
                'thumbnail_url': ReleaseImageStorage.public_url(row['thumbnail_storage_path'] or row['storage_path']),
            }
            for build_id, row in paths.items()
        }
        response = jsonify({'year': year, 'recap': recap, 'gm': row.get('gm'), 'images': images})
        response.headers['Cache-Control'] = 'private, no-store'
        return response, 200
    except Exception:
        traceback.print_exc()
        return jsonify({'error': "Couldn't load your recap"}), 500
