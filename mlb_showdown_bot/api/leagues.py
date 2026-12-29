"""Leagues: create/join a league over a card pool (Release Builder editions, or a set of Bot or WOTC
cards), draft teams or bring them from the Team Builder, and play seasons of simulated games.

Thin routes over `core/league` (draft rules, bot picks, the season runner) and the league methods
on `PostgresDB`.
Every route needs a signed-in user. Members can read everything in their league; anyone can read a
public one (`_LeagueContext.can_view`), but only members and the commissioner change anything.
"""

import random
import threading
import time
import traceback
from dataclasses import dataclass
from datetime import date, datetime
from functools import wraps
from typing import Optional

from flask import Blueprint, g, jsonify, request
from pydantic import ValidationError

from ..core.database.postgres_db import PostgresDB
from ..core.league import (
    DraftConflict, DraftError, LeagueCardPool, LeagueDraft, LeagueListItem, LeagueRosterMove, LeagueSeasonError, LeagueSeasonRunner, LeagueSettings,
    LeagueTeamEntries, SeasonConfig, SimTarget,
)
from ..core.notifications import Notifier
from ..core.supabase.realtime_broadcast import RealtimeBroadcaster
from .sim import _sim_slots
from .user_settings import require_auth
from .utils.join_code import JoinCode
from .utils.profanity_filter import ProfanityFilter

leagues_bp = Blueprint('leagues', __name__)

_MAX_EDITIONS = 10
_LEAGUE_NAME_MAX = 80
_DISPLAY_NAME_MAX = 40
_OPEN_LEAGUES_LIMIT = 24
_PRIVATE_POOL_ERROR = "A public league can't use a private or unpublished release. Publish it, or keep the league invite only."


class _ApiError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _json_errors(route):
    """Turn `_ApiError` / draft errors into JSON responses, and anything else into a logged 500."""
    @wraps(route)
    def wrapped(*args, **kwargs):
        try:
            return route(*args, **kwargs)
        except _ApiError as exc:
            return jsonify({'error': str(exc)}), exc.status
        except DraftConflict as exc:
            return jsonify({'error': str(exc)}), 409
        except (DraftError, LeagueSeasonError) as exc:
            return jsonify({'error': str(exc)}), 400
        except Exception as exc:
            traceback.print_exc()
            return jsonify({'error': str(exc)}), 500
    return wrapped


