"""Leagues: create/join a league over a card pool (Release Builder editions, or a set of Bot or WOTC
cards), draft teams or bring them from the Team Builder, and play seasons of simulated games.

Thin routes over `core/league` (draft rules, bot picks, the season runner) and the league methods
on `PostgresDB`.
A league is made of slots, one per team; whoever manages one is a member. Members can read everything in
their league, and anyone can read one that's open to view (`_LeagueContext.can_view`), signed in or not: those
routes use `_visitors_allowed`. Every other route needs a signed-in user, and only members and the commissioners change anything.
"The commissioner" below is any of them (`LeagueCommissioners`) unless it says the head one.
"""

import random
import re
import threading
import time
import traceback
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime
from functools import wraps
from typing import Optional

from flask import Blueprint, g, jsonify, request
from pydantic import ValidationError

from ..core.card.showdown_player_card import ShowdownPlayerCard
from ..core.database.postgres_db import PostgresDB
from ..core.league import (
    DraftConflict, DraftError, LeagueAlignment, LeagueCardPool, LeagueClubLooks, LeagueCommissioners, LeagueDraft, LeagueListItem, LeagueHistory, LeagueReadiness, LeagueRecap, LeagueRosterMove, LeagueRules, LeagueSeasonAwards, LeagueSeasonCards, LeagueSeasonError, LeagueSeasonRunner, LeagueSettings,
    LeagueTeamEntries, LeagueTeamPreviews, LeagueTeamReport, PoolReserve, PoolSupply, SeasonConfig, SimTarget, SpotDemand,
)
from ..core.notifications import NotificationKind, Notifier
from ..core.simulation.live_card_images import LiveCardImages
from ..core.supabase.realtime_broadcast import RealtimeBroadcaster
from .image_libraries import UserImageLibraries
from .sim import _parse_manager_preference, _sim_slots
from .user_settings import require_auth
from .utils.join_code import JoinCode
from .utils.logo_storage import LogoError, LogoStorage
from .utils.profanity_filter import ProfanityFilter
from .utils.signed_out_payload import SignedOutPayload

leagues_bp = Blueprint('leagues', __name__)

_MAX_EDITIONS = 10
_LEAGUE_NAME_MAX = 80
_SEASON_NAME_MAX = 40
_DISPLAY_NAME_MAX = 40
_OPEN_LEAGUES_LIMIT = 24
_PUBLIC_LEAGUES_LIMIT = 24
_MAX_TEAMS_CHECKED = 100
# WHAT THE COLOR PICKER SENDS: `rgb(r, g, b)` OR HEX
_COLOR_PATTERN = re.compile(r'#(?:[0-9a-f]{3}|[0-9a-f]{6})|rgb\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}\s*\)', re.IGNORECASE)
_SIGN_IN_FOR_IMAGE = "Sign in to see this card's image"
_PRIVATE_POOL_ERROR = "A league anyone can view can't use a private or unpublished release. Publish it, or keep the league invite only."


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
        except (_ApiError, LogoError) as exc:
            return jsonify({'error': str(exc)}), exc.status
        except DraftConflict as exc:
            return jsonify({'error': str(exc)}), 409
        except (DraftError, LeagueSeasonError) as exc:
            return jsonify({'error': str(exc)}), 400
        except Exception as exc:
            traceback.print_exc()
            return jsonify({'error': str(exc)}), 500
    return wrapped


def _visitors_allowed(route):
    """`require_auth` for read-only routes that signed-out visitors can use too, with `g.user_id` None and account ids
    kept out of what they get. A session that's expired is still refused, so a member is never quietly shown a visitor's view."""
    signed_in = require_auth(route)

    @wraps(route)
    def wrapped(**kwargs):
        if request.headers.get('Authorization'):
            return signed_in(**kwargs)
        g.user_id, g.user_email, g.is_admin = None, None, False
        response, status = route(**kwargs)
        return jsonify(SignedOutPayload(kwargs.get('league_id', 'leagues')).clean(response.get_json())), status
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
    """The name a manager shows under: what they asked for, else their profile username."""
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
    release pool, `showdown_set` for a Bot one, or `settings.wotc_sets`
    (else `showdown_set`) for a WOTC one. Only WOTC cards mix Showdown sets: Bot cards next to releases use the releases'."""
    if 'RELEASE' not in settings.pool_sources:
        card_pool = LeagueCardPool.from_settings(settings, str(payload.get('showdown_set') or ''))
        if not all(part.has_known_sets for part in card_pool.parts):
            raise _ApiError('Pick a Showdown set for the card pool')
        return card_pool

    edition_ids = list(dict.fromkeys(str(e) for e in (payload.get('edition_ids') or []) if e))
    if not edition_ids:
        raise _ApiError('Pick at least one edition for the card pool')
    if len(edition_ids) > _MAX_EDITIONS:
        raise _ApiError(f'A league can use up to {_MAX_EDITIONS} editions')
    editions = db.get_league_edition_summaries(edition_ids, g.user_id)
    if len(editions) != len(edition_ids):
        raise _ApiError("One or more editions weren't found, or are in someone else's private release. Only its owner can set a card pool that uses it.", 404)
    if not all(edition['is_shared'] for edition in editions):
        if is_public:
            raise _ApiError(_PRIVATE_POOL_ERROR)
        if not settings.is_draft:
            raise _ApiError("Managers build their own teams in this league, so its editions can't be private or unpublished")
    showdown_sets = {s for edition in editions for s in (edition.get('showdown_sets') or [])}
    if len(showdown_sets) != 1:
        raise _ApiError('Every edition in a league must use the same Showdown set')
    return LeagueCardPool.from_settings(settings, showdown_sets.pop(), edition_ids)


def _is_viewable(visibility: Optional[str]) -> bool:
    """Whether anyone can look at a league, so its card pool has to be one anyone may see."""
    return visibility in ('viewable', 'public')


def _parse_access(payload: dict) -> dict:
    """The `visibility` / `requires_approval` / `is_listed` values given in a create or update payload."""
    access = {}
    if payload.get('visibility') is not None:
        if payload['visibility'] not in PostgresDB.LEAGUE_VISIBILITIES:
            raise _ApiError(f"visibility must be one of {', '.join(PostgresDB.LEAGUE_VISIBILITIES)}")
        access['visibility'] = payload['visibility']
    for key in ('requires_approval', 'is_listed'):
        if payload.get(key) is not None:
            if not isinstance(payload[key], bool):
                raise _ApiError(f'{key} must be true or false')
            access[key] = payload[key]
    return access


def _parse_colors(payload: dict) -> dict:
    """The `primary_color` / `secondary_color` values given in a create or update payload."""
    colors = {key: payload[key] for key in ('primary_color', 'secondary_color') if payload.get(key) is not None}
    for key, color in colors.items():
        if not isinstance(color, str) or not _COLOR_PATTERN.fullmatch(color):
            raise _ApiError(f'{key} must be a hex or rgb() color')
    return colors


