import os
import traceback
from flask import Flask, Response, jsonify, send_from_directory, request
from flask_cors import CORS
from dotenv import load_dotenv
from config import Config

# LOAD ENVIRONMENT VARIABLES
load_dotenv()

# ----------------------------------------------------------
# MARK: - APP CONFIG
# ----------------------------------------------------------

app = Flask(__name__, static_folder='frontend/dist', static_url_path='/static')

# USER IMAGE PATHS COME FROM REQUEST/CARD JSON HERE, SO ONLY ALLOW THIS REQUEST'S TEMP UPLOADS
from mlb_showdown_bot.core.card.images import ImageSource
ImageSource.restrict_paths_to(Config.UPLOAD_FOLDER)

# CORS SETUP FOR DEVELOPMENT
if Config.FLASK_ENV != 'production':
    CORS(app, resources={r"/*": {"origins": Config.FRONTEND_ORIGIN}})

# ----------------------------------------------------------
# MARK: - API
# ----------------------------------------------------------

# Register blueprints
from mlb_showdown_bot.api.cards import cards_bp
from mlb_showdown_bot.core.set_builder.release_share import ReleaseOpenGraph
from mlb_showdown_bot.api.search import search_bp
from mlb_showdown_bot.api.card_db import card_db_bp
from mlb_showdown_bot.api.feature_status import feature_status_bp
from mlb_showdown_bot.api.feature_flags import feature_flags_bp
from mlb_showdown_bot.api.seasons import seasons_bp
from mlb_showdown_bot.api.schedule import schedule_bp
from mlb_showdown_bot.api.user_settings import user_settings_bp
from mlb_showdown_bot.api.image_libraries import image_libraries_bp
from mlb_showdown_bot.api.gallery import gallery_bp
from mlb_showdown_bot.api.metadata import metadata_bp
from mlb_showdown_bot.api.stats import stats_bp
from mlb_showdown_bot.api.user_teams import user_teams_bp
from mlb_showdown_bot.api.admin_teams import admin_teams_bp
from mlb_showdown_bot.api.admin_challenges import admin_challenges_bp
from mlb_showdown_bot.api.admin_metrics import admin_metrics_bp
from mlb_showdown_bot.api.events import events_bp
from mlb_showdown_bot.api.sim import sim_bp
from mlb_showdown_bot.api.live_games import live_games_bp
from mlb_showdown_bot.api.releases import releases_bp
from mlb_showdown_bot.api.leagues import leagues_bp
from mlb_showdown_bot.api.comments import comments_bp
from mlb_showdown_bot.api.notifications import notifications_bp
from mlb_showdown_bot.api.game_rules import game_rules_bp
from mlb_showdown_bot.api.recap import recap_bp

app.register_blueprint(cards_bp, url_prefix='/api')
app.register_blueprint(search_bp, url_prefix='/api')
app.register_blueprint(card_db_bp, url_prefix='/api')
app.register_blueprint(feature_status_bp, url_prefix='/api')
app.register_blueprint(feature_flags_bp, url_prefix='/api')
app.register_blueprint(seasons_bp, url_prefix='/api')
app.register_blueprint(schedule_bp, url_prefix='/api')
app.register_blueprint(user_settings_bp, url_prefix='/api')
app.register_blueprint(image_libraries_bp, url_prefix='/api')
app.register_blueprint(gallery_bp, url_prefix='/api')
app.register_blueprint(metadata_bp, url_prefix='/api')
app.register_blueprint(stats_bp, url_prefix='/api')
app.register_blueprint(user_teams_bp, url_prefix='/api')
app.register_blueprint(admin_teams_bp, url_prefix='/api')
app.register_blueprint(admin_challenges_bp, url_prefix='/api')
app.register_blueprint(admin_metrics_bp, url_prefix='/api')
app.register_blueprint(events_bp, url_prefix='/api')
app.register_blueprint(sim_bp, url_prefix='/api')
app.register_blueprint(live_games_bp, url_prefix='/api')
app.register_blueprint(releases_bp, url_prefix='/api')
app.register_blueprint(leagues_bp, url_prefix='/api')
app.register_blueprint(comments_bp, url_prefix='/api')
app.register_blueprint(notifications_bp, url_prefix='/api')
app.register_blueprint(game_rules_bp, url_prefix='/api')
app.register_blueprint(recap_bp, url_prefix='/api')