def _jsonable(value):
    """Dates to ISO strings, recursively, so every league payload serializes the same way."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value


def _clean_name(value, field: str, max_length: int) -> str:
    name = str(value or '').strip()
    if not name:
        raise _ApiError(f"{field} is required")
    if len(name) > max_length:
        raise _ApiError(f"{field} must be {max_length} characters or fewer")
    if ProfanityFilter.contains_profanity(name):
        raise _ApiError(f"{field} contains language that is not allowed")
    return name


def _display_name(db: PostgresDB, requested) -> str:
    """The name a member shows under: what they asked for, else their profile username."""
    if requested:
        return _clean_name(requested, 'Display name', _DISPLAY_NAME_MAX)
    return (db.get_profile_username(g.user_id) or 'Member')[:_DISPLAY_NAME_MAX]


def _parse_settings(raw: dict) -> LeagueSettings:
    try:
        return LeagueSettings(**raw)
    except ValidationError as exc:
        raise _ApiError('; '.join(err['msg'].removeprefix('Value error, ') for err in exc.errors()))


def _parse_card_pool(db: PostgresDB, payload: dict, settings: LeagueSettings, is_public: bool) -> LeagueCardPool:
    """The card pool a new league asked for, once it's one the caller may use: `edition_ids` for a
    release pool, or `showdown_set` for a Bot or WOTC one. A league plays with a single Showdown set."""
    if settings.pool_source != 'RELEASE':
        showdown_set = str(payload.get('showdown_set') or '')
        if showdown_set not in LeagueCardPool.SETS_BY_SOURCE[settings.pool_source]:
            raise _ApiError('Pick a Showdown set for the card pool')
        return LeagueCardPool.from_settings(settings, showdown_set)

    edition_ids = list(dict.fromkeys(str(e) for e in (payload.get('edition_ids') or []) if e))
    if not edition_ids:
        raise _ApiError('Pick at least one edition for the card pool')
    if len(edition_ids) > _MAX_EDITIONS:
        raise _ApiError(f'A league can use up to {_MAX_EDITIONS} editions')
    editions = db.get_league_edition_summaries(edition_ids, g.user_id)
    if len(editions) != len(edition_ids):
        raise _ApiError('One or more editions were not found, or are private drafts you do not own', 404)
    if is_public and not all(edition['is_shared'] for edition in editions):
        raise _ApiError(_PRIVATE_POOL_ERROR)
    showdown_sets = {s for edition in editions for s in (edition.get('showdown_sets') or [])}
    if len(showdown_sets) != 1:
        raise _ApiError('Every edition in a league must use the same Showdown set')
    return LeagueCardPool.from_settings(settings, showdown_sets.pop(), edition_ids)


def _parse_access(payload: dict) -> dict:
    """The `visibility` / `requires_approval` values given in a create or update payload."""
    access = {}
    if payload.get('visibility') is not None:
        if payload['visibility'] not in PostgresDB.LEAGUE_VISIBILITIES:
            raise _ApiError(f"visibility must be one of {', '.join(PostgresDB.LEAGUE_VISIBILITIES)}")
        access['visibility'] = payload['visibility']
    if payload.get('requires_approval') is not None:
        if not isinstance(payload['requires_approval'], bool):
            raise _ApiError('requires_approval must be true or false')
        access['requires_approval'] = payload['requires_approval']
    return access


@dataclass
class _LeagueContext:
    """One league as the signed-in caller sees it."""

    league: dict
    members: list[dict]

    @property
    def my_member(self) -> Optional[dict]:
        return next((m for m in self.members if m.get('user_id') == g.user_id), None)

    @property
    def is_commissioner(self) -> bool:
        return self.league['commissioner_user_id'] == g.user_id

    @property
    def is_public(self) -> bool:
        """Listed and viewable by anyone. A card pool that has since gone private hides the league too."""
        return self.league['visibility'] == 'public' and self.league['is_pool_shared']

    @property
    def can_view(self) -> bool:
        return self.is_public or self.my_member is not None

    @property
    def is_full(self) -> bool:
        return len(self.members) >= self.settings.team_count

    @property
    def settings(self) -> LeagueSettings:
        return LeagueSettings(**(self.league.get('settings') or {}))

    @classmethod
    def load_for_viewer(cls, db: PostgresDB, league_id: str) -> '_LeagueContext':
        """For read-only routes: members, and anyone at all when the league is public."""
        context = cls.load(db, league_id, require_member=False)
        if not context.can_view:
            raise _ApiError('You are not a member of this league', 403)
        return context

    @classmethod
    def load(cls, db: PostgresDB, league_id: str, require_member: bool = True, require_commissioner: bool = False) -> '_LeagueContext':
        league = db.get_league(league_id)
        if league is None:
            raise _ApiError('League not found', 404)
        context = cls(league=league, members=db.get_league_members(league_id))
        if require_member and context.my_member is None:
            raise _ApiError('You are not a member of this league', 403)
        if require_commissioner and not context.is_commissioner:
            raise _ApiError('Only the commissioner can do that', 403)
        return context

    def season(self, db: PostgresDB, season_number: Optional[int] = None) -> dict:
        season = db.get_league_season(self.league['league_id'], season_number)
        if season is None:
            raise _ApiError('Season not found', 404)
        return season

    def payload(self, db: PostgresDB) -> dict:
        season = db.get_league_season(self.league['league_id'])
        my_member = self.my_member
        return _jsonable({
            # THE CODE IS FOR MEMBERS TO SHARE; SOMEONE LOOKING IN DOESN'T GET IT
            'league': self.league if my_member else {**self.league, 'join_code': None},
            'members': self.members,
            'join_requests': db.get_league_join_requests(self.league['league_id'])
                             if self.is_commissioner and self.league['status'] == 'open' else [],
            'season': season,
            'teams': db.get_league_teams(season['season_id']) if season else [],
            # LEAGUES WITHOUT A DRAFT: WHO HAS A TEAM IN FOR THE NEXT SEASON
            'entries': db.get_league_entries(self.league['league_id']) if not self.settings.is_draft else [],
            'my_member_id': my_member['member_id'] if my_member else None,
            'is_commissioner': self.is_commissioner,
        })

    def check_can_start(self, db: PostgresDB, season_number: int) -> Optional[dict]:
        """The latest season (None before the first), once `season_number` is confirmed as the next to start."""
        latest = db.get_league_season(self.league['league_id'])
        expected = (latest['season_number'] + 1) if latest else 1
        if season_number != expected:
            raise _ApiError(f'The next season to start is season {expected}', 409)
        if latest and latest['status'] != 'complete':
            raise _ApiError(f'Season {latest["season_number"]} is still in progress', 409)
        return latest

    def preview(self, db: PostgresDB) -> dict:
        """What someone sees before joining: who's in, the seats left, the card pool and the rules."""
        league = self.league
        request_row = next(iter(db.get_league_join_requests(league['league_id'], user_id=g.user_id)), None)
        return _jsonable({
            **{key: league[key] for key in ('league_id', 'name', 'status', 'showdown_set', 'settings', 'visibility', 'requires_approval')},
            'commissioner_name': next((m['display_name'] for m in self.members if m['user_id'] == league['commissioner_user_id']), None),
            'members': [
                {
                    'display_name': m['display_name'], 'avatar_url': m['avatar_url'], 'is_bot': m['user_id'] is None,
                    'is_commissioner': m['user_id'] == league['commissioner_user_id'],
                }
                for m in self.members
            ],
            'editions': [
                {key: edition[key] for key in ('edition_id', 'name', 'release_name', 'card_count')}
                for edition in db.get_league_edition_summaries(league['edition_ids'], league['commissioner_user_id'])
            ],
            'is_member': self.my_member is not None,
            'my_request_status': request_row['status'] if request_row else None,
        })

    def join(self, db: PostgresDB, requested_name) -> tuple[dict, int]:
        """Take a seat, or ask the commissioner for one. The body is `{state}` once they're in, or
        `{preview}` (with their request on it) while they wait."""
        if self.my_member is not None:
            return {'state': self.payload(db)}, 200
        league_id = self.league['league_id']
        if self.is_full or self.league['status'] != 'open':
            raise _ApiError('This league is full or has already started', 409)
        display_name = _display_name(db, requested_name)
        if self.league['requires_approval']:
            if db.create_league_join_request(league_id, g.user_id, display_name):
                Notifier(db).league_join_requested(self.league, g.user_id)
            return {'preview': self.preview(db)}, 202
        self._add_member(db, g.user_id, display_name)
        joined = _LeagueContext.load(db, league_id)
        Notifier(db).league_joined(self.league, g.user_id, is_full=joined.is_full)
        return {'state': joined.payload(db)}, 200

    def approve(self, db: PostgresDB, user_id: str) -> None:
        """Give a requester their seat, including one declined earlier."""
        request_row = next(iter(db.get_league_join_requests(self.league['league_id'], user_id=user_id)), None)
        if request_row is None:
            raise _ApiError('That request is no longer there', 404)
        self._add_member(db, user_id, request_row['display_name'])

    def _add_member(self, db: PostgresDB, user_id: str, display_name: str) -> None:
        if db.add_league_members(self.league['league_id'], [(user_id, display_name)], max_members=self.settings.team_count) is None:
            raise _ApiError('This league is full or has already started', 409)