@dataclass
class _LeagueContext:
    """One league as the caller sees it. A signed-out one (`g.user_id` None) is never a member."""

    league: dict
    slots: list[dict]
    # THE INVITE TO TAKE OVER ONE OF ITS TEAMS THAT THE CALLER CAME WITH (`get_league_slot_invite`)
    invite: Optional[dict] = None

    @property
    def my_slots(self) -> list[dict]:
        """The teams the caller manages, usually one."""
        return self.managed_by(g.user_id)

    @property
    def my_slot_ids(self) -> list[str]:
        return [slot['slot_id'] for slot in self.my_slots]

    @property
    def is_member(self) -> bool:
        return bool(self.my_slots)

    def managed_by(self, user_id: Optional[str]) -> list[dict]:
        if user_id is None:  # A SIGNED-OUT VISITOR, WHO ISN'T THE MANAGER OF EVERY CPU TEAM
            return []
        return [slot for slot in self.slots if slot.get('user_id') == user_id]

    def slot(self, slot_id: str) -> dict:
        slot = next((s for s in self.slots if s['slot_id'] == slot_id), None)
        if slot is None:
            raise _ApiError('Team not found', 404)
        return slot

    def my_slot(self, slot_id: Optional[str]) -> dict:
        """The caller's slot `slot_id`, which they can leave out when they only have one."""
        mine = self.my_slots if slot_id is None else [s for s in self.my_slots if s['slot_id'] == slot_id]
        if len(mine) != 1:
            raise _ApiError('Say which of your teams this is for' if mine else "That isn't your team", 400 if mine else 403)
        return mine[0]

    def cpu_slot(self, slot_id: str) -> dict:
        slot = self.slot(slot_id)
        if slot.get('user_id'):
            raise _ApiError('That team has a manager, who enters their own')
        return slot

    @property
    def commissioners(self) -> LeagueCommissioners:
        return LeagueCommissioners(self.league)

    @property
    def is_commissioner(self) -> bool:
        return self.commissioners.role(g.user_id) is not None

    @property
    def is_head_commissioner(self) -> bool:
        return self.commissioners.role(g.user_id) == 'head'

    def takes_out_of_league(self, user_id: Optional[str], actor_id: Optional[str] = None) -> bool:
        """Whether `user_id` giving up a team leaves them with none. Raises if `actor_id` (the caller, if not given)
        can't take a commissioner out that way."""
        actor_id = actor_id or g.user_id
        if user_id is None or len(self.managed_by(user_id)) > 1:
            return False
        role = self.commissioners.role(user_id)
        if role == 'head':
            raise _ApiError('The head commissioner has to keep at least one team', 409)
        if role == 'co' and user_id != actor_id and self.commissioners.role(actor_id) != 'head':
            raise _ApiError('Only the head commissioner can take a co-commissioner out of the league', 403)
        return True

    @property
    def is_open_to_view(self) -> bool:
        """Viewable by anyone, signed in or not. A card pool that has since gone private hides the league too."""
        return _is_viewable(self.league['visibility']) and self.league['is_pool_shared']

    @property
    def can_view(self) -> bool:
        return self.is_open_to_view or self.is_member

    def can_view_team(self, db: PostgresDB, team_id: str) -> bool:
        """Any team that has played a season here, for anyone who can view the league. The teams entered for the next
        season are their managers' own Team Builder teams, so only members see those."""
        try:
            uuid.UUID(team_id)
        except ValueError:
            return False
        played = db.get_league_team_context(team_id)
        if played is not None:
            return played['league_id'] == self.league['league_id']
        if not self.is_member or self.settings.is_draft:
            return False
        return any(entry['team_id'] == team_id for entry in db.get_league_entries(self.league['league_id']))

    def team_previews(self, db: PostgresDB, shows_entered: bool) -> tuple[LeagueTeamPreviews, dict[str, str]]:
        """What previews the teams on the Teams tab (the season's, or with `shows_entered` the ones entered for the next,
        which only members see), and each one's team id -> whose image libraries its cards are shown in: its manager's, or the head
        commissioner's for a CPU team."""
        season = db.get_league_season(self.league['league_id'])
        league = self.league
        if not self.settings.is_draft and (season is None or season['status'] == 'complete'):
            teams = db.get_league_entries(league['league_id']) if shows_entered else []
        elif season:
            teams = db.get_league_teams(season['season_id'])
            league = LeagueRules.in_season(league, season) if season.get('rules') else league
        else:
            teams = []
        managers = {slot['slot_id']: slot['user_id'] for slot in self.slots}
        return LeagueTeamPreviews(db, league), {team['team_id']: managers.get(team['slot_id']) or league['commissioner_user_id'] for team in teams}

    def full_cards(self, db: PostgresDB, team_id: str, card_ids: list[str]) -> dict[str, ShowdownPlayerCard]:
        """Full cards by id, as `team_id` has them: kept for its season, or as they are now for a team entered for the next."""
        kept = db.get_league_cards(self.league['league_id'], card_ids) if db.get_league_team_context(team_id) else {}
        wanted = {card_id for card_id in card_ids if card_id not in kept}
        unkept = [{'card_id': card_id, 'card_source': source} for source, card_id in db.get_team_roster_cards(team_id) if card_id in wanted] if wanted else []
        return {
            **{card_id: ShowdownPlayerCard(**card) for card_id, card in kept.items()},
            **(db.fetch_cards_for_roster_slots(unkept) if unkept else {}),
        }

    def reuse_card_images(self, db: PostgresDB, previews: list[dict], library_owners: dict[str, str]) -> None:
        """Fill in top cards' images that were made for another team. Every season's teams are new ones, so without this
        each card would be asked for one at a time again."""
        missing = [(preview['team_id'], card) for preview in previews if preview['is_full'] for card in preview['top_cards'] if not card['thumbnail_path']]
        made = db.get_league_card_image_paths(list({card['card_id'] for _, card in missing}))
        missing = [(team_id, card) for team_id, card in missing if card['card_id'] in made]
        if not missing:
            return
        # EITHER ALL OF THEM ARE IN A SEASON OR NONE ARE
        cards = self.full_cards(db, missing[0][0], list(made))
        images = {user_id: LiveCardImages(UserImageLibraries.for_card_build(user_id)) for user_id in {library_owners[team_id] for team_id, _ in missing}}
        found: dict[tuple[str, str], str] = {}
        for team_id, top_card in missing:
            card = cards.get(top_card['card_id'])
            path = images[library_owners[team_id]].expected_thumbnail_path(card) if card else None
            if path in made[top_card['card_id']]:
                top_card['thumbnail_path'] = found[(team_id, top_card['card_id'])] = path
        db.save_league_card_images(found)

    @property
    def is_full(self) -> bool:
        return len(self.slots) >= self.settings.team_count

    @property
    def settings(self) -> LeagueSettings:
        return LeagueSettings(**(self.league.get('settings') or {}))

    @property
    def alignment(self) -> LeagueAlignment:
        return LeagueAlignment(self.settings)

    @classmethod
    def load_for_viewer(cls, db: PostgresDB, league_id: str) -> '_LeagueContext':
        """For read-only routes: members, and anyone at all when the league is open to view."""
        context = cls.load(db, league_id, require_member=False)
        if not context.can_view:
            if g.user_id is None:
                raise _ApiError('Sign in to see this league', 401)
            raise _ApiError('You are not a member of this league', 403)
        return context

    @classmethod
    def load(cls, db: PostgresDB, league_id: str, require_member: bool = True, require_commissioner: bool = False) -> '_LeagueContext':
        league = db.get_league(league_id)
        if league is None:
            raise _ApiError('League not found', 404)
        context = cls(league=league, slots=db.get_league_slots(league_id))
        if require_member and not context.is_member:
            raise _ApiError('You are not a member of this league', 403)
        if require_commissioner and not context.is_commissioner:
            raise _ApiError('Only the commissioner can do that', 403)
        return context

    def season(self, db: PostgresDB, season_number: Optional[int] = None) -> dict:
        season = db.get_league_season(self.league['league_id'], season_number)
        if season is None:
            raise _ApiError('Season not found', 404)
        return season

    def team_count_under(self, settings: LeagueSettings) -> int:
        """How many teams the next season has under `settings`: the league's own once its first season has set them."""
        return len(self.slots) if self.league['status'] != 'open' else settings.team_count

    def payload(self, db: PostgresDB) -> dict:
        season = db.get_league_season(self.league['league_id'])
        if season and season['status'] != 'complete' and season.get('rules'):
            # WHILE A SEASON IS ON, ITS RULES ARE THE LEAGUE'S. RUNNING ONE BACK CAN LEAVE NEWER ONES WAITING FOR THE NEXT
            return _LeagueContext(LeagueRules.in_season(self.league, season), self.slots)._payload(db, season)
        return self._payload(db, season)

    def _payload(self, db: PostgresDB, season: Optional[dict]) -> dict:
        return _jsonable({
            # THE CODE IS FOR MEMBERS TO SHARE; SOMEONE LOOKING IN DOESN'T GET IT
            'league': {**self.league, 'rule_changes': LeagueRules.changes_since_season(self.league, season),
                       **({} if self.is_member else {'join_code': None})},
            # `allowed_card_teams`: THE TEAM CODES A SLOT'S CARDS MAY HAVE, NULL FOR ANY
            # `manager_preference`: ONLY FOR THE TEAM'S OWN MANAGER TO SEE
            'slots': [{**slot, 'allowed_card_teams': self.alignment.allowed_card_teams(slot),
                       'manager_preference': slot.get('manager_preference') if slot['slot_id'] in self.my_slot_ids else None}
                      for slot in self.slots],
            'mlb_clubs': self.mlb_clubs(),
            'join_requests': db.get_league_join_requests(self.league['league_id'])
                             if self.is_commissioner and self.league['status'] == 'open' else [],
            'season': LeagueSeasonAwards(season).visible_season() if season else None,
            'seasons': db.get_league_season_names(self.league['league_id']),
            'teams': db.get_league_teams(season['season_id']) if season else [],
            # LEAGUES WITHOUT A DRAFT: WHO HAS A TEAM IN FOR THE NEXT SEASON
            'entries': self.entries(db),
            'my_slot_ids': self.my_slot_ids,
            'is_commissioner': self.is_commissioner,
            'is_head_commissioner': self.is_head_commissioner,
            'chat_unread_count': self.chat_unread_count(db),
        })

    def chat_unread_count(self, db: PostgresDB) -> int:
        """0 for anyone who isn't a member, and when it can't be counted: the rest of the league page still has to load."""
        if not self.is_member:
            return 0
        try:
            return db.count_unread_league_chat(self.league['league_id'], g.user_id)
        except Exception:
            traceback.print_exc()
            return 0

    def entries(self, db: PostgresDB) -> list[dict]:
        """The teams entered for the next season, as the league will show them. In their own looks if MLB's clubs can't be reached."""
        if self.settings.is_draft:
            return []
        entries = db.get_league_entries(self.league['league_id'])
        try:
            return LeagueClubLooks(db, self.league).on_entries(entries, self.slots)
        except Exception:
            traceback.print_exc()
            return entries

    def mlb_clubs(self) -> list[dict]:
        """The clubs this league picks from. Empty when it doesn't use any, or MLB can't be reached right now:
        the rest of the league page still has to load."""
        try:
            return self.alignment.payload()
        except Exception:
            traceback.print_exc()
            return []

    def check_can_start(self, db: PostgresDB, season_number: int) -> Optional[dict]:
        """The latest season (None before the first), once `season_number` is confirmed as the next to start."""
        latest = db.get_league_season(self.league['league_id'])
        expected = (latest['season_number'] + 1) if latest else 1
        if season_number != expected:
            raise _ApiError(f'The next season to start is season {expected}', 409)
        self.check_between_seasons(db)
        return latest

    def check_between_seasons(self, db: PostgresDB) -> None:
        latest = db.get_league_season(self.league['league_id'])
        if latest and latest['status'] != 'complete':
            raise _ApiError(f'Season {latest["season_number"]} is still in progress', 409)

    def preview(self, db: PostgresDB) -> dict:
        """What someone sees before joining: who's in, the seats left, the card pool and the rules."""
        league = self.league
        request_row = next(iter(db.get_league_join_requests(league['league_id'], user_id=g.user_id)), None)
        return _jsonable({
            **{key: league[key] for key in ('league_id', 'name', 'status', 'showdown_set', 'settings', 'visibility', 'requires_approval',
                                         'primary_color', 'secondary_color', 'logo_url')},
            'commissioner_name': next((m['display_name'] for m in self.slots if m['user_id'] == league['commissioner_user_id']), None),
            'slots': [
                {
                    'display_name': m['display_name'], 'avatar_url': m['avatar_url'], 'is_bot': m['user_id'] is None,
                    'commissioner_role': self.commissioners.role(m['user_id']),
                }
                for m in self.slots
            ],
            'editions': [
                {key: edition[key] for key in ('edition_id', 'name', 'release_name', 'card_count')}
                for edition in db.get_league_edition_summaries(league['edition_ids'], None)
            ],
            'invited_team': self.invited_team(db),
            'is_member': self.is_member,
            'my_request_status': request_row['status'] if request_row else None,
        })

    def invited_team(self, db: PostgresDB) -> Optional[dict]:
        """The team the caller's invite hands over, for its preview."""
        if self.invite is None:
            return None
        slot = self.slot(self.invite['slot_id'])
        season = db.get_league_season(self.league['league_id'])
        teams = db.get_league_teams(season['season_id']) if season else []
        team = next((team for team in teams if team['slot_id'] == slot['slot_id']), None)
        return {
            'name': team['name'] if team else None,
            'manager_name': slot['display_name'] if slot.get('user_id') else None,
            'is_mine': slot.get('user_id') == g.user_id,
        }

    def hand_over(self, db: PostgresDB, slot_id: str, user_id: str, display_name: str, actor_id: str, invite_code: Optional[str] = None) -> '_LeagueContext':
        """Give a team to another manager on commissioner `actor_id`'s say. Returns the league as it is after."""
        old_user_id = self.slot(slot_id).get('user_id')
        if user_id == old_user_id:
            raise _ApiError(f'{display_name} already manages that team')
        is_last = self.takes_out_of_league(old_user_id, actor_id)
        inherited_fields = LeagueTeamEntries(db, self.league).inherited_fields()
        if not db.set_league_slot_manager(self.league['league_id'], slot_id, user_id, display_name, inherited_fields, invite_code):
            raise _ApiError('That team just changed hands, or games are being simulated. Try again in a minute.', 409)
        if is_last:
            Notifier(db).league_member_removed(self.league, old_user_id, actor_id)
        after = _LeagueContext.load(db, self.league['league_id'], require_member=False)
        _recheck_entries(db, after, {slot_id})
        _seat_changed_mid_draft(db, after)
        return after

    def slot_invite_code(self, db: PostgresDB, slot_id: str) -> str:
        """The code that hands a team over, made if it has none."""
        user_id = self.slot(slot_id).get('user_id')
        self.takes_out_of_league(user_id)  # RAISES IF THE CALLER COULDN'T HAND IT OVER THEMSELVES
        code = JoinCode.generate(db.is_league_join_code_taken)
        if code is None:
            raise _ApiError("Couldn't make an invite. Try again.", 503)
        return db.create_league_slot_invite(slot_id, user_id, code, g.user_id)

    def invite_problem(self, db: PostgresDB, slot_id: str, user: dict) -> Optional[str]:
        """Why a team's invite can't be sent to `user`, if it can't."""
        if user['user_id'] == self.slot(slot_id).get('user_id'):
            return 'Already runs this team'
        if user['user_id'] == g.user_id:
            return "That's you. Use Change manager to take a team yourself."
        if not Notifier(db).can_reach(user['user_id'], NotificationKind.LEAGUE_INVITE):
            return 'Has league notifications turned off. Send them the link instead.'
        return None

    def accept_invite(self, db: PostgresDB, requested_name) -> dict:
        """Take over the team the caller's invite is for, whether or not they're already in the league."""
        mine = self.my_slots
        display_name = mine[0]['display_name'] if mine else _display_name(db, requested_name)
        after = self.hand_over(db, self.invite['slot_id'], g.user_id, display_name, self.invite['created_by'], self.invite['code'])
        if not mine:
            Notifier(db).league_joined(self.league, g.user_id, is_full=False)
        return {'state': after.payload(db)}

    def join(self, db: PostgresDB, requested_name) -> tuple[dict, int]:
        """Take a seat, or ask the commissioner for one. The body is `{state}` once they're in, or
        `{preview}` (with their request on it) while they wait. An invite to a team needs no seat or approval."""
        if self.invite is not None:
            return self.accept_invite(db, requested_name), 200
        if self.is_member:
            return {'state': self.payload(db)}, 200
        league_id = self.league['league_id']
        if self.is_full or self.league['status'] != 'open':
            raise _ApiError('This league is full or has already started', 409)
        display_name = _display_name(db, requested_name)
        if self.league['requires_approval']:
            if db.create_league_join_request(league_id, g.user_id, display_name):
                Notifier(db).league_join_requested(self.league, g.user_id)
            return {'preview': self.preview(db)}, 202
        self.add_slot(db, g.user_id, display_name)
        joined = _LeagueContext.load(db, league_id)
        Notifier(db).league_joined(self.league, g.user_id, is_full=joined.is_full)
        return {'state': joined.payload(db)}, 200

    def approve(self, db: PostgresDB, user_id: str) -> None:
        """Give a requester their seat, including one declined earlier."""
        request_row = next(iter(db.get_league_join_requests(self.league['league_id'], user_id=user_id)), None)
        if request_row is None:
            raise _ApiError('That request is no longer there', 404)
        self.add_slot(db, user_id, request_row['display_name'])

    def add_slot(self, db: PostgresDB, user_id: str, display_name: str, allow_extra: bool = False) -> None:
        if db.add_league_slots(self.league['league_id'], [(user_id, display_name)], max_slots=self.settings.team_count, allow_extra=allow_extra) is None:
            raise _ApiError('This league is full or has already started', 409)


