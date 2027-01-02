import faulthandler
import json
import os
import random
import sys
import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from flask import Blueprint, g, jsonify, request
from pydantic import ValidationError as PydanticValidationError

from ..core.card.sets import Set
from ..core.card.team_builder.player_filters import PlayerFilterSet
from ..core.card.team_builder.team import BULLPEN_ROLES, FIELD_POSITIONS, ROTATION_ROLES, Team as BuilderTeam
from ..core.database.postgres_db import PostgresDB
from ..core.feature_flags import Feature
from ..core.notifications import Notifier
from ..core.mlb_stats_api import MLBStatsAPI
from ..core.offseason import OffseasonWindow, UnsignedFreeAgents, UpcomingSeasonRosters
from ..core.simulation.challenge_generator import BeatTarget
from ..core.simulation.faceoff import SUPPORTED_BEST_OF, FaceoffEntrant, TeamMatchupSimulator
from ..core.simulation.matchup import MatchupError
from ..core.simulation.mlb_game import MLBGameLineupSlot, MLBGameSetup, MLBGameSimulator, MLBGameTeamSetup
from ..core.simulation.models import GameStuckError, ManagerPreference, PostseasonFormat, PostseasonRound, SeasonSimulationConfig
from ..core.simulation.rules import GameKind, GameRules
from ..core.simulation.roster import RESERVE_MIN_IP_PITCHER, RESERVE_MIN_PA_POSITION
from ..core.simulation.schedule import normalized_team_abbr
from ..core.simulation.season import ROSTER_NOTES_PREFIX, Season
from ..core.simulation.summary import SeasonSummaryBuilder
from ..core.simulation.takeover import TakeoverOptions
from .feature_flags import feature_refusal, require_feature
from .user_settings import optional_user_id, require_auth
from .utils.join_code import JoinCode

sim_bp = Blueprint('sim', __name__)

# A season sim is CPU-bound Python that holds the GIL for most of its run. This cap is PER WORKER
# PROCESS, so a dyno actually runs up to `gunicorn workers x _MAX_CONCURRENT_SIMS` at once - with
# the four workers in gunicorn.conf.py, four. Raising it does not get anyone their result sooner:
# the dyno's CPU is fixed, so concurrent sims just slow each other down until the borderline ones
# cross `_SIM_MAX_RUNTIME_SECONDS` and get killed. `SIM_MAX_CONCURRENT` retunes it without a code
# change (e.g. after moving to a bigger dyno).
_MAX_CONCURRENT_SIMS = max(1, int(os.environ.get('SIM_MAX_CONCURRENT', 1)))
_sim_slots = threading.BoundedSemaphore(_MAX_CONCURRENT_SIMS)


class SimCancelled(Exception):
    """Raised inside a `Season.simulate()` callback when the job's row has been cancelled out
    from under the worker thread. Propagates uncaught through `simulate()` to `_run_sim_job`."""


@dataclass
class _SimLaunchPlan:
    """Everything a queued job needs in order to run, built inside the worker thread.

    Routes hand `_run_sim_job` a factory returning one of these rather than a finished config,
    because the last step of building one - turning a requested club abbreviation into a real one
    via `TakeoverOptions` - reads the season's standings from the MLB Stats API. That client
    retries three times against a 30s socket timeout, so a bad upstream day makes it a ~93s call:
    survivable in a background thread with a watchdog and a progress row, fatal in a request that
    Heroku's router closes at 30s with an H12.

    Everything cheap and DB-bound (ownership, roster completeness, challenge budget) stays in the
    request, where a failure can still be a real status code. Only this step is deferred, so the
    worst it can do now is fail one job with a recorded reason.

    `config_patch` is merged into the job's stored `config` echo once resolution succeeds - that
    echo is written at queue time, before the resolved club is known.
    """

    config: SeasonSimulationConfig
    focus_abbr: str | None = None
    config_patch: dict = field(default_factory=dict)

# Progress fires once per game - 2437 times a season. Writing each one would be thousands of
# round trips for a bar the user reads a few times a second.
_PROGRESS_WRITE_INTERVAL = timedelta(seconds=1)

_SEASONS_CACHE_TTL = timedelta(hours=12)
_seasons_cache: dict[str, tuple[list, datetime]] = {}

# Seasons the archive has full card coverage for. Before 1977 the card pool is Negro Leagues
# plus a 16-team MLB whose franchise relocations (BRO/BSN/NYG/PHA/SLB) are not mapped yet, so
# the schedule cannot be joined to cards - see Team.for_year.
_EARLIEST_SEASON = 1920

# Longest a single status/setup breadcrumb is allowed to be when stored on the job row.
_MAX_STATUS_LEN = 1000

# Hard wall-clock ceiling for one sim run. When it trips, the watchdog dumps the sim thread's
# stack, fails the job with that stack attached, and frees the slot, rather than letting the row
# sit until the stale-job reaper notices.
#
# This is a ceiling for a WEDGED run, not a target for a healthy one, and it is deliberately far
# above the ~15-30s a season takes on a dev machine. A Heroku dyno has a fraction of the CPU, and
# the run now also absorbs `_SimLaunchPlan` resolution, whose MLB Stats API calls retry three
# times against a 30s socket timeout (~93s worst case) before the sim proper even starts. At 90s
# this was killing slow-but-healthy runs and handing their slot to the next sim while the zombie
# thread kept burning CPU - each timeout making the following run likelier to time out too.
_SIM_MAX_RUNTIME_SECONDS = int(os.environ.get('SIM_MAX_RUNTIME_SECONDS', 240))


def _process_memory_mb() -> tuple[float | None, float | None]:
    """(current RSS, peak RSS) of this whole worker process in MB - process-wide, so another sim
    running in the same worker shows up here too. Linux reads /proc; elsewhere only the peak is
    available (`ru_maxrss` is bytes on macOS, KB on Linux)."""
    try:
        with open('/proc/self/status') as status:
            fields = dict(line.split(':', 1) for line in status if line.startswith(('VmRSS', 'VmHWM')))
        return int(fields['VmRSS'].split()[0]) / 1024, int(fields['VmHWM'].split()[0]) / 1024
    except (OSError, KeyError, ValueError):
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return None, peak / 2**20 if sys.platform == 'darwin' else peak / 1024


def _memory_str(rss: float | None, peak: float, start_rss: float | None = None) -> str:
    rss_str = 'n/a' if rss is None else f"{rss:.0f} MB"
    delta_str = f" ({rss - start_rss:+.0f} MB this run)" if rss is not None and start_rss is not None else ''
    return f"worker rss {rss_str}{delta_str}, peak {peak:.0f} MB"


def _dyno_id() -> str:
    """Identifies the process a sim worker runs in, stamped on the job row so a hung job can be
    lined up against platform restart logs. `DYNO` on Heroku (e.g. 'web.1'), hostname elsewhere;
    the pid is always included since a dyno restart reuses the name."""
    host = os.environ.get('DYNO') or os.environ.get('HOSTNAME') or 'local'
    return f"{host}:{os.getpid()}"


# ----------------------------------------------------------
# MARK: - SETUP OPTIONS
# ----------------------------------------------------------

_GUIDE_PATH = Path(__file__).resolve().parents[1] / 'core' / 'simulation' / 'SIMULATION_GUIDE.md'
_guide_cache: dict[str, str] = {}