def _league_by_code(db: PostgresDB, code: str) -> _LeagueContext:
    league = db.get_league_by_code(JoinCode.normalize(code))
    if league is None:
        raise _ApiError('League not found', 404)
    return _LeagueContext(league=league, members=db.get_league_members(league['league_id']))


def _draft_payload(context: _LeagueContext, draft: LeagueDraft) -> dict:
    my_member = context.my_member
    return _jsonable({
        'season': draft.season,
        'draft': draft.state(viewer_member_id=my_member['member_id'] if my_member else None),
    })


def _draft_changed_payload(context: _LeagueContext, draft: LeagueDraft) -> dict:
    """`_draft_payload` after a change to the board, pinging open draft rooms to refetch."""
    RealtimeBroadcaster().league_draft_changed(context.league['league_id'], draft.season['season_number'])
    return _draft_payload(context, draft)


class _BotPickRun:
    """Makes the bot picks that follow something already saved (a manager's pick, the draft starting, a
    seat handed to the CPU).

    The bots between two managers' turns usually fit in the request. A longer run (a big league, or every
    seat left being a CPU's) carries on in a background thread with its own DB connection, which pings the draft rooms once a round.

    A failure is logged rather than raised, since what came before it is saved. Either way the draft
    rooms restart a run that stops early (`resume_draft`)."""

    MAX_PICKS_IN_REQUEST = 24

    def __init__(self, context: _LeagueContext, draft: LeagueDraft) -> None:
        self.league = context.league
        self.season_number = draft.season['season_number']
        self.draft = draft
        self.round_size = max(2, len(context.members))

    def start(self) -> bool:
        """Make the picks. Returns whether any were made."""
        # TWO ROUNDS IS THE LONGEST GAP BETWEEN ONE MANAGER'S PICKS IN A SNAKE DRAFT
        limit = min(self.round_size * 2, self.MAX_PICKS_IN_REQUEST)
        try:
            made = self.draft.run_bot_picks(limit=limit)
            up_next = self.draft.board().on_the_clock if len(made) == limit else None
        except Exception:
            traceback.print_exc()
            return False
        if up_next and LeagueDraft.is_cpu_seat(up_next):
            threading.Thread(target=self._finish, name=f"league-draft-{self.league['league_id'][:8]}", daemon=True).start()
        return bool(made)

    def _finish(self) -> None:
        try:
            with PostgresDB() as db:
                draft = LeagueDraft(db, self.league, db.get_league_season(self.league['league_id'], self.season_number))
                # EACH ROUND REREADS THE BOARD, SO A MANAGER WHO TAKES THEIR SEAT BACK GETS THEIR NEXT PICK
                while draft.run_bot_picks(limit=self.round_size):
                    RealtimeBroadcaster().league_draft_changed(self.league['league_id'], self.season_number)
                Notifier(db).league_draft_advanced(self.league, None, draft.board().on_the_clock)
        except Exception:
            traceback.print_exc()