def _league_by_code(db: PostgresDB, code: str) -> _LeagueContext:
    """The league a code leads to: its own, or one that hands over one of its teams."""
    code = JoinCode.normalize(code)
    league = db.get_league_by_code(code)
    if league is not None:
        return _LeagueContext(league=league, slots=db.get_league_slots(league['league_id']))
    invite = db.get_league_slot_invite(code)
    if invite is not None:
        context = _LeagueContext.load(db, invite['league_id'], require_member=False)
        if context.commissioners.role(invite['created_by']) is not None:
            context.invite = invite
            return context
    raise _ApiError("That code doesn't lead to a league. If it was an invite, it may have been used or turned off.", 404)


def _draft_payload(context: _LeagueContext, draft: LeagueDraft) -> dict:
    return _jsonable({
        'season': draft.season,
        'draft': draft.state(viewer_slot_ids=context.my_slot_ids),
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

    A failure is logged and kept as `problem` rather than raised, since what came before it is saved. Either way the draft
    rooms restart a run that stops early (`resume_draft`)."""

    MAX_PICKS_IN_REQUEST = 24

    def __init__(self, context: _LeagueContext, draft: LeagueDraft) -> None:
        self.league = context.league
        self.season_number = draft.season['season_number']
        self.draft = draft
        self.round_size = max(2, len(context.slots))
        self.problem: Optional[str] = None

    def start(self) -> bool:
        """Make the picks. Returns whether any were made."""
        # TWO ROUNDS IS THE LONGEST GAP BETWEEN ONE MANAGER'S PICKS IN A SNAKE DRAFT
        limit = min(self.round_size * 2, self.MAX_PICKS_IN_REQUEST)
        try:
            made = self.draft.run_bot_picks(limit=limit)
            up_next = self.draft.board().on_the_clock if len(made) == limit else None
        except Exception as exc:
            traceback.print_exc()
            self.problem = str(exc) if isinstance(exc, DraftError) else "Something went wrong making the CPU's pick."
            return False
        self._prepare_images_if_done(self.draft)
        if up_next and LeagueDraft.is_cpu_seat(up_next):
            threading.Thread(target=self._finish, name=f"league-draft-{self.league['league_id'][:8]}", daemon=True).start()
        return bool(made)

    def _prepare_images_if_done(self, draft: LeagueDraft) -> None:
        if draft.season['status'] == 'setup':  # THE LAST PICK MOVES IT THERE
            _TopCardImages.prepare(self.league['league_id'])

    def _finish(self) -> None:
        try:
            with PostgresDB() as db:
                draft = LeagueDraft(db, self.league, db.get_league_season(self.league['league_id'], self.season_number))
                # EACH ROUND REREADS THE BOARD, SO A MANAGER WHO TAKES THEIR SEAT BACK GETS THEIR NEXT PICK
                while draft.run_bot_picks(limit=self.round_size):
                    RealtimeBroadcaster().league_draft_changed(self.league['league_id'], self.season_number)
                self._prepare_images_if_done(draft)
                Notifier(db).league_draft_advanced(self.league, None, draft.board().on_the_clock)
                # AFTER THE NOTIFICATION, SO AN OPEN DRAFT ROOM TAKES IT BACK
                RealtimeBroadcaster().league_draft_changed(self.league['league_id'], self.season_number)
        except Exception:
            traceback.print_exc()


class _TopCardImages:
    """Renders the top cards of a league's full teams before anyone opens the Teams tab.

    Leagues wait in line for one background thread, which renders a card at a time, so a big league filling up
    doesn't crowd out requests. Nothing depends on it finishing: a tile asks for any image it finds missing
    (`league_team_card_thumbnail`)."""

    _waiting: list[str] = []
    _is_running = False
    _guard = threading.Lock()

    @classmethod
    def prepare(cls, league_id: str) -> None:
        """Get in line, after a team that could be full was added."""
        with cls._guard:
            if league_id not in cls._waiting:
                cls._waiting.append(league_id)
            if cls._is_running:
                return
            cls._is_running = True
        threading.Thread(target=cls._run, name='league-card-images', daemon=True).start()

    @classmethod
    def _run(cls) -> None:
        while True:
            with cls._guard:
                if not cls._waiting:
                    cls._is_running = False
                    return
                league_id = cls._waiting.pop(0)
            try:
                cls.render_missing(league_id)
            except Exception:
                traceback.print_exc()

    @staticmethod
    def render_missing(league_id: str) -> None:
        with PostgresDB() as db:
            context = _LeagueContext.load(db, league_id, require_member=False)
            team_previews, library_owners = context.team_previews(db, shows_entered=True)
            previews = team_previews.for_teams(list(library_owners))
            context.reuse_card_images(db, previews, library_owners)
            missing = [(preview['team_id'], card['card_id']) for preview in previews if preview['is_full']
                       for card in preview['top_cards'] if not card['thumbnail_path']]
            if not missing:
                return
            cards = context.full_cards(db, missing[0][0], list({card_id for _, card_id in missing}))
        images = {user_id: LiveCardImages(UserImageLibraries.for_card_build(user_id)) for user_id in {library_owners[team_id] for team_id, _ in missing}}
        for team_id, card_id in missing:
            if card_id not in cards:
                continue
            try:
                # NO CONNECTION IS HELD WHILE IT RENDERS
                path = images[library_owners[team_id]].thumbnail_path(cards[card_id])
                with PostgresDB() as db:
                    db.save_league_card_images({(team_id, card_id): path})
            except Exception:  # ONE BAD CARD (OR A TEAM DELETED MEANWHILE) DOESN'T STOP THE REST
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
    becomes commissioner, managing the first team."""
    payload = request.get_json(silent=True) or {}
    name = _clean_name(payload.get('name'), 'League name', _LEAGUE_NAME_MAX)
    settings = _parse_settings({'game_rules': {}, **(payload.get('settings') or {})})  # LEFT OUT, A NEW LEAGUE'S DEFAULTS
    access = _parse_access(payload)
    colors = _parse_colors(payload)

    with PostgresDB() as db:
        card_pool = _parse_card_pool(db, payload, settings, is_public=_is_viewable(access.get('visibility')))
        _check_pool_size(db, card_pool, settings, settings.team_count)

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
            **colors,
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


@leagues_bp.route('/leagues/public', methods=['GET'])
@_visitors_allowed
@_json_errors
def list_public_leagues():
    """Leagues whose commissioners show them in the Leagues page's Public Leagues, for anyone to look through."""
    with PostgresDB() as db:
        return jsonify(_jsonable([LeagueListItem(row).payload() for row in db.list_public_leagues(g.user_id, limit=_PUBLIC_LEAGUES_LIMIT)])), 200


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
        context = _LeagueContext.load_for_viewer(db, league_id)
        if context.league['visibility'] != 'public' and not context.is_member:
            raise _ApiError("You need an invite to join this league. Ask the commissioner for the code or link.", 403)
        body, status = context.join(db, payload.get('display_name'))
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
        Notifier(db).league_request_answered(context.league, user_id, g.user_id, is_approved=payload['approve'])
        return jsonify(_LeagueContext.load(db, league_id).payload(db)), 200


@leagues_bp.route('/leagues/<league_id>', methods=['GET'])
@_visitors_allowed
@_json_errors
def get_league(league_id: str):
    """League, slots, latest season and its teams. Polled by the league page."""
    with PostgresDB() as db:
        return jsonify(_LeagueContext.load_for_viewer(db, league_id).payload(db)), 200


@leagues_bp.route('/leagues/<league_id>/chat/read', methods=['POST'])
@require_auth
@_json_errors
def mark_chat_read(league_id: str):
    """The caller has read the league's chat up to `{"message_id"}`. The messages themselves are comments on the
    league (`LeagueCommentSubject`)."""
    message_id = (request.get_json(silent=True) or {}).get('message_id')
    try:
        uuid.UUID(message_id)
    except (TypeError, ValueError, AttributeError):
        raise _ApiError('message_id is required')
    with PostgresDB() as db:
        _LeagueContext.load(db, league_id)
        db.mark_league_chat_read(league_id, g.user_id, message_id)
        Notifier(db).league_chat_seen(league_id, g.user_id)
        return jsonify({'read': True}), 200


@leagues_bp.route('/leagues/<league_id>/teams/<team_id>', methods=['GET'])
@_visitors_allowed
@_json_errors
def get_league_team(league_id: str, team_id: str):
    """One team's full roster, lineups and rotation, read-only. League teams are private everywhere else."""
    with PostgresDB() as db:
        context = _LeagueContext.load_for_viewer(db, league_id)
        team = db.get_teams([team_id]).get(team_id) if context.can_view_team(db, team_id) else None
        if team is None:
            raise _ApiError('Team not found', 404)
        entry = next((entry for entry in context.entries(db) if entry['team_id'] == team_id), None)
        if entry:  # STILL ITS MANAGER'S OWN TEAM, BUT SHOWN HERE THE WAY THE LEAGUE WILL
            team.update({key: entry[key] for key in ('abbreviation', 'primary_color', 'secondary_color')})
        return jsonify(_jsonable(team)), 200


@leagues_bp.route('/leagues/<league_id>/team_previews', methods=['GET'])
@_visitors_allowed
@_json_errors
def list_team_previews(league_id: str):
    """Each team's points and best cards, for the Teams tab. Apart from the league payload, which is polled."""
    with PostgresDB() as db:
        context = _LeagueContext.load_for_viewer(db, league_id)
        team_previews, library_owners = context.team_previews(db, shows_entered=context.is_member)
        previews = team_previews.for_teams(list(library_owners))
        context.reuse_card_images(db, previews, library_owners)
        return jsonify(previews), 200


@leagues_bp.route('/leagues/<league_id>/teams/<team_id>/cards/<card_id>/thumbnail', methods=['GET'])
@_visitors_allowed
@_json_errors
def league_team_card_thumbnail(league_id: str, team_id: str, card_id: str):
    """`{thumbnail_path}` of one of a full team's top cards. Rendered with its manager's image libraries the first time
    (a few seconds), then kept for everyone. Signed-out visitors only get ones already made."""
    with PostgresDB() as db:
        context = _LeagueContext.load_for_viewer(db, league_id)
        previews, teams = context.team_previews(db, shows_entered=context.is_member)
        top_card = previews.top_card(team_id, card_id) if team_id in teams else None
        if top_card is None:
            raise _ApiError('Card not found', 404)
        if top_card['thumbnail_path']:
            return jsonify({'thumbnail_path': top_card['thumbnail_path']}), 200
        if g.user_id is None:
            raise _ApiError(_SIGN_IN_FOR_IMAGE, 401)
        card = context.full_cards(db, team_id, [card_id]).get(card_id)
    if card is None:
        raise _ApiError('Card not found', 404)
    # NO CONNECTION IS HELD WHILE IT RENDERS
    thumbnail_path = LiveCardImages(UserImageLibraries.for_card_build(teams[team_id])).thumbnail_path(card)
    with PostgresDB() as db:
        db.save_league_card_images({(team_id, card_id): thumbnail_path})
    return jsonify({'thumbnail_path': thumbnail_path}), 200


@leagues_bp.route('/leagues/<league_id>', methods=['PATCH'])
@require_auth
@_json_errors
def update_league(league_id: str):
    """Rename the league, change its colors, whether teams show as their MLB clubs (`uses_club_looks`), who can find and join it or whether it's in Public Leagues (`is_listed`) anytime. Its rules (`settings`, and `showdown_set` or
    `edition_ids` for the card pool) can change until the first season starts, and between seasons. Its simulation
    settings alone (`{"settings": {"game_rules"}}`) can change until a season's first game is played."""
    payload = request.get_json(silent=True) or {}
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        name = _clean_name(payload['name'], 'League name', _LEAGUE_NAME_MAX) if 'name' in payload else None
        access = _parse_access(payload)
        colors = _parse_colors(payload)
        uses_club_looks = payload.get('uses_club_looks')
        if uses_club_looks is not None and not isinstance(uses_club_looks, bool):
            raise _ApiError('uses_club_looks must be true or false')
        if any(payload.get(key) for key in ('settings', 'showdown_set', 'edition_ids')):
            _change_rules(db, context, payload, is_public=_is_viewable(access.get('visibility', context.league['visibility'])))
        elif _is_viewable(access.get('visibility')) and not context.league['is_pool_shared']:
            raise _ApiError(_PRIVATE_POOL_ERROR)
        db.update_league(league_id, name=name, uses_club_looks=uses_club_looks, **access, **colors)
        updated = _LeagueContext.load(db, league_id)
        if uses_club_looks is not None and (season := db.get_league_season(league_id)):
            LeagueClubLooks.apply(db, updated.league, season)
        return jsonify(updated.payload(db)), 200


@leagues_bp.route('/leagues/<league_id>/logo', methods=['POST'])
@require_auth
@_json_errors
def upload_league_logo(league_id: str):
    """Set the league's logo from an uploaded image (`logo`, JPG or PNG). Commissioner only."""
    with PostgresDB() as db:
        _LeagueContext.load(db, league_id, require_commissioner=True)
        db.set_league_logo(league_id, LogoStorage.for_league(league_id).save(request.files.get('logo')))
        return jsonify(_LeagueContext.load(db, league_id).payload(db)), 200


@leagues_bp.route('/leagues/<league_id>/logo', methods=['DELETE'])
@require_auth
@_json_errors
def delete_league_logo(league_id: str):
    with PostgresDB() as db:
        _LeagueContext.load(db, league_id, require_commissioner=True)
        db.set_league_logo(league_id, None)
        LogoStorage.for_league(league_id).delete()
        return jsonify(_LeagueContext.load(db, league_id).payload(db)), 200


def _change_rules(db: PostgresDB, context: _LeagueContext, payload: dict, is_public: bool) -> None:
    """Apply the rule changes in an update payload to the league's next season. Teams already entered are checked
    against them: one that no longer fits stays in, marked with why."""
    league, league_id = context.league, context.league['league_id']
    latest = db.get_league_season(league_id)
    if latest and latest['status'] != 'complete':
        if set(payload.get('settings') or {}) == {'game_rules'} and not payload.get('showdown_set') and not payload.get('edition_ids'):
            return _change_game_rules(db, context, latest, payload['settings']['game_rules'])
        raise _ApiError(f"The rules are locked until season {latest['season_number']} is over", 409)

    old = LeagueRules.of(league)
    settings = _parse_settings({**old.settings.model_dump(), **(payload.get('settings') or {})})
    card_pool, is_new_pool = _changed_card_pool(db, old, payload, settings, is_public)
    if not is_new_pool and is_public and not league['is_pool_shared']:
        raise _ApiError(_PRIVATE_POOL_ERROR)

    new = LeagueRules(settings, card_pool.showdown_set, tuple(card_pool.edition_ids))
    problem = old.change_problem(new, league['status'], len(context.slots))
    if problem:
        raise _ApiError(problem, 409)
    is_news = old.differs(new)
    if is_news:
        _check_pool_size(db, card_pool, settings, context.team_count_under(settings))
    if not db.set_league_rules(league_id, new.as_row(), new.moved_clubs(context.slots), replaced=old.as_row() if is_news else None):
        raise _ApiError('The season just started, or someone joined. Refresh and try again.', 409)
    if is_news:
        _recheck_entries(db, _LeagueContext.load(db, league_id))
        Notifier(db).league_rules_changed(league, context.slots, g.user_id)


def _changed_card_pool(db: PostgresDB, old: LeagueRules, payload: dict, settings: LeagueSettings, is_public: bool) -> tuple[LeagueCardPool, bool]:
    """The card pool a league would have after an update payload, and whether that's a different one. One that stays the same
    isn't checked again, since a co-commissioner may not be able to use the head commissioner's private release."""
    asked_editions = {str(edition_id) for edition_id in payload.get('edition_ids') or []}
    is_new = (bool(asked_editions) and asked_editions != set(old.edition_ids)) if 'RELEASE' in settings.pool_sources \
        else payload.get('showdown_set') not in (None, '', old.showdown_set)
    if is_new:
        return _parse_card_pool(db, payload, settings, is_public), True
    return LeagueCardPool.from_settings(settings, old.showdown_set, list(old.edition_ids)), False


def _change_game_rules(db: PostgresDB, context: _LeagueContext, season: dict, game_rules: dict) -> None:
    """Change the simulation settings `season` will play under, before its first game."""
    old = LeagueRules.of(LeagueRules.in_season(context.league, season))
    settings = _parse_settings({**old.settings.model_dump(), 'game_rules': game_rules})
    if settings == old.settings:
        return
    if not db.set_league_game_rules(season['league_id'], season['season_id'], settings.model_dump()['game_rules'], replaced=old.as_row()):
        raise _ApiError(f"Season {season['season_number']} has started playing, so its simulation settings are locked until it's over", 409)
    Notifier(db).league_rules_changed(context.league, context.slots, g.user_id)


def _check_pool_size(db: PostgresDB, card_pool: LeagueCardPool, settings: LeagueSettings, team_count: int) -> None:
    """Raise DraftError unless there are enough cards to go around."""
    LeagueDraft.check_pool(db, *_pool_to_cover(card_pool, settings, team_count))


def _pool_to_cover(card_pool: LeagueCardPool, settings: LeagueSettings, team_count: int) -> tuple[LeagueCardPool, LeagueSettings, int]:
    """What `LeagueDraft.check_pool` takes, with the cards counted the way teams use them up. Where brought teams may share
    cards, the pool only has to cover one roster."""
    if settings.is_draft:
        return card_pool, settings, team_count
    return replace(card_pool, one_card_per_player=settings.team_overlap == 'player'), settings, 1 if settings.team_overlap == 'allowed' else team_count


@leagues_bp.route('/leagues/card_pool/size', methods=['POST'])
@require_auth
@_json_errors
def card_pool_size():
    """How many cards the rules being set have to draw on, against how many the teams need. Takes the `settings`, `showdown_set` and
    `edition_ids` of creating a league, or of updating `league_id` (commissioner only). `thinnest` is the kind of roster
    spot with the least to spare, `problem` why the pool can't fill the rosters. The points cap isn't checked here."""
    payload = request.get_json(silent=True) or {}
    with PostgresDB() as db:
        if payload.get('league_id'):
            context = _LeagueContext.load(db, str(payload['league_id']), require_commissioner=True)
            old = LeagueRules.of(context.league)
            settings = _parse_settings({**old.settings.model_dump(), **(payload.get('settings') or {})})
            card_pool, _ = _changed_card_pool(db, old, payload, settings, is_public=False)
            team_count = context.team_count_under(settings)
        else:
            settings = _parse_settings(payload.get('settings') or {})
            card_pool, team_count = _parse_card_pool(db, payload, settings, is_public=False), settings.team_count
        card_pool, settings, team_count = _pool_to_cover(card_pool, settings, team_count)
        supply = PoolSupply.from_rows(db.count_league_card_pool(card_pool, max_age=PoolReserve.MAX_COUNT_AGE))
        thinnest = supply.thinnest(SpotDemand.of_league(settings, team_count))
        return jsonify({
            'available': supply.total,
            'needed': settings.roster_size * team_count,
            'team_count': team_count,
            'counts_players': card_pool.one_card_per_player,
            'thinnest': thinnest and {**asdict(thinnest), 'is_thin': thinnest.available < thinnest.needed * PoolSupply.THIN_RATIO},
            'problem': supply.problem(settings, team_count, card_pool.one_card_per_player),
        }), 200


def _recheck_entries(db: PostgresDB, context: _LeagueContext, slot_ids: Optional[set[str]] = None) -> None:
    """Check the teams entered for the next season (just `slot_ids`' ones, if given) after something they have to fit changed."""
    if not context.settings.is_draft:
        LeagueTeamEntries(db, context.league).recheck(context.slots, slot_ids)


def _assignee(context: _LeagueContext) -> tuple[str, str]:
    """`(user_id, display_name)` of the manager the commissioner named, who has to be in the league already."""
    user_id = (request.get_json(silent=True) or {}).get('user_id')
    held = context.managed_by(user_id) if user_id else []
    if not held:
        raise _ApiError('Pick someone who is already in this league')
    return user_id, held[0]['display_name']


@leagues_bp.route('/leagues/<league_id>/slots', methods=['POST'])
@require_auth
@_json_errors
def add_slot(league_id: str):
    """The commissioner gives `{"user_id"}`, already in the league, another team to manage - only before the first season."""
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        user_id, display_name = _assignee(context)
        context.add_slot(db, user_id, display_name, allow_extra=True)
        Notifier(db).league_team_assigned(context.league, user_id, g.user_id)
        return jsonify(_LeagueContext.load(db, league_id).payload(db)), 201


@leagues_bp.route('/leagues/<league_id>/slots/<slot_id>', methods=['DELETE'])
@require_auth
@_json_errors
def remove_slot(league_id: str, slot_id: str):
    """The commissioner removes a team, or its manager gives it up - only before the first draft. Someone's
    last team takes them out of the league."""
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id)
        user_id = context.slot(slot_id).get('user_id')
        if not context.is_commissioner and user_id != g.user_id:
            raise _ApiError('Only the commissioner can remove other members', 403)
        is_last = context.takes_out_of_league(user_id)
        if not db.remove_league_slot(league_id, slot_id):
            raise _ApiError('Members can only leave before the first season starts', 409)
        if is_last:
            Notifier(db).league_member_removed(context.league, user_id, g.user_id)
        return jsonify(_LeagueContext.load(db, league_id, require_member=False).payload(db)), 200


@leagues_bp.route('/leagues/<league_id>/slots/<slot_id>', methods=['PATCH'])
@require_auth
@_json_errors
def update_slot(league_id: str, slot_id: str):
    """Set where a team sits in the league, between seasons: `mlb_club` (whose schedule it plays), `division` or
    `card_teams` (the clubs its cards may come from), whichever the league uses. Before the first season a manager
    can take an open club themselves; everything else is the commissioner's, who can also swap two teams' clubs."""
    payload = request.get_json(silent=True) or {}
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id)
        slot, settings = context.slot(slot_id), context.settings
        is_own_club = set(payload) == {'mlb_club'} and slot.get('user_id') == g.user_id and context.league['status'] == 'open'
        if not context.is_commissioner and not is_own_club:
            raise _ApiError('Only the commissioner can change that', 403)
        clubs = {club.abbreviation for club in context.alignment.clubs()}

        division, card_teams = payload.get('division'), payload.get('card_teams')
        if division is not None and division not in settings.divisions:
            raise _ApiError("That isn't one of the league's divisions")
        if card_teams is not None and (settings.card_team_limit != 'custom' or not isinstance(card_teams, list) or not set(card_teams) <= clubs):
            raise _ApiError("This league can't limit a team to those clubs' cards")
        if 'mlb_club' in payload:
            club = payload['mlb_club']
            if not settings.is_mlb_schedule or (club is not None and club not in clubs):
                raise _ApiError("That isn't a club in this league's schedule")
            if not db.set_league_slot_club(league_id, slot_id, club, can_swap=context.is_commissioner):
                raise _ApiError('That club is taken, or the season has already started', 409)
        if division is not None or card_teams is not None:
            if not db.update_league_slot(league_id, slot_id, division=division, card_teams=card_teams):
                raise _ApiError('That can only change between seasons', 409)
        after = _LeagueContext.load(db, league_id)
        moved = {s['slot_id'] for s in after.slots if after.alignment.limit_clubs(s) != context.alignment.limit_clubs(context.slot(s['slot_id']))}
        if moved:
            _recheck_entries(db, after, moved)
        return jsonify(after.payload(db)), 200