# Warm up DB connection pools at startup so the first request doesn't
# pay the TCP + SSL handshake cost.
#
# Skipped under `gunicorn --preload`: this module is imported by the master process, and pools
# built there are discarded by every child after the fork (psycopg2 connections are not
# fork-safe), so warming here would just leave idle connections on the master. `post_fork` in
# gunicorn.conf.py does the warm-up per worker instead.
if not os.environ.get('GUNICORN_PRELOAD'):
    from mlb_showdown_bot.core.database.postgres_db import _get_pool
    _get_pool('DATABASE_URL_LOGS')
    _get_pool('DATABASE_URL_ARCHIVE')

@app.route('/static/card_of_the_day/<path:filename>')
def serve_card_of_the_day_files(filename):
    """Serve card of the day images (persisted, not cleaned up)"""
    return send_from_directory(os.path.join('static', 'card_of_the_day'), filename)

@app.route('/static/output/<path:filename>')
def serve_output_files(filename):
    """Serve generated card images"""
    
    # Check if file exists in static/output directory
    file_path = os.path.join('static', 'output', filename)
    if os.path.exists(file_path):
        return send_from_directory(os.path.join('static', 'output'), filename)
    
    # Fallback to output directory
    if os.path.exists(os.path.join('output', filename)):
        return send_from_directory('output', filename)
    
    return "File not found", 404

@app.errorhandler(413)
def too_large(e):
    """Handle file too large error"""
    return jsonify({
        'card': None,
        'error': 'File is too large',
        'error_for_user': 'The uploaded image is too large. Please use an image smaller than 16MB.'
    }), 413

@app.after_request
def add_cache_headers(resp):
    p = request.path

    # Set icons rarely change -> cache aggressively
    if p.startswith("/images/"):
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp

    return resp

_index_html_cache: dict[str, tuple[float, str]] = {}

def _index_html() -> str | None:
    """The built index.html, re-read only when a new build replaces it."""
    index_path = os.path.join(app.static_folder, 'index.html')
    if not os.path.exists(index_path):
        return None
    modified = os.path.getmtime(index_path)
    cached = _index_html_cache.get(index_path)
    if not cached or cached[0] != modified:
        with open(index_path, encoding='utf-8') as file:
            _index_html_cache[index_path] = (modified, file.read())
    return _index_html_cache[index_path][1]

@app.route('/', defaults={'path': ''})
@app.route('/<path:path>')
def serve_react(path):
    """Serve the react app within Flask"""
    
    # Check if we're in development and dist folder doesn't exist
    if not os.path.exists(app.static_folder):
        return f"""
        <h1>Frontend not built</h1>
        <p>Static folder looking for: {app.static_folder}</p>
        """
    
    # Handle API routes
    if path.startswith('api/'):
        return "API endpoint not found", 404
    
    # Handle static assets
    if path and os.path.exists(os.path.join(app.static_folder, path)):
        return send_from_directory(app.static_folder, path)
    
    # Release pages get link-preview tags, since chat apps don't run the app's JavaScript
    try:
        index_html = _index_html()
        page = ReleaseOpenGraph.page(path, index_html, request.host_url) if index_html else None
        if page:
            return Response(page, mimetype='text/html')
    except Exception:
        traceback.print_exc()

    # Serve index.html for all other routes
    try:
        return send_from_directory(app.static_folder, 'index.html')
    except FileNotFoundError:
        return "index.html not found in dist folder."

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    debug_mode = os.environ.get('FLASK_ENV') != 'production'    
    app.run(host='0.0.0.0', port=port, debug=debug_mode)