def _draft_advanced_payload(db: PostgresDB, context: _LeagueContext, draft: LeagueDraft) -> dict:
    """`_draft_changed_payload` after the caller picked (or started the draft): whoever is up now hears
    they're on the clock."""
    Notifier(db).league_draft_advanced(context.league, g.user_id, draft.board().on_the_clock)
    return _draft_changed_payload(context, draft)


# ----------------------------------------------------------
# MARK: - LEAGUES
# ----------------------------------------------------------

@leagues_bp.route('/leagues', methods=['POST'])
@require_auth
@_json_errors
def create_league():
    """Create a league over a card pool: release editions, or a set of Bot or WOTC cards. The caller
    becomes commissioner and member 1."""
    payload = request.get_json(silent=True) or {}
    name = _clean_name(payload.get('name'), 'League name', _LEAGUE_NAME_MAX)
    settings = _parse_settings(payload.get('settings') or {})
    access = _parse_access(payload)

    with PostgresDB() as db:
        card_pool = _parse_card_pool(db, payload, settings, is_public=access.get('visibility') == 'public')
        # BROUGHT TEAMS MAY SHARE CARDS, SO THAT POOL ONLY HAS TO COVER ONE ROSTER
        LeagueDraft.check_pool(db, card_pool, settings, settings.team_count if settings.is_draft else 1)

        join_code = JoinCode.generate(db.is_league_join_code_taken)
        if join_code is None:
            raise _ApiError('Could not generate a join code. Try again.', 500)
        league_id = db.create_league(
            commissioner_user_id=g.user_id,
            commissioner_display_name=_display_name(db, payload.get('display_name')),
            name=name,
            join_code=join_code,
            showdown_set=card_pool.showdown_set,
            edition_ids=card_pool.edition_ids,
            settings=settings.model_dump(),
            **access,
        )
        return jsonify(_LeagueContext.load(db, league_id).payload(db)), 201


@leagues_bp.route('/leagues/mine', methods=['GET'])
@require_auth
@_json_errors
def list_my_leagues():
    with PostgresDB() as db:
        return jsonify(_jsonable([LeagueListItem(row).payload() for row in db.list_user_leagues(g.user_id)])), 200


@leagues_bp.route('/leagues/open', methods=['GET'])
@require_auth
@_json_errors
def list_open_leagues():
    """Public leagues with a seat left that the caller isn't in, for the Leagues page's Open Leagues."""
    with PostgresDB() as db:
        return jsonify(_jsonable([LeagueListItem(row).payload() for row in db.list_open_leagues(g.user_id, limit=_OPEN_LEAGUES_LIMIT)])), 200


@leagues_bp.route('/leagues/code/<code>', methods=['GET'])
@require_auth
@_json_errors
def preview_league_by_code(code: str):
    """What a join code leads to, shown before joining."""
    with PostgresDB() as db:
        return jsonify(_league_by_code(db, code).preview(db)), 200


@leagues_bp.route('/leagues/<league_id>/preview', methods=['GET'])
@require_auth
@_json_errors
def preview_league(league_id: str):
    """The same preview for a public league, found by browsing."""
    with PostgresDB() as db:
        return jsonify(_LeagueContext.load_for_viewer(db, league_id).preview(db)), 200


@leagues_bp.route('/leagues/join/<code>', methods=['POST'])
@require_auth
@_json_errors
def join_league_by_code(code: str):
    payload = request.get_json(silent=True) or {}
    with PostgresDB() as db:
        body, status = _league_by_code(db, code).join(db, payload.get('display_name'))
        return jsonify(body), status


@leagues_bp.route('/leagues/<league_id>/join', methods=['POST'])
@require_auth
@_json_errors
def join_league(league_id: str):
    """Join (or ask to join) a public league without its code."""
    payload = request.get_json(silent=True) or {}
    with PostgresDB() as db:
        body, status = _LeagueContext.load_for_viewer(db, league_id).join(db, payload.get('display_name'))
        return jsonify(body), status