def _seat_changed_mid_draft(db: PostgresDB, context: _LeagueContext) -> None:
    """After who picks for a team changes: if that team is up in a running draft, the CPU picks right away or
    its new manager hears about it, and the draft rooms refetch."""
    season = db.get_league_season(context.league['league_id'])
    if season and season['status'] == 'drafting':
        draft = LeagueDraft(db, context.league, season)
        _BotPickRun(context, draft).start()
        _draft_advanced_payload(db, context, draft)


@leagues_bp.route('/leagues/<league_id>/slots/<slot_id>/manager', methods=['PUT'])
@require_auth
@_json_errors
def set_slot_manager(league_id: str, slot_id: str):
    """The commissioner hands a team to `{"user_id"}`, who's already in the league. Its past seasons stay with
    whoever ran it then. In a league of brought teams they inherit its roster, as a team of their own entered for
    the next season. Someone who gives up their last team is out of the league."""
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        user_id, display_name = _assignee(context)
        after = context.hand_over(db, slot_id, user_id, display_name, g.user_id)
        Notifier(db).league_team_assigned(context.league, user_id, g.user_id)
        return jsonify(after.payload(db)), 200


@leagues_bp.route('/leagues/<league_id>/slots/<slot_id>/invite', methods=['POST'])
@require_auth
@_json_errors
def create_slot_invite(league_id: str, slot_id: str):
    """`{code}` that lets whoever uses it take a team over, in the league or not, at any point in a season. The
    same one comes back until it's used, turned off, or the team changes hands."""
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        return jsonify({'code': context.slot_invite_code(db, slot_id)}), 200