@sim_bp.route('/sim/guide', methods=['GET'])
def get_sim_guide():
    """Plain-language walkthrough of how a season sim works, read straight from
    SIMULATION_GUIDE.md so the in-app explainer can never drift from that doc."""
    try:
        if 'content' not in _guide_cache:
            _guide_cache['content'] = _GUIDE_PATH.read_text()
        return jsonify({'content': _guide_cache['content']}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


# Season calendars and World Series results change rarely; its own client caches the lookups.
_offseason_api = MLBStatsAPI(cache_ttl=60 * 60)


def _regular_season_finished(year: int) -> bool:
    """True once every regular-season game of `year` is in the books. Before that there's no real
    postseason to resume from."""
    today = date.today()
    if year < today.year:
        return True
    calendar = _offseason_api.seasons.get_season(season=year, sport_id=1)
    if not calendar or not calendar.regular_season_end_date:
        return False
    return today > date.fromisoformat(calendar.regular_season_end_date)


@sim_bp.route('/sim/seasons', methods=['GET'])
def get_sim_seasons():
    """Seasons that can be simulated, newest first.

    Once the World Series is over, next year's season leads the list: it plays on this year's
    cards, with clubs as their current 40-man rosters stand.
    """
    try:
        latest = datetime.now().year
        if OffseasonWindow.for_season(season=latest + 1, mlb_stats_api=_offseason_api) is not None:
            latest += 1
        seasons = list(range(latest, _EARLIEST_SEASON - 1, -1))
        # ONLY THIS YEAR AND AN UPCOMING ONE CAN STILL HAVE REGULAR SEASON LEFT TO PLAY.
        unfinished = [season for season in seasons[:2] if not _regular_season_finished(season)]
        return jsonify({'seasons': seasons, 'unfinished': unfinished}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/seasons/<int:year>/teams', methods=['GET'])
def get_sim_season_teams(year: int):
    """Clubs available to take over that season, worst real record first."""
    try:
        cache_key = str(year)
        cached = _seasons_cache.get(cache_key)
        if cached and datetime.now() - cached[1] < _SEASONS_CACHE_TTL:
            return jsonify({'teams': cached[0], 'default': cached[0][0]['abbreviation'] if cached[0] else None}), 200

        options = TakeoverOptions(year=year)
        teams = [club.model_dump() for club in options.clubs]
        if teams and options.is_complete:  # NEVER CACHE A FAILED OR PARTIAL LOOKUP
            _seasons_cache[cache_key] = (teams, datetime.now())
        return jsonify({'teams': teams, 'default': options.default_abbr}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/seasons/<int:year>/free_agents', methods=['GET'])
def get_sim_season_free_agents(year: int):
    """Unsigned free agents with a card in `set`, best first - the players an offseason sim can
    place. Empty for any season that has already reached Opening Day."""
    try:
        try:
            showdown_set = Set(str(request.args.get('set') or '2000'))
        except ValueError:
            return jsonify({'error': f"unknown set '{request.args.get('set')}'"}), 400
        if not UpcomingSeasonRosters(mlb_stats_api=_offseason_api).applies_to(year):
            return jsonify({'free_agents': []}), 200
        with PostgresDB() as db:
            free_agents = UnsignedFreeAgents(mlb_stats_api=_offseason_api).with_cards(season=year, showdown_set=showdown_set.value, db=db)

        # THE SAME SAMPLE FLOORS THE SIM'S CARD POOL USES (`SeasonPreload.load`): A CARD UNDER THEM
        # NEVER REACHES A CLUB, SO SIGNING IT WOULD DO NOTHING. A CARD UNDER THE ACTIVE-ROSTER
        # THRESHOLDS ONLY PLAYS AS DEPTH, SO IT LISTS AFTER THE REGULARS.
        defaults = SeasonSimulationConfig(year=year)
        def sample(fa) -> float:
            return (fa.ip or 0) if fa.is_pitcher else (fa.pa or 0)
        def is_regular(fa) -> bool:
            return sample(fa) >= (defaults.min_ip_rp if fa.is_pitcher else defaults.min_pa)
        usable = [fa for fa in free_agents if sample(fa) >= (RESERVE_MIN_IP_PITCHER if fa.is_pitcher else RESERVE_MIN_PA_POSITION)]
        usable.sort(key=lambda fa: (not is_regular(fa), -(fa.points or 0)))
        return jsonify({'free_agents': [
            {
                'mlb_id': fa.mlb_id, 'name': fa.name, 'points': fa.points,
                'positions': fa.card_positions, 'is_pitcher': fa.is_pitcher,
                'pa': fa.pa, 'ip': fa.ip, 'is_small_sample': not is_regular(fa),
                'original_team': normalized_team_abbr(fa.original_team_abbreviation, year),
            }
            for fa in usable
        ]}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


# ----------------------------------------------------------
# MARK: - RUNNING A SIM
# ----------------------------------------------------------

def _roster_error(team: BuilderTeam) -> str | None:
    """Reject a roster the sim cannot field, before a job is ever queued.

    Mirrors the drafting thresholds the team list uses (`_compute_is_drafting`), but only the
    parts the simulation actually depends on: a full defensive alignment and at least one arm
    in each pitching role.
    """
    positions = {slot.roster_position.upper() for slot in team.roster}
    # DH IS OPTIONAL - WITHOUT ONE THE STARTING PITCHER TAKES THE NINTH SPOT INSTEAD.
    missing = [p for p in FIELD_POSITIONS if p != 'DH' and p not in positions]
    if missing:
        return f"Your team is missing a player at {', '.join(missing)}."
    if not any(p in ROTATION_ROLES for p in positions):
        return 'Your team needs at least one starting pitcher.'
    if not any(p in BULLPEN_ROLES for p in positions):
        return 'Your team needs at least one relief pitcher.'
    return None


@sim_bp.route('/sim/season', methods=['POST'])
@require_auth
def start_season_sim():
    """Queue a season takeover simulation. Returns a job id to poll."""
    try:
        payload = request.get_json(silent=True) or {}
        team_id = payload.get('team_id')
        if not team_id:
            return jsonify({'error': 'team_id is required'}), 400

        # A CHALLENGE INSTANCE IS THE SOURCE OF TRUTH FOR year/replaces/pts_limit WHEN PRESENT -
        # NEVER THE CLIENT-SUPPLIED year/replaces, SO A USER CAN'T LAUNCH A "SMALL BUDGET"
        # CHALLENGE WITH A TEAM THAT DOESN'T ACTUALLY FIT IT.
        challenge_instance_id = payload.get('challenge_instance_id')

        try:
            showdown_set = Set(str(payload.get('set') or '2000'))
        except ValueError:
            return jsonify({'error': f"unknown set '{payload.get('set')}'"}), 400

        try:
            manager_preference = _parse_manager_preference(payload.get('manager'))
            # A CHALLENGE RUN ALWAYS PLAYS THE STANDARD RULES, SO ITS LEADERBOARD COMPARES LIKE WITH LIKE
            rules = GameRules.season() if challenge_instance_id else GameRules.from_request(payload.get('rules'), GameKind.SEASON)
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400

        with PostgresDB() as db:
            challenge = db.get_challenge_instance(challenge_instance_id) if challenge_instance_id else None
            if challenge_instance_id and (challenge is None or challenge['expires_at'] <= datetime.now()):
                return jsonify({'error': 'This challenge is no longer active.'}), 400

            if challenge is not None:
                year = challenge['year']
            else:
                try:
                    year = int(payload.get('year'))
                except (TypeError, ValueError):
                    return jsonify({'error': 'year is required'}), 400
            if year < _EARLIEST_SEASON:
                return jsonify({'error': f'Seasons before {_EARLIEST_SEASON} cannot be simulated yet.'}), 400

            row = db.get_team(team_id, g.user_id)
            if row is None:
                return jsonify({'error': 'team not found'}), 404
            # CAPTURED REGARDLESS OF WHETHER THIS IS A CHALLENGE RUN - POWERS THE WINS-PER-POINT
            # LEADERBOARD SORT FOR EVERY PLAYED SEASON. A CHALLENGE PRICES TWO-WAY CARDS AT FULL
            # PRICE, SO THE TEAM'S OWN TWO-WAY DISCOUNT NEVER HELPS A CHALLENGE RUN.
            roster_points = (row.get('full_price_points') if challenge is not None else row.get('total_points')) or 0

            if challenge is not None and challenge['pts_limit'] is not None and roster_points > challenge['pts_limit']:
                return jsonify({
                    'error': f"This team costs {roster_points} pts, over the {challenge['pts_limit']} pt challenge limit.",
                }), 422

            # CHECKED AGAINST THE ROSTER'S ACTUAL CARDS, NOT team.roster_size (A FREELY EDITABLE
            # SETTING) - THE CHALLENGE NEEDS AT LEAST THIS MANY PLAYERS ON THE FIELD.
            challenge_roster_min = challenge.get('roster_size') if challenge is not None else None
            if challenge_roster_min and len(row.get('roster') or []) < challenge_roster_min:
                return jsonify({
                    'error': f"This team has {len(row.get('roster') or [])} players, under the challenge's {challenge_roster_min}-player minimum.",
                }), 422

            if challenge is not None and _has_wotc_cards(row):
                return jsonify({
                    'error': "WOTC cards aren't allowed in challenges. Remove them from this team to play.",
                }), 422

            # CHECKED AGAINST THE ROSTER'S ACTUAL CARDS, NEVER AGAINST team.player_filters - THAT
            # FIELD IS ONLY A PICKER/AUTOFILL DEFAULT AND IS FREELY USER-EDITABLE AFTER CREATION,
            # SO IT CANNOT BE TRUSTED AS PROOF THE ROSTER STILL COMPLIES.
            if challenge is not None and challenge.get('player_filters'):
                filter_set = PlayerFilterSet(filters=challenge['player_filters'])
                violation = next(
                    (reason for slot in _fielded_roster(row) if (reason := filter_set.ineligible_reason(slot)) is not None),
                    None,
                )
                if violation:
                    return jsonify({
                        'error': f"This team doesn't meet the challenge's player requirements: {violation}.",
                    }), 422

                missing = filter_set.missing_required_players(row.get('roster') or [])
                if missing:
                    return jsonify({
                        'error': f"This challenge requires {', '.join(missing)} on your roster.",
                    }), 422

                shortfalls = filter_set.team_defense_shortfalls(row.get('roster') or [])
                if shortfalls:
                    return jsonify({
                        'error': f"This team doesn't meet the challenge's defense requirements: {'; '.join(shortfalls)}.",
                    }), 422

            active = db.get_active_sim_job(g.user_id)
            if active:
                # THE BLOCKING JOB CAN BELONG TO A DIFFERENT TEAM - THE CAP IS PER-USER, NOT
                # PER-TEAM - SO THE CALLER NEEDS ITS OWN team_id TO LINK TO IT, NOT THIS ONE'S.
                return jsonify({
                    'error': 'You already have a simulation running. Wait for it to finish.',
                    'job_id': active['job_id'],
                    'team_id': active['team_id'],
                }), 429

        team = BuilderTeam.from_db_row(row)
        roster_error = _roster_error(team)
        if roster_error:
            return jsonify({'error': roster_error}), 422

        # A CHALLENGE'S CLUB WAS RESOLVED AND VALIDATED AT GENERATION TIME - NOT RE-DERIVED FROM
        # ANYTHING THE CLIENT SENT, AND NOT NEEDING THE STANDINGS LOOKUP BELOW.
        requested_replaces = challenge['replaces_abbr'] if challenge is not None else payload.get('replaces')
        needs_resolution = challenge is None

        def build_plan() -> _SimLaunchPlan:
            # RUNS ON THE WORKER THREAD. `TakeoverOptions` READS THE SEASON'S STANDINGS FROM THE
            # MLB STATS API, WHICH IS TOO SLOW TO SIT IN A REQUEST - SEE `_SimLaunchPlan`.
            replaces = TakeoverOptions(year=year).resolve(requested_replaces) if needs_resolution else requested_replaces
            if replaces is None:
                raise ValueError(f'No club data available for {year}.')
            return _SimLaunchPlan(
                config=SeasonSimulationConfig(
                    year=year,
                    set=showdown_set,
                    simulate_postseason=True,
                    seed=payload.get('seed'),
                    takeover_team=team,
                    takeover_replaces_abbr=replaces,
                    manager_preference=manager_preference,
                    # A CHALLENGE RUN PLAYS AGAINST A LIVE LEAGUE: THE OTHER 29 CLUBS TAKE INJURIES
                    # AND MAKE THEIR REAL DEADLINE MOVES. BOTH ARE NO-OPS FOR THE TAKEOVER CLUB
                    # ITSELF (SEE `SeasonSimulationConfig` - builder rosters are never injured, the
                    # deadline skips takeover clubs), so this only shapes the competition around
                    # the user's team.
                    enable_injuries=challenge is not None,
                    enable_trade_deadline=challenge is not None,
                    rules=rules,
                ),
                focus_abbr=replaces,
                config_patch={'replaces': replaces},
            )

        manager_echo = manager_preference.model_dump() if manager_preference and not manager_preference.is_neutral else None
        with PostgresDB() as db:
            job_id = db.create_sim_job(
                user_id=g.user_id,
                team_id=team_id,
                # THE BUILDER TEAM IS DROPPED FROM THE STORED CONFIG - IT IS A FULL ROSTER THE
                # TEAM ITSELF ALREADY HOLDS, AND ONLY THE SETUP ECHO IS NEEDED FOR DISPLAY.
                # `replaces` IS THE *REQUESTED* CLUB HERE (NULL WHEN THE USER TOOK THE DEFAULT) -
                # THE WORKER OVERWRITES IT WITH THE RESOLVED ONE VIA `config_patch`.
                config={'year': year, 'set': showdown_set.value, 'replaces': requested_replaces, 'seed': payload.get('seed'),
                        'team_name': team.name, 'team_abbreviation': team.abbreviation, 'manager': manager_echo,
                        'challenge_instance_id': challenge['instance_id'] if challenge is not None else None,
                        'rules': rules.model_dump(mode='json')},
            )

        if not _sim_slots.acquire(blocking=False):
            with PostgresDB() as db:
                db.finish_sim_job(job_id, error='The simulator is busy right now. Try again in a minute.')
            return jsonify({'error': 'The simulator is busy right now. Try again in a minute.'}), 429

        try:
            threading.Thread(
                target=_run_sim_job, args=(job_id, build_plan, g.user_id, team_id),
                kwargs={'roster_points': roster_points, 'challenge': challenge},
                name=f'sim-{job_id[:8]}', daemon=True,
            ).start()
        except Exception:
            # THE WORKER RELEASES THE SLOT IN ITS OWN `finally`, SO IT IS ONLY OURS TO RELEASE
            # WHEN IT NEVER STARTED.
            _sim_slots.release()
            raise

        # `replaces` IS THE REQUESTED CLUB, NOT THE RESOLVED ONE, WHICH IS NOT KNOWN YET. NOTHING
        # ON THE CLIENT READS IT (THE PROGRESS SCREEN TAKES THE CLUB OFF THE JOB ROW); IT IS KEPT
        # ONLY SO THE RESPONSE SHAPE DOESN'T CHANGE.
        return jsonify({'job_id': job_id, 'status': 'queued', 'replaces': requested_replaces}), 202

    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


# FEWER GAMES PER CLUB THAN THIS IS A SEASON SO SHORT THE STANDINGS/AWARDS SCREENS ARE MEANINGLESS.
_MIN_GAMES_PER_CLUB = 20
_MAX_INJURY_SEVERITY = 3.0


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _parse_manager_preference(raw) -> ManagerPreference | None:
    """A `ManagerPreference` from a request payload, or None when absent. Raises `ValueError`
    (callers turn this into a 400) for a level outside 1-5 or a malformed shape."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError('manager must be an object')
    try:
        return ManagerPreference(**raw)
    except PydanticValidationError as exc:
        raise ValueError(f'invalid manager preference: {exc.errors()[0]["msg"]}')


def _parse_engine_settings(payload: dict) -> dict:
    """Parses the engine settings shared by a solo open sim and a sim lobby's creation payload:
    year, set, postseason toggle/format, schedule length, injuries, and rest-of-season projection
    options. Raises ValueError (callers turn this into a 400) for anything malformed.

    Returns a dict with typed values (`showdown_set: Set`, `postseason_format: PostseasonFormat`,
    `resume_as_of_date: date | None`), NOT ready to hand to `SeasonSimulationConfig` directly -
    callers still need to add `year`/`set`/`takeovers`.
    """
    try:
        year = int(payload.get('year'))
    except (TypeError, ValueError):
        raise ValueError('year is required')
    if year < _EARLIEST_SEASON:
        raise ValueError(f'Seasons before {_EARLIEST_SEASON} cannot be simulated yet.')

    try:
        showdown_set = Set(str(payload.get('set') or '2000'))
    except ValueError:
        raise ValueError(f"unknown set '{payload.get('set')}'")

    try:
        postseason_format = PostseasonFormat(str(payload.get('postseason_format') or PostseasonFormat.DYNAMIC.value))
    except ValueError:
        raise ValueError(f"unknown postseason format '{payload.get('postseason_format')}'")

    games_per_club = payload.get('games_per_club')
    if games_per_club is not None:
        try:
            games_per_club = max(int(games_per_club), _MIN_GAMES_PER_CLUB)
        except (TypeError, ValueError):
            raise ValueError('games_per_club must be a number')

    pct_of_games = payload.get('pct_of_games')
    if pct_of_games is not None:
        try:
            pct_of_games = _clamp(float(pct_of_games), 0.05, 1.0)
        except (TypeError, ValueError):
            raise ValueError('pct_of_games must be a number')

    # 0 IS A REAL CHOICE (NO INJURIES), SO ONLY A MISSING VALUE GETS THE DEFAULT
    raw_severity = payload.get('injury_severity_multiplier')
    try:
        injury_severity_multiplier = 1.0 if raw_severity is None else _clamp(float(raw_severity), 0.0, _MAX_INJURY_SEVERITY)
    except (TypeError, ValueError):
        raise ValueError('injury_severity_multiplier must be a number')

    series_lengths = payload.get('postseason_series_lengths') or {}
    if not isinstance(series_lengths, dict):
        raise ValueError('postseason_series_lengths must be an object')
    rounds = {round.value: round for round in PostseasonRound}
    for round_name, length in series_lengths.items():
        if round_name not in rounds or type(length) is not int or length not in (1, 3, 5, 7):
            raise ValueError('postseason_series_lengths takes 1, 3, 5 or 7 games for WC, DIV, CS or WS')

    # REST-OF-SEASON PROJECTION. PRESENCE OF resume_as_of_date IS THE TOGGLE - AN EMPTY/NULL
    # VALUE MEANS A PLAIN FULL-SEASON SIM, THE DEFAULT.
    raw_resume_date = payload.get('resume_as_of_date')
    resume_from_real_season = bool(raw_resume_date)
    resume_as_of_date = None
    if raw_resume_date:
        try:
            resume_as_of_date = date.fromisoformat(str(raw_resume_date))
        except ValueError:
            raise ValueError(f"invalid resume_as_of_date '{raw_resume_date}' - use YYYY-MM-DD")

    # POSTSEASON-ONLY RESUME: no regular-season games are simulated at all - every club's record
    # is seeded from the real final standings (the same seeding `resume_from_real_season` uses),
    # and the bracket itself is seeded from real postseason results played so far - see
    # `RealPostseasonBracket`. Only available takeover-free (enforced by each caller, which knows
    # whether one was requested - `Season.simulate` re-checks it too), so it always implies
    # `resume_from_real_season` and forces off the other resume-only toggle below, which means
    # nothing when no regular season is simulated.
    resume_from_real_postseason = bool(payload.get('resume_from_real_postseason'))
    if resume_from_real_postseason and not _regular_season_finished(year):
        raise ValueError(f"The {year} regular season isn't over yet, so there's no real postseason to resume from.")
    if resume_from_real_postseason:
        resume_from_real_season = True
        series_lengths = {}  # ITS SERIES ARE ALREADY UNDER WAY AT THEIR REAL LENGTHS

    # ONLY MEANINGFUL ALONGSIDE resume_as_of_date - THE ENGINE ITSELF GATES ON BOTH
    # (`config.resume_from_real_season and config.merge_real_stats`), SO A STRAY
    # merge_real_stats=True WITH NO RESUME DATE IS SILENTLY A NO-OP RATHER THAN AN ERROR.
    #
    # A POSTSEASON-ONLY RESUME ALWAYS MERGES REGARDLESS OF WHAT THE CLIENT SENT (NOT A TOGGLE
    # THERE): WITH ZERO REGULAR-SEASON GAMES SIMULATED, `league_stats` WOULD OTHERWISE BE
    # COMPLETELY EMPTY - MVP/CY YOUNG/ROY/SILVER SLUGGER WOULD HAVE NO STAT LINES TO RANK AT ALL.
    merge_real_stats = resume_from_real_postseason or (resume_from_real_season and bool(payload.get('merge_real_stats')))

    # TRADE DEADLINE. `trade_deadline_respects_standings` ONLY MATTERS WHEN THE DEADLINE IS ON,
    # SAME SHAPE AS resume_from_real_season / merge_real_stats ABOVE.
    enable_trade_deadline = not resume_from_real_postseason and bool(payload.get('enable_trade_deadline'))
    trade_deadline_respects_standings = enable_trade_deadline and bool(payload.get('trade_deadline_respects_standings'))

    return {
        'year': year, 'showdown_set': showdown_set, 'postseason_format': postseason_format,
        'games_per_club': games_per_club, 'pct_of_games': pct_of_games,
        'enable_injuries': bool(payload.get('enable_injuries')),
        'injury_severity_multiplier': injury_severity_multiplier,
        'injure_built_teams': bool(payload.get('injure_built_teams')),
        'varied_managers': bool(payload.get('varied_managers')),
        'postseason_series_lengths': series_lengths,
        'seed': payload.get('seed'), 'simulate_postseason': payload.get('simulate_postseason', True),
        'resume_from_real_season': resume_from_real_season, 'resume_as_of_date': resume_as_of_date,
        'resume_from_real_postseason': resume_from_real_postseason,
        'merge_real_stats': merge_real_stats,
        'enable_trade_deadline': enable_trade_deadline,
        'trade_deadline_respects_standings': trade_deadline_respects_standings,
        'regress_small_sample_stats': bool(payload.get('regress_small_sample_stats')),
        # THE RULES EVERY GAME IS PLAYED UNDER (`GameRules`), AS THE PLAYER CHOSE THEM FOR A SEASON
        'rules': GameRules.from_request(payload.get('rules'), GameKind.SEASON),
    }


def _settings_to_stored_config(settings: dict) -> dict:
    """JSON-serializable echo of `_parse_engine_settings`'s output, storable on `sim_lobby.config`
    - the inverse of `_config_kwargs_from_stored`, which rebuilds a `SeasonSimulationConfig` from
    this at start time. `year`/`showdown_set` are dropped since `sim_lobby` already carries them
    as their own columns.
    """
    return {
        'seed': settings['seed'], 'games_per_club': settings['games_per_club'], 'pct_of_games': settings['pct_of_games'],
        'enable_injuries': settings['enable_injuries'], 'injury_severity_multiplier': settings['injury_severity_multiplier'],
        'injure_built_teams': settings['injure_built_teams'], 'varied_managers': settings['varied_managers'], 'postseason_series_lengths': settings['postseason_series_lengths'],
        'simulate_postseason': settings['simulate_postseason'], 'postseason_format': settings['postseason_format'].value,
        'resume_from_real_season': settings['resume_from_real_season'],
        'resume_as_of_date': settings['resume_as_of_date'].isoformat() if settings['resume_as_of_date'] else None,
        'resume_from_real_postseason': settings['resume_from_real_postseason'],
        'merge_real_stats': settings['merge_real_stats'],
        'enable_trade_deadline': settings['enable_trade_deadline'],
        'trade_deadline_respects_standings': settings['trade_deadline_respects_standings'],
        'regress_small_sample_stats': settings['regress_small_sample_stats'],
        'rules': settings['rules'].model_dump(mode='json'),
    }


def _config_kwargs_from_stored(stored: dict) -> dict:
    """Inverse of `_settings_to_stored_config` - rebuilds `SeasonSimulationConfig` kwargs (minus
    `year`/`set`/`takeovers`, which the caller supplies separately) from a lobby's stored config."""
    resume_as_of_date = date.fromisoformat(stored['resume_as_of_date']) if stored.get('resume_as_of_date') else None
    return {
        'seed': stored.get('seed'), 'games_per_club': stored.get('games_per_club'), 'pct_of_games': stored.get('pct_of_games'),
        'enable_injuries': bool(stored.get('enable_injuries')),
        'injury_severity_multiplier': stored.get('injury_severity_multiplier', 1.0),
        'injure_built_teams': bool(stored.get('injure_built_teams')),
        'varied_managers': bool(stored.get('varied_managers')),
        'postseason_series_lengths': stored.get('postseason_series_lengths') or {},
        'simulate_postseason': stored.get('simulate_postseason', True),
        'postseason_format': PostseasonFormat(stored.get('postseason_format', PostseasonFormat.DYNAMIC.value)),
        'resume_from_real_season': bool(stored.get('resume_from_real_season')),
        'resume_as_of_date': resume_as_of_date,
        'resume_from_real_postseason': bool(stored.get('resume_from_real_postseason')),
        'merge_real_stats': bool(stored.get('merge_real_stats')),
        'enable_trade_deadline': bool(stored.get('enable_trade_deadline')),
        'trade_deadline_respects_standings': bool(stored.get('trade_deadline_respects_standings')),
        'regress_small_sample_stats': bool(stored.get('regress_small_sample_stats')),
        # A CONFIG STORED BEFORE `rules` HAS ONLY THE FLAT HANDEDNESS SETTING.
        'rules': GameRules.from_request(
            stored.get('rules'), GameKind.SEASON,
            base=GameRules.season(platoon_roll_adjustment=int(stored.get('platoon_roll_adjustment') or 0)),
        ),
    }


def _launch_open_sim_job(
    user_id: str, plan_factory: Callable[[], _SimLaunchPlan], job_config_echo: dict,
) -> tuple[str | None, tuple[dict, int] | None]:
    """Creates the `sim_job` row and starts the worker thread - the shared tail of a solo open sim
    and a lobby's start, once each has its own plan factory ready.

    Returns `(job_id, None)` on success, or `(None, (json_body, status_code))` on failure (the
    simulator is at capacity) - the caller re-raises that as its own response.
    """
    with PostgresDB() as db:
        job_id = db.create_sim_job(user_id=user_id, team_id=None, config=job_config_echo)

    if not _sim_slots.acquire(blocking=False):
        with PostgresDB() as db:
            db.finish_sim_job(job_id, error='The simulator is busy right now. Try again in a minute.')
        return None, ({'error': 'The simulator is busy right now. Try again in a minute.'}, 429)

    try:
        threading.Thread(
            target=_run_sim_job, args=(job_id, plan_factory, user_id, None),
            name=f'sim-{job_id[:8]}', daemon=True,
        ).start()
    except Exception:
        # THE WORKER RELEASES THE SLOT IN ITS OWN `finally`, SO IT IS ONLY OURS TO RELEASE
        # WHEN IT NEVER STARTED.
        _sim_slots.release()
        raise

    return job_id, None


def _parse_free_agent_signings(raw) -> dict[int, str]:
    """`[{mlb_id, team}]` from an open sim payload as MLB id -> requested club. Shape only - the
    players and clubs are checked against the season in `_SimLaunchPlan`'s factory."""
    if raw is None:
        return {}
    if not isinstance(raw, list):
        raise ValueError('free_agent_signings must be a list')
    signings: dict[int, str] = {}
    for entry in raw:
        if not isinstance(entry, dict):
            raise ValueError('each free agent signing needs an mlb_id and a team')
        try:
            mlb_id = int(entry.get('mlb_id'))
        except (TypeError, ValueError):
            raise ValueError('each free agent signing needs an mlb_id')
        team = str(entry.get('team') or '').upper()
        if not team:
            raise ValueError('each free agent signing needs a team')
        if mlb_id in signings:
            raise ValueError('a free agent can only sign with one club')
        signings[mlb_id] = team
    return signings


def _resolve_free_agent_signings(year: int, requested: dict[int, str], options: TakeoverOptions,
                                 taken_over: set[str]) -> tuple[dict[int, str], list[dict]]:
    """Checks requested signings against the season, on the worker thread (it reads the MLB API).

    Returns the signings to apply (MLB id -> schedule abbreviation) and their echo for the job's
    stored config. A player who signed somewhere since the form loaded is dropped rather than
    failing the run - the sim would leave him on his new club anyway.
    """
    if not requested:
        return {}, []
    if not UpcomingSeasonRosters(mlb_stats_api=_offseason_api).applies_to(year):
        raise ValueError(f'Free agents can only be signed before {year} Opening Day.')
    unsigned = {fa.mlb_id: fa for fa in UnsignedFreeAgents(mlb_stats_api=_offseason_api).for_season(year)}
    signings: dict[int, str] = {}
    echo: list[dict] = []
    for mlb_id, requested_team in requested.items():
        free_agent = unsigned.get(mlb_id)
        if free_agent is None:
            continue
        team = options.resolve(requested_team)
        if team in taken_over:
            raise ValueError(f"{free_agent.name} can't sign with {team} - that club is being taken over.")
        signings[mlb_id] = team
        echo.append({'mlb_id': mlb_id, 'name': free_agent.name, 'team': team})
    return signings, echo


class _RequestError(Exception):
    """A validation failure that already knows its HTTP status - lets a helper called from
    several routes raise the right status code without the caller having to guess from message
    text. Callers catch this and `return jsonify({'error': str(exc)}), exc.status`.
    """
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _resolve_takeovers(raw_takeovers: list, requester_user_id: str, db: PostgresDB) -> list[tuple[BuilderTeam, str | None]]:
    """Validates ownership/roster completeness for each `{team_id, replaces}` entry (DB-bound,
    called with a connection already open). Returns `(team, requested_replaces)` rows - resolving
    `replaces` against the real season is an external MLB Stats API call that must NOT happen
    while holding a DB connection, so that step is left to the caller. Raises `_RequestError`
    with the appropriate status on any validation failure.
    """
    rows: list[tuple[BuilderTeam, str | None]] = []
    for entry in raw_takeovers:
        if not isinstance(entry, dict) or not entry.get('team_id'):
            raise _RequestError('each takeover needs a team_id', 400)
        row = db.get_team(entry['team_id'], requester_user_id)
        if row is None:
            raise _RequestError(f"team {entry['team_id']} not found", 404)
        team = BuilderTeam.from_db_row(row)
        roster_error = _roster_error(team)
        if roster_error:
            raise _RequestError(f"{team.name}: {roster_error}", 422)
        rows.append((team, entry.get('replaces')))
    return rows


@sim_bp.route('/sim/open_season', methods=['POST'])
@require_auth
def start_open_sim():
    """Queue an open sim: every club plays a season, with any number of clubs optionally taken
    over by one of the caller's own teams. Returns a job id to poll.

    Deliberately separate from `start_season_sim` - that route's challenge-instance, pts-budget
    and `PlayerFilterSet` validation belongs to a Team Challenge run and does not apply here.
    """
    try:
        payload = request.get_json(silent=True) or {}

        try:
            settings = _parse_engine_settings(payload)
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400
        year, showdown_set = settings['year'], settings['showdown_set']

        raw_takeovers = payload.get('takeovers') or []
        if not isinstance(raw_takeovers, list):
            return jsonify({'error': 'takeovers must be a list'}), 400
        if settings['resume_from_real_postseason'] and raw_takeovers:
            return jsonify({'error': "Resuming from the real postseason isn't available when taking over a club."}), 400

        # OFFSEASON FREE AGENTS - SHAPE ONLY HERE. WHETHER THE SEASON IS PRE-OPENING DAY AND THE
        # PLAYERS ARE STILL UNSIGNED NEEDS THE MLB API, SO `build_plan` CHECKS THAT.
        try:
            requested_signings = _parse_free_agent_signings(payload.get('free_agent_signings'))
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400
        return_free_agents = bool(payload.get('return_free_agents'))

        # DB-BOUND CHECKS FIRST, IN ONE SHORT-LIVED CONNECTION: THE PER-USER CAP, PLUS OWNERSHIP
        # AND ROSTER VALIDATION FOR EACH REQUESTED TAKEOVER (MIRRORING `start_season_sim`'s
        # SINGLE-TEAM CHECKS - NO PTS-BUDGET OR PlayerFilterSet CHECK, THOSE ARE CHALLENGE-ONLY).
        with PostgresDB() as db:
            active = db.get_active_sim_job(g.user_id)
            if active:
                return jsonify({
                    'error': 'You already have a simulation running. Wait for it to finish.',
                    'job_id': active['job_id'],
                    'team_id': active['team_id'],
                }), 429

            try:
                takeover_rows = _resolve_takeovers(raw_takeovers, g.user_id, db)
            except _RequestError as exc:
                return jsonify({'error': str(exc)}), exc.status

        # MANAGER PREFERENCES ARE PARSED HERE, WHILE A MALFORMED ONE CAN STILL BE A 400 - ONLY THE
        # CLUB RESOLUTION ITSELF IS DEFERRED. KEYED BY THE *REQUESTED* ABBR FOR NOW; `build_plan`
        # RE-KEYS BOTH DICTS ONCE THE REAL ONES ARE KNOWN.
        try:
            requested_managers = [
                _parse_manager_preference(entry.get('manager') if isinstance(entry, dict) else None)
                for entry in raw_takeovers
            ]
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400

        # A DUPLICATE THE USER CAN ALREADY SEE IN THEIR OWN PAYLOAD IS WORTH A 400 RATHER THAN A
        # FAILED JOB. `build_plan` STILL RE-CHECKS AFTER RESOLUTION, WHICH IS WHERE TWO DIFFERENT
        # REQUESTED SPELLINGS CAN COLLAPSE ONTO ONE REAL CLUB.
        requested_abbrs = [(requested or '').upper() for _, requested in takeover_rows if requested]
        duplicate = next((a for a in requested_abbrs if requested_abbrs.count(a) > 1), None)
        if duplicate:
            return jsonify({'error': f"'{duplicate}' is being taken over more than once."}), 400

        requested_focus = payload.get('focus_abbr')

        def build_plan() -> _SimLaunchPlan:
            # RUNS ON THE WORKER THREAD - `TakeoverOptions` READS THE SEASON'S STANDINGS FROM THE
            # MLB STATS API, WHICH IS TOO SLOW TO SIT IN A REQUEST. SEE `_SimLaunchPlan`.
            options = TakeoverOptions(year=year)
            takeover_teams: dict[str, BuilderTeam] = {}
            manager_prefs: dict[str, ManagerPreference] = {}
            # `_resolve_takeovers` KEEPS `raw_takeovers` ORDER, SO THE MANAGER PARSED FROM EACH
            # REQUEST ENTRY LINES UP WITH ITS RESOLVED TEAM.
            for manager_pref, (team, requested_replaces) in zip(requested_managers, takeover_rows):
                replaces = options.resolve(requested_replaces)
                if replaces is None:
                    raise ValueError(f'No club data available for {year}.')
                if replaces in takeover_teams:
                    raise ValueError(f"'{replaces}' is being taken over more than once.")
                takeover_teams[replaces] = team
                if manager_pref is not None and not manager_pref.is_neutral:
                    manager_prefs[replaces] = manager_pref

            focus_abbr = options.resolve(requested_focus) if requested_focus else None
            signings, signing_echo = _resolve_free_agent_signings(
                year=year, requested=requested_signings, options=options, taken_over=set(takeover_teams),
            )

            return _SimLaunchPlan(
                config=SeasonSimulationConfig(
                    year=year,
                    set=showdown_set,
                    takeovers=takeover_teams,
                    manager_preferences=manager_prefs,
                    return_free_agents=return_free_agents,
                    free_agent_signings=signings,
                    **_config_kwargs_from_stored(_settings_to_stored_config(settings)),
                    # NEVER ACCEPTED FROM THE CLIENT - 3.2 MB OF THE 6.1 MB RESULT, AND NOTHING ON
                    # THE OPEN-SIM RESULT SCREEN READS THEM. SEE `start_season_sim`'s SAME OMISSION.
                    include_game_logs=False,
                    include_box_scores=False,
                ),
                focus_abbr=focus_abbr,
                config_patch={
                    'focus_abbr': focus_abbr,
                    'takeovers': [
                        {'replaces': abbr, 'team_id': team.team_id, 'team_name': team.name,
                         'manager': manager_prefs[abbr].model_dump() if abbr in manager_prefs else None}
                        for abbr, team in takeover_teams.items()
                    ],
                    'free_agent_signings': signing_echo,
                },
            )

        job_id, error = _launch_open_sim_job(
            user_id=g.user_id, plan_factory=build_plan,
            # BUILDER TEAMS ARE DROPPED FROM THE STORED CONFIG - EACH IS A FULL ROSTER THE TEAM
            # ITSELF ALREADY HOLDS, AND ONLY THE SETUP ECHO IS NEEDED FOR DISPLAY. THE CLUBS HERE
            # ARE AS REQUESTED; THE WORKER REPLACES THEM WITH THE RESOLVED ONES VIA `config_patch`.
            job_config_echo={
                'year': year, 'set': showdown_set.value, 'focus_abbr': requested_focus,
                'takeovers': [
                    {'replaces': requested, 'team_id': team.team_id, 'team_name': team.name,
                     'manager': manager_pref.model_dump() if manager_pref and not manager_pref.is_neutral else None}
                    for manager_pref, (team, requested) in zip(requested_managers, takeover_rows)
                ],
                'return_free_agents': return_free_agents,
                'free_agent_signings': [{'mlb_id': mlb_id, 'team': team} for mlb_id, team in requested_signings.items()],
                **_settings_to_stored_config(settings),
            },
        )
        if error:
            body, status = error
            return jsonify(body), status

        # THE REQUESTED FOCUS CLUB, NOT THE RESOLVED ONE, WHICH IS NOT KNOWN YET. THE CLIENT ONLY
        # USES THIS TO BUILD ITS OWN `?focus=` LINK, AND `resolve` IS AN IDENTITY FOR A CLUB THE
        # USER PICKED OUT OF THE SEASON'S OWN DROPDOWN.
        return jsonify({'job_id': job_id, 'status': 'queued', 'focus_abbr': requested_focus}), 202

    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


# ----------------------------------------------------------
# MARK: - SIM LOBBY (MULTIPLAYER)
# ----------------------------------------------------------
#
# Several users share one simulated season: each member follows a real club or takes it over with
# a team they built, the host starts it, and everyone reads the same result from their own club's
# perspective via `useClubSeason` on the frontend - no per-member sim runs, no per-member result
# rows. This is almost entirely lobby lifecycle around the open-sim machinery above, not new
# simulation logic. See `Season._build_season_teams`'s `all_takeovers` loop for how N takeovers in
# one run were already made to work before this existed.

def _generate_unique_join_code(db: PostgresDB) -> str:
    code = JoinCode.generate(lambda code: db.get_sim_lobby_by_code(code) is not None)
    if code is None:
        raise _RequestError('Could not generate a join code. Try again.', 500)
    return code


def _lobby_state_payload(db: PostgresDB, lobby: dict) -> dict:
    """Shared `{lobby, members, job}` response shape for the create/join/claim/leave/get routes.

    Lazily reconciles a 'running' lobby with its underlying `sim_job`: the worker thread that
    actually runs the sim has no idea it's running for a lobby (it just sees a job id), so this is
    the only place that link is ever followed. `sim_job` is owner-scoped to the host (whoever
    pressed start - see the "Job ownership" note on `/start` below), so the lookup must pass the
    host's id explicitly rather than the viewer's, or a non-host member would never see it resolve.
    """
    job = None
    if lobby['status'] == 'running' and lobby['job_id']:
        job = db.get_sim_job(lobby['job_id'], user_id=lobby['host_user_id'])
        if job and job['status'] in ('succeeded', 'failed', 'cancelled'):
            db.finish_sim_lobby(lobby['lobby_id'])
            lobby['status'] = 'finished'
    members = db.get_sim_lobby_members(lobby['lobby_id'])
    viewer_id = optional_user_id()
    for member in members:
        if member['user_id'] != viewer_id:  # HOW A MEMBER MANAGES IS THEIRS TO KNOW
            member['manager_preference'] = None
    return {'lobby': lobby, 'members': members, 'job': job}


@sim_bp.route('/sim/lobby', methods=['POST'])
@require_auth
def create_sim_lobby():
    """Create a new open sim lobby other users can join by code. The host's engine settings
    (year, set, schedule length, injuries, rest-of-season projection, ...) are fixed at creation -
    the same options a solo open sim's setup form collects. Which clubs get taken over, and by
    whom, is decided by member claims later, at start time."""
    try:
        payload = request.get_json(silent=True) or {}
        try:
            settings = _parse_engine_settings(payload)
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400

        with PostgresDB() as db:
            try:
                join_code = _generate_unique_join_code(db)
            except _RequestError as exc:
                return jsonify({'error': str(exc)}), exc.status
            lobby_id = db.create_sim_lobby(
                host_user_id=g.user_id, join_code=join_code, year=settings['year'],
                showdown_set=settings['showdown_set'].value, config=_settings_to_stored_config(settings),
            )
            lobby = db.get_sim_lobby(lobby_id)

        return jsonify(_lobby_state_payload(db, lobby)), 201

    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/lobby/<code>/join', methods=['POST'])
def join_sim_lobby(code: str):
    """Resolves a join code to a lobby's current state. Doesn't create membership itself - claiming
    a club (`POST /sim/lobby/<id>/claim`) is the actual join action, so this works even signed out,
    same as browsing a challenge before deciding to take it on."""
    try:
        with PostgresDB() as db:
            lobby = db.get_sim_lobby_by_code(JoinCode.normalize(code))
            if lobby is None:
                return jsonify({'error': 'Lobby not found or expired.'}), 404
            return jsonify(_lobby_state_payload(db, lobby)), 200

    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/lobby/<lobby_id>', methods=['GET'])
def get_sim_lobby(lobby_id: str):
    """Current lobby state - polled by every member's client (~2s) while waiting/running, the
    lobby's equivalent of a solo sim's job-progress poll."""
    try:
        with PostgresDB() as db:
            lobby = db.get_sim_lobby(lobby_id)
            if lobby is None:
                return jsonify({'error': 'Lobby not found or expired.'}), 404
            return jsonify(_lobby_state_payload(db, lobby)), 200

    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/lobby/<lobby_id>/claim', methods=['POST'])
@require_auth
def claim_sim_lobby(lobby_id: str):
    """Claim (or change) a club in an open lobby - optionally with one of the caller's own teams
    (a takeover) or none (follow only). Re-validated for real at start time (roster completeness
    can drift after claiming, and the lobby can fill up around a slow claimant), so this is a
    best-effort check, not the final word."""
    try:
        payload = request.get_json(silent=True) or {}
        club_abbr = payload.get('club_abbr')
        if not club_abbr:
            return jsonify({'error': 'club_abbr is required'}), 400
        team_id = payload.get('team_id') or None
        try:
            manager = _parse_manager_preference(payload.get('manager'))
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400
        # ONLY A TAKEOVER HAS A CLUB TO MANAGE
        manager_preference = manager.model_dump() if team_id and manager and not manager.is_neutral else None

        with PostgresDB() as db:
            lobby = db.get_sim_lobby(lobby_id)
            if lobby is None:
                return jsonify({'error': 'Lobby not found or expired.'}), 404
            if lobby['status'] != 'open':
                return jsonify({'error': f"This lobby is {lobby['status']} and no longer accepting claims."}), 400

            if team_id:
                row = db.get_team(team_id, g.user_id)
                if row is None:
                    return jsonify({'error': 'team not found'}), 404
                team = BuilderTeam.from_db_row(row)
                roster_error = _roster_error(team)
                if roster_error:
                    return jsonify({'error': roster_error}), 422

        # NO DB CONNECTION HELD - SAME REASONING AS start_open_sim's TakeoverOptions CALL.
        try:
            resolved_abbr = TakeoverOptions(year=lobby['year']).resolve(club_abbr)
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400
        if resolved_abbr is None:
            return jsonify({'error': f"No club data available for {lobby['year']}."}), 400

        with PostgresDB() as db:
            # A FIRST CLAIM IS A JOIN; SWITCHING CLUBS AFTER ISN'T NEWS TO THE HOST
            was_member = any(m['user_id'] == g.user_id for m in db.get_sim_lobby_members(lobby_id))
            claimed = db.claim_sim_lobby_club(lobby_id, g.user_id, resolved_abbr, team_id, manager_preference)
            if not claimed:
                return jsonify({'error': f"'{resolved_abbr}' is already claimed by another player."}), 409
            if not was_member:
                Notifier(db).lobby_joined(lobby, g.user_id)
            lobby = db.get_sim_lobby(lobby_id)
            return jsonify(_lobby_state_payload(db, lobby)), 200

    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/lobby/<lobby_id>/leave', methods=['POST'])
@require_auth
def leave_sim_lobby(lobby_id: str):
    """Drop the caller's own claim. The host can't leave their own lobby - there's no route to
    transfer or delete it, so that would strand it in a state nobody can ever start."""
    try:
        with PostgresDB() as db:
            lobby = db.get_sim_lobby(lobby_id)
            if lobby is None:
                return jsonify({'error': 'Lobby not found or expired.'}), 404
            if lobby['host_user_id'] == g.user_id:
                return jsonify({'error': "The host can't leave their own lobby."}), 400
            db.leave_sim_lobby(lobby_id, g.user_id)
            return jsonify(_lobby_state_payload(db, lobby)), 200

    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/lobby/<lobby_id>/start', methods=['POST'])
@require_auth
def start_sim_lobby(lobby_id: str):
    """Host-only: build `takeovers` from every member's claim, launch the sim, and record which
    job the lobby is now watching.

    Job ownership: the job is created under the HOST's `user_id`, exactly like a solo open sim -
    so the per-user concurrency cap (`get_active_sim_job`) applies to the host for the run's
    duration, and every other member keeps their own independent cap untouched. A host who tries
    to start a personal sim while their lobby sim is running gets the same `SimAlreadyRunningError`
    → "view existing" path a solo run's cap already provides, for free.
    """
    try:
        with PostgresDB() as db:
            lobby = db.get_sim_lobby(lobby_id)
            if lobby is None:
                return jsonify({'error': 'Lobby not found or expired.'}), 404
            if lobby['host_user_id'] != g.user_id:
                return jsonify({'error': 'Only the host can start this lobby.'}), 403
            if lobby['status'] != 'open':
                return jsonify({'error': f"This lobby is already {lobby['status']}."}), 400

            active = db.get_active_sim_job(g.user_id)
            if active:
                return jsonify({
                    'error': 'You already have a simulation running. Wait for it to finish.',
                    'job_id': active['job_id'], 'team_id': active['team_id'],
                }), 429

            # RE-VALIDATED HERE, NOT JUST AT CLAIM TIME - A MEMBER'S TEAM CAN CHANGE (OR THE TEAM
            # ITSELF DISAPPEAR) BETWEEN CLAIMING AND THE HOST PRESSING START.
            members = db.get_sim_lobby_members(lobby_id)
            takeover_teams: dict[str, BuilderTeam] = {}
            manager_prefs: dict[str, ManagerPreference] = {}
            for member in members:
                if not member['team_id']:
                    continue
                row = db.get_team(member['team_id'], member['user_id'])
                if row is None:
                    return jsonify({'error': f"{member['club_abbr']}'s team is no longer available."}), 422
                team = BuilderTeam.from_db_row(row)
                roster_error = _roster_error(team)
                if roster_error:
                    return jsonify({'error': f"{member['club_abbr']} ({team.name}): {roster_error}"}), 422
                takeover_teams[member['club_abbr']] = team
                if member['manager_preference']:
                    manager_prefs[member['club_abbr']] = ManagerPreference(**member['manager_preference'])

            if (lobby['config'] or {}).get('resume_from_real_postseason') and takeover_teams:
                return jsonify({'error': "Resuming from the real postseason isn't available when a club has been taken over."}), 400

        config = SeasonSimulationConfig(
            year=lobby['year'],
            set=Set(lobby['showdown_set']),
            takeovers=takeover_teams,
            manager_preferences=manager_prefs,
            **_config_kwargs_from_stored(lobby['config'] or {}),
            include_game_logs=False,
            include_box_scores=False,
        )

        job_id, error = _launch_open_sim_job(
            # NOTHING TO DEFER HERE: A LOBBY'S CLUBS WERE RESOLVED AT CLAIM TIME AND ARE STORED ON
            # THE MEMBER ROWS, SO THIS PATH NEVER TOUCHES `TakeoverOptions`.
            user_id=g.user_id, plan_factory=lambda: _SimLaunchPlan(config=config),
            job_config_echo={
                'year': lobby['year'], 'set': lobby['showdown_set'], 'lobby_id': lobby_id,
                'takeovers': [{'replaces': abbr, 'team_name': team.name} for abbr, team in takeover_teams.items()],
                **(lobby['config'] or {}),
            },
        )
        if error:
            body, status = error
            return jsonify(body), status

        with PostgresDB() as db:
            db.set_sim_lobby_running(lobby_id, job_id)
            lobby = db.get_sim_lobby(lobby_id)
            Notifier(db).lobby_started(lobby, db.get_sim_lobby_members(lobby_id))
            return jsonify(_lobby_state_payload(db, lobby)), 202

    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


def _friendly_phase(message: str) -> str | None:
    """Coarse user-facing stage for a `status_callback` message.

    The engine emits setup milestones and one batch of per-team roster notes ("STL: 7 man(s) short
    of a 40-man roster") down the same channel. Notes are useful in the CLI but are noise in a
    progress bar, so they and anything unrecognized return None and leave the phase as it was.
    """
    # CHECKED FIRST: THE NOTES MENTION "CARD" AND "ROSTER", WHICH WOULD OTHERWISE MATCH A STAGE
    # (AND "card" WOULD SEND THE BAR BACK TO 'Loading players').
    if message.startswith(ROSTER_NOTES_PREFIX):
        return None
    text = message.lower()
    if 'postseason' in text:
        return 'Simulating the postseason'
    if text.startswith('simulating'):
        return 'Simulating games'
    if text.startswith('replacing'):
        return 'Setting up teams'
    if 'schedule' in text:
        return 'Building the schedule'
    if 'card' in text or 'player pool' in text:
        return 'Loading players'
    # PER-TEAM WARNINGS ALSO MENTION "ROSTER" - THEY ARE NOT A STAGE.
    if 'roster' in text and 'short' not in text:
        return 'Setting up teams'
    return None


def _fielded_roster(row: dict) -> list[dict]:
    """A team's roster slots minus the bench. A challenge's `player_filters` restricts who can
    take the field/mound, not who's stashed on the bench, so bench slots are exempt from both
    the launch-time eligibility check and the "use an existing team" picker."""
    return [slot for slot in row.get('roster', []) if slot.get('roster_position') != 'BE']


def _has_wotc_cards(row: dict) -> bool:
    """Whether any roster slot - bench included - holds an original WOTC card. Challenges are
    Bot-cards only, so unlike `player_filters` this ban isn't limited to the fielded roster."""
    return any((slot.get('card_source') or '').upper() == 'WOTC' for slot in row.get('roster', []))


def _record_abbr(record) -> str:
    """A `TeamRecord`'s identity abbreviation, upper-cased. A takeover club keeps the replaced
    club's schedule key as `name`, so `identity.abbreviation` is the reliable one, then `name`."""
    identity_abbr = (record.identity.abbreviation if record.identity else None) or record.name
    return (identity_abbr or '').strip().upper()


def _find_team_record(standings, abbr: str | None, own_abbr: str | None = None):
    """The `TeamRecord` a `beat_team_record` goal's `target_abbr` resolves to within a played
    season's final standings, or None.

    `abbr` is either a real club abbreviation, matched directly, or a `BeatTarget` sentinel
    ("BEST_RECORD"/"WORST_RECORD"), resolved dynamically from every *other* club's record in
    `standings` (excluding `own_abbr`, the takeover team - without that exclusion "beat the best
    record" would compare the player's own team to itself). Which club that is isn't knowable
    until the season is actually played, since games aren't deterministic - see `BeatTarget`.
    """
    if not abbr:
        return None
    target = abbr.strip().upper()
    if target in (BeatTarget.BEST_RECORD.value, BeatTarget.WORST_RECORD.value):
        own = (own_abbr or '').strip().upper()
        candidates = [
            record for division in standings.divisions.values() for record in division
            if _record_abbr(record) != own
        ]
        if not candidates:
            return None
        pick = max if target == BeatTarget.BEST_RECORD.value else min
        return pick(candidates, key=lambda record: record.wins)
    for division in standings.divisions.values():
        for record in division:
            if _record_abbr(record) == target:
                return record
    return None


def _challenge_passed(
    goal_type: str, goal_value: dict | None, team_season, won_pennant: bool, standings=None, own_abbr: str | None = None,
    beat_team_record: dict | None = None,
) -> bool:
    """Evaluate a challenge's goal against the played season's result.

    A `beat_team_record` goal is graded against the record the challenge card displays
    (`beat_team_record`, resolved at generation time) so the number the user is shown is the
    number they have to beat. Only instances created before that snapshot existed fall back to
    resolving the target from the simulated standings.
    """
    if goal_type == 'made_playoffs':
        return team_season.made_playoffs
    if goal_type == 'win_division':
        return team_season.division_rank == 1
    if goal_type == 'win_pennant':
        return won_pennant
    if goal_type == 'win_world_series':
        return team_season.is_champion
    if goal_type == 'min_wins':
        return team_season.wins >= (goal_value or {}).get('min_wins', 0)
    if goal_type == 'beat_team_record':
        if beat_team_record and beat_team_record.get('wins') is not None:
            return team_season.wins > beat_team_record['wins']
        target = _find_team_record(standings, (goal_value or {}).get('target_abbr'), own_abbr=own_abbr) if standings else None
        return target is not None and team_season.wins > target.wins
    return False


def _run_sim_job(
    job_id: str, plan_factory: Callable[[], _SimLaunchPlan], user_id: str | None = None, team_id: str | None = None,
    roster_points: int | None = None, challenge: dict | None = None,
) -> None:
    """Run one simulation to completion and record the result.

    Runs in a background thread with its own DB connections - it must never share the one the
    request used, and the progress writer needs one separate from the simulation's own reads.

    `plan_factory` is called once, here, under the watchdog and with a progress row already
    written - see `_SimLaunchPlan` for why the last of the setup work belongs on this side of the
    202 rather than in the request.

    A plan whose `focus_abbr` is None is an open sim: `SeasonSummaryBuilder` covers every club
    instead of one, and `team_id`/`challenge`/`roster_points` are all naturally None/absent for
    that kind of run - a challenge is by definition scoped to one team's own attempt.
    """
    started_at = time.monotonic()
    dyno = _dyno_id()
    sim_thread_id = threading.get_ident()
    # LAST PHASE THE WORKER REPORTED - MIRRORED IN-PROCESS SO THE WATCHDOG, THE `finally` GUARD
    # AND THE CRASH LOGS CAN NAME WHERE A RUN DIED WITHOUT A DB READ.
    progress_state = {'phase': 'starting'}
    start_rss, start_peak = _process_memory_mb()
    print(f"[sim {job_id}] starting (thread={threading.current_thread().name}, dyno={dyno}, {_memory_str(start_rss, start_peak)})")

    def _elapsed() -> float:
        return time.monotonic() - started_at

    # THE WATCHDOG AND THE WORKER'S `finally` BOTH RELEASE THE SLOT ON A TIMEOUT - GUARD SO THE
    # SECOND ONE IS A NO-OP (A DOUBLE release() ON A BoundedSemaphore RAISES AND CORRUPTS THE COUNT).
    _slot_lock = threading.Lock()
    _slot_released = {'done': False}

    def _release_slot_once() -> None:
        with _slot_lock:
            if _slot_released['done']:
                return
            _slot_released['done'] = True
        _sim_slots.release()

    def _on_deadline() -> None:
        phase = progress_state['phase']
        frame = sys._current_frames().get(sim_thread_id)
        stack = ''.join(traceback.format_stack(frame)) if frame else '(sim thread stack unavailable)'
        print(f"[sim {job_id}] DEADLINE: exceeded {_SIM_MAX_RUNTIME_SECONDS}s in phase '{phase}' "
              f"(t+{_elapsed():.0f}s). Sim thread stack:\n{stack}", flush=True)
        faulthandler.dump_traceback()  # ALL THREADS TO STDERR - IN CASE THE FREEZE IS OFF-THREAD
        try:
            with PostgresDB() as db:
                db.finish_sim_job(
                    job_id,
                    error=f"Simulation exceeded the {_SIM_MAX_RUNTIME_SECONDS}s limit in phase '{phase}'.",
                    error_context={'reason': 'deadline', 'phase': phase,
                                   'elapsed_seconds': round(_elapsed(), 1),
                                   'stuck_stack': stack.splitlines()[-30:]},
                )
        except Exception:
            traceback.print_exc()
        # The zombie sim thread can't be killed from here, but its slot is freed now and its next
        # progress write hits a terminal row -> raises SimCancelled -> it unwinds on its own.
        _release_slot_once()

    watchdog = threading.Timer(_SIM_MAX_RUNTIME_SECONDS, _on_deadline)
    watchdog.name = f'sim-wd-{job_id[:8]}'
    watchdog.daemon = True
    watchdog.start()

    try:
        last_write = datetime.min
        # LATEST RUNNING GAME-BY-GAME RECORD FOR `team_abbr` (PLUS THAT CLUB'S TOTAL SCHEDULED
        # GAMES, SO THE CHART CAN FIX ITS X-AXIS), REFRESHED EVERY FOCUS-TEAM GAME BY `on_timeline`
        # AND FLUSHED TO THE JOB ROW ON THE NEXT THROTTLED PROGRESS WRITE, SO THE WEB PROGRESS
        # SCREEN CAN ANIMATE A LIVE WIN% CHART.
        latest_timeline: list[dict] = []
        latest_timeline_total = 0

        def write_progress(
            phase: str | None = None, completed: int | None = None, total: int | None = None,
            last_status: str | None = None, dyno_id: str | None = None,
        ) -> None:
            if phase and phase != progress_state['phase']:
                print(f"[sim {job_id}] {phase} (t+{_elapsed():.0f}s)")
            if phase:
                progress_state['phase'] = phase
            try:
                with PostgresDB() as progress_db:
                    still_active = progress_db.update_sim_job_progress(
                        job_id, phase=phase, games_completed=completed, games_total=total,
                        progress_games=latest_timeline or None,
                        progress_games_total=latest_timeline_total or None,
                        last_status=last_status, dyno=dyno_id,
                    )
            except Exception:
                return  # PROGRESS IS COSMETIC - A WRITE FAILURE MUST NEVER KILL THE RUN
            # THE CANCELLATION CHECK MUST STAY OUTSIDE THE try/except ABOVE, OR THE BARE
            # `except Exception` WOULD SWALLOW THE RAISE AND CANCELLATION WOULD NEVER FIRE.
            if not still_active:
                raise SimCancelled()

        def on_progress(completed: int, total: int) -> None:
            nonlocal last_write
            now = datetime.now()
            if completed < total and now - last_write < _PROGRESS_WRITE_INTERVAL:
                return
            last_write = now
            write_progress(completed=completed, total=total)

        def on_timeline(timeline: list[dict], total_games: int) -> None:
            nonlocal latest_timeline, latest_timeline_total
            # A SHALLOW COPY - THE ENGINE KEEPS MUTATING THE LIST IT PASSES, AND THE DICTS ARE
            # NEVER TOUCHED AGAIN ONCE APPENDED, SO COPYING THE LIST ALONE IS ENOUGH.
            latest_timeline = list(timeline)
            latest_timeline_total = total_games

        def on_status(message: str) -> None:
            # EVERY setup/roster message is stored as `last_status` (not just the ones that map to
            # a coarse phase) AND bumps `updated_at`, so a hang during setup leaves a specific
            # breadcrumb instead of a frozen phase, and the stale-job reaper sees a live worker.
            write_progress(phase=_friendly_phase(message), last_status=(message or '')[:_MAX_STATUS_LEN])

        # ALWAYS RUN (NOT JUST FOR FOCUS-TEAM RUNS): this also lazily adds the `last_status`/`dyno`
        # forensic columns, which every run's progress writes now touch.
        try:
            with PostgresDB() as setup_db:
                setup_db.ensure_sim_job_progress_column()
        except Exception:
            traceback.print_exc()  # WORST CASE THE LIVE CHART / BREADCRUMBS ARE SKIPPED - RUN IS FINE

        write_progress(phase='Starting simulation', dyno_id=dyno)

        # THE MLB STATS API CALL THAT RESOLVES THE REAL CLUB HAPPENS HERE, NOT IN THE REQUEST -
        # SEE `_SimLaunchPlan`. IT SITS INSIDE THE try SO A FAILURE LANDS ON THE ROW AS A NORMAL
        # JOB ERROR, AND AFTER THE WATCHDOG STARTS SO A HUNG UPSTREAM IS TIMED OUT LIKE ANY OTHER
        # WEDGED PHASE RATHER THAN HANGING THE THREAD FOREVER. ITS OWN PHASE (ONE EXTRA ROW WRITE
        # PER JOB) SO A FAILURE OR TIMEOUT IN HERE NAMES THIS STEP RATHER THAN THE WHOLE STARTUP.
        #
        # MUST BE A PHASE NAME `_friendly_phase` NEVER RETURNS, AND MUST BE ORDERED FIRST IN THE
        # FRONTEND'S `SETUP_PHASES`: that list is read as a chronological sequence, so reusing a
        # label the engine emits later ('Setting up teams', when it builds rosters) sent the
        # progress bar forward to the end of setup and then back again.
        write_progress(phase='Preparing the season', last_status="Looking up the season's real clubs...")
        plan = plan_factory()
        config, team_abbr = plan.config, plan.focus_abbr
        if plan.config_patch:
            try:
                with PostgresDB() as patch_db:
                    patch_db.merge_sim_job_config(job_id, plan.config_patch)
            except Exception:
                traceback.print_exc()  # THE ECHO IS DISPLAY-ONLY - NEVER FAIL A RUN OVER IT

        # `log_callback` STAYS UNSET: IT FIRES PER PLATE APPEARANCE (~185k TIMES) AND FORCES
        # GameLogEntry CONSTRUCTION EVEN WHEN THE LOG IS NEVER COLLECTED.
        result = Season(config=config).simulate(
            progress_callback=on_progress, status_callback=on_status,
            focus_team_abbr=team_abbr, timeline_callback=on_timeline,
        )

        with PostgresDB() as check_db:
            # POSTSEASON HAS NO CALLBACK OF ITS OWN, SO A CANCEL (OR A WATCHDOG TIMEOUT THAT FIRED
            # DURING IT) ONLY SURFACES HERE - WITHOUT THIS, A TERMINAL RUN COULD STILL GET
            # PERMANENTLY RECORDED BELOW.
            if check_db.is_sim_job_terminal(job_id):
                return

        write_progress(phase='Building results')
        summary = SeasonSummaryBuilder(result=result, team_abbr=team_abbr).build()
        # DROP THE ~6 MB RESULT BEFORE THE WRITE - ONLY THE PROJECTION IS PERSISTED.
        del result

        challenge_result = None
        won_pennant = None
        if challenge is not None:
            # A PENNANT IS A WORLD SERIES APPEARANCE, NOT AN LCS WIN - PRE-1969 FORMATS HAVE NO
            # CHAMPIONSHIP ROUND (THE LEAGUE WINNER GOES STRAIGHT TO THE WS).
            won_pennant = any(
                series.round == PostseasonRound.WORLD_SERIES.value and team_abbr in (series.home_team, series.away_team)
                for series in summary.postseason
            )
            passed = _challenge_passed(
                challenge['goal_type'], challenge['goal_value'], summary.team, won_pennant,
                standings=summary.standings, own_abbr=team_abbr,
                beat_team_record=challenge.get('beat_team_record'),
            )
            challenge_result = 'passed' if passed else 'failed'

        payload = summary.model_dump(mode='json')
        with PostgresDB() as db:
            # The permanent record - written before the job is marked done, so a client that
            # sees "succeeded" can always find the season it points to. Unlike the old
            # leaderboard-only write, this is no longer best-effort: it is now the only place
            # the result is stored at all, so a failure here must fail the job, not just log.
            db.record_sim_season(
                job_id=job_id, user_id=user_id, team_id=team_id,
                team=config.takeover_team.model_dump(mode='json') if config.takeover_team else {},
                summary=payload,
                challenge_instance_id=challenge['instance_id'] if challenge is not None else None,
                challenge_result=challenge_result,
                won_pennant=won_pennant,
                roster_points=roster_points,
            )
            db.finish_sim_job(job_id)
            # A LOBBY'S SEASON: ITS PLAYERS HEAR ABOUT IT EVEN IF NOBODY HAS THE LOBBY OPEN
            Notifier(db).sim_job_finished(job_id)
        print(f"[sim {job_id}] succeeded (t+{_elapsed():.0f}s)")

    except SimCancelled:
        # THE ROW IS ALREADY TERMINAL - EITHER A USER CANCEL OR THE WATCHDOG BELOW BEAT US TO IT
        # (update_sim_job_progress ONLY SUCCEEDS WHILE THE ROW IS STILL queued/running) -
        # finish_sim_job WOULD BE A NO-OP EITHER WAY.
        print(f"[sim {job_id}] stopped - job row already terminal (t+{_elapsed():.0f}s)")
    except GameStuckError as exc:
        # A GAME THAT COULD NOT END. WITHOUT THIS GUARD THE WORKER WOULD SPIN UNTIL THE STALE-JOB
        # REAPER KILLED IT WITH A GENERIC "STOPPED RESPONDING". `exc.context` IS THE STRUCTURED
        # GAME STATE - LOGGED HERE, AND FOLDED INTO THE STORED ERROR SO THE JOB ROW EXPLAINS ITSELF.
        traceback.print_exc()
        print(f"[sim {job_id}] stuck game in phase '{progress_state['phase']}' (t+{_elapsed():.0f}s); "
              f"context: {json.dumps(exc.context, default=str)}")
        try:
            with PostgresDB() as db:
                db.finish_sim_job(job_id, error=str(exc), error_context=exc.context)
        except Exception:
            traceback.print_exc()
    except BaseException as exc:
        # BaseException, not Exception: a worker-shutdown SystemExit / KeyboardInterrupt should
        # still land a recorded reason on the row rather than falling through to the reaper.
        traceback.print_exc()
        print(f"[sim {job_id}] failed in phase '{progress_state['phase']}' (t+{_elapsed():.0f}s): "
              f"{type(exc).__name__}: {exc}")
        try:
            with PostgresDB() as db:
                db.finish_sim_job(job_id, error=f"{type(exc).__name__} in phase '{progress_state['phase']}': {exc}")
        except Exception:
            traceback.print_exc()
    finally:
        watchdog.cancel()
        _release_slot_once()
        # BELT AND SUSPENDERS: if the row somehow never reached a terminal state above (an error
        # inside a handler, a BaseException that skipped it), close it out now with the last phase
        # rather than leaving it for the stale-job reaper.
        try:
            with PostgresDB() as db:
                if not db.is_sim_job_terminal(job_id):
                    db.finish_sim_job(
                        job_id,
                        error=f"Worker thread exited without finishing (last phase: {progress_state['phase']}).",
                    )
        except Exception:
            traceback.print_exc()
        end_rss, end_peak = _process_memory_mb()
        try:
            with PostgresDB() as db:
                db.record_sim_job_memory(job_id, {
                    'rss_start_mb': round(start_rss, 1) if start_rss is not None else None,
                    'rss_end_mb': round(end_rss, 1) if end_rss is not None else None,
                    'peak_start_mb': round(start_peak, 1),
                    'peak_end_mb': round(end_peak, 1),
                })
        except Exception:
            traceback.print_exc()
        print(f"[sim {job_id}] worker exited (t+{_elapsed():.0f}s, {_memory_str(end_rss, end_peak, start_rss)})")


# ----------------------------------------------------------
# MARK: - POLLING
# ----------------------------------------------------------

@sim_bp.route('/sim/challenges', methods=['GET'])
def get_challenges():
    """Active challenge instances, joined to their template.

    Unauthenticated callers just see the list; a signed-in caller also gets their own best
    attempt (if any) at each instance.
    """
    try:
        user_id = optional_user_id()
        with PostgresDB() as db:
            challenges = db.fetch_active_challenges(user_id=user_id)
        return jsonify({'challenges': challenges}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/challenges/<instance_id>', methods=['GET'])
def get_challenge_instance_route(instance_id):
    """A single challenge instance, active or expired - the shareable, direct-link page for one
    challenge. Unlike `/sim/challenges`, this resolves regardless of expiration, so a link shared
    while an instance was live still explains itself after it rotates out.
    """
    try:
        user_id = optional_user_id()
        with PostgresDB() as db:
            instance = db.get_challenge_instance(instance_id, user_id=user_id)
        if not instance:
            return jsonify({'error': 'Challenge not found.'}), 404
        return jsonify({'challenge': instance}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/challenges/<instance_id>/eligible_teams', methods=['GET'])
@require_auth
def get_eligible_teams(instance_id):
    """Which of the caller's own teams could be used for this challenge right now - the same
    budget/drafting/player_filters checks `start_season_sim` enforces at launch, run ahead of time
    so the "use an existing team" picker doesn't offer a team that would just fail at launch.

    The roster checks (the WOTC ban, plus `PlayerFilterSet` when the challenge restricts players)
    only run against teams that already clear the cheap budget/drafting filter.
    """
    try:
        with PostgresDB() as db:
            challenge = db.get_challenge_instance(instance_id)
            if not challenge or challenge['expires_at'] <= datetime.now():
                return jsonify({'error': 'This challenge is no longer active.'}), 400

            roster_min = challenge.get('roster_size') or 0
            candidates = [
                t for t in db.get_user_teams(g.user_id)
                if not t['is_drafting']
                # FULL PRICE: A TEAM'S TWO-WAY DISCOUNT DOESN'T APPLY IN A CHALLENGE (SEE start_season_sim)
                and (challenge['pts_limit'] is None or t['full_price_points'] <= challenge['pts_limit'])
                and t['roster_count'] >= roster_min
            ]

            # ROSTERS ARE NEEDED FOR THE WOTC BAN REGARDLESS OF player_filters, BUT ONLY FOR TEAMS
            # THAT ALREADY CLEARED THE CHEAP SUMMARY CHECKS ABOVE.
            player_filters = challenge.get('player_filters')
            filter_set = PlayerFilterSet(filters=player_filters) if player_filters else None
            eligible_ids = []
            for candidate in candidates:
                row = db.get_team(candidate['team_id'], g.user_id)
                if row is None or _has_wotc_cards(row):
                    continue
                if filter_set is None or (
                    all(filter_set.matches(slot) for slot in _fielded_roster(row))
                    and not filter_set.missing_required_players(row.get('roster') or [])
                    and not filter_set.team_defense_shortfalls(row.get('roster') or [])
                ):
                    eligible_ids.append(candidate['team_id'])
        return jsonify({'team_ids': eligible_ids}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/leaderboard', methods=['GET'])
def get_sim_leaderboard():
    """Played seasons ranked by wins, split into groups within each season - one group for
    open-play runs, plus one group per challenge instance played that year - newest season first.
    Each group ranks its own entries independently, since comparing wins across different
    budgets/goals wouldn't mean anything.

    Unauthenticated callers see public teams only; a signed-in user additionally sees their own
    private results and has their rows flagged.
    """
    try:
        user_id = optional_user_id()
        year = request.args.get('year', type=int)
        limit = min(request.args.get('limit', default=25, type=int), 100)
        sort = request.args.get('sort', default='wins')

        rows = []
        with PostgresDB() as db:
            rows = db.fetch_sim_leaderboard(user_id=user_id, year=year, per_season_limit=limit, sort=sort)

        # Rows arrive ordered by (year DESC, open-play-first, challenge_title ASC, rank ASC), so
        # seasons and their groups both fall out in a single pass.
        seasons: list[dict] = []
        for row in rows:
            if not seasons or seasons[-1]['year'] != row['year']:
                seasons.append({'year': row['year'], 'has_own_entry': False, 'groups': []})
            season = seasons[-1]

            group_id = row['challenge_instance_id']
            groups = season['groups']
            if not groups or groups[-1]['challenge_instance_id'] != group_id:
                groups.append({
                    'challenge_instance_id': group_id,
                    'challenge_title': row.pop('challenge_title'),
                    'challenge_slug': row.pop('challenge_slug'),
                    'challenge_description': row.pop('challenge_description'),
                    'challenge_starts_at': row.pop('challenge_starts_at'),
                    'challenge_expires_at': row.pop('challenge_expires_at'),
                    'entries': [],
                })
            else:
                row.pop('challenge_title', None)
                row.pop('challenge_slug', None)
                row.pop('challenge_description', None)
                row.pop('challenge_starts_at', None)
                row.pop('challenge_expires_at', None)
            groups[-1]['entries'].append(row)

            if row.get('is_own'):
                season['has_own_entry'] = True

        return jsonify({'seasons': seasons}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/history', methods=['GET'])
@require_auth
def get_sim_history():
    """The signed-in user's own played seasons, newest first - every run, not just the best."""
    try:
        limit = min(request.args.get('limit', default=100, type=int), 200)
        team_id = request.args.get('team_id')
        challenges_only = request.args.get('challenges_only', default='false', type=str).lower() == 'true'
        with PostgresDB() as db:
            seasons = db.fetch_user_sim_seasons(g.user_id, limit=limit, team_id=team_id, challenges_only=challenges_only)
        return jsonify({'seasons': seasons}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/recent', methods=['GET'])
def get_recent_sims():
    """The most recently played seasons across the community, newest first - public teams (and
    team-less open sims) only. A signed-in caller's own runs are excluded, since this backs the
    "Community" column next to their own "Mine" recent-sims list.
    """
    try:
        user_id = optional_user_id()
        limit = min(request.args.get('limit', default=5, type=int), 25)
        challenges_only = request.args.get('challenges_only', default='false', type=str).lower() == 'true'
        with PostgresDB() as db:
            seasons = db.fetch_recent_sim_seasons(exclude_user_id=user_id, limit=limit, challenges_only=challenges_only)
        return jsonify({'seasons': seasons}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/teams/<team_id>/seasons', methods=['GET'])
def get_team_sim_seasons(team_id: str):
    """Every season played with this team, newest first, regardless of who ran it.

    A public team can be simulated by any signed-in user, not just its owner, so this can span
    multiple users. Unauthenticated callers see it when the team is public; the owner always can.
    """
    try:
        user_id = optional_user_id()
        limit = min(request.args.get('limit', default=10, type=int), 50)
        with PostgresDB() as db:
            seasons = db.fetch_team_sim_seasons(team_id, viewer_user_id=user_id, limit=limit)
        return jsonify({'seasons': seasons}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


# ----------------------------------------------------------
# MARK: - SIMULATING A REAL MLB GAME
# ----------------------------------------------------------

# The setup is a few seconds of MLB API calls plus a card lookup, and every viewer of the same
# game wants the identical answer. Short-lived because a live game's state moves constantly.
_GAME_SETUP_CACHE_TTL = timedelta(seconds=20)
_game_setup_cache: dict[str, tuple[dict, datetime]] = {}


def _game_setup(game_pk: int, showdown_set: Set, from_beginning: bool = False) -> dict:
    """Cached `MLBGameSetup` payload for a game.

    A finished or not-yet-started game is stable, so it caches cleanly. A live game's start state
    changes with every pitch, but a 20 second window is well inside the ~30s the game page itself
    polls at, and a takeover always re-reads the live state at simulate time anyway.
    """

    cache_key = f"{game_pk}:{showdown_set.value}:{from_beginning}"
    cached = _game_setup_cache.get(cache_key)
    if cached and datetime.now() - cached[1] < _GAME_SETUP_CACHE_TTL:
        return cached[0]

    setup = MLBGameSimulator(game_pk=game_pk, showdown_set=showdown_set).build_setup(from_beginning=from_beginning)
    payload = setup.model_dump(mode='json')
    _game_setup_cache[cache_key] = (payload, datetime.now())
    return payload


@sim_bp.route('/sim/game/<int:game_pk>/setup', methods=['GET'])
def get_sim_game_setup(game_pk: int):
    """The lineups, rosters and (for a game in progress) mid-game state a simulation would use.

    Returned before anything is simulated so the client can show - and let the user edit - the
    lineup it is about to commit to. `from_beginning=1` opts a live game out of the takeover and
    builds the same first-pitch setup as a preview game.
    """
    try:
        try:
            showdown_set = Set(str(request.args.get('set') or '2000'))
        except ValueError:
            return jsonify({'error': f"unknown set '{request.args.get('set')}'"}), 400

        from_beginning = str(request.args.get('from_beginning') or '').lower() in ('1', 'true')
        return jsonify(_game_setup(game_pk, showdown_set, from_beginning=from_beginning)), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


def _apply_lineup_overrides(setup: MLBGameSetup, payload: dict) -> None:
    """Replace a side's lineup and starter with the client's edits.

    Only ids are trusted from the client: the batting order and field position come from the
    request, but every player must already be in the setup's own pool, so a request can rearrange
    a game's participants and never invent one.
    """

    for side in ('away', 'home'):
        override = payload.get(side)
        if not isinstance(override, dict):
            continue
        team: MLBGameTeamSetup = getattr(setup, side)
        known = {option.player_id: option for option in team.position_players}

        lineup = override.get('lineup')
        if isinstance(lineup, list) and lineup:
            slots = []
            for order, entry in enumerate(lineup[:9], start=1):
                player_id = str(entry.get('player_id') if isinstance(entry, dict) else entry)
                option = known.get(player_id)
                if option is None:
                    raise ValueError(f"'{player_id}' is not available to {team.identity.abbreviation}.")
                position = (entry.get('position') if isinstance(entry, dict) else None) or option.position
                slots.append(MLBGameLineupSlot(
                    batting_order=order, player_id=player_id, name=option.name, position=position,
                ))
            if len(slots) != 9:
                raise ValueError(f"{team.identity.abbreviation} needs 9 batters, got {len(slots)}.")
            team.lineup = slots

        starter_id = override.get('starting_pitcher_id')
        if starter_id:
            starter_id = str(starter_id)
            if starter_id not in {option.player_id for option in team.bullpen}:
                raise ValueError(f"'{starter_id}' is not a pitcher available to {team.identity.abbreviation}.")
            team.starting_pitcher_id = starter_id

        manager = _parse_manager_preference(override.get('manager'))
        if manager is not None:
            team.manager = manager


@sim_bp.route('/sim/game/<int:game_pk>', methods=['POST'])
@require_auth
def start_game_sim(game_pk: int):
    """Simulate one real MLB game and store the result.

    Synchronous, unlike a season sim: a single game is a few hundred plate appearances and runs in
    milliseconds. The `_sim_slots` semaphore is still held for the duration so a burst of these
    can't starve the season worker or the request path.
    """
    try:
        payload = request.get_json(silent=True) or {}

        try:
            showdown_set = Set(str(payload.get('set') or '2000'))
        except ValueError:
            return jsonify({'error': f"unknown set '{payload.get('set')}'"}), 400

        seed = payload.get('seed')
        if seed is not None:
            try:
                seed = int(seed)
            except (TypeError, ValueError):
                return jsonify({'error': 'seed must be an integer'}), 400

        try:
            rules = GameRules.from_request(payload.get('rules'), GameKind.SIMULATED)
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400

        if not _sim_slots.acquire(blocking=False):
            return jsonify({'error': 'The simulator is busy right now. Try again in a minute.'}), 429

        from_beginning = bool(payload.get('from_beginning'))

        try:
            simulator = MLBGameSimulator(game_pk=game_pk, showdown_set=showdown_set)
            setup = simulator.build_setup(from_beginning=from_beginning)
            if setup.is_final:
                return jsonify({'error': 'This game is already over - there is nothing left to simulate.'}), 400

            try:
                _apply_lineup_overrides(setup, payload)
            except ValueError as exc:
                return jsonify({'error': str(exc)}), 400

            result = simulator.simulate(setup, seed=seed, rules=rules)
        finally:
            _sim_slots.release()

        result_payload = result.model_dump(mode='json')
        with PostgresDB() as db:
            sim_id = db.record_sim_game(user_id=g.user_id, result=result_payload)

        return jsonify({'sim_id': sim_id, 'result': result_payload}), 201

    except GameStuckError as exc:
        # THE GAME COULD NOT FINISH. NOTHING IS STORED IN `sim_game` (THAT TABLE ONLY HOLDS
        # COMPLETED GAMES) - THE STRUCTURED STATE IS LOGGED AND THE MESSAGE IS RETURNED SO THE
        # CLIENT CAN SHOW WHY.
        traceback.print_exc()
        print(f"stuck game sim (game_pk={game_pk}) context: {json.dumps(exc.context, default=str)}")
        return jsonify({'error': str(exc), 'context': exc.context}), 422

    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/game/result/<sim_id>', methods=['GET'])
def get_sim_game(sim_id: str):
    """A stored simulated game. The durable, shareable identifier for one."""
    try:
        user_id = optional_user_id()
        with PostgresDB() as db:
            game = db.fetch_sim_game(sim_id, user_id)
        if game is None:
            return jsonify({'error': 'simulated game not found'}), 404
        return jsonify(game), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/game/<int:game_pk>/history', methods=['GET'])
def get_sim_game_history(game_pk: int):
    """Every stored simulation of one real game, newest first."""
    try:
        user_id = optional_user_id()
        limit = min(request.args.get('limit', default=10, type=int), 50)
        with PostgresDB() as db:
            games = db.fetch_sim_games_for_game(game_pk, user_id=user_id, limit=limit)
        return jsonify({'games': games}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/game/<int:game_pk>/count', methods=['GET'])
def get_sim_game_count(game_pk: int):
    """How many stored simulations one real game has - the badge on the "Past Sims" button."""
    try:
        with PostgresDB() as db:
            count = db.count_sim_games_for_game(game_pk)
        return jsonify({'count': count}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


# GAMES A USER MAY PLAY IN AN HOUR. SKIPS `_sim_slots` ON PURPOSE: A SEASON SIM HOLDS THAT PERMIT FOR
# ITS WHOLE RUN, AND A GAME LASTS MILLISECONDS, SO THIS LIMIT IS THE ONE THAT MATTERS HERE.
_FACEOFF_GAMES_PER_HOUR = int(os.environ.get('FACEOFF_GAMES_PER_HOUR', 60))
_FACEOFF_OPPONENT_SOURCES = ('user', 'official')


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except ValueError:
        return False


def _faceoff_team_row(db: PostgresDB, team_id, user_id: str) -> dict:
    """A team this user may use in a Faceoff: their own, or one that's public. Raises
    `_RequestError` otherwise, and for a roster the sim can't field."""
    unavailable = _RequestError("That team isn't available.", 404)
    if not _is_uuid(team_id):
        raise unavailable
    row = db.get_team(str(team_id), user_id)
    is_own = row is not None and row.get('user_id') == user_id
    if row is None or row.get('source') not in _FACEOFF_OPPONENT_SOURCES or (row.get('is_archived') and not is_own):
        raise unavailable
    roster_error = _roster_error(BuilderTeam.from_db_row(row))
    if roster_error:
        raise _RequestError(f"{row['name']}: {roster_error}", 422)
    return row


def _start_live_faceoff(team_id: str, opponent_team_id: str, payload: dict, is_own_matchup: bool, rules: GameRules):
    """A Faceoff played by hand: a live game in the 'faceoff' context, the user's team away and the
    challenged team home, as in an instant Faceoff. The user plays the challenged team too when it's
    theirs; a public opponent is played by the sim, with its saved starter and a neutral manager."""
    # LOCAL: `live_games` IMPORTS THIS MODULE'S HELPERS.
    from .live_games import LiveClubResolver, TeamRef, open_live_game
    from ..core.simulation.live_game import LiveMatchSettings

    with PostgresDB() as db:
        resolver = LiveClubResolver(db, g.user_id)
        away_ref, away = resolver.seat(TeamRef(kind='saved', team_id=team_id), payload.get('starter_card_id'), payload.get('manager'))
        home_ref, home = resolver.seat(
            TeamRef(kind='saved', team_id=opponent_team_id),
            payload.get('opponent_starter_card_id') if is_own_matchup else None,
            payload.get('opponent_manager') if is_own_matchup else None,
        )
        seats = {
            'away': {'controller': 'human', 'user_id': g.user_id, 'team_ref': away_ref.model_dump(mode='json')},
            'home': {
                'controller': 'human' if is_own_matchup else 'sim',
                'user_id': g.user_id if is_own_matchup else None,
                'team_ref': home_ref.model_dump(mode='json'),
            },
        }
        settings = LiveMatchSettings(rules=rules).model_dump(mode='json')
        live_game_id = open_live_game(db, g.user_id, seats, {'away': away, 'home': home}, settings=settings, context_kind='faceoff')
    return jsonify({'live_game_id': live_game_id}), 201


@sim_bp.route('/sim/faceoff', methods=['POST'])
@require_auth
@require_feature(Feature.FACEOFFS)
def start_faceoff():
    """Play the user's team against another and store the result.

    Synchronous, like `start_game_sim`: the games run in milliseconds. `best_of` is part of the
    contract already, so a series adds a value here rather than a new shape. With `play_live`, the
    game is instead played by hand as a live game (see `_start_live_faceoff`), and the response
    carries its `live_game_id`; the Faceoff is stored when its final out lands.
    """
    try:
        payload = request.get_json(silent=True) or {}
        if payload.get('play_live') and (refusal := feature_refusal(Feature.LIVE_GAMES)):
            return refusal
        team_id, opponent_team_id = payload.get('team_id'), payload.get('opponent_team_id')
        if not team_id or not opponent_team_id:
            return jsonify({'error': 'team_id and opponent_team_id are required'}), 400
        if str(team_id) == str(opponent_team_id):
            return jsonify({'error': 'Pick a different team to face.'}), 400

        best_of = payload.get('best_of', 1)
        if best_of not in SUPPORTED_BEST_OF:
            return jsonify({'error': f"best_of must be one of {list(SUPPORTED_BEST_OF)}"}), 400

        try:
            manager = _parse_manager_preference(payload.get('manager'))
            opponent_manager = _parse_manager_preference(payload.get('opponent_manager'))
            rules = GameRules.from_request(payload.get('rules'), GameKind.TABLETOP if payload.get('play_live') else GameKind.SIMULATED)
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400

        with PostgresDB() as db:
            if db.count_recent_faceoff_games(g.user_id) >= _FACEOFF_GAMES_PER_HOUR:
                return jsonify({'error': "You've played a lot of Faceoffs this hour. Try again soon."}), 429
            team_row = _faceoff_team_row(db, team_id, g.user_id)
            opponent_row = _faceoff_team_row(db, opponent_team_id, g.user_id)

        if team_row.get('user_id') != g.user_id:
            return jsonify({'error': 'You can only start a Faceoff with your own team.'}), 403

        # BOTH SIDES ARE THIS USER'S TO MANAGE ONLY WHEN THEY OWN BOTH. A PUBLIC OPPONENT ISN'T HERE
        # TO CHOOSE, SO IT PLAYS ITS SAVED ROSTER: ITS FIRST STARTER AND A NEUTRAL MANAGER.
        is_own_matchup = opponent_row.get('user_id') == g.user_id
        if payload.get('play_live'):
            return _start_live_faceoff(team_id, opponent_team_id, payload, is_own_matchup, rules)
        result = TeamMatchupSimulator(
            challenger=FaceoffEntrant.from_team_row(team_row, starter_card_id=payload.get('starter_card_id'), manager=manager),
            opponent=FaceoffEntrant.from_team_row(
                opponent_row,
                starter_card_id=payload.get('opponent_starter_card_id') if is_own_matchup else None,
                manager=opponent_manager if is_own_matchup else None,
            ),
            seed=random.randrange(2 ** 31),
            best_of=best_of,
            rules=rules,
        ).simulate()

        result_payload = result.model_dump(mode='json')
        with PostgresDB() as db:
            faceoff_id = db.record_sim_faceoff(user_id=g.user_id, result=result_payload, is_own_matchup=is_own_matchup)
        return jsonify({'faceoff_id': faceoff_id}), 201

    except _RequestError as exc:
        return jsonify({'error': str(exc)}), exc.status
    except MatchupError as exc:
        return jsonify({'error': str(exc)}), 400
    except GameStuckError as exc:
        traceback.print_exc()
        print(f"stuck faceoff context: {json.dumps(exc.context, default=str)}")
        return jsonify({'error': str(exc), 'context': exc.context}), 422
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/faceoff/<faceoff_id>', methods=['GET'])
@require_feature(Feature.FACEOFFS)
def get_faceoff(faceoff_id: str):
    """A stored Faceoff, for its shareable replay page."""
    try:
        faceoff = None
        if _is_uuid(faceoff_id):
            with PostgresDB() as db:
                faceoff = db.fetch_sim_faceoff(faceoff_id, optional_user_id())
        if faceoff is None:
            return jsonify({'error': 'Faceoff not found'}), 404
        return jsonify(faceoff), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/faceoff/<faceoff_id>/cards', methods=['GET'])
@require_feature(Feature.FACEOFFS)
def get_faceoff_cards(faceoff_id: str):
    """Every card in a Faceoff, keyed by card id. Resolved from the stored rosters so a viewer gets
    all card sources, including custom cards they couldn't fetch for themselves."""
    try:
        cards = {}
        with PostgresDB() as db:
            faceoff = db.fetch_sim_faceoff(faceoff_id, optional_user_id()) if _is_uuid(faceoff_id) else None
            if faceoff is None:
                return jsonify({'error': 'Faceoff not found'}), 404
            for side in ('challenger', 'opponent'):
                cards.update(db.fetch_cards_for_roster_slots(slots=faceoff['teams'][side]['roster']))
        return jsonify({'cards': {card_id: card.as_json() for card_id, card in cards.items()}}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/faceoffs/mine', methods=['GET'])
@require_auth
@require_feature(Feature.FACEOFFS)
def get_my_faceoffs():
    """The signed-in user's Faceoffs, newest first."""
    try:
        limit = min(request.args.get('limit', default=20, type=int), 50)
        with PostgresDB() as db:
            faceoffs = db.fetch_sim_faceoffs_for_user(g.user_id, limit=limit)
        return jsonify({'faceoffs': faceoffs}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/teams/<team_id>/faceoffs', methods=['GET'])
@require_feature(Feature.FACEOFFS)
def get_team_faceoffs(team_id: str):
    """A team's Faceoffs against other users' teams, newest first."""
    try:
        if not _is_uuid(team_id):
            return jsonify({'faceoffs': []}), 200
        limit = min(request.args.get('limit', default=20, type=int), 50)
        with PostgresDB() as db:
            faceoffs = db.fetch_sim_faceoffs_for_team(team_id, viewer=optional_user_id(), limit=limit)
        return jsonify({'faceoffs': faceoffs}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/jobs/<job_id>', methods=['GET'])
@require_auth
def get_sim_job(job_id: str):
    """Poll a job's progress. Never carries the result - once it succeeds, fetch it from
    `/sim/season/<job_id>`, which is where it permanently lives."""
    try:
        with PostgresDB() as db:
            job = db.get_sim_job(job_id, g.user_id)
        if job is None:
            return jsonify({'error': 'job not found'}), 404
        return jsonify(job), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/jobs/active', methods=['GET'])
@require_auth
def get_active_sim_job():
    """The signed-in user's own in-flight job, if any - lets the client check without having to
    attempt a start first. At most one can ever exist; see `start_season_sim`'s 429."""
    try:
        with PostgresDB() as db:
            job = db.get_active_sim_job(g.user_id)
        return jsonify({'job': job}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/jobs/<job_id>/cancel', methods=['POST'])
@require_auth
def cancel_sim_job(job_id: str):
    """Cancel the signed-in user's own queued/running job.

    Flips the row to a terminal state immediately; the worker thread notices on its next
    progress write (see `_run_sim_job.write_progress`) and stops simulating, which also frees
    its `_sim_slots` permit.
    """
    try:
        with PostgresDB() as db:
            cancelled = db.cancel_sim_job(job_id, g.user_id)
        if not cancelled:
            return jsonify({'error': 'job not found'}), 404
        return jsonify({'status': 'cancelled'}), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500


@sim_bp.route('/sim/season/<job_id>', methods=['GET'])
def get_sim_season(job_id: str):
    """A played season's full result, keyed by the job that produced it.

    This is the durable identifier - unlike the job row, which expires, the season record (and
    this URL) stay valid indefinitely, which is what lets the leaderboard and history link
    directly to a result. Visibility mirrors the leaderboard: public team, or the viewer's own.
    """
    try:
        user_id = optional_user_id()
        with PostgresDB() as db:
            season = db.fetch_sim_season(job_id, user_id)
        if season is None:
            return jsonify({'error': 'season not found'}), 404
        return jsonify(season), 200
    except Exception as exc:
        traceback.print_exc()
        return jsonify({'error': str(exc)}), 500