@leagues_bp.route('/leagues/<league_id>/join', methods=['DELETE'])
@require_auth
@_json_errors
def withdraw_join_request(league_id: str):
    """Take back the caller's own pending request."""
    with PostgresDB() as db:
        if not db.withdraw_league_join_request(league_id, g.user_id):
            raise _ApiError('That request is no longer there', 404)
        return jsonify({'withdrawn': True}), 200


@leagues_bp.route('/leagues/<league_id>/requests/<user_id>', methods=['POST'])
@require_auth
@_json_errors
def answer_join_request(league_id: str, user_id: str):
    """The commissioner's answer to a join request: `{"approve": true | false}`."""
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload.get('approve'), bool):
        raise _ApiError('approve must be true or false')
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        if payload['approve']:
            context.approve(db, user_id)
        elif not db.decline_league_join_request(league_id, user_id):
            raise _ApiError('That request is no longer there', 404)
        Notifier(db).league_request_answered(context.league, user_id, is_approved=payload['approve'])
        return jsonify(_LeagueContext.load(db, league_id).payload(db)), 200


@leagues_bp.route('/leagues/<league_id>', methods=['GET'])
@require_auth
@_json_errors
def get_league(league_id: str):
    """League, members, latest season and its teams. Polled by the league page."""
    with PostgresDB() as db:
        return jsonify(_LeagueContext.load_for_viewer(db, league_id).payload(db)), 200


@leagues_bp.route('/leagues/<league_id>', methods=['PATCH'])
@require_auth
@_json_errors
def update_league(league_id: str):
    """Rename the league or change who can find and join it anytime; its settings only before the first draft."""
    payload = request.get_json(silent=True) or {}
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        name = _clean_name(payload['name'], 'League name', _LEAGUE_NAME_MAX) if 'name' in payload else None
        access = _parse_access(payload)
        if access.get('visibility') == 'public' and not context.league['is_pool_shared']:
            raise _ApiError(_PRIVATE_POOL_ERROR)
        settings = None
        if payload.get('settings'):
            if context.league['status'] != 'open':
                raise _ApiError('Settings are locked once the first draft starts', 409)
            merged = _parse_settings({**(context.league.get('settings') or {}), **payload['settings']})
            # THE CARD POOL AND HOW TEAMS ARE MADE ARE WHAT PEOPLE JOINED FOR
            if (merged.pool_source, merged.roster_mode) != (context.settings.pool_source, context.settings.roster_mode):
                raise _ApiError("A league's card source, and whether it drafts, can't change after it's created", 409)
            if merged.team_count < len(context.members):
                raise _ApiError(f'The league already has {len(context.members)} members')
            settings = merged.model_dump()
        db.update_league(league_id, name=name, settings=settings, **access)
        return jsonify(_LeagueContext.load(db, league_id).payload(db)), 200


@leagues_bp.route('/leagues/<league_id>/members/<member_id>', methods=['DELETE'])
@require_auth
@_json_errors
def remove_member(league_id: str, member_id: str):
    """The commissioner removes a member, or a member leaves - only before the first draft."""
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id)
        member = next((m for m in context.members if m['member_id'] == member_id), None)
        if member is None:
            raise _ApiError('Member not found', 404)
        if member.get('user_id') == context.league['commissioner_user_id']:
            raise _ApiError('The commissioner can\'t leave their own league', 409)
        if not context.is_commissioner and member.get('user_id') != g.user_id:
            raise _ApiError('Only the commissioner can remove other members', 403)
        if not db.remove_league_member(league_id, member_id):
            raise _ApiError('Members can only leave before the draft starts', 409)
        Notifier(db).league_member_removed(context.league, member.get('user_id'), g.user_id)
        return jsonify(_LeagueContext.load(db, league_id, require_member=False).payload(db)), 200


@leagues_bp.route('/leagues/<league_id>/members/<member_id>/cpu', methods=['PUT'])
@require_auth
@_json_errors
def set_member_cpu_control(league_id: str, member_id: str):
    """`{"enabled": true | false}`: hand a manager's drafting to the CPU, or give it back. A manager can
    for themselves, the commissioner for anyone. Mid-draft, a CPU now on the clock picks right away."""
    payload = request.get_json(silent=True) or {}
    enabled = payload.get('enabled')
    if not isinstance(enabled, bool):
        raise _ApiError('enabled must be true or false')
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id)
        member = next((m for m in context.members if m['member_id'] == member_id), None)
        if member is None:
            raise _ApiError('Member not found', 404)
        if member.get('user_id') is None:
            raise _ApiError('That team is already run by the CPU')
        if not context.is_commissioner and member['user_id'] != g.user_id:
            raise _ApiError('Only the commissioner can do that for other members', 403)
        if db.set_league_member_cpu_controlled(league_id, member_id, enabled):
            if enabled:
                Notifier(db).league_cpu_took_over(context.league, member['user_id'], g.user_id)
            season = db.get_league_season(league_id)
            if season and season['status'] == 'drafting':
                draft = LeagueDraft(db, context.league, season)
                _BotPickRun(context, draft).start()
                # PINGS THE DRAFT ROOMS, AND TELLS WHOEVER IS UP NOW - THE MEMBER THEMSELVES, IF THEY GOT A LIVE PICK BACK
                _draft_advanced_payload(db, context, draft)
        return jsonify(_LeagueContext.load(db, league_id).payload(db)), 200