@leagues_bp.route('/leagues/<league_id>/slots/<slot_id>/invite/user', methods=['GET'])
@require_auth
@_json_errors
def find_slot_invitee(league_id: str, slot_id: str):
    """`{user}` who goes by exactly `?username=`, or null, with the `problem` (if any) that keeps them from being invited."""
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        user = db.get_user_by_username(request.args.get('username', '').strip())
        return jsonify({'user': user and {
            **{key: user[key] for key in ('username', 'avatar_url', 'primary_color')},
            'is_in_league': bool(context.managed_by(user['user_id'])),
            'problem': context.invite_problem(db, slot_id, user),
        }}), 200


@leagues_bp.route('/leagues/<league_id>/slots/<slot_id>/invite/user', methods=['POST'])
@require_auth
@_json_errors
def invite_to_slot(league_id: str, slot_id: str):
    """Send `{"username"}` the team's invite as a notification, making one if it has none. Whoever uses it first
    still gets the team."""
    username = str((request.get_json(silent=True) or {}).get('username') or '').strip()
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        user = db.get_user_by_username(username)
        if user is None:
            raise _ApiError(f'Nobody goes by "{username}"', 404)
        problem = context.invite_problem(db, slot_id, user)
        if problem:
            raise _ApiError(problem, 409)
        context.slot_invite_code(db, slot_id)
        Notifier(db).league_manager_invited(slot_id, user['user_id'], g.user_id)
        return jsonify({'invited': True}), 200


