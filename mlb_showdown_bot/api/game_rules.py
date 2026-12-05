"""Game rules a user saves: the rules editor's catalog and the user's own default ruleset.

A ruleset keeps every rule players choose, for every kind of game (`GameRules.saved_choices`); a game
takes the ones for its kind. Each user has one ruleset today, `mine`, which their new live games,
Faceoffs and season sims start from. Rulesets are stored with a name and description so they can be
shared later.
"""

import traceback

from flask import Blueprint, g, jsonify, request

from ..core.database.postgres_db import PostgresDB
from ..core.simulation.rules import GameRules
from .user_settings import require_auth

game_rules_bp = Blueprint('game_rules', __name__)

DEFAULT_RULESET_NAME = 'My rules'


def _ruleset_out(row: dict | None) -> dict | None:
    """A stored ruleset with every choosable rule filled in: a rule added since it was saved takes
    its default, and a value that's no longer allowed falls back to the defaults."""
    if not row:
        return None
    try:
        rules = GameRules.saved_choices(row.get('rules'))
    except ValueError:
        rules = GameRules.saved_choices({})
    return {**row, 'rules': rules}


@game_rules_bp.route('/rulesets/catalog', methods=['GET'])
def get_rules_catalog():
    """Every rule players choose, with its label, help line, options and default."""
    return jsonify({'rules': [rule.model_dump(mode='json') for rule in GameRules.catalog()]}), 200


@game_rules_bp.route('/rulesets/mine', methods=['GET'])
@require_auth
def get_my_ruleset():
    try:
        with PostgresDB() as db:
            row = db.get_default_game_ruleset(g.user_id)
        return jsonify({'ruleset': _ruleset_out(row)}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@game_rules_bp.route('/rulesets/mine', methods=['PUT'])
@require_auth
def save_my_ruleset():
    payload = request.get_json(silent=True) or {}
    try:
        rules = GameRules.saved_choices(payload.get('rules'))
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    try:
        with PostgresDB() as db:
            row = db.save_default_game_ruleset(g.user_id, rules, DEFAULT_RULESET_NAME)
        return jsonify({'ruleset': _ruleset_out(row)}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@game_rules_bp.route('/rulesets/mine', methods=['DELETE'])
@require_auth
def reset_my_ruleset():
    """Back to the stock rules."""
    try:
        with PostgresDB() as db:
            db.delete_default_game_ruleset(g.user_id)
        return jsonify({'ruleset': None}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500