# ----------------------------------------------------------
# MARK: - DRAFT
# ----------------------------------------------------------

@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/draft/start', methods=['POST'])
@require_auth
@_json_errors
def start_draft(league_id: str, season_number: int):
    """Start season `season_number`'s draft: set the order (random, or the commissioner's
    `order` of member ids), fill open seats with CPU teams if the league does that, create every
    member's team, and make any opening bot picks."""
    payload = request.get_json(silent=True) or {}
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        latest = context.check_can_start(db, season_number)
        manual_order = payload.get('order') if context.settings.draft_order_mode == 'manual' else None
        season_id = LeagueDraft.start(db, context.league, context.members, season_number, manual_order=manual_order)
        if latest:  # A REDRAFT KEEPS LAST SEASON'S SCHEDULE AND POSTSEASON SETTINGS
            db.update_league_season_config(season_id, latest.get('config') or {})
        draft = LeagueDraft(db, context.league, context.season(db, season_number))
        _BotPickRun(context, draft).start()
        Notifier(db).league_draft_started(context.league, context.members, g.user_id)
        return jsonify(_draft_advanced_payload(db, context, draft)), 201


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/draft', methods=['GET'])
@require_auth
@_json_errors
def get_draft(league_id: str, season_number: int):
    """The draft board - refetched by the draft room and the Big Board on each Realtime ping (and a slow poll)."""
    with PostgresDB() as db:
        context = _LeagueContext.load_for_viewer(db, league_id)
        draft = LeagueDraft(db, context.league, context.season(db, season_number))
        return jsonify(_draft_payload(context, draft)), 200


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/draft/pick', methods=['POST'])
@require_auth
@_json_errors
def make_pick(league_id: str, season_number: int):
    """Draft `release_card_id` (into `roster_position`, if given) for the team on the clock, or
    `auto: true` to let the bot pick (the commissioner's way past a stalled seat). Bot seats then
    pick until a human is up."""
    payload = request.get_json(silent=True) or {}
    release_card_id = None if payload.get('auto') else payload.get('release_card_id')
    roster_position = None if payload.get('auto') else payload.get('roster_position')
    if not release_card_id and not payload.get('auto'):
        raise _ApiError('release_card_id is required')
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id)
        draft = LeagueDraft(db, context.league, context.season(db, season_number))
        draft.make_pick(context.my_member['member_id'], context.is_commissioner, release_card_id, roster_position)
        _BotPickRun(context, draft).start()
        return jsonify(_draft_advanced_payload(db, context, draft)), 200


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/draft/resume', methods=['POST'])
@require_auth
@_json_errors
def resume_draft(league_id: str, season_number: int):
    """Restart bot picks that stopped partway. Any member's draft room calls this when a bot seat
    sits on the clock; with a manager on the clock it does nothing. Returns the draft board."""
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id)
        draft = LeagueDraft(db, context.league, context.season(db, season_number))
        if _BotPickRun(context, draft).start():
            return jsonify(_draft_advanced_payload(db, context, draft)), 200
        return jsonify(_draft_payload(context, draft)), 200


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/roster/move', methods=['POST'])
@require_auth
@_json_errors
def move_roster_player(league_id: str, season_number: int):
    """Move one of my drafted players `release_card_id` into the open `to_position`, or swap it
    with `swap_with_card_id`. Works mid-draft (the team builder's roster save doesn't) and
    returns the draft board."""
    payload = request.get_json(silent=True) or {}
    release_card_id = payload.get('release_card_id')
    to_position = payload.get('to_position')
    swap_with_card_id = payload.get('swap_with_card_id')
    if not release_card_id or not (to_position or swap_with_card_id):
        raise _ApiError('release_card_id and to_position or swap_with_card_id are required')
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id)
        season = context.season(db, season_number)
        team = next((t for t in db.get_league_teams(season['season_id']) if t['member_id'] == context.my_member['member_id']), None)
        if team is None:
            raise _ApiError("You don't have a team this season", 404)
        LeagueRosterMove(db, context.league, season, team).move(release_card_id, str(to_position or ''), swap_with_card_id)
        return jsonify(_draft_changed_payload(context, LeagueDraft(db, context.league, season))), 200