@leagues_bp.route('/leagues/<league_id>/slots/<slot_id>/invite', methods=['DELETE'])
@require_auth
@_json_errors
def cancel_slot_invite(league_id: str, slot_id: str):
    """Turn off a team's invite, if it has one."""
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        db.delete_league_slot_invite(context.slot(slot_id)['slot_id'])
        return jsonify({'cancelled': True}), 200


@leagues_bp.route('/leagues/<league_id>/commissioners/<user_id>', methods=['PUT'])
@require_auth
@_json_errors
def set_commissioner(league_id: str, user_id: str):
    """`{"role": "co" | "head" | null}` for someone in the league: make them a co-commissioner, hand them the league
    (the old head stays on as a co-commissioner), or make them an ordinary member. Head commissioner only, except
    that a co-commissioner can step down."""
    payload = request.get_json(silent=True) or {}
    if 'role' not in payload or payload['role'] not in ('co', 'head', None):
        raise _ApiError('role must be co, head or null')
    role = payload['role']
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        if not context.is_head_commissioner and not (user_id == g.user_id and role is None):
            raise _ApiError('Only the head commissioner can do that', 403)
        if not context.managed_by(user_id):
            raise _ApiError('Pick someone who is already in this league')
        old_role = context.commissioners.role(user_id)
        if old_role == 'head' and role != 'head':
            raise _ApiError('Make someone else head commissioner first', 409)
        if role != old_role:
            head_id, co_ids = context.commissioners.with_role(user_id, role)
            if not db.set_league_commissioners(league_id, context.commissioners.head_id, head_id, co_ids):
                raise _ApiError('Who runs this league just changed. Refresh and try again.', 409)
            if role:
                Notifier(db).league_commissioner_named(context.league, user_id, g.user_id, is_head=role == 'head')
        return jsonify(_LeagueContext.load(db, league_id).payload(db)), 200


@leagues_bp.route('/leagues/<league_id>/slots/<slot_id>/cpu', methods=['PUT'])
@require_auth
@_json_errors
def set_slot_cpu_control(league_id: str, slot_id: str):
    """`{"enabled": true | false}`: hand a team's drafting to the CPU, or give it back. A manager can
    for their own, the commissioner for anyone's. Mid-draft, a CPU now on the clock picks right away."""
    payload = request.get_json(silent=True) or {}
    enabled = payload.get('enabled')
    if not isinstance(enabled, bool):
        raise _ApiError('enabled must be true or false')
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id)
        user_id = context.slot(slot_id).get('user_id')
        if user_id is None:
            raise _ApiError('That team is already run by the CPU')
        if not context.is_commissioner and user_id != g.user_id:
            raise _ApiError('Only the commissioner can do that for other members', 403)
        if db.set_league_slot_cpu_controlled(league_id, slot_id, enabled):
            if enabled:
                # THE CPU BUILDS A TEAM ONLY WHERE NONE IS ENTERED, SO ONE THAT DOESN'T FIT ANYMORE MAKES WAY
                if any(entry['slot_id'] == slot_id and entry['problems'] for entry in db.get_league_entries(league_id)):
                    db.set_league_entry(slot_id, None)
                Notifier(db).league_cpu_took_over(context.league, user_id, g.user_id)
            _seat_changed_mid_draft(db, context)
        return jsonify(_LeagueContext.load(db, league_id).payload(db)), 200


@leagues_bp.route('/leagues/<league_id>/slots/<slot_id>/manager_preference', methods=['PUT'])
@require_auth
@_json_errors
def set_slot_manager_preference(league_id: str, slot_id: str):
    """`{"manager": ManagerPreference, or null for neutral}`: how the sim runs one of the caller's own teams. They can
    change it at any time; games already being simmed finish with the old one."""
    payload = request.get_json(silent=True) or {}
    if 'manager' not in payload:
        raise _ApiError('manager is required')
    try:
        manager = _parse_manager_preference(payload['manager'])
    except ValueError as exc:
        raise _ApiError(str(exc))
    with PostgresDB() as db:
        slot = _LeagueContext.load(db, league_id).my_slot(slot_id)
        saved = manager.model_dump() if manager and not manager.is_neutral else None
        if not db.set_league_slot_manager_preference(slot['slot_id'], g.user_id, saved):
            raise _ApiError("That isn't your team", 403)
        return jsonify(_LeagueContext.load(db, league_id).payload(db)), 200


# ----------------------------------------------------------
# MARK: - DRAFT
# ----------------------------------------------------------

@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/draft/start', methods=['POST'])
@require_auth
@_json_errors
def start_draft(league_id: str, season_number: int):
    """Start season `season_number`'s draft: set the order (random, or the commissioner's
    `order` of slot ids), fill open seats with CPU teams if the league does that, create every
    slot's team, and make any opening bot picks."""
    payload = request.get_json(silent=True) or {}
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        latest = context.check_can_start(db, season_number)
        manual_order = payload.get('order') if context.settings.draft_order_mode == 'manual' else None
        season_id = LeagueDraft.start(db, context.league, context.slots, season_number, manual_order=manual_order)
        if latest:  # A REDRAFT KEEPS LAST SEASON'S SCHEDULE AND POSTSEASON SETTINGS
            db.update_league_season_config(season_id, latest.get('config') or {})
        season = context.season(db, season_number)
        LeagueClubLooks.apply(db, context.league, season)
        draft = LeagueDraft(db, context.league, season)
        _BotPickRun(context, draft).start()
        Notifier(db).league_draft_started(context.league, context.slots, g.user_id)
        return jsonify(_draft_advanced_payload(db, context, draft)), 201


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/draft', methods=['GET'])
@_visitors_allowed
@_json_errors
def get_draft(league_id: str, season_number: int):
    """The draft board - refetched by the draft room and the Big Board on each Realtime ping (and a slow poll),
    only while they're in view. So a manager on the clock who loads it knows it's their pick, and isn't notified."""
    with PostgresDB() as db:
        context = _LeagueContext.load_for_viewer(db, league_id)
        draft = LeagueDraft(db, context.league, context.season(db, season_number))
        payload = _draft_payload(context, draft)
        if g.user_id and payload['draft']['on_the_clock_slot_id'] in context.my_slot_ids:
            Notifier(db).league_draft_seen(league_id, g.user_id)
        return jsonify(payload), 200


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/draft', methods=['DELETE'])
@require_auth
@_json_errors
def cancel_draft(league_id: str, season_number: int):
    """Call off a draft that isn't finished, throwing away its picks and teams. The league goes back to how it was
    before the draft started: open to join again if it was the first, otherwise between seasons. Commissioner only."""
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        season = context.season(db, season_number)
        if not db.cancel_league_draft(league_id, season['season_id']):
            raise _ApiError('This draft is already over', 409)
        Notifier(db).league_draft_cancelled(context.league, context.slots, g.user_id)
        RealtimeBroadcaster().league_draft_changed(league_id, season_number)
        return jsonify(_LeagueContext.load(db, league_id).payload(db)), 200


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
        draft.make_pick(context.my_slot_ids, context.is_commissioner, release_card_id, roster_position)
        _BotPickRun(context, draft).start()
        return jsonify(_draft_advanced_payload(db, context, draft)), 200


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/draft/resume', methods=['POST'])
@require_auth
@_json_errors
def resume_draft(league_id: str, season_number: int):
    """Restart bot picks that stopped partway. Any member's draft room calls this when a bot seat
    sits on the clock; with a manager on the clock it does nothing. Returns the draft board, or a 409 with
    why the picks can't go on."""
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id)
        draft = LeagueDraft(db, context.league, context.season(db, season_number))
        run = _BotPickRun(context, draft)
        if run.start():
            return jsonify(_draft_advanced_payload(db, context, draft)), 200
        if run.problem:
            raise _ApiError(run.problem, 409)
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
        holder = next((s['slot_id'] for s in db.get_league_roster_slots(season['season_id']) if s['card_id'] == release_card_id), None)
        team = next((t for t in db.get_league_teams(season['season_id']) if t['slot_id'] == holder and holder in context.my_slot_ids), None)
        if team is None:
            raise _ApiError("That player isn't on your team", 404)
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
    keeps it out. `?slot_id=` says which of their league teams it's for, if they manage several."""
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id)
        slot, entries = context.my_slot(request.args.get('slot_id')), LeagueTeamEntries(db, context.league)
        options = entries.options(slot)
        entries.recheck(context.slots, {slot['slot_id']})  # THEY MAY JUST HAVE FIXED THE ONE THEY HAVE IN
        return jsonify(options), 200