# ----------------------------------------------------------
# MARK: - BROUGHT TEAMS (NO DRAFT)
# ----------------------------------------------------------

@leagues_bp.route('/leagues/<league_id>/team_options', methods=['GET'])
@require_auth
@_json_errors
def list_team_options(league_id: str):
    """The caller's own teams, each with its points under the league's rules and what (if anything)
    keeps it out."""
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id)
        return jsonify(LeagueTeamEntries(db, context.league).options(g.user_id)), 200


@leagues_bp.route('/leagues/<league_id>/entry', methods=['PUT'])
@require_auth
@_json_errors
def set_team_entry(league_id: str):
    """Enter `{"team_id"}` as the caller's team for the next season, or take it back out with null."""
    team_id = (request.get_json(silent=True) or {}).get('team_id')
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id)
        latest = db.get_league_season(league_id)
        if latest and latest['status'] != 'complete':
            raise _ApiError(f'Season {latest["season_number"]} is still in progress', 409)
        if team_id is None:
            db.set_league_entry(context.my_member['member_id'], None)
        else:
            LeagueTeamEntries(db, context.league).enter(context.my_member, str(team_id))
        return jsonify(context.payload(db)), 200


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/teams/start', methods=['POST'])
@require_auth
@_json_errors
def start_with_entered_teams(league_id: str, season_number: int):
    """Start season `season_number` in `setup` with copies of the teams everyone entered, filling open
    seats with CPU teams if the league does that."""
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        latest = context.check_can_start(db, season_number)
        season_id = LeagueTeamEntries(db, context.league).start(context.members, season_number)
        if latest:
            db.update_league_season_config(season_id, latest.get('config') or {})
        Notifier(db).league_season_started(context.league, context.members, g.user_id)
        return jsonify(_season_payload(context, db, context.season(db, season_number))), 201


# ----------------------------------------------------------
# MARK: - SEASONS
# ----------------------------------------------------------

def _season_payload(context: _LeagueContext, db: PostgresDB, season: dict) -> dict:
    return _jsonable({
        'season': season,
        'teams': db.get_league_teams(season['season_id']),
        'is_commissioner': context.is_commissioner,
    })


class _LeagueSimJob:
    """Plays one sim chunk in a background thread with its own DB connection, reporting progress
    on the season row (throttled) so the league page can poll it. Shares the MLB sims' per-worker
    slot so a league chunk and a full MLB season never compete for the same dyno's CPU."""

    PROGRESS_WRITE_INTERVAL_SECONDS = 1.0

    def __init__(self, league: dict, season: dict, target: SimTarget) -> None:
        self.league = league
        self.season = season
        self.target = target

    def start(self) -> None:
        threading.Thread(target=self._run, name=f"league-sim-{self.season['season_id'][:8]}", daemon=True).start()

    def _run(self) -> None:
        season_id = self.season['season_id']
        try:
            with PostgresDB() as db:
                last_write = 0.0

                def progress(games_played: int) -> None:
                    nonlocal last_write
                    now = time.monotonic()
                    if now - last_write >= self.PROGRESS_WRITE_INTERVAL_SECONDS:
                        db.update_league_season_job_progress(season_id, games_played)
                        last_write = now

                LeagueSeasonRunner(db, self.league, self.season).run(self.target, progress_callback=progress)
                after = db.get_league_season(self.league['league_id'], self.season['season_number'])
                if after is not None:
                    Notifier(db).league_season_advanced(
                        self.league, db.get_league_members(self.league['league_id']), self.season['status'], after['status'],
                    )
        except LeagueSeasonError as exc:
            self._fail(season_id, str(exc))
        except Exception as exc:
            traceback.print_exc()
            self._fail(season_id, f"The sim failed: {exc}")
        finally:
            _sim_slots.release()

    @staticmethod
    def _fail(season_id: str, message: str) -> None:
        with PostgresDB() as db:
            db.fail_league_season_job(season_id, message)


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>', methods=['GET'])
@require_auth
@_json_errors
def get_season(league_id: str, season_number: int):
    """A season's status, config, sim progress, and summary (standings, leaders, postseason,
    awards). Polled by the league page while a chunk runs."""
    with PostgresDB() as db:
        context = _LeagueContext.load_for_viewer(db, league_id)
        return jsonify(_season_payload(context, db, context.season(db, season_number))), 200


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/config', methods=['PUT'])
@require_auth
@_json_errors
def update_season_config(league_id: str, season_number: int):
    """Games per team and the postseason bracket - settable until the regular season starts."""
    payload = request.get_json(silent=True) or {}
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        season = context.season(db, season_number)
        try:
            config = SeasonConfig(**payload)
        except ValidationError as exc:
            raise _ApiError('; '.join(err['msg'] for err in exc.errors()))
        team_count = len(db.get_league_teams(season['season_id']))
        if config.postseason.teams > team_count:
            raise _ApiError(f'A {config.postseason.teams}-team postseason needs at least {config.postseason.teams} teams; this league has {team_count}')
        if not db.update_league_season_config(season['season_id'], config.model_dump()):
            raise _ApiError('The schedule is locked once the season starts', 409)
        return jsonify(_season_payload(context, db, context.season(db, season_number))), 200


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/start', methods=['POST'])
@require_auth
@_json_errors
def start_season(league_id: str, season_number: int):
    """`setup` -> `regular`: write the schedule. Every lineup and rotation must be filled."""
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        season = context.season(db, season_number)
        LeagueSeasonRunner(db, context.league, season).start()
        return jsonify(_season_payload(context, db, context.season(db, season_number))), 200


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/sim', methods=['POST'])
@require_auth
@_json_errors
def sim_season(league_id: str, season_number: int):
    """Play a chunk in the background: `{"until": "day" | "week" | "regular_end" | "round" |
    "postseason_end"}`. Returns at once with the season marked running; poll the season route."""
    payload = request.get_json(silent=True) or {}
    try:
        target = SimTarget(payload.get('until'))
    except ValueError:
        raise _ApiError(f"until must be one of: {', '.join(t.value for t in SimTarget)}")
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        season = context.season(db, season_number)
        runner = LeagueSeasonRunner(db, context.league, season)
        if season['status'] not in ('regular', 'postseason'):
            raise _ApiError("This season isn't being played", 409)
        runner.validate_rosters()
        if not _sim_slots.acquire(blocking=False):
            raise _ApiError('The simulator is busy - try again in a minute', 503)
        try:
            if not db.claim_league_season_job(season['season_id'], runner.games_remaining(target)):
                raise _ApiError('Games are already being simulated for this season', 409)
            _LeagueSimJob(context.league, season, target).start()
        except BaseException:
            _sim_slots.release()
            raise
        return jsonify(_season_payload(context, db, context.season(db, season_number))), 202


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/games', methods=['GET'])
@require_auth
@_json_errors
def list_season_games(league_id: str, season_number: int):
    """The schedule and results, optionally for one `day` or one `team` (schedule key)."""
    day = request.args.get('day', type=int)
    team = request.args.get('team')
    with PostgresDB() as db:
        context = _LeagueContext.load_for_viewer(db, league_id)
        season = context.season(db, season_number)
        return jsonify(_jsonable(db.get_league_games(season['season_id'], day=day, team_key=team))), 200


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/games/<int:game_index>', methods=['GET'])
@require_auth
@_json_errors
def get_season_game(league_id: str, season_number: int, game_index: int):
    """One game with its linescore and box scores."""
    with PostgresDB() as db:
        context = _LeagueContext.load_for_viewer(db, league_id)
        game = db.get_league_game(context.season(db, season_number)['season_id'], game_index)
        if game is None:
            raise _ApiError('Game not found', 404)
        return jsonify(_jsonable(game)), 200


@leagues_bp.route('/leagues/<league_id>/seasons/run_it_back', methods=['POST'])
@require_auth
@_json_errors
def run_it_back(league_id: str):
    """Start the next season with the same teams: rosters, lineups and frozen cards carry over,
    straight to `setup`. (To redraft instead, start the next season's draft.)"""
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        latest = db.get_league_season(league_id)
        if latest is None or latest['status'] != 'complete':
            raise _ApiError('Finish the current season first', 409)
        new_season_id = db.copy_league_season(
            league_id, latest['season_id'], latest['season_number'] + 1, seed=random.SystemRandom().getrandbits(62),
            is_drafted=context.settings.is_draft,
        )
        if new_season_id is None:
            raise _ApiError('The next season has already started', 409)
        return jsonify(_season_payload(context, db, context.season(db, latest['season_number'] + 1))), 201


@leagues_bp.route('/leagues/<league_id>/history', methods=['GET'])
@require_auth
@_json_errors
def league_history(league_id: str):
    """Every season, newest first: champion, awards, status."""
    with PostgresDB() as db:
        _LeagueContext.load_for_viewer(db, league_id)
        return jsonify(_jsonable(db.get_league_history(league_id))), 200