@leagues_bp.route('/leagues/<league_id>/entries/check', methods=['POST'])
@require_auth
@_json_errors
def check_entries(league_id: str):
    """Check every team entered for the next season again, for the commissioner waiting on ones that didn't fit."""
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        _recheck_entries(db, context)
        return jsonify(context.payload(db)), 200


def _team_ids(payload: dict) -> list[str]:
    """The Team Builder teams a request named, each once. Teams made on the fly (real MLB rosters) have no such id."""
    asked = payload.get('team_ids')
    if not isinstance(asked, list) or not asked or len(asked) > _MAX_TEAMS_CHECKED:
        raise _ApiError(f'team_ids must name 1 to {_MAX_TEAMS_CHECKED} teams')
    try:
        return list(dict.fromkeys(str(uuid.UUID(str(team_id))) for team_id in asked))
    except ValueError:
        raise _ApiError('One of those teams can\'t be used in a league')


@leagues_bp.route('/leagues/<league_id>/cpu_teams/check', methods=['POST'])
@require_auth
@_json_errors
def check_cpu_teams(league_id: str):
    """Which of `{"team_ids"}` the CPU could play: each with its points under the league's rules and what (if
    anything) keeps it out. `slot_id` checks them for a CPU team already in the league instead of an open seat."""
    payload = request.get_json(silent=True) or {}
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        slot = context.cpu_slot(payload['slot_id']) if payload.get('slot_id') else None
        return jsonify(LeagueTeamEntries(db, context.league, g.user_id).cpu_options(context.slots, _team_ids(payload), slot)), 200


@leagues_bp.route('/leagues/<league_id>/cpu_teams', methods=['POST'])
@require_auth
@_json_errors
def add_cpu_teams(league_id: str):
    """The commissioner fills open seats with CPU teams that play `{"team_ids"}`: their own teams or copies of
    anyone's public ones. Only before the first season. `skipped` is any that didn't fit, and why."""
    payload = request.get_json(silent=True) or {}
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        skipped = LeagueTeamEntries(db, context.league, g.user_id).add_cpu_teams(context.slots, _team_ids(payload))
        _TopCardImages.prepare(league_id)
        return jsonify({'state': _LeagueContext.load(db, league_id).payload(db), 'skipped': skipped}), 201


@leagues_bp.route('/leagues/<league_id>/slots/<slot_id>/cpu_team', methods=['PUT'])
@require_auth
@_json_errors
def set_cpu_team(league_id: str, slot_id: str):
    """The commissioner picks the team `{"team_id"}` a CPU slot plays next season, or null to have the CPU build one."""
    payload = request.get_json(silent=True) or {}
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        slot = context.cpu_slot(slot_id)
        context.check_between_seasons(db)
        if payload.get('team_id') is None:
            db.set_league_entry(slot_id, None)
        else:
            LeagueTeamEntries(db, context.league, g.user_id).set_cpu_team(context.slots, slot, _team_ids({'team_ids': [payload['team_id']]})[0])
            _TopCardImages.prepare(league_id)
        return jsonify(_LeagueContext.load(db, league_id).payload(db)), 200


@leagues_bp.route('/leagues/<league_id>/entry', methods=['PUT'])
@require_auth
@_json_errors
def set_team_entry(league_id: str):
    """Enter `{"team_id", "slot_id"}` as the caller's team for the next season, or take it back out with a
    null `team_id`. `slot_id` can be left out by someone with one team."""
    payload = request.get_json(silent=True) or {}
    team_id = payload.get('team_id')
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id)
        slot = context.my_slot(payload.get('slot_id'))
        context.check_between_seasons(db)
        if team_id is None:
            db.set_league_entry(slot['slot_id'], None)
        else:
            LeagueTeamEntries(db, context.league).enter(slot, str(team_id))
            _TopCardImages.prepare(league_id)
        return jsonify(context.payload(db)), 200


def _freeze_cards(league_id: str, season_id: str) -> None:
    """Keep the new season's cards as they are now, off the request, then get the top ones' images ready. The first sim
    freezes any this misses."""
    try:
        with PostgresDB() as db:
            LeagueSeasonCards(db, season_id).freeze()
    except Exception:
        traceback.print_exc()
    _TopCardImages.prepare(league_id)


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/teams/start', methods=['POST'])
@require_auth
@_json_errors
def start_with_entered_teams(league_id: str, season_number: int):
    """Start season `season_number` in `setup` with copies of the teams everyone entered, filling open
    seats with CPU teams if the league does that. After the first season, teams nobody changed carry over with the
    lineups they finished with."""
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        latest = context.check_can_start(db, season_number)
        season_id = LeagueTeamEntries(db, context.league).start(context.slots, season_number)
        if latest:
            db.update_league_season_config(season_id, latest.get('config') or {})
        LeagueClubLooks.apply(db, context.league, context.season(db, season_number))
        threading.Thread(target=_freeze_cards, args=(league_id, season_id), name=f'league-cards-{season_id[:8]}', daemon=True).start()
        Notifier(db).league_season_started(context.league, context.slots, g.user_id)
        return jsonify(_season_payload(context, db, context.season(db, season_number))), 201


# ----------------------------------------------------------
# MARK: - SEASONS
# ----------------------------------------------------------

def _season_payload(context: _LeagueContext, db: PostgresDB, season: dict) -> dict:
    return _jsonable({
        'season': LeagueSeasonAwards(season).visible_season(),
        'teams': db.get_league_teams(season['season_id']),
        'is_commissioner': context.is_commissioner,
    })


class _LeagueSimJob:
    """Plays one sim chunk in a background thread with its own DB connection, reporting progress
    on the season row (throttled) so the league page can poll it. Shares the MLB sims' per-worker
    slot so a league chunk and a full MLB season never compete for the same dyno's CPU."""

    PROGRESS_WRITE_INTERVAL_SECONDS = 1.0

    def __init__(self, league: dict, season: dict, target: SimTarget, actor_id: str) -> None:
        self.league = league
        self.actor_id = actor_id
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
                        self.league, db.get_league_slots(self.league['league_id']), self.actor_id, self.season['status'], after['status'],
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
@_visitors_allowed
@_json_errors
def get_season(league_id: str, season_number: int):
    """A season's status, config, sim progress, and summary (standings, leaders, postseason,
    awards). Polled by the league page while a chunk runs."""
    with PostgresDB() as db:
        context = _LeagueContext.load_for_viewer(db, league_id)
        return jsonify(_season_payload(context, db, context.season(db, season_number))), 200


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>', methods=['PATCH'])
@require_auth
@_json_errors
def update_season(league_id: str, season_number: int):
    """`{"name": text, or null for its number, "is_test": true | false}`, either or both, at any time. A test season
    stays as it is but is left out of the league's history."""
    payload = request.get_json(silent=True) or {}
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        season = context.season(db, season_number)
        name, is_test = payload.get('name', season['name']), payload.get('is_test', season['is_test'])
        if not isinstance(is_test, bool):
            raise _ApiError('is_test must be true or false')
        if 'name' in payload:
            name = _clean_name(name, 'Season name', _SEASON_NAME_MAX) if str(name or '').strip() else None
        db.update_league_season_details(season['season_id'], name, is_test)
        return jsonify(_season_payload(context, db, context.season(db, season_number))), 200


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/config', methods=['PUT'])
@require_auth
@_json_errors
def update_season_config(league_id: str, season_number: int):
    """Games per team and the postseason bracket - settable until the regular season starts. An MLB schedule
    comes with both."""
    payload = request.get_json(silent=True) or {}
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        season = context.season(db, season_number)
        if LeagueRules.of(LeagueRules.in_season(context.league, season)).settings.is_mlb_schedule:
            raise _ApiError("This league plays MLB's schedule and postseason", 409)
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


def _parse_ready_by(value) -> Optional[datetime]:
    if value is None:
        return None
    try:
        ready_by = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        raise _ApiError('ready_by must be a date and time')
    if ready_by.tzinfo is None:
        raise _ApiError('ready_by needs a time zone')
    return ready_by


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/ready_by', methods=['PUT'])
@require_auth
@_json_errors
def set_season_ready_by(league_id: str, season_number: int):
    """`{"ready_by": ISO time with its zone, or null for none}`: when every team counts as ready."""
    ready_by = _parse_ready_by((request.get_json(silent=True) or {}).get('ready_by'))
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        LeagueReadiness(db, context.season(db, season_number)).set_deadline(ready_by)
        payload = _season_payload(context, db, context.season(db, season_number))
        if ready_by is not None:
            Notifier(db).league_lineups_due(context.league, payload['teams'], g.user_id)
        return jsonify(payload), 200


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/teams/<slot_id>/ready', methods=['PUT'])
@require_auth
@_json_errors
def set_team_ready(league_id: str, season_number: int, slot_id: str):
    """`{"ready": true | false}`: a manager's own lineup is set, or isn't after all."""
    is_ready = (request.get_json(silent=True) or {}).get('ready')
    if not isinstance(is_ready, bool):
        raise _ApiError('ready must be true or false')
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id)
        season = context.season(db, season_number)
        if LeagueReadiness(db, season).set_ready(context.my_slot(slot_id)['slot_id'], is_ready):
            Notifier(db).league_all_ready(context.league, g.user_id)
        return jsonify(_season_payload(context, db, season)), 200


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
    """Play a chunk in the background: `{"until": "day" | "week" | "month" | "regular_end" | "round" |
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
            # READ AGAIN: THE SIMULATION SETTINGS COULD CHANGE UP TO THE CLAIM
            _LeagueSimJob(context.league, context.season(db, season_number), target, g.user_id).start()
        except BaseException:
            _sim_slots.release()
            raise
        return jsonify(_season_payload(context, db, context.season(db, season_number))), 202


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/recaps', methods=['GET'])
@require_auth
@_json_errors
def list_season_recaps(league_id: str, season_number: int):
    """Each of the caller's teams with games they haven't watched the replay of yet, however many batches ago
    they were simmed."""
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id)
        season = context.season(db, season_number)
        teams = {team['slot_id']: team for team in db.get_league_teams(season['season_id'])}
        recaps = [LeagueRecap(context.league, season, slot, teams[slot['slot_id']]) for slot in context.my_slots if slot['slot_id'] in teams]
        waiting = [recap for recap in recaps if not recap.is_caught_up]
        state = db.get_league_season_calendar(season['season_id']) if waiting else {}
        payloads = [recap.payload(db.get_league_games(season['season_id'], team_key=recap.team['abbreviation']), state) for recap in waiting]
        return jsonify(_jsonable([payload for payload in payloads if payload])), 200


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/recaps/seen', methods=['POST'])
@require_auth
@_json_errors
def mark_season_recaps_seen(league_id: str, season_number: int):
    """The caller has watched their teams' games through `{"through_day"}`."""
    through_day = (request.get_json(silent=True) or {}).get('through_day')
    if not isinstance(through_day, int):
        raise _ApiError('through_day is required')
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id)
        season = context.season(db, season_number)
        db.mark_league_recap_seen(context.my_slot_ids, season_number, min(through_day, season['last_day']))
        return jsonify({'seen': True}), 200


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/games', methods=['GET'])
@_visitors_allowed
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
@_visitors_allowed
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
    """Start a draft league's next season with the same teams: rosters, lineups, frozen cards and the rules they
    were drafted under carry over, straight to `setup`. (To redraft instead, start the next season's draft. Brought
    teams carry over in `start_with_entered_teams`.)"""
    with PostgresDB() as db:
        context = _LeagueContext.load(db, league_id, require_commissioner=True)
        if not context.settings.is_draft:
            raise _ApiError("This league doesn't draft - start its next season instead", 409)
        latest = db.get_league_season(league_id)
        if latest is None or latest['status'] != 'complete':
            raise _ApiError('Finish the current season first', 409)
        new_season_id = db.copy_league_season(
            league_id, latest['season_id'], latest['season_number'] + 1, seed=random.SystemRandom().getrandbits(62),
        )
        if new_season_id is None:
            raise _ApiError('The next season has already started', 409)
        LeagueClubLooks.apply(db, context.league, context.season(db, latest['season_number'] + 1))  # CLUBS MAY HAVE BEEN SWAPPED
        _TopCardImages.prepare(league_id)
        return jsonify(_season_payload(context, db, context.season(db, latest['season_number'] + 1))), 201


@leagues_bp.route('/leagues/<league_id>/history', methods=['GET'])
@_visitors_allowed
@_json_errors
def league_history(league_id: str):
    """Every season, newest first: champion, awards, status."""
    with PostgresDB() as db:
        _LeagueContext.load_for_viewer(db, league_id)
        return jsonify(_jsonable([LeagueSeasonAwards(season).visible_season() for season in db.get_league_history(league_id)])), 200


def _fill_missing_totals(db: PostgresDB, league: dict) -> None:
    """Work out the team and player rows of any season played before they were kept."""
    for season_number in db.get_league_seasons_without_totals(league['league_id']):
        LeagueSeasonRunner(db, league, db.get_league_season(league['league_id'], season_number)).rebuild_totals()


def _awards_by_season(db: PostgresDB, league_id: str, history: LeagueHistory, player_rows: list[dict]) -> dict[int, dict]:
    """The awards each season shows, Gold Gloves included. `player_rows` are every season's regular-season ones."""
    seasons = db.get_league_history(league_id)
    awards = history.with_gold_gloves({season['season_number']: season['awards'] for season in seasons}, player_rows)
    return {season['season_number']: LeagueSeasonAwards(season).visible(awards[season['season_number']]) or {} for season in seasons}


@leagues_bp.route('/leagues/<league_id>/history/standings', methods=['GET'])
@_visitors_allowed
@_json_errors
def league_history_standings(league_id: str):
    """The all-time standings alone, without the player work behind the rest of `league_history_totals`."""
    with PostgresDB() as db:
        context = _LeagueContext.load_for_viewer(db, league_id)
        _fill_missing_totals(db, context.league)
        return jsonify(_jsonable(LeagueHistory(db.get_league_team_seasons(league_id)).standings())), 200


@leagues_bp.route('/leagues/<league_id>/history/totals', methods=['GET'])
@_visitors_allowed
@_json_errors
def league_history_totals(league_id: str):
    """Every season but the test ones added up: all-time standings, career, single-season and award leaders, and the record book."""
    with PostgresDB() as db:
        context = _LeagueContext.load_for_viewer(db, league_id)
        _fill_missing_totals(db, context.league)
        history = LeagueHistory(db.get_league_team_seasons(league_id))
        player_rows = db.get_league_player_seasons(league_id, stage='REG')
        awards = _awards_by_season(db, league_id, history, player_rows)
        return jsonify(_jsonable({
            'standings': history.standings(),
            'leaders': {**history.leaders(player_rows), 'awards': history.award_leaders(awards, player_rows)},
            'records': history.records(db.get_league_extreme_games(league_id)),
        })), 200


@leagues_bp.route('/leagues/<league_id>/players/<card_id>', methods=['GET'])
@_visitors_allowed
@_json_errors
def league_player(league_id: str, card_id: str):
    """One card's seasons and awards in this league. `image_path` is null until it has a rendered image (see `league_card_image`)."""
    with PostgresDB() as db:
        context = _LeagueContext.load_for_viewer(db, league_id)
        _fill_missing_totals(db, context.league)
        rows = db.get_league_player_seasons(league_id, card_id=card_id)
        if not rows:
            raise _ApiError("This card hasn't played in this league", 404)
        years = {season_id: int(db.get_league_season_calendar(season_id)['year']) for season_id in {row['season_id'] for row in rows}}
        history = LeagueHistory(db.get_league_team_seasons(league_id))
        awards = _awards_by_season(db, league_id, history, db.get_league_player_seasons(league_id, stage='REG'))
        return jsonify(_jsonable({
            **history.card(rows, db.get_league_season_stat_sums(league_id), years, awards),
            'image_path': db.get_release_card_image_path(card_id) if rows[-1]['card_source'] == 'RELEASE' else None,
        })), 200


@leagues_bp.route('/leagues/<league_id>/cards/<card_id>/image', methods=['GET'])
@_visitors_allowed
@_json_errors
def league_card_image(league_id: str, card_id: str):
    """`{storage_path}` of a league card's image. Rendered with the viewer's image libraries the first time (a few seconds), then stored.
    Signed-out visitors only get one already made, with the bot's image library or the head commissioner's."""
    with PostgresDB() as db:
        league = _LeagueContext.load_for_viewer(db, league_id).league
        card = db.get_league_card(league_id, card_id)
    if card is None:
        raise _ApiError('Card not found', 404)
    card = ShowdownPlayerCard(**card)
    if g.user_id is None:
        for owner_id in (None, league['commissioner_user_id']):
            storage_path = LiveCardImages(UserImageLibraries.for_card_build(owner_id)).stored_path(card)
            if storage_path:
                return jsonify({'storage_path': storage_path}), 200
        raise _ApiError(_SIGN_IN_FOR_IMAGE, 401)
    images = LiveCardImages(UserImageLibraries.for_card_build(g.user_id))
    return jsonify({'storage_path': images.image_json(card)['storage_path']}), 200


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/player_games', methods=['GET'])
@_visitors_allowed
@_json_errors
def list_player_games(league_id: str, season_number: int):
    """`card_id`'s line in each of `slot_id`'s games that season."""
    with PostgresDB() as db:
        context = _LeagueContext.load_for_viewer(db, league_id)
        season = context.season(db, season_number)
        slot_id, card_id = request.args.get('slot_id'), request.args.get('card_id')
        team = next((team for team in db.get_league_teams(season['season_id']) if team['slot_id'] == slot_id), None)
        if team is None or not card_id:
            raise _ApiError('Team not found', 404)
        calendar = db.get_league_season_calendar(season['season_id'])
        games = db.get_league_player_games(season['season_id'], team['abbreviation'], card_id)
        return jsonify(_jsonable([{**game, 'date': LeagueSeasonRunner._date(calendar, game['day'])} for game in games])), 200


@leagues_bp.route('/leagues/<league_id>/seasons/<int:season_number>/reports/<slot_id>', methods=['GET'])
@_visitors_allowed
@_json_errors
def get_team_report(league_id: str, season_number: int, slot_id: str):
    """How one team's season went and why. `ideas` for the next one are only for whoever manages the team, and null for everyone else."""
    with PostgresDB() as db:
        context = _LeagueContext.load_for_viewer(db, league_id)
        season = context.season(db, season_number)
        _fill_missing_totals(db, context.league)
        slot, season_id = context.slot(slot_id), season['season_id']
        teams = db.get_league_team_seasons(league_id, season_id)
        team = next((team for team in teams if team['slot_id'] == slot_id), None)
        if team is None:
            raise _ApiError('No games played yet', 404)
        report = LeagueTeamReport(
            season, slot_id, teams, db.get_league_player_seasons(league_id, season_id, stage='REG', include_expected=True),
            db.get_league_games(season_id, status='final', team_key=team['team_key']), db.get_league_season_calendar(season_id),
        )
        ideas = report.ideas(db, context.league, slot) if slot_id in context.my_slot_ids else None
        usage = report.usage(db.get_league_team_box_scores(season_id, team['team_key']), db.get_league_team_cards(season_id, slot_id))
        return jsonify(_jsonable({**report.payload(), 'usage': usage, 'ideas': ideas})), 200
