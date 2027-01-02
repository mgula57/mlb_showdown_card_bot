import json
import os
import threading
import uuid
import re
from contextlib import contextmanager
from urllib.parse import quote
from pprint import pprint
import psycopg2
import traceback
from contextlib import contextmanager
from unidecode import unidecode
from psycopg2.extras import RealDictCursor, execute_values
from psycopg2 import extensions, extras, pool as psycopg2_pool
from psycopg2.extensions import AsIs
from psycopg2 import sql

# ----------------------------------------------------------------
# MARK: - CONNECTION POOLS
# Module-level pools persist across requests within a gunicorn worker,
# eliminating per-request TCP + SSL handshake overhead.
# ----------------------------------------------------------------
_pools: dict[str, psycopg2_pool.ThreadedConnectionPool] = {}

# Pools are NOT fork-safe: a psycopg2 connection is a socket, and two processes writing to the
# same one interleave on the wire and corrupt the protocol stream. `gunicorn --preload` imports
# the app - and `app.py` warms these pools - in the master process *before* it forks, so every
# worker would otherwise inherit and share the parent's connections. Stamping the owning pid and
# rebuilding on mismatch makes an inherited pool a no-op in each child.
_pools_pid: int | None = None
# Safe to inherit across the fork: a child that woke up holding a lock its parent never released
# would deadlock, but the master only touches pools single-threaded at import (and under
# `--preload` skips even that - see app.py), so it is never held at fork time.
_pools_lock = threading.Lock()


def _discard_pools_after_fork() -> None:
    """Drop (never close) pools inherited from a parent process.

    Closing would send a termination packet down a socket the parent still owns, breaking *its*
    connection too - so the inherited objects are simply abandoned. The handful of leaked fds
    (minconn=1 per pool) live until the worker exits, which is the standard trade here.
    """
    global _pools_pid
    pid = os.getpid()
    if _pools_pid == pid:
        return
    _pools.clear()
    _pools_pid = pid

# Set once per process after the `internal.sim_job` forensic columns (last_status, dyno) have
# been ensured, so `reap_stale_sim_jobs` - which runs on every job poll - doesn't take an
# ACCESS EXCLUSIVE lock with a no-op ALTER every time. `build_sim_job_table` is a manual CLI
# step, so like every other post-original sim_job column these are added defensively at a call site.
_sim_job_forensic_columns_ready = False

def _get_pool(env_var_name: str) -> 'psycopg2_pool.ThreadedConnectionPool | None':
    # LOCKED BECAUSE A WORKER NOW RUNS SEVERAL REQUEST THREADS ALONGSIDE ITS SIM THREADS: WITHOUT
    # IT, TWO THREADS COULD BOTH MISS ON THE SAME KEY AND BUILD A POOL, LEAVING THE LOSER'S
    # CONNECTIONS ORPHANED AND OPEN AGAINST A DATABASE WITH A HARD CONNECTION LIMIT.
    with _pools_lock:
        _discard_pools_after_fork()
        if env_var_name not in _pools:
            url = os.getenv(env_var_name)
            if not url:
                return None
            try:
                _pools[env_var_name] = psycopg2_pool.ThreadedConnectionPool(
                    1, 20, url,
                    sslmode='require',
                    keepalives=1,
                    keepalives_idle=30,
                    keepalives_interval=10,
                    keepalives_count=5,
                )
                extensions.register_adapter(dict, extras.Json)
            except Exception as e:
                print(f"Error creating connection pool for {env_var_name}: {e}")
                return None
        return _pools.get(env_var_name)
from datetime import date, datetime, timedelta, timezone
from pydantic import BaseModel, Field
from typing import TYPE_CHECKING, Optional, Any, Callable, Dict, Iterator, List
from enum import Enum

# MODELS
from .classes import WbcShowdownCardRecord, FangraphsLeaderboardRecord, ShowdownBotCardCompact

# INTERNAL
from ..card.two_way_card_id import TwoWayCardId
from ..card.showdown_player_card import ShowdownPlayerCard, Team, PlayerType, Era, Edition, Expansion, SpecialEdition, Set, StatsPeriod, StatsPeriodType, __version__, Position, WBCTeam, StatHighlightsType
from ..card.stats.normalized_player_stats import Datasource
from ..card.stats.award_voting import AwardVotingResult
from ..card.command_out_selections import StoredCardSelectionRecord
from ..card.variable_speed import VariableSpeedVariant
from ..card.utils.shared_functions import convert_year_string_to_list
from ..shared.google_drive import fetch_image_metadata
from ..card.images import ImageMatchType, AutoImageFile
from ..card.fictional import is_fictional_id
from ..utils.client_context import ClientContext, EMPTY_CLIENT_CONTEXT
from ..mlb_stats_api import Player, Roster, RosterTypeEnum, SportEnum, Standings, Schedule

if TYPE_CHECKING:
    from ..league.card_pool import CardPoolPart, LeagueCardPool


# ----------------------------------------------------------------
# MARK: - DATA MODELS
# ----------------------------------------------------------------

class PlayerArchive(BaseModel):
    id: str
    year: int
    bref_id: Optional[str] = None
    mlb_id: Optional[int] = None
    historical_date: Optional[str]
    name: str
    player_type: str
    player_type_override: Optional[str]
    is_two_way: bool = False
    primary_positions: list[str]
    secondary_positions: list[str]
    g: int
    gs: int
    pa: Optional[int]
    ip: Optional[float]
    war: Optional[float] = None
    lg_id: Optional[str] = None
    team_id: str
    team_id_list: list[str]
    team_games_played_dict: dict
    team_override: Optional[str]
    created_date: Optional[datetime] = None
    modified_date: Optional[datetime] = None
    stats: dict
    stats_modified_date: Optional[datetime] = None

    @property
    def chronological_team_games_played_dict(self) -> dict[str, int]:
        """team_games_played_dict ordered by when the player joined each team.
        JSONB storage sorts keys alphabetically, but team_id_list (an array) keeps the chronological order."""
        ordered = {team_id: self.team_games_played_dict[team_id] for team_id in (self.team_id_list or []) if team_id in self.team_games_played_dict}
        return ordered | self.team_games_played_dict

    @property
    def player_subtype(self) -> str:
        if self.player_type == 'HITTER':
            return 'POSITION_PLAYER'

        games_started_vs_total = round(self.gs / self.g, 4) if self.g > 0 else 0
        if games_started_vs_total >= 0.5:
            return 'STARTING_PITCHER'
        else:
            return 'RELIEF_PITCHER'


class ArchivePlayingTime(BaseModel):
    """Playing-time-only projection of a `player_season_stats` row.

    The full row carries a `stats` JSONB blob an order of magnitude larger than these columns.
    Callers that only need to decide *whether* a player clears a PA/IP floor fetch this first
    and pull full rows for the survivors.
    """
    id: str
    player_type: str
    pa: Optional[int] = None
    ip: Optional[float] = None

    def meets_playing_time(self, min_pa: int, min_ip: int) -> bool:
        if self.player_type.upper() == 'PITCHER':
            return (self.ip or 0) >= min_ip
        return (self.pa or 0) >= min_pa


# `card_data` keys that only the card-detail UI renders. They are ~70% of the stored JSON
# (`command_out_accuracy_breakdowns` alone is ~60%), all default-valued on `ShowdownPlayerCard`,
# and never read outside that UI - so bulk loads can strip them server-side.
CARD_DATA_DIAGNOSTIC_KEYS = [
    'command_out_accuracy_breakdowns',
    'command_out_accuracies',
    'points_breakdown',
    'real_vs_projected_stats',
]

# card_bot columns that differ under variable speed (2000/2001 hitters), mapped to the column holding
# the variable speed value. Those columns are NULL when the card has no variant (see `VariableSpeedVariant`).
class CardBotPlayingTime:
    """Per-role playing-time baselines card_bot measures volume against: 250 PA for hitters, 75 IP for starters,
    30 IP for relievers. They set the small sample cutoff, and a two-way card's primary side is the side with
    more volume relative to its role's baseline (ex: Babe Ruth 1918, 382 PA = 1.5x vs 166 IP = 2.2x, is a pitcher).

    The SQL helpers take column/expression strings: `positions` a text[] of the side's card positions, `ip`/`pa` numeric.
    """

    HITTER_PA = 250.0
    STARTER_IP = 75.0
    RELIEVER_IP = 30.0

    @staticmethod
    def jsonb_positions(card_data: str) -> str:
        """A card_data JSON's `positions_list` as a text[] for the helpers below."""
        return f"ARRAY(SELECT jsonb_array_elements_text({card_data}->'positions_list'))"

    @classmethod
    def _by_role(cls, positions: str, starter: str, reliever: str, hitter: str) -> str:
        return f"""case
                    when {positions} && ARRAY['STARTER'] then {starter}
                    when {positions} && ARRAY['RELIEVER', 'CLOSER'] then {reliever}
                    else {hitter}
                end"""

    @classmethod
    def small_sample_sql(cls, positions: str, ip: str, pa: str) -> str:
        """True when the side played under its baseline, scaled by `season_calc.season_progress` for in-progress seasons."""
        return cls._by_role(
            positions,
            starter=f"{ip} < round({cls.STARTER_IP} * season_calc.season_progress)",
            reliever=f"{ip} < round({cls.RELIEVER_IP} * season_calc.season_progress)",
            hitter=f"{pa} < round({cls.HITTER_PA} * season_calc.season_progress)",
        )

    @classmethod
    def volume_ratio_sql(cls, positions: str, ip: str, pa: str) -> str:
        """The side's volume as a multiple of its baseline (0 when unknown)."""
        return "coalesce(" + cls._by_role(
            positions,
            starter=f"{ip} / {cls.STARTER_IP}",
            reliever=f"{ip} / {cls.RELIEVER_IP}",
            hitter=f"{pa} / {cls.HITTER_PA}",
        ) + ", 0)"

    @classmethod
    def primary_side_sql(cls, hitting_ratio: str, pitching_ratio: str) -> str:
        """'HITTER' or 'PITCHER', whichever side has more volume for its role (ties go to the hitting side)."""
        return f"(case when {hitting_ratio} >= {pitching_ratio} then 'HITTER' else 'PITCHER' end)"


VARIABLE_SPEED_COLUMNS = {
    'points': 'points_vs',
    'points_change_yoy': 'points_change_yoy_vs',
    'speed': 'speed_vs',
    'speed_letter': 'speed_letter_vs',
    'speed_full': 'speed_full_vs',
    'speed_or_ip': 'speed_or_ip_vs',
    'rank_points': 'rank_points_vs',
}

# Card-list sources whose rows carry the VARIABLE_SPEED_COLUMNS (release cards are card_bot row snapshots)
VARIABLE_SPEED_SOURCES = ('bot', 'release')


class ExploreDataRecord(BaseModel):
    """Pydantic model for records from the card_bot materialized view"""
    
    # Base identifiers
    id: str
    card_id: Optional[str] = Field(None, description="The showdown card's own identifier (distinct from `id`, the archive row identity) — matches CardDatabaseRecord.card_id on the frontend")
    year: int
    bref_id: Optional[str] = None
    mlb_id: Optional[int] = None
    name: str
    
    # Player type information
    player_type: str
    player_type_override: Optional[str] = None
    is_two_way: bool = False # STATS ARCHIVE TAG FOR A KNOWN TWO-WAY PLAYER (NOT A TWO-WAY CARD)
    # TWO-WAY CARD (BOTH ROLES ON ONE CARD): ONE ROW PER SIDE, SHARING card_id. THE ROW'S COLUMNS DESCRIBE
    # `two_way_side` ('HITTER'/'PITCHER'), `points` IS THE TOTAL, AND `two_way` SUMMARIZES THE OTHER SIDE
    # (points, command, outs, is_pitcher, ip, speed, hand, chart_ranges, ...)
    is_two_way_card: bool = False
    two_way_side: Optional[str] = None
    two_way: Optional[dict[str, Any]] = None

    # Position information
    primary_positions: List[str]
    secondary_positions: List[str]
    positions_list: List[Position]
    
    # Basic stats
    g: int = Field(description="Games played")
    gs: int = Field(description="Games started")
    pa: Optional[int] = Field(None, description="Plate appearances")
    real_ip: Optional[float] = Field(None, description="Innings pitched")
    
    # League and team information
    lg_id: Optional[str] = Field(None, description="League ID")
    team_id: str = Field(description="Team ID")
    team_id_list: List[str] = Field(description="List of teams if multi-team player")
    team_games_played_dict: Dict[str, Any] = Field(description="Games played by team")
    team_override: Optional[str] = None
    
    # Card data
    card_data: Optional[ShowdownPlayerCard] = Field(None, description="Raw card data as stored") # ONLY FOR WOTC/WBC
    showdown_set: str = Field(description="Showdown set (e.g., '2001', 'CLASSIC')")
    showdown_bot_version: Optional[str] = Field(None, description="Version of showdown bot used")
    
    # Parsed card attributes
    points: Optional[int] = Field(None, description="Card point value")
    nationality: Optional[str] = None
    organization: Optional[str] = Field(None, description="MLB, NGL, etc.")
    league: Optional[str] = Field(None, description="AL, NL, etc.")
    team: Optional[str] = Field(None, description="Team from team hierarchy")
    
    # Metadata
    positions_and_defense: Optional[Dict[Position, int]] = Field(None, description="Position and defense ratings")
    positions_and_defense_string: Optional[str] = Field(None, description="Formatted positions string")
    ip: Optional[int] = Field(None, description="Innings pitched (card value)")
    speed: Optional[int] = Field(None, description="Speed rating")
    hand: Optional[str] = Field(None, description="Handedness (L/R/S)")
    speed_letter: Optional[str] = Field(None, description="Speed letter grade")
    speed_full: Optional[str] = Field(None, description="Full speed designation (e.g., 'A(19)')")
    speed_or_ip: Optional[int] = Field(None, description="Speed for hitters, IP for pitchers")
    icons_list: List[str] = Field(default_factory=list, description="List of card icons")

    # REAL STATS
    real_bwar: Optional[float] = Field(None, description="Real bWAR")
    real_onbase_plus_slugging: Optional[float] = Field(None, description="Real on-base plus slugging (OPS)")
    real_earned_run_avg: Optional[float] = Field(None, description="Real earned run average (ERA)")
    real_sv: Optional[int] = Field(None, description="Real saves")
    
    # Awards and stats
    awards_list: List[str] = Field(default_factory=list, description="List of awards/achievements")
    
    # Chart information
    command: Optional[int] = Field(None, description="Command rating")
    outs: Optional[int] = Field(None, description="Number of outs on chart")
    is_chart_outlier: Optional[bool] = Field(None, description="Whether chart has command/outs anomaly")
    
    # Image information
    image_match_type: ImageMatchType = Field(ImageMatchType.NO_MATCH, description="Type of image match")
    image_ids: Optional[Dict[str, str]] = Field(None, description="Available image IDs (BG/CUT)")

    # Editions and Sets Info
    edition: Optional[Edition] = Field(None, description="Card edition (e.g., 'WBC', 'CC')")
    expansion: Optional[Expansion] = Field(None, description="Special edition (e.g., 'BS', 'TD')")
    
    # IN SEASON
    points_change: Optional[int] = None
    points_change_yoy: Optional[int] = Field(None, description="Points change vs. the prior year's card")

    # SOURCE
    source: Optional[str] = Field(None, description="Source of the data (e.g., 'BOT', 'WOTC', 'WBC')")

    # STATUS
    status: Optional[str] = Field(None, description="'live' if the season is in progress, 'final' otherwise")

    # Metadata
    updated_at: datetime = Field(description="When record was last updated")
        
    @property
    def player_subtype(self) -> str:
        """Derive player subtype based on games started ratio"""
        if self.player_type == 'HITTER':
            return 'POSITION_PLAYER'
        
        games_started_vs_total = round(self.gs / self.g, 4) if self.g > 0 else 0
        if games_started_vs_total >= 0.5:
            return 'STARTING_PITCHER'
        else:
            return 'RELIEF_PITCHER'
    
    @property
    def bref_id_w_type_override(self) -> str:
        """Get bref ID with type override if applicable"""
        if self.player_type_override:
            return f"{self.bref_id}-{self.player_type_override}"
        return self.bref_id

    @property
    def primary_position(self) -> Optional[Position]:
        """Get primary position if available"""
        if self.positions_and_defense and len(self.positions_and_defense) > 0:
            return list(self.positions_and_defense.keys())[0]
        return None

    @property
    def is_multi_team(self) -> bool:
        """Whether player played for multiple teams"""
        return len(self.team_id_list) > 1
    
    @property
    def has_awards(self) -> bool:
        """Whether player has any awards"""
        return len(self.awards_list) > 0
    
    @property
    def has_image_match(self) -> bool:
        """Whether player has any image match"""
        return self.image_match_type != ImageMatchType.NO_MATCH
    
    @property
    def chart_efficiency(self) -> Optional[float]:
        """Calculate chart efficiency (command per out)"""
        if self.command is not None and self.outs is not None and self.outs > 0:
            return round(self.command / self.outs, 2)
        return None
    
    @property
    def war(self) -> Optional[float]:
        """Get WAR from card data stats"""
        return self.real_bwar
    
    def get_position_defense_rating(self, position: str) -> Optional[int]:
        """Get defense rating for a specific position"""
        if not self.positions_and_defense or position not in self.positions_and_defense:
            return None
        
        try:
            return int(self.positions_and_defense[position])
        except (ValueError, TypeError):
            return None
    
    def has_icon(self, icon: str) -> bool:
        """Check if player has a specific icon"""
        return icon in self.icons_list
    
    def has_award(self, award: str) -> bool:
        """Check if player has a specific award"""
        return award in self.awards_list
    
    def has_award_prefix(self, award_prefix: str) -> bool:
        """Check if player has any award starting with prefix (e.g., 'MVP-' for any MVP ranking)"""
        return any(award.startswith(award_prefix) for award in self.awards_list)



def _is_uuid(value) -> bool:
    """True if `value` parses as a UUID. Used to validate free-form ids (e.g. a forked team's
    source id, which may be a synthetic non-persisted team) before they hit a UUID column."""
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, AttributeError, TypeError):
        return False


class _LeagueWriteRejected(Exception):
    """Raised inside a league write transaction to roll it back when a guard check fails."""


# ----------------------------------------------------------------
# MARK: - POSTGRES DB CLASS
# ----------------------------------------------------------------

class StaleEditionError(Exception):
    """A card save was based on an older version of the edition's cards (`cards_version`), e.g. it
    was edited in another tab or device since. Saving would overwrite that work, so it's refused."""


class PostgresDB:

# ------------------------------------------------------------------------
# INITS AND CONNECTION
# ------------------------------------------------------------------------

    def __init__(self, skip_connection:bool = False, is_archive:bool = False) -> None:
        self.connection = None
        self.env_var_name = 'DATABASE_URL_ARCHIVE' if is_archive else 'DATABASE_URL_LOGS'
        if not skip_connection:
            self.connect()
        
    def connect(self) -> None:
        """Borrow a connection from the module-level pool.
        Falls back to a direct connection if the pool is unavailable.
        """
        pool = _get_pool(self.env_var_name)
        if pool is not None:
            conn = None
            try:
                # Validate the connection is still alive (catches stale connections after dyno
                # sleep or the pooler dropping idle SSL connections). Several pooled connections
                # can be dead at once, so keep validating replacements instead of trusting the
                # second one.
                last_probe_error: Exception | None = None
                for _ in range(pool.maxconn + 1):
                    conn = pool.getconn()
                    try:
                        if conn.closed:
                            raise psycopg2.OperationalError("connection closed")
                        with conn.cursor() as probe:
                            probe.execute("SELECT 1")
                        break
                    except Exception as probe_error:
                        last_probe_error = probe_error
                        pool.putconn(conn, close=True)
                        conn = None
                if conn is None:
                    raise psycopg2.OperationalError(
                        f"no live pooled connection available (last probe error: {last_probe_error!r})"
                    )
                # Roll back any open transaction before setting autocommit
                # (psycopg2 starts a transaction implicitly; setting autocommit inside one raises ProgrammingError)
                if not conn.autocommit:
                    conn.rollback()
                    conn.autocommit = True
                self.connection = conn
                self._pool = pool
                return
            except Exception as e:
                print(f"Error getting connection from pool for {self.env_var_name}: {e}")
                traceback.print_exc()
                # Return the borrowed connection so the pool slot isn't lost before falling back
                if conn is not None:
                    try:
                        pool.putconn(conn, close=True)
                    except Exception:
                        pass
        
        # Fallback: direct connection
        DATABASE_URL = os.getenv(self.env_var_name)
        try:
            self.connection = psycopg2.connect(
                DATABASE_URL,
                sslmode='require',
                keepalives=1,
                keepalives_idle=30,
                keepalives_interval=10,
                keepalives_count=5,
            )
            self.connection.autocommit = True
            extensions.register_adapter(dict, extras.Json)
        except Exception as e:
            print(f"Error connecting to database: {e}")
            self.connection = None
        self._pool = None

    def close_connection(self) -> None:
        """Return the connection to the pool (or close if no pool)."""
        if self.connection:
            pool = getattr(self, '_pool', None)
            if pool is not None:
                pool.putconn(self.connection)
            else:
                self.connection.close()
            self.connection = None

    def __enter__(self) -> 'PostgresDB':
        return self

    @contextmanager
    def transaction(self):
        """A cursor whose statements commit together or not at all. Pooled connections run in
        autocommit, so this switches it off for the block (client side only - no session `SET`,
        which the transaction-mode pooler would leak to other clients) and back on after."""
        if not self.connection:
            raise RuntimeError("No database connection")
        self.connection.autocommit = False
        try:
            with self.connection.cursor() as cur:
                yield cur
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise
        finally:
            self.connection.autocommit = True

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close_connection()

    def __del__(self) -> None:
        """Safety net: return connection to pool if caller forgot to call close_connection()."""
        self.close_connection()

# ------------------------------------------------------------------------
# QUERIES
# ------------------------------------------------------------------------


    def execute_query(self, query:sql.SQL, filter_values:tuple=None) -> list[dict]:
        """Execute a query and transform data to list of dictionaries.
        Keys represent field names, values are the rows from the database.
        
        Args:
          query: psycopg2 SQL object
          filter_values: Tuple of value(s) to filter by
        
        Returns:
          List of column: row_value dictionaries. If no results or no connection, empty dict will be returned.
        """

        # RETURN EMPTY LIST IF NO CONNECTION
        if self.connection is None:
            return []
        
        db_cursor = self.connection.cursor(cursor_factory=RealDictCursor)

        # PRINT QUERY AND FILTER VALUES FOR DEBUGGING        
        try:
            db_cursor.execute(query, filter_values)
            # print(db_cursor.mogrify(query, filter_values).decode())
        except:
            print(db_cursor.mogrify(query, filter_values).decode())
            return []
        output = [dict(row) for row in db_cursor.fetchall()]

        return output

    def iter_query_batches(self, query: sql.SQL, filter_values: tuple = None, batch_size: int = 200) -> Iterator[list[dict]]:
        """`execute_query`, but rows are converted to Python (jsonb decoded) `batch_size` at a time,
        so a wide result never has every decoded row alive at once."""

        if self.connection is None:
            return

        with self.connection.cursor(cursor_factory=RealDictCursor) as db_cursor:
            try:
                db_cursor.execute(query, filter_values)
            except:
                print(db_cursor.mogrify(query, filter_values).decode())
                return
            while rows := db_cursor.fetchmany(batch_size):
                yield [dict(row) for row in rows]

    def fetch_player_stats_from_archive(self, year:str, bref_id:str, team_override:Team = None, type_override:PlayerType = None, historical_date:str = None, stats_period_type:StatsPeriodType = StatsPeriodType.REGULAR_SEASON) -> tuple[PlayerArchive, float]:
        """Query the player_season_stats table for a particular player's data from a single year
        
        Args:
          year: Year input by the user. Showdown archive does not support multi-year.
          bref_id: Unique ID for the player defined by bref.
          team_override: User override for filtering to a specific team. (ex: Max Scherzer (TEX))
          type_override: User override for specifing player type (ex: Shohei Ohtani (Pitcher)). Only a two-way
            player's pitching row carries it in its ID. Otherwise the override reads the unsuffixed row, and only
            if that row is the same type (a pitcher's row for a pitcher override, a hitter's for a hitter override).
          split: Split name (if applicable)

        Returns:
          Tuple:
            Dict of player's real stats
            Execution time
        """

        start_time = datetime.now()
        default_return_tuple = (None, 0)

        # SUPPORTS SINGLE YEAR ONLY
        # ONLY VALID INTEGER YEARS
        try:
            year_int = int(year)
        except Exception as e:
            year_int = None
        
        if year_int is None or self.connection is None or stats_period_type == StatsPeriodType.SPLIT:
            return default_return_tuple
        
        if team_override:
            team_override = f"({team_override.value})"
        # A TWO-WAY PLAYER'S PITCHING ROW IS SUFFIXED. ANY OTHER PITCHER'S ONLY ROW IS UNSUFFIXED, SO FALL BACK TO IT
        def archive_id(type_suffix: Optional[str]) -> str:
            id_components = [str(year), bref_id, team_override, type_suffix, historical_date]
            return "-".join([component for component in id_components if component is not None]).lower()
        pitcher_row_id = archive_id(f"({PlayerType.PITCHER.value})") if type_override == PlayerType.PITCHER else None
        candidate_ids = [row_id for row_id in [pitcher_row_id, archive_id(None)] if row_id]

        query = sql.SQL("SELECT * FROM {table} WHERE {column} IN %s ORDER BY modified_date DESC;") \
                    .format(
                        table=sql.Identifier("player_season_stats"),
                        column=sql.Identifier("id")
                    )
        query_results_list = self.execute_query(query=query, filter_values=(tuple(candidate_ids), ))
        query_results_list.sort(key=lambda row: candidate_ids.index(row['id']))
        
        if len(query_results_list) == 0:
            return default_return_tuple
        
        # IF EMPTY STATS, RETURN NONE INSTEAD
        first_result_dict = query_results_list[0]
        first_player_archive = PlayerArchive(**first_result_dict)
        if len(first_player_archive.stats) == 0:
            return default_return_tuple

        # THE UNSUFFIXED ROW IS THE PLAYER'S USUAL TYPE: DON'T HAND A PITCHER'S STATS TO A HITTER REQUEST, OR THE REVERSE
        if type_override and first_result_dict['id'] != pitcher_row_id:
            row_types = [first_player_archive.player_type, first_player_archive.stats.get('type') or PlayerType.HITTER.value]
            if any(str(row_type).upper() != type_override.name for row_type in row_types):
                return default_return_tuple
        
        end_time = datetime.now()
        load_time = round((end_time - start_time).total_seconds(),2)
        
        return (first_player_archive, load_time)

    def fetch_all_player_year_stats_from_archive(self, bref_id:str, type_override:PlayerType = None) -> list[PlayerArchive]:
        """Query the player_season_stats table for all player data for a given player
        
        Args:
            bref_id: Unique ID for the player defined by bref.
            type_override: User override for specifing player type (ex: Shohei Ohtani (Pitcher))

        Returns:
            List of stats archive data where each element is a year.
        """

        # RETURN EMPTY LIST IF NO CONNECTION
        if self.connection is None:
            return []
        
        query = sql.SQL("SELECT * FROM {table} WHERE {column} = %s ORDER BY year;") \
                    .format(
                        table=sql.Identifier("player_season_stats"),
                        column=sql.Identifier("bref_id")
                    )
        query_results_list = self.execute_query(query=query, filter_values=(bref_id, ))
        
        if len(query_results_list) == 0:
            return []
        
        return [PlayerArchive(**row) for row in query_results_list if (not type_override or (row.get('player_type', 'n/a') == type_override.value.upper()))]

    def fetch_all_stats_from_archive(self, year_list: list[int], filters:list[tuple] = [], limit: int = None, order_by: str = None, exclude_records_with_stats: bool = True, historical_date: datetime = None, modified_start_date:str=None, modified_end_date:str=None) -> list[PlayerArchive]:
        """
        Fetch stats archive data for a list of years.

        Args:
          year_list: List of years as integers. Convert to tuple before the query executes.
          limit: Maximum number of rows to fetch. If None, fetch all rows.
          exclude_records_with_stats: Optionally filter the list for only rows where the stats column is empty. True by default.
          historical_date: Optional additional filter for snapshot date
          modified_start_date: Optional filter for modified_date start. Would include only records modified after this date.
          modified_end_date: Optional filter for modified_date end. Would include only records modified before this date.

        Returns:
          List of stats archive data.
        """

        column_names_to_filter = ["year", "historical_date"]
        values_to_filter = [tuple(year_list), historical_date]
        where_clause_values_equals_str = "=" if len(year_list) == 0 else "IN"
        conditions = [sql.SQL(' IS ' if col == "historical_date" and historical_date is None else f" {where_clause_values_equals_str} ").join([sql.Identifier(col), sql.Placeholder()]) for col in column_names_to_filter]

        if modified_start_date:
            conditions.append(sql.SQL(' >= ').join([sql.Identifier("stats_modified_date"), sql.Placeholder()]))
            values_to_filter.append(modified_start_date)

        if modified_end_date:
            conditions.append(sql.SQL(' <= ').join([sql.Identifier("stats_modified_date"), sql.Placeholder()]))
            values_to_filter.append(modified_end_date)

        for filter_tuple in filters:
            if len(filter_tuple) != 2:
                continue
            column_name, value = filter_tuple
            if value is None:
                continue
                
            # Handle list values with IN operator, single values with = operator
            if isinstance(value, list):
                if len(value) > 0:  # Only add condition if list is not empty
                    conditions.append(sql.SQL(' IN ').join([sql.Identifier(column_name), sql.Placeholder()]))
                    values_to_filter.append(tuple(value))  # Convert list to tuple for psycopg2
            else:
                conditions.append(sql.SQL(' = ').join([sql.Identifier(column_name), sql.Placeholder()]))
                values_to_filter.append(value)
            
        where_clause = sql.SQL(' AND ').join(conditions)

        additional_conditions: list[sql.SQL] = []
        # ADD ORDER BY
        if order_by is not None:
            order_by_clause = sql.SQL('ORDER BY {} DESC').format(sql.SQL(order_by))
            additional_conditions.append(order_by_clause)

        # ADD LIMIT
        if limit is not None:
            limit_clause = sql.SQL('LIMIT %s')
            additional_conditions.append(limit_clause)
            values_to_filter.append(limit)
        
        if exclude_records_with_stats:
            query = sql.SQL("SELECT * FROM {table} WHERE jsonb_extract_path(stats, 'bref_id') IS NULL AND {where_clause} {order_by_filter}") \
                        .format(
                            table=sql.Identifier("player_season_stats"),
                            where_clause=where_clause,
                            order_by_filter=sql.SQL(' ').join(additional_conditions)
                        )
        else:
            query = sql.SQL("SELECT * FROM {table} WHERE {where_clause} {order_by_filter}") \
                        .format(
                            table=sql.Identifier("player_season_stats"),
                            where_clause=where_clause,
                            order_by_filter=sql.SQL(' ').join(additional_conditions)
                        )
        filters = tuple(values_to_filter)
        results = self.execute_query(query=query, filter_values=filters)

        return [PlayerArchive(**row) for row in results]
    
    def fetch_player_search_from_archive(self, players_stats_ids: list[str]) -> list[dict]:
        """Query the player_season_stats table for all player data for given a list of player_stats_ids ('{bref_id}-{year}')
        
        Args:
          players_stats_ids: List of concatinated strings for bref_id and year

        Returns:
          List of stats archive data.
        """

        conditions = [sql.SQL(' IN ').join([sql.Identifier('id'), sql.Placeholder()])]
        query = sql.SQL("SELECT * FROM {table} WHERE {where_clause}") \
                    .format(
                        table=sql.Identifier("player_season_stats"),
                        where_clause=sql.SQL(' AND ').join(conditions)
                    )
        filters = (tuple(players_stats_ids), )
        return self.execute_query(query=query, filter_values=filters)

    def fetch_player_season_clubs(self, year:int, player_id:Optional[str] = None, name:Optional[str] = None) -> Optional[list[dict]]:
        """The clubs a player appeared for in one season, in the order he played for them, from the stats archive.
        Feeds the Custom Card Builder's Team override, so it only reads the whole-season rows.

        Args:
          year: Season.
          player_id: Baseball Reference id ("scherma01") or MLB id ("453286"). Used over name when given.
          name: Player name as typed. Case, accents, periods and a "(Pitcher)" style suffix are ignored.

        Returns:
          List of {'team': club code, 'games': games played for it}, or None when the player isn't
          archived for the season or the name matches more than one player.
        """

        player_id = (player_id or '').strip()
        normalized_name = re.sub(r'\s*\((hitter|hitting|pitcher|pitching)\)', '', unidecode(name or ''), flags=re.IGNORECASE).lower().replace('.', '').strip()
        if player_id.isdigit():
            player_condition, player_value = sql.SQL("mlb_id = %s"), int(player_id)
        elif player_id:
            player_condition, player_value = sql.SQL("bref_id = %s"), player_id
        elif normalized_name:
            player_condition, player_value = sql.SQL("unaccent(replace(lower(name), '.', '')) = %s"), normalized_name
        else:
            return None

        query = sql.SQL("""
            SELECT bref_id, team_id_list, team_games_played_dict
            FROM player_season_stats
            WHERE year = %s AND historical_date IS NULL AND team_override IS NULL AND {player_condition}
        """).format(player_condition=player_condition)
        rows = self.execute_query(query=query, filter_values=(year, player_value))
        if not rows or len({row['bref_id'] for row in rows}) > 1:
            return None

        # A two-way season has a row per side: merge them, keeping the most games seen for each club
        club_games: dict[str, int] = {}
        for row in rows:
            games_by_club = row['team_games_played_dict'] or {}
            for club in row['team_id_list'] or games_by_club.keys():
                club_games[club] = max(club_games.get(club, 0), int(games_by_club.get(club) or 0))
        return [{'team': club, 'games': games} for club, games in club_games.items()] or None

    def fetch_random_player_stats_from_archive(self, year_input:str = None, era:str = None, edition:str = None) -> PlayerArchive:
        """Fetch a random player's stats from the database given certain parameters
        
        Args:
            year_input: Year(s) input by user. Will be used first over era if inputted by user.
            era: Era to filter by. Will be used if years is not inputted.
            edition: Edition to filter by. Each edition has a different filter applied:
                      - Cooperstown Collection: Only players in the Hall of Fame
                      - Super Season: Must either be an all star or meet bWAR requirement.
                      - All Star Game: Must be an all star.
                      - Rookie Season: Must be a rookie.

        Returns:
            PlayerArchive object with player stats.
        """

        # FILTER TO > 50 GAMES FOR HITTER, > 45 IP FOR PITCHER
        conditions:list[sql.SQL] = []
        values_to_filter:list = []

        year_list: list[int] = []
        if year_input:
            
            # CREATE RANGE FROM YEAR STRING
            year_list = convert_year_string_to_list(year_input) or []

        # YEAR LIST IS EMPTY, USE ERA TO SAMPLE YEARS
        if len(year_list) == 0 and era is not None:
            try:
                era_object = Era(era)
                year_list = era_object.year_range
            except:
                year_list = []
            
        if len(year_list) > 0:
            conditions.append(sql.SQL(" IN ").join([sql.Identifier("year"), sql.Placeholder()]))
            values_to_filter.append(tuple(year_list))
            
        where_clause = sql.SQL(' AND ').join(conditions) if len(conditions) > 0 else sql.SQL("TRUE")

        # DEFINE MINIMUMS
        hitter_games_minimum_statement =  sql.SQL(" and ").join([
            sql.SQL(" = ").join([sql.Identifier("player_type"), sql.Placeholder()]), # HITTER
            sql.SQL(" > ").join([sql.Identifier("g"), sql.Placeholder()]),           # AND GAMES > 50
        ])
        pitcher_ip_minimum_statement = sql.SQL(" and ").join([
            sql.SQL(" = ").join([sql.Identifier("player_type"), sql.Placeholder()]), # PITCHER
            sql.SQL(" > ").join([sql.Identifier("ip"), sql.Placeholder()]),           # AND IP > 45
        ])
        min_multiplier = 0.55 if 2020 in year_list else 1
        hitter_minimum_games = int(80 * min_multiplier)
        pitcher_minimum_ip = int(45 * min_multiplier)
        values_to_filter += ["HITTER", hitter_minimum_games, "PITCHER", pitcher_minimum_ip]

        # HANDLE SPECIAL CASES FOR EDITIONS
        match Edition(edition):
            case Edition.COOPERSTOWN_COLLECTION:
                # ONLY HALL OF FAME PLAYERS
                # HANDLED BY CHECKING FOR "is_hof" key = true inside of "stats" JSONB field
                edition_where_clause = sql.SQL("jsonb_extract_path(stats, 'is_hof')::BOOLEAN IS TRUE")
            case Edition.ALL_STAR_GAME:
                # MUST BE AN ALL STAR
                edition_where_clause = sql.SQL("jsonb_extract_path(stats, 'award_summary')::text like '%%AS%%'")
            case Edition.ROOKIE_SEASON:
                # MUST BE A ROOKIE
                edition_where_clause = sql.SQL("jsonb_extract_path(stats, 'is_rookie')::BOOLEAN IS TRUE")
            case Edition.SUPER_SEASON:
                # EITHER WAS AN ALL STAR OR MET bWAR REQUIREMENT
                bwar_min = int(5.0 * min_multiplier)
                edition_where_clause = sql.SQL(
                    "(case when length((stats->>'bWAR')) = 0 then 0.0 else (stats->>'bWAR')::float end) >= {} OR jsonb_extract_path(stats, 'award_summary')::text like '%%AS%%'"
                ).format(sql.Placeholder())
                values_to_filter.append(bwar_min)
            case _:
                edition_where_clause = sql.SQL("TRUE")
        
        query = sql.SQL("""
                        SELECT *
                        FROM {table} 
                        WHERE TRUE
                            AND ({where_clause})
                            AND ( ({hitter_games_minimum}) or ({pitcher_ip_minimum}) ) 
                            AND ({edition_where_clause}) 
                        ORDER BY RANDOM() LIMIT 1"""
                    ).format(
                        table=sql.Identifier("player_season_stats"),
                        where_clause=where_clause,
                        hitter_games_minimum=hitter_games_minimum_statement,
                        pitcher_ip_minimum=pitcher_ip_minimum_statement,
                        edition_where_clause=edition_where_clause
                    )
        
        filters = tuple(values_to_filter)
        result_list = self.execute_query(query=query, filter_values=filters)

        if len(result_list) == 0: return None

        return PlayerArchive(**result_list[0])

# ------------------------------------------------------------------------
# EXPLORE
# ------------------------------------------------------------------------

    def fetch_single_card(self, card_id: str) -> Optional[ShowdownPlayerCard]:
        """Fetch a single explore data record from the database by card ID."""
        return self.fetch_cards_by_ids([card_id]).get(card_id)

    def fetch_cards_by_ids(self, card_ids: List[str]) -> Dict[str, ShowdownPlayerCard]:
        """Fetch full cards for a batch of card IDs, keyed by card ID. IDs that aren't found are omitted.

        WOTC IDs (`-WOTC`) live in `card_wotc`; everything else in `internal.dim_card`, falling back
        to `card_wbc` for any not found there (some WBC cards are only stored in that table). Either
        side's id of a two-way card returns the whole two-way card (see TwoWayCardId).
        """
        card_ids = list(dict.fromkeys(card_ids))  # Dedupe, preserving order
        wotc_ids = [card_id for card_id in card_ids if '-WOTC' in card_id]
        requested_bot_ids = [card_id for card_id in card_ids if '-WOTC' not in card_id]
        bot_ids = list(dict.fromkeys(TwoWayCardId.archive_id(card_id) for card_id in requested_bot_ids))

        rows: list[dict] = []
        for table, ids in ((sql.SQL("public.card_wotc"), wotc_ids), (sql.SQL("internal.dim_card"), bot_ids)):
            if ids:
                rows += self.execute_query(
                    query=sql.SQL("SELECT id, card_data FROM {table} WHERE id IN %s").format(table=table),
                    filter_values=(tuple(ids),),
                ) or []

        found_ids = {row['id'] for row in rows}
        missing_ids = [card_id for card_id in bot_ids if card_id not in found_ids]
        if missing_ids:
            rows += self.execute_query(
                query=sql.SQL("SELECT id, card_data FROM card_wbc WHERE id IN %s"),
                filter_values=(tuple(missing_ids),),
            ) or []

        cards = {row['id']: ShowdownPlayerCard(**row['card_data']) for row in rows if row.get('card_data')}
        # A two-way card's pitching side id reads the card archived under its hitting side's id
        for card_id in requested_bot_ids:
            archive_id = TwoWayCardId.archive_id(card_id)
            if card_id != archive_id and archive_id in cards:
                cards[card_id] = cards[archive_id]
        return {card_id: cards[card_id] for card_id in card_ids if card_id in cards}

    def fetch_compact_cards_by_mlb_id(self, mlb_ids: List[int], is_wbc: bool = False, season: int = None, showdown_set: str = "2000") -> Dict[int, ShowdownBotCardCompact]:
        """Fetch all explore data from the database for a given MLB ID."""
        
        # Change info for source
        source_table = "card_wbc" if is_wbc else "card_bot"
        year_field = "year" if not is_wbc else "wbc_season"
        team_field = "wbc_team" if is_wbc else "team"
        single_role_clause = sql.SQL("TRUE" if is_wbc else self.SINGLE_ROLE_CARDS_CLAUSE)
        
        year = season if is_wbc else str(season)
        if not is_wbc and datetime.now().date() < datetime(season, 5, 1).date():
            year = str(season - 1)
        query = sql.SQL("""
            SELECT 
                mlb_id,
                id,
                name,
                {year_field}::text as year,
                showdown_set as set,
                points,
                command,
                is_pitcher,
                color_primary,
                color_secondary,
                {team_field} as team,
                positions_and_defense_string,
                positions_and_defense,
                ip
            FROM {source_table}
            WHERE 
                mlb_id IN %s
                AND showdown_set = %s
                AND {year_field} = %s
                AND {single_role_clause}
        """).format(source_table=sql.Identifier(source_table), year_field=sql.Identifier(year_field), team_field=sql.Identifier(team_field), single_role_clause=single_role_clause)
        raw_data = self.execute_query(query=query, filter_values=(tuple(mlb_ids), showdown_set, year))
        if raw_data is None:
            return {}

        return {row['mlb_id']: ShowdownBotCardCompact(**row) for row in raw_data }

    def fetch_full_cards_by_mlb_id(self, mlb_ids: List[int], is_wbc: bool = False, season: int = None, showdown_set: str = "2000") -> Dict[int, dict]:
        """Fetch full card rows (all columns) keyed by MLB ID."""

        source_table = "card_wbc" if is_wbc else "card_bot"
        year_field = "wbc_season" if is_wbc else "year"
        year = season if is_wbc else str(season)

        query = sql.SQL("""
            SELECT *
            FROM {source_table}
            WHERE
                mlb_id IN %s
                AND showdown_set = %s
                AND {year_field} = %s
                AND {single_role_clause}
        """).format(
            source_table=sql.Identifier(source_table),
            year_field=sql.Identifier(year_field),
            single_role_clause=sql.SQL("TRUE" if is_wbc else self.SINGLE_ROLE_CARDS_CLAUSE),
        )

        raw_data = self.execute_query(query=query, filter_values=(tuple(mlb_ids), showdown_set, year))
        if raw_data is None:
            return {}

        return {row['mlb_id']: row for row in raw_data}

    def fetch_career_wars(self, bref_ids: List[str], through_year: int, showdown_set: str = "2000") -> Dict[str, float]:
        """Career bWAR keyed by bref_id, summed over every season through `through_year`. Two-way players' hitter
        and pitcher rows are both counted. WAR doesn't depend on the showdown set, so one set's rows are enough."""

        if not bref_ids:
            return {}

        # DISTINCT ON (id) - card_bot can hold a row per showdown bot version
        query = sql.SQL("""
            SELECT bref_id, SUM(real_bwar)::float AS career_war
            FROM (
                SELECT DISTINCT ON (id) bref_id, real_bwar
                FROM card_bot
                WHERE
                    showdown_set = %s
                    AND bref_id = ANY(%s)
                    AND year <= %s
                    AND is_two_way_card IS NOT TRUE
                ORDER BY id, showdown_bot_version DESC
            ) seasons
            GROUP BY bref_id
        """)
        raw_data = self.execute_query(query=query, filter_values=(showdown_set, list(bref_ids), through_year))
        if raw_data is None:
            return {}

        return {row['bref_id']: row['career_war'] or 0.0 for row in raw_data}

    def count_all_stars(self, years: List[int], teams: Optional[List[str]] = None) -> int:
        """Distinct All-Star cards in `years` (optionally on `teams`) - the size of an All-Star Game
        set's pool. A player counts once across showdown sets and years, but a two-way player
        (ex: Ohtani) with both a hitter and a pitcher card counts once per player type."""

        if not years:
            return 0

        team_clause = sql.SQL("AND team::text = ANY(%s)") if teams else sql.SQL("")
        query = sql.SQL("""
            SELECT COUNT(DISTINCT (bref_id, player_type))::int AS all_star_count
            FROM card_bot
            WHERE
                year::int = ANY(%s)
                AND 'AS' = ANY(awards_list)
                AND is_two_way_card IS NOT TRUE
                {team_clause}
        """).format(team_clause=team_clause)
        filter_values = (list(years), list(teams)) if teams else (list(years),)
        raw_data = self.execute_query(query=query, filter_values=filter_values)
        return raw_data[0]['all_star_count'] if raw_data else 0

    def fetch_cards_bot(self, filters: dict = {}) -> list[ExploreDataRecord]:
        """Fetch all explore data from the database with support for lists and min/max filtering."""

        raw_data = self.fetch_card_list(filters=filters)
        if raw_data is None:
            return []

        return [ExploreDataRecord(**row) for row in raw_data]

    # Card-list sources backed by a real table. CUSTOM is a per-user subquery over
    # internal.log_custom_card_bot - see _card_list_from_clause.
    _CARD_LIST_TABLES = {'bot': 'card_bot', 'wotc': 'card_wotc', 'wbc': 'card_wbc'}

    def _card_list_from_clause(self, source: str, filters: dict, user_id: Optional[str]) -> Optional[tuple[sql.Composable, list]]:
        """FROM target for a card-list query plus the values it binds, or None when nothing may be
        returned (unknown source, or a custom-card browse without a verified user).

        For `source: 'custom'`, an explicit `id` filter is treated as a direct-lookup-by-id (e.g.
        hydrating a card already drafted onto a team roster) and is not scoped by ownership - same
        trust model as the BOT/WOTC tables, and consistent with `fetch_cards_for_roster_slots`.
        Any other custom-card query is a browse/search scoped to `user_id`'s own (non-hidden) cards.
        """
        table = self._CARD_LIST_TABLES.get(source)
        if table:
            return sql.Identifier(table), []
        if source == 'release':
            return self._release_card_list_from_clause(filters, user_id)
        if source != 'custom':
            return None

        is_custom_id_lookup = bool(filters.get('id'))
        if not is_custom_id_lookup and not user_id:
            return None
        # log_custom_card_bot stores the card as jsonb (`card_result`), not flat columns like
        # card_bot/card_wotc - flatten the fields the generic filter/sort logic expects (points,
        # command, outs, etc.) in a subquery so that logic can run unmodified for this source too.
        scope_clause = sql.SQL("TRUE") if is_custom_id_lookup else sql.SQL("user_id = %s AND coalesce(is_hidden, FALSE) = FALSE")
        from_clause = sql.SQL("""(
            SELECT
                id::text AS id,
                name,
                year,
                (card_result->>'bref_id') AS bref_id,
                (card_result->>'team') AS team,
                set AS showdown_set,
                created_on AS updated_at,
                card_result AS card_data,
                (card_result->>'points')::int AS points,
                (card_result->'chart'->>'command')::int AS command,
                (card_result->'chart'->>'outs_full')::int AS outs,
                (card_result->'chart'->>'is_pitcher')::boolean AS is_pitcher,
                CASE WHEN (card_result->'chart'->>'is_pitcher')::boolean THEN 'PITCHER' ELSE 'HITTER' END AS player_type,
                (card_result->'speed'->>'speed')::int AS speed,
                (card_result->>'ip')::int AS ip,
                (card_result->>'hand') AS hand,
                (card_result->'positions_and_defense') AS positions_and_defense,
                (card_result->'chart'->'ranges') AS chart_ranges
            FROM internal.log_custom_card_bot
            WHERE
                error IS NULL AND
                ({scope_clause})
        ) sub""").format(scope_clause=scope_clause)
        return from_clause, ([] if is_custom_id_lookup else [user_id])

    def _release_card_list_from_clause(self, filters: dict, user_id: Optional[str]) -> Optional[tuple[sql.Composable, list]]:
        """FROM target for `source: 'release'` - the cards of the editions in `release_edition_id`
        (popped from `filters`), limited to published editions plus `user_id`'s own drafts, or a
        direct lookup by release card `id`. None when neither is given, so a release search never
        scans every release.

        Each card's `card_snapshot` is a serialized card_bot row, so `jsonb_populate_record` against the
        card_bot row type rebuilds exactly the columns the generic filter/sort logic expects. `id` is the
        release card's own id (the same card can sit in several editions); `card_id` still points at the
        live card for detail lookups, `set_number` carries the edition's card number,
        `release_image_path` / `release_thumbnail_path` are the card's rendered edition image and its
        thumbnail, if one exists, and `release_id` / `release_edition_slug` build the card's Release
        Builder link. Edition searches skip retired cards; a direct id lookup still returns them so
        cards already on a roster keep hydrating.
        """
        edition_ids = filters.pop('release_edition_id', None) or []
        if isinstance(edition_ids, str):
            edition_ids = [edition_ids]
        edition_ids = [str(edition_id) for edition_id in edition_ids if edition_id]
        # A direct lookup by release card id (hydrating cards already on a roster, e.g. a league
        # team's drafted cards) skips the edition scope - same trust model as a custom-card id
        # lookup in `_card_list_from_clause`.
        lookup_ids = filters.get('id')
        if isinstance(lookup_ids, str):
            lookup_ids = [lookup_ids]
        if not edition_ids and not lookup_ids:
            return None
        if edition_ids:
            scope_clause = sql.SQL("e.id::text = ANY(%s) AND rc.retired_at IS NULL AND ((e.is_published AND r.visibility <> 'private') OR r.created_by = %s)")
            scope_values = [edition_ids, user_id]
        else:
            scope_clause = sql.SQL("rc.id::text = ANY(%s)")
            scope_values = [[str(i) for i in lookup_ids]]

        from_clause = sql.SQL("""(
            SELECT
                card.*,
                rc.card_number,
                rc.tags AS release_tags,
                e.id::text AS release_edition_id,
                e.name AS release_edition_name,
                e.slug AS release_edition_slug,
                r.id::text AS release_id,
                r.name AS release_name,
                i.storage_path AS release_image_path,
                i.thumbnail_path AS release_thumbnail_path,
                rc.retired_at IS NOT NULL AS release_is_retired
            FROM internal.release_cards rc
            JOIN internal.release_editions e ON e.id = rc.edition_id
            JOIN internal.releases r ON r.id = e.release_id
            -- The edition's stored render (may be stale vs. the current edition style, same as the Images step shows)
            LEFT JOIN internal.release_card_images i ON i.edition_id = rc.edition_id AND i.source_card_id = rc.source_card_id
            -- LATERAL so the record is built once per card; `(jsonb_populate_record(...)).*` in the
            -- select list re-evaluates the function for every one of card_bot's ~90 columns.
            CROSS JOIN LATERAL jsonb_populate_record(
                NULL::card_bot,
                rc.card_snapshot || jsonb_build_object('id', rc.id::text, 'set_number', rc.card_number::text)
            ) AS card
            WHERE {scope_clause}
        ) sub""").format(scope_clause=scope_clause)
        return from_clause, scope_values

    @staticmethod
    def _card_list_column(field: str, variable_speed: bool) -> sql.Composable:
        """Column reference for a card-list filter/sort field. Under `variable_speed`, fields in
        VARIABLE_SPEED_COLUMNS read the variable speed value, falling back to the standard one for
        cards without a variant."""
        variable_field = VARIABLE_SPEED_COLUMNS.get(field) if variable_speed else None
        if variable_field is None:
            return sql.Identifier(field)
        return sql.SQL("coalesce({}, {})").format(sql.Identifier(variable_field), sql.Identifier(field))

    # card_bot ROWS THAT ARE TWO-WAY CARDS (BOTH ROLES ON ONE CARD, SEE TwoWayCardId) ARE LEFT OUT OF
    # EVERY POOL, ROSTER AND AGGREGATE UNTIL THAT FEATURE SUPPORTS THEM: THE PLAYER'S HITTER AND PITCHER ROWS
    # ARE STILL IN card_bot, SO COUNTING THE TWO-WAY ROW TOO WOULD LIST/COUNT THE PLAYER TWICE.
    SINGLE_ROLE_CARDS_CLAUSE = "is_two_way_card IS NOT TRUE"

    def _card_list_scope_clauses(self, source: str, filters: dict) -> list[sql.Composable]:
        """Clauses every BOT card list gets on top of `filters`: two-way cards are left out unless the
        caller asks for them (`two_way_cards`, popped from `filters`) or looks cards up by id."""
        include_two_way = bool(filters.pop('two_way_cards', False))
        if source != 'bot' or include_two_way or filters.get('id') or filters.get('card_id'):
            return []
        return [sql.SQL(self.SINGLE_ROLE_CARDS_CLAUSE)]

    def _two_way_dedupe_clause(self, source: str, filters: dict, scope_clauses: list[sql.Composable], filter_clauses: list[sql.Composable], clause_values: list) -> tuple[list[sql.Composable], list]:
        """A two-way card has a card_bot row per side. When both match a card list, keep only the row for the
        card's primary side (`two_way_primary_side`, by volume; the hitting side if unset), which the card opens
        on. The other row stays when it's the only side that matched, e.g. a pitcher filter on a hitter-first
        card. The filters are re-applied to the primary row inside EXISTS, where unqualified columns resolve
        to `primary_row`, so their values are bound again.

        Returns:
          Extra clauses and values, empty when two-way cards are already excluded (`scope_clauses`) or the
          list looks cards up by id (e.g. a roster holding both sides of a two-way card).
        """
        if source != 'bot' or scope_clauses or filters.get('id') or filters.get('card_id'):
            return [], []
        primary_matches = sql.SQL(" AND ").join([sql.SQL("TRUE")] + filter_clauses)
        # A primary key lookup run only for the (rare) non-primary two-way rows: the partner row's id adds or
        # drops the pitcher suffix. The version match is IS NOT DISTINCT FROM (versions are never null)
        # because with only `=` matches Postgres may instead hash every row of the set up front, which took
        # ~100ms a search.
        pitcher_suffix = f"-{TwoWayCardId.PITCHER_SUFFIX}"
        clause = sql.SQL("""(two_way_side IS NULL OR two_way_side = coalesce(two_way_primary_side, 'HITTER') OR NOT EXISTS (
            SELECT 1 FROM card_bot AS primary_row
            WHERE primary_row.id = (CASE WHEN card_bot.two_way_side = 'PITCHER'
                    THEN left(card_bot.id, {suffix_length}) ELSE card_bot.id || {pitcher_suffix} END)
                AND primary_row.showdown_set = card_bot.showdown_set
                AND primary_row.showdown_bot_version IS NOT DISTINCT FROM card_bot.showdown_bot_version
                AND primary_row.two_way_side = coalesce(card_bot.two_way_primary_side, 'HITTER')
                AND {primary_matches}
        ))""").format(primary_matches=primary_matches, suffix_length=sql.Literal(-len(pitcher_suffix)), pitcher_suffix=sql.Literal(pitcher_suffix))
        return [clause], list(clause_values)

    def _card_list_filter_clauses(self, source: str, filters: dict, variable_speed: bool = False) -> tuple[list[sql.Composable], list]:
        """WHERE clauses (AND-ed by the caller) and their bound values for a card-list `filters`
        dict: list filters become IN / array-overlap tests, `min_`/`max_` prefixes become range
        bounds, plus the special-cased search / multi-team / chart-slot / fielding filters.
        `variable_speed` filters points/speed on their variable speed values (see `_card_list_column`).

        `two_way_side_points` (popped from `filters`) prices a two-way row at its own side's points
        for `min_points`/`max_points` instead of the card's total: a drafter's points budget should let
        a two-way card through when one of its sides fits, since it can be drafted one way. The
        hitting row then stands for the card when its side fits, the pitching row when only it does
        (see `_two_way_dedupe_clause`)."""
        filter_clauses: list[sql.Composable] = []
        filter_values: list = []
        if not filters:
            return filter_clauses, filter_values
        price_two_way_by_side = bool(filters.pop('two_way_side_points', False)) and source == 'bot'
        def range_column(field_name: str, is_min: bool) -> sql.Composable:
            if source == 'wotc' and field_name == 'year':
                # TEXT HERE, AND SOMETIMES A RANGE ("2001-2002"): BOTH ENDS HAVE TO BE IN BOUNDS
                return sql.SQL("left(year, 4)::int" if is_min else "right(year, 4)::int")
            column = self._card_list_column(field_name, variable_speed)
            if field_name != 'points' or not price_two_way_by_side:
                return column
            return sql.SQL("(CASE WHEN is_two_way_card THEN coalesce(side_points, points) ELSE {} END)").format(column)

        # SOURCE SPECIFIC FILTERS
        match source:
            case 'wotc':
                sets = filters.get('showdown_set', [])
                # FILTER TO SPECIFIC SETS IF USER HAS `CLASSIC` OR `EXPANDED` SELECTED - THEY DIDNT EXIST IN WOTC
                if isinstance(sets, str):
                    if sets == 'CLASSIC':
                        filters['showdown_set'] = ['2000', '2001']
                    elif sets == 'EXPANDED':
                        filters['showdown_set'] = ['2002', '2003', '2004', '2005']

        for key, value in filters.items():
            if value is None:
                continue

            # Hitters-only variant of any other filter (e.g. min_speed_hitters, min_fielding_if_hitters,
            # min_chart_hr_hitters) - pitchers pass automatically. Without it, a hitter-themed rule
            # like a speed or infield-defense floor would wipe out every pitcher (all speed 10, no
            # fielding ratings) and leave a challenge roster unfillable.
            if key.endswith('_hitters'):
                base_clauses, base_values = self._card_list_filter_clauses(source, {key.removesuffix('_hitters'): value}, variable_speed)
                if base_clauses:
                    filter_clauses.append(sql.SQL("(player_type = 'PITCHER' OR ({}))").format(sql.SQL(" AND ").join(base_clauses)))
                    filter_values.extend(base_values)
                continue

            # Pitchers-only twin of `_hitters` (e.g. showdown_set_pitchers for a release's 2000
            # hitters with 2001 pitchers) - hitters pass automatically.
            if key.endswith('_pitchers'):
                base_clauses, base_values = self._card_list_filter_clauses(source, {key.removesuffix('_pitchers'): value}, variable_speed)
                if base_clauses:
                    filter_clauses.append(sql.SQL("(player_type = 'HITTER' OR ({}))").format(sql.SQL(" AND ").join(base_clauses)))
                    filter_values.extend(base_values)
                continue

            # `required_players` / `{min,max}_team_defense_*` are roster-level rules (players a
            # roster must contain, lineup defense totals), not column filters - see
            # `PlayerFilterSet.ROSTER_RULE_KEYS`.
            if key in ('required_players', 'min_team_defense_if', 'min_team_defense_of', 'max_team_defense_if', 'max_team_defense_of'):
                continue

            # Catchers-only variant of any other filter (e.g. max_fielding_ca_catchers) - anyone not
            # rated at catcher passes automatically. Same reasoning as `_hitters`: a catcher-arm rule
            # applied to everyone would wipe out every non-catcher and leave the roster unfillable.
            if key.endswith('_catchers'):
                base_clauses, base_values = self._card_list_filter_clauses(source, {key.removesuffix('_catchers'): value}, variable_speed)
                if base_clauses:
                    filter_clauses.append(sql.SQL("""(
                        NOT EXISTS (
                            SELECT 1 FROM jsonb_each_text(coalesce(positions_and_defense, '{{}}'::jsonb)) AS pd(pos, val)
                            WHERE pd.pos = ANY(%s)
                        ) OR ({})
                    )""").format(sql.SQL(" AND ").join(base_clauses)))
                    filter_values.append(Position.fielding_group_values('ca'))
                    filter_values.extend(base_values)
                continue

            # Fielding min/max — applies as an OR across every position the player is rated at
            # (e.g. min_fielding=3 matches a player who is +3 or better at ANY of their listed
            # positions), since there's no single "fielding" column. `min_fielding_if`/`_of`/`_ca`
            # narrow that OR to one coarse defensive group (infield/outfield/catcher) instead of
            # every position - e.g. a "defense-first infield" filter shouldn't pass on a corner
            # outfielder's arm rating. Position.fielding_group_values is the single source of
            # truth for which raw position keys fall in each group.
            if key in ('min_fielding', 'max_fielding') or key.startswith(('min_fielding_', 'max_fielding_')):
                is_min = key.startswith('min_')
                comparison = '>=' if is_min else '<='
                group = key[len('min_fielding_'):] if key.startswith('min_fielding_') else key[len('max_fielding_'):] if key.startswith('max_fielding_') else None
                position_filter_sql = sql.SQL("")
                if group is not None:
                    position_values = Position.fielding_group_values(group)
                    if position_values is None:
                        continue  # unrecognized group suffix - not a real filter, ignore rather than error
                    # Also match combined keys (e.g. '2B/SS') by their parts - mirrors
                    # Position.expand_combined_keys in the Python re-check.
                    position_filter_sql = sql.SQL("(pd.pos = ANY(%s) OR string_to_array(pd.pos, '/') && %s::text[]) AND ")
                    filter_values.extend([position_values, position_values])
                filter_clauses.append(sql.SQL("""
                    EXISTS (
                        SELECT 1 FROM jsonb_each_text(coalesce(positions_and_defense, '{{}}'::jsonb)) AS pd(pos, val)
                        WHERE {position_filter}val ~ '^-?[0-9]+$' AND val::numeric {comparison} %s
                    )
                """).format(comparison=sql.SQL(comparison), position_filter=position_filter_sql))
                filter_values.append(value)
                continue

            # Chart category slot-count min/max (e.g. min_chart_hr, max_chart_1b+).
            # Counts the number of chart slots (out of 20) assigned to the category by
            # parsing `chart_ranges` (e.g. "12–17" -> 6, "20+" -> 1, "—" -> 0), explicitly
            # excluding any slots past 20 (the 21+ overflow used by some expanded sets).
            if key.startswith('min_chart_') or key.startswith('max_chart_'):
                category = key[len('min_chart_'):].upper()
                comparison = '>=' if key.startswith('min_') else '<='
                filter_clauses.append(sql.SQL("""
                    (SELECT CASE
                        WHEN x.r IS NULL OR x.r = '—' THEN 0
                        WHEN right(x.r, 1) = '+' THEN greatest(0, 21 - left(x.r, length(x.r) - 1)::int)
                        WHEN position('–' in x.r) > 0 THEN greatest(0, least(split_part(x.r, '–', 2)::int, 20) - split_part(x.r, '–', 1)::int + 1)
                        WHEN x.r::int > 20 THEN 0
                        ELSE 1
                    END
                    FROM (SELECT chart_ranges->>%s AS r) AS x) {comparison} %s
                """).format(comparison=sql.SQL(comparison)))
                filter_values.append(category)
                filter_values.append(value)
                continue

            # Handle min/max filtering. `min_` keeps NULL rows (matches the historical
            # `coalesce(field >= x, true)` behavior) but is written as an OR so the planner
            # can still use a btree on the field - wrapping the column in coalesce() made
            # `min_year` unindexable, forcing a full walk of the set (~2.5s) instead of a
            # range lookup on idx_card_bot_year_set (~5ms).
            if key.startswith('min_'):
                field_name = key[4:]  # Remove 'min_' prefix
                filter_clauses.append(sql.SQL("({field} >= %s OR {field} IS NULL)").format(
                    field=range_column(field_name, is_min=True)
                ))
                filter_values.append(value)

            elif key.startswith('max_'):
                field_name = key[4:]  # Remove 'max_' prefix
                filter_clauses.append(sql.SQL("{field} <= %s").format(
                    field=range_column(field_name, is_min=False)
                ))
                filter_values.append(value)

            elif key == 'exclude_bref_ids':
                filter_clauses.append(sql.SQL("(bref_id IS NULL OR bref_id <> ALL(%s))"))
                filter_values.append(list(value))

            elif key == 'search':
                # Handle search text filtering (ILIKE %value%)
                filter_clauses.append(sql.SQL("REPLACE(LOWER({field}), '.', '') ILIKE %s").format(
                    field=sql.Identifier("name")
                ))
                filter_values.append(f"%{value}%")

            elif key == 'is_multi_team':
                # Handle multi-team filtering based on cardinality of team_id_list
                if isinstance(value, list) and len(value) > 0:
                    multi_team_conditions = []

                    for multi_team_value in value:
                        if multi_team_value.lower() == 'true':
                            # Players with multiple teams (cardinality > 1)
                            multi_team_conditions.append(sql.SQL("cardinality(team_id_list) > 1"))
                        elif multi_team_value.lower() == 'false':
                            # Players with single team (cardinality = 1 or NULL/empty array)
                            multi_team_conditions.append(sql.SQL("(cardinality(team_id_list) <= 1 OR team_id_list IS NULL)"))

                    if multi_team_conditions:
                        # Use OR to combine conditions (show records matching any of the selected values)
                        filter_clauses.append(sql.SQL("({})").format(
                            sql.SQL(" OR ").join(multi_team_conditions)
                        ))

            # Handle list filtering (IN clause)
            elif isinstance(value, list) and len(value) > 0:
                # For JSONB array fields, use @> operator to check if array contains any of the values
                match key:
                    case 'positions':
                        # Check if any of the provided positions are in the player's positions
                        filter_clauses.append(sql.SQL("positions_list && %s"))
                        filter_values.append(value)
                    case 'icons':
                        # Check if any of the provided icons are in the player's icons
                        filter_clauses.append(sql.SQL("icons_list && %s"))
                        filter_values.append(value)
                    case 'awards':
                        # Check if any of the provided awards are in the player's awards
                        # Handle partial matching for values ending with '-'
                        award_conditions = []
                        for award in value:
                            if award.endswith('-*'):
                                # Partial match: check if any element in the array starts with the prefix
                                award_prefix = award[:-2]  # Remove the trailing '-*'
                                award_conditions.append(sql.SQL("EXISTS (SELECT 1 FROM unnest(awards_list) AS award WHERE award LIKE %s)"))
                                filter_values.append(f"{award_prefix}-%")
                            else:
                                # Exact match: check if the exact value exists in the array
                                award_conditions.append(sql.SQL("%s = ANY(awards_list)"))
                                filter_values.append(award)

                        if award_conditions:
                            filter_clauses.append(sql.SQL("({})").format(
                                sql.SQL(" OR ").join(award_conditions)
                            ))
                    case 'set_expansion':
                        # WOTC expansions allowed per set, like "2003-BS". A set that isn't listed is allowed whole
                        filter_clauses.append(sql.SQL("(showdown_set <> ALL(%s) OR showdown_set || '-' || expansion = ANY(%s))"))
                        filter_values.extend([sorted({entry.split('-')[0] for entry in value}), value])
                    case 'include_small_sample_size':
                        # Only filter if array is ["false"]
                        if value == ["false"]:
                            filter_clauses.append(sql.SQL("not is_small_sample_size"))
                    case 'is_hof':
                        # Filter based on Hall of Fame status
                        if value == ['true']:
                            filter_clauses.append(sql.SQL("is_hof = TRUE"))
                        elif value == ['false']:
                            filter_clauses.append(sql.SQL("is_hof IS NOT TRUE"))
                    case 'is_two_way_card':
                        # "No" also keeps rows where the column is empty; both selected filters nothing
                        if value == ['true']:
                            filter_clauses.append(sql.SQL("is_two_way_card IS TRUE"))
                        elif value == ['false']:
                            filter_clauses.append(sql.SQL(self.SINGLE_ROLE_CARDS_CLAUSE))
                    case 'pro_league':
                        # Use the 'league' field for filtering since 'pro_league_list' is only used for WBC and would be empty for other sources
                        placeholders = sql.SQL(", ").join([sql.Placeholder()] * len(value))
                        filter_clauses.append(sql.SQL("{field} IN ({placeholders})").format(
                            field=sql.Identifier("league"),
                            placeholders=placeholders
                        ))
                        filter_values.extend(value)

                    case _:
                        # Regular IN clause for non-array fields
                        placeholders = sql.SQL(", ").join([sql.Placeholder()] * len(value))
                        filter_clauses.append(sql.SQL("{field}::text IN ({placeholders})").format(
                            field=self._card_list_column(key, variable_speed),
                            placeholders=placeholders
                        ))
                        filter_values.extend(value)

            # Handle regular equality filtering
            else:
                filter_clauses.append(sql.SQL("{field} = %s").format(
                    field=self._card_list_column(key, variable_speed)
                ))
                filter_values.append(value)

        return filter_clauses, filter_values

    @classmethod
    def _card_list_sort_column(cls, field: str, source: str, variable_speed: bool) -> sql.Composable:
        """Column a card list sorts on for `field`. BOT points sorts use `rank_points`, which ranks a two-way
        card by its primary side's points rather than its total, so it sits next to that side's single-role card.
        Filters still use `points` (the total), via `_card_list_column`."""
        if source == 'bot' and field == 'points':
            return cls._card_list_column('rank_points', variable_speed)
        return cls._card_list_column(field, variable_speed)

    def _card_list_order_clause(self, source: str, sort_by: str, sort_direction: str, variable_speed: bool = False) -> tuple[sql.Composable, list]:
        """Primary ORDER BY expression (and its bound values) for a card-list `sort_by` key,
        resolving the jsonb-backed keys (positions_and_defense_*, chart_values_*, real_stats_*)."""
        if sort_direction not in ['asc', 'desc']:
            sort_direction = 'desc'
        sort_values: list = []

        # CHECK FOR JSONB USE CASES
        if 'positions_and_defense' in sort_by:
            sort_by = sort_by.replace('positions_and_defense_', '').upper()
            # For 1B, 2B, 3B, SS we need to check both the position and the 'IF' key
            # For CF, LF/RF we need to check both the position and the 'OF' key
            check_if_key = sort_by in ['1B', '2B', '3B', 'SS']
            check_of_key = sort_by in ['CF', 'LF/RF']
            if check_if_key or check_of_key:
                additional_key = 'IF' if check_if_key else 'OF'
                final_sort = sql.SQL("""CASE
                                            WHEN positions_and_defense ? %s THEN (positions_and_defense->>%s)::numeric
                                            WHEN positions_and_defense ? %s THEN (positions_and_defense->>%s)::numeric
                                            ELSE null
                                        END {direction} NULLS LAST""").format(
                    direction=sql.SQL(sort_direction)
                )
                sort_values += [sort_by, sort_by, additional_key, additional_key]
            else:
                final_sort = sql.SQL("""CASE WHEN positions_and_defense ? %s THEN (positions_and_defense->>%s)::numeric ELSE null END {direction} NULLS LAST""").format(
                    direction=sql.SQL(sort_direction)
                )
                sort_values += [sort_by, sort_by]

        elif 'chart_values' in sort_by:
            chart_key = sort_by.replace('chart_values_', '').upper()
            if source == 'wotc':
                final_sort = sql.SQL("""(card_data->'chart'->'values'->>%s)::float {direction} NULLS LAST""").format(
                    direction=sql.SQL(sort_direction)
                )
            else:
                final_sort = sql.SQL("""(chart_values->>%s)::float {direction} NULLS LAST""").format(
                    direction=sql.SQL(sort_direction)
                )
            sort_values += [chart_key]

        elif 'real_stats' in sort_by:
            real_stats_key = sort_by.replace('real_stats_', 'real_').lower()
            final_sort = sql.SQL("""{field} {direction} NULLS LAST""").format(
                field=sql.Identifier(real_stats_key),
                direction=sql.SQL(sort_direction)
            )

        else:
            if sort_by.lower() == 'random()':
                final_sort = sql.SQL("random() {direction} NULLS LAST").format(
                    direction=sql.SQL(sort_direction)
                )
            else:
                final_sort = sql.SQL("{field} {direction} NULLS LAST").format(
                    field=self._card_list_sort_column(sort_by, source, variable_speed),
                    direction=sql.SQL(sort_direction)
                )

        return final_sort, sort_values

    def fetch_card_list(self, filters: dict = {}, user_id: Optional[str] = None) -> list[dict]:
        """Fetch all card data from the database with support for lists and min/max filtering.

        Args:
          filters: Query filters. `source` picks the table (BOT / WOTC / WBC / CUSTOM / RELEASE), `sort_by`,
            `sort_direction`, `page` and `limit` drive ordering + pagination, `variable_speed` returns
            (and filters/sorts) 2000/2001 hitters with variable speed (BOT / RELEASE only), and everything
            else becomes a WHERE clause - see `_card_list_filter_clauses`. Custom-card ownership scoping
            is described on `_card_list_from_clause`.
          user_id: Verified requester id (from the JWT). Required for a custom-card browse/search;
            not consulted for an id-based custom-card lookup.
        """

        if not self.connection:
            return None

        try:

            # Pop Out Source
            source = str(filters.pop('source', 'BOT')).lower()

            # Pop out sorting filters
            sort_by = str(filters.pop('sort_by', 'points'))
            sort_direction = str(filters.pop('sort_direction', 'desc')).lower()

            # Pop out pagination and limit
            page = int(filters.pop('page', 1))
            limit = int(filters.pop('limit', 50))

            variable_speed = bool(filters.pop('variable_speed', False)) and source in VARIABLE_SPEED_SOURCES

            from_clause = self._card_list_from_clause(source, filters, user_id)
            if from_clause is None:
                return []
            from_sql, filter_values = from_clause

            query = sql.SQL("SELECT *, {source} AS source FROM {from_sql} WHERE TRUE").format(
                source=sql.Literal(source.upper()),
                from_sql=from_sql,
            )

            # Apply filters if any
            scope_clauses = self._card_list_scope_clauses(source, filters)
            filter_clauses, clause_values = self._card_list_filter_clauses(source, filters, variable_speed)
            dedupe_clauses, dedupe_values = self._two_way_dedupe_clause(source, filters, scope_clauses, filter_clauses, clause_values)
            filter_clauses = scope_clauses + filter_clauses + dedupe_clauses
            filter_values += clause_values + dedupe_values
            if filter_clauses:
                query += sql.SQL(" AND ") + sql.SQL(" AND ").join(filter_clauses)

            # ADD SORTING
            final_sort, sort_values = self._card_list_order_clause(source, sort_by, sort_direction, variable_speed)
            filter_values += sort_values
            query += sql.SQL(" ORDER BY {}, {} DESC, bref_id, year").format(final_sort, self._card_list_sort_column('points', source, variable_speed))

            # ADD LIMIT AND PAGINATION
            if not isinstance(page, int) or page < 1:
                page = 1
            if not isinstance(limit, int) or limit < 1 or limit > 5000:
                limit = 50

            query += sql.SQL(" LIMIT %s OFFSET %s")
            filter_values.extend([limit, (page - 1) * limit])

            result_list = self.execute_query(query=query, filter_values=tuple(filter_values))

            # POST PROCESSING WHEN NECESSARY
            if variable_speed and result_list:
                result_list = [self.card_row_as_variable_speed(row) for row in result_list]

            return result_list
        except Exception as e:
            print("Error fetching card data:", e)
            traceback.print_exc()
            return []

    @staticmethod
    def card_row_as_variable_speed(row: dict) -> dict:
        """A card_bot row as its variable speed version, with the VARIABLE_SPEED_COLUMNS values swapped
        in. Rows without a variant (pitchers, sets other than 2000/2001) are returned unchanged. Swapped
        rows are flagged `is_variable_speed_00_01`, so the card detail knows to load the card with
        variable speed (`/cards/card` recomputes its points breakdown) and a release snapshot made
        from one embeds the variable speed card (see `_embed_variable_speed_card_data`).
        """
        if row.get('points_vs') is None:
            return row
        variable_row = dict(row)
        for column, variable_column in VARIABLE_SPEED_COLUMNS.items():
            if row.get(variable_column) is not None:
                variable_row[column] = row[variable_column]
        variable_row['is_variable_speed_00_01'] = True
        return variable_row

    def fetch_card_sample_by_price_band(self, filters: dict, bands: list[tuple[int, int, int]], columns: Optional[list[str]] = None, user_id: Optional[str] = None) -> list[dict]:
        """Random sample of cards matching `filters`, stratified across points bands, in ONE query.

        `bands` is `[(min_points, max_points, limit), ...]`; a card falls into the first band whose
        inclusive range contains its points, and up to `limit` cards are drawn at random from each.
        `filters` uses the same keys/semantics as `fetch_card_list` (minus sort/pagination);
        `columns` narrows the projection (default `*`).

        Replaces issuing one `ORDER BY random() LIMIT n` query per band: each of those had to walk
        the entire filtered slice of the table (~90K wide rows per set) just to keep n of them, so
        a 4-bucket x 5-band autofill paid for ~20 full walks and shipped ~2KB per row. Here the
        walk happens once - only ctid + band go through the random sort - and the sampled rows are
        fetched back by ctid in the same statement, so the projection is applied to the final
        few hundred rows rather than the whole slice. Measured ~5x faster per bucket on the
        archive DB (365ms vs 1.2-9s depending on cache state).
        """
        if not self.connection or not bands:
            return []

        try:
            filters = dict(filters)
            source = str(filters.pop('source', 'BOT')).lower()
            for key in ('sort_by', 'sort_direction', 'page', 'limit'):
                filters.pop(key, None)

            from_clause = self._card_list_from_clause(source, filters, user_id)
            if from_clause is None:
                return []
            from_sql, from_values = from_clause
            scope_clauses = self._card_list_scope_clauses(source, filters)
            filter_clauses, clause_values = self._card_list_filter_clauses(source, filters)
            dedupe_clauses, dedupe_values = self._two_way_dedupe_clause(source, filters, scope_clauses, filter_clauses, clause_values)
            where_sql = sql.SQL(" AND ").join([sql.SQL("TRUE")] + scope_clauses + filter_clauses + dedupe_clauses)
            clause_values = clause_values + dedupe_values

            # Row identity for the fetch-back: the physical ctid on a real table (a TID scan is a
            # direct heap fetch, no index round trip), or the flattened `id` on the custom subquery.
            row_key = sql.SQL("ctid") if source in self._CARD_LIST_TABLES else sql.Identifier("id")

            band_cases = sql.SQL(" ").join(
                sql.SQL("WHEN points BETWEEN %s AND %s THEN {}").format(sql.Literal(i)) for i in range(len(bands))
            )
            band_values = [v for lo, hi, _ in bands for v in (lo, hi)]
            band_limits = [int(limit) for _, _, limit in bands]
            select_cols = sql.SQL(", ").join(sql.Identifier(c) for c in columns) if columns else sql.SQL("*")

            query = sql.SQL("""
                SELECT {cols}, {source} AS source
                FROM {from_sql}
                WHERE {row_key} = ANY(ARRAY(
                    SELECT {row_key} FROM (
                        SELECT {row_key}, band, row_number() OVER (PARTITION BY band ORDER BY random()) AS rn
                        FROM (
                            SELECT {row_key}, CASE {band_cases} END AS band
                            FROM {from_sql}
                            WHERE {where_sql}
                        ) pool
                        WHERE band IS NOT NULL
                    ) ranked
                    WHERE rn <= (%s::int[])[band + 1]
                ))
            """).format(
                cols=select_cols,
                source=sql.Literal(source.upper()),
                from_sql=from_sql,
                row_key=row_key,
                band_cases=band_cases,
                where_sql=where_sql,
            )
            # Bound in textual order: outer FROM, band CASE, inner FROM, WHERE, per-band limits.
            values = from_values + band_values + from_values + clause_values + [band_limits]
            return self.execute_query(query=query, filter_values=tuple(values)) or []
        except Exception as e:
            print("Error sampling card data:", e)
            traceback.print_exc()
            return []

    def fetch_similar_wotc_cards(self, card_attrs: dict, limit: int = 3) -> list[dict]:
        """Return the top N most similar WOTC cards for a given card's attributes."""

        if not self.connection:
            return []

        try:
            showdown_set = card_attrs.get('showdown_set', '2000')
            player_type = (card_attrs.get('player_type') or 'HITTER').upper()
            positions_list = card_attrs.get('positions_list') or []
            exclude_id = card_attrs.get('exclude_id')

            # Map bot-only sets to the nearest WOTC sets
            match showdown_set:
                case 'CLASSIC':
                    sets_to_query = ['2000', '2001']
                case 'EXPANDED':
                    sets_to_query = ['2002', '2003', '2004', '2005']
                case '2004' | '2005':
                    sets_to_query = ['2004', '2005']
                case _:
                    sets_to_query = [showdown_set]

            # Require at least one position to overlap; fall back to player_type only if empty
            position_filter = sql.SQL("AND positions_list && %s") if positions_list else sql.SQL("")
            exclude_filter = sql.SQL("AND id != %s") if exclude_id else sql.SQL("")

            query = sql.SQL("""
                SELECT
                    id, name, year, team, showdown_set, command, outs, ip, speed, speed_letter,
                    hand, positions_and_defense, positions_and_defense_string, positions_list,
                    player_type, points, points_estimated, points_diff_estimated_vs_actual,
                    is_errata, notes, icons_list, awards_list,
                    card_data->'image'->>'color_primary'       AS color_primary,
                    card_data->'image'->>'color_secondary'     AS color_secondary,
                    card_data->'image'->>'edition'             AS edition,
                    card_data->'image'->>'expansion'           AS expansion,
                    card_data->'image'->>'set_number'          AS set_number,
                    card_data->'image'->'stat_highlights_list' AS stat_highlights_list,
                    card_data->'chart'->'ranges'               AS chart_ranges,
                    COALESCE((card_data->'chart'->'values'->>'SO')::float,  0) AS cv_so,
                    COALESCE((card_data->'chart'->'values'->>'BB')::float,  0) AS cv_bb,
                    COALESCE((card_data->'chart'->'values'->>'1B')::float,  0) AS cv_1b,
                    COALESCE((card_data->'chart'->'values'->>'2B')::float,  0) AS cv_2b,
                    COALESCE((card_data->'chart'->'values'->>'HR')::float,  0) AS cv_hr,
                    COALESCE((card_data->'chart'->'values'->>'GB')::float,  0) AS cv_gb,
                    COALESCE((card_data->'chart'->'values'->>'FB')::float,  0) AS cv_fb
                FROM card_wotc
                WHERE showdown_set = ANY(%s)
                  AND player_type = %s
                  {position_filter}
                  {exclude_filter}
            """).format(position_filter=position_filter, exclude_filter=exclude_filter)

            filter_values: list = [sets_to_query, player_type]
            if positions_list:
                filter_values.append(positions_list)
            if exclude_id:
                filter_values.append(exclude_id)

            rows = self.execute_query(query=query, filter_values=tuple(filter_values))
            if not rows:
                return []

            # Weights and normalizers for each scoring dimension
            _WEIGHTS = {
                'command': 4.0, 
                'outs': 4.0 if player_type == 'PITCHER' else 3.0, 
                'ip': 2.0 if player_type == 'PITCHER' else 0.0,
                'speed': 1.5 if player_type == 'HITTER' else 0.0, 
                'defense': 1.0 if player_type == 'HITTER' else 0.0,
                'SO': 0.5 if player_type == 'HITTER' else 1.5, 
                'BB': 1.5, 
                '1B': 1.0, 
                '2B': 2.0 if player_type == 'HITTER' else 2.0, 
                'HR': 3.0 if player_type == 'HITTER' else 1.0, 
                'GB': 0.8, 
                'FB': 0.8,
            }
            _NORMALIZERS = {
                'command': 5, 'outs': 7, 'ip': 5, 'speed': 12, 'defense': 4,
                'SO': 6, 'BB': 4, '1B': 5, '2B': 3, 'HR': 4, 'GB': 5, 'FB': 5,
            }

            def _score(a, b, w, n):
                if a is None or b is None:
                    return 0.0, 0.0
                return w * max(0.0, 1.0 - abs(a - b) / n), w

            ref_command = card_attrs.get('command')
            ref_outs = card_attrs.get('outs')
            ref_ip = card_attrs.get('ip')
            ref_speed = card_attrs.get('speed')
            ref_defense = card_attrs.get('positions_and_defense') or {}
            ref_chart = card_attrs.get('chart_values') or {}
            is_pitcher = player_type == 'PITCHER'

            _CHART_COL_MAP = {
                'SO': 'cv_so', 'BB': 'cv_bb', '1B': 'cv_1b',
                '2B': 'cv_2b', 'HR': 'cv_hr', 'GB': 'cv_gb', 'FB': 'cv_fb',
            }

            scored = []
            for row in rows:
                total_score = 0.0
                total_weight = 0.0

                for key in ('command', 'outs'):
                    ref_val = ref_command if key == 'command' else ref_outs
                    s, w = _score(ref_val, row.get(key), _WEIGHTS[key], _NORMALIZERS[key])
                    total_score += s
                    total_weight += w

                if is_pitcher:
                    s, w = _score(ref_ip, row.get('ip'), _WEIGHTS['ip'], _NORMALIZERS['ip'])
                else:
                    s, w = _score(ref_speed, row.get('speed'), _WEIGHTS['speed'], _NORMALIZERS['speed'])
                total_score += s
                total_weight += w

                # Defense: score the best-matching shared position
                cand_defense = row.get('positions_and_defense') or {}
                shared = set(ref_defense.keys()) & set(cand_defense.keys())
                if shared:
                    best_ref = max(ref_defense[p] for p in shared)
                    best_cand = max(cand_defense[p] for p in shared)
                    s, w = _score(best_ref, best_cand, _WEIGHTS['defense'], _NORMALIZERS['defense'])
                    total_score += s
                    total_weight += w

                for chart_key, db_col in _CHART_COL_MAP.items():
                    ref_val = ref_chart.get(chart_key)
                    s, w = _score(ref_val, row.get(db_col), _WEIGHTS[chart_key], _NORMALIZERS[chart_key])
                    total_score += s
                    total_weight += w

                similarity = round(total_score / total_weight, 4) if total_weight > 0 else 0.0

                # Reconstruct chart_values dict from flattened cv_* columns
                chart_values = {
                    'SO': row.get('cv_so', 0), 'BB': row.get('cv_bb', 0),
                    '1B': row.get('cv_1b', 0), '2B': row.get('cv_2b', 0),
                    'HR': row.get('cv_hr', 0), 'GB': row.get('cv_gb', 0),
                    'FB': row.get('cv_fb', 0),
                }

                result = {k: v for k, v in row.items() if not k.startswith('cv_')}
                result['chart_values'] = chart_values
                result['is_pitcher'] = player_type == 'PITCHER'
                result['similarity_score'] = similarity
                scored.append(result)

            scored.sort(key=lambda r: r['similarity_score'], reverse=True)
            return scored[:limit]

        except Exception as e:
            print("Error fetching similar WOTC cards:", e)
            traceback.print_exc()
            return []

    def fetch_team_data(self) -> list[dict]:
        """Fetch team data hierarchy from the database"""

        if not self.connection:
            return None
        
        query = sql.SQL("""
            SELECT  
                organization,
                league,
                team,
                min_year,
                max_year,
                cards
            FROM team_search
            ORDER BY team
        """)
        
        data = self.execute_query(query)
        return data

    def refresh_explore_views(self, drop_existing:bool=False, is_full_refresh:bool=False) -> None:
        """Refreshes all explore related materialized views.

        Views:
            - player_search: List of players and seasons with a bWAR and award summary. Source for advanced search on the customs page;
            - dim_team_years: List of teams by year and league. Source for league/team hierarchy filters on the explore page;
            - card_bot: Main explore data view that powers the explore page.
            - team_search: List of teams with their organization, league, years active, and number of cards.
            
        Args:
            drop_existing: If True, drop existing views before recreating them.
            is_full_refresh: If True, perform a full refresh of the views.

        Returns:
            None

        Raises:
            RuntimeError: If there is no connection or any view fails to build, so callers (e.g. CI) fail loudly.
        """

        if self.connection is None:
            raise RuntimeError("No database connection available for refreshing explore views.")

        # BUILD EXTENSIONS
        self._build_extensions()

        # REFRESH MATERIALIZED VIEWS (STOP AT FIRST FAILURE, DOWNSTREAM VIEWS DEPEND ON EARLIER ONES)
        view_builders = {
            'player_search': lambda: self.build_player_search_view(drop_existing=drop_existing),
            'dim_team_years': lambda: self.build_dim_team_years_view(drop_existing=drop_existing),
            'card_bot': lambda: self.build_card_bot_view(drop_existing=drop_existing, full_refresh=is_full_refresh),
            'team_search': lambda: self.build_team_search_view(drop_existing=drop_existing),
        }
        try:
            for view_name, build_view in view_builders.items():
                if not build_view():
                    raise RuntimeError(f"Failed to build explore view '{view_name}'. See error above.")
        finally:
            self.connection.close()

# ------------------------------------------------------------------------
# FETCHING FROM CARD TABLES
# ------------------------------------------------------------------------

    def fetch_cards_for_player_ids(self, player_ids: list[str], showdown_set: str, source:Datasource = Datasource.BREF, sport: str = None) -> dict[str, ShowdownPlayerCard]:
        """Fetch card data for a list of player IDs from the dim_card table."""
        
        if self.connection is None:
            print("No database connection available for fetching cards for player IDs.")
            return {}
        
        if type(source) == str:
            try:
                source = Datasource(source.lower())
            except ValueError:
                print(f"Invalid source '{source}' provided. Defaulting to 'bref'.")
                source = Datasource.BREF
        
        try:
            match source:
                # For bref no need for extra join 
                case Datasource.BREF:
                    query = sql.SQL("""
                        SELECT 
                            input.player_id,
                            dim_card.card_data
                        FROM VALUES (SELECT unnest(%s) AS player_id) AS input
                        LEFT JOIN internal.dim_card ON dim_card.player_id = input.player_id AND dim_card.showdown_set = %s
                    """)
                    results = self.execute_query(query=query, filter_values=(player_ids, showdown_set))
                case Datasource.MLB_API:
                    # For MLB API we need to do an extra join to `dim_player_id_map` to get the corresponding bref_id for each player_id
                    split_year_and_mlb_id = [(int(player_id.split("-", 1)[0]), int(player_id.split("-", 1)[1])) for player_id in player_ids]
                    years, mlb_api_ids = zip(*split_year_and_mlb_id)
                    years = list(years)
                    mlb_api_ids = list(mlb_api_ids)
                    query = sql.SQL("""
                        SELECT
                            (input.year::text || '-' || input.mlb_id::text) AS player_id,
                            dim_card.card_data
                        FROM unnest(%s::int[], %s::int[]) AS input(mlb_id, year)
                        LEFT JOIN internal.dim_player_id_map ON dim_player_id_map.mlb_id = input.mlb_id
                        LEFT JOIN internal.dim_card 
                            ON dim_card.player_id = 
                                case
                                    when input.year >= 2026 then (input.year::text || '-' || input.mlb_id::text)
                                    else (input.year::text || '-' || dim_player_id_map.bref_id)
                                end
                            AND dim_card.showdown_set = %s
                    """)
                    results = self.execute_query(query=query, filter_values=(mlb_api_ids, years, showdown_set))

            cards_by_player_id = {}
            for row in results:
                player_id = row['player_id']
                card_data = row['card_data']
                card = None
                if card_data is not None:
                    card = ShowdownPlayerCard(**card_data)
                cards_by_player_id[player_id] = card
            return cards_by_player_id
                    
        except Exception as e:
            print("Error fetching cards for player IDs:", e)
            traceback.print_exc()
            return {}

    @staticmethod
    def _card_data_select(column: str, strip_diagnostics: bool) -> tuple[sql.Composable, list]:
        """SELECT expression for a `card_data` column, optionally minus the UI-only diagnostic keys.

        Returns the expression plus the filter values it introduces. Those values must be spliced
        into the query's value tuple at the position the expression appears in the statement.
        """
        expression = sql.SQL(column)
        if not strip_diagnostics:
            return expression, []
        return sql.SQL("{column} - %s::text[]").format(column=expression), [CARD_DATA_DIAGNOSTIC_KEYS]

    def fetch_command_out_selection_records(self, years: list[int], player_ids: list[str]) -> list[StoredCardSelectionRecord]:
        """Selection-related fields of stored cards that are, or could be, affected by curated command/out selections.

        Returns cards for the given players (by bref id or 'mlb{mlb_id}'), plus any card stamped with a selection.
        Limited to `years` so the jsonb check doesn't scan every archived card.

        Args:
            years: Card years to check.
            player_ids: Player ids referenced by the selections.
        """
        if self.connection is None or len(years) == 0:
            return []

        query = sql.SQL("""
            SELECT
                cards.card_id,
                cards.bref_id,
                cards.mlb_id,
                cards.year,
                cards.showdown_set,
                cards.player_type,
                dim.card_data -> 'command_out_selection' ->> 'key' AS selection_key,
                dim.card_data ->> 'command_out_selection_fingerprint' AS selection_fingerprint,
                dim.card_data ->> 'selected_command_outs' AS selected_command_outs
            FROM card_bot AS cards
            JOIN internal.dim_card AS dim ON dim.id = cards.card_id
            WHERE cards.year = ANY(%s)
              AND cards.is_two_way_card IS NOT TRUE
              AND (
                cards.bref_id = ANY(%s)
                OR ('mlb' || cards.mlb_id::text) = ANY(%s)
                OR dim.card_data ? 'command_out_selection'
              )
        """)
        rows = self.execute_query(query=query, filter_values=(years, player_ids, player_ids))
        return [StoredCardSelectionRecord(**row) for row in rows]

    def fetch_season_card_pool(self, year: int, set: Set, strip_diagnostics: bool = True) -> tuple[dict[str, ShowdownPlayerCard], dict[str, str], dict[str, tuple[list[str], dict[str, int]]]]:
        """Every pre-built bot card for a season/set, keyed by archive player id ('{year}-{bref_id}'),
        plus a second map from each card's own computed `ShowdownPlayerCard.id` to the `card_bot.card_id`
        it's actually archived under, plus a third map from archive player id to that player's
        `(team_id_list, team_games_played_dict)` - the chronological club history the in-sim trade
        deadline (`enable_trade_deadline`) reads. The history map only carries multi-team players;
        single-club and history-less rows are omitted.

        Those two ids are built by unrelated formulas (`card_id` prefers `mlb_id` over `bref_id`,
        omits the set's `expansion`, and lowercases everything - see `build_card_bot_view`) and
        essentially never match, so a caller that needs to fetch this exact card back by id later
        (e.g. linking a sim statline to its real card) has to carry the archive's own id forward
        rather than recomputing it from the card's fields.

        One joined round trip: `card_bot` supplies the year/set index plus the archive id, `dim_card`
        the payload. Projecting to those columns is the point - `SELECT *` on `card_bot` moves ~60
        wide columns per row and measured ~25x slower than this for the same result set.

        The filter/sort runs in a MATERIALIZED CTE against `card_bot` alone, answered by
        `idx_card_bot_year_set` without touching a heap page - `dim_card` is only joined in
        afterward, once the small ordered id list already exists. Doing the sort before the join
        keeps the wide `card_data` jsonb (~10KB/card even with diagnostics stripped) out of the
        sort step; sorting the joined rows forces an external disk sort since a season's payload
        (~15MB) is several times work_mem.

        The ORDER BY is load-bearing, not cosmetic. Callers feed the cards dict straight into roster
        construction, which walks it in insertion order, so the dict must be built best-first.
        `seq` is assigned once in the CTE and the rows are re-ordered by it in Python: the nested
        loop over the CTE happens to emit rows in `seq` order already, but that isn't guaranteed,
        and asking the server to `ORDER BY seq` re-introduces exactly the wide-row disk sort the
        CTE exists to avoid (measured 1.6s of the query's 1.8s on the archive DB). Sorting ~1.5K
        ints client-side is free.
        """

        if self.connection is None:
            print("No database connection available for fetching a season card pool.")
            return {}, {}, {}

        card_data_expression, values = self._card_data_select("dim.card_data", strip_diagnostics)
        # EVERY REAL GAME A PLAYER PLAYED - ~83% OF A CARD'S `stats` AND UNREAD BY A REGULAR-SEASON
        # CARD (`StatsPeriodType.stats_dict_key` IS None). DROPPED SERVER-SIDE SO IT'S NEVER DECODED.
        card_data_expression = sql.SQL("({expression}) #- '{{stats,game_logs}}' #- '{{stats,postseason_game_logs}}'").format(
            expression=card_data_expression,
        )
        query = sql.SQL("""
            WITH pool AS MATERIALIZED (
                SELECT
                    id AS player_id,
                    card_id,
                    team_id_list,
                    team_games_played_dict,
                    row_number() OVER (ORDER BY points DESC NULLS LAST, bref_id, year) AS seq
                FROM card_bot
                WHERE year = %s AND showdown_set = %s AND is_two_way_card IS NOT TRUE
            )
            SELECT pool.seq, pool.player_id, pool.card_id, pool.team_id_list, pool.team_games_played_dict, {card_data} AS card_data
            FROM pool
            JOIN internal.dim_card dim ON dim.id = pool.card_id
        """).format(card_data=card_data_expression)
        values = [int(year), set.value if isinstance(set, Set) else str(set)] + values

        cards: dict[str, ShowdownPlayerCard] = {}
        archive_card_ids: dict[str, str] = {}
        team_history: dict[str, tuple[list[str], dict[str, int]]] = {}
        try:
            # CARDS ARE BUILT A BATCH AT A TIME AS ROWS DECODE, THEN PUT IN `seq` ORDER - HOLDING
            # EVERY DECODED ROW AT ONCE LEFT ~90 MB OF FRAGMENTED HEAP BEHIND AFTER THE LOAD.
            built: list[tuple[int, str, str, ShowdownPlayerCard]] = []
            for batch in self.iter_query_batches(query=query, filter_values=tuple(values)):
                for row in batch:
                    if not row.get('card_data'):
                        continue
                    player_id = str(row['player_id'])
                    built.append((row['seq'], player_id, str(row['card_id']), ShowdownPlayerCard(**row['card_data'])))

                    team_id_list = row.get('team_id_list') or []
                    if len(team_id_list) > 1:
                        games_dict = row.get('team_games_played_dict')
                        if isinstance(games_dict, str):
                            games_dict = json.loads(games_dict) if games_dict else {}
                        team_history[player_id] = (
                            list(team_id_list),
                            {str(k): int(v) for k, v in (games_dict or {}).items()},
                        )

            for _, player_id, card_id, card in sorted(built, key=lambda entry: entry[0]):
                cards[player_id] = card
                archive_card_ids[card.id] = card_id
        except Exception as e:
            print("Error fetching season card pool:", e)
            traceback.print_exc()

        return cards, archive_card_ids, team_history

    def fetch_archive_playing_time(self, year_list: list[int]) -> list[ArchivePlayingTime]:
        """Playing-time projection of the season archive, for cheaply deciding which players matter."""

        query = sql.SQL("SELECT id, player_type, pa, ip FROM {table} WHERE year IN %s AND historical_date IS NULL") \
                    .format(table=sql.Identifier("player_season_stats"))
        return [ArchivePlayingTime(**row) for row in self.execute_query(query=query, filter_values=(tuple(year_list),))]

    # Full card JSON for a release card (alias `rc`). Newer snapshots embed it; older ones are
    # card_bot rows whose `card_id` points at the archived card in dim_card.
    _RELEASE_CARD_DATA_FROM = """internal.release_cards rc
        LEFT JOIN internal.dim_card d ON rc.card_snapshot->'card_data' IS NULL AND d.id = rc.card_snapshot->>'card_id'"""
    _RELEASE_CARD_DATA_COLUMN = "COALESCE(rc.card_snapshot->'card_data', d.card_data)"

    def fetch_cards_for_roster_slots(self, slots: list, strip_diagnostics: bool = False, split_two_way_sides: bool = True) -> dict[str, ShowdownPlayerCard]:
        """Fetch full card data for team_builder roster slots across card sources.

        Args:
          slots: TeamRosterSlot objects (or dicts) with `card_id` and `card_source` ("BOT", "WOTC", "CUSTOM", "RELEASE").
          strip_diagnostics: Drop `CARD_DATA_DIAGNOSTIC_KEYS` from the payload. Safe for consumers that
            never render the card-detail UI (the simulation); leave off when the card is served to it.
          split_two_way_sides: Give a two-way card's slot the side it plays (below). Off for callers that
            keep the card whole, like a release edition, which holds the two-way card as one card.

        Returns:
          Dict keyed by card_id with hydrated ShowdownPlayerCard values. Card ids that can't be resolved are omitted.
          A two-way card's slot gets the side it plays (see TwoWayCardId): the hitting slot the hitter
          card without its pitching half, the pitching slot the nested pitcher card, so a roster (and the
          sim) sees two ordinary one-role cards.
        """

        if self.connection is None:
            print("No database connection available for fetching cards for roster slots.")
            return {}

        ids_by_source: dict[str, list[str]] = {}
        for slot in slots:
            card_id = slot.get('card_id') if isinstance(slot, dict) else slot.card_id
            source = slot.get('card_source') if isinstance(slot, dict) else slot.card_source
            source = str(source.value if hasattr(source, 'value') else source).upper()
            ids_by_source.setdefault(source, []).append(str(card_id))
        # BOT TWO-WAY SIDES ARE ARCHIVED ONCE, UNDER THE HITTING SIDE'S ID
        requested_bot_ids = ids_by_source.get('BOT', [])
        if requested_bot_ids:
            ids_by_source['BOT'] = list(dict.fromkeys(TwoWayCardId.archive_id(card_id) for card_id in requested_bot_ids))

        cards: dict[str, ShowdownPlayerCard] = {}
        try:
            for source, card_ids in ids_by_source.items():
                match source:
                    case 'BOT':
                        table, id_column, data_column = "internal.dim_card", "id", "card_data"
                    case 'WOTC':
                        table, id_column, data_column = "card_wotc", "card_id", "card_data"
                    case 'CUSTOM':
                        table, id_column, data_column = "internal.log_custom_card_bot", "id::text", "card_result"
                    case 'RELEASE':
                        table, id_column, data_column = self._RELEASE_CARD_DATA_FROM, "rc.id::text", self._RELEASE_CARD_DATA_COLUMN
                    case _:
                        continue

                card_data_expression, values = self._card_data_select(data_column, strip_diagnostics)
                query = sql.SQL("SELECT {id_column} AS id, {card_data} AS card_data FROM {table} WHERE {id_column} = ANY(%s)").format(
                    id_column=sql.SQL(id_column),
                    card_data=card_data_expression,
                    table=sql.SQL(table),
                )
                for row in (self.execute_query(query=query, filter_values=tuple(values + [card_ids])) or []):
                    card_data = row.get('card_data')
                    if card_data:
                        cards[str(row['id'])] = ShowdownPlayerCard(**card_data)
        except Exception as e:
            print("Error fetching cards for roster slots:", e)
            traceback.print_exc()

        if not split_two_way_sides:
            for card_id in requested_bot_ids:
                archive_id = TwoWayCardId.archive_id(card_id)
                if card_id != archive_id and archive_id in cards:
                    cards[card_id] = cards[archive_id]
            return cards

        # READ EVERY WHOLE TWO-WAY CARD FIRST: THE HITTING SIDE'S ID IS ALSO THE ARCHIVE ID IT REPLACES
        two_way_cards = {card_id: cards.get(TwoWayCardId.archive_id(card_id)) for card_id in requested_bot_ids if TwoWayCardId.side(card_id)}
        for card_id, two_way_card in two_way_cards.items():
            side = TwoWayCardId.side(card_id)
            if two_way_card is None or not two_way_card.is_two_way:
                continue
            if side == PlayerType.PITCHER:
                cards[card_id] = two_way_card.two_way
            else:
                cards[card_id] = two_way_card.model_copy(update={'two_way': None, 'total_points': None})
        return cards

    def add_showdown_cards_to_mlb_api_roster(self, roster: Roster, showdown_set: Set, season: int, sport_id: int, team_abbr: Optional[str] = None) -> Roster:
        """Fetch card data for a list of MLB API roster data from the dim_card table."""
        
        if self.connection is None:
            print("No database connection available for fetching cards for MLB API roster.")
            return roster
        
        # Validations
        if type(showdown_set) == str:
            try:
                showdown_set = Set(showdown_set)
            except ValueError:
                print(f"Invalid showdown set '{showdown_set}' provided. Defaulting to '2000'.")
                showdown_set = Set._2000
        
        if type(season) == str:
            try:
                season = int(season)
            except ValueError:
                print(f"Invalid season '{season}' provided. No Showdown card data will be added to roster.")
                return roster
            
        if type(sport_id) in [str, int]:
            try:
                sport_id = int(sport_id)
                sport_id = SportEnum(sport_id)
            except ValueError:
                print(f"Invalid sport_id '{sport_id}' provided. No Showdown card data will be added to roster.")
                return roster

        try:
            # In certain scenarios, use prior season's showdown set for card data (ex: WBC in early 2024 before 2024 season)
            # Cases:
            #   - For MLB Sport, use prior season's stats until May 1st
            #   - For International Sport, use prior season's stats
            year = season
            showdown_card_data: dict[str, ShowdownPlayerCard] = {}
            match sport_id:
                case SportEnum.INTERNATIONAL:
                    year = season - 1
                    showdown_card_data = self.fetch_wbc_roster_cards(showdown_set=showdown_set, wbc_season=season, wbc_team_id=roster.team_id)
                case SportEnum.MLB:
                    current_date = datetime.now().date()
                    if current_date < datetime(season, 5, 1).date():
                        year = season - 1
                    mlb_player_ids = [f"{year}-{slot.person.id}" for slot in roster.roster]
                    showdown_card_data = self.fetch_cards_for_player_ids(player_ids=mlb_player_ids, showdown_set=showdown_set, source=Datasource.MLB_API)

            if len(showdown_card_data) == 0:
                print("No showdown card data found for MLB API roster.")
                return roster

            # ADD CARD DATA TO ROSTER
            for roster_slot in roster.roster:
                player_id = roster_slot.person.id
                card = showdown_card_data.get(f"{year}-{player_id}")

                wbc_team: WBCTeam = None
                wbc_year: int = None
                if team_abbr and sport_id == SportEnum.INTERNATIONAL:
                    try:
                        wbc_team = WBCTeam(team_abbr)
                        wbc_year = season
                    except:
                        print(f"Invalid WBC team abbreviation '{team_abbr}' provided. No WBC team data will be added to cards.")

                # If no card, fill in with replacement player data based on limited info from the roster slot
                if card is None:
                    try: showdown_position = Position(roster_slot.position.abbreviation.upper())
                    except: showdown_position = None
                    card = ShowdownPlayerCard.replacement_level(
                        name=roster_slot.person.full_name,
                        year=year,
                        set=showdown_set,
                        player_type="PITCHER" if roster_slot.is_pitcher else "HITTER",
                        position=showdown_position,
                        wbc_team=wbc_team,
                        wbc_year=wbc_year,
                        image={
                            "edition": Edition.WBC if wbc_team else Edition.NONE,
                            "special_edition": SpecialEdition.WBC,
                        },
                    )

                # POST PROCESSING APPLIED TO ALL CARDS (BOTH REAL AND REPLACEMENT)
                if sport_id == SportEnum.INTERNATIONAL:
                    card.image.add_one_to_set_year = True
                    card.image.stat_highlights_type = StatHighlightsType.NONE

                roster_slot.person.showdown_card_data = card
                roster_slot.person.points = card.points

            return roster
        
        except Exception as e:
            print("Error fetching cards for MLB API roster:", e)
            traceback.print_exc()
            return roster

    @staticmethod
    def apply_points_to_standing(standing: Standings, points_by_team_id: dict[int, int]) -> None:
        """Set each club's `showdown_points`, ordering by points while no games have been played."""
        for record in standing.team_records:
            record.showdown_points = points_by_team_id.get(record.team.id, 0)
        if all(record.league_record.wins == 0 and record.league_record.losses == 0 for record in standing.team_records):
            standing.team_records.sort(key=lambda r: r.showdown_points, reverse=True)

    def add_points_to_mlb_api_standings(self, standings: List[Standings], showdown_set: str) -> List[Standings]:
        """Fetch aggregated points data per team from the proper table.
        
        Args:
            standings: List of Standings objects to add points data to.
            showdown_set: Showdown set to filter card data by (ex: '2000', '2001', etc.)
        
        Returns:
            List of Standings objects with points data added to each team.
        """

        if self.connection is None:
            print("No database connection available for fetching points for MLB API standings.")
            return standings
        
        try:
            for standing in standings:
                match standing.league.abbreviation:
                    case 'WBC':
                        query = sql.SQL("""
                            SELECT 
                                wbc_team_id AS team_id,
                                SUM(points) AS total_points
                            FROM card_wbc
                            WHERE wbc_team_id IS NOT NULL and wbc_season = %s and showdown_set = %s
                            GROUP BY wbc_team_id
                        """)
                        filter_values = (standing.league.season, showdown_set)
                    case _:
                        query = sql.SQL("""
                            with 

                            latest_rosters as (

                                select
                                    team_id,
                                    player_id,
                                    season
                                from internal.dim_roster_history
                                where 
                                    snapshot_date = (select max(snapshot_date) from internal.dim_roster_history where season = %s)
                                    and season = %s
                                    and status in (
                                        'Active'
                                    )

                            )
                            select 
                                latest_rosters.team_id::int as team_id,
                                sum(cards.points) as total_points
                            from latest_rosters
                            left join card_bot as cards
                                on cards.mlb_id::text = latest_rosters.player_id
                                and cards.year + %s = latest_rosters.season
                                and cards.showdown_set = %s
                                and cards.is_two_way_card IS NOT TRUE
                            group by 1
                        """)
                        current_year = datetime.now().year
                        current_month = datetime.now().month
                        try:
                            season_int = int(standing.league.season)
                        except ValueError:
                            season_int = datetime.now().year
                        season_offset = 1 if season_int == current_year and standing.league.sport.id == 1 and current_month < 5 else 0
                        filter_values = (standing.league.season, standing.league.season, season_offset, showdown_set)
                
                results = self.execute_query(query=query, filter_values=filter_values)

                # Pre-2025 seasons have no internal.dim_roster_history snapshots, so the query
                # above comes back empty. Fall back to the pre-processed historical rosters
                # (internal.dim_historical_roster, populated by `showdown_bot teams build-historical`),
                # pricing them the same way _HISTORICAL_TEAM_SUMMARY_SELECT does: bench slots
                # discounted by _HISTORICAL_BENCH_PTS_MULTIPLIER, card year rolled back before May 1st.
                if not results and standing.league.abbreviation != 'WBC':
                    sport_id = standing.league.sport.id if standing.league.sport else 1
                    historical_query = sql.SQL(f"""
                        SELECT
                            r.team_id::int AS team_id,
                            COALESCE(SUM(
                                CASE
                                    WHEN r.roster_position = 'BE'
                                    THEN COALESCE(cb.points, 0) * {self._HISTORICAL_BENCH_PTS_MULTIPLIER}
                                    ELSE COALESCE(cb.points, 0)
                                END
                            ), 0)::int AS total_points
                        FROM internal.dim_historical_roster r
                        LEFT JOIN LATERAL (
                            SELECT points FROM card_bot
                            WHERE mlb_id = r.mlb_id
                                AND player_type = r.player_type
                                AND year = CASE WHEN CURRENT_DATE < make_date(r.season, 5, 1) THEN r.season - 1 ELSE r.season END
                                AND showdown_set = %s
                                AND is_two_way_card IS NOT TRUE
                            LIMIT 1
                        ) cb ON TRUE
                        WHERE r.season = %s AND r.sport_id = %s
                        GROUP BY r.team_id
                    """)
                    results = self.execute_query(
                        query=historical_query,
                        filter_values=(showdown_set, standing.league.season, sport_id),
                    )

                self.apply_points_to_standing(standing, {row['team_id']: row['total_points'] for row in results})

            return standings
        
        except Exception as e:
            print("Error fetching points for MLB API standings:", e)
            traceback.print_exc()
            return standings

    @staticmethod
    def _wbc_row_to_explore_record(row: dict) -> ExploreDataRecord:
        """Adapt a card_wbc row into an ExploreDataRecord.

        card_wbc doesn't carry the primary/secondary position breakdown or the
        team-history columns that the card_bot materialized view does, so those are
        backfilled with best-effort defaults before construction.
        """
        row = dict(row)
        row.setdefault('primary_positions', row.get('positions_list') or [])
        row.setdefault('secondary_positions', [])
        row.setdefault('team_id_list', [row['team_id']] if row.get('team_id') else [])
        row.setdefault('team_games_played_dict', {})
        row.setdefault('updated_at', row.get('modified_date'))
        return ExploreDataRecord(**row)

    # Players on a team's Active list in the season's most recent dim_roster_history snapshot.
    # Params: (season, season, team_id as text).
    _LATEST_ACTIVE_ROSTER_CTE = """
        WITH latest_roster AS (
            SELECT player_id, full_name
            FROM internal.dim_roster_history
            WHERE snapshot_date = (SELECT MAX(snapshot_date) FROM internal.dim_roster_history WHERE season = %s)
                AND season = %s
                AND team_id = %s
                AND status = 'Active'
        )
    """

    @staticmethod
    def _season_card_year(season: int) -> int:
        """For MLB seasons before May 1st, cards are still built from the prior year's stats."""
        return season - 1 if datetime.now().date() < datetime(season, 5, 1).date() else season

    def fetch_active_roster_players_without_cards(self, season: int, showdown_set: str, team_id: int) -> list[str]:
        """Names of players on the team's latest Active roster snapshot with no card_bot card for the set.

        Those players are silently absent from fetch_team_season_card_pool's snapshot path, so
        build-historical uses this to explain a short roster. Empty unless the season is still in
        progress, since only an in-progress season's pool is built from snapshots.
        """
        if self.connection is None or not StatsPeriod.is_season_in_progress(season):
            return []
        card_year = self._season_card_year(season)
        query = sql.SQL(self._LATEST_ACTIVE_ROSTER_CTE + """
            SELECT COALESCE(latest_roster.full_name, latest_roster.player_id) AS name
            FROM latest_roster
            WHERE NOT EXISTS (
                SELECT 1 FROM card_bot AS cards
                WHERE cards.mlb_id::text = latest_roster.player_id
                    AND cards.year = %s AND cards.showdown_set = %s
            )
            ORDER BY name
        """)
        rows = self.execute_query(query=query, filter_values=(season, season, str(team_id), card_year, showdown_set))
        return [row['name'] for row in rows]

    def fetch_team_season_card_pool(self, season: int, showdown_set: str, team_id: int, team_abbr: Optional[str] = None, sport_id: int = 1) -> list[ExploreDataRecord]:
        """Fetch card records for every player on a team's roster in a given season.

        Used to construct an on-the-fly team builder Team for an MLB/WBC team.
        Sources, in priority order:
          1. WBC (sport_id 51): card_wbc filtered by wbc_team_id + wbc_season.
          2. MLB season in progress: latest internal.dim_roster_history Active snapshot joined to card_bot.
          3. Finished MLB season: card_bot filtered by the team's bref abbreviation + year -- the whole
             season's pool, with a traded player only on the team he finished with (a card's team_id
             is the player's final team). Also the fallback when an in-progress season has no snapshots.

        Args:
            season: The season (year) of the roster.
            showdown_set: The showdown set to filter cards by (ex: '2000', 'CLASSIC').
            team_id: MLB API team id (or WBC team id for sport_id 51).
            team_abbr: MLB API team abbreviation, used for the historical card_bot path.
            sport_id: MLB API sport id (1 = MLB, 51 = International/WBC).

        Returns:
            List of ExploreDataRecord cards, each tagged with its `.source` ('BOT' or 'WBC').
        """

        if self.connection is None:
            return []

        if SportEnum(sport_id) == SportEnum.INTERNATIONAL:
            query = sql.SQL("""
                SELECT *, 'WBC' AS source
                FROM card_wbc
                WHERE wbc_team_id = %s AND wbc_season = %s AND showdown_set = %s
            """)
            rows = self.execute_query(query=query, filter_values=(team_id, season, showdown_set))
            return [self._wbc_row_to_explore_record(row) for row in rows]

        # The latest snapshot is only "the roster" while the season is live -- once it's over, it
        # would drop everyone who left mid-season. Without team_abbr it's the only path available.
        if StatsPeriod.is_season_in_progress(season) or not team_abbr:
            roster_history_query = sql.SQL(self._LATEST_ACTIVE_ROSTER_CTE + """
                SELECT cards.*, 'BOT' AS source
                FROM card_bot AS cards
                JOIN latest_roster ON cards.mlb_id::text = latest_roster.player_id
                WHERE cards.year = %s AND cards.showdown_set = %s AND cards.is_two_way_card IS NOT TRUE
            """)
            rows = self.execute_query(
                query=roster_history_query,
                filter_values=(season, season, str(team_id), self._season_card_year(season), showdown_set),
            )
            if rows or not team_abbr:
                return [ExploreDataRecord(**row) for row in rows]

        # Card team assignment: finished seasons, or an in-progress season with no snapshots yet.
        # The MLB API reports a franchise's modern abbreviation for every season, but the archive
        # stores the era-correct one (1998 Tampa Bay is TBD, not TBR), so resolve backwards first.
        bref_team = Team.map_from_mlb_api_team(team_abbr, year=season).for_year(season)
        if bref_team in (Team.MLB, Team.MILB):
            return []
        historical_query = sql.SQL("""
            SELECT cards.*, 'BOT' AS source
            FROM card_bot AS cards
            WHERE 
                cards.is_two_way_card IS NOT TRUE
                AND cards.team_id = %s 
                AND cards.year = %s 
                AND cards.showdown_set = %s
        """)
        rows = self.execute_query(query=historical_query, filter_values=(bref_team.value, season, showdown_set))
        return [ExploreDataRecord(**row) for row in rows]

    # ------------------------------------------------------------------------
    # ALL-STAR GAME ROSTERS
    # ------------------------------------------------------------------------

    def build_asg_roster_table(self) -> None:
        """Create internal.asg_roster — a lookup of All-Star Game participants by season/league.

        One row per participant, capturing the real starting lineup positions, batting order,
        and starting pitcher (populated on demand by scripts/build_asg_roster.py from the MLB
        Stats API). Read at request time to build a read-only Showdown team, mirroring the
        dim_roster_history pattern.
        """
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS internal;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.asg_roster (
                    season              INT     NOT NULL,
                    sport_id            INT     NOT NULL DEFAULT 1,
                    league              VARCHAR(4) NOT NULL,
                    mlb_id              INT     NOT NULL,
                    player_name         TEXT,
                    position            VARCHAR(4),
                    batting_order       INT,
                    is_starter          BOOLEAN NOT NULL DEFAULT FALSE,
                    is_starting_pitcher BOOLEAN NOT NULL DEFAULT FALSE,
                    updated_at          TIMESTAMPTZ DEFAULT NOW(),
                    PRIMARY KEY (season, league, mlb_id)
                );
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_asg_roster_season_league
                    ON internal.asg_roster (season, league);
            """)

    def upsert_asg_roster_rows(self, season: int, sport_id: int, rows: list[dict]) -> int:
        """Replace all ASG roster rows for a season with `rows`. Returns the number inserted.

        Each row: {league, mlb_id, player_name, position, batting_order, is_starter, is_starting_pitcher}.
        """
        if not self.connection or not rows:
            return 0
        with self.connection.cursor() as cur:
            cur.execute("DELETE FROM internal.asg_roster WHERE season = %s AND sport_id = %s", (season, sport_id))
            values = [
                (
                    season, sport_id, r['league'], r['mlb_id'], r.get('player_name'),
                    r.get('position'), r.get('batting_order'),
                    bool(r.get('is_starter', False)), bool(r.get('is_starting_pitcher', False)),
                )
                for r in rows
            ]
            cur.executemany(
                """
                INSERT INTO internal.asg_roster
                    (season, sport_id, league, mlb_id, player_name, position,
                     batting_order, is_starter, is_starting_pitcher)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (season, league, mlb_id) DO UPDATE SET
                    player_name = EXCLUDED.player_name,
                    position = EXCLUDED.position,
                    batting_order = EXCLUDED.batting_order,
                    is_starter = EXCLUDED.is_starter,
                    is_starting_pitcher = EXCLUDED.is_starting_pitcher,
                    updated_at = NOW()
                """,
                values,
            )
        return len(values)

    def fetch_asg_seasons(self) -> list[dict]:
        """Return the distinct (season, league) pairs that have ASG roster data, newest first."""
        if not self.connection:
            return []
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT DISTINCT season, league
                FROM internal.asg_roster
                ORDER BY season DESC, league ASC
            """)
            return [dict(r) for r in cur.fetchall()]

    def fetch_asg_roster(self, season: int, league: str, sport_id: int = 1) -> list[dict]:
        """Return the stored ASG participant metadata rows for one season/league team."""
        if not self.connection:
            return []
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT mlb_id, player_name, position, batting_order, is_starter, is_starting_pitcher
                FROM internal.asg_roster
                WHERE season = %s AND league = %s AND sport_id = %s
                """,
                (season, league, sport_id),
            )
            return [dict(r) for r in cur.fetchall()]

    def fetch_card_bot_records_for_mlb_ids(self, mlb_ids: list[int], card_year: int, showdown_set: str) -> list[ExploreDataRecord]:
        """card_bot records for a list of players in one card year and set.

        A two-way player comes back twice (hitter and pitcher), and a player with no card that
        year is simply absent.
        """
        if self.connection is None or not mlb_ids:
            return []
        query = sql.SQL("""
            SELECT cards.*, 'BOT' AS source
            FROM card_bot AS cards
            WHERE cards.mlb_id IN %s AND cards.year = %s AND cards.showdown_set = %s AND cards.is_two_way_card IS NOT TRUE
        """)
        rows = self.execute_query(query=query, filter_values=(tuple(mlb_ids), card_year, showdown_set))
        return [ExploreDataRecord(**row) for row in rows] if rows else []

    def fetch_asg_card_pool(self, season: int, showdown_set: str, league: str, sport_id: int = 1) -> tuple[list[ExploreDataRecord], list[dict]]:
        """Fetch the ASG team's participant cards plus their stored starter/position metadata.

        Returns (cards, meta_rows). `cards` are card_bot ExploreDataRecords for the participants;
        `meta_rows` are the internal.asg_roster rows (keyed by mlb_id) so the caller can build the
        forced-position / batting-order / starting-pitcher overrides for RosterToTeamConverter.
        """
        if self.connection is None:
            return [], []
        meta_rows = self.fetch_asg_roster(season, league, sport_id)
        if not meta_rows:
            return [], []
        mlb_ids = [r['mlb_id'] for r in meta_rows if r.get('mlb_id') is not None]
        if not mlb_ids:
            return [], meta_rows
        cards = self.fetch_card_bot_records_for_mlb_ids(mlb_ids=mlb_ids, card_year=self._season_card_year(season), showdown_set=showdown_set)
        return cards, meta_rows

    # ------------------------------------------------------------------------
    # HISTORICAL TEAMS (PRE-PROCESSED ROSTER SLOTS)
    # ------------------------------------------------------------------------

    def build_historical_team_tables(self) -> None:
        """Create internal.dim_historical_team and internal.dim_historical_roster.

        A parent/bridge pair deliberately shaped like internal.user_teams +
        internal.user_team_roster, so the same summary-query machinery works for both.
        The bridge stores the *pre-computed* roster slot for each player, keyed by
        (mlb_id, player_type) rather than card_id — that is what makes it set-agnostic,
        since the underlying playing time is identical across Showdown sets. player_type
        keeps a two-way player's pitching and hitting slots as two distinct rows. The card
        for a given set is resolved at request time by joining (mlb_id, player_type) -> card_bot.

        Populated by `showdown_bot teams build-historical`.
        """
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS internal;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.dim_historical_team (
                    season          INT  NOT NULL,
                    sport_id        INT  NOT NULL DEFAULT 1,
                    team_id         INT  NOT NULL,
                    abbreviation    TEXT,
                    name            TEXT,
                    bref_team_id    TEXT,
                    league_id       INT,
                    league_name     TEXT,
                    division_name   TEXT,
                    primary_color   TEXT,
                    secondary_color TEXT,
                    roster_count    INT  NOT NULL DEFAULT 0,
                    updated_at      TIMESTAMPTZ DEFAULT NOW(),
                    PRIMARY KEY (season, sport_id, team_id)
                );
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_dim_historical_team_season
                    ON internal.dim_historical_team (season DESC);
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_dim_historical_team_abbr
                    ON internal.dim_historical_team (abbreviation);
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.dim_historical_roster (
                    season          INT NOT NULL,
                    sport_id        INT NOT NULL DEFAULT 1,
                    team_id         INT NOT NULL,
                    mlb_id          INT NOT NULL,
                    player_type     VARCHAR(8) NOT NULL DEFAULT 'HITTER',
                    player_name     TEXT,
                    roster_position VARCHAR(4),
                    batting_order   INT,
                    slot_order      INT NOT NULL DEFAULT 0,
                    updated_at      TIMESTAMPTZ DEFAULT NOW(),
                    PRIMARY KEY (season, sport_id, team_id, mlb_id, player_type)
                );
            """)
            # Migration for tables created before player_type joined the key. A two-way player
            # (e.g. Ohtani) holds two roster slots under one mlb_id — a pitching slot and a
            # hitting slot — so mlb_id alone can't be the key without one slot clobbering the other.
            cur.execute("""
                ALTER TABLE internal.dim_historical_roster
                    ADD COLUMN IF NOT EXISTS player_type VARCHAR(8);
            """)
            cur.execute("""
                UPDATE internal.dim_historical_roster
                SET player_type = CASE
                    WHEN roster_position IN ('RP', 'CL') OR roster_position LIKE 'SP%' THEN 'PITCHER'
                    ELSE 'HITTER'
                END
                WHERE player_type IS NULL;
            """)
            cur.execute("ALTER TABLE internal.dim_historical_roster ALTER COLUMN player_type SET DEFAULT 'HITTER';")
            cur.execute("ALTER TABLE internal.dim_historical_roster ALTER COLUMN player_type SET NOT NULL;")
            cur.execute("ALTER TABLE internal.dim_historical_roster DROP CONSTRAINT IF EXISTS dim_historical_roster_pkey;")
            cur.execute("""
                ALTER TABLE internal.dim_historical_roster
                    ADD CONSTRAINT dim_historical_roster_pkey
                    PRIMARY KEY (season, sport_id, team_id, mlb_id, player_type);
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_dim_historical_roster_team
                    ON internal.dim_historical_roster (season, sport_id, team_id);
            """)
        # The summary/pool queries below join mlb_id -> card_bot for a given year + set;
        # without this index every shelf request seq-scans a multi-GB table. Built
        # CONCURRENTLY so card uploads aren't blocked while it builds — that requires running
        # outside a transaction, which holds because the pool sets autocommit. A CONCURRENTLY
        # build that fails leaves an INVALID index behind; drop it and rerun.
        try:
            with self.connection.cursor() as cur:
                cur.execute("""
                    CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_card_bot_mlb_year_set
                        ON card_bot (mlb_id, year, showdown_set);
                """)
        except Exception as e:
            print(f"Skipped idx_card_bot_mlb_year_set: {e}")

        # fetch_season_card_pool filters on (year, showdown_set) alone (no mlb_id), so it can't
        # use idx_card_bot_mlb_year_set as a real range scan - Postgres ends up walking the whole
        # index checking the condition per entry instead of seeking. This index leads with the
        # columns that query actually filters on, with the small archive-id/order-by columns
        # included so the season-pool lookup is answered from the index alone.
        try:
            with self.connection.cursor() as cur:
                cur.execute("""
                    CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_card_bot_year_set
                        ON card_bot (year, showdown_set)
                        INCLUDE (id, card_id, points, bref_id);
                """)
        except Exception as e:
            print(f"Skipped idx_card_bot_year_set: {e}")

    def upsert_historical_team(self, team: dict) -> None:
        """Upsert one identity row into internal.dim_historical_team.

        `team` keys: season, sport_id, team_id, abbreviation, name, bref_team_id,
        league_id, league_name, division_name, primary_color, secondary_color, roster_count.
        """
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute(
                """
                INSERT INTO internal.dim_historical_team
                    (season, sport_id, team_id, abbreviation, name, bref_team_id,
                     league_id, league_name, division_name, primary_color, secondary_color, roster_count)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (season, sport_id, team_id) DO UPDATE SET
                    abbreviation = EXCLUDED.abbreviation,
                    name = EXCLUDED.name,
                    bref_team_id = EXCLUDED.bref_team_id,
                    league_id = EXCLUDED.league_id,
                    league_name = EXCLUDED.league_name,
                    division_name = EXCLUDED.division_name,
                    primary_color = EXCLUDED.primary_color,
                    secondary_color = EXCLUDED.secondary_color,
                    roster_count = EXCLUDED.roster_count,
                    updated_at = NOW()
                """,
                (
                    team['season'], team.get('sport_id', 1), team['team_id'],
                    team.get('abbreviation'), team.get('name'), team.get('bref_team_id'),
                    team.get('league_id'), team.get('league_name'), team.get('division_name'),
                    team.get('primary_color'), team.get('secondary_color'), team.get('roster_count', 0),
                ),
            )

    def upsert_historical_roster_rows(self, season: int, sport_id: int, team_id: int, rows: list[dict]) -> int:
        """Replace a team's stored roster slots with `rows`. Returns the number written.

        Each row: {mlb_id, player_type, player_name, roster_position, batting_order, slot_order}.
        `player_type` ('HITTER'/'PITCHER') is part of the key so a two-way player's pitching
        and hitting slots are stored as two distinct rows rather than colliding on mlb_id.
        """
        if not self.connection:
            return 0
        with self.connection.cursor() as cur:
            cur.execute(
                "DELETE FROM internal.dim_historical_roster WHERE season = %s AND sport_id = %s AND team_id = %s",
                (season, sport_id, team_id),
            )
            if not rows:
                return 0
            values = [
                (
                    season, sport_id, team_id, r['mlb_id'], (r.get('player_type') or 'HITTER'),
                    r.get('player_name'), r.get('roster_position'), r.get('batting_order'), r.get('slot_order', i),
                )
                for i, r in enumerate(rows)
            ]
            cur.executemany(
                """
                INSERT INTO internal.dim_historical_roster
                    (season, sport_id, team_id, mlb_id, player_type, player_name, roster_position, batting_order, slot_order)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (season, sport_id, team_id, mlb_id, player_type) DO UPDATE SET
                    player_name = EXCLUDED.player_name,
                    roster_position = EXCLUDED.roster_position,
                    batting_order = EXCLUDED.batting_order,
                    slot_order = EXCLUDED.slot_order,
                    updated_at = NOW()
                """,
                values,
            )
        return len(values)

    # Lightweight per-team summary for the Historical tab shelves — the historical
    # analogue of _TEAM_SUMMARY_SELECT. Points and the top-3 player refs are computed
    # here rather than stored, because both are set-specific: `showdown_set` is a
    # parameter, so the same stored roster yields correct numbers for every set and
    # can never go stale when cards are rebuilt. The card year is resolved per row —
    # before May 1st a season's cards are still built from the prior year's stats.
    _HISTORICAL_CARD_YEAR = "CASE WHEN CURRENT_DATE < make_date(t.season, 5, 1) THEN t.season - 1 ELSE t.season END"

    # Historical rosters carry stored 'BE' bench slots but no per-team bench_pts_multiplier
    # column (unlike internal.user_teams). Bench cards are auto-discounted by this factor when
    # summing a team's points, mirroring how the team builder prices its own bench bucket and
    # how _TEAM_SUMMARY_SELECT applies t.bench_pts_multiplier.
    _HISTORICAL_BENCH_PTS_MULTIPLIER = 0.2

    _HISTORICAL_TEAM_SUMMARY_SELECT = f"""
        SELECT
            t.season, t.sport_id, t.team_id,
            t.name, t.abbreviation, t.bref_team_id,
            t.league_id, t.league_name, t.division_name,
            t.primary_color, t.secondary_color, t.updated_at,
            'mlb'::text AS source,
            COUNT(r.mlb_id) AS roster_count,
            COUNT(*) FILTER (WHERE r.roster_position IN ('C','1B','2B','3B','SS','LF','CF','RF','DH')) AS filled_field,
            COUNT(*) FILTER (WHERE r.roster_position ~ '^SP[0-9]')                                    AS filled_starters,
            COUNT(*) FILTER (WHERE r.roster_position IN ('RP','CL'))                                   AS filled_bullpen,
            COUNT(*) FILTER (WHERE r.roster_position = 'BE')                                           AS filled_bench,
            COALESCE(SUM(
                CASE
                    WHEN r.roster_position = 'BE'
                    THEN COALESCE(cb.points, 0) * {_HISTORICAL_BENCH_PTS_MULTIPLIER}
                    ELSE COALESCE(cb.points, 0)
                END
            ), 0)::int AS total_points,
            COALESCE(tp.refs, '[]'::jsonb) AS top_player_refs
        FROM internal.dim_historical_team t
        LEFT JOIN internal.dim_historical_roster r
            ON r.season = t.season AND r.sport_id = t.sport_id AND r.team_id = t.team_id
        LEFT JOIN LATERAL (
            SELECT points FROM card_bot
            WHERE mlb_id = r.mlb_id AND player_type = r.player_type
                AND year = {_HISTORICAL_CARD_YEAR} AND showdown_set = %s AND is_two_way_card IS NOT TRUE
            LIMIT 1
        ) cb ON TRUE
        LEFT JOIN LATERAL (
            SELECT jsonb_agg(
                jsonb_build_object('card_id', x.card_id, 'card_source', 'BOT')
                ORDER BY x.pts DESC
            ) AS refs
            FROM (
                SELECT cbx.card_id, cbx.points AS pts
                FROM internal.dim_historical_roster rr
                JOIN LATERAL (
                    SELECT card_id, points FROM card_bot
                    WHERE mlb_id = rr.mlb_id AND player_type = rr.player_type
                        AND year = {_HISTORICAL_CARD_YEAR} AND showdown_set = %s AND is_two_way_card IS NOT TRUE
                    LIMIT 1
                ) cbx ON TRUE
                WHERE rr.season = t.season AND rr.sport_id = t.sport_id AND rr.team_id = t.team_id
                ORDER BY cbx.points DESC NULLS LAST
                LIMIT 3
            ) x
        ) tp ON TRUE
    """

    def fetch_historical_teams(self, showdown_set: str, season: Optional[int] = None, q: Optional[str] = None,
                               sport_id: int = 1, limit: int = 60, offset: int = 0, sort: str = 'season') -> list[dict]:
        """Return pre-processed historical teams as TeamSummary-shaped rows.

        Ordered newest season first, then by total points descending within each season, so
        each shelf leads with that year's most expensive rosters. Pass `sort='points'` to flip
        that to a single points-descending list across every season (the "See all" grid).

        Args:
            showdown_set: Showdown set the points / top players should be scoped to.
            season: Restrict to one season. Omit to page across all seasons.
            q: Case-insensitive search over team name, abbreviation, and season (all seasons).
            sport_id: MLB API sport id (1 = MLB).
            limit / offset: Pagination over the team rows.
            sort: 'season' (default) or 'points'.
        """
        if not self.connection:
            return []
        conditions = ["t.sport_id = %s", "t.roster_count > 0"]
        # The two %s in the summary select (points join, top-3 join) come first.
        params: list = [showdown_set, showdown_set, sport_id]
        if season is not None:
            conditions.append("t.season = %s")
            params.append(season)
        if q:
            conditions.append("(t.name ILIKE %s OR t.abbreviation ILIKE %s OR t.season::text ILIKE %s)")
            like = f"%{q}%"
            params.extend([like, like, like])
        # Newest season first, and the most expensive rosters lead each season's shelf.
        # total_points is set-scoped, so the ordering shifts with the requested set.
        order_clause = (
            "ORDER BY total_points DESC, t.season DESC, t.abbreviation ASC"
            if sort == 'points'
            else "ORDER BY t.season DESC, total_points DESC, t.abbreviation ASC"
        )
        query = self._HISTORICAL_TEAM_SUMMARY_SELECT + f"""
            WHERE {' AND '.join(conditions)}
            GROUP BY t.season, t.sport_id, t.team_id, tp.refs
            {order_clause}
            LIMIT %s OFFSET %s
        """
        params += [limit, offset]
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, params)
            rows = [dict(r) for r in cur.fetchall()]
        return self._serialize_team_summaries(rows)

    def fetch_random_historical_team(self, sport_id: int = 1, season: Optional[int] = None) -> Optional[dict]:
        """One pre-processed historical club at random ({season, sport_id, team_id}), optionally
        from a single season. None when there are none."""
        if not self.connection:
            return None
        rows = self.execute_query(
            """
            SELECT season, sport_id, team_id FROM internal.dim_historical_team
             WHERE sport_id = %(sport_id)s AND roster_count > 0 AND (%(season)s::int IS NULL OR season = %(season)s)
             ORDER BY random() LIMIT 1
            """,
            {'sport_id': sport_id, 'season': season},
        )
        return rows[0] if rows else None

    def fetch_historical_seasons(self, sport_id: int = 1) -> list[dict]:
        """Return {season, team_count} for every season with pre-processed teams, newest first."""
        if not self.connection:
            return []
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT season, COUNT(*)::int AS team_count
                FROM internal.dim_historical_team
                WHERE sport_id = %s AND roster_count > 0
                GROUP BY season
                ORDER BY season DESC
                """,
                (sport_id,),
            )
            return [dict(r) for r in cur.fetchall()]

    def fetch_historical_team(self, season: int, team_id: int, sport_id: int = 1) -> Optional[dict]:
        """Return the stored identity row for one historical team, or None if not pre-processed."""
        if not self.connection:
            return None
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT season, sport_id, team_id, name, abbreviation, bref_team_id,
                       league_id, league_name, division_name, primary_color, secondary_color
                FROM internal.dim_historical_team
                WHERE season = %s AND sport_id = %s AND team_id = %s
                """,
                (season, sport_id, team_id),
            )
            row = cur.fetchone()
            return dict(row) if row else None

    def fetch_historical_team_card_pool(self, season: int, showdown_set: str, team_id: int, sport_id: int = 1) -> tuple[list[ExploreDataRecord], list[dict]]:
        """Fetch the cards for a pre-processed team's stored roster, plus the stored slot rows.

        Returns (cards, meta_rows). `meta_rows` carry the pre-computed roster_position /
        batting_order keyed by (mlb_id, player_type) — a two-way player has one row per type —
        so the caller can rebuild the Team without re-running the playing-time heuristics.
        Empty when the team has not been pre-processed.
        """
        if self.connection is None:
            return [], []
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT mlb_id, player_type, player_name, roster_position, batting_order, slot_order
                FROM internal.dim_historical_roster
                WHERE season = %s AND sport_id = %s AND team_id = %s
                ORDER BY slot_order
                """,
                (season, sport_id, team_id),
            )
            meta_rows = [dict(r) for r in cur.fetchall()]
        if not meta_rows:
            return [], []
        mlb_ids = [r['mlb_id'] for r in meta_rows if r.get('mlb_id') is not None]
        if not mlb_ids:
            return [], meta_rows
        cards = self.fetch_card_bot_records_for_mlb_ids(mlb_ids=mlb_ids, card_year=self._season_card_year(season), showdown_set=showdown_set)
        return cards, meta_rows

    def fetch_historical_roster_audit_rows(self, showdown_set: str, start_season: int, end_season: int,
                                           sport_id: int = 1, team_ids: Optional[list[int]] = None) -> list[dict]:
        """Per-team slot counts for auditing pre-processed historical rosters.

        Every team in internal.dim_historical_team within the season range is returned (including
        ones with no stored slots), with two sets of counts per bucket: `stored_*` counts the slots
        written by `teams build-historical`, and `resolved_*` counts only the slots that resolve to
        a card_bot row for `showdown_set` -- the latter is what the Historical tab actually renders,
        so a gap between the two means cards are missing for that set rather than slots.
        """
        if not self.connection:
            return []
        conditions = ["t.sport_id = %s", "t.season BETWEEN %s AND %s"]
        params: list = [showdown_set, sport_id, start_season, end_season]
        if team_ids:
            conditions.append("t.team_id = ANY(%s)")
            params.append(list(team_ids))

        def bucket_counts(prefix: str, extra: str = "") -> str:
            # Field slots are counted by distinct position so a duplicated position can't mask a gap.
            return f"""
                COUNT(r.mlb_id) FILTER (WHERE TRUE {extra})                                             AS {prefix}_total,
                COUNT(DISTINCT r.roster_position) FILTER (WHERE r.roster_position IN ('C','1B','2B','3B','SS','LF','CF','RF','DH') {extra}) AS {prefix}_field,
                COUNT(*) FILTER (WHERE r.roster_position ~ '^SP[0-9]' {extra})                          AS {prefix}_starters,
                COUNT(*) FILTER (WHERE r.roster_position IN ('RP','CL') {extra})                         AS {prefix}_bullpen,
                COUNT(*) FILTER (WHERE r.roster_position = 'BE' {extra})                                 AS {prefix}_bench
            """

        query = f"""
            SELECT
                t.season, t.team_id, t.abbreviation, t.name,
                t.roster_count AS recorded_roster_count,
                ARRAY_AGG(DISTINCT r.roster_position) FILTER (WHERE r.roster_position IN ('C','1B','2B','3B','SS','LF','CF','RF','DH') AND cb.found) AS resolved_field_positions,
                {bucket_counts('stored')},
                {bucket_counts('resolved', 'AND cb.found')}
            FROM internal.dim_historical_team t
            LEFT JOIN internal.dim_historical_roster r
                ON r.season = t.season AND r.sport_id = t.sport_id AND r.team_id = t.team_id
            LEFT JOIN LATERAL (
                SELECT TRUE AS found FROM card_bot
                WHERE mlb_id = r.mlb_id AND player_type = r.player_type
                    AND year = {self._HISTORICAL_CARD_YEAR} AND showdown_set = %s
                LIMIT 1
            ) cb ON TRUE
            WHERE {' AND '.join(conditions)}
            GROUP BY t.season, t.team_id, t.abbreviation, t.name, t.roster_count
            ORDER BY t.season DESC, t.abbreviation ASC
        """
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, params)
            return [dict(r) for r in cur.fetchall()]

    # ------------------------------------------------------------------------
    # ALL-TIME TEAMS (PRE-PROCESSED ROSTER SLOTS)
    # ------------------------------------------------------------------------

    def build_era_team_tables(self) -> None:
        """Create internal.dim_era_team and internal.dim_era_roster.

        Backs "Era Rosters" -- all-time and all-decade team rosters (see RosterEraRegistry).
        Same parent/bridge shape as dim_historical_team/dim_historical_roster, but unlike that
        pair this one is NOT set-agnostic: the selection itself (not just the card lookup) is
        ranked by `points`, which is set-specific, so `showdown_set` is part of both tables'
        primary keys, alongside `era` (RosterEraRegistry key, e.g. 'ALL_TIME' or '1990s'). Each
        roster row also stores the specific `year` its card came from, since an era roster has
        no single season to imply it. Populated by `showdown_bot teams build-era-rosters`.
        """
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS internal;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.dim_era_team (
                    era             TEXT NOT NULL,
                    showdown_set    TEXT NOT NULL,
                    sport_id        INT  NOT NULL DEFAULT 1,
                    team_id         INT  NOT NULL,
                    abbreviation    TEXT,
                    name            TEXT,
                    bref_team_id    TEXT,
                    league_id       INT,
                    league_name     TEXT,
                    division_name   TEXT,
                    primary_color   TEXT,
                    secondary_color TEXT,
                    roster_count    INT  NOT NULL DEFAULT 0,
                    updated_at      TIMESTAMPTZ DEFAULT NOW(),
                    PRIMARY KEY (era, showdown_set, sport_id, team_id)
                );
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_dim_era_team_abbr
                    ON internal.dim_era_team (abbreviation);
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.dim_era_roster (
                    era             TEXT NOT NULL,
                    showdown_set    TEXT NOT NULL,
                    sport_id        INT  NOT NULL DEFAULT 1,
                    team_id         INT  NOT NULL,
                    mlb_id          INT  NOT NULL,
                    player_type     VARCHAR(8) NOT NULL DEFAULT 'HITTER',
                    year            INT  NOT NULL,
                    player_name     TEXT,
                    roster_position VARCHAR(4),
                    batting_order   INT,
                    slot_order      INT  NOT NULL DEFAULT 0,
                    updated_at      TIMESTAMPTZ DEFAULT NOW(),
                    PRIMARY KEY (era, showdown_set, sport_id, team_id, mlb_id, player_type)
                );
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_dim_era_roster_team
                    ON internal.dim_era_roster (era, showdown_set, sport_id, team_id);
            """)
        # The candidate-pool fetch filters card_bot on (team_id, year, showdown_set) across a
        # franchise's whole history — without this index that's a seq-scan of a multi-GB table.
        # Built CONCURRENTLY (outside the transaction the pool already runs in via autocommit) so
        # card uploads aren't blocked while it builds. A failed CONCURRENTLY build leaves an
        # INVALID index behind; drop it and rerun.
        try:
            with self.connection.cursor() as cur:
                cur.execute("""
                    CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_card_bot_team_year_set
                        ON card_bot (team_id, year, showdown_set);
                """)
        except Exception as e:
            print(f"Skipped idx_card_bot_team_year_set: {e}")

    def upsert_era_team(self, team: dict) -> None:
        """Upsert one identity row into internal.dim_era_team.

        `team` keys: era, showdown_set, sport_id, team_id, abbreviation, name, bref_team_id,
        league_id, league_name, division_name, primary_color, secondary_color, roster_count.
        """
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute(
                """
                INSERT INTO internal.dim_era_team
                    (era, showdown_set, sport_id, team_id, abbreviation, name, bref_team_id,
                     league_id, league_name, division_name, primary_color, secondary_color, roster_count)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (era, showdown_set, sport_id, team_id) DO UPDATE SET
                    abbreviation = EXCLUDED.abbreviation,
                    name = EXCLUDED.name,
                    bref_team_id = EXCLUDED.bref_team_id,
                    league_id = EXCLUDED.league_id,
                    league_name = EXCLUDED.league_name,
                    division_name = EXCLUDED.division_name,
                    primary_color = EXCLUDED.primary_color,
                    secondary_color = EXCLUDED.secondary_color,
                    roster_count = EXCLUDED.roster_count,
                    updated_at = NOW()
                """,
                (
                    team['era'], team['showdown_set'], team.get('sport_id', 1), team['team_id'],
                    team.get('abbreviation'), team.get('name'), team.get('bref_team_id'),
                    team.get('league_id'), team.get('league_name'), team.get('division_name'),
                    team.get('primary_color'), team.get('secondary_color'), team.get('roster_count', 0),
                ),
            )

    def upsert_era_roster_rows(self, era: str, showdown_set: str, sport_id: int, team_id: int, rows: list[dict]) -> int:
        """Replace a team's stored era roster slots with `rows`. Returns the number written.

        Each row: {mlb_id, player_type, year, player_name, roster_position, batting_order, slot_order}.
        `player_type` is part of the key so a two-way player's pitching and hitting slots are
        stored as two distinct rows rather than colliding on mlb_id.
        """
        if not self.connection:
            return 0
        with self.connection.cursor() as cur:
            cur.execute(
                "DELETE FROM internal.dim_era_roster WHERE era = %s AND showdown_set = %s AND sport_id = %s AND team_id = %s",
                (era, showdown_set, sport_id, team_id),
            )
            if not rows:
                return 0
            values = [
                (
                    era, showdown_set, sport_id, team_id, r['mlb_id'], (r.get('player_type') or 'HITTER'), r['year'],
                    r.get('player_name'), r.get('roster_position'), r.get('batting_order'), r.get('slot_order', i),
                )
                for i, r in enumerate(rows)
            ]
            cur.executemany(
                """
                INSERT INTO internal.dim_era_roster
                    (era, showdown_set, sport_id, team_id, mlb_id, player_type, year, player_name, roster_position, batting_order, slot_order)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (era, showdown_set, sport_id, team_id, mlb_id, player_type) DO UPDATE SET
                    year = EXCLUDED.year,
                    player_name = EXCLUDED.player_name,
                    roster_position = EXCLUDED.roster_position,
                    batting_order = EXCLUDED.batting_order,
                    slot_order = EXCLUDED.slot_order,
                    updated_at = NOW()
                """,
                values,
            )
        return len(values)

    _ERA_TEAM_SUMMARY_SELECT = f"""
        SELECT
            t.era, t.showdown_set, t.sport_id, t.team_id,
            t.name, t.abbreviation, t.bref_team_id,
            t.league_id, t.league_name, t.division_name,
            t.primary_color, t.secondary_color, t.updated_at,
            'mlb'::text AS source,
            COUNT(r.mlb_id) AS roster_count,
            COUNT(*) FILTER (WHERE r.roster_position IN ('C','1B','2B','3B','SS','LF','CF','RF','DH')) AS filled_field,
            COUNT(*) FILTER (WHERE r.roster_position ~ '^SP[0-9]')                                    AS filled_starters,
            COUNT(*) FILTER (WHERE r.roster_position IN ('RP','CL'))                                   AS filled_bullpen,
            COUNT(*) FILTER (WHERE r.roster_position = 'BE')                                           AS filled_bench,
            COALESCE(SUM(
                CASE
                    WHEN r.roster_position = 'BE'
                    THEN COALESCE(cb.points, 0) * {_HISTORICAL_BENCH_PTS_MULTIPLIER}
                    ELSE COALESCE(cb.points, 0)
                END
            ), 0)::int AS total_points,
            COALESCE(tp.refs, '[]'::jsonb) AS top_player_refs
        FROM internal.dim_era_team t
        LEFT JOIN internal.dim_era_roster r
            ON r.era = t.era AND r.showdown_set = t.showdown_set AND r.sport_id = t.sport_id AND r.team_id = t.team_id
        LEFT JOIN LATERAL (
            SELECT points FROM card_bot
            WHERE mlb_id = r.mlb_id AND player_type = r.player_type
                AND year = r.year AND showdown_set = t.showdown_set AND is_two_way_card IS NOT TRUE
            LIMIT 1
        ) cb ON TRUE
        LEFT JOIN LATERAL (
            SELECT jsonb_agg(
                jsonb_build_object('card_id', x.card_id, 'card_source', 'BOT')
                ORDER BY x.pts DESC
            ) AS refs
            FROM (
                SELECT cbx.card_id, cbx.points AS pts
                FROM internal.dim_era_roster rr
                JOIN LATERAL (
                    SELECT card_id, points FROM card_bot
                    WHERE mlb_id = rr.mlb_id AND player_type = rr.player_type
                        AND year = rr.year AND showdown_set = t.showdown_set AND is_two_way_card IS NOT TRUE
                    LIMIT 1
                ) cbx ON TRUE
                WHERE rr.era = t.era AND rr.showdown_set = t.showdown_set AND rr.sport_id = t.sport_id AND rr.team_id = t.team_id
                ORDER BY cbx.points DESC NULLS LAST
                LIMIT 3
            ) x
        ) tp ON TRUE
    """

    def fetch_era_teams(self, era: Optional[str], showdown_set: str, q: Optional[str] = None,
                         sport_id: int = 1, limit: int = 60, offset: int = 0) -> list[dict]:
        """Return pre-processed era teams as TeamSummary-shaped rows, highest points first.

        Pass era=None to combine every era into one flat list (the Browse tab's "See all" grid)
        instead of scoping to a single one — each row still carries its own `era`, so navigation
        and the on-tile era label stay correct.
        """
        if not self.connection:
            return []
        conditions = ["t.showdown_set = %s", "t.sport_id = %s", "t.roster_count > 0"]
        params: list = [showdown_set, sport_id]
        if era is not None:
            conditions.insert(0, "t.era = %s")
            params.insert(0, era)
        if q:
            conditions.append("(t.name ILIKE %s OR t.abbreviation ILIKE %s)")
            like = f"%{q}%"
            params.extend([like, like])
        query = self._ERA_TEAM_SUMMARY_SELECT + f"""
            WHERE {' AND '.join(conditions)}
            GROUP BY t.era, t.showdown_set, t.sport_id, t.team_id, tp.refs
            ORDER BY total_points DESC, t.abbreviation ASC
            LIMIT %s OFFSET %s
        """
        params += [limit, offset]
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, params)
            rows = [dict(r) for r in cur.fetchall()]
        summaries = self._serialize_team_summaries(rows)
        # An Era Roster spans a franchise's whole relocation history (the Braves alone have
        # played as the Boston/Milwaukee/Atlanta Braves), so the stored plain name -- the
        # franchise's *current* city + nickname -- reads wrong for an all-time or older-decade
        # roster. Swap in the nickname alone here (RosterEra.team_name does the same for the
        # single-team detail fetch) rather than persisting it, so this stays in sync with
        # Team.nickname without a dim_era_team backfill.
        for team in summaries:
            nickname = Team.map_from_mlb_api_team(team['abbreviation']).nickname if team.get('abbreviation') else None
            if nickname:
                team['name'] = nickname
        return summaries

    def fetch_era_team(self, team_id: int, era: str, showdown_set: str, sport_id: int = 1) -> Optional[dict]:
        """Return the stored identity row for one team's era roster, or None if not pre-processed."""
        if not self.connection:
            return None
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT era, showdown_set, sport_id, team_id, name, abbreviation, bref_team_id,
                       league_id, league_name, division_name, primary_color, secondary_color
                FROM internal.dim_era_team
                WHERE era = %s AND showdown_set = %s AND sport_id = %s AND team_id = %s
                """,
                (era, showdown_set, sport_id, team_id),
            )
            row = cur.fetchone()
            return dict(row) if row else None

    def fetch_era_team_card_pool(self, team_id: int, era: str, showdown_set: str, sport_id: int = 1) -> tuple[list[ExploreDataRecord], list[dict]]:
        """Fetch the cards for a pre-processed era team's stored roster, plus the stored slot rows.

        Unlike fetch_historical_team_card_pool, each stored slot carries its own `year` (there's
        no single shared season to imply it), so the card lookup fetches by mlb_id + showdown_set
        and then filters down in Python to exactly the (mlb_id, player_type, year) triples the
        stored slots point at.
        """
        if self.connection is None:
            return [], []
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT mlb_id, player_type, year, player_name, roster_position, batting_order, slot_order
                FROM internal.dim_era_roster
                WHERE era = %s AND showdown_set = %s AND sport_id = %s AND team_id = %s
                ORDER BY slot_order
                """,
                (era, showdown_set, sport_id, team_id),
            )
            meta_rows = [dict(r) for r in cur.fetchall()]
        if not meta_rows:
            return [], []
        mlb_ids = list({r['mlb_id'] for r in meta_rows if r.get('mlb_id') is not None})
        if not mlb_ids:
            return [], meta_rows
        query = sql.SQL("""
            SELECT cards.*, 'BOT' AS source
            FROM card_bot AS cards
            WHERE cards.mlb_id IN %s AND cards.showdown_set = %s AND cards.is_two_way_card IS NOT TRUE
        """)
        rows = self.execute_query(query=query, filter_values=(tuple(mlb_ids), showdown_set))
        all_cards = [ExploreDataRecord(**row) for row in rows] if rows else []
        wanted = {(r['mlb_id'], r.get('player_type') or 'HITTER', r['year']) for r in meta_rows}
        cards = [c for c in all_cards if (c.mlb_id, c.player_type, c.year) in wanted]
        return cards, meta_rows

    def fetch_era_candidate_pool(self, team_abbr: Optional[str], showdown_set: str,
                                  start_year: int, end_year: int) -> list[ExploreDataRecord]:
        """Every non-small-sample, organization='MLB' card_bot season recorded within
        [start_year, end_year] -- the raw material for an Era Roster (all-time or a single decade;
        see RosterEraRegistry, whose (start_year, end_year) the caller passes through) -- for one
        MLB team (`team_abbr` given), or league-wide across every team (`team_abbr=None`, for a
        cross-team "All-MLB" era roster -- see LEAGUE_WIDE_TEAM_ID) with no team filter at all.

        The organization filter excludes non-MLB leagues (e.g. Negro Leagues rows tagged 'NGL',
        such as NNL/NAL/ECL) that would otherwise be eligible now that ALL_TIME/decade eras reach
        back into the 1920s.

        This is a coarse pre-filter only — is_small_sample_size is a low "played enough to show
        up" bar (250 PA / 75 IP-SP / 30 IP-RP). The caller (EraRosterDrafter) applies the real
        batting-title / ERA-title "qualified" standard on top of this pool in Python rather than
        persisting it as a card_bot column, so a September call-up's 40-game cameo can clear this
        filter but still won't out-qualify a real everyday player at the drafting step.

        card_bot.team_id is a bref-style abbreviation, era-correct for the year it was recorded
        (1998 Tampa Bay is 'TBD', not 'TBR') — not the numeric MLB API team id. Team.for_year(...)
        already resolves this (see fetch_team_season_card_pool's historical fallback), so this
        reuses it directly rather than introducing any separate crosswalk table: the requested
        year range is split into contiguous sub-ranges of the same bref abbreviation, and each is
        queried against card_bot separately (most franchises are a single abbreviation across any
        given range; a handful of modern relocations are 2-3 — see Team.for_year).
        """
        if self.connection is None:
            return []
        if team_abbr is None:
            query = sql.SQL("""
                SELECT cards.*, 'BOT' AS source
                FROM card_bot AS cards
                WHERE cards.year BETWEEN %s AND %s
                    AND cards.showdown_set = %s
                    AND cards.is_two_way_card IS NOT TRUE
                    AND COALESCE(cards.is_small_sample_size, false) = false
                    AND COALESCE(cards.organization, 'MLB') = 'MLB'
            """)
            rows = self.execute_query(query=query, filter_values=(start_year, end_year, showdown_set))
            return [ExploreDataRecord(**row) for row in (rows or [])]
        base = Team.map_from_mlb_api_team(team_abbr)
        if base in (Team.MLB, Team.MILB):
            return []
        ranges: list[tuple[str, int, int]] = []
        current_abbr, range_start = None, start_year
        for year in range(start_year, end_year + 1):
            abbr = base.for_year(year).value
            if abbr != current_abbr:
                if current_abbr is not None:
                    ranges.append((current_abbr, range_start, year - 1))
                current_abbr, range_start = abbr, year
        if current_abbr is not None:
            ranges.append((current_abbr, range_start, end_year))

        all_cards: list[ExploreDataRecord] = []
        for abbr, y0, y1 in ranges:
            query = sql.SQL("""
                SELECT cards.*, 'BOT' AS source
                FROM card_bot AS cards
                WHERE cards.team_id = %s AND cards.year BETWEEN %s AND %s
                    AND cards.showdown_set = %s
                    AND cards.is_two_way_card IS NOT TRUE
                    AND COALESCE(cards.is_small_sample_size, false) = false
                    AND COALESCE(cards.organization, 'MLB') = 'MLB'
            """)
            rows = self.execute_query(query=query, filter_values=(abbr, y0, y1, showdown_set))
            all_cards.extend(ExploreDataRecord(**row) for row in (rows or []))
        return all_cards

# ------------------------------------------------------------------------
# CARD DATA UPLOADS (BOT AND WOTC)
# ------------------------------------------------------------------------

    def create_dim_card_table(self) -> bool:
        """Create the dim_card table if it does not exist.
        
        Returns:
            True if creation was successful or table already exists, False otherwise.
        """

        if self.connection is None:
            print("No database connection available for creating dim_card table.")
            return False
        
        try:
            cursor = self.connection.cursor()
            
            # ENSURE SCHEMA EXISTS
            cursor.execute("CREATE SCHEMA IF NOT EXISTS internal;")

            # CREATE TABLE IF NOT EXISTS
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS internal.dim_card (
                    id character varying(100) NOT NULL PRIMARY KEY,
                    player_id character varying(100) NOT NULL,
                    showdown_set character varying(20) NOT NULL,
                    card_data jsonb,
                    created_date timestamp without time zone DEFAULT now(),
                    modified_date timestamp without time zone DEFAULT now(),
                    version character varying(10)
                );
                """
            )
            print("  → Ensured dim_card table exists.")

            # CREATE INDEXES
            cursor.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_dim_card_id ON internal.dim_card(id);
            """)
            cursor.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_dim_card_player_set_version 
                ON internal.dim_card(player_id, showdown_set, version);
            """)
            print("  → Ensured dim_card indexes exist.")

            return True

        except Exception as e:
            print("Error creating dim_card table:", e)
            traceback.print_exc()
            return False

    def build_card_wotc_indexes(self) -> None:
        """Ensure every card_wotc index exists. Idempotent; called by upload_wotc_card_data."""
        if not self.connection:
            return
        with self.connection.cursor() as cursor:
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_card_wotc_card_id
                ON card_wotc (card_id);
            """)
        print("  → Ensured card_wotc indexes exist.")

    def upload_wotc_card_data(self, wotc_card_data: list[ShowdownPlayerCard], drop_existing:bool=False) -> bool:
        """Upload WOTC card data to the database.
        
        Args:
            wotc_card_data: List of WOTCCardData objects to upload.
            drop_existing: If True, drop existing table before uploading new data.
        
        Returns:
            True if upload was successful, False otherwise.
        """

        if self.connection is None:
            print("No database connection available for uploading WOTC card data.")
            return False
        
        try:
            cursor = self.connection.cursor()

            # DROP EXISTING TABLE IF REQUESTED
            if drop_existing:
                cursor.execute("DROP TABLE IF EXISTS card_wotc;")
                print("  → Dropped existing card_wotc table.")

            # CREATE TABLE IF NOT EXISTS
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS card_wotc (
                    id character varying(100) NOT NULL,
                    player_id character varying(64),
                    showdown_set character varying(20) NOT NULL,
                    expansion character varying(20),
                    edition character varying(20),
                    card_data jsonb,
                    year character varying(15),
                    bref_id character varying(10),
                    name character varying(100),
                    player_type character varying(50),
                    player_type_override character varying(50),
                    primary_positions text[],
                    secondary_positions text[],
                    g integer,
                    gs integer,
                    pa integer,
                    real_ip integer,
                    lg_id character varying(10),
                    team_id character varying(10),
                    team_id_list text[],
                    showdown_bot_version character varying(10),
                    points integer,
                    points_estimated integer,
                    points_diff_estimated_vs_actual integer,
                    nationality character varying(50),
                    organization character varying(50),
                    league character varying(50),
                    team character varying(50),
                    positions_and_defense jsonb,
                    positions_and_defense_string character varying(100),
                    positions_list text[],
                    ip integer,
                    speed integer,
                    hand character varying(10),
                    speed_letter character varying(5),
                    speed_full character varying(20),
                    speed_or_ip integer,
                    icons_list text[],
                    awards_list text[],
                    command integer,
                    outs integer,
                    is_chart_outlier boolean,
                    is_errata boolean DEFAULT FALSE,
                    notes text,
                    mlb_id integer,
                    is_two_way boolean,
                    team_games_played_dict jsonb,
                    team_override text,
                    stats_modified_date timestamp without time zone,
                    card_modified_date timestamp without time zone,
                    card_id text,
                    card_year text,
                    set_number text,
                    points_change integer,
                    color_primary text,
                    color_secondary text,
                    is_hof boolean,
                    stat_highlights_list jsonb,
                    is_small_sample_size boolean,
                    real_pa integer,
                    real_g integer,
                    real_gs integer,
                    real_bwar numeric,
                    real_dwar numeric,
                    real_batting_avg numeric,
                    real_onbase_perc numeric,
                    real_slugging_perc numeric,
                    real_onbase_plus_slugging numeric,
                    real_onbase_plus_slugging_plus numeric,
                    real_earned_run_avg numeric,
                    real_whip numeric,
                    real_h integer,
                    real_1b integer,
                    real_2b integer,
                    real_3b integer,
                    real_hr integer,
                    real_sb integer,
                    real_so integer,
                    real_bb integer,
                    real_w integer,
                    real_sv integer,
                    is_pitcher boolean,
                    chart_ranges jsonb,
                    chart_values jsonb,
                    image_match_type text,
                    image_ids jsonb,
                    created_date timestamp without time zone DEFAULT now(),
                    modified_date timestamp without time zone DEFAULT now(),
                    updated_at timestamp without time zone
                );
            """
            )
            print("  → Ensured card_wotc table exists.")

            # ADD COLUMNS IF NOT EXISTS (for upgrading existing databases)
            for col_name, col_type in [
                ("mlb_id", "integer"),
                ("is_two_way", "boolean"),
                ("team_games_played_dict", "jsonb"),
                ("team_override", "text"),
                ("stats_modified_date", "timestamp without time zone"),
                ("card_modified_date", "timestamp without time zone"),
                ("card_id", "text"),
                ("card_year", "text"),
                ("set_number", "text"),
                ("points_change", "integer"),
                ("color_primary", "text"),
                ("color_secondary", "text"),
                ("is_hof", "boolean"),
                ("stat_highlights_list", "jsonb"),
                ("is_small_sample_size", "boolean"),
                ("real_pa", "integer"),
                ("real_g", "integer"),
                ("real_gs", "integer"),
                ("real_bwar", "numeric"),
                ("real_dwar", "numeric"),
                ("real_batting_avg", "numeric"),
                ("real_onbase_perc", "numeric"),
                ("real_slugging_perc", "numeric"),
                ("real_onbase_plus_slugging", "numeric"),
                ("real_onbase_plus_slugging_plus", "numeric"),
                ("real_earned_run_avg", "numeric"),
                ("real_whip", "numeric"),
                ("real_h", "integer"),
                ("real_1b", "integer"),
                ("real_2b", "integer"),
                ("real_3b", "integer"),
                ("real_hr", "integer"),
                ("real_sb", "integer"),
                ("real_so", "integer"),
                ("real_bb", "integer"),
                ("real_w", "integer"),
                ("real_sv", "integer"),
                ("is_pitcher", "boolean"),
                ("chart_ranges", "jsonb"),
                ("chart_values", "jsonb"),
                ("image_match_type", "text"),
                ("image_ids", "jsonb"),
                ("updated_at", "timestamp without time zone"),
            ]:
                cursor.execute(f"ALTER TABLE card_wotc ADD COLUMN IF NOT EXISTS {col_name} {col_type};")
            print("  → Ensured card_wotc columns are up to date.")

            self.build_card_wotc_indexes()

            # CLEAR EXISTING DATA
            cursor.execute("DELETE FROM card_wotc;")
            print("  → Cleared existing WOTC card data.")

            # PREPARE BATCH DATA
            batch_data = []
            for card in wotc_card_data:
                player_id = "-".join([str(card.year), card.bref_id]) if card.bref_id else None
                if card.stats_period.type != StatsPeriodType.REGULAR_SEASON:
                    player_id += f"-{card.stats_period.id}"

                stat_source = card.stats_for_card or {}

                def _s(val):
                    """Return None for empty/None stat values, else the raw value."""
                    return None if val is None or str(val) in (None, '') else val

                batch_data.append((
                    card.id,
                    player_id,
                    card.set.value,
                    card.image.expansion.value if card.image.expansion else None,
                    card.image.edition.value if card.image.edition else None,
                    json.dumps(card.as_json()),
                    card.year,
                    card.bref_id,
                    card.name,
                    card.player_type.value.upper() if card.player_type else None,
                    card.player_type_override.value.upper() if card.player_type_override else None,
                    [p.value for p in card.positions_and_games_played.keys()],
                    [],
                    stat_source.get("G", None),
                    stat_source.get("GS", None),
                    stat_source.get("PA", None),
                    stat_source.get("IP", None),
                    card.league,
                    card.team,
                    [card.team],
                    __version__,
                    card.points,
                    card.points_estimated,
                    card.points_diff_estimated_vs_actual,
                    card.nationality.value if card.nationality else None,
                    "MLB",
                    card.league,
                    card.team,
                    json.dumps(card.positions_and_defense_for_visuals),
                    card.positions_and_defense_string,
                    [p.value for p in card.positions_list],
                    card.ip if card.ip else 0,
                    card.speed.speed if card.speed.speed else 0,
                    card.hand.value if card.hand else None,
                    card.speed.letter if card.speed.speed else None,
                    card.speed.full_string if card.speed.speed else None,
                    card.ip or card.speed.speed,
                    [i.value for i in card.icons],
                    [a for a in stat_source.get("awards", "").split(",") if a],
                    card.chart.command,
                    card.chart.outs_full,
                    card.chart.is_command_out_anomaly,
                    card.is_errata,
                    card.notes,
                    card.mlb_id,
                    card.player_type_override is not None,
                    None,  # team_games_played_dict (not tracked on card object)
                    card.team_override.value if card.team_override else None,
                    None,  # stats_modified_date
                    None,  # card_modified_date
                    card.id,  # card_id
                    str(card.year),  # card_year
                    card.image.set_number,
                    card.points_change.get('week', None) if card.points_change else None,
                    card.image.color_primary,
                    card.image.color_secondary,
                    bool(stat_source.get("is_hof", False)),
                    json.dumps(card.image.stat_highlights_list),
                    None,  # is_small_sample_size (requires season-progress context)
                    _s(stat_source.get("PA")),
                    _s(stat_source.get("G")),
                    _s(stat_source.get("GS")),
                    _s(stat_source.get("bWAR")),
                    _s(stat_source.get("dWAR")),
                    _s(stat_source.get("batting_avg")),
                    _s(stat_source.get("onbase_perc")),
                    _s(stat_source.get("slugging_perc")),
                    _s(stat_source.get("onbase_plus_slugging")),
                    _s(stat_source.get("onbase_plus_slugging_plus")),
                    _s(stat_source.get("earned_run_avg")),
                    _s(stat_source.get("whip")),
                    _s(stat_source.get("H")),
                    _s(stat_source.get("1B")),
                    _s(stat_source.get("2B")),
                    _s(stat_source.get("3B")),
                    _s(stat_source.get("HR")),
                    _s(stat_source.get("SB")),
                    _s(stat_source.get("SO")),
                    _s(stat_source.get("BB")),
                    _s(stat_source.get("W")),
                    _s(stat_source.get("SV")),
                    card.is_pitcher,
                    json.dumps({k.value: v for k, v in card.chart.ranges.items()}),
                    json.dumps({k.value: v for k, v in card.chart.values.items()}),
                    None,  # image_match_type
                    None,  # image_ids
                    datetime.now(),  # updated_at
                    datetime.now(),  # modified_date
                ))

            # BATCH INSERT NEW DATA
            insert_query = """
                INSERT INTO card_wotc (
                    id,
                    player_id,
                    showdown_set,
                    expansion,
                    edition,
                    card_data,
                    year,
                    bref_id,
                    name,
                    player_type,
                    player_type_override,
                    primary_positions,
                    secondary_positions,
                    g,
                    gs,
                    pa,
                    real_ip,
                    lg_id,
                    team_id,
                    team_id_list,
                    showdown_bot_version,
                    points,
                    points_estimated,
                    points_diff_estimated_vs_actual,
                    nationality,
                    organization,
                    league,
                    team,
                    positions_and_defense,
                    positions_and_defense_string,
                    positions_list,
                    ip,
                    speed,
                    hand,
                    speed_letter,
                    speed_full,
                    speed_or_ip,
                    icons_list,
                    awards_list,
                    command,
                    outs,
                    is_chart_outlier,
                    is_errata,
                    notes,
                    mlb_id,
                    is_two_way,
                    team_games_played_dict,
                    team_override,
                    stats_modified_date,
                    card_modified_date,
                    card_id,
                    card_year,
                    set_number,
                    points_change,
                    color_primary,
                    color_secondary,
                    is_hof,
                    stat_highlights_list,
                    is_small_sample_size,
                    real_pa,
                    real_g,
                    real_gs,
                    real_bwar,
                    real_dwar,
                    real_batting_avg,
                    real_onbase_perc,
                    real_slugging_perc,
                    real_onbase_plus_slugging,
                    real_onbase_plus_slugging_plus,
                    real_earned_run_avg,
                    real_whip,
                    real_h,
                    real_1b,
                    real_2b,
                    real_3b,
                    real_hr,
                    real_sb,
                    real_so,
                    real_bb,
                    real_w,
                    real_sv,
                    is_pitcher,
                    chart_ranges,
                    chart_values,
                    image_match_type,
                    image_ids,
                    updated_at,
                    modified_date
                )
                VALUES %s
            """

            execute_values(
                cursor, 
                insert_query, 
                batch_data,
                template=None,
                page_size=1000  # Process in chunks of 1000
            )
            
            print(f"  → Uploaded {len(wotc_card_data)} WOTC card data records.")
            return True

        except Exception as e:
            traceback.print_exc()
            print(f"Error uploading WOTC card data: {e}")
            self.connection.rollback()
            return False
        finally:
            if cursor:
                cursor.close()

# -------------------------------------------------------------------------
# IDS
# --------------------------------------------------------------------------

    def update_player_id_table(self, data: List[dict]) -> None:
        """Update the player_id_master table with new data. Load is always rip and replace.
        
        Args:
            data: List of dictionaries containing player ID master data.
        
        Returns:
            None
        """

        if self.connection is None:
            print("No database connection available for updating player ID mapping.")
            return

        try:
            cursor = self.connection.cursor()

            # ENSURE SCHEMA EXISTS
            cursor.execute("CREATE SCHEMA IF NOT EXISTS internal;")

            # CREATE TABLE IF NOT EXISTS
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS internal.dim_player_id_map (
                    bref_id character varying(10) PRIMARY KEY,
                    mlb_id integer,
                    fangraphs_id integer,
                    name_first character varying(50),
                    name_last character varying(50),
                    mlb_first_year integer,
                    mlb_last_year integer,
                    created_date timestamp without time zone DEFAULT now(),
                    modified_date timestamp without time zone DEFAULT now()
                );
                """
            )
            print("  → Ensured internal.dim_player_id_map table exists.")

            # ADD INDEXES/UNIQUES ON bref_id AND mlb_id
            cursor.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_dim_player_id_map_mlb_id
                ON internal.dim_player_id_map (mlb_id);
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_dim_player_id_map_bref_id
                ON internal.dim_player_id_map (bref_id);
            """)
            print("  → Ensured indexes on internal.dim_player_id_map table exist.")

            # WIPE EXISTING DATA
            cursor.execute("DELETE FROM internal.dim_player_id_map;")
            print("  → Cleared existing player ID mapping data.")

            # PREPARE BATCH DATA
            batch_data = []
            for record in data:
                batch_data.append((
                    record.get('bref_id'),
                    record.get('mlb_id'),
                    record.get('fangraphs_id'),
                    record.get('name_first'),
                    record.get('name_last'),
                    record.get('mlb_first_year'),
                    record.get('mlb_last_year'),
                    datetime.now(),
                ))

            # UPSERT DATA
            upsert_query = """
                INSERT INTO internal.dim_player_id_map (
                    bref_id,
                    mlb_id,
                    fangraphs_id,
                    name_first,
                    name_last,
                    mlb_first_year,
                    mlb_last_year,
                    modified_date
                )
                VALUES %s
                ON CONFLICT (bref_id) DO UPDATE SET
                    mlb_id = EXCLUDED.mlb_id,
                    fangraphs_id = EXCLUDED.fangraphs_id,
                    name_first = EXCLUDED.name_first,
                    name_last = EXCLUDED.name_last,
                    mlb_first_year = EXCLUDED.mlb_first_year,
                    mlb_last_year = EXCLUDED.mlb_last_year,
                    modified_date = EXCLUDED.modified_date;
            """

            execute_values(
                cursor, 
                upsert_query, 
                batch_data,
                template=None,
                page_size=1000  # Process in chunks of 1000
            )
            
            print(f"  → Updated {len(data)} player ID mapping records.")

        except Exception as e:
            traceback.print_exc()
            print(f"Error updating player ID mapping: {e}")
            self.connection.rollback()
        finally:
            if cursor:
                cursor.close()

    def backfill_mlb_ids_from_id_map(self) -> None:
        """Fill NULL mlb_ids on player_season_stats and card_bot from internal.dim_player_id_map.

        BREF-scraped seasons are stored without an mlb_id, and anything keyed by mlb_id (e.g.
        historical rosters) silently drops those players. modified_date is left alone so this
        doesn't trigger a card_bot incremental refresh; card_bot is patched directly instead.
        """
        if self.connection is None:
            print("No database connection available for backfilling MLB IDs.")
            return

        with self.connection.cursor() as cursor:
            for table in ("player_season_stats", "card_bot"):
                cursor.execute(sql.SQL("""
                    UPDATE {table} AS t
                    SET mlb_id = id_map.mlb_id
                    FROM internal.dim_player_id_map AS id_map
                    WHERE t.mlb_id IS NULL
                        AND id_map.mlb_id IS NOT NULL
                        AND id_map.bref_id = t.bref_id
                """).format(table=sql.Identifier(table)))
                print(f"  → Backfilled mlb_id on {cursor.rowcount} {table} row(s).")

    def fetch_mlb_ids_from_bref_ids(self, bref_ids: List[str]) -> Optional[dict[str, int]]:
        """Fetch the MLB ID corresponding to a given bref_id from the dim_player_id_map table."""
        
        if self.connection is None:
            print("No database connection available for fetching MLB IDs from bref_ids.")
            return None
        
        try:
            cursor = self.connection.cursor(cursor_factory=RealDictCursor)
            query = sql.SQL("""
                SELECT bref_id, mlb_id
                FROM internal.dim_player_id_map
                WHERE bref_id = ANY(%s)
            """)
            cursor.execute(query, (bref_ids,))
            results = cursor.fetchall()
            return {row['bref_id']: row['mlb_id'] for row in results}
                    
        except Exception as e:
            print("Error fetching MLB IDs from bref_ids:", e)
            traceback.print_exc()
            return None
        finally:
            if cursor:
                cursor.close()

    def fetch_bref_id_for_mlb_id(self, mlb_id: int) -> Optional[str]:
        """Fetch the bref_id corresponding to a given MLB ID from the dim_player_id_map table."""
        
        if self.connection is None:
            print("No database connection available for fetching bref_id from MLB ID.")
            return None
        
        try:
            cursor = self.connection.cursor()
            query = sql.SQL("""
                SELECT bref_id
                FROM internal.dim_player_id_map
                WHERE mlb_id = %s
                LIMIT 1
            """)
            cursor.execute(query, (mlb_id,))
            result = cursor.fetchone()
            return result[0] if result else None
                    
        except Exception as e:
            print("Error fetching bref_id from MLB ID:", e)
            traceback.print_exc()
            return None
        finally:
            if cursor:
                cursor.close()

    def fetch_bref_ids_from_mlb_ids(self, mlb_ids: List[int]) -> Dict[int, str]:
        """Returns {mlb_id: bref_id} for all matched rows in dim_player_id_map."""
        if not mlb_ids or self.connection is None:
            return {}
        query = sql.SQL(
            "SELECT mlb_id, bref_id FROM internal.dim_player_id_map WHERE mlb_id = ANY(%s)"
        )
        results = self.execute_query(query=query, filter_values=(mlb_ids,))
        return {row['mlb_id']: row['bref_id'] for row in results if row.get('bref_id')}

# ------------------------------------------------------------------------
# MATERIALIZED VIEWS
# ------------------------------------------------------------------------

    def _build_materialized_view(self, view_name:str, sql_logic: str, schema:str = 'public', indexes: list[str] = None, drop_existing:bool=False) -> bool:
        """Create or replace a materialized view in the database.
        
        Args:
            name: Name of the materialized view.
            sql_logic: SQL logic to define the view. Does not include CREATE MATERIALIZED VIEW statement.
            schema: Schema where the view will be created.
            indexes: List of index creation SQL statements to execute after creating the view.
            drop_existing: If True, drop the existing view before creating a new one.

        Returns:
            True if the view was rebuilt successfully, False otherwise.
        """

        # RETURN IF NO CONNECTION
        if self.connection is None:
            print("No database connection available for building materialized view.")
            return False
        
        try:
            cursor = self.connection.cursor()

            if schema != 'public':
                # ENSURE SCHEMA EXISTS
                cursor.execute(sql.SQL("""
                    CREATE SCHEMA IF NOT EXISTS {schema};
                """).format(
                    schema=sql.Identifier(schema)
                ))
                print(f"  → Ensured schema '{schema}' exists.")

            # DROP EXISTING VIEW IF REQUESTED
            if drop_existing:
                cursor.execute(sql.SQL("""
                    DROP MATERIALIZED VIEW IF EXISTS {schema}.{view_name} CASCADE;
                """).format(
                    schema=sql.Identifier(schema),
                    view_name=sql.Identifier(view_name)
                ))
                print(f"  → Dropped existing materialized view '{view_name}'.")
            
            # CHECK IF VIEW EXISTS
            cursor.execute("""
                SELECT EXISTS (
                    SELECT 1 FROM pg_matviews 
                    WHERE matviewname = %s AND schemaname = %s
                )
            """, (view_name.lower(), schema.lower()))
            view_exists = cursor.fetchone()[0]
            
            # VIEW EXISTS, REFRESH IT
            if view_exists:
                # DO IT CONCURRENTLY IF INDEXES EXIST
                if indexes:
                    cursor.execute(sql.SQL("""
                        REFRESH MATERIALIZED VIEW CONCURRENTLY {schema}.{view_name};
                    """).format(
                        schema=sql.Identifier(schema),
                        view_name=sql.Identifier(view_name)
                    ))
                else:
                    cursor.execute(sql.SQL("""
                        REFRESH MATERIALIZED VIEW {schema}.{view_name};
                    """).format(
                        schema=sql.Identifier(schema),
                        view_name=sql.Identifier(view_name)
                    ))
                print(f"  → Refreshed existing materialized view '{view_name}'.")
                return True

            # VIEW DOES NOT EXIST, CREATE AND REFRESH IT
            cursor.execute(sql.SQL("""
                CREATE MATERIALIZED VIEW {schema}.{view_name} AS (
                    {sql_logic}
                ) WITH NO DATA;
            """).format(
                schema=sql.Identifier(schema),
                view_name=sql.Identifier(view_name),
                sql_logic=sql.SQL(sql_logic)
            ))
            print(f"  → Created materialized view '{view_name}'.")
            if indexes:
                for index in indexes:
                    cursor.execute(index)
                    print(f"  → Created index for materialized view '{view_name}': {index}")

            # REFRESH THE NEW VIEW
            cursor.execute(sql.SQL("""
                REFRESH MATERIALIZED VIEW {schema}.{view_name};
            """).format(
                schema=sql.Identifier(schema),
                view_name=sql.Identifier(view_name)
            ))
            print(f"  → Refreshed materialized view '{view_name}'.")

            # RUN ANALYZE
            cursor.execute(sql.SQL("""
                ANALYZE {schema}.{view_name};
            """).format(
                schema=sql.Identifier(schema),
                view_name=sql.Identifier(view_name)
            ))
            print(f"  → Analyzed materialized view '{view_name}'.")

            return True

        # EXCEPT BLOCK
        except Exception as e:
            print(f"Error creating {view_name} view: {e}")
            self.connection.rollback()
            return False
        finally:
            if cursor:
                cursor.close()

    def build_player_search_view(self, drop_existing:bool = False) -> None:
        """Build or refresh the player_search materialized view.
        
        Args:
            drop_existing: If True, drop the existing view before creating a new one.
        
        """

        sql_logic = '''
            with
            
            player_season_stats as (
            
                select
                    unaccent(replace(lower(name), '.', '')) as name,
                    year,
                    bref_id,
                    mlb_id,
                    team_id as team,
                    player_type_override,
                    jsonb_extract_path(stats, 'is_hof')::boolean as is_hof,
                    case when length(stats->>'award_summary') = 0 then null else stats->>'award_summary'::text end as award_summary,
                    case 
                        when year >= 2026 and length((stats->>'fWAR')) > 0 then (stats->>'fWAR')::float
                        when length((stats->>'bWAR')) = 0 then 0.0 
                        else (stats->>'bWAR')::float 
                    end as war,
                    case
                        when year >= 2026 then 'fWAR'
                        else 'bWAR'
                    end as war_type
                from player_season_stats
                
            )
            
            select *
            from player_season_stats
        '''
        indexes = [
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_player_search_bref_id ON player_search (bref_id, year, player_type_override);"
        ]
        return self._build_materialized_view(
            view_name='player_search',
            sql_logic=sql_logic,
            indexes=indexes,
            drop_existing=drop_existing
        )

    def build_dim_team_years_view(self, drop_existing:bool = False) -> None:
        """Build or refresh the dim_team_years materialized view.
        
        Args:
            drop_existing: If True, drop the existing view before creating a new one.
        
        """

        sql_logic = '''
            with 
            
            years_and_teams as (
            
                select 
                distinct
                    case
                    when year = 1939 and team_id = 'TC2' then 'NGL'
                    when lg_id in ('NN2', 'NNL', 'NAL', 'ECL', 'NSL', 'ANL', 'EWL') then 'NGL'
                    when lg_id in ('PL', 'AA', 'FL', 'UA') then 'NON-MLB'
                    when lg_id in ('2LG', 'NL', 'AL')  then 'MLB'
                    else lg_id
                    end as organization,
                    
                    case
                    when year = 1939 and team_id = 'TC2' then 'NNL'
                    else lg_id
                    end as league,
                    team_id as team,
                    year
                
                from player_season_stats
                where true
                and (
                    lg_id not in ('2LG', 'MLB')
                    or (year = 1939 and team_id = 'TC2')
                )
            
            ), 
            
            --  explore_mismatches as (
            --  
            --    select distinct name, card_bot.year, card_bot.team_id
            --    from card_bot
            --    left join years_and_teams 
            --      on card_bot.team_id = years_and_teams.team_id
            --      and card_bot.year = years_and_teams.year
            --    where card_bot.showdown_set = '2005'
            --      and years_and_teams.team_id is null
            --      
            --  ),
            
            dupes as (
            
                select 
                team,
                year,
                count(*) as rc
                from years_and_teams
                group by 1,2
                having count(*) > 1
                
            )
            
            select *
            from years_and_teams
        '''
        indexes = [
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_dim_team_years ON internal.dim_team_years (team, year);"
        ]
        return self._build_materialized_view(
            view_name='dim_team_years',
            schema='internal',
            sql_logic=sql_logic,
            indexes=indexes,
            drop_existing=drop_existing
        )

    def build_dim_season_status_table(self) -> bool:
        """Create internal.dim_season_status if missing and ensure the current year has a row.

        This table is the source of truth for whether a season's cards are 'live' (in progress,
        expect ongoing incremental updates) or 'final' (season over, stats are locked). Status is
        set manually per year via set_season_status() rather than derived from a date rule, since
        things like postponed/extended seasons don't follow a fixed calendar cutoff.
        """
        if not self.connection:
            return False

        cursor = self.connection.cursor()
        try:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS internal.dim_season_status (
                    year integer PRIMARY KEY,
                    status text NOT NULL DEFAULT 'live',
                    created_at timestamp DEFAULT NOW(),
                    modified_at timestamp DEFAULT NOW(),
                    finalized_date timestamp
                );
            """)
            cursor.execute("""
                INSERT INTO internal.dim_season_status (year, status)
                VALUES (extract(year from now())::int, 'live')
                ON CONFLICT (year) DO NOTHING;
            """)
            self.connection.commit()
            return True
        except Exception as e:
            print(f"Error building internal.dim_season_status table: {e}")
            traceback.print_exc()
            self.connection.rollback()
            return False
        finally:
            cursor.close()

    def set_season_status(self, year: int, status: str) -> bool:
        """Manually set the status ('live' or 'final') for a given year.

        Setting status to 'final' stamps finalized_date; moving a year back to 'live' clears it.
        """
        if not self.connection:
            return False
        if status not in ('live', 'final'):
            raise ValueError("status must be 'live' or 'final'")

        cursor = self.connection.cursor()
        try:
            cursor.execute("""
                INSERT INTO internal.dim_season_status (year, status, finalized_date)
                VALUES (%s, %s, CASE WHEN %s = 'final' THEN NOW() ELSE NULL END)
                ON CONFLICT (year) DO UPDATE SET
                    status = EXCLUDED.status,
                    modified_at = NOW(),
                    finalized_date = CASE WHEN EXCLUDED.status = 'final' THEN NOW() ELSE NULL END;
            """, (year, status, status))
            self.connection.commit()
            return True
        except Exception as e:
            print(f"Error setting season status for {year}: {e}")
            traceback.print_exc()
            self.connection.rollback()
            return False
        finally:
            cursor.close()

    @staticmethod
    def _backfill_card_bot_rank_points(cursor) -> None:
        """One-time, in-place fill of `rank_points`/`rank_points_vs`/`two_way_primary_side` on card_bot rows built
        before those columns existed, so a points sort works without a full refresh. Also applies the two-way
        small sample rule (either side) to those rows. Every value comes from card_bot itself: on a two-way
        card's rows, `side_points` is the row's side, and the hitting row's `points_vs` is its variable speed
        points plus the pitching side's. Volume uses the rows' archive PA/IP (see CardBotPlayingTime)."""
        cursor.execute("""
            SELECT EXISTS (SELECT 1 FROM card_bot WHERE rank_points IS NULL AND points IS NOT NULL)
                OR EXISTS (SELECT 1 FROM card_bot WHERE is_two_way_card AND two_way_primary_side IS NULL)
        """)
        if not cursor.fetchone()[0]:
            return
        cursor.execute("""
            UPDATE card_bot SET rank_points = points, rank_points_vs = points_vs
            WHERE rank_points IS NULL AND points IS NOT NULL AND is_two_way_card IS NOT TRUE
        """)
        single_role_count = cursor.rowcount
        primary_side = CardBotPlayingTime.primary_side_sql(
            CardBotPlayingTime.volume_ratio_sql('hitting.positions_list', 'hitting.real_ip', 'hitting.pa'),
            CardBotPlayingTime.volume_ratio_sql('pitching.positions_list', 'pitching.real_ip', 'pitching.pa'),
        )
        cursor.execute(f"""
            WITH card AS (
                SELECT hitting.id AS hitting_id, hitting.showdown_set, hitting.showdown_bot_version,
                    hitting.side_points AS hitting_points,
                    pitching.side_points AS pitching_points,
                    hitting.points_vs - pitching.side_points AS hitting_points_vs,
                    hitting.is_small_sample_size OR pitching.is_small_sample_size AS is_small_sample_size,
                    {primary_side} AS primary_side
                FROM card_bot AS hitting
                JOIN card_bot AS pitching
                    ON pitching.id = hitting.id || %(pitcher_suffix)s
                    AND pitching.showdown_set = hitting.showdown_set
                    AND pitching.showdown_bot_version = hitting.showdown_bot_version
                WHERE hitting.two_way_side = 'HITTER' AND hitting.two_way_primary_side IS NULL
            )
            UPDATE card_bot SET
                rank_points = CASE WHEN card.primary_side = 'PITCHER' THEN card.pitching_points ELSE card.hitting_points END,
                rank_points_vs = CASE WHEN card.primary_side = 'PITCHER' THEN NULL ELSE card.hitting_points_vs END,
                two_way_primary_side = card.primary_side,
                is_small_sample_size = card.is_small_sample_size
            FROM card
            WHERE card_bot.showdown_set = card.showdown_set
                AND card_bot.showdown_bot_version = card.showdown_bot_version
                AND card_bot.id IN (card.hitting_id, card.hitting_id || %(pitcher_suffix)s)
        """, {'pitcher_suffix': f"-{TwoWayCardId.PITCHER_SUFFIX}"})
        print(f"  → Filled rank_points on {single_role_count} card(s) and {cursor.rowcount} two-way card row(s).")

    def build_card_bot_view(self, drop_existing:bool = False, full_refresh:bool = False, years: list[int] | None = None) -> bool:
        """Build or refresh the card_bot incremental table.

        Args:
            drop_existing: If True, drop the existing table before creating a new one.
            full_refresh: If True, reprocess all records regardless of modification dates.
            years: Seasons to reprocess in full on top of an incremental refresh, for a change to this query that
                only affects them. The incremental part still runs, since `updated_at` marks where the next one starts.

        """

        # ENSURE THE SEASON STATUS LOOKUP TABLE EXISTS (AND HAS A ROW FOR THE CURRENT YEAR)
        self.build_dim_season_status_table()

        # TWO-WAY CARDS (SEE TwoWayCardId) GET ONE ROW PER SIDE (`side` BELOW): THE HITTING ROW JOINS TO THE
        # HITTER'S player_season_stats ROW AND THE PITCHING ROW TO THE PITCHER'S, SO EVERY FILTER/SORT SEES THAT SIDE'S
        # VALUES. BOTH SHARE card_id AND ARE PRICED AT THE TOTAL. EVERY OTHER CARD IS ONE ROW, AS BEFORE.
        two_way_id_suffix = f"-{TwoWayCardId.TWO_WAY_SUFFIX}"
        pitcher_id_suffix = f"-{TwoWayCardId.PITCHER_SUFFIX}"
        sql_logic = '''
            select 
                dim_card.row_id as id,
                player_season_stats.year,
                player_season_stats.bref_id,
                coalesce(player_season_stats.mlb_id, id_map.mlb_id) as mlb_id,
                unaccent(player_season_stats.name) as name,
                player_season_stats.player_type,
                player_season_stats.player_type_override,
                player_season_stats.is_two_way,
                dim_card.is_two_way_card,
                dim_card.two_way_side,
                player_season_stats.primary_positions,
                player_season_stats.secondary_positions,
                player_season_stats.g,
                player_season_stats.gs,
                player_season_stats.pa,
                player_season_stats.ip as real_ip,
                player_season_stats.lg_id,
                player_season_stats.team_id,
                player_season_stats.team_id_list,
                player_season_stats.team_games_played_dict,
                player_season_stats.team_override,
                
                -- SOURCE MODIFICATION TRACKING
                player_season_stats.modified_date as stats_modified_date,
                dim_card.modified_date as card_modified_date,
                
                ----- PARSED CARD ATTRIBUTES -----

                -- IDENTIFIERS
                dim_card.side_card_id as card_id,
                (dim_card.card_data->'stats_period'->>'year')::text as card_year,
                dim_card.showdown_set,
                (dim_card.card_data->>'version')::text as showdown_bot_version,
                
                -- SET
                dim_card.card_data->>'expansion' as expansion,
                dim_card.card_data->>'edition' as edition,
                dim_card.card_data->>'set_number' as set_number,

                -- POINTS
                side.card_points as points,
                cast(dim_card.card_data->>'points_estimated' as int) as points_estimated,
                cast(dim_card.card_data->>'points_diff_estimated_vs_actual' as int) as points_diff_estimated_vs_actual,
                cast(dim_card.card_data->'points_change'->>'week' as int) as points_change,
                side.card_points - prior_year_card.points as points_change_yoy,

                -- TEAM
                dim_card.card_data->>'nationality' as nationality,
                team_years.organization,
                team_years.league,
                team_years.team,
                dim_card.card_data->'image'->>'color_primary' as color_primary,
                dim_card.card_data->'image'->>'color_secondary' as color_secondary,
                
                -- METADATA
                side.card_data->'positions_and_defense' as positions_and_defense,
                side.card_data->>'positions_and_defense_string' as positions_and_defense_string,
                ARRAY(
                    SELECT jsonb_array_elements_text(side.card_data->'positions_list')
                ) as positions_list,
                cast(side.card_data->>'ip' as int) as ip,
                cast(side.card_data->'speed'->>'speed' as int) as speed,
                side.card_data->>'hand' as hand,
                side.card_data->'speed'->>'letter' as speed_letter,
                (side.card_data->'speed'->>'letter') || '(' || (side.card_data->'speed'->>'speed') || ')' as speed_full,
                case
                    when player_season_stats.player_type = 'HITTER' then cast(side.card_data->'speed'->>'speed' as int)
                    else cast(side.card_data->>'ip' as int)
                end as speed_or_ip,
                ARRAY(
                    SELECT jsonb_array_elements_text(side.card_data->'icons')
                ) as icons_list,

                -- AWARDS / HIGHLIGHTS
                CASE
                    WHEN stats->>'award_summary' = '' OR stats->>'award_summary' IS NULL 
                    THEN ARRAY[]::text[]
                    ELSE string_to_array(stats->>'award_summary', ',')
                END as awards_list,
                coalesce((stats->>'is_hof')::boolean, false) as is_hof,
                side.card_data->'image'->'stat_highlights_list' as stat_highlights_list,

                -- SMALL SAMPLE (thresholds scale linearly for in-progress seasons). A TWO-WAY CARD IS A SMALL SAMPLE
                -- WHEN EITHER SIDE IS (EX: GEORGE SISLER 1916 HIT ENOUGH BUT PITCHED 27 IP). THE OTHER SIDE'S IP/PA
                -- COME FROM ITS CARD'S STATS, SINCE THIS ROW JOINS ONLY ITS OWN SIDE'S player_season_stats
                (
                    {small_sample_own_side}
                    OR (dim_card.is_two_way_card AND coalesce({small_sample_other_side}, false))
                ) as is_small_sample_size,

                -- REAL STATS
                case when length((stats->>'PA')) = 0 then null else round((stats->>'PA')::float)::int end as real_pa,
                case when length((stats->>'G')) = 0 then null else (stats->>'G')::int end as real_g,
                case when length((stats->>'GS')) = 0 then null else (stats->>'GS')::int end as real_gs,
                case 
                    when player_season_stats.year >= 2026 and length((stats->>'fWAR')) > 0 then (stats->>'fWAR')::float 
                    when length((stats->>'bWAR')) = 0 then null 
                    else (stats->>'bWAR')::float 
                end as real_bwar,
                case when length((stats->>'dWAR')) = 0 then null else (stats->>'dWAR')::float end as real_dwar,
                case when length((stats->>'batting_avg')) = 0 then null else (stats->>'batting_avg')::float end as real_batting_avg,
                case when length((stats->>'onbase_perc')) = 0 then null else (stats->>'onbase_perc')::float end as real_onbase_perc,
                case when length((stats->>'slugging_perc')) = 0 then null else (stats->>'slugging_perc')::float end as real_slugging_perc,
                case when length((stats->>'onbase_plus_slugging')) = 0 then null else (stats->>'onbase_plus_slugging')::float end as real_onbase_plus_slugging,
                case when length((stats->>'onbase_plus_slugging_plus')) = 0 then null else (stats->>'onbase_plus_slugging_plus')::float end as real_onbase_plus_slugging_plus,
                case when length((stats->>'earned_run_avg')) = 0 then null else (stats->>'earned_run_avg')::float end as real_earned_run_avg,
                case when length((stats->>'whip')) = 0 then null else (stats->>'whip')::float end as real_whip,
                case when length((stats->>'H')) = 0 then null else (stats->>'H')::int end as real_h,
                case when length((stats->>'1B')) = 0 then null else (stats->>'1B')::int end as real_1b,
                case when length((stats->>'2B')) = 0 then null else (stats->>'2B')::int end as real_2b,
                case when length((stats->>'3B')) = 0 then null else (stats->>'3B')::int end as real_3b,
                case when length((stats->>'HR')) = 0 then null else (stats->>'HR')::int end as real_hr,
                case when length((stats->>'SB')) = 0 then null else (stats->>'SB')::int end as real_sb,
                case when length((stats->>'SO')) = 0 then null else (stats->>'SO')::int end as real_so,
                case when length((stats->>'BB')) = 0 then null else (stats->>'BB')::int end as real_bb,
                case when length((stats->>'W')) = 0 then null else (stats->>'W')::int end as real_w,
                case when length((stats->>'SV')) = 0 then null else (stats->>'SV')::int end as real_sv,
                
                -- CHART
                cast(side.card_data->'chart'->>'command' as int) as command,
                cast(side.card_data->'chart'->>'outs_full' as int) as outs,
                cast(side.card_data->'chart'->>'is_pitcher' as boolean) as is_pitcher,
                cast(side.card_data->'chart'->>'is_command_out_anomaly' as boolean) as is_chart_outlier,
                side.card_data->'chart'->'ranges' as chart_ranges,
                side.card_data->'chart'->'values' as chart_values,

                -- CARD MISC
                coalesce(cast(dim_card.card_data->>'is_errata' as boolean), false) as is_errata,
                dim_card.card_data->>'notes' as notes,
                
                -- AUTO IMAGES
                case
                    when exists (
                        select 1 from internal.dim_auto_image i
                        where (i.player_id = player_season_stats.bref_id
                        or i.player_id = player_season_stats.mlb_id::text)
                        and i.year = player_season_stats.year::text
                        and i.team_id = player_season_stats.team_id
                        and coalesce(i.player_type_override, 'n/a') = coalesce(player_season_stats.player_type_override, 'n/a')
                        and not i.is_postseason
                        and not i.is_wbc
                    ) then 'exact'
                    when exists (
                        select 1 from internal.dim_auto_image i
                        where (i.player_id = player_season_stats.bref_id
                        or i.player_id = player_season_stats.mlb_id::text)
                        and i.team_id = player_season_stats.team_id
                        and coalesce(i.player_type_override, 'n/a') = coalesce(player_season_stats.player_type_override, 'n/a')
                        and not i.is_postseason
                        and not i.is_wbc
                    ) then 'team match'
                    when exists (
                        select 1 from internal.dim_auto_image i
                        where (i.player_id = player_season_stats.bref_id
                        or i.player_id = player_season_stats.mlb_id::text)
                        and i.year = player_season_stats.year::text
                        and coalesce(i.player_type_override, 'n/a') = coalesce(player_season_stats.player_type_override, 'n/a')
                        and not i.is_postseason
                        and not i.is_wbc
                    ) then 'year match'
                    else 'no match'
                end as image_match_type,
                
                exact_img_match.image_ids as image_ids,

                -- STATUS (looked up per-year from internal.dim_season_status; defaults to 'final' for untracked years)
                coalesce(season_status.status, 'final') as status,

                NOW() as updated_at,

                -- VARIABLE SPEED (2000/2001 HITTERS ONLY, NULL OTHERWISE - SEE VARIABLE_SPEED_COLUMNS)
                side.card_points_vs as points_vs,
                side.card_points_vs - coalesce(prior_year_card.points_vs, prior_year_card.points) as points_change_yoy_vs,
                cast(side.card_data->'variable_speed_variant'->'speed'->>'speed' as int) as speed_vs,
                side.card_data->'variable_speed_variant'->'speed'->>'letter' as speed_letter_vs,
                (side.card_data->'variable_speed_variant'->'speed'->>'letter') || '(' || (side.card_data->'variable_speed_variant'->'speed'->>'speed') || ')' as speed_full_vs,
                cast(side.card_data->'variable_speed_variant'->'speed'->>'speed' as int) as speed_or_ip_vs,

                -- TWO-WAY: SUMMARY OF THE CARD'S OTHER SIDE (THE PITCHING SIDE ON THE HITTING ROW AND VICE VERSA), NULL ON OTHER CARDS
                case when dim_card.is_two_way_card then jsonb_strip_nulls(jsonb_build_object(
                    'points', cast(side.other_side_data->>'points' as int),
                    'command', cast(side.other_side_data->'chart'->>'command' as int),
                    'outs', cast(side.other_side_data->'chart'->>'outs_full' as int),
                    'is_pitcher', cast(side.other_side_data->'chart'->>'is_pitcher' as boolean),
                    'ip', cast(side.other_side_data->>'ip' as int),
                    'speed', cast(side.other_side_data->'speed'->>'speed' as int),
                    'hand', side.other_side_data->>'hand',
                    'positions_and_defense_string', side.other_side_data->>'positions_and_defense_string',
                    'positions_list', side.other_side_data->'positions_list',
                    'icons_list', side.other_side_data->'icons',
                    'chart_ranges', side.other_side_data->'chart'->'ranges',
                    'stat_highlights_list', side.other_side_data->'image'->'stat_highlights_list'
                )) end as two_way,
                -- WHAT THE ROW'S OWN SIDE IS WORTH: A TWO-WAY ROSTER SLOT'S COST, OTHERWISE THE SAME AS `points`
                cast(side.card_data->>'points' as int) as side_points,
                -- POINTS SORT KEYS (SEE `side`): `points`/`points_vs` EXCEPT ON TWO-WAY CARDS
                side.card_rank_points as rank_points,
                side.card_rank_points_vs as rank_points_vs,
                -- 'HITTER'/'PITCHER' ON TWO-WAY CARDS: THE SIDE A SEARCH SHOWS FIRST AND RANKS BY
                two_way_primary.side as two_way_primary_side
                
            from (
                -- ONE ROW PER CARD, PLUS ONE PER TWO-WAY CARD FOR ITS PITCHING SIDE. ONLY ID-BASED COLUMNS HERE:
                -- card_data IS READ IN `side`, AFTER THE JOIN, SO UNMATCHED CARDS ARE NEVER DETOASTED
                select
                    dim_card.*,
                    two_way.is_two_way_card,
                    case when two_way.is_two_way_card then 'HITTER' end as two_way_side,
                    dim_card.player_id as row_id,
                    dim_card.id as side_card_id,
                    case when two_way.is_two_way_card then left(dim_card.player_id, -length('{two_way_id_suffix}')) else dim_card.player_id end as stats_id
                from internal.dim_card as dim_card
                cross join lateral (
                    select right(dim_card.player_id, length('{two_way_id_suffix}')) = '{two_way_id_suffix}' as is_two_way_card
                ) as two_way
                union all
                select
                    dim_card.*,
                    true,
                    'PITCHER',
                    dim_card.player_id || '{pitcher_id_suffix}',
                    -- ITS OWN card_id, SO A ROSTER CAN HOLD THE TWO SIDES IN SEPARATE SLOTS (SEE TwoWayCardId)
                    dim_card.player_id || '{pitcher_id_suffix}-' || dim_card.showdown_set,
                    left(dim_card.player_id, -length('{two_way_id_suffix}')) || '{pitcher_id_suffix}'
                from internal.dim_card as dim_card
                where right(dim_card.player_id, length('{two_way_id_suffix}')) = '{two_way_id_suffix}'
            ) as dim_card
            cross join lateral (
                -- A TWO-WAY CARD'S PRIMARY SIDE BY VOLUME (SEE CardBotPlayingTime), THE SAME ON BOTH ROWS. NULL ON OTHER CARDS
                select case when dim_card.is_two_way_card then {two_way_primary_side} end as side
            ) as two_way_primary
            cross join lateral (
                select
                    -- THE ROW'S OWN SIDE, AND A SUMMARY SOURCE FOR THE TWO-WAY CARD'S OTHER SIDE
                    case when dim_card.two_way_side = 'PITCHER' then dim_card.card_data->'two_way' else dim_card.card_data end as card_data,
                    case when dim_card.two_way_side = 'PITCHER' then dim_card.card_data else dim_card.card_data->'two_way' end as other_side_data,
                    -- THE CARD'S COST: THE TOTAL ON TWO-WAY CARDS, OTHERWISE THE CARD'S OWN POINTS
                    coalesce(cast(dim_card.card_data->>'total_points' as int), cast(dim_card.card_data->>'points' as int)) as card_points,
                    -- VARIABLE SPEED (2000/2001 HITTERS) PLUS A TWO-WAY CARD'S PITCHING POINTS
                    case when dim_card.two_way_side = 'PITCHER' then null else
                        cast(dim_card.card_data->'variable_speed_variant'->>'points' as int)
                            + coalesce(cast(dim_card.card_data->'two_way'->>'points' as int), 0)
                    end as card_points_vs,
                    -- WHERE A POINTS SORT RANKS THE CARD: ITS PRIMARY SIDE'S POINTS ON TWO-WAY CARDS (BOTH ROWS), SO A
                    -- TWO-WAY CARD SITS NEXT TO THAT SIDE'S SINGLE-ROLE CARD INSTEAD OF ABOVE EVERYONE AT ITS TOTAL
                    case two_way_primary.side
                        when 'PITCHER' then cast(dim_card.card_data->'two_way'->>'points' as int)
                        when 'HITTER' then cast(dim_card.card_data->>'points' as int)
                        else coalesce(cast(dim_card.card_data->>'total_points' as int), cast(dim_card.card_data->>'points' as int))
                    end as card_rank_points,
                    -- SAME UNDER VARIABLE SPEED (2000/2001 HITTERS): NULL WHEN THE CARD HAS NO VARIANT OR RANKS BY ITS PITCHING SIDE
                    case when two_way_primary.side = 'PITCHER' then null
                        else cast(dim_card.card_data->'variable_speed_variant'->>'points' as int)
                    end as card_rank_points_vs
            ) as side
            join player_season_stats
                on player_season_stats.id = dim_card.stats_id
            left join internal.dim_player_id_map as id_map
                on id_map.bref_id = player_season_stats.bref_id
            left join internal.dim_team_years as team_years
                on team_years.year = player_season_stats.year 
                and team_years.team = player_season_stats.team_id
            left join internal.dim_auto_image as exact_img_match
                on player_season_stats.year::text = exact_img_match.year
                and (
                    player_season_stats.bref_id = exact_img_match.player_id
                    or player_season_stats.mlb_id::text = exact_img_match.player_id
                )
                and coalesce(player_season_stats.player_type_override, 'n/a') = coalesce(exact_img_match.player_type_override, 'n/a')
                and player_season_stats.team_id = exact_img_match.team_id
                and exact_img_match.is_postseason = FALSE
                and exact_img_match.is_wbc = FALSE
            left join lateral (
                -- MOST RECENTLY BUILT card_bot ROW FOR THE PRIOR YEAR, USED FOR YEAR-OVER-YEAR POINTS CHANGE
                -- VARIABLE SPEED POINTS COME FROM dim_card, SINCE THE PRIOR YEAR'S card_bot ROW MAY BE REFRESHED IN THIS SAME RUN
                select prior_year_bot.points, cast(prior_year_dim.card_data->'variable_speed_variant'->>'points' as int) as points_vs
                from card_bot as prior_year_bot
                left join internal.dim_card as prior_year_dim
                    on prior_year_dim.id = prior_year_bot.card_id
                where prior_year_bot.bref_id = player_season_stats.bref_id
                    and prior_year_bot.year = player_season_stats.year - 1
                    and prior_year_bot.showdown_set = dim_card.showdown_set
                    and coalesce(prior_year_bot.player_type_override, 'n/a') = coalesce(player_season_stats.player_type_override, 'n/a')
                    and coalesce(prior_year_bot.is_two_way_card, false) = dim_card.is_two_way_card
                order by prior_year_bot.showdown_bot_version desc, prior_year_bot.updated_at desc
                limit 1
            ) as prior_year_card on true
            left join internal.dim_season_status as season_status
                on season_status.year = player_season_stats.year
            cross join lateral (
                select
                    case
                        when player_season_stats.year < extract(year from now())::int then 1.0
                        else least(1.0, greatest(0.1, (now()::date - make_date(player_season_stats.year, 4, 1))::float / 183.0))
                    end as season_progress
            ) as season_calc
        '''.replace('{two_way_id_suffix}', two_way_id_suffix).replace('{pitcher_id_suffix}', pitcher_id_suffix) \
            .replace('{small_sample_own_side}', CardBotPlayingTime.small_sample_sql(
                CardBotPlayingTime.jsonb_positions('side.card_data'), 'player_season_stats.ip', 'player_season_stats.pa',
            )) \
            .replace('{small_sample_other_side}', CardBotPlayingTime.small_sample_sql(
                CardBotPlayingTime.jsonb_positions('side.other_side_data'),
                "cast(nullif(side.other_side_data->'stats'->>'IP', '') as numeric)",
                "cast(nullif(side.other_side_data->'stats'->>'PA', '') as numeric)",
            )) \
            .replace('{two_way_primary_side}', CardBotPlayingTime.primary_side_sql(
                CardBotPlayingTime.volume_ratio_sql(
                    CardBotPlayingTime.jsonb_positions('dim_card.card_data'),
                    "cast(nullif(dim_card.card_data->'stats'->>'IP', '') as numeric)",
                    "cast(nullif(dim_card.card_data->'stats'->>'PA', '') as numeric)",
                ),
                CardBotPlayingTime.volume_ratio_sql(
                    CardBotPlayingTime.jsonb_positions("(dim_card.card_data->'two_way')"),
                    "cast(nullif(dim_card.card_data->'two_way'->'stats'->>'IP', '') as numeric)",
                    "cast(nullif(dim_card.card_data->'two_way'->'stats'->>'PA', '') as numeric)",
                ),
            ))
        
        # CARD_BOT COLUMNS. COLUMNS ADDED AFTER THE TABLE WAS FIRST BUILT ARE ALSO IN `added_columns`
        # SO EXISTING TABLES PICK THEM UP WITHOUT A DROP
        create_table_sql = """
            CREATE TABLE {if_not_exists} card_bot (
                id text NOT NULL,
                year integer,
                bref_id text,
                mlb_id integer,
                name text,
                player_type text,
                player_type_override text,
                is_two_way boolean,
                primary_positions text[],
                secondary_positions text[],
                g integer,
                gs integer,
                pa integer,
                real_ip numeric,
                lg_id text,
                team_id text,
                team_id_list text[],
                team_games_played_dict jsonb,
                team_override text,
                stats_modified_date timestamp,
                card_modified_date timestamp,
                card_id text,
                card_year text,
                showdown_set text,
                showdown_bot_version text,
                expansion text,
                edition text,
                set_number text,
                points integer,
                points_estimated integer,
                points_diff_estimated_vs_actual integer,
                points_change integer,
                points_change_yoy integer,
                nationality text,
                organization text,
                league text,
                team text,
                color_primary text,
                color_secondary text,
                positions_and_defense jsonb,
                positions_and_defense_string text,
                positions_list text[],
                ip integer,
                speed integer,
                hand text,
                speed_letter text,
                speed_full text,
                speed_or_ip integer,
                icons_list text[],
                awards_list text[],
                is_hof boolean,
                stat_highlights_list jsonb,
                is_small_sample_size boolean,
                real_pa integer,
                real_g integer,
                real_gs integer,
                real_bwar numeric,
                real_dwar numeric,
                real_batting_avg numeric,
                real_onbase_perc numeric,
                real_slugging_perc numeric,
                real_onbase_plus_slugging numeric,
                real_onbase_plus_slugging_plus numeric,
                real_earned_run_avg numeric,
                real_whip numeric,
                real_h integer,
                real_1b integer,
                real_2b integer,
                real_3b integer,
                real_hr integer,
                real_sb integer,
                real_so integer,
                real_bb integer,
                real_w integer,
                real_sv integer,
                command integer,
                outs integer,
                is_pitcher boolean,
                is_chart_outlier boolean,
                chart_ranges jsonb,
                chart_values jsonb,
                is_errata boolean,
                notes text,
                image_match_type text,
                image_ids jsonb,
                updated_at timestamp,
                status text DEFAULT 'live',
                points_vs integer,
                points_change_yoy_vs integer,
                speed_vs integer,
                speed_letter_vs text,
                speed_full_vs text,
                speed_or_ip_vs integer,
                is_two_way_card boolean DEFAULT false,
                two_way_side text,
                two_way jsonb,
                side_points integer,
                rank_points integer,
                rank_points_vs integer,
                two_way_primary_side text,
                PRIMARY KEY (id, showdown_set, showdown_bot_version)
            );
        """
        added_columns = ["status text DEFAULT 'final'",'points_vs integer','points_change_yoy_vs integer', 'speed_vs integer', 'speed_letter_vs text', 'speed_full_vs text', 'speed_or_ip_vs integer', 'is_two_way_card boolean DEFAULT false', 'two_way jsonb', 'two_way_side text', 'side_points integer', 'rank_points integer', 'rank_points_vs integer', 'two_way_primary_side text']

        # SHOOT MESSAGE TO USER WHILE THE VIEW IS REBUILDING (IF DROPPED)
        if drop_existing:
            self.update_feature_status(
                feature_name='explore',
                message='The Explore data is being upgraded, this may take several minutes. Please check back soon!',
                is_disabled=True
            )

        print("Building card_bot table. This may take several minutes...")

        # SET TIMEOUT TO 30 MINUTES FOR LARGE REFRESHES
        cursor = self.connection.cursor()
        try:
            cursor.execute("SET statement_timeout = %s;", ('30min',))
            
            # CREATE TABLE IF NOT EXISTS (first time setup)
            cursor.execute(create_table_sql.format(if_not_exists="IF NOT EXISTS"))
            for column in added_columns:
                cursor.execute(f"ALTER TABLE card_bot ADD COLUMN IF NOT EXISTS {column};")
            print("  → Ensured card_bot table exists.")
            if not drop_existing:
                self._backfill_card_bot_rank_points(cursor)
            
            # DROP AND RECREATE IF REQUESTED
            if drop_existing:
                cursor.execute("DROP TABLE IF EXISTS card_bot CASCADE;")
                print("  → Dropped existing card_bot table.")
                cursor.execute(create_table_sql.format(if_not_exists=""))
                print("  → Created new card_bot table.")
            
            # BUILD INCREMENTAL UPDATE QUERY
            if full_refresh or drop_existing:
                # Full refresh - process all records
                where_clause = "WHERE TRUE"
                print("  → Performing full refresh of all records.")
            else:
                # Incremental - only process changed records
                # Get the last update timestamp from card_bot
                cursor.execute("SELECT MAX(updated_at) FROM card_bot;")
                result = cursor.fetchone()
                last_update = result[0] if result and result[0] else '1900-01-01'
                
                where_clause = f"""
                WHERE (
                    player_season_stats.modified_date > '{last_update}'
                    OR dim_card.modified_date > '{last_update}'
                    OR EXISTS (
                        SELECT 1 FROM internal.dim_auto_image dai
                        WHERE
                        (dai.player_id = player_season_stats.bref_id
                            OR dai.player_id = player_season_stats.mlb_id::text)
                        AND dai.year = player_season_stats.year::text
                        AND dai.image_modified_date > '{last_update}'
                    )
                    OR EXISTS (
                        SELECT 1 FROM internal.dim_season_status dss
                        WHERE dss.year = player_season_stats.year
                        AND dss.modified_at > '{last_update}'
                    )
                    {f"OR player_season_stats.year IN ({', '.join(str(int(year)) for year in years)})" if years else ''}
                )
                """
                print(f"  → Performing incremental refresh for records modified after {last_update}.")
            
            # Build full query with WHERE clause
            full_query = f"{sql_logic} {where_clause}"
            
            # UPSERT into card_bot
            upsert_query = f"""
                INSERT INTO card_bot (
                    id, year, bref_id, mlb_id, name, player_type, player_type_override, is_two_way, is_two_way_card, two_way_side,
                    primary_positions, secondary_positions, g, gs, pa, real_ip, lg_id, team_id,
                    team_id_list, team_games_played_dict, team_override, stats_modified_date, card_modified_date,
                    card_id, card_year, showdown_set, showdown_bot_version, expansion, edition, set_number,
                    points, points_estimated, points_diff_estimated_vs_actual, points_change, points_change_yoy,
                    nationality, organization,
                    league, team, color_primary, color_secondary, positions_and_defense,
                    positions_and_defense_string, positions_list, ip, speed, hand, speed_letter, speed_full,
                    speed_or_ip, icons_list, awards_list, is_hof, stat_highlights_list, is_small_sample_size,
                    real_pa, real_g, real_gs, real_bwar, real_dwar, real_batting_avg, real_onbase_perc,
                    real_slugging_perc, real_onbase_plus_slugging, real_onbase_plus_slugging_plus,
                    real_earned_run_avg, real_whip, real_h, real_1b, real_2b, real_3b, real_hr, real_sb,
                    real_so, real_bb, real_w, real_sv, command, outs, is_pitcher, is_chart_outlier,
                    chart_ranges, chart_values, is_errata, notes, image_match_type, image_ids, status, updated_at,
                    points_vs, points_change_yoy_vs, speed_vs, speed_letter_vs, speed_full_vs, speed_or_ip_vs, two_way, side_points, rank_points, rank_points_vs, two_way_primary_side
                )
                SELECT * FROM ({full_query}) as source_data
                ON CONFLICT (id, showdown_set, showdown_bot_version)
                DO UPDATE SET
                    year = EXCLUDED.year,
                    bref_id = EXCLUDED.bref_id,
                    -- NEVER CLOBBER A KNOWN MLB ID WITH NULL: OLDER player_season_stats ROWS LACK IT, AND
                    -- AN IMAGE-TRIGGERED REFRESH WOULD OTHERWISE WIPE IT (DROPS PLAYERS FROM HISTORICAL ROSTERS)
                    mlb_id = COALESCE(EXCLUDED.mlb_id, card_bot.mlb_id),
                    name = EXCLUDED.name,
                    player_type = EXCLUDED.player_type,
                    player_type_override = EXCLUDED.player_type_override,
                    is_two_way = EXCLUDED.is_two_way,
                    is_two_way_card = EXCLUDED.is_two_way_card,
                    two_way_side = EXCLUDED.two_way_side,
                    primary_positions = EXCLUDED.primary_positions,
                    secondary_positions = EXCLUDED.secondary_positions,
                    g = EXCLUDED.g,
                    gs = EXCLUDED.gs,
                    pa = EXCLUDED.pa,
                    real_ip = EXCLUDED.real_ip,
                    lg_id = EXCLUDED.lg_id,
                    team_id = EXCLUDED.team_id,
                    team_id_list = EXCLUDED.team_id_list,
                    team_games_played_dict = EXCLUDED.team_games_played_dict,
                    team_override = EXCLUDED.team_override,
                    stats_modified_date = EXCLUDED.stats_modified_date,
                    card_modified_date = EXCLUDED.card_modified_date,
                    card_id = EXCLUDED.card_id,
                    card_year = EXCLUDED.card_year,
                    showdown_set = EXCLUDED.showdown_set,
                    showdown_bot_version = EXCLUDED.showdown_bot_version,
                    expansion = EXCLUDED.expansion,
                    edition = EXCLUDED.edition,
                    set_number = EXCLUDED.set_number,
                    points = EXCLUDED.points,
                    points_estimated = EXCLUDED.points_estimated,
                    points_diff_estimated_vs_actual = EXCLUDED.points_diff_estimated_vs_actual,
                    points_change = EXCLUDED.points_change,
                    points_change_yoy = EXCLUDED.points_change_yoy,
                    nationality = EXCLUDED.nationality,
                    organization = EXCLUDED.organization,
                    league = EXCLUDED.league,
                    team = EXCLUDED.team,
                    color_primary = EXCLUDED.color_primary,
                    color_secondary = EXCLUDED.color_secondary,
                    positions_and_defense = EXCLUDED.positions_and_defense,
                    positions_and_defense_string = EXCLUDED.positions_and_defense_string,
                    positions_list = EXCLUDED.positions_list,
                    ip = EXCLUDED.ip,
                    speed = EXCLUDED.speed,
                    hand = EXCLUDED.hand,
                    speed_letter = EXCLUDED.speed_letter,
                    speed_full = EXCLUDED.speed_full,
                    speed_or_ip = EXCLUDED.speed_or_ip,
                    icons_list = EXCLUDED.icons_list,
                    awards_list = EXCLUDED.awards_list,
                    is_hof = EXCLUDED.is_hof,
                    stat_highlights_list = EXCLUDED.stat_highlights_list,
                    is_small_sample_size = EXCLUDED.is_small_sample_size,
                    real_pa = EXCLUDED.real_pa,
                    real_g = EXCLUDED.real_g,
                    real_gs = EXCLUDED.real_gs,
                    real_bwar = EXCLUDED.real_bwar,
                    real_dwar = EXCLUDED.real_dwar,
                    real_batting_avg = EXCLUDED.real_batting_avg,
                    real_onbase_perc = EXCLUDED.real_onbase_perc,
                    real_slugging_perc = EXCLUDED.real_slugging_perc,
                    real_onbase_plus_slugging = EXCLUDED.real_onbase_plus_slugging,
                    real_onbase_plus_slugging_plus = EXCLUDED.real_onbase_plus_slugging_plus,
                    real_earned_run_avg = EXCLUDED.real_earned_run_avg,
                    real_whip = EXCLUDED.real_whip,
                    real_h = EXCLUDED.real_h,
                    real_1b = EXCLUDED.real_1b,
                    real_2b = EXCLUDED.real_2b,
                    real_3b = EXCLUDED.real_3b,
                    real_hr = EXCLUDED.real_hr,
                    real_sb = EXCLUDED.real_sb,
                    real_so = EXCLUDED.real_so,
                    real_bb = EXCLUDED.real_bb,
                    real_w = EXCLUDED.real_w,
                    real_sv = EXCLUDED.real_sv,
                    command = EXCLUDED.command,
                    outs = EXCLUDED.outs,
                    is_pitcher = EXCLUDED.is_pitcher,
                    is_chart_outlier = EXCLUDED.is_chart_outlier,
                    chart_ranges = EXCLUDED.chart_ranges,
                    chart_values = EXCLUDED.chart_values,
                    is_errata = EXCLUDED.is_errata,
                    notes = EXCLUDED.notes,
                    image_match_type = EXCLUDED.image_match_type,
                    image_ids = EXCLUDED.image_ids,
                    status = EXCLUDED.status,
                    updated_at = EXCLUDED.updated_at,
                    points_vs = EXCLUDED.points_vs,
                    points_change_yoy_vs = EXCLUDED.points_change_yoy_vs,
                    speed_vs = EXCLUDED.speed_vs,
                    speed_letter_vs = EXCLUDED.speed_letter_vs,
                    speed_full_vs = EXCLUDED.speed_full_vs,
                    speed_or_ip_vs = EXCLUDED.speed_or_ip_vs,
                    two_way = EXCLUDED.two_way,
                    side_points = EXCLUDED.side_points,
                    rank_points = EXCLUDED.rank_points,
                    rank_points_vs = EXCLUDED.rank_points_vs,
                    two_way_primary_side = EXCLUDED.two_way_primary_side;
            """
            
            cursor.execute(upsert_query)
            rows_affected = cursor.rowcount
            print(f"  → Processed {rows_affected} records.")

            # CREATE INDEXES IF NOT EXISTS
            self.build_card_bot_indexes()

            # RUN ANALYZE
            cursor.execute("ANALYZE card_bot;")
            print("  → Analyzed card_bot table.")
            
            self.connection.commit()
            
            # REMOVE STATUS MESSAGE IF SUCCESSFUL
            if drop_existing:
                self.update_feature_status(
                    feature_name='explore',
                    message=None,
                    is_disabled=False
                )
            
            return True
            
        except Exception as e:
            print(f"Error building card_bot table: {e}")
            traceback.print_exc()
            self.connection.rollback()
            
            # REMOVE STATUS MESSAGE ON ERROR
            if drop_existing:
                self.update_feature_status(
                    feature_name='explore',
                    message=None,
                    is_disabled=False
                )
            
            return False
        finally:
            if cursor:
                cursor.close()

    def build_card_bot_indexes(self) -> None:
        """Ensure every card_bot index exists. Idempotent; called at the end of build_card_bot_view."""
        if not self.connection:
            return
        with self.connection.cursor() as cursor:
            cursor.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_card_bot_card_set_version
                ON card_bot (id, showdown_set, showdown_bot_version);
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_card_bot_modified_dates
                ON card_bot (stats_modified_date, card_modified_date);
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_card_bot_updated_at
                ON card_bot (updated_at);
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_card_bot_card_id
                ON card_bot (card_id);
            """)
            print("  → Ensured indexes exist.")

            # EXPLORE / CARD SEARCH INDEXES (fetch_card_list)
            # Built CONCURRENTLY so the explore page isn't blocked while they build - requires
            # running outside a transaction, which holds because the pool sets autocommit. A
            # failed CONCURRENTLY build leaves an INVALID index behind; drop it and rerun.
            #
            # idx_card_bot_set_rank_points: the default explore query is `showdown_set = X AND
            # organization = 'MLB' AND NOT is_small_sample_size ORDER BY rank_points DESC NULLS LAST,
            # bref_id, year LIMIT 50` (a points sort ranks two-way cards by their primary side, see
            # `_card_list_sort_column`). Leading with (set, points, bref_id, year) in the query's
            # exact sort order lets the planner walk the index in order and stop after 50 matches
            # instead of bitmap-scanning all ~92K rows of the set (~2KB each) into a top-N sort.
            # organization / is_small_sample_size / year range are trailing key columns so they're
            # checked inside the index (no heap fetch for rejected entries) without being required
            # for the ordering - so the index still applies when those filters are absent.
            #
            # idx_card_bot_set_rank_points_vs: the same query with `variable_speed`, which sorts on
            # `coalesce(rank_points_vs, rank_points)` (see `_card_list_sort_column`). The expression must match it exactly.
            #
            # They replace idx_card_bot_set_points(_vs), which matched the pre-two-way points sort. Those
            # are NOT dropped here: this build runs before the deploy that switches the sort to rank_points,
            # and the live code needs them until then. Drop them by hand once the deploy is live:
            #   DROP INDEX CONCURRENTLY IF EXISTS idx_card_bot_set_points;
            #   DROP INDEX CONCURRENTLY IF EXISTS idx_card_bot_set_points_vs;
            #
            # idx_card_bot_name_trgm: the `search` filter is `replace(lower(name), '.', '') ILIKE
            # '%text%'`; a leading-wildcard pattern can only be indexed by pg_trgm. The expression
            # must match the filter in fetch_card_list exactly for the planner to use it.
            for index_sql in [
                """
                CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_card_bot_set_rank_points
                    ON card_bot (showdown_set, rank_points DESC NULLS LAST, bref_id, year, organization, is_small_sample_size);
                """,
                """
                CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_card_bot_set_rank_points_vs
                    ON card_bot (showdown_set, (coalesce(rank_points_vs, rank_points)) DESC NULLS LAST, bref_id, year, organization, is_small_sample_size);
                """,
                "CREATE EXTENSION IF NOT EXISTS pg_trgm;",
                """
                CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_card_bot_name_trgm
                    ON card_bot USING gin (replace(lower(name), '.', '') gin_trgm_ops);
                """,
            ]:
                try:
                    cursor.execute(index_sql)
                except Exception as e:
                    print(f"  → Skipped index: {e}")

    def build_app_schema(self) -> None:
        """Create/upgrade every app-owned table and index in dependency order. Idempotent, so it
        is safe to re-run; it only creates schema, it never populates data (the historical / era /
        ASG roster imports under `showdown_bot teams` do that).

        Order matters: sim_season FKs user_teams, sim_lobby references sim_job + user_teams, and
        challenge tables ALTER both user_teams and sim_season.
        """
        if not self.connection:
            print("No database connection available.")
            return
        steps = [
            ("user_settings",             self.build_user_settings_table),
            ("user_image_libraries",      self.build_user_image_libraries_table),
            ("game_rulesets",             self.build_game_rulesets_table),
            ("feature_flags",             self.build_feature_flags_table),
            ("user_teams",                self.build_user_teams_table),
            ("asg_roster",                self.build_asg_roster_table),
            ("team_collection",           self.build_team_collection_table),
            ("sim_job / sim_season",      self.build_sim_job_table),
            ("sim_lobby",                 self.build_sim_lobby_tables),
            ("challenge tables",          self.build_challenge_tables),
            ("sim_game",                  self.build_sim_game_table),
            ("sim_faceoff",               self.build_sim_faceoff_tables),
            ("live_game",                 self.build_live_game_tables),
            ("releases",                  self.build_releases_table),
            ("league tables",             self.build_league_tables),
            ("comments",                  self.build_comments_table),
            ("notifications",             self.build_notifications_table),
            ("historical team tables",   self.build_historical_team_tables),
            ("era team tables",           self.build_era_team_tables),
            ("card_bot indexes",          self.build_card_bot_indexes),
            ("card_wotc indexes",         self.build_card_wotc_indexes),
            ("player_season_stats",       self.create_player_season_stats_table),
        ]
        for label, step in steps:
            print(f"→ {label}...")
            step()
        print("✅ Schema up to date.")

    def build_team_search_view(self, drop_existing:bool = False) -> None:
        """Build or refresh the team_search materialized view. Used in the explore for filtering
        
        Args:
            drop_existing: If True, drop the existing view before creating a new one.
        """

        sql_logic = '''
            with teams as (
  
                select 
                organization, 
                league, 
                team, 
                min(year) as min_year, 
                max(year) as max_year, 
                count(*) as cards
                
                from card_bot
                where true
                and league != 'MLB'
                and is_two_way_card IS NOT TRUE
                group by 1,2,3
            
            )
            
            select *
            from teams
            order by team
        '''
        return self._build_materialized_view(
            view_name='team_search',
            sql_logic=sql_logic,
            indexes=[],
            drop_existing=drop_existing
        )

# ------------------------------------------------------------------------
# EXTENSIONS
# ------------------------------------------------------------------------

    def _build_extensions(self) -> None:
        """Create necessary extensions in the database."""

        # RETURN IF NO CONNECTION
        if self.connection is None:
            print("No database connection available for creating extensions.")
            return
        
        create_extension_statements = [
            "CREATE EXTENSION IF NOT EXISTS unaccent;"
        ]
        db_cursor = self.connection.cursor()
        try:
            for statement in create_extension_statements:
                db_cursor.execute(statement)
        except:
            return
        finally:
            db_cursor.close()

# ------------------------------------------------------------------------
# TABLES
# ------------------------------------------------------------------------

    def create_player_season_stats_table(self, table_suffix:str='') -> None:
        """"""

        # RETURN IF NO CONNECTION
        if self.connection is None:
            return
        
        create_table_statement = f'''
            CREATE TABLE IF NOT EXISTS player_season_stats{table_suffix}(
                id varchar(100) PRIMARY KEY,
                year int NOT NULL,
                bref_id VARCHAR(10),
                mlb_id INT,
                historical_date TEXT,
                name VARCHAR(48) NOT NULL,
                player_type VARCHAR(10),
                player_type_override VARCHAR(10),
                is_two_way BOOLEAN,
                primary_positions TEXT [],
                secondary_positions TEXT [],
                g INT,
                gs INT,
                pa INT,
                ip FLOAT,
                lg_id VARCHAR(10),
                team_id VARCHAR(10),
                team_id_list TEXT [],
                team_games_played_dict JSONB,
                team_override VARCHAR(8),
                created_date TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                modified_date TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                stats JSONB,
                stats_modified_date timestamp without time zone DEFAULT now(),
                war double precision
            );'''
        db_cursor = self.connection.cursor()
        try:
            db_cursor.execute(create_table_statement)
        except:
            return

        # Every season-scoped read (sim playing-time probe, fetch_all_stats_from_archive) filters
        # on `year` plus `historical_date IS NULL` / `= date`; without this the table's only index
        # is the PK, so each one seq-scans ~94K rows (~160MB, 600ms+) to return one season.
        # CONCURRENTLY so archive writes aren't blocked - fine here since the pool sets autocommit.
        try:
            db_cursor.execute(f"""
                CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_player_season_stats{table_suffix}_year_snapshot
                    ON player_season_stats{table_suffix} (year, historical_date);
            """)
        except Exception as e:
            print(f"Skipped idx_player_season_stats{table_suffix}_year_snapshot: {e}")

    def build_auto_image_table(self, refresh_explore: bool=False, drop_existing:bool = False) -> None:
        """Creates and replaces the internal.dim_auto_image table in the database."""
 
        # RETURN IF NO CONNECTION
        if self.connection is None:
            print("No database connection available for fetching auto-generated image metadata.")
            return

        # FETCH IMAGE METADATA FROM GOOGLE DRIVE
        print("Fetching auto-generated image metadata from Google Drive...")
        image_metadata = fetch_image_metadata(
            folder_id=Set._2000.player_image_gdrive_folder_id, 
            retries=3
        )
        print(f"Fetched metadata for {len(image_metadata)} files from Google Drive.")
        
        # TRANSFORM INTO DICT WITH {image_name: {image_ids: {BG/CUT}, modified_date: datetime }}
        aggregated_images: dict[str, dict[str, Any]] = {}
        for item in image_metadata:
            image_name: str = item['name']
            if '-' not in image_name: continue
            image_id: str = item['id']
            last_modified_date_str: str = item['modifiedTime']
            created_date_str: str = item['createdTime']

            # CHECK IF MODIFIED DATE IS AFTER 1970-01-01. IF SO USE THAT, ELSE USE CREATED DATE
            modified_date = datetime.fromisoformat(last_modified_date_str.replace('Z', '+00:00'))
            if modified_date.year <= 1970:
                modified_date = datetime.fromisoformat(created_date_str.replace('Z', '+00:00'))

            image_name_without_type = image_name.split('-', 1)[-1]  # Remove prefix before first '-'
            updated_dict = aggregated_images.get(image_name_without_type, {'image_ids': {}, 'modified_date': None})
            if 'BG' in image_name:
                updated_dict['image_ids']['BG'] = image_id
            elif 'CUT' in image_name:
                updated_dict['image_ids']['CUT'] = image_id

            if updated_dict['modified_date'] is None or modified_date > updated_dict['modified_date']:
                updated_dict['modified_date'] = modified_date

            aggregated_images[image_name_without_type] = updated_dict
    
        # PARSE NAMES AND STORE AS CLASSES
        auto_image_entries: list[dict] = []
        for image_name, image_data in aggregated_images.items():
            auto_image_file = AutoImageFile.from_name_without_component(image_name)
            # TWO-WAY IMAGES ARE RENDER ALTERNATES, NOT REGULAR COVERAGE (AND WOULD COLLIDE WITH THE REGULAR IMAGE'S ROW)
            if auto_image_file is None or auto_image_file.is_two_way:
                continue
            # FICTIONAL PLAYERS AREN'T IN ANY SET OR RELEASE POOL THIS INDEX SERVES (AND THEIR IDS ARE LONGER THAN player_id ALLOWS)
            if is_fictional_id(auto_image_file.player_id):
                continue
            auto_image_entries.append({
                **auto_image_file.model_dump(exclude={'component'}),
                'image_ids': image_data.get('image_ids', {}),
                'modified_date': image_data.get('modified_date'),
            })

        # DATABASE OPERATIONS
        db_cursor = self.connection.cursor()

        # CHECK IF TABLE EXISTS
        table_exists_query = """
            SELECT EXISTS (
                SELECT 1
                FROM information_schema.tables
                WHERE table_name = 'dim_auto_image'
            );
        """
        db_cursor.execute(table_exists_query)
        table_exists = db_cursor.fetchone()[0]
        truncate_or_drop_table_statement = None
        if table_exists:
            print("dim_auto_image table exists. It will be replaced with new data.")
        
            # TRUNCATE THE EXISTING TABLE
            if drop_existing:
                truncate_or_drop_table_statement = '''
                    DROP TABLE IF EXISTS internal.dim_auto_image CASCADE;
                '''
            else:
                truncate_or_drop_table_statement = '''
                    TRUNCATE TABLE internal.dim_auto_image;
                '''
        create_table_statement = f'''
            CREATE TABLE IF NOT EXISTS internal.dim_auto_image(
                year VARCHAR(20) NOT NULL,
                player_id VARCHAR(10) NOT NULL,
                player_name VARCHAR(48) NOT NULL,
                team_id VARCHAR(10),
                player_type_override VARCHAR(10),
                is_postseason BOOLEAN DEFAULT FALSE,
                is_wbc BOOLEAN DEFAULT FALSE,
                image_ids JSONB,
                image_modified_date TIMESTAMP WITHOUT TIME ZONE,
                created_date TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
            );'''
        index_statement = '''
            CREATE UNIQUE INDEX IF NOT EXISTS idx_dim_auto_image
            ON internal.dim_auto_image (year, player_id, player_type_override, team_id, is_postseason, is_wbc);
        '''
        try:
            if truncate_or_drop_table_statement:
                db_cursor.execute(truncate_or_drop_table_statement)
            db_cursor.execute(create_table_statement)
            db_cursor.execute(index_statement)
        except Exception as e:
            print(f"Error occurred while setting up database tables: {e}")
            return
        
        # INSERT OR UPDATE ROWS
        insert_statement = """
            INSERT INTO internal.dim_auto_image (year, player_id, player_name, team_id, player_type_override, image_ids, is_postseason, is_wbc, image_modified_date) 
            VALUES %s
        """
        insert_values = []
        for entry in auto_image_entries:
            player_id = entry.get('player_id')
            year = entry.get('year')
            player_type_override = entry.get('player_type_override', None)
            team_id = entry.get('team_id', None)
            image_ids = entry.get('image_ids', {})
            is_postseason = entry.get('is_postseason', False)
            is_wbc = entry.get('is_wbc', False)
            modified_date = entry.get('modified_date', None)
            if isinstance(modified_date, datetime) and modified_date.tzinfo is not None:
                modified_date = modified_date.astimezone(timezone.utc).replace(tzinfo=None)
            if not player_id or not year:
                continue
            insert_values.append((
                year,
                player_id,
                entry.get('player_name'),
                team_id,
                player_type_override,
                image_ids,
                is_postseason,
                is_wbc,
                modified_date
            ))
        try:
            execute_values(db_cursor, insert_statement, insert_values)
            print(f"Inserted/Updated {len(insert_values)} rows into dim_auto_image table.")
        except Exception as e:
            print(f"Error inserting/updating dim_auto_image data: {e}")
            self.connection.rollback()
            return
        finally:
            db_cursor.close()

        
        # REFRESH EXPLORE (DOWNSTREAM DEPENDENCY)
        if refresh_explore:
            self.refresh_explore_views()

    def get_auto_images(self) -> tuple[list[AutoImageFile], Optional[datetime]]:
        """Every Showdown Bot library image in internal.dim_auto_image (a few thousand rows).

        Returns:
          Tuple of the parsed images and the newest image modified date (UTC, naive), which is
          when the table was last synced up to.
        """
        rows = self.execute_query(sql.SQL('''
            SELECT year, player_id, player_name, team_id, player_type_override, is_postseason, is_wbc, image_modified_date
            FROM internal.dim_auto_image
        '''))
        images = [
            AutoImageFile(**{k: v for k, v in row.items() if k != 'image_modified_date' and v is not None})
            for row in rows
        ]
        synced_through = max((row['image_modified_date'] for row in rows if row.get('image_modified_date')), default=None)
        return images, synced_through

    def build_season_stat_range_table(self, drop_existing:bool = False) -> None:
        """
        Build the table and indexes needed to support season stat ranges. Used for percentiles in custom card builder
        
        Args:
            drop_existing: If True, drop the existing table before creating a new one.
        
        Returns:
            None
        """
        if not self.connection:
            print("No database connection available for building season stat range table.")
            return
        
        if drop_existing:
            drop_table_sql = '''
                DROP TABLE IF EXISTS internal.dim_season_stat_ranges CASCADE;
            '''
            with self.connection.cursor() as cur:
                cur.execute(drop_table_sql)
        
        create_table_sql = '''
            CREATE TABLE IF NOT EXISTS internal.dim_season_stat_ranges AS (
                with

                year_thresholds as (

                    select
                        year,
                        max(g) as max_games,
                        round(max(g) * 2.1) as min_pa_hitter,
                        round(max(g) * 1.25 / 4.16) as min_ip_pitcher
                    from player_season_stats
                    group by 1

                ),

                eligible as (

                    select
                        st.year,
                        st.player_type,
                        case
                            when st.player_type = 'PITCHER' then
                                case when st.gs::float / nullif(st.g, 0) >= 0.5 then 'SP' else 'RP' end
                            else null
                        end as pitcher_role,
                        th.min_ip_pitcher,
                        th.min_pa_hitter,
                        st.g,
                        st.gs,
                        st.pa,
                        st.ip,
                        st.war,
                        st.stats
                    from player_season_stats as st
                    join year_thresholds as th
                        on th.year = st.year
                    where
                        case
                            when st.player_type = 'PITCHER' then st.ip >= th.min_ip_pitcher
                            else st.pa >= th.min_pa_hitter
                        end

                ),
                json_stat_rows as (
                    select
                        e.year,
                        e.player_type,
                        e.pitcher_role,
                        j.key as stat_name,
                        j.value::numeric as stat_value
                    from eligible e
                    cross join lateral jsonb_each_text(coalesce(e.stats, '{}'::jsonb)) as j(key, value)
                    where
                        j.value ~ '^[-+]?(\\d+\\.?\\d*|\\.\\d+)$'
                        and j.key in (
                            'batting_avg','onbase_perc','slugging_perc','onbase_plus_slugging','onbase_plus_slugging_plus','wRcPlus',

                            'G','GS','IP','PA','AB','1B','2B','3B','HR','BB','SO','GB','FB','PU','SF',

                            'SB','sprint_speed','dWAR','bWAR','fWAR','earned_run_avg','whip'
                        )
                        and
                            case
                                when e.player_type = 'PITCHER' then j.key not in (
                                    'SB'
                                )
                                else true
                            end

                    union all

                    -- position-level defensive stats: keys like "C__drs", "1B__tzr"
                    select
                        e.year,
                        e.player_type,
                        e.pitcher_role,
                        upper(pstat.key) || '-' || pos.key as stat_name,
                        round(pstat.value::numeric, 4) as stat_value
                    from eligible e
                    cross join lateral jsonb_each(coalesce(e.stats->'positions', '{}'::jsonb)) as pos(key, val)
                    cross join lateral jsonb_each_text(coalesce(pos.val, '{}'::jsonb)) as pstat(key, value)
                    where
                        pstat.value ~ '^[-+]?(\\d+\\.?\\d*|\\.\\d+)$'
                        and pstat.key in ('g', 'drs', 'tzr', 'oaa')

                    -- add K/9 for pitchers
                    -- not included in stored stats
                    union all
                    select
                        year,
                        player_type,
                        pitcher_role,
                        'K/9' as stat_name,
                        case
                            when (stats->>'IP')::decimal = 0 then null
                            else round(
                                (stats->>'SO')::decimal * 9 / (
                                    floor((stats->>'IP')::decimal) +
                                    case round((stats->>'IP')::decimal % 1, 1)
                                        when 0.1 then 1.0/3.0
                                        when 0.2 then 2.0/3.0
                                        else 0
                                    end
                                ),
                                2
                            )
                        end as stat_value
                    from eligible
                    where
                        length((stats->>'SO')) > 0
                        and length((stats->>'IP')) > 0

                )
                select
                    r.year,
                    r.player_type,
                    r.pitcher_role,
                    r.stat_name,
                    percentile_cont(0.02) within group (order by r.stat_value) as stat_min,
                    percentile_cont(0.98) within group (order by r.stat_value) as stat_max,
                    count(*) as sample_size
                from json_stat_rows r
                group by r.year, r.player_type, r.pitcher_role, r.stat_name
            );
        '''
        create_index_sql = '''
            CREATE INDEX IF NOT EXISTS idx_season_stat_ranges_year_player_type ON internal.dim_season_stat_ranges (year, player_type, pitcher_role);
        '''
        with self.connection.cursor() as cur:
            cur.execute(create_table_sql)
            cur.execute(create_index_sql)
        
        cur.close()

# ------------------------------------------------------------------------
# LOGGING
# ------------------------------------------------------------------------

    def build_logging_tables(self) -> None:
        """Create necessary logging tables if they do not exist."""
        self.create_custom_card_logging_table()
        self.create_log_player_search_table()
        self.create_log_card_image_generation_table()
        self.create_log_card_id_lookup_table()
        self.create_log_event_table()
        # Admin dashboard rollup tables (filled nightly by `showdown_bot database rollup_admin_metrics`)
        from .admin_rollup import AdminRollup
        AdminRollup(self).ensure_tables()

# ------------------------------------------------------------------------
# USER SETTINGS
# ------------------------------------------------------------------------

    def build_user_settings_table(self) -> None:
        """Create the user settings table if it does not exist."""
        if not self.connection:
            print("No database connection available.")
            return
        schema_sql = "CREATE SCHEMA IF NOT EXISTS internal;"
        table_sql = """
            CREATE TABLE IF NOT EXISTS internal.user_settings (
                user_id TEXT NOT NULL PRIMARY KEY,
                theme VARCHAR(10) DEFAULT 'system',
                showdown_set VARCHAR(20) DEFAULT '2001',
                custom_card_form_settings JSONB,
                starred_teams JSONB,
                avatar_url TEXT,
                created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
            );
        """
        with self.connection.cursor() as cur:
            cur.execute(schema_sql)
            cur.execute(table_sql)
            cur.execute("""
                ALTER TABLE internal.user_settings
                    ADD COLUMN IF NOT EXISTS default_primary_color VARCHAR(50) DEFAULT '#1a3b5f';
            """)
            cur.execute("""
                ALTER TABLE internal.user_settings
                    ADD COLUMN IF NOT EXISTS default_secondary_color VARCHAR(50) DEFAULT '#9a362f';
            """)
            # ADD COLUMN IF NOT EXISTS above is a no-op once the column already exists, so it
            # won't pick up a changed DEFAULT on an already-migrated DB. Re-assert it here.
            cur.execute("""
                ALTER TABLE internal.user_settings
                    ALTER COLUMN default_primary_color SET DEFAULT '#1a3b5f';
            """)
            cur.execute("""
                ALTER TABLE internal.user_settings
                    ALTER COLUMN default_secondary_color SET DEFAULT '#9a362f';
            """)
            # ORDERED LIBRARY IDS SEARCHED FOR AUTO IMAGES (SEE ImageLibrary.ordered)
            cur.execute("""
                ALTER TABLE internal.user_settings
                    ADD COLUMN IF NOT EXISTS image_library_order JSONB;
            """)

    def get_user_settings(self, user_id: str) -> dict | None:
        """Fetch settings for the given Supabase user UUID. Returns None if no row exists."""
        if not self.connection:
            return None
        query = """
            SELECT theme, showdown_set, custom_card_form_settings, starred_teams, avatar_url,
                   default_primary_color, default_secondary_color, image_library_order, notification_prefs
            FROM internal.user_settings
            WHERE user_id = %s
        """
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (user_id,))
            row = cur.fetchone()
            return dict(row) if row else None

    def get_user_gallery(self, user_id: str, limit: int = 50, offset: int = 0,
                         set_name: str | None = None, player_name: str | None = None,
                         year: str | None = None, player_type: str | None = None,
                         edition: str | None = None, expansion: str | None = None,
                         team: str | None = None, show_hidden: bool = False) -> list[dict]:
        """Return successful card generations for user from the log table, newest first."""
        if not self.connection:
            return []
        hidden_filter = "is_hidden IS TRUE" if show_hidden else "is_hidden IS NOT TRUE"
        conditions = ["user_id = %s", "thumbnail_storage_path IS NOT NULL", "error IS NULL", hidden_filter]
        params: list = [user_id]
        if set_name:
            conditions.append("set = %s")
            params.append(set_name)
        if player_name:
            conditions.append("name ILIKE %s")
            params.append(f"%{player_name}%")
        if year:
            conditions.append("year = %s")
            params.append(year)
        if player_type:
            conditions.append("user_inputs->>'player_type' ILIKE %s")
            params.append(player_type)
        if edition:
            conditions.append("user_inputs->>'edition' = %s")
            params.append(edition)
        if expansion:
            conditions.append("user_inputs->>'expansion' = %s")
            params.append(expansion)
        if team:
            conditions.append("team ILIKE %s")
            params.append(team)
        params.extend([limit, offset])
        query = f"""
            SELECT id, name, year, set, img_url, storage_path, thumbnail_storage_path, created_on, user_inputs, card_result
            FROM internal.log_custom_card_bot
            WHERE {' AND '.join(conditions)}
            ORDER BY created_on DESC
            LIMIT %s OFFSET %s
        """
        try:
            with self.connection.cursor() as cur:
                cur.execute(query, params)
                rows = cur.fetchall()
                supabase_url = os.getenv('SUPABASE_URL', '').rstrip('/')

                def _storage_public_url(path):
                    if not path or not supabase_url:
                        return None
                    return f"{supabase_url}/storage/v1/object/public/card_images/{path}"

                return [
                    {
                        'id': row[0],
                        'player_name': row[1],
                        'year': row[2],
                        'set_name': row[3],
                        'public_url': _storage_public_url(row[5]),
                        'thumbnail_public_url': _storage_public_url(row[6]),
                        'storage_path': row[5],
                        'thumbnail_storage_path': row[6],
                        'created_at': row[7].isoformat() if row[7] else None,
                        'user_inputs': row[8],
                        'card_result': row[9],
                    }
                    for row in rows
                ]
        except Exception as e:
            print(f"Error fetching user gallery: {e}")
            return []

    def delete_user_gallery_card(self, user_id: str, gallery_id: int) -> bool:
        """Soft-hide a log row owned by user_id. Returns True if a row was updated."""
        if not self.connection:
            return False
        hide_sql = """
            UPDATE internal.log_custom_card_bot
            SET is_hidden = TRUE
            WHERE id = %s AND user_id = %s
        """
        try:
            with self.connection.cursor() as cur:
                cur.execute(hide_sql, (gallery_id, user_id))
                return cur.rowcount > 0
        except Exception as e:
            self.connection.rollback()
            print(f"Error hiding gallery card: {e}")
            return False

    def unhide_user_gallery_card(self, user_id: str, gallery_id: int) -> bool:
        """Restore a soft-hidden log row owned by user_id. Returns True if a row was updated."""
        if not self.connection:
            return False
        sql = """
            UPDATE internal.log_custom_card_bot
            SET is_hidden = FALSE
            WHERE id = %s AND user_id = %s
        """
        try:
            with self.connection.cursor() as cur:
                cur.execute(sql, (gallery_id, user_id))
                return cur.rowcount > 0
        except Exception as e:
            self.connection.rollback()
            print(f"Error unhiding gallery card: {e}")
            return False

    def upsert_user_settings(self, user_id: str, settings_dict: dict) -> None:
        """Insert or update user settings. Only keys present in settings_dict are written."""
        if not self.connection or not settings_dict:
            return
        ALLOWED = {
            'theme', 'showdown_set', 'custom_card_form_settings', 'starred_teams', 'avatar_url',
            'default_primary_color', 'default_secondary_color', 'image_library_order', 'notification_prefs',
        }
        fields = {k: v for k, v in settings_dict.items() if k in ALLOWED}
        if not fields:
            return
        cols = ', '.join(fields.keys())
        placeholders = ', '.join(['%s'] * len(fields))
        updates = ', '.join([f"{k} = EXCLUDED.{k}" for k in fields])
        upsert_sql = f"""
            INSERT INTO internal.user_settings (user_id, {cols})
            VALUES (%s, {placeholders})
            ON CONFLICT (user_id) DO UPDATE SET {updates}, updated_at = NOW()
        """
        values = [extras.Json(v) if isinstance(v, (dict, list)) else v for v in fields.values()]
        with self.connection.cursor() as cur:
            cur.execute(upsert_sql, [user_id] + values)

    def build_user_quick_filters_table(self) -> None:
        """Create the user_quick_filters table and index if they do not exist."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS internal;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.user_quick_filters (
                    id         TEXT NOT NULL PRIMARY KEY,
                    user_id    TEXT NOT NULL,
                    source     VARCHAR(20) NOT NULL,
                    name       TEXT NOT NULL,
                    filters    JSONB NOT NULL,
                    created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
                );
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_user_quick_filters_user_source
                    ON internal.user_quick_filters (user_id, source);
            """)

    def get_user_quick_filters(self, user_id: str, source: str) -> list[dict]:
        """Return all quick filters for the given user and card source."""
        if not self.connection:
            return []
        query = """
            SELECT id, name, filters, created_at
            FROM internal.user_quick_filters
            WHERE user_id = %s AND source = %s
            ORDER BY created_at ASC
        """
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (user_id, source))
            rows = cur.fetchall()
            return [
                {
                    'id': row['id'],
                    'name': row['name'],
                    'filters': row['filters'],
                    'created_at': row['created_at'].isoformat() if row['created_at'] else None,
                }
                for row in rows
            ]

    def create_user_quick_filter(self, user_id: str, id: str, source: str, name: str, filters: dict) -> None:
        """Insert a new quick filter row."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute(
                """
                INSERT INTO internal.user_quick_filters (id, user_id, source, name, filters)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (id) DO NOTHING
                """,
                (id, user_id, source, name, extras.Json(filters)),
            )

    def update_user_quick_filter(self, user_id: str, id: str, name: str | None = None, filters: dict | None = None) -> bool:
        """Update name and/or filters on a quick filter row owned by user_id. Returns True if updated."""
        if not self.connection or (name is None and filters is None):
            return False
        fields: list[str] = []
        values: list = []
        if name is not None:
            fields.append("name = %s")
            values.append(name)
        if filters is not None:
            fields.append("filters = %s")
            values.append(extras.Json(filters))
        values.extend([id, user_id])
        with self.connection.cursor() as cur:
            cur.execute(
                f"UPDATE internal.user_quick_filters SET {', '.join(fields)} WHERE id = %s AND user_id = %s",
                values,
            )
            return cur.rowcount > 0

    def delete_user_quick_filter(self, user_id: str, id: str) -> bool:
        """Delete a quick filter, ensuring ownership. Returns True if a row was deleted."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute(
                "DELETE FROM internal.user_quick_filters WHERE id = %s AND user_id = %s",
                (id, user_id),
            )
            return cur.rowcount > 0

# ------------------------------------------------------------------------
# FEATURE FLAGS
# ------------------------------------------------------------------------

    # Who can use each feature that's still being built (`core/feature_flags.py`). A feature with no row
    # uses its default audience.
    def build_feature_flags_table(self) -> None:
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS internal;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.feature_flags (
                    feature_key TEXT PRIMARY KEY,
                    audience    TEXT NOT NULL,
                    updated_by  TEXT,
                    updated_at  TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
                );
            """)

    def get_feature_flags(self) -> list[dict]:
        """Every stored flag. Empty before the table is built."""
        if not self.connection:
            return []
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT to_regclass('internal.feature_flags') IS NOT NULL AS is_built")
            if not cur.fetchone()['is_built']:
                return []
            cur.execute("SELECT feature_key, audience, updated_at FROM internal.feature_flags")
            return [{**row, 'updated_at': row['updated_at'].isoformat()} for row in cur.fetchall()]

    def set_feature_flag(self, feature_key: str, audience: str, user_id: str) -> None:
        if not self.connection:
            raise ConnectionError('No database connection available.')
        with self.connection.cursor() as cur:
            cur.execute("""
                INSERT INTO internal.feature_flags (feature_key, audience, updated_by)
                VALUES (%s, %s, %s)
                ON CONFLICT (feature_key) DO UPDATE
                   SET audience = EXCLUDED.audience, updated_by = EXCLUDED.updated_by, updated_at = NOW()
            """, (feature_key, audience, user_id))

# ------------------------------------------------------------------------
# GAME RULESETS
# ------------------------------------------------------------------------

    # A user's game rules (`core/simulation/rules.GameRules.choices()`). Today each user has at most
    # one, their default (`is_default`), which new live games and Faceoffs start from. Named and
    # described so rulesets can later be shared and picked by others without a migration.
    _GAME_RULESET_COLUMNS = "id, user_id, name, description, rules, is_default, created_at, updated_at"

    def build_game_rulesets_table(self) -> None:
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS internal;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.game_rulesets (
                    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    user_id     TEXT NOT NULL,
                    name        TEXT NOT NULL,
                    description TEXT,
                    rules       JSONB NOT NULL DEFAULT '{}'::jsonb,
                    is_default  BOOLEAN NOT NULL DEFAULT FALSE,
                    created_at  TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                    updated_at  TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
                );
            """)
            # ONE DEFAULT PER USER (AND THE CONFLICT TARGET FOR SAVING IT)
            cur.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_game_rulesets_user_default
                    ON internal.game_rulesets (user_id) WHERE is_default;
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_game_rulesets_user_id
                    ON internal.game_rulesets (user_id, created_at);
            """)

    @staticmethod
    def _game_ruleset_row(row: dict | None) -> dict | None:
        if not row:
            return None
        row = dict(row)
        row['id'] = str(row['id'])
        for key in ('created_at', 'updated_at'):
            if row.get(key):
                row[key] = row[key].isoformat()
        return row

    def get_default_game_ruleset(self, user_id: str) -> dict | None:
        """The user's default ruleset, or None while they've never saved one."""
        if not self.connection:
            return None
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"SELECT {self._GAME_RULESET_COLUMNS} FROM internal.game_rulesets WHERE user_id = %s AND is_default",
                (user_id,),
            )
            return self._game_ruleset_row(cur.fetchone())

    def save_default_game_ruleset(self, user_id: str, rules: dict, name: str) -> dict | None:
        """Create or replace the rules on the user's default ruleset. Returns the saved row."""
        if not self.connection:
            return None
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"""
                INSERT INTO internal.game_rulesets (user_id, name, rules, is_default)
                VALUES (%s, %s, %s, TRUE)
                ON CONFLICT (user_id) WHERE is_default
                DO UPDATE SET rules = EXCLUDED.rules, updated_at = NOW()
                RETURNING {self._GAME_RULESET_COLUMNS}
                """,
                (user_id, name, extras.Json(rules)),
            )
            return self._game_ruleset_row(cur.fetchone())

    def delete_default_game_ruleset(self, user_id: str) -> bool:
        """Drop the user's default ruleset, so their games start from the stock rules again."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute("DELETE FROM internal.game_rulesets WHERE user_id = %s AND is_default", (user_id,))
            return cur.rowcount > 0

# ------------------------------------------------------------------------
# USER IMAGE LIBRARIES
# ------------------------------------------------------------------------

    # One row per Google Drive folder a user shared with the user-drive service account. Owner-scoped
    # today; sharing libraries between users would add an access table keyed on library id.
    _USER_IMAGE_LIBRARY_COLUMNS = "id, owner_user_id, folder_id, name, image_count, recognized_image_count, verified_at, created_at"

    def build_user_image_libraries_table(self) -> None:
        """Create the user_image_libraries table if it does not exist."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS internal;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.user_image_libraries (
                    id                     TEXT NOT NULL PRIMARY KEY,
                    owner_user_id          TEXT NOT NULL,
                    folder_id              TEXT NOT NULL,
                    name                   TEXT NOT NULL,
                    image_count            INT NOT NULL DEFAULT 0,
                    recognized_image_count INT NOT NULL DEFAULT 0,
                    verified_at            TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                    created_at             TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                    UNIQUE (owner_user_id, folder_id)
                );
            """)

    @staticmethod
    def _user_image_library_row(row: dict) -> dict:
        return {
            **row,
            'verified_at': row['verified_at'].isoformat() if row.get('verified_at') else None,
            'created_at': row['created_at'].isoformat() if row.get('created_at') else None,
        }

    def get_user_image_libraries(self, user_id: str) -> list[dict]:
        """Libraries the user can search, oldest first."""
        if not self.connection:
            return []
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"SELECT {self._USER_IMAGE_LIBRARY_COLUMNS} FROM internal.user_image_libraries WHERE owner_user_id = %s ORDER BY created_at ASC",
                (user_id,),
            )
            return [self._user_image_library_row(row) for row in cur.fetchall()]

    def upsert_user_image_library(self, user_id: str, id: str, folder_id: str, name: str, image_count: int, recognized_image_count: int) -> dict | None:
        """Insert a library, or refresh name/counts/verified_at if the user already connected this folder."""
        if not self.connection:
            return None
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"""
                INSERT INTO internal.user_image_libraries (id, owner_user_id, folder_id, name, image_count, recognized_image_count)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (owner_user_id, folder_id) DO UPDATE SET
                    name = EXCLUDED.name,
                    image_count = EXCLUDED.image_count,
                    recognized_image_count = EXCLUDED.recognized_image_count,
                    verified_at = NOW()
                RETURNING {self._USER_IMAGE_LIBRARY_COLUMNS}
                """,
                (id, user_id, folder_id, name, image_count, recognized_image_count),
            )
            row = cur.fetchone()
            return self._user_image_library_row(row) if row else None

    def delete_user_image_library(self, user_id: str, id: str) -> bool:
        """Delete a library, ensuring ownership. Returns True if a row was deleted."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute(
                "DELETE FROM internal.user_image_libraries WHERE id = %s AND owner_user_id = %s",
                (id, user_id),
            )
            return cur.rowcount > 0

# ------------------------------------------------------------------------
# USER TEAMS
# ------------------------------------------------------------------------

    # Roster slots live in user_team_roster; the rotation and the computed "Default" lineup are
    # derived from it on read. Each roster slot carries the chart/real stats the default batting
    # order is built from (see LineupBuilder) — null for WBC/CUSTOM cards, which the builder
    # tolerates and sorts last. User-created lineups come from the pre-aggregated `ul` LATERAL:
    # it must stay a LATERAL rather than a plain join, or it would fan out against the
    # one-to-many roster join and corrupt both json_agg(roster) and SUM(total_points).
    # What a roster slot costs at full price: bench slots at the bench multiplier, a two-way card's two
    # slots each at their own side's points, everything else at the card's points. Challenges check
    # their points limit against this (`full_price_points`), so a team's two-way discount never helps a
    # challenge run. Needs the `t`, `r`, `cb`, `cw` and `crl` aliases.
    _ROSTER_SLOT_FULL_PRICE_SQL = """
                CASE
                    WHEN r.roster_position = 'BE'
                        THEN COALESCE(cb.side_points, cb.points, cw.points, crl.points, 0) * t.bench_pts_multiplier
                    ELSE COALESCE(cb.side_points, cb.points, cw.points, crl.points, 0)
                END"""
    # What a roster slot costs the team: full price, except a two-way card's slots take the team's
    # two-way discount (a multiplier on both sides, or a flat amount taken off once, on the hitting
    # side). Challenge teams never discount. Mirrors `Team.slot_cost` and frontend `rosterSlotCost`.
    _ROSTER_SLOT_COST_SQL = f"""
                CASE
                    WHEN r.roster_position = 'BE' OR cb.is_two_way_card IS NOT TRUE OR t.creation_source = 'challenge'
                        THEN {_ROSTER_SLOT_FULL_PRICE_SQL}
                    WHEN t.two_way_discount_mode = 'FLAT'
                        THEN cb.side_points - CASE WHEN cb.two_way_side = 'HITTER' THEN COALESCE(t.two_way_discount_value, 0) ELSE 0 END
                    ELSE cb.side_points * COALESCE(t.two_way_discount_value, 1)
                END"""

    _TEAM_BASE_SELECT = f"""
        SELECT
            t.team_id, t.user_id, t.name, t.abbreviation,
            t.primary_color, t.secondary_color,
            t.is_public, t.source, t.logo_url, t.is_archived,
            t.pts_limit, t.roster_size, t.min_bench, t.min_bullpen, t.num_starters, t.bench_pts_multiplier,
            t.two_way_discount_mode, t.two_way_discount_value,
            t.bullpen_order_custom,
            t.created_at, t.updated_at, t.allowed_sets, t.allowed_sets_by_source, t.player_filters, t.allowed_card_sources,
            t.origin_template_id, t.creation_source,
            t.view_count, t.like_count, t.fork_count, t.forked_from_id,
            t.collection_slug, t.subtitle, t.credit, t.collection_sort_index,
            t.published_by, t.published_at, t.origin_published_from, t.strategy_deck, t.tags,
            (
                SELECT COALESCE(json_agg(json_build_object('tag', c.tag, 'slug', c.slug, 'title', c.title) ORDER BY c.sort_index, c.title), '[]'::json)
                FROM internal.team_collection c
                WHERE c.is_visible = TRUE AND c.tag = ANY(t.tags)
            ) AS tag_sections,
            COALESCE(
                json_agg(
                    json_build_object(
                        'card_id',         r.card_id,
                        'card_source',     r.card_source,
                        'roster_position', r.roster_position,
                        'draft_order',     r.draft_order,
                        'pick_source',     r.pick_source,
                        'points',          COALESCE(cb.side_points, cb.points, cw.points, crl.points),
                        'command',         COALESCE(cb.command, cw.command, crl.command),
                        'outs',            COALESCE(cb.outs, cw.outs, crl.outs),
                        'speed',           COALESCE(cb.speed, cw.speed, crl.speed),
                        'player_type',     COALESCE(cb.player_type, cw.player_type, crl.player_type),
                        'onbase_perc',     COALESCE(cb.real_onbase_perc, cw.real_onbase_perc, crl.real_onbase_perc),
                        'slugging_perc',   COALESCE(cb.real_slugging_perc, cw.real_slugging_perc, crl.real_slugging_perc),
                        'team',            COALESCE(cb.team, cw.team, crl.team),
                        'hand',            COALESCE(cb.hand, cw.hand, crl.hand),
                        'year',            COALESCE(cb.year, cw.year, crl.year),
                        'organization',    COALESCE(cb.organization, cw.organization, crl.organization),
                        'league',          COALESCE(cb.league, cw.league, crl.league),
                        'positions_and_defense', COALESCE(cb.positions_and_defense, cw.positions_and_defense, crl.positions_and_defense),
                        'chart_ranges',    COALESCE(cb.chart_ranges, cw.chart_ranges, crl.chart_ranges)
                    ) ORDER BY r.sort_order, r.id
                ) FILTER (WHERE r.card_id IS NOT NULL),
                '[]'::json
            ) AS roster,
            COALESCE(SUM({_ROSTER_SLOT_COST_SQL}), 0)::int AS total_points,
            COALESCE(SUM({_ROSTER_SLOT_FULL_PRICE_SQL}), 0)::int AS full_price_points,
            COALESCE(MAX(ul.lineups::text)::json, '[]'::json) AS lineups
        FROM internal.user_teams t
        LEFT JOIN internal.user_team_roster r ON r.team_id = t.team_id
        LEFT JOIN LATERAL (
            SELECT points, side_points, is_two_way_card, two_way_side,
                   command, outs, speed, player_type, real_onbase_perc, real_slugging_perc, team, hand, year::text AS year,
                   organization, league, positions_and_defense, chart_ranges
            FROM card_bot  WHERE card_id = r.card_id LIMIT 1
        ) cb ON r.card_source = 'BOT'
        LEFT JOIN LATERAL (
            SELECT points, command, outs, speed, player_type, real_onbase_perc, real_slugging_perc, team, hand, year AS year,
                   organization, league, positions_and_defense, chart_ranges
            FROM card_wotc WHERE card_id = r.card_id LIMIT 1
        ) cw ON r.card_source = 'WOTC'
        -- A LEAGUE TEAM'S DRAFTED RELEASE CARDS: THE SAME FIELDS, READ OFF THE EDITION'S CARD SNAPSHOT
        LEFT JOIN LATERAL (
            SELECT (rc.card_snapshot->>'points')::numeric AS points, (rc.card_snapshot->>'command')::numeric AS command,
                   (rc.card_snapshot->>'outs')::numeric AS outs, (rc.card_snapshot->>'speed')::numeric AS speed,
                   rc.card_snapshot->>'player_type' AS player_type,
                   (rc.card_snapshot->>'real_onbase_perc')::numeric AS real_onbase_perc,
                   (rc.card_snapshot->>'real_slugging_perc')::numeric AS real_slugging_perc,
                   rc.card_snapshot->>'team' AS team, rc.card_snapshot->>'hand' AS hand, rc.card_snapshot->>'year' AS year,
                   rc.card_snapshot->>'organization' AS organization, rc.card_snapshot->>'league' AS league,
                   rc.card_snapshot->'positions_and_defense' AS positions_and_defense, rc.card_snapshot->'chart_ranges' AS chart_ranges
            FROM internal.release_cards rc WHERE rc.id::text = r.card_id
        ) crl ON r.card_source = 'RELEASE'
        LEFT JOIN LATERAL (
            SELECT json_agg(g.lineup ORDER BY g.lineup_index) AS lineups
            FROM (
                SELECT
                    l.lineup_index,
                    json_build_object(
                        'name',  MIN(l.lineup_name),
                        'index', l.lineup_index,
                        'slots', json_agg(
                            json_build_object(
                                'card_id',       l.card_id,
                                'card_source',   l.card_source,
                                'batting_order', l.batting_order
                            ) ORDER BY l.batting_order
                        )
                    ) AS lineup
                FROM internal.user_team_lineups l
                WHERE l.team_id = t.team_id
                GROUP BY l.lineup_index
            ) g
        ) ul ON TRUE
    """

    # Lightweight per-team summary for the teams-list/carousel views. Avoids returning
    # the full roster: only counts, total_points, and the top-3 player refs (hydrated
    # into full card records afterwards via fetch_card_list).
    _TEAM_SUMMARY_SELECT = f"""
        SELECT
            t.team_id, t.user_id, t.name, t.abbreviation,
            t.primary_color, t.secondary_color,
            t.is_public, t.source, t.logo_url, t.is_archived,
            t.pts_limit, t.roster_size, t.min_bench, t.min_bullpen, t.num_starters, t.bench_pts_multiplier,
            t.two_way_discount_mode, t.two_way_discount_value,
            t.allowed_sets, t.allowed_sets_by_source, t.allowed_card_sources, t.created_at, t.updated_at,
            t.origin_template_id, t.creation_source,
            t.view_count, t.like_count, t.fork_count, t.forked_from_id,
            t.collection_slug, t.subtitle, t.credit, t.collection_sort_index, t.tags,
            p.username AS creator_username,
            COUNT(r.card_id) AS roster_count,
            COUNT(*) FILTER (WHERE r.roster_position IN ('C','1B','2B','3B','SS','LF','CF','RF','DH')) AS filled_field,
            COUNT(*) FILTER (WHERE r.roster_position ~ '^SP[0-9]')                                    AS filled_starters,
            COUNT(*) FILTER (WHERE r.roster_position IN ('RP','CL'))                                   AS filled_bullpen,
            COUNT(*) FILTER (WHERE r.roster_position = 'BE')                                           AS filled_bench,
            COALESCE(SUM({_ROSTER_SLOT_COST_SQL}), 0)::int AS total_points,
            COALESCE(SUM({_ROSTER_SLOT_FULL_PRICE_SQL}), 0)::int AS full_price_points,
            COALESCE(tp.refs, '[]'::jsonb) AS top_player_refs
        FROM internal.user_teams t
        LEFT JOIN internal.user_team_roster r ON r.team_id = t.team_id
        LEFT JOIN public.profiles p ON p.id::text = t.user_id
        LEFT JOIN LATERAL (SELECT points, side_points, is_two_way_card, two_way_side FROM card_bot  WHERE card_id = r.card_id LIMIT 1) cb ON r.card_source = 'BOT'
        LEFT JOIN LATERAL (SELECT points FROM card_wotc WHERE card_id = r.card_id LIMIT 1) cw ON r.card_source = 'WOTC'
        LEFT JOIN LATERAL (SELECT (rc.card_snapshot->>'points')::numeric AS points FROM internal.release_cards rc WHERE rc.id::text = r.card_id) crl ON r.card_source = 'RELEASE'
        LEFT JOIN LATERAL (
            SELECT jsonb_agg(
                jsonb_build_object('card_id', x.card_id, 'card_source', x.card_source)
                ORDER BY x.pts DESC
            ) AS refs
            FROM (
                SELECT rr.card_id, rr.card_source,
                       COALESCE(cbx.points, cwx.points, crx.points, 0) AS pts
                FROM internal.user_team_roster rr
                LEFT JOIN LATERAL (SELECT points, two_way_side FROM card_bot  WHERE card_id = rr.card_id LIMIT 1) cbx ON rr.card_source = 'BOT'
                LEFT JOIN LATERAL (SELECT points FROM card_wotc WHERE card_id = rr.card_id LIMIT 1) cwx ON rr.card_source = 'WOTC'
                LEFT JOIN LATERAL (SELECT (rc.card_snapshot->>'points')::numeric AS points FROM internal.release_cards rc WHERE rc.id::text = rr.card_id) crx ON rr.card_source = 'RELEASE'
                -- A two-way card fills two slots: its hitting side (shown as the whole card, at the total) stands for it
                WHERE rr.team_id = t.team_id AND cbx.two_way_side IS DISTINCT FROM 'PITCHER'
                ORDER BY pts DESC
                LIMIT 3
            ) x
        ) tp ON TRUE
    """

    def build_user_teams_table(self) -> None:
        """Create the user_teams and user_team_roster tables. Migrates legacy roster JSONB if present."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS internal;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.user_teams (
                    team_id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    user_id              TEXT,
                    name                 VARCHAR(255) NOT NULL,
                    abbreviation         VARCHAR(10)  NOT NULL,
                    primary_color        VARCHAR(50)  DEFAULT 'rgb(0,0,0)',
                    secondary_color      VARCHAR(50)  DEFAULT 'rgb(255,255,255)',
                    showdown_set         VARCHAR(20)  DEFAULT '2001',
                    is_public            BOOLEAN      DEFAULT FALSE,
                    source               VARCHAR(20)  DEFAULT 'user',
                    pts_limit            INT,
                    roster_size          INT          DEFAULT 25,
                    min_bench            INT          DEFAULT 4,
                    min_bullpen          INT          DEFAULT 5,
                    bench_pts_multiplier FLOAT        DEFAULT 1.0,
                    created_at           TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                    updated_at           TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
                );
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_user_teams_user_id
                    ON internal.user_teams (user_id);
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_user_teams_public_source
                    ON internal.user_teams (source)
                    WHERE is_public = TRUE;
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.user_team_roster (
                    id              BIGSERIAL PRIMARY KEY,
                    team_id         UUID NOT NULL REFERENCES internal.user_teams(team_id) ON DELETE CASCADE,
                    card_id         TEXT NOT NULL,
                    card_source     TEXT NOT NULL DEFAULT 'BOT',
                    roster_position TEXT NOT NULL,
                    sort_order      INT  NOT NULL DEFAULT 0,
                    draft_order     INT,
                    pick_source     TEXT NOT NULL DEFAULT 'MANUAL'
                );
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_user_team_roster_team_id
                    ON internal.user_team_roster (team_id);
            """)
            # Migration: add pick_source column to existing tables
            cur.execute("""
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'internal'
                          AND table_name   = 'user_team_roster'
                          AND column_name  = 'pick_source'
                    ) THEN
                        ALTER TABLE internal.user_team_roster
                            ADD COLUMN pick_source TEXT NOT NULL DEFAULT 'MANUAL';
                    END IF;
                END $$;
            """)
            # One-time migration: move legacy roster JSONB into the bridge table then drop the column
            cur.execute("""
                DO $$
                BEGIN
                    IF EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'internal'
                          AND table_name   = 'user_teams'
                          AND column_name  = 'roster'
                    ) THEN
                        INSERT INTO internal.user_team_roster
                            (team_id, card_id, card_source, roster_position, sort_order)
                        SELECT
                            t.team_id,
                            slot->>'card_id',
                            COALESCE(slot->>'card_source', 'BOT'),
                            slot->>'roster_position',
                            (ordinality - 1)::int
                        FROM internal.user_teams t
                        CROSS JOIN LATERAL
                            jsonb_array_elements(COALESCE(t.roster, '[]'::jsonb))
                            WITH ORDINALITY AS elem(slot, ordinality)
                        WHERE jsonb_array_length(COALESCE(t.roster, '[]'::jsonb)) > 0
                          AND NOT EXISTS (
                              SELECT 1 FROM internal.user_team_roster r
                              WHERE r.team_id = t.team_id
                          );
                        ALTER TABLE internal.user_teams DROP COLUMN roster;
                    END IF;
                END $$;
            """)
            cur.execute("""
                ALTER TABLE internal.user_teams
                    ADD COLUMN IF NOT EXISTS allowed_sets TEXT[] DEFAULT '{}';
            """)
            cur.execute("""
                ALTER TABLE internal.user_teams
                    ADD COLUMN IF NOT EXISTS num_starters INT DEFAULT 5;
            """)
            cur.execute("""
                ALTER TABLE internal.user_team_roster
                    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NOW();
            """)
            cur.execute("""
                ALTER TABLE internal.user_teams
                    ADD COLUMN IF NOT EXISTS player_filters JSONB DEFAULT '{}';
            """)
            cur.execute("""
                ALTER TABLE internal.user_teams
                    ADD COLUMN IF NOT EXISTS allowed_card_sources TEXT[] DEFAULT '{}';
            """)
            # Per-source set restrictions ({"BOT": ["2002"], "WOTC": ["2000","2001"]}). Teams
            # predating this column fall back to the flat allowed_sets (see Team.sets_for_source).
            cur.execute("""
                ALTER TABLE internal.user_teams
                    ADD COLUMN IF NOT EXISTS allowed_sets_by_source JSONB DEFAULT '{}';
            """)
            cur.execute("""
                ALTER TABLE internal.user_teams
                    ADD COLUMN IF NOT EXISTS logo_url TEXT;
            """)
            # Owner-toggled "hide this team" flag. Archived teams drop out of the owner's
            # team list (still reachable by direct link) and are excluded from every public
            # listing regardless of is_public — unarchiving restores their prior visibility.
            cur.execute("""
                ALTER TABLE internal.user_teams
                    ADD COLUMN IF NOT EXISTS is_archived BOOLEAN NOT NULL DEFAULT FALSE;
            """)
            # Whether the owner has ordered the bullpen by hand. The order itself is the roster's
            # `sort_order`, which exists on every team, so this is what separates a chosen order
            # from a roster that merely happens to sit in draft order. FALSE leaves the sim's
            # default ranking alone, so a team that never touches it plays exactly as before.
            cur.execute("""
                ALTER TABLE internal.user_teams
                    ADD COLUMN IF NOT EXISTS bullpen_order_custom BOOLEAN NOT NULL DEFAULT FALSE;
            """)
            # Two-way card discount (see Team.slot_cost): 'MULTIPLIER' scales both sides' points by the
            # value (1.0 = the plain hitting + pitching sum), 'FLAT' takes the value off each two-way card.
            cur.execute("""
                ALTER TABLE internal.user_teams
                    ADD COLUMN IF NOT EXISTS two_way_discount_mode TEXT NOT NULL DEFAULT 'MULTIPLIER',
                    ADD COLUMN IF NOT EXISTS two_way_discount_value FLOAT NOT NULL DEFAULT 1.0;
            """)
            # How the team was first created, so it can be filtered later. Free-form text set by
            # the create route: 'new_team' (plain New Team button), 'challenge' (the New Team
            # button on a ChallengeCard), 'fork' (copied from another team). NULL for teams
            # predating this column and for admin/CLI inserts.
            cur.execute("""
                ALTER TABLE internal.user_teams
                    ADD COLUMN IF NOT EXISTS creation_source TEXT;
            """)
            # Curation metadata for admin-published teams (source = 'official'). `collection_slug`
            # groups a team under a browseable collection (internal.team_collection); `subtitle` /
            # `credit` are the display blurb + attribution; `collection_sort_index` orders tiles
            # within the collection. `strategy_deck` holds card-count JSON for a curated tournament
            # team. The three `published_*` fields are audit only. All NULL for drafted user teams.
            cur.execute("""
                ALTER TABLE internal.user_teams
                    ADD COLUMN IF NOT EXISTS collection_slug        TEXT,
                    ADD COLUMN IF NOT EXISTS subtitle               TEXT,
                    ADD COLUMN IF NOT EXISTS credit                 TEXT,
                    ADD COLUMN IF NOT EXISTS collection_sort_index  INT,
                    ADD COLUMN IF NOT EXISTS strategy_deck          JSONB DEFAULT '{}',
                    ADD COLUMN IF NOT EXISTS published_by           TEXT,
                    ADD COLUMN IF NOT EXISTS published_at           TIMESTAMP WITHOUT TIME ZONE,
                    ADD COLUMN IF NOT EXISTS origin_published_from   UUID;
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_user_teams_collection
                    ON internal.user_teams (collection_slug)
                    WHERE collection_slug IS NOT NULL;
            """)
            # Admin-applied tags (e.g. '30 FOR 30'), normalized by `_normalize_tags`. A collection with
            # a `tag` shows every public team carrying it as a Community section.
            cur.execute("""
                ALTER TABLE internal.user_teams
                    ADD COLUMN IF NOT EXISTS tags TEXT[] NOT NULL DEFAULT '{}';
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_user_teams_tags
                    ON internal.user_teams USING GIN (tags);
            """)
            # View/like/fork counters. Only meaningful for teams reachable from Browse
            # (is_public = TRUE or source = 'official'), but tracked on every row for
            # uniformity — private teams simply never accrue any since Browse can't reach them.
            # `forked_from_id` records lineage whenever a team is created via Fork, regardless of
            # the source team's visibility (forking is allowed from any team the user can open).
            cur.execute("""
                ALTER TABLE internal.user_teams
                    ADD COLUMN IF NOT EXISTS view_count  INT NOT NULL DEFAULT 0,
                    ADD COLUMN IF NOT EXISTS like_count  INT NOT NULL DEFAULT 0,
                    ADD COLUMN IF NOT EXISTS fork_count  INT NOT NULL DEFAULT 0,
                    ADD COLUMN IF NOT EXISTS forked_from_id UUID
                        REFERENCES internal.user_teams(team_id) ON DELETE SET NULL;
            """)
            # Per-user likes. The UNIQUE constraint makes liking idempotent (one like per user
            # per team) and is what a "did I like this" lookup queries against.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.user_team_likes (
                    id         BIGSERIAL PRIMARY KEY,
                    team_id    UUID NOT NULL REFERENCES internal.user_teams(team_id) ON DELETE CASCADE,
                    user_id    TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE (team_id, user_id)
                );
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_user_team_likes_team_id
                    ON internal.user_team_likes (team_id);
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_user_team_likes_user_id
                    ON internal.user_team_likes (user_id);
            """)
            # lineups/rotation are now derived from the roster (user_team_roster.roster_position),
            # so drop the redundant JSONB columns.
            cur.execute("""
                ALTER TABLE internal.user_teams
                    DROP COLUMN IF EXISTS lineups,
                    DROP COLUMN IF EXISTS rotation;
            """)
            # User-created batting orders. One row per lineup slot. The team's "Default"
            # lineup is computed on read and is never stored here. Defensive position is
            # not stored either — it belongs to user_team_roster.roster_position.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.user_team_lineups (
                    id            BIGSERIAL PRIMARY KEY,
                    team_id       UUID NOT NULL REFERENCES internal.user_teams(team_id) ON DELETE CASCADE,
                    lineup_index  INT  NOT NULL,
                    lineup_name   TEXT NOT NULL,
                    card_id       TEXT NOT NULL,
                    card_source   TEXT NOT NULL DEFAULT 'BOT',
                    batting_order INT  NOT NULL,
                    updated_at    TIMESTAMPTZ DEFAULT NOW()
                );
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_user_team_lineups_team_id
                    ON internal.user_team_lineups (team_id);
            """)

    def build_team_collection_table(self) -> None:
        """Create internal.team_collection — the browseable groupings of teams.

        Hand-authored (via the admin UI or the `teams collections` CLI) and rarely change.
        Without a `tag` it's a Featured collection: published ('official') teams join it through
        internal.user_teams.collection_slug. With one it's a Community section, filled by the
        users' own public teams carrying that tag. Run after build_user_teams_table.
        """
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS internal;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.team_collection (
                    slug         TEXT PRIMARY KEY,
                    title        TEXT NOT NULL,
                    description  TEXT,
                    cover_emoji  TEXT,
                    sort_index   INT NOT NULL DEFAULT 0,
                    is_visible   BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at   TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                    updated_at   TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
                );
            """)
            cur.execute("ALTER TABLE internal.team_collection ADD COLUMN IF NOT EXISTS tag TEXT;")

    # ------------------------------------------------------------------
    # TEAM COLLECTIONS (admin-curated groupings)
    # ------------------------------------------------------------------

    def get_team_collections(self, include_hidden: bool = False) -> list[dict]:
        """Return collections ordered by sort_index, each with a `team_count`.

        `include_hidden=False` (the public path) drops collections flagged is_visible = FALSE.
        """
        if not self.connection:
            return []
        where = "" if include_hidden else "WHERE c.is_visible = TRUE"
        query = f"""
            SELECT c.slug, c.title, c.description, c.cover_emoji, c.sort_index, c.is_visible, c.tag,
                   (
                       SELECT COUNT(*) FROM internal.user_teams t
                       WHERE t.is_public = TRUE AND t.is_archived = FALSE
                         AND CASE WHEN c.tag IS NULL
                             THEN t.source = 'official' AND t.collection_slug = c.slug
                             ELSE t.source = 'user' AND t.tags @> ARRAY[c.tag]
                                  AND t.creation_source IS DISTINCT FROM 'challenge'
                         END
                   ) AS team_count
            FROM internal.team_collection c
            {where}
            ORDER BY c.sort_index ASC, c.title ASC
        """
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query)
            rows = [dict(r) for r in cur.fetchall()]
        for r in rows:
            r['team_count'] = int(r.get('team_count') or 0)
        return rows

    def upsert_team_collection(self, slug: str, **fields) -> dict:
        """Insert or update a collection. `fields` may include title, description, cover_emoji,
        sort_index, is_visible, tag. Returns the stored row."""
        if not self.connection:
            raise RuntimeError("No database connection")
        allowed = {'title', 'description', 'cover_emoji', 'sort_index', 'is_visible', 'tag'}
        data = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if 'tag' in data:
            data['tag'] = next(iter(self._normalize_tags([data['tag']])), None)
        cols = ['slug'] + list(data.keys())
        vals = [slug] + list(data.values())
        updates = ', '.join(f"{k} = EXCLUDED.{k}" for k in data) or "slug = EXCLUDED.slug"
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"""INSERT INTO internal.team_collection ({', '.join(cols)})
                    VALUES ({', '.join(['%s'] * len(cols))})
                    ON CONFLICT (slug) DO UPDATE SET {updates}, updated_at = NOW()
                    RETURNING slug, title, description, cover_emoji, sort_index, is_visible, tag""",
                vals,
            )
            return dict(cur.fetchone())

    def delete_team_collection(self, slug: str) -> str | None:
        """Delete a collection. Refuses (returns 'in_use') while any team references it, else
        returns 'deleted', or None if no such collection."""
        if not self.connection:
            return None
        with self.connection.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM internal.user_teams WHERE collection_slug = %s LIMIT 1", (slug,)
            )
            if cur.fetchone():
                return 'in_use'
            cur.execute("DELETE FROM internal.team_collection WHERE slug = %s", (slug,))
            return 'deleted' if cur.rowcount > 0 else None

    # ------------------------------------------------------------------
    # TEAM TAGS (admin only)
    # ------------------------------------------------------------------

    def find_teams_for_tagging(
        self, prefixes: list[str] | None = None, team_ids: list[str] | None = None,
        tag: str | None = None, exclude: list[str] | None = None,
    ) -> list[dict]:
        """User teams matching any name prefix, team id or existing tag, minus names containing an
        `exclude` term. Names compare on letters and digits only, so 'SIM 30' matches 'Sim30-Yankees'."""
        if not self.connection:
            return []
        def simplify(terms: list[str] | None) -> list[str]:
            simplified = (''.join(ch for ch in term.lower() if ch.isascii() and ch.isalnum()) for term in terms or [])
            return [term for term in simplified if term]
        name_sql = "regexp_replace(lower(t.name), '[^a-z0-9]', '', 'g')"
        matches: list[str] = []
        params: list = []
        if name_prefixes := simplify(prefixes):
            matches.append(f"{name_sql} LIKE ANY(%s)")
            params.append([f'{p}%' for p in name_prefixes])
        if team_ids:
            matches.append("t.team_id = ANY(%s::uuid[])")
            params.append(team_ids)
        if tags := self._normalize_tags([tag]):
            matches.append("t.tags @> %s")
            params.append(tags)
        if not matches:
            return []
        excluded_sql = ''
        if excluded := simplify(exclude):
            excluded_sql = f"AND NOT ({name_sql} LIKE ANY(%s))"
            params.append([f'%{e}%' for e in excluded])
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(f"""
                SELECT t.team_id::text AS team_id, t.name, t.is_public, t.is_archived, t.creation_source,
                       t.tags, p.username AS creator_username
                FROM internal.user_teams t
                LEFT JOIN public.profiles p ON p.id::text = t.user_id
                WHERE t.source = 'user' AND ({' OR '.join(matches)}) {excluded_sql}
                ORDER BY t.name
            """, params)
            return [dict(r) for r in cur.fetchall()]

    def set_team_tag(self, team_ids: list[str], tag: str, remove: bool = False) -> int:
        """Add (or remove) one tag on the given teams, returning how many changed. Leaves
        `updated_at` alone: the owner's team content hasn't changed."""
        tags = self._normalize_tags([tag])
        if not self.connection or not team_ids or not tags:
            return 0
        change, condition = ('array_remove', 'tags @> %s') if remove else ('array_append', 'NOT tags @> %s')
        with self.connection.cursor() as cur:
            cur.execute(
                f"UPDATE internal.user_teams SET tags = {change}(tags, %s) "
                f"WHERE team_id = ANY(%s::uuid[]) AND {condition}",
                (tags[0], team_ids, tags),
            )
            return cur.rowcount

    def get_user_teams(self, user_id: str) -> list[dict]:
        """Return lightweight summaries for all teams belonging to user_id, newest first. League
        teams, and a commissioner's copies for CPU teams, are left out - they're reached through their league, not the personal team list."""
        if not self.connection:
            return []
        query = self._TEAM_SUMMARY_SELECT + """
            WHERE t.user_id = %s AND t.source IS DISTINCT FROM 'league' AND t.creation_source IS DISTINCT FROM 'league_cpu'
            GROUP BY t.team_id, tp.refs, p.username
            ORDER BY t.updated_at DESC
        """
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (user_id,))
            rows = [dict(r) for r in cur.fetchall()]
        return self._serialize_team_summaries(rows, user_id=user_id)

    # Challenge-created teams are public by default (so their sim results show on the
    # Community feed), but they're purpose-built for one challenge attempt, not something
    # to browse or fork - so they're never listed.
    _LISTED_TEAM_SQL = "t.is_public = TRUE AND t.is_archived = FALSE AND t.creation_source IS DISTINCT FROM 'challenge'"

    # `_compute_is_drafting` as a HAVING clause for `_TEAM_SUMMARY_SELECT`; keep the two in step.
    _FINISHED_TEAM_SQL = """(
                t.source IN ('mlb', 'official')
                OR (
                    COUNT(*) FILTER (WHERE r.roster_position IN ('C','1B','2B','3B','SS','LF','CF','RF','DH')) >= 9
                    AND COUNT(*) FILTER (WHERE r.roster_position ~ '^SP[0-9]') >= COALESCE(t.num_starters, 0)
                    AND COUNT(*) FILTER (WHERE r.roster_position = 'BE') >= COALESCE(t.min_bench, 0)
                    AND COUNT(*) FILTER (WHERE r.roster_position IN ('RP','CL')) >= COALESCE(t.min_bullpen, 0)
                    AND COUNT(r.card_id) >= COALESCE(t.roster_size, 0)
                )
            )"""

    def get_listed_team_ids(self, team_ids: list[str]) -> set[str]:
        """Which of these teams are still publicly listed."""
        with self.connection.cursor() as cur:
            cur.execute(
                f"SELECT t.team_id::text FROM internal.user_teams t WHERE t.team_id = ANY(%s::uuid[]) AND {self._LISTED_TEAM_SQL}",
                (team_ids,),
            )
            return {row[0] for row in cur.fetchall()}

    def get_public_teams(
        self,
        source: str | None = None,
        limit: int = 50,
        offset: int = 0,
        q: str | None = None,
        collection: str | None = None,
        user_id: str | None = None,
        tag: str | None = None,
        finished_only: bool = False,
    ) -> list[dict]:
        """Return public teams, optionally filtered by source and a name search.

        `source` accepts a single value ('official', 'asg', 'user') or a comma-separated list
        ('official,user') for the unified Browse view. `collection` narrows to one curated
        collection's teams (implies the official source). `tag` narrows to teams carrying it,
        newest first. `finished_only` leaves out teams still being drafted, before `limit` applies.
        """
        if not self.connection:
            return []
        conditions = [self._LISTED_TEAM_SQL]
        params: list = []
        sources = [s.strip() for s in source.split(',')] if source else []
        sources = [s for s in sources if s]
        if sources:
            conditions.append("t.source = ANY(%s)")
            params.append(sources)
        if collection:
            conditions.append("t.collection_slug = %s")
            params.append(collection)
        if tag:
            conditions.append("t.tags @> %s")
            params.append(self._normalize_tags([tag]))
        if q:
            conditions.append("(t.name ILIKE %s OR t.abbreviation ILIKE %s)")
            like = f"%{q}%"
            params.extend([like, like])
        where = " AND ".join(conditions)
        order = "t.created_at DESC" if tag else "t.source ASC, t.collection_sort_index ASC NULLS LAST, t.name ASC"
        query = self._TEAM_SUMMARY_SELECT + f"""
            WHERE {where}
            GROUP BY t.team_id, tp.refs, p.username
            {f"HAVING {self._FINISHED_TEAM_SQL}" if finished_only else ""}
            ORDER BY {order}
            LIMIT %s OFFSET %s
        """
        params += [limit, offset]
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, params)
            rows = [dict(r) for r in cur.fetchall()]
        return self._serialize_team_summaries(rows, user_id=user_id)

    def get_team(self, team_id: str, user_id: str | None = None) -> dict | None:
        """Return a single team by team_id. Enforces ownership unless is_public or user_id is None."""
        if not self.connection:
            return None
        query = self._TEAM_BASE_SELECT + """
            WHERE t.team_id = %s
              AND (t.is_public = TRUE OR t.user_id IS NULL OR t.user_id = %s)
            GROUP BY t.team_id
        """
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (team_id, user_id))
            row = cur.fetchone()
            if not row:
                print(f"Team {team_id} not found or access denied for user {user_id}.")
                return None
            row = dict(row)
            if user_id is not None:
                row['liked_by_me'] = self._is_liked_by('internal.user_team_likes', 'team_id', team_id, user_id)
            return self._serialize_team_row(row)

    def get_teams(self, team_ids: list[str]) -> dict[str, dict]:
        """`get_team` rows for several teams in one query, by team id. Not limited to what anyone may see, so
        the caller checks `user_id` and `is_public` itself."""
        if not self.connection or not team_ids:
            return {}
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(self._TEAM_BASE_SELECT + "WHERE t.team_id = ANY(%s::uuid[]) GROUP BY t.team_id", (list(team_ids),))
            rows = [self._serialize_team_row(dict(row)) for row in cur.fetchall()]
        return {row['team_id']: row for row in rows}

    def is_team_public(self, team_id: str) -> bool:
        if not self.connection or not _is_uuid(team_id):
            return False
        rows = self.execute_query("SELECT is_public FROM internal.user_teams WHERE team_id = %s::uuid", (team_id,))
        return bool(rows and rows[0]['is_public'])

    def get_release_card_access(self, release_card_ids: list[str], user_id: str) -> list[dict]:
        """What decides whether `user_id` may put each release card on a team (`TeamReleaseCards`): whether it's retired, `is_usable`
        (published, in a release they can open), `is_shared` (in one that anyone can) and whether it's two-way."""
        ids = [card_id for card_id in release_card_ids if _is_uuid(card_id)]
        if not self.connection or not ids:
            return []
        rows = self.execute_query(
            """
            SELECT rc.id::text AS release_card_id, rc.card_snapshot->>'name' AS name, rc.retired_at IS NOT NULL AS is_retired,
                   e.is_published AND (r.visibility <> 'private' OR r.created_by = %s) AS is_usable,
                   r.visibility <> 'private' AND (e.is_published OR rc.retired_at IS NOT NULL) AS is_shared,
                   COALESCE((rc.card_snapshot->>'is_two_way_card')::boolean, FALSE) AS is_two_way_card
              FROM internal.release_cards rc
              JOIN internal.release_editions e ON e.id = rc.edition_id
              JOIN internal.releases r ON r.id = e.release_id
             WHERE rc.id = ANY(%s::uuid[])
            """,
            (user_id, ids),
        )
        return [dict(row) for row in rows]

    def record_team_view(self, team_id: str) -> None:
        """Increment a team's view counter. Fire-and-forget — the caller (route) has already
        decided this view should count (e.g. skipping the team's own owner)."""
        self._record_view('internal.user_teams', 'team_id', team_id)

    def toggle_team_like(self, team_id: str, user_id: str) -> dict | None:
        """Like the team if user_id hasn't already liked it, else unlike it.
        Returns {'liked': bool, 'like_count': int}, or None if the team doesn't exist."""
        return self._toggle_like('internal.user_teams', 'team_id', 'internal.user_team_likes', 'team_id', team_id, user_id)

    # Likes and views for anything with `view_count` / `like_count` columns and a
    # (`likes_id_column`, user_id) likes table: teams and releases. Table and column names are
    # trusted internal identifiers (never user input) - they're interpolated into the SQL.

    def _record_view(self, table: str, id_column: str, item_id: str) -> None:
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute(f"UPDATE {table} SET view_count = view_count + 1 WHERE {id_column} = %s", (item_id,))

    def _toggle_like(self, table: str, id_column: str, likes_table: str, likes_id_column: str, item_id: str, user_id: str) -> dict | None:
        if not self.connection:
            return None
        with self.connection.cursor() as cur:
            cur.execute(f"SELECT 1 FROM {table} WHERE {id_column} = %s", (item_id,))
            if not cur.fetchone():
                return None
            cur.execute(f"DELETE FROM {likes_table} WHERE {likes_id_column} = %s AND user_id = %s", (item_id, user_id))
            if cur.rowcount > 0:
                cur.execute(
                    f"UPDATE {table} SET like_count = GREATEST(like_count - 1, 0) WHERE {id_column} = %s RETURNING like_count",
                    (item_id,),
                )
                liked = False
            else:
                cur.execute(
                    f"INSERT INTO {likes_table} ({likes_id_column}, user_id) VALUES (%s, %s) ON CONFLICT ({likes_id_column}, user_id) DO NOTHING",
                    (item_id, user_id),
                )
                cur.execute(
                    f"UPDATE {table} SET like_count = like_count + 1 WHERE {id_column} = %s RETURNING like_count",
                    (item_id,),
                )
                liked = True
            like_count = cur.fetchone()[0]
        return {'liked': liked, 'like_count': like_count}

    def _is_liked_by(self, likes_table: str, likes_id_column: str, item_id: str, user_id: str) -> bool:
        with self.connection.cursor() as cur:
            cur.execute(f"SELECT 1 FROM {likes_table} WHERE {likes_id_column} = %s AND user_id = %s", (item_id, user_id))
            return bool(cur.fetchone())

    def create_team(self, user_id: str | None, payload: dict) -> str:
        """Insert a new team row and return the generated team_id UUID string.
        If payload carries forked_from_id, also increments that source team's fork_count."""
        if not self.connection:
            raise RuntimeError("No database connection")
        roster = payload.get('roster', [])
        lineups = payload.get('lineups', [])
        fields = self._team_payload_fields(payload)
        # `forked_from_id` is a UUID column, but the fork source may be a synthetic team (source
        # 'mlb'/'asg') that's synthesized on-the-fly and never persisted to user_teams — its
        # team_id (e.g. "era-ALL_TIME-1-0-2005") isn't a real row, so there's nothing to link.
        forked_from_id = fields.get('forked_from_id')
        if forked_from_id and not _is_uuid(forked_from_id):
            fields.pop('forked_from_id')
        cols = ', '.join(['user_id'] + list(fields.keys()))
        placeholders = ', '.join(['%s'] * (1 + len(fields)))
        values = [user_id] + [
            PostgresDB._serialize_team_field(k, v)
            for k, v in fields.items()
        ]
        with self.connection.cursor() as cur:
            cur.execute(
                f"INSERT INTO internal.user_teams ({cols}) VALUES ({placeholders}) RETURNING team_id",
                values,
            )
            team_id = str(cur.fetchone()[0])
            self._upsert_roster(cur, team_id, roster)
            self._upsert_lineups(cur, team_id, lineups)
            forked_from_id = fields.get('forked_from_id')
            if forked_from_id:
                cur.execute(
                    "UPDATE internal.user_teams SET fork_count = fork_count + 1 WHERE team_id = %s",
                    (forked_from_id,),
                )
        return team_id

    def update_team(self, team_id: str, user_id: str, payload: dict) -> bool:
        """Update an existing team. Only the owner may update. Returns True if a row was updated."""
        if not self.connection:
            return False
        roster = payload.get('roster')
        lineups = payload.get('lineups')
        fields = self._team_payload_fields(payload)
        if not fields and roster is None and lineups is None:
            return False
        with self.connection.cursor() as cur:
            if fields:
                set_clause = ', '.join([f"{k} = %s" for k in fields.keys()])
                values = [
                    PostgresDB._serialize_team_field(k, v)
                    for k, v in fields.items()
                ]
                cur.execute(
                    f"UPDATE internal.user_teams SET {set_clause}, updated_at = NOW() WHERE team_id = %s AND user_id = %s",
                    values + [team_id, user_id],
                )
                if cur.rowcount == 0:
                    return False
            if (roster is not None or lineups is not None) and not fields:
                # Verify ownership when only child tables are changing
                cur.execute(
                    "SELECT 1 FROM internal.user_teams WHERE team_id = %s AND user_id = %s",
                    (team_id, user_id),
                )
                if not cur.fetchone():
                    return False
            if roster is not None:
                self._upsert_roster(cur, team_id, roster)
            if lineups is not None:
                self._upsert_lineups(cur, team_id, lineups)
        return True

    def delete_team(self, team_id: str, user_id: str) -> bool:
        """Delete a team owned by user_id. Returns True if a row was deleted."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute(
                "DELETE FROM internal.user_teams WHERE team_id = %s AND user_id = %s",
                (team_id, user_id),
            )
            return cur.rowcount > 0

    def admin_upsert_team(self, payload: dict) -> str:
        """Insert or update a team with no user_id ownership check (admin/CLI use only).
        If team_id is present in payload, attempts UPDATE first, then INSERT on miss (keeping
        the caller-supplied team_id, so bulk imports are idempotent). Returns team_id."""
        if not self.connection:
            raise RuntimeError("No database connection")
        roster = payload.get('roster', [])
        lineups = payload.get('lineups', [])
        team_id = payload.get('team_id')
        fields = self._admin_team_payload_fields(payload)
        with self.connection.cursor() as cur:
            if team_id:
                set_clause = ', '.join([f"{k} = %s" for k in fields.keys()])
                values = [
                    PostgresDB._serialize_team_field(k, v)
                    for k, v in fields.items()
                ]
                cur.execute(
                    f"UPDATE internal.user_teams SET {set_clause}, updated_at = NOW() WHERE team_id = %s",
                    values + [team_id],
                )
                if cur.rowcount > 0:
                    self._upsert_roster(cur, team_id, roster)
                    self._upsert_lineups(cur, team_id, lineups)
                    return team_id
            has_id = bool(team_id)
            cols = ', '.join((['team_id'] if has_id else []) + ['user_id'] + list(fields.keys()))
            placeholders = ', '.join(['%s'] * ((1 if has_id else 0) + 1 + len(fields)))
            values = ([team_id] if has_id else []) + [None] + [
                PostgresDB._serialize_team_field(k, v)
                for k, v in fields.items()
            ]
            cur.execute(
                f"INSERT INTO internal.user_teams ({cols}) VALUES ({placeholders}) RETURNING team_id",
                values,
            )
            team_id = str(cur.fetchone()[0])
            self._upsert_roster(cur, team_id, roster)
            self._upsert_lineups(cur, team_id, lineups)
            return team_id

    def admin_update_team(self, team_id: str, payload: dict) -> bool:
        """Update a team by id with no ownership check (admin only). Writes the admin-writable
        column set plus roster/lineups when present. Returns True if the row exists."""
        if not self.connection:
            return False
        roster = payload.get('roster')
        lineups = payload.get('lineups')
        fields = self._admin_team_payload_fields(payload)
        with self.connection.cursor() as cur:
            cur.execute("SELECT 1 FROM internal.user_teams WHERE team_id = %s", (team_id,))
            if not cur.fetchone():
                return False
            if fields:
                set_clause = ', '.join([f"{k} = %s" for k in fields.keys()])
                values = [PostgresDB._serialize_team_field(k, v) for k, v in fields.items()]
                cur.execute(
                    f"UPDATE internal.user_teams SET {set_clause}, updated_at = NOW() WHERE team_id = %s",
                    values + [team_id],
                )
            if roster is not None:
                self._upsert_roster(cur, team_id, roster)
            if lineups is not None:
                self._upsert_lineups(cur, team_id, lineups)
        return True

    def admin_delete_team(self, team_id: str) -> bool:
        """Delete a team by id with no ownership check (admin only). Returns True if a row went."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute("DELETE FROM internal.user_teams WHERE team_id = %s", (team_id,))
            return cur.rowcount > 0

    def find_published_team_id(self, origin_team_id: str) -> str | None:
        """The curated ('official') team previously published from `origin_team_id`, if any."""
        if not self.connection:
            return None
        with self.connection.cursor() as cur:
            cur.execute(
                "SELECT team_id FROM internal.user_teams "
                "WHERE origin_published_from = %s AND source = 'official' LIMIT 1",
                (origin_team_id,),
            )
            row = cur.fetchone()
            return str(row[0]) if row else None

    def resolve_wotc_card(
        self, name: str, showdown_set: str | None = None, year: str | int | None = None,
        team: str | None = None, limit: int = 8,
    ) -> list[dict]:
        """Fuzzy-match a player name against card_wotc for the CLI tournament importer.

        Returns candidate rows (card_id, name, year, showdown_set, team, points, is_pitcher)
        ranked by match quality then points. `showdown_set` / `year` / `team` narrow the pool
        when the source file supplies them.
        """
        if not self.connection:
            return []
        conditions = ["name ILIKE %s"]
        params: list = [f"%{name}%"]
        if showdown_set:
            conditions.append("showdown_set = %s")
            params.append(str(showdown_set))
        if year is not None:
            conditions.append("year = %s")
            params.append(str(year))
        if team:
            conditions.append("team = %s")
            params.append(team.upper())
        params.extend([name.lower(), f"{name.lower()}%", limit])
        query = f"""
            SELECT card_id, name, year, showdown_set, team, points, is_pitcher,
                   CASE
                       WHEN LOWER(name) = %s THEN 1
                       WHEN LOWER(name) LIKE %s THEN 2
                       ELSE 3
                   END AS match_rank
            FROM card_wotc
            WHERE {' AND '.join(conditions)} AND card_id IS NOT NULL
            ORDER BY match_rank ASC, points DESC NULLS LAST
            LIMIT %s
        """
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, params)
            return [dict(r) for r in cur.fetchall()]

    @staticmethod
    def _upsert_roster(cur, team_id: str, roster: list) -> None:
        """Replace all roster slots for a team in user_team_roster."""
        cur.execute("DELETE FROM internal.user_team_roster WHERE team_id = %s", (team_id,))
        if not roster:
            return
        now = datetime.now(tz=timezone.utc)
        batch = [
            (
                team_id,
                slot['card_id'],
                slot['card_source'],
                slot['roster_position'],
                i,
                slot.get('draft_order'),
                slot.get('pick_source', 'MANUAL'),
                now,
            )
            for i, slot in enumerate(roster)
        ]
        execute_values(cur, """
            INSERT INTO internal.user_team_roster
                (team_id, card_id, card_source, roster_position, sort_order, draft_order, pick_source, updated_at)
            VALUES %s
        """, batch)

    @staticmethod
    def _upsert_lineups(cur, team_id: str, lineups: list) -> None:
        """Replace all user-created lineups for a team in user_team_lineups.

        The computed 'Default' lineup is never stored, so callers are expected to have
        filtered it out (see validation in the PUT route).
        """
        cur.execute("DELETE FROM internal.user_team_lineups WHERE team_id = %s", (team_id,))
        if not lineups:
            return
        now = datetime.now(tz=timezone.utc)
        batch = [
            (
                team_id,
                lineup_index,
                lineup.get('name') or f'Lineup {lineup_index}',
                slot['card_id'],
                slot.get('card_source', 'BOT'),
                slot['batting_order'],
                now,
            )
            # lineup_index starts at 1 — index 0 is reserved for the computed Default
            for lineup_index, lineup in enumerate(lineups, start=1)
            for slot in lineup.get('slots') or []
        ]
        if not batch:
            return
        execute_values(cur, """
            INSERT INTO internal.user_team_lineups
                (team_id, lineup_index, lineup_name, card_id, card_source, batting_order, updated_at)
            VALUES %s
        """, batch)

    _TEAM_JSONB_FIELDS = frozenset({'player_filters', 'allowed_sets_by_source', 'strategy_deck'})

    @staticmethod
    def _serialize_team_field(key: str, value) -> object:
        """Serialize a team payload value for psycopg2. JSONB fields get extras.Json; TEXT[] stays as a list."""
        if key in PostgresDB._TEAM_JSONB_FIELDS and isinstance(value, (dict, list)):
            return extras.Json(value)
        return value

    # Columns a team's owner may write through the normal create/update routes. `source` and the
    # curation columns are deliberately absent — only the admin routes (_ADMIN_TEAM_FIELDS) set
    # those, so a user can't self-publish a team as 'official' or slot it into a collection.
    # `tags` is in neither set: only `set_team_tag` (the `teams tag` CLI) writes it.
    _USER_TEAM_FIELDS = {
        'name', 'abbreviation', 'primary_color', 'secondary_color',
        'is_public', 'logo_url', 'is_archived',
        'pts_limit', 'roster_size', 'min_bench', 'min_bullpen', 'num_starters', 'bench_pts_multiplier',
        'two_way_discount_mode', 'two_way_discount_value',
        'bullpen_order_custom',
        'allowed_sets', 'allowed_sets_by_source', 'player_filters', 'allowed_card_sources',
        'origin_template_id', 'creation_source', 'forked_from_id',
    }
    _ADMIN_TEAM_FIELDS = _USER_TEAM_FIELDS | {
        'source', 'collection_slug', 'subtitle', 'credit', 'collection_sort_index',
        'strategy_deck', 'published_by', 'published_at', 'origin_published_from',
    }

    @staticmethod
    def _team_payload_fields(payload: dict) -> dict:
        return {k: v for k, v in payload.items() if k in PostgresDB._USER_TEAM_FIELDS}

    @staticmethod
    def _admin_team_payload_fields(payload: dict) -> dict:
        return {k: v for k, v in payload.items() if k in PostgresDB._ADMIN_TEAM_FIELDS}

    @staticmethod
    def _serialize_team_row(row: dict) -> dict:
        from ..card.team_builder.team import derive_lineups_rotation
        row['team_id'] = str(row['team_id'])
        if row.get('created_at'):
            row['created_at'] = row['created_at'].isoformat()
        if row.get('updated_at'):
            row['updated_at'] = row['updated_at'].isoformat()
        row['is_archived'] = bool(row.get('is_archived'))
        row['view_count'] = int(row.get('view_count') or 0)
        row['like_count'] = int(row.get('like_count') or 0)
        row['fork_count'] = int(row.get('fork_count') or 0)
        row['forked_from_id'] = str(row['forked_from_id']) if row.get('forked_from_id') else None
        row.setdefault('liked_by_me', False)
        # The rotation and the 'Default' lineup are derived from the roster; user-created
        # lineups come off the row and are re-indexed behind the Default.
        row['lineups'], row['rotation'] = derive_lineups_rotation(
            row.get('roster') or [], row.get('lineups') or []
        )
        return row

    def _serialize_team_summaries(self, rows: list[dict], user_id: str | None = None) -> list[dict]:
        """Finalize lightweight team-summary rows: hydrate top-3 player refs into full
        card records (batched per source via fetch_card_list) and compute is_drafting.
        When `user_id` is given, batches a single lookup of which of these teams they've
        liked, rather than joining user_team_likes into the shared SELECT (which would
        fan out against the existing one-to-many roster/lineup joins)."""
        # Collect the unique top-player card ids per source across all teams
        ids_by_source: dict[str, set] = {}
        for row in rows:
            for ref in (row.get('top_player_refs') or []):
                ids_by_source.setdefault(ref['card_source'], set()).add(ref['card_id'])
        # Hydrate in a single query per source, keyed by (source, card_id)
        cards_by_key: dict[tuple, dict] = {}
        for source, ids in ids_by_source.items():
            id_list = list(ids)
            # A release card's slot holds its own id; its `card_id` is the card behind it
            id_column = 'id' if source == 'RELEASE' else 'card_id'
            records = self.fetch_card_list({'source': source, id_column: id_list, 'limit': len(id_list)}) or []
            for rec in records:
                cards_by_key[(source, rec.get(id_column))] = rec
        liked_team_ids: set = set()
        if user_id and rows:
            team_ids = [str(row['team_id']) for row in rows]
            with self.connection.cursor() as cur:
                cur.execute(
                    "SELECT team_id FROM internal.user_team_likes WHERE user_id = %s AND team_id = ANY(%s::uuid[])",
                    (user_id, team_ids),
                )
                liked_team_ids = {r[0] for r in cur.fetchall()}
        return [self._serialize_team_summary_row(row, cards_by_key, liked_team_ids) for row in rows]

    @staticmethod
    def _serialize_team_summary_row(row: dict, cards_by_key: dict, liked_team_ids: set | None = None) -> dict:
        team_id = row['team_id']
        row['liked_by_me'] = bool(liked_team_ids) and team_id in liked_team_ids
        row['team_id'] = str(team_id)
        if row.get('created_at'):
            row['created_at'] = row['created_at'].isoformat()
        if row.get('updated_at'):
            row['updated_at'] = row['updated_at'].isoformat()
        row['roster_count'] = int(row.get('roster_count') or 0)
        row['view_count'] = int(row.get('view_count') or 0)
        row['like_count'] = int(row.get('like_count') or 0)
        row['fork_count'] = int(row.get('fork_count') or 0)
        row['forked_from_id'] = str(row['forked_from_id']) if row.get('forked_from_id') else None
        # Synthetic (historical) summaries carry no creator — the key won't be on the row.
        row.setdefault('creator_username', None)
        # Synthetic (historical) summaries have no is_archived column — always treat as visible.
        row['is_archived'] = bool(row.get('is_archived'))
        row['is_drafting'] = PostgresDB._compute_is_drafting(row)
        # Hydrate top players in ranked (ref) order, dropping any that no longer resolve
        refs = row.pop('top_player_refs', None) or []
        row['top_players'] = [
            cards_by_key[(ref['card_source'], ref['card_id'])]
            for ref in refs
            if (ref['card_source'], ref['card_id']) in cards_by_key
        ]
        # Internal counts used only to compute is_drafting — not part of the payload
        for key in ('filled_field', 'filled_starters', 'filled_bullpen', 'filled_bench'):
            row.pop(key, None)
        return row

    @staticmethod
    def _compute_is_drafting(row: dict) -> bool:
        """Mirror the frontend isTeamDrafting thresholds using roster position counts.
        `_FINISHED_TEAM_SQL` is the same rule in SQL."""
        # Synthesized (mlb) and admin-curated (official) rosters are presented as finished
        # regardless of shape — they're never drafted in the builder.
        if row.get('source') in ('mlb', 'official'):
            return False
        if (row.get('filled_field') or 0) < 9:
            return True
        if (row.get('filled_starters') or 0) < (row.get('num_starters') or 0):
            return True
        if (row.get('filled_bench') or 0) < (row.get('min_bench') or 0):
            return True
        if (row.get('filled_bullpen') or 0) < (row.get('min_bullpen') or 0):
            return True
        # Past the hard minimums, roster_size slack can land in bench or bullpen (drafter's
        # call), so the team isn't done until every roster slot is filled.
        if (row.get('roster_count') or 0) < (row.get('roster_size') or 0):
            return True
        return False

# ------------------------------------------------------------------------
# RELEASES
# ------------------------------------------------------------------------

    def build_releases_table(self) -> None:
        """Create the releases, release_editions, and release_cards tables. Adds card_bot.status if missing."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS internal;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.releases (
                    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    name            TEXT NOT NULL,
                    description     TEXT,
                    created_by      TEXT NOT NULL,
                    is_official     BOOLEAN NOT NULL DEFAULT FALSE,
                    fork_parent_id  UUID REFERENCES internal.releases(id) ON DELETE SET NULL,
                    -- Unique per owner (uq_releases_owner_slug), see `_generate_release_slug`
                    slug            TEXT NOT NULL,
                    default_showdown_set TEXT,
                    created_at      TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    updated_at      TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                );
            """)
            # get_releases: a user's releases, newest first
            cur.execute("DROP INDEX IF EXISTS internal.idx_releases_created_by;")
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_releases_created_by_updated_at
                    ON internal.releases (created_by, updated_at DESC);
            """)
            # get_public_releases: newest first
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_releases_updated_at
                    ON internal.releases (updated_at DESC);
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_releases_is_official
                    ON internal.releases (is_official);
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_releases_fork_parent_id
                    ON internal.releases (fork_parent_id);
            """)
            # Admin-curated groupings of official releases, shown as their own shelf on the Release Builder
            # list (like team collections). A release joins one through `collection_slug`; `collection_sort_index`
            # orders its tile within the shelf.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.release_collection (
                    slug         TEXT PRIMARY KEY,
                    title        TEXT NOT NULL,
                    description  TEXT,
                    sort_index   INT NOT NULL DEFAULT 0,
                    is_visible   BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at   TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                    updated_at   TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
                );
            """)
            cur.execute("""
                ALTER TABLE internal.releases
                    ADD COLUMN IF NOT EXISTS collection_slug       TEXT,
                    ADD COLUMN IF NOT EXISTS collection_sort_index INT;
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.release_editions (
                    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    release_id      UUID NOT NULL REFERENCES internal.releases(id) ON DELETE CASCADE,
                    name            TEXT NOT NULL,
                    attributes      JSONB NOT NULL DEFAULT '{}',
                    -- Unique per release (uq_release_editions_slug), see `_generate_edition_slug`
                    slug            TEXT NOT NULL,
                    is_published    BOOLEAN NOT NULL DEFAULT FALSE,
                    created_at      TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    updated_at      TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                );
            """)
            # A published edition's private working copy while its owner edits (see `ReleaseDraft`).
            # Never published itself; publishing the release folds it into `draft_of` and deletes it.
            cur.execute("""
                ALTER TABLE internal.release_editions
                    ADD COLUMN IF NOT EXISTS draft_of UUID REFERENCES internal.release_editions(id) ON DELETE CASCADE;
            """)
            # When the edition first went public. Once set, edits go through a working copy, since team
            # rosters may hold its cards (even if the release is unpublished again later)
            cur.execute("""
                ALTER TABLE internal.release_editions
                    ADD COLUMN IF NOT EXISTS published_at TIMESTAMP WITH TIME ZONE;
            """)
            cur.execute("""
                UPDATE internal.release_editions SET published_at = updated_at
                 WHERE is_published AND published_at IS NULL;
            """)
            # Deleting something whose cards may be on teams retires it instead (see `delete_release` /
            # `remove_edition`): hidden everywhere, but its release_cards rows stay so rosters resolve.
            # `pending_removal` stages a published edition's removal until the next publish.
            cur.execute("ALTER TABLE internal.releases ADD COLUMN IF NOT EXISTS retired_at TIMESTAMP WITH TIME ZONE;")
            # Goes up with every card save; a save names the version it was based on, so one from a
            # stale tab can't overwrite newer cards (see `_bump_cards_version`)
            cur.execute("ALTER TABLE internal.release_editions ADD COLUMN IF NOT EXISTS cards_version INT NOT NULL DEFAULT 0;")
            cur.execute("""
                ALTER TABLE internal.release_editions
                    ADD COLUMN IF NOT EXISTS retired_at      TIMESTAMP WITH TIME ZONE,
                    ADD COLUMN IF NOT EXISTS pending_removal BOOLEAN NOT NULL DEFAULT FALSE;
            """)
            # A working copy shares its edition's name, so names are unique among real editions only.
            # Retired editions free their name for reuse.
            cur.execute("ALTER TABLE internal.release_editions DROP CONSTRAINT IF EXISTS unique_release_edition_name;")
            cur.execute("""
                SELECT 1 FROM pg_indexes
                 WHERE schemaname = 'internal' AND indexname = 'uq_release_editions_name'
                   AND indexdef NOT LIKE '%retired_at%'
            """)
            if cur.fetchone():
                cur.execute("DROP INDEX internal.uq_release_editions_name;")
            cur.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS uq_release_editions_name
                    ON internal.release_editions (release_id, name) WHERE draft_of IS NULL AND retired_at IS NULL;
            """)
            cur.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS uq_release_editions_draft_of
                    ON internal.release_editions (draft_of) WHERE draft_of IS NOT NULL;
            """)
            # First publish time, and the published version (0 until the first publish). Releases
            # published before these columns existed count from their last update.
            cur.execute("""
                ALTER TABLE internal.releases
                    ADD COLUMN IF NOT EXISTS published_at      TIMESTAMP WITH TIME ZONE,
                    ADD COLUMN IF NOT EXISTS published_version INT NOT NULL DEFAULT 0;
            """)
            # The link-preview image (see `ReleaseShareImage`), rendered when the release is published
            cur.execute("ALTER TABLE internal.releases ADD COLUMN IF NOT EXISTS share_image_path TEXT;")
            # Superseded by `visibility` below (kept so older deploys reading it don't break; no longer written)
            cur.execute("ALTER TABLE internal.releases ADD COLUMN IF NOT EXISTS is_listed BOOLEAN NOT NULL DEFAULT TRUE;")
            # Who can open the published release: 'listed' (Community and search), 'link' (anyone with
            # the link) or 'private' (only the owner: published for their own teams and card search).
            # Backfilled once from `is_listed`, while the column is still null.
            cur.execute("ALTER TABLE internal.releases ADD COLUMN IF NOT EXISTS visibility TEXT;")
            cur.execute("""
                UPDATE internal.releases SET visibility = CASE WHEN is_listed THEN 'listed' ELSE 'link' END
                 WHERE visibility IS NULL;
            """)
            cur.execute("""
                ALTER TABLE internal.releases
                    ALTER COLUMN visibility SET DEFAULT 'listed',
                    ALTER COLUMN visibility SET NOT NULL;
            """)
            cur.execute("""
                DO $$ BEGIN
                    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'releases_visibility_check') THEN
                        ALTER TABLE internal.releases ADD CONSTRAINT releases_visibility_check
                            CHECK (visibility IN ('listed', 'link', 'private'));
                    END IF;
                END $$;
            """)
            # Owner's toggle for "Remix" (see `remix_release`): others may start a release from this one.
            # Remixes record their source in `fork_parent_id`
            cur.execute("ALTER TABLE internal.releases ADD COLUMN IF NOT EXISTS allow_remix BOOLEAN NOT NULL DEFAULT TRUE;")
            # Owner's "work in progress" label, shown on the release's tile and header
            cur.execute("ALTER TABLE internal.releases ADD COLUMN IF NOT EXISTS is_wip BOOLEAN NOT NULL DEFAULT FALSE;")
            # Views and likes (see `_toggle_like`), the same shape as user_teams'
            cur.execute("""
                ALTER TABLE internal.releases
                    ADD COLUMN IF NOT EXISTS view_count INT NOT NULL DEFAULT 0,
                    ADD COLUMN IF NOT EXISTS like_count INT NOT NULL DEFAULT 0;
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.release_likes (
                    release_id UUID NOT NULL REFERENCES internal.releases(id) ON DELETE CASCADE,
                    user_id    TEXT NOT NULL,
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    PRIMARY KEY (release_id, user_id)
                );
            """)
            # Releases a user saved from someone else, so their cards show up in the user's card search
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.release_saves (
                    release_id UUID NOT NULL REFERENCES internal.releases(id) ON DELETE CASCADE,
                    user_id    TEXT NOT NULL,
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    PRIMARY KEY (release_id, user_id)
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_release_saves_user_id ON internal.release_saves (user_id, created_at DESC);")
            cur.execute("""
                UPDATE internal.releases r
                   SET published_at = r.updated_at, published_version = 1
                 WHERE r.published_at IS NULL
                   AND EXISTS (SELECT 1 FROM internal.release_editions e WHERE e.release_id = r.id AND e.is_published);
            """)
            # Every edition of a release, working copies included (uq_release_editions_name is partial)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_release_editions_release_id
                    ON internal.release_editions (release_id);
            """)
            # "has a published edition" EXISTS checks in get_release / get_public_releases
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_release_editions_published_release_id
                    ON internal.release_editions (release_id) WHERE is_published;
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.release_cards (
                    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    edition_id        UUID NOT NULL REFERENCES internal.release_editions(id) ON DELETE CASCADE,
                    source_card_id    TEXT,
                    source_card_type  TEXT,
                    card_snapshot     JSONB NOT NULL,
                    card_number       TEXT,
                    card_overrides    JSONB,
                    created_at        TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    updated_at        TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    CONSTRAINT unique_card_number UNIQUE (edition_id, card_number)
                );
            """)
            cur.execute("""
                ALTER TABLE internal.release_cards
                    ALTER COLUMN card_number DROP NOT NULL;
            """)
            # Card numbers are free-form strings ("007", "CC01"); the guard skips a table rewrite once converted
            cur.execute("""
                DO $$
                BEGIN
                    IF (SELECT data_type FROM information_schema.columns
                         WHERE table_schema = 'internal' AND table_name = 'release_cards' AND column_name = 'card_number') = 'integer' THEN
                        ALTER TABLE internal.release_cards ALTER COLUMN card_number TYPE TEXT USING card_number::text;
                    END IF;
                END $$;
            """)
            cur.execute("""
                ALTER TABLE internal.release_cards
                    ADD COLUMN IF NOT EXISTS tags TEXT[] NOT NULL DEFAULT '{}';
            """)
            # User-chosen slot (1 = front) on the release's list tile; NULL leaves it to the default pick
            cur.execute("""
                ALTER TABLE internal.release_cards
                    ADD COLUMN IF NOT EXISTS preview_rank SMALLINT
                    CHECK (preview_rank BETWEEN 1 AND 3);
            """)
            # Per-card tweaks on top of the edition defaults, e.g. {"style": {"image_parallel": "GOLD"}}
            cur.execute("""
                ALTER TABLE internal.release_cards
                    ADD COLUMN IF NOT EXISTS card_overrides JSONB;
            """)
            # Set when a card leaves a published edition: the row stays so team rosters holding it still
            # resolve, but editions, search and counts skip it. Re-adding the card clears it.
            cur.execute("""
                ALTER TABLE internal.release_cards
                    ADD COLUMN IF NOT EXISTS retired_at TIMESTAMP WITH TIME ZONE;
            """)
            # Snapshot fields the release list tiles read for every card in a release. Stored generated
            # columns, so the tiles never decompress the TOASTed card_snapshot (~90ms per release) and
            # saves need no extra writes
            cur.execute("""
                ALTER TABLE internal.release_cards
                    ADD COLUMN IF NOT EXISTS card_name TEXT GENERATED ALWAYS AS (card_snapshot->>'name') STORED,
                    ADD COLUMN IF NOT EXISTS card_points NUMERIC GENERATED ALWAYS AS (
                        CASE WHEN jsonb_typeof(card_snapshot->'points') = 'number'
                             THEN (card_snapshot->>'points')::numeric END) STORED,
                    ADD COLUMN IF NOT EXISTS card_showdown_set TEXT GENERATED ALWAYS AS (card_snapshot->>'showdown_set') STORED;
            """)
            # One row per publish: what changed and the owner's note
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.release_versions (
                    release_id   UUID NOT NULL REFERENCES internal.releases(id) ON DELETE CASCADE,
                    version      INT  NOT NULL,
                    note         TEXT,
                    changes      JSONB NOT NULL DEFAULT '[]',
                    published_by TEXT NOT NULL,
                    published_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    PRIMARY KEY (release_id, version)
                );
            """)
            # edition_id lookups (card lists, card_count) are covered by unique_card_number (edition_id, card_number)
            cur.execute("DROP INDEX IF EXISTS internal.idx_release_cards_edition_id;")
            # Upsert key for saves, so release_cards.id stays stable while a card stays in its edition
            # (league rosters reference drafted cards by it)
            cur.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS uq_release_cards_edition_source
                    ON internal.release_cards (edition_id, source_card_id);
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_release_cards_source
                    ON internal.release_cards (source_card_id, source_card_type);
            """)
            # Unused by any query, and every save rewrites each kept card's snapshot - not worth the write cost
            cur.execute("DROP INDEX IF EXISTS internal.idx_release_cards_snapshot_team;")

            # Rendered card images, keyed by source card rather than release_cards.id (which predates
            # stable ids on save). `render_hash` is the hash of the inputs
            # behind the stored image; `failed_hash` the inputs whose last render failed.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.release_card_images (
                    edition_id      UUID NOT NULL REFERENCES internal.release_editions(id) ON DELETE CASCADE,
                    source_card_id  TEXT NOT NULL,
                    render_hash     TEXT,
                    storage_path    TEXT,
                    thumbnail_path  TEXT,
                    rendered_at     TIMESTAMP WITH TIME ZONE,
                    failed_hash     TEXT,
                    error           TEXT,
                    updated_at      TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    PRIMARY KEY (edition_id, source_card_id)
                );
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.release_image_jobs (
                    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    edition_id  UUID NOT NULL REFERENCES internal.release_editions(id) ON DELETE CASCADE,
                    user_id     TEXT NOT NULL,
                    status      TEXT NOT NULL DEFAULT 'queued',
                    total       INT  NOT NULL DEFAULT 0,
                    completed   INT  NOT NULL DEFAULT 0,
                    failed      INT  NOT NULL DEFAULT 0,
                    error       TEXT,
                    dyno        TEXT,
                    created_at  TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    updated_at  TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    finished_at TIMESTAMP WITH TIME ZONE
                );
            """)
            # At most one in-flight job per edition; also drives the stale-job reaper
            cur.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_release_image_jobs_active_edition
                    ON internal.release_image_jobs (edition_id) WHERE status IN ('queued', 'running');
            """)
            # get_latest_release_image_job
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_release_image_jobs_edition_created_at
                    ON internal.release_image_jobs (edition_id, created_at DESC);
            """)
        self._migrate_edition_slugs_per_release()
        self._migrate_release_slugs_per_owner()
        self._build_username_history()

    def _migrate_release_slugs_per_owner(self) -> None:
        """One-time: release slugs used to be unique across every user's releases (so a second
        "2026 Base" got `2026-base-3fa9c1`). Links are now `/r/<owner>/<slug>`, so slugs only need to be
        unique per owner: rewrites them from each release's name, oldest first (so it keeps the plain
        slug), and keeps the old one in `legacy_slug` so links shared before (`/r/<slug>`) still resolve.
        Runs only while the old constraint exists, in one transaction so a failure changes nothing."""
        with self.transaction() as cur:
            cur.execute("ALTER TABLE internal.releases ADD COLUMN IF NOT EXISTS legacy_slug TEXT;")
            cur.execute("""
                SELECT 1 FROM pg_constraint
                 WHERE conname = 'releases_slug_key' AND conrelid = 'internal.releases'::regclass
            """)
            if cur.fetchone():
                cur.execute("UPDATE internal.releases SET legacy_slug = slug;")
                cur.execute("ALTER TABLE internal.releases DROP CONSTRAINT releases_slug_key;")
                cur.execute("""
                    SELECT id, created_by, name FROM internal.releases
                     ORDER BY created_by, retired_at NULLS FIRST, created_at
                """)
                taken: dict = {}
                for release_id, owner_id, name in cur.fetchall():
                    # Retired releases keep a slug too (their rows stay for rosters), after the live ones
                    slug = self._next_free_slug(self._slugify(name, 'release'), taken.setdefault(owner_id, set()))
                    taken[owner_id].add(slug)
                    cur.execute("UPDATE internal.releases SET slug = %s WHERE id = %s", (slug, release_id))
            cur.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS uq_releases_owner_slug
                    ON internal.releases (created_by, slug);
            """)
            cur.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS uq_releases_legacy_slug
                    ON internal.releases (legacy_slug) WHERE legacy_slug IS NOT NULL;
            """)

    def _build_username_history(self) -> None:
        """Usernames a user had before, so release links made under an old one (`/r/<old>/<slug>`)
        still resolve after a rename (see `get_release_id_by_owner_slug`). Usernames are changed from
        the app straight through Supabase, so a trigger on `public.profiles` records them. It runs as
        the app's own role (SECURITY DEFINER), since the user's role can't write to `internal`. If an
        old username is later taken by someone else, the new owner's releases win."""
        with self.connection.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.username_history (
                    username    TEXT PRIMARY KEY,
                    user_id     TEXT NOT NULL,
                    changed_at  TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                );
            """)
            cur.execute("""
                CREATE OR REPLACE FUNCTION internal.record_username_change() RETURNS trigger
                LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
                BEGIN
                    IF OLD.username IS NOT NULL AND OLD.username IS DISTINCT FROM NEW.username THEN
                        INSERT INTO internal.username_history (username, user_id)
                        VALUES (OLD.username, OLD.id::text)
                        ON CONFLICT (username) DO UPDATE SET user_id = EXCLUDED.user_id, changed_at = NOW();
                    END IF;
                    RETURN NEW;
                END;
                $$;
            """)
            cur.execute("DROP TRIGGER IF EXISTS trg_profiles_username_history ON public.profiles;")
            cur.execute("""
                CREATE TRIGGER trg_profiles_username_history AFTER UPDATE OF username ON public.profiles
                FOR EACH ROW EXECUTE FUNCTION internal.record_username_change();
            """)

    def _migrate_edition_slugs_per_release(self) -> None:
        """One-time: edition slugs used to be unique across every release (so most were `main-3fa9c1`).
        Rewrites them per release, oldest edition first (so it keeps the plain slug), then swaps the
        global unique constraint for `uq_release_editions_slug`. Runs only while the old constraint
        exists, in one transaction so a failure leaves the old slugs in place."""
        with self.transaction() as cur:
            cur.execute("""
                SELECT 1 FROM pg_constraint
                 WHERE conname = 'release_editions_slug_key' AND conrelid = 'internal.release_editions'::regclass
            """)
            if cur.fetchone():
                cur.execute("ALTER TABLE internal.release_editions DROP CONSTRAINT release_editions_slug_key;")
                cur.execute("""
                    SELECT id, release_id, name, retired_at IS NOT NULL FROM internal.release_editions
                     WHERE draft_of IS NULL ORDER BY release_id, retired_at NULLS FIRST, created_at
                """)
                taken: dict = {}
                for edition_id, release_id, name, is_retired in cur.fetchall():
                    # Retired editions sit outside the unique index, but get a slug clear of the live ones anyway
                    slug = self._next_free_slug(self._slugify(name, 'edition'), taken.setdefault(release_id, set()))
                    taken[release_id].add(slug)
                    cur.execute("UPDATE internal.release_editions SET slug = %s WHERE id = %s", (slug, edition_id))
                # A working copy shares its edition's slug
                cur.execute("""
                    UPDATE internal.release_editions d SET slug = e.slug
                      FROM internal.release_editions e WHERE d.draft_of = e.id
                """)
            cur.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS uq_release_editions_slug
                    ON internal.release_editions (release_id, slug) WHERE draft_of IS NULL AND retired_at IS NULL;
            """)

    # Release list tiles show off up to 3 rendered card images: cards the user ranked (preview_rank 1-3)
    # first, then the first edition (by name, matching the edition tabs), then highest points.
    # `{edition_filter}` limits which editions they draw from; `{draft_scope}` picks live editions or working copies.
    _RELEASE_PREVIEW_IMAGES_COLUMN = """
            COALESCE((
                SELECT json_agg(
                           json_build_object('thumbnail_path', p.thumbnail_path, 'storage_path', p.storage_path, 'name', p.name)
                           ORDER BY p.preview_rank NULLS LAST, p.edition_name, p.points DESC NULLS LAST
                       )
                  FROM (
                    SELECT i.thumbnail_path, i.storage_path, rc.card_name AS name, rc.preview_rank, pe.name AS edition_name,
                           rc.card_points AS points
                      FROM internal.release_editions pe
                      JOIN internal.release_cards rc ON rc.edition_id = pe.id AND rc.retired_at IS NULL
                      JOIN internal.release_card_images i
                        ON i.edition_id = pe.id AND i.source_card_id = rc.source_card_id
                     WHERE pe.release_id = r.id
                       AND {draft_scope}
                       AND i.thumbnail_path IS NOT NULL
                       {edition_filter}
                     ORDER BY rc.preview_rank NULLS LAST, edition_name, points DESC NULLS LAST
                     LIMIT 3
                  ) p
            ), '[]'::json) AS preview_images,
    """

    # Distinct Showdown sets across the release's cards, for the list tiles' set logos.
    # `{edition_filter}` limits which editions count (like `_RELEASE_PREVIEW_IMAGES_COLUMN`).
    _RELEASE_SHOWDOWN_SETS_COLUMN = """
            COALESCE((
                SELECT array_agg(DISTINCT rc.card_showdown_set)
                  FROM internal.release_editions pe
                  JOIN internal.release_cards rc ON rc.edition_id = pe.id AND rc.retired_at IS NULL
                 WHERE pe.release_id = r.id
                   AND {draft_scope}
                   AND rc.card_showdown_set IS NOT NULL
                   {edition_filter}
            ), ARRAY[]::text[]) AS showdown_sets,
    """

    # Profiles are keyed by the auth user id as text; a subquery keeps it out of the GROUP BY
    _RELEASE_SELECT_TEMPLATE = """
        SELECT
            r.id, r.name, r.description, r.created_by, r.is_official, r.collection_slug, r.collection_sort_index,
            r.fork_parent_id, r.slug, r.default_showdown_set, r.created_at, r.updated_at,
            r.published_at, r.published_version, r.share_image_path, r.view_count, r.like_count, r.visibility, r.allow_remix, r.is_wip, r.allow_comments,
            (SELECT COUNT(*) FROM internal.comments cm
              WHERE cm.subject_type = 'release' AND cm.subject_id = r.id AND cm.deleted_at IS NULL) AS comment_count,
            -- The release this one was remixed from, for its credit. Linked only while anyone can find it
            -- (published, listed, not retired), so a remix never exposes a link-only or private release
            (SELECT json_build_object(
                        'id', fp.id, 'name', fp.name,
                        'creator_username', (SELECT p.username FROM public.profiles p WHERE p.id::text = fp.created_by),
                        'is_linkable', fp.retired_at IS NULL AND fp.visibility = 'listed'
                                       AND EXISTS (SELECT 1 FROM internal.release_editions fe WHERE fe.release_id = fp.id AND fe.is_published)
                    )
               FROM internal.releases fp WHERE fp.id = r.fork_parent_id) AS fork_parent,
            (SELECT MAX(v.published_at) FROM internal.release_versions v WHERE v.release_id = r.id) AS version_published_at,
            -- What the current version changed, for the header's "what's new" line
            (SELECT v.changes FROM internal.release_versions v WHERE v.release_id = r.id
              ORDER BY v.version DESC LIMIT 1) AS latest_version_changes,
            {cards_added_at} AS cards_added_at,
            -- Unpublished work the owner hasn't published yet: an edited working copy, or a new edition
            -- of an already-published release
            EXISTS (
                SELECT 1 FROM internal.release_editions pe
                 WHERE pe.release_id = r.id
                   AND r.published_version > 0
                   AND ((pe.draft_of IS NOT NULL AND pe.updated_at > pe.created_at)
                        OR (pe.draft_of IS NULL AND pe.published_at IS NULL AND pe.retired_at IS NULL)
                        OR (pe.draft_of IS NULL AND pe.pending_removal))
            ) AS has_pending_changes,
            (SELECT p.username FROM public.profiles p WHERE p.id::text = r.created_by) AS creator_username,
            -- The creator's avatar, or the color behind their initials when they haven't uploaded one
            (SELECT us.avatar_url FROM internal.user_settings us WHERE us.user_id = r.created_by) AS creator_avatar_url,
            (SELECT us.default_primary_color FROM internal.user_settings us WHERE us.user_id = r.created_by) AS creator_primary_color,
            {extra_columns}
            COALESCE(
                json_agg(
                    json_build_object(
                        'id',            e.id,
                        'name',          e.name,
                        'attributes',    e.attributes,
                        'slug',          e.slug,
                        'is_published',  e.is_published,
                        'published_at',  e.published_at,
                        -- Went live with an update rather than the first publish: a version is stamped in the
                        -- same transaction (same NOW()) as the editions it publishes
                        'added_in_update', EXISTS (
                            SELECT 1 FROM internal.release_versions v
                             WHERE v.release_id = r.id AND v.version > 1 AND v.published_at = e.published_at
                        ),
                        'card_count',    (SELECT COUNT(*) FROM internal.release_cards rc WHERE rc.edition_id = e.id AND rc.retired_at IS NULL),
                        -- The owner deleted it; it stays live until they publish (see `remove_edition`)
                        'pending_removal', e.pending_removal,
                        -- The owner's working copy, if they're editing the published edition
                        'draft',         (
                            SELECT json_build_object(
                                       'id', d.id, 'name', d.name,
                                       'card_count', (SELECT COUNT(*) FROM internal.release_cards rc WHERE rc.edition_id = d.id)
                                   )
                              FROM internal.release_editions d WHERE d.draft_of = e.id
                        )
                    ) ORDER BY e.name
                ) FILTER (WHERE e.id IS NOT NULL),
                '[]'::json
            ) AS editions
        FROM internal.releases r
        LEFT JOIN internal.release_editions e ON e.release_id = r.id AND e.draft_of IS NULL AND e.retired_at IS NULL
    """
    # When an update last added cards (a new edition or cards added to one). The first publish records no
    # changes, so this is null until a later version adds something; a republish that only edits doesn't count
    _RELEASE_CARDS_ADDED_AT = """(
        SELECT MAX(v.published_at) FROM internal.release_versions v
         WHERE v.release_id = r.id
           AND EXISTS (
               SELECT 1 FROM jsonb_array_elements(v.changes) c
                WHERE COALESCE((c->>'is_new')::boolean, FALSE) OR COALESCE((c->>'added')::int, 0) > 0
           )
    )"""
    _RELEASE_SELECT_TEMPLATE = _RELEASE_SELECT_TEMPLATE.replace('{cards_added_at}', _RELEASE_CARDS_ADDED_AT)
    _RELEASE_BASE_SELECT = _RELEASE_SELECT_TEMPLATE.format(extra_columns='')

    @classmethod
    def _release_list_select(cls, published_only: bool, working_copies: bool = False) -> str:
        """`_RELEASE_BASE_SELECT` plus `preview_images` and `showdown_sets`, drawn only from
        published editions when `published_only` (lists other users see). `working_copies` draws from
        each edition's unpublished working copy when it has one (the tile as it will look once published)."""
        edition_filter = 'AND pe.is_published' if published_only else ''
        draft_scope = (
            "(pe.draft_of IS NOT NULL OR NOT EXISTS (SELECT 1 FROM internal.release_editions wd WHERE wd.draft_of = pe.id))"
            if working_copies else "pe.draft_of IS NULL"
        )
        extra_columns = (
            cls._RELEASE_PREVIEW_IMAGES_COLUMN.format(edition_filter=edition_filter, draft_scope=draft_scope)
            + cls._RELEASE_SHOWDOWN_SETS_COLUMN.format(edition_filter=edition_filter, draft_scope=draft_scope)
        )
        return cls._RELEASE_SELECT_TEMPLATE.format(extra_columns=extra_columns)

    def get_releases(self, user_id: str) -> list[dict]:
        """Return all releases created by user_id, newest first. Editions are metadata-only (no cards)."""
        if not self.connection:
            return []
        query = self._release_list_select(published_only=False) + """
            WHERE r.created_by = %s AND r.retired_at IS NULL
            GROUP BY r.id
            ORDER BY r.updated_at DESC
        """
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (user_id,))
            return [self._serialize_release_row(dict(r)) for r in cur.fetchall()]

    # `sort` -> ORDER BY for the public list. Popular weighs likes from the last 30 days first, so a
    # new favorite can climb past older ones, then all-time likes and views.
    _PUBLIC_RELEASE_SORTS = {
        'popular': """
            (SELECT COUNT(*) FROM internal.release_likes l
              WHERE l.release_id = r.id AND l.created_at > NOW() - INTERVAL '30 days') DESC,
            r.like_count DESC, r.view_count DESC, r.published_at DESC NULLS LAST""",
        # A release comes back to the top when an update adds cards, not for edits alone
        'new': f"COALESCE({_RELEASE_CARDS_ADDED_AT}, r.published_at) DESC NULLS LAST, r.updated_at DESC",
        'updated': "r.updated_at DESC",
    }

    def get_release_collections(self, include_hidden: bool = False) -> list[dict]:
        """Release collections ordered by sort_index, each with a `release_count` of the listed, published,
        official releases in it. `include_hidden=False` (the public path) drops hidden collections."""
        if not self.connection:
            return []
        where = "" if include_hidden else "WHERE c.is_visible = TRUE"
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(f"""
                SELECT c.slug, c.title, c.description, c.sort_index, c.is_visible,
                       COUNT(r.id) FILTER (
                           WHERE r.is_official AND r.visibility = 'listed' AND r.retired_at IS NULL
                             AND EXISTS (SELECT 1 FROM internal.release_editions pe WHERE pe.release_id = r.id AND pe.is_published)
                       ) AS release_count
                  FROM internal.release_collection c
                  LEFT JOIN internal.releases r ON r.collection_slug = c.slug
                {where}
                 GROUP BY c.slug
                 ORDER BY c.sort_index ASC, c.title ASC
            """)
            rows = [dict(r) for r in cur.fetchall()]
        for row in rows:
            row['release_count'] = int(row.get('release_count') or 0)
        return rows

    def upsert_release_collection(self, slug: str, **fields) -> dict:
        """Insert or update a collection. `fields` may include title, description, sort_index, is_visible."""
        if not self.connection:
            raise RuntimeError("No database connection")
        data = {k: v for k, v in fields.items() if k in {'title', 'description', 'sort_index', 'is_visible'} and v is not None}
        cols = ['slug'] + list(data.keys())
        updates = ', '.join(f"{k} = EXCLUDED.{k}" for k in data) or "slug = EXCLUDED.slug"
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"""INSERT INTO internal.release_collection ({', '.join(cols)})
                    VALUES ({', '.join(['%s'] * len(cols))})
                    ON CONFLICT (slug) DO UPDATE SET {updates}, updated_at = NOW()
                    RETURNING slug, title, description, sort_index, is_visible""",
                [slug] + list(data.values()),
            )
            return dict(cur.fetchone())

    def delete_release_collection(self, slug: str) -> str | None:
        """'in_use' while any release is in it, 'deleted', or None if there's no such collection."""
        if not self.connection:
            return None
        with self.connection.cursor() as cur:
            cur.execute("SELECT 1 FROM internal.releases WHERE collection_slug = %s LIMIT 1", (slug,))
            if cur.fetchone():
                return 'in_use'
            cur.execute("DELETE FROM internal.release_collection WHERE slug = %s", (slug,))
            return 'deleted' if cur.rowcount > 0 else None

    def set_release_collection(self, release_id: str, slug: Optional[str], sort_index: Optional[int] = None) -> Optional[bool]:
        """Put an official release in a collection (or take it out with `slug` None). Doesn't touch
        `updated_at`, so it never reorders the lists. False if the release isn't official, None if the
        collection doesn't exist."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            if slug is not None:
                cur.execute("SELECT 1 FROM internal.release_collection WHERE slug = %s", (slug,))
                if not cur.fetchone():
                    return None
            cur.execute("""
                UPDATE internal.releases SET collection_slug = %s, collection_sort_index = %s
                 WHERE id = %s AND is_official AND retired_at IS NULL
            """, (slug, sort_index if slug is not None else None, release_id))
            return cur.rowcount > 0

    def get_public_releases(self, limit: int = 50, offset: int = 0, section: Optional[str] = None, sort: str = 'updated',
                            search: Optional[str] = None, viewer_id: Optional[str] = None) -> list[dict]:
        """Listed releases with at least one published edition. `section` 'official' / 'community' splits on
        `is_official`, except that 'community' keeps `viewer_id`'s own official releases; `search` matches
        the name or creator's username."""
        if not self.connection:
            return []
        # Escape LIKE wildcards so a search for "100%" means the text
        escaped = re.sub(r'([%_\\])', r'\\\1', search.strip()) if search and search.strip() else None
        pattern = f"%{escaped}%" if escaped else None
        query = self._release_list_select(published_only=True) + """
            WHERE EXISTS (
                SELECT 1 FROM internal.release_editions pe
                WHERE pe.release_id = r.id AND pe.is_published = TRUE
            )
              AND r.visibility = 'listed' AND r.retired_at IS NULL
              AND (%(section)s::text IS NULL OR r.is_official = (%(section)s = 'official')
                   OR (%(section)s = 'community' AND r.created_by = %(viewer_id)s::text))
              AND (%(pattern)s::text IS NULL
                   OR r.name ILIKE %(pattern)s
                   OR EXISTS (SELECT 1 FROM public.profiles p WHERE p.id::text = r.created_by AND p.username ILIKE %(pattern)s))
            GROUP BY r.id
            ORDER BY """ + self._PUBLIC_RELEASE_SORTS.get(sort, self._PUBLIC_RELEASE_SORTS['updated']) + """
            LIMIT %(limit)s OFFSET %(offset)s
        """
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, {
                'section': section if section in ('official', 'community') else None,
                'pattern': pattern, 'limit': limit, 'offset': offset, 'viewer_id': viewer_id,
            })
            rows = [self._visitor_release_row(dict(r)) for r in cur.fetchall()]
        self._add_viewer_engagement(rows, viewer_id)
        return [self._serialize_release_row(row) for row in rows]

    def get_release(self, release_id: str, user_id: str | None = None) -> dict | None:
        """Return a single release (with metadata-only editions). Enforces ownership unless
        it has at least one published edition and isn't private. Its `preview_images` and `showdown_sets`
        come from published editions only, for the public header."""
        if not self.connection:
            return None
        query = self._release_list_select(published_only=True) + """
            WHERE r.id = %s AND r.retired_at IS NULL
              AND (
                  r.created_by = %s
                  OR (r.visibility <> 'private' AND EXISTS (
                      SELECT 1 FROM internal.release_editions pe
                      WHERE pe.release_id = r.id AND pe.is_published = TRUE
                  ))
              )
            GROUP BY r.id
        """
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (release_id, user_id))
            row = cur.fetchone()
            if not row:
                print(f"Release {release_id} not found or access denied for user {user_id}.")
                return None
            row = dict(row)
        if user_id is None or row['created_by'] != user_id:
            row = self._visitor_release_row(row)
        self._add_viewer_engagement([row], user_id)
        return self._serialize_release_row(row)

    def _add_viewer_engagement(self, rows: list[dict], viewer_id: str | None) -> None:
        """Sets `liked_by_me` / `saved_by_me` on release rows for a signed-in viewer, in one lookup
        for the whole list (so a list tile opens with its header's like and save state already known).
        Left unset for an anonymous viewer."""
        if viewer_id is None or not rows:
            return
        release_ids = [str(row['id']) for row in rows]
        with self.connection.cursor() as cur:
            cur.execute("""
                SELECT release_id::text, 'liked' FROM internal.release_likes
                 WHERE user_id = %(viewer_id)s AND release_id = ANY(%(ids)s::uuid[])
                UNION ALL
                SELECT release_id::text, 'saved' FROM internal.release_saves
                 WHERE user_id = %(viewer_id)s AND release_id = ANY(%(ids)s::uuid[])
            """, {'viewer_id': viewer_id, 'ids': release_ids})
            engaged = set(cur.fetchall())
        for row in rows:
            release_id = str(row['id'])
            row['liked_by_me'] = (release_id, 'liked') in engaged
            row['saved_by_me'] = (release_id, 'saved') in engaged

    def create_release(self, user_id: str, payload: dict, with_main_edition: bool = False) -> str:
        """Insert a new release row and return the generated release id (UUID string). With
        `with_main_edition`, its empty "main" edition is created in the same transaction, so a
        release is never left without the edition the builder opens to."""
        if not self.connection:
            raise RuntimeError("No database connection")
        fields = self._release_payload_fields(payload)
        with self.transaction() as cur:
            slug = self._generate_release_slug(cur, user_id, payload.get('name', ''))
            cols = ', '.join(['created_by', 'slug'] + list(fields.keys()))
            placeholders = ', '.join(['%s'] * (2 + len(fields)))
            values = [user_id, slug] + list(fields.values())
            cur.execute(
                f"INSERT INTO internal.releases ({cols}) VALUES ({placeholders}) RETURNING id",
                values,
            )
            release_id = str(cur.fetchone()[0])
            if with_main_edition:
                cur.execute(
                    "INSERT INTO internal.release_editions (release_id, name, slug) VALUES (%s, %s, %s)",
                    (release_id, 'main', 'main'),
                )
        return release_id

    def remix_release(self, source_release_id: str, user_id: str, payload: dict) -> Optional[str]:
        """Start a new release owned by user_id from someone else's published release, in one
        transaction: its live editions (settings like card style, numbering and the algorithm are in
        `attributes`), their live cards, and their image rows, sharing the same files (every file
        delete checks no other row points to it, see `_unshared_release_image_paths`). Nothing is
        published; the new release credits the source via `fork_parent_id`. Returns its id, or None if
        the source isn't published, is private, is the user's own, or its owner turned remixes off."""
        if not self.connection:
            raise RuntimeError("No database connection")
        fields = self._release_payload_fields(payload)
        with self.transaction() as cur:
            # FOR SHARE makes a publish of the source (FOR UPDATE, `_lock_owned_release`) wait for the
            # copy to commit, so the remix copies one version of it
            cur.execute("""
                SELECT r.id FROM internal.releases r
                 WHERE r.id = %s AND r.created_by <> %s AND r.allow_remix AND r.visibility <> 'private' AND r.retired_at IS NULL
                   AND EXISTS (SELECT 1 FROM internal.release_editions e WHERE e.release_id = r.id AND e.is_published)
                   FOR SHARE
            """, (source_release_id, user_id))
            if not cur.fetchone():
                return None
            slug = self._generate_release_slug(cur, user_id, payload.get('name', ''))
            cols = ', '.join(['created_by', 'slug', 'fork_parent_id'] + list(fields.keys()))
            placeholders = ', '.join(['%s'] * (3 + len(fields)))
            cur.execute(
                f"INSERT INTO internal.releases ({cols}) VALUES ({placeholders}) RETURNING id",
                [user_id, slug, source_release_id] + list(fields.values()),
            )
            release_id = str(cur.fetchone()[0])
            # The source's editions as visitors see them: live ones, not the owner's working copies.
            # Their names and slugs are already unique among the source's live editions.
            cur.execute("""
                SELECT id FROM internal.release_editions
                 WHERE release_id = %s AND is_published AND draft_of IS NULL AND retired_at IS NULL
            """, (source_release_id,))
            for (source_edition_id,) in cur.fetchall():
                cur.execute("""
                    INSERT INTO internal.release_editions (release_id, name, attributes, slug)
                    SELECT %s, name, attributes, slug FROM internal.release_editions WHERE id = %s
                    RETURNING id
                """, (release_id, source_edition_id))
                edition_id = cur.fetchone()[0]
                cur.execute(f"""
                    INSERT INTO internal.release_cards (edition_id, {self._RELEASE_CARD_COPY_COLUMNS})
                    SELECT %s, {self._RELEASE_CARD_COPY_COLUMNS} FROM internal.release_cards
                     WHERE edition_id = %s AND retired_at IS NULL
                """, (edition_id, source_edition_id))
                cur.execute(f"""
                    INSERT INTO internal.release_card_images (edition_id, {self._RELEASE_IMAGE_COPY_COLUMNS})
                    SELECT %s, {self._RELEASE_IMAGE_COPY_COLUMNS} FROM internal.release_card_images i
                     WHERE i.edition_id = %s
                       AND EXISTS (SELECT 1 FROM internal.release_cards rc
                                    WHERE rc.edition_id = i.edition_id AND rc.source_card_id = i.source_card_id AND rc.retired_at IS NULL)
                """, (edition_id, source_edition_id))
        return release_id

    def update_release(self, release_id: str, user_id: str, payload: dict) -> bool:
        """Update an existing release's metadata. Only the owner may update. Returns True if updated."""
        if not self.connection:
            return False
        fields = self._release_payload_fields(payload)
        if not fields:
            return False
        with self.connection.cursor() as cur:
            set_clause = ', '.join([f"{k} = %s" for k in fields.keys()])
            cur.execute(
                f"UPDATE internal.releases SET {set_clause}, updated_at = NOW() WHERE id = %s AND created_by = %s AND retired_at IS NULL",
                list(fields.values()) + [release_id, user_id],
            )
            return cur.rowcount > 0

    def get_release_tile(self, release_id: str, user_id: str) -> dict | None:
        """The owner's release as its list tile will show it once their working copies are published
        (`preview_images`, `showdown_sets`)."""
        if not self.connection:
            return None
        query = self._release_list_select(published_only=False, working_copies=True) + """
            WHERE r.id = %s AND r.created_by = %s AND r.retired_at IS NULL
            GROUP BY r.id
        """
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (release_id, user_id))
            row = cur.fetchone()
            return self._serialize_release_row(dict(row)) if row else None

    def record_release_view(self, release_id: str) -> None:
        self._record_view('internal.releases', 'id', release_id)

    def toggle_release_like(self, release_id: str, user_id: str) -> dict | None:
        """Like the release if user_id hasn't, else unlike it. {'liked', 'like_count'}, or None if it doesn't exist."""
        return self._toggle_like('internal.releases', 'id', 'internal.release_likes', 'release_id', release_id, user_id)

    def toggle_release_save(self, release_id: str, user_id: str) -> bool:
        """Save the release for user_id if they haven't, else unsave it. Returns whether it's now saved."""
        if not self.connection:
            raise RuntimeError("No database connection")
        with self.connection.cursor() as cur:
            cur.execute("DELETE FROM internal.release_saves WHERE release_id = %s AND user_id = %s", (release_id, user_id))
            if cur.rowcount > 0:
                return False
            cur.execute(
                "INSERT INTO internal.release_saves (release_id, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                (release_id, user_id),
            )
            return True

    def get_saved_releases(self, user_id: str) -> list[dict]:
        """Releases user_id saved that are still published and not private, most recently saved first.
        Link-only ones count (the user opened them from the link); tiles and editions come from published
        editions. A save on a release that went private is kept, and returns if it's shared again."""
        if not self.connection:
            return []
        query = self._release_list_select(published_only=True) + """
            JOIN internal.release_saves s ON s.release_id = r.id AND s.user_id = %s
            WHERE r.retired_at IS NULL AND r.visibility <> 'private' AND EXISTS (
                SELECT 1 FROM internal.release_editions pe
                WHERE pe.release_id = r.id AND pe.is_published = TRUE
            )
            GROUP BY r.id, s.created_at
            ORDER BY s.created_at DESC
        """
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (user_id,))
            rows = [self._visitor_release_row(dict(r)) for r in cur.fetchall()]
        self._add_viewer_engagement(rows, user_id)
        return [self._serialize_release_row(row) for row in rows]

    def get_release_versions(self, release_id: str) -> list[dict]:
        """Every published version of a release, newest first, with its note and change summary."""
        if not self.connection:
            return []
        rows = self.execute_query("""
            SELECT version, note, changes, published_at FROM internal.release_versions
             WHERE release_id = %s ORDER BY version DESC
        """, (release_id,))
        return [{**dict(row), 'published_at': row['published_at'].isoformat() if row.get('published_at') else None} for row in rows or []]

    def get_release_id_by_owner_slug(self, owner: str, slug: str) -> str | None:
        """The id behind a release link, `/r/<owner>/<slug>`. `owner` is the creator's username, a
        username they had before (`internal.username_history`), or their user id when they have no
        username. A current username wins over an old one someone else has since taken. Visibility is
        checked by `get_release`."""
        if not self.connection:
            return None
        rows = self.execute_query("""
            WITH owners AS (
                SELECT p.id::text AS user_id, 0 AS rank FROM public.profiles p WHERE p.username = %(owner)s
                UNION ALL SELECT %(owner)s, 1
                UNION ALL SELECT h.user_id, 2 FROM internal.username_history h WHERE h.username = %(owner)s
            )
            SELECT r.id::text AS id FROM internal.releases r JOIN owners o ON o.user_id = r.created_by
             WHERE r.slug = %(slug)s
             ORDER BY o.rank LIMIT 1
        """, {'owner': owner, 'slug': slug})
        return rows[0]['id'] if rows else None

    def get_release_id_by_legacy_slug(self, slug: str) -> str | None:
        """The id behind a link shared before slugs were per owner (`/r/<slug>`)."""
        if not self.connection:
            return None
        rows = self.execute_query("SELECT id::text AS id FROM internal.releases WHERE legacy_slug = %s", (slug,))
        return rows[0]['id'] if rows else None

    def get_public_release_tile(self, release_id: str) -> dict | None:
        """A published release as anyone sees its tile (published editions only), for link previews
        and its share image. None if it doesn't exist, nothing is published, or it's private."""
        if not self.connection:
            return None
        query = self._release_list_select(published_only=True) + """
            WHERE r.id::text = %s AND r.retired_at IS NULL AND r.visibility <> 'private'
              AND EXISTS (SELECT 1 FROM internal.release_editions pe WHERE pe.release_id = r.id AND pe.is_published)
            GROUP BY r.id
        """
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (release_id,))
            row = cur.fetchone()
            return self._serialize_release_row(self._visitor_release_row(dict(row))) if row else None

    def get_public_release_card(self, release_id: str, edition_slug: str, release_card_id: str) -> dict | None:
        """A live card in a published edition, by release card id (a card link,
        `/r/<slug>/<edition>/<id>`): its name, number, edition and rendered image path. Ids stay the
        same through renumbering and republishing, so a link keeps meaning the same card."""
        if not self.connection:
            return None
        rows = self.execute_query("""
            SELECT rc.id::text AS id, rc.card_snapshot->>'name' AS name, rc.card_number,
                   e.name AS edition_name, i.storage_path
              FROM internal.release_cards rc
              JOIN internal.release_editions e ON e.id = rc.edition_id
              JOIN internal.releases r ON r.id = e.release_id AND r.visibility <> 'private'
              LEFT JOIN internal.release_card_images i ON i.edition_id = rc.edition_id AND i.source_card_id = rc.source_card_id
             WHERE e.release_id::text = %s AND e.slug = %s AND e.is_published AND e.draft_of IS NULL
               AND rc.retired_at IS NULL
               AND rc.id::text = %s
        """, (release_id, edition_slug, release_card_id))
        return dict(rows[0]) if rows else None

    def set_release_share_image(self, release_id: str, share_image_path: str) -> str | None:
        """Point the release at a new share image. Returns the path it replaced, if any."""
        if not self.connection:
            return None
        with self.connection.cursor() as cur:
            cur.execute("""
                WITH previous AS (SELECT share_image_path FROM internal.releases WHERE id = %(id)s)
                UPDATE internal.releases SET share_image_path = %(path)s WHERE id = %(id)s
                RETURNING (SELECT share_image_path FROM previous)
            """, {'id': release_id, 'path': share_image_path})
            row = cur.fetchone()
            return row[0] if row else None

    def set_release_published(self, release_id: str, user_id: str, published: bool) -> bool:
        """Publish or unpublish every edition of a release owned by user_id, in one statement so a
        release is never left partly published. The first publish stamps `published_at` and version 1;
        unpublishing keeps both. Returns False if the release isn't the user's."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute("""
                WITH r AS (
                    UPDATE internal.releases
                       SET published_at      = CASE WHEN %(published)s THEN COALESCE(published_at, NOW()) ELSE published_at END,
                           published_version = CASE WHEN %(published)s THEN GREATEST(published_version, 1) ELSE published_version END,
                           updated_at        = NOW()
                     WHERE id = %(release_id)s AND created_by = %(user_id)s AND retired_at IS NULL
                 RETURNING id
                ), e AS (
                    UPDATE internal.release_editions e
                       SET is_published = %(published)s,
                           published_at = CASE WHEN %(published)s THEN COALESCE(e.published_at, NOW()) ELSE e.published_at END,
                           updated_at = NOW()
                      FROM r
                     WHERE e.release_id = r.id AND e.draft_of IS NULL AND e.retired_at IS NULL AND e.is_published IS DISTINCT FROM %(published)s
                 RETURNING e.id
                )
                SELECT (SELECT COUNT(*) FROM r) AS releases, (SELECT COUNT(*) FROM e) AS editions
            """, {'published': published, 'release_id': release_id, 'user_id': user_id})
            return cur.fetchone()[0] > 0

    # ---------------------------------------
    # Release drafts (see `ReleaseDraft`)
    # ---------------------------------------

    # Natural order for text numbers ("2" before "10"); NULLs last
    _RELEASE_CARD_NUMBER_ORDER = "length(card_number), card_number"
    _RELEASE_CARD_COPY_COLUMNS = "source_card_id, source_card_type, card_snapshot, card_number, tags, preview_rank, card_overrides"
    _RELEASE_IMAGE_COPY_COLUMNS = "source_card_id, render_hash, storage_path, thumbnail_path, rendered_at, failed_hash, error"

    @staticmethod
    def _lock_owned_release(cur, release_id: str, user_id: str) -> Optional[int]:
        """Locks the release row for the transaction (so two publishes or a publish and a discard
        can't interleave). Returns its published version, or None if it isn't the user's."""
        cur.execute("SELECT published_version FROM internal.releases WHERE id = %s AND created_by = %s AND retired_at IS NULL FOR UPDATE", (release_id, user_id))
        row = cur.fetchone()
        return row[0] if row else None

    def start_release_draft(self, release_id: str, user_id: str) -> bool:
        """Give every edition that has ever been published a private working copy (cards and image
        rows copied, sharing the same files) for the owner to edit. Editions that already have one
        are left alone. Returns False if the release isn't the user's."""
        with self.transaction() as cur:
            if self._lock_owned_release(cur, release_id, user_id) is None:
                return False
            cur.execute("""
                SELECT e.id, e.name, e.attributes, e.slug FROM internal.release_editions e
                 WHERE e.release_id = %s AND e.draft_of IS NULL AND e.published_at IS NOT NULL AND e.retired_at IS NULL
                   AND NOT EXISTS (SELECT 1 FROM internal.release_editions d WHERE d.draft_of = e.id)
            """, (release_id,))
            # A working copy shares its edition's slug (slugs are only unique among real editions)
            for edition_id, name, attributes, slug in cur.fetchall():
                # created_at = updated_at (one transaction, one NOW()) until the owner saves a change
                cur.execute("""
                    INSERT INTO internal.release_editions (release_id, name, attributes, slug, draft_of)
                    VALUES (%s, %s, %s, %s, %s) RETURNING id
                """, (release_id, name, extras.Json(attributes or {}), slug, edition_id))
                draft_id = cur.fetchone()[0]
                cur.execute(f"""
                    INSERT INTO internal.release_cards (edition_id, {self._RELEASE_CARD_COPY_COLUMNS})
                    SELECT %s, {self._RELEASE_CARD_COPY_COLUMNS} FROM internal.release_cards
                     WHERE edition_id = %s AND retired_at IS NULL
                """, (draft_id, edition_id))
                cur.execute(f"""
                    INSERT INTO internal.release_card_images (edition_id, {self._RELEASE_IMAGE_COPY_COLUMNS})
                    SELECT %s, {self._RELEASE_IMAGE_COPY_COLUMNS} FROM internal.release_card_images
                     WHERE edition_id = %s
                """, (draft_id, edition_id))
        return True

    def discard_release_draft(self, release_id: str, user_id: str) -> Optional[list[str]]:
        """Delete the owner's unpublished work on an already-published release: every working copy
        and every edition that was never published. Returns the image paths nothing points to any
        more (to delete from storage), or None if the release isn't the user's."""
        with self.transaction() as cur:
            version = self._lock_owned_release(cur, release_id, user_id)
            if version is None:
                return None
            # Before the first publish every edition is unpublished work, and none of it is a draft
            if version == 0:
                return []
            cur.execute("UPDATE internal.release_editions SET pending_removal = FALSE WHERE release_id = %s AND pending_removal", (release_id,))
            return self._delete_editions(cur, release_id, """
                draft_of IS NOT NULL OR (published_at IS NULL AND retired_at IS NULL)
            """)

    def _delete_editions(self, cur, release_id: str, condition: str) -> list[str]:
        """Delete the release's editions matching `condition` (trusted SQL, never user input) with
        their cards and image rows. Returns the image paths nothing else points to any more."""
        cur.execute(f"""
            SELECT i.storage_path, i.thumbnail_path FROM internal.release_card_images i
             WHERE i.edition_id IN (SELECT e.id FROM internal.release_editions e WHERE e.release_id = %s AND ({condition}))
        """, (release_id,))
        paths = [path for row in cur.fetchall() for path in row if path]
        cur.execute(f"DELETE FROM internal.release_editions WHERE release_id = %s AND ({condition})", (release_id,))
        return self._unshared_release_image_paths(cur, list(dict.fromkeys(paths)))

    @staticmethod
    def _retire_editions(cur, edition_ids: list) -> None:
        """Retire editions whose cards may be on teams: hidden everywhere (unpublished, out of the
        release, search and drafts), but their release_cards rows stay so rosters still resolve."""
        if not edition_ids:
            return
        cur.execute("""
            UPDATE internal.release_cards SET retired_at = NOW(), updated_at = NOW()
             WHERE edition_id = ANY(%s::uuid[]) AND retired_at IS NULL
        """, ([str(edition_id) for edition_id in edition_ids],))
        cur.execute("""
            UPDATE internal.release_editions
               SET retired_at = NOW(), is_published = FALSE, pending_removal = FALSE, updated_at = NOW()
             WHERE id = ANY(%s::uuid[])
        """, ([str(edition_id) for edition_id in edition_ids],))

    @staticmethod
    def _editions_on_teams(cur, edition_ids: list) -> bool:
        """Whether any saved team holds a card from these editions."""
        if not edition_ids:
            return False
        cur.execute("""
            SELECT EXISTS (
                SELECT 1 FROM internal.release_cards rc
                  JOIN internal.user_team_roster utr ON utr.card_source = 'RELEASE' AND utr.card_id = rc.id::text
                 WHERE rc.edition_id = ANY(%s::uuid[])
            )
        """, ([str(edition_id) for edition_id in edition_ids],))
        return cur.fetchone()[0]

    def publish_release(self, release_id: str, user_id: str, bump_version: bool, note: Optional[str] = None, changes: Optional[list] = None,
                        is_official: bool = False) -> Optional[list[str]]:
        """Publish the release in one transaction: fold each working copy into its edition (name,
        settings, cards with removed ones retired, image rows), publish every edition, and when
        `bump_version`, record a new version with the owner's note and `changes`. `is_official` marks
        it official (never unmarks it). Returns image paths nothing points to any more, or None if the
        release isn't the user's."""
        with self.transaction() as cur:
            version = self._lock_owned_release(cur, release_id, user_id)
            if version is None:
                return None
            # Editions the owner deleted: their working copies go, and the live editions retire (they
            # were published, so their cards may be on teams)
            replaced_paths: list[str] = self._delete_editions(cur, release_id, """
                draft_of IN (SELECT id FROM internal.release_editions WHERE pending_removal)
            """)
            cur.execute("SELECT id FROM internal.release_editions WHERE release_id = %s AND pending_removal", (release_id,))
            self._retire_editions(cur, [row[0] for row in cur.fetchall()])
            cur.execute("""
                SELECT id, draft_of, name, attributes FROM internal.release_editions
                 WHERE release_id = %s AND draft_of IS NOT NULL
            """, (release_id,))
            for draft_id, edition_id, name, attributes in cur.fetchall():
                cur.execute("""
                    UPDATE internal.release_editions SET name = %s, attributes = %s, updated_at = NOW() WHERE id = %s
                """, (name, extras.Json(attributes or {}), edition_id))
                with self.connection.cursor(cursor_factory=RealDictCursor) as dict_cur:
                    dict_cur.execute(f"""
                        SELECT {self._RELEASE_CARD_COPY_COLUMNS} FROM internal.release_cards
                         WHERE edition_id = %s AND retired_at IS NULL ORDER BY {self._RELEASE_CARD_NUMBER_ORDER}
                    """, (draft_id,))
                    cards = [dict(row) for row in dict_cur.fetchall()]
                self._upsert_release_cards(cur, edition_id, cards, retire_removed=True)
                # The working copy's image rows replace the edition's; files only the old rows used become orphans
                cur.execute("SELECT storage_path, thumbnail_path FROM internal.release_card_images WHERE edition_id = %s", (edition_id,))
                replaced_paths.extend(path for row in cur.fetchall() for path in row if path)
                cur.execute("DELETE FROM internal.release_card_images WHERE edition_id = %s", (edition_id,))
                cur.execute(f"""
                    INSERT INTO internal.release_card_images (edition_id, {self._RELEASE_IMAGE_COPY_COLUMNS}, updated_at)
                    SELECT %s, {self._RELEASE_IMAGE_COPY_COLUMNS}, NOW() FROM internal.release_card_images
                     WHERE edition_id = %s
                """, (edition_id, draft_id))
                cur.execute("DELETE FROM internal.release_editions WHERE id = %s", (draft_id,))
            cur.execute("""
                UPDATE internal.release_editions
                   SET is_published = TRUE, published_at = COALESCE(published_at, NOW()), updated_at = NOW()
                 WHERE release_id = %s AND draft_of IS NULL AND retired_at IS NULL AND NOT is_published
            """, (release_id,))
            next_version = version + 1 if bump_version or version == 0 else version
            cur.execute("""
                UPDATE internal.releases
                   SET published_version = %s, published_at = COALESCE(published_at, NOW()), updated_at = NOW(),
                       is_official = is_official OR %s
                 WHERE id = %s
            """, (next_version, is_official, release_id))
            if next_version != version:
                cur.execute("""
                    INSERT INTO internal.release_versions (release_id, version, note, changes, published_by)
                    VALUES (%s, %s, %s, %s, %s)
                """, (release_id, next_version, (note or '').strip() or None, extras.Json(changes or []), user_id))
            return self._unshared_release_image_paths(cur, list(dict.fromkeys(replaced_paths)))

    def count_teams_holding_release_cards(self, release_card_ids: list[str]) -> tuple[dict[str, int], int]:
        """How many saved teams hold each release card, and how many distinct teams hold any of them."""
        if not self.connection or not release_card_ids:
            return {}, 0
        with self.connection.cursor() as cur:
            cur.execute("""
                SELECT card_id, COUNT(DISTINCT team_id) FROM internal.user_team_roster
                 WHERE card_source = 'RELEASE' AND card_id = ANY(%s)
                 GROUP BY card_id
            """, (release_card_ids,))
            per_card = {card_id: count for card_id, count in cur.fetchall()}
            cur.execute("""
                SELECT COUNT(DISTINCT team_id) FROM internal.user_team_roster
                 WHERE card_source = 'RELEASE' AND card_id = ANY(%s)
            """, (release_card_ids,))
            return per_card, cur.fetchone()[0]

    def delete_release(self, release_id: str, user_id: str) -> Optional[tuple[bool, list[str]]]:
        """Delete a release owned by user_id. One that was never published and has no cards on any
        team is deleted outright; otherwise it retires: hidden from every list, link and search, with
        its working copies deleted and its cards kept as retired so team rosters still resolve.
        Returns (retired, image paths nothing points to any more), or None if it isn't the user's."""
        with self.transaction() as cur:
            version = self._lock_owned_release(cur, release_id, user_id)
            if version is None:
                return None
            cur.execute("SELECT id FROM internal.release_editions WHERE release_id = %s AND draft_of IS NULL AND retired_at IS NULL", (release_id,))
            edition_ids = [row[0] for row in cur.fetchall()]
            if version == 0 and not self._editions_on_teams(cur, edition_ids):
                cur.execute("DELETE FROM internal.releases WHERE id = %s", (release_id,))
                return False, []
            orphaned_paths = self._delete_editions(cur, release_id, "draft_of IS NOT NULL")
            self._retire_editions(cur, edition_ids)
            # The slug stays taken, so its old short link never opens someone else's new release
            cur.execute("UPDATE internal.releases SET retired_at = NOW(), updated_at = NOW() WHERE id = %s", (release_id,))
            cur.execute("DELETE FROM internal.release_saves WHERE release_id = %s", (release_id,))
            return True, orphaned_paths

    def get_edition(self, edition_id: str, user_id: str | None = None) -> dict | None:
        """Return a single edition with its full card list. Enforces ownership unless published (and not private)."""
        if not self.connection:
            return None
        edition_query = """
            SELECT e.id, e.release_id, e.name, e.attributes, e.slug, e.is_published, e.draft_of, e.published_at,
                   e.cards_version, e.created_at, e.updated_at,
                   -- Any stored render (current or stale), so browsing can open on the Images tab
                   EXISTS (
                       SELECT 1 FROM internal.release_card_images i
                       WHERE i.edition_id = e.id AND i.storage_path IS NOT NULL
                   ) AS has_images
            FROM internal.release_editions e
            JOIN internal.releases r ON r.id = e.release_id
            WHERE e.id = %s AND e.retired_at IS NULL AND r.retired_at IS NULL
              AND ((e.is_published = TRUE AND r.visibility <> 'private') OR r.created_by = %s)
        """
        # Cards are fetched as rows, not json_agg'd: aggregating with ORDER BY sorts every wide
        # card_snapshot and spills to temp files, so rows come back in natural card_number order
        cards_query = """
            SELECT id, card_number, source_card_id, source_card_type, card_snapshot, tags, preview_rank, card_overrides
            FROM internal.release_cards
            WHERE edition_id = %s AND retired_at IS NULL
            ORDER BY length(card_number), card_number
        """
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(edition_query, (edition_id, user_id))
            row = cur.fetchone()
            if not row:
                print(f"Edition {edition_id} not found or access denied for user {user_id}.")
                return None
            cur.execute(cards_query, (edition_id,))
            row = dict(row)
            row['cards'] = [{**card, 'id': str(card['id'])} for card in cur.fetchall()]
            return self._serialize_edition_row(row)

    def get_other_edition_players(self, release_id: str, edition_id: str, user_id: str) -> Dict[str, List[str]]:
        """Players carded in the owner's other editions of a release, keyed by bref_id (w/ type override)
        with the team ids they appear under. Used to build expansion editions around the base set."""
        if not self.connection:
            return {}
        query = """
            SELECT rc.card_snapshot->>'bref_id' AS bref_id,
                   rc.card_snapshot->>'player_type_override' AS player_type_override,
                   rc.card_snapshot->>'team_id' AS team_id
            FROM internal.release_cards rc
            JOIN internal.release_editions e ON e.id = rc.edition_id
            JOIN internal.releases r ON r.id = e.release_id
            WHERE e.release_id = %(release_id)s AND r.created_by = %(user_id)s
              AND rc.retired_at IS NULL
              -- Each other edition as the owner is building it: its working copy if it has one
              AND NOT EXISTS (SELECT 1 FROM internal.release_editions d WHERE d.draft_of = e.id)
              -- Neither this edition nor the published edition it's a working copy of
              AND e.id <> %(edition_id)s
              AND e.id IS DISTINCT FROM (SELECT draft_of FROM internal.release_editions WHERE id = %(edition_id)s)
              AND e.draft_of IS DISTINCT FROM %(edition_id)s
        """
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, {'release_id': release_id, 'edition_id': edition_id, 'user_id': user_id})
            rows = cur.fetchall()
        players: Dict[str, List[str]] = {}
        for row in rows:
            if not row['bref_id']:
                continue
            key = f"{row['bref_id']}-{row['player_type_override']}" if row['player_type_override'] else row['bref_id']
            players.setdefault(key, [])
            if row['team_id'] and row['team_id'] not in players[key]:
                players[key].append(row['team_id'])
        return players

    def create_edition(self, release_id: str, user_id: str, payload: dict) -> str | None:
        """Insert a new edition (with initial cards) under a release owned by user_id.
        Returns the generated edition id, or None if the release isn't owned by user_id."""
        if not self.connection:
            raise RuntimeError("No database connection")
        cards = payload.get('cards', [])
        fields = self._edition_payload_fields(payload)
        # One transaction, so a bad card list doesn't leave an empty edition behind
        with self.transaction() as cur:
            # Locking the release also keeps two new editions from picking the same slug
            if self._lock_owned_release(cur, release_id, user_id) is None:
                return None
            slug = self._generate_edition_slug(cur, release_id, payload.get('name', ''))
            cols = ', '.join(['release_id', 'slug'] + list(fields.keys()))
            placeholders = ', '.join(['%s'] * (2 + len(fields)))
            values = [release_id, slug] + [
                PostgresDB._serialize_edition_field(k, v) for k, v in fields.items()
            ]
            cur.execute(
                f"INSERT INTO internal.release_editions ({cols}) VALUES ({placeholders}) RETURNING id",
                values,
            )
            edition_id = str(cur.fetchone()[0])
            self._upsert_release_cards(cur, edition_id, cards)
        return edition_id

    def update_edition(self, edition_id: str, user_id: str, payload: dict, expected_cards_version: Optional[int] = None) -> bool:
        """Update an edition's metadata and/or replace its card list. Only the parent
        release's owner may update. Returns True if updated. A card list save with
        `expected_cards_version` raises `StaleEditionError` if the cards have moved on since."""
        if not self.connection:
            return False
        cards = payload.get('cards')
        fields = self._edition_payload_fields(payload)
        if not fields and cards is None:
            return False
        # Reads the archive, so it runs before the transaction opens
        if cards is not None:
            self._embed_variable_speed_card_data(cards)
        # One transaction: `_upsert_release_cards` clears every card number before rewriting them, so
        # a failed save must not leave that (or a half-applied card list) committed
        with self.transaction() as cur:
            cur.execute("""
                SELECT e.release_id::text, e.published_at IS NULL AND e.draft_of IS NULL FROM internal.release_editions e
                JOIN internal.releases r ON r.id = e.release_id
                WHERE e.id = %s AND r.created_by = %s AND r.retired_at IS NULL AND e.retired_at IS NULL
            """, (edition_id, user_id))
            row = cur.fetchone()
            if not row:
                return False
            release_id, slug_follows_name = row
            if slug_follows_name and isinstance(fields.get('name'), str):
                # Until the edition is first published nothing links to it, so its slug follows its name.
                # After that it's locked (a working copy's rename never reaches the live slug).
                self._lock_owned_release(cur, release_id, user_id)
                cur.execute("UPDATE internal.release_editions SET slug = %s WHERE id = %s",
                            (self._generate_edition_slug(cur, release_id, fields['name'], edition_id), edition_id))
            if fields:
                # JSONB fields merge top-level keys so saving one setting (e.g. numbering) doesn't clobber another (e.g. algorithm)
                set_clause = ', '.join([
                    f"{k} = COALESCE({k}, '{{}}'::jsonb) || %s" if k in PostgresDB._EDITION_JSONB_FIELDS else f"{k} = %s"
                    for k in fields.keys()
                ])
                values = [PostgresDB._serialize_edition_field(k, v) for k, v in fields.items()]
                cur.execute(
                    f"UPDATE internal.release_editions SET {set_clause}, updated_at = NOW() WHERE id = %s",
                    values + [edition_id],
                )
            if cards is not None:
                self._bump_cards_version(cur, edition_id, expected_cards_version)
                self._upsert_release_cards(cur, edition_id, cards)
                # A working copy's updated_at past its created_at is what marks it as changed
                cur.execute("UPDATE internal.release_editions SET updated_at = NOW() WHERE id = %s", (edition_id,))
        return True

    def get_owned_edition_card_numbers(self, release_id: str, edition_id: str, user_id: str) -> Optional[tuple[bool, dict[str, Optional[str]]]]:
        """For a card patch, without loading card snapshots: whether the edition is live (published,
        not a working copy, so it only changes by publishing) and its card numbers by source card id.
        None if user_id doesn't own it."""
        if not self.connection:
            return None
        with self.connection.cursor() as cur:
            cur.execute("""
                SELECT e.published_at IS NOT NULL AND e.draft_of IS NULL FROM internal.release_editions e
                  JOIN internal.releases r ON r.id = e.release_id
                 WHERE e.id = %s AND e.release_id = %s AND r.created_by = %s AND r.retired_at IS NULL AND e.retired_at IS NULL
            """, (edition_id, release_id, user_id))
            row = cur.fetchone()
            if row is None:
                return None
            cur.execute("""
                SELECT source_card_id, card_number FROM internal.release_cards
                 WHERE edition_id = %s AND retired_at IS NULL AND source_card_id IS NOT NULL
            """, (edition_id,))
            return row[0], {source_id: number for source_id, number in cur.fetchall()}

    def patch_release_cards(self, edition_id: str, patches: list[tuple[str, dict]], expected_cards_version: Optional[int] = None) -> int:
        """Apply card patches (source card id, {field: value}) to an edition's live cards in one
        transaction. Numbers go in one batch, cleared first so a renumber can swap them; a cover
        pick takes its slot from whichever card held it. Callers check ownership and numbers first
        (see `get_owned_edition_card_numbers`). Returns the new `cards_version`; raises
        `StaleEditionError` if `expected_cards_version` is out of date."""
        numbered = [(source_id, changes['card_number']) for source_id, changes in patches if 'card_number' in changes]
        with self.transaction() as cur:
            cards_version = self._bump_cards_version(cur, edition_id, expected_cards_version)
            if numbered:
                cur.execute("""
                    UPDATE internal.release_cards SET card_number = NULL
                     WHERE edition_id = %s AND source_card_id = ANY(%s) AND retired_at IS NULL
                """, (edition_id, [source_id for source_id, _ in numbered]))
                execute_values(cur, """
                    UPDATE internal.release_cards rc SET card_number = v.card_number, updated_at = NOW()
                      FROM (VALUES %s) AS v(edition_id, source_card_id, card_number)
                     WHERE rc.edition_id = v.edition_id AND rc.source_card_id = v.source_card_id AND rc.retired_at IS NULL
                """, [(edition_id, source_id, number) for source_id, number in numbered], template="(%s::uuid, %s, %s)")
            for source_id, changes in patches:
                columns: dict = {}
                if 'tags' in changes:
                    columns['tags'] = self._normalize_tags(changes['tags'])
                if 'card_overrides' in changes:
                    columns['card_overrides'] = self._normalize_release_card_overrides(changes['card_overrides'])
                if 'preview_rank' in changes:
                    columns['preview_rank'] = changes['preview_rank']
                    if changes['preview_rank'] is not None:
                        cur.execute("""
                            UPDATE internal.release_cards SET preview_rank = NULL
                             WHERE edition_id = %s AND preview_rank = %s AND source_card_id <> %s
                        """, (edition_id, changes['preview_rank'], source_id))
                if not columns:
                    continue
                set_clause = ', '.join(f"{column} = %s" for column in columns)
                cur.execute(
                    f"UPDATE internal.release_cards SET {set_clause}, updated_at = NOW() WHERE edition_id = %s AND source_card_id = %s AND retired_at IS NULL",
                    list(columns.values()) + [edition_id, source_id],
                )
            # A working copy's updated_at past its created_at is what marks it as changed
            cur.execute("UPDATE internal.release_editions SET updated_at = NOW() WHERE id = %s", (edition_id,))
        return cards_version

    @staticmethod
    def _bump_cards_version(cur, edition_id: str, expected: Optional[int]) -> int:
        """Lock the edition row for this card save and step its `cards_version`, after checking the
        save was based on the current one (`expected`; None skips the check). Returns the new version."""
        cur.execute("SELECT cards_version FROM internal.release_editions WHERE id = %s FOR UPDATE", (edition_id,))
        row = cur.fetchone()
        if expected is not None and row is not None and row[0] != expected:
            raise StaleEditionError(f"Edition {edition_id} cards are at version {row[0]}, not {expected}")
        cur.execute("UPDATE internal.release_editions SET cards_version = cards_version + 1 WHERE id = %s RETURNING cards_version", (edition_id,))
        return cur.fetchone()[0]

    def _embed_variable_speed_card_data(self, cards: list) -> None:
        """Embed the variable speed card JSON in release card snapshots taken from variable speed
        search rows (`card_row_as_variable_speed`). card_bot rows don't carry `card_data`, so anything
        that later loads the card by its `card_id` (renders, rosters, card detail) would otherwise get
        the standard speed card. Snapshots that already embed `card_data` are left alone."""
        snapshots = [
            card['card_snapshot'] for card in cards
            if isinstance(card.get('card_snapshot'), dict)
                and card['card_snapshot'].get('is_variable_speed_00_01')
                and card['card_snapshot'].get('card_id')
                and not card['card_snapshot'].get('card_data')
        ]
        if not snapshots:
            return
        archived_cards = self.fetch_cards_by_ids([snapshot['card_id'] for snapshot in snapshots])
        for snapshot in snapshots:
            card = archived_cards.get(snapshot['card_id'])
            if card is None:
                continue
            card.apply_variable_speed_00_01(True)
            snapshot['card_data'] = card.as_json()

    def _owned_live_edition(self, cur, edition_id: str, user_id: str) -> Optional[tuple[str, str, bool]]:
        """The real edition behind `edition_id` (itself, or the edition a working copy edits) if
        user_id owns it, with its release locked: (edition id, release id, ever published)."""
        cur.execute("""
            SELECT COALESCE(e.draft_of, e.id)::text, e.release_id::text FROM internal.release_editions e
              JOIN internal.releases r ON r.id = e.release_id
             WHERE e.id = %s AND r.created_by = %s AND e.retired_at IS NULL
        """, (edition_id, user_id))
        row = cur.fetchone()
        if row is None or self._lock_owned_release(cur, row[1], user_id) is None:
            return None
        cur.execute("SELECT published_at IS NOT NULL FROM internal.release_editions WHERE id = %s", (row[0],))
        return row[0], row[1], cur.fetchone()[0]

    def remove_edition(self, edition_id: str, user_id: str) -> Optional[tuple[str, str]]:
        """Delete an edition (or the edition a working copy edits) owned by user_id. A published
        edition is staged: marked `pending_removal`, it stays live until the next publish retires it
        (or a discard keeps it). A never-published one is deleted outright, unless some of its cards
        are on teams, which retires it. Returns (release id, 'staged' | 'retired' | 'deleted'), or None."""
        with self.transaction() as cur:
            owned = self._owned_live_edition(cur, edition_id, user_id)
            if owned is None:
                return None
            live_id, release_id, was_published = owned
            if was_published:
                cur.execute("UPDATE internal.release_editions SET pending_removal = TRUE WHERE id = %s", (live_id,))
                return release_id, 'staged'
            if self._editions_on_teams(cur, [live_id]):
                self._retire_editions(cur, [live_id])
                return release_id, 'retired'
            cur.execute("DELETE FROM internal.release_editions WHERE id = %s", (live_id,))
            return release_id, 'deleted'

    def restore_edition(self, edition_id: str, user_id: str) -> bool:
        """Undo `remove_edition`'s staged removal of a published edition. False if it isn't the user's."""
        with self.transaction() as cur:
            owned = self._owned_live_edition(cur, edition_id, user_id)
            if owned is None:
                return False
            cur.execute("UPDATE internal.release_editions SET pending_removal = FALSE WHERE id = %s", (owned[0],))
            return True

    # -----------------------------------------------------------------------
    # RELEASE CARD IMAGES
    # -----------------------------------------------------------------------

    # The image row reads below raise on error rather than going through `execute_query` (which
    # returns []): storage cleanup treats any file missing from these rows as an orphan to delete.

    def get_release_card_images(self, edition_id: str) -> list[dict]:
        """Every image row for an edition (see `build_releases_table`)."""
        if not self.connection:
            raise RuntimeError("No database connection")
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT source_card_id, render_hash, storage_path, thumbnail_path, rendered_at, failed_hash, error
                  FROM internal.release_card_images
                 WHERE edition_id = %s
            """, (edition_id,))
            return [
                {**dict(row), 'rendered_at': row['rendered_at'].isoformat() if row.get('rendered_at') else None}
                for row in cur.fetchall()
            ]

    def get_release_card_image_path(self, release_card_id: str) -> str | None:
        """Where one release card's rendered image is stored, if it has one."""
        rows = self.execute_query(
            """
            SELECT i.storage_path
              FROM internal.release_cards rc
              JOIN internal.release_card_images i ON i.edition_id = rc.edition_id AND i.source_card_id = rc.source_card_id
             WHERE rc.id = %s::uuid
            """,
            (release_card_id,),
        )
        return rows[0]['storage_path'] if rows else None

    def get_all_release_card_image_paths(self) -> list[dict]:
        """Storage paths of every release image row (and every release's share image), for the storage janitor."""
        if not self.connection:
            raise RuntimeError("No database connection")
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT storage_path, thumbnail_path FROM internal.release_card_images WHERE storage_path IS NOT NULL
                UNION ALL
                SELECT share_image_path, NULL FROM internal.releases WHERE share_image_path IS NOT NULL
            """)
            return [dict(row) for row in cur.fetchall()]

    def save_release_card_image(self, edition_id: str, source_card_id: str, render_hash: str, storage_path: str, thumbnail_path: str) -> list[str] | None:
        """Record a freshly rendered image. Returns the paths of the image it replaced (to delete),
        or None if the card is no longer in the edition, in which case nothing is written."""
        if not self.connection:
            return None
        with self.connection.cursor() as cur:
            # The CTE reads the row as it was before the upsert
            cur.execute("""
                WITH previous AS (
                    SELECT storage_path, thumbnail_path FROM internal.release_card_images
                     WHERE edition_id = %(edition_id)s AND source_card_id = %(source_card_id)s
                )
                INSERT INTO internal.release_card_images
                    (edition_id, source_card_id, render_hash, storage_path, thumbnail_path, rendered_at, failed_hash, error, updated_at)
                SELECT %(edition_id)s, %(source_card_id)s, %(render_hash)s, %(storage_path)s, %(thumbnail_path)s, NOW(), NULL, NULL, NOW()
                 WHERE EXISTS (
                     SELECT 1 FROM internal.release_cards
                      WHERE edition_id = %(edition_id)s AND source_card_id = %(source_card_id)s AND retired_at IS NULL
                 )
                ON CONFLICT (edition_id, source_card_id) DO UPDATE SET
                    render_hash = EXCLUDED.render_hash, storage_path = EXCLUDED.storage_path,
                    thumbnail_path = EXCLUDED.thumbnail_path, rendered_at = NOW(),
                    failed_hash = NULL, error = NULL, updated_at = NOW()
                RETURNING (SELECT storage_path FROM previous), (SELECT thumbnail_path FROM previous)
            """, {
                'edition_id': edition_id, 'source_card_id': source_card_id, 'render_hash': render_hash,
                'storage_path': storage_path, 'thumbnail_path': thumbnail_path,
            })
            row = cur.fetchone()
            return self._unshared_release_image_paths(cur, [path for path in row if path]) if row else None

    @staticmethod
    def _unshared_release_image_paths(cur, paths: list[str]) -> list[str]:
        """The paths no image row points to any more. A working copy starts out sharing its edition's
        files, so a path one row dropped may still be another's live image."""
        if not paths:
            return []
        cur.execute("""
            SELECT p FROM unnest(%s::text[]) AS p
             WHERE NOT EXISTS (
                 SELECT 1 FROM internal.release_card_images i WHERE i.storage_path = p OR i.thumbnail_path = p
             )
        """, (paths,))
        return [row[0] for row in cur.fetchall()]

    def record_release_card_image_failure(self, edition_id: str, source_card_id: str, failed_hash: str, error: str) -> None:
        """Mark a card's current inputs as failed, keeping any earlier image it still has."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("""
                INSERT INTO internal.release_card_images (edition_id, source_card_id, failed_hash, error, updated_at)
                SELECT %(edition_id)s, %(source_card_id)s, %(failed_hash)s, %(error)s, NOW()
                 WHERE EXISTS (
                     SELECT 1 FROM internal.release_cards
                      WHERE edition_id = %(edition_id)s AND source_card_id = %(source_card_id)s AND retired_at IS NULL
                 )
                ON CONFLICT (edition_id, source_card_id) DO UPDATE SET
                    failed_hash = EXCLUDED.failed_hash, error = EXCLUDED.error, updated_at = NOW()
            """, {'edition_id': edition_id, 'source_card_id': source_card_id, 'failed_hash': failed_hash, 'error': error})

    def delete_release_card_images_not_in_edition(self, edition_id: str) -> list[str]:
        """Drop image rows for cards removed from the edition. Returns their storage paths to delete."""
        if not self.connection:
            return []
        with self.connection.cursor() as cur:
            cur.execute("""
                DELETE FROM internal.release_card_images i
                 WHERE i.edition_id = %s
                   AND NOT EXISTS (
                       SELECT 1 FROM internal.release_cards rc
                        WHERE rc.edition_id = i.edition_id AND rc.source_card_id = i.source_card_id
                          AND rc.retired_at IS NULL
                   )
                RETURNING i.storage_path, i.thumbnail_path
            """, (edition_id,))
            return self._unshared_release_image_paths(cur, [path for row in cur.fetchall() for path in row if path])

    # -----------------------------------------------------------------------
    # RELEASE IMAGE JOBS
    # -----------------------------------------------------------------------

    # A job writes progress after every card (a few seconds each), so this long without a write
    # means its thread died (e.g. a dyno restart)
    _RELEASE_IMAGE_JOB_STALE_INTERVAL = '10 minutes'

    _RELEASE_IMAGE_JOB_COLUMNS = "id, edition_id, status, total, completed, failed, error, created_at, updated_at, finished_at"

    @staticmethod
    def _serialize_release_image_job(row: dict) -> dict:
        row = dict(row)
        row['id'] = str(row['id'])
        row['edition_id'] = str(row['edition_id'])
        for key in ('created_at', 'updated_at', 'finished_at'):
            if row.get(key):
                row[key] = row[key].isoformat()
        return row

    # A job counts toward its dyno's render cap only while it's writing progress (it does after every
    # card). Dyno names are reused across restarts, so a job killed by one stops holding a slot
    # within this window instead of waiting for the reaper.
    _RELEASE_IMAGE_JOB_ACTIVE_INTERVAL = '2 minutes'

    def create_release_image_job(self, edition_id: str, user_id: str, dyno: str | None = None,
                                 max_active_on_dyno: int | None = None) -> tuple[str | None, str | None]:
        """Queue a render job on `dyno`. Returns (job id, None), or (None, why): 'edition_busy' if the
        edition already has a job in flight, 'dyno_busy' if `dyno` is already running
        `max_active_on_dyno` jobs. Rendering holds about one card's images in memory per job, and
        the dyno's workers share its memory, so the cap is per dyno rather than per process."""
        if not self.connection:
            raise RuntimeError("No database connection")
        self.reap_stale_release_image_jobs()
        with self.transaction() as cur:
            # Transaction-scoped, so it's safe with the pooler: two workers on one dyno can't both
            # see a free slot and start past the cap
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"release_image_jobs:{dyno or 'local'}",))
            if max_active_on_dyno is not None:
                cur.execute(f"""
                    SELECT COUNT(*) FROM internal.release_image_jobs
                     WHERE status IN ('queued', 'running') AND dyno IS NOT DISTINCT FROM %s
                       AND updated_at > NOW() - INTERVAL '{self._RELEASE_IMAGE_JOB_ACTIVE_INTERVAL}'
                """, (dyno,))
                if cur.fetchone()[0] >= max_active_on_dyno:
                    return None, 'dyno_busy'
            cur.execute("""
                INSERT INTO internal.release_image_jobs (edition_id, user_id, dyno)
                VALUES (%s, %s, %s)
                ON CONFLICT (edition_id) WHERE status IN ('queued', 'running') DO NOTHING
                RETURNING id
            """, (edition_id, user_id, dyno))
            row = cur.fetchone()
            return (str(row[0]), None) if row else (None, 'edition_busy')

    def get_latest_release_image_job(self, edition_id: str) -> dict | None:
        if not self.connection:
            return None
        self.reap_stale_release_image_jobs()
        rows = self.execute_query(f"""
            SELECT {self._RELEASE_IMAGE_JOB_COLUMNS}
              FROM internal.release_image_jobs
             WHERE edition_id = %s
             ORDER BY created_at DESC
             LIMIT 1
        """, (edition_id,))
        return self._serialize_release_image_job(rows[0]) if rows else None

    def get_active_release_image_jobs(self) -> list[dict]:
        """In-flight jobs with their release id (for the storage janitor). Raises on error, like the
        image row reads above."""
        if not self.connection:
            raise RuntimeError("No database connection")
        self.reap_stale_release_image_jobs()
        with self.connection.cursor() as cur:
            cur.execute("""
                SELECT j.edition_id, e.release_id
                  FROM internal.release_image_jobs j
                  JOIN internal.release_editions e ON e.id = j.edition_id
                 WHERE j.status IN ('queued', 'running')
            """)
            return [{'edition_id': str(edition_id), 'release_id': str(release_id)} for edition_id, release_id in cur.fetchall()]

    def update_release_image_job_progress(self, job_id: str, completed: int, failed: int, total: int | None = None) -> bool:
        """Mark the job running and record progress. Returns False once it has left the
        queued/running state (cancelled or reaped), telling the worker to stop."""
        if not self.connection:
            return True
        with self.connection.cursor() as cur:
            cur.execute("""
                UPDATE internal.release_image_jobs
                   SET status = 'running', completed = %s, failed = %s, total = COALESCE(%s, total), updated_at = NOW()
                 WHERE id = %s AND status IN ('queued', 'running')
            """, (completed, failed, total, job_id))
            return cur.rowcount > 0

    def finish_release_image_job(self, job_id: str, error: str | None = None) -> None:
        """Terminal update. Leaves a job already cancelled or reaped as it is."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("""
                UPDATE internal.release_image_jobs
                   SET status = %s, error = %s, updated_at = NOW(), finished_at = NOW()
                 WHERE id = %s AND status IN ('queued', 'running')
            """, ('failed' if error else 'succeeded', error, job_id))

    def cancel_release_image_job(self, edition_id: str) -> bool:
        """Cancel the edition's in-flight job. The worker stops at its next progress write.
        Ownership is checked by the caller."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute("""
                UPDATE internal.release_image_jobs
                   SET status = 'cancelled', updated_at = NOW(), finished_at = NOW()
                 WHERE edition_id = %s AND status IN ('queued', 'running')
            """, (edition_id,))
            return cur.rowcount > 0

    def reap_stale_release_image_jobs(self) -> None:
        """Fail in-flight jobs that stopped writing progress (their thread died with its dyno)."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute(f"""
                UPDATE internal.release_image_jobs
                   SET status = 'failed', error = 'Rendering stopped responding.', updated_at = NOW(), finished_at = NOW()
                 WHERE status IN ('queued', 'running')
                   AND updated_at < NOW() - INTERVAL '{self._RELEASE_IMAGE_JOB_STALE_INTERVAL}'
            """)

    @staticmethod
    def _upsert_release_cards(cur, edition_id: str, cards: list, retire_removed: bool = False) -> None:
        """Make an edition's release_cards match `cards`. Upserts on (edition_id, source_card_id)
        so a card that stays in the edition keeps its release_cards.id across saves - league
        rosters reference drafted cards by that id. `retire_removed` (published editions) keeps
        removed cards' rows as retired so team rosters holding them still resolve."""
        # A repeated source card would hit the same row twice in one upsert; first one wins
        seen_source_ids: set[str] = set()
        unique_cards = []
        for card in cards:
            source_card_id = card.get('source_card_id')
            if source_card_id and source_card_id in seen_source_ids:
                continue
            seen_source_ids.add(source_card_id)
            unique_cards.append(card)
        cards = unique_cards
        kept_source_ids = [card['source_card_id'] for card in cards if card.get('source_card_id')]
        if retire_removed:
            cur.execute("""
                UPDATE internal.release_cards
                   SET retired_at = NOW(), card_number = NULL, preview_rank = NULL, updated_at = NOW()
                 WHERE edition_id = %s AND retired_at IS NULL
                   AND (source_card_id IS NULL OR NOT (source_card_id = ANY(%s)))
            """, (edition_id, kept_source_ids))
        else:
            cur.execute("""
                DELETE FROM internal.release_cards
                 WHERE edition_id = %s AND (source_card_id IS NULL OR NOT (source_card_id = ANY(%s)))
            """, (edition_id, kept_source_ids))
        if not cards:
            return
        # Renumbering can swap two kept cards' numbers, which would trip unique_card_number
        # row-by-row mid-upsert - clear them first and let the upsert write the new ones
        cur.execute("UPDATE internal.release_cards SET card_number = NULL WHERE edition_id = %s", (edition_id,))
        preview_ranks = PostgresDB._normalize_release_card_preview_ranks(cards)
        batch = [
            (
                edition_id,
                card.get('source_card_id'),
                card.get('source_card_type'),
                extras.Json(PostgresDB._strip_unused_game_logs(card['card_snapshot'])),
                card.get('card_number'),
                PostgresDB._normalize_tags(card.get('tags')),
                preview_rank,
                PostgresDB._normalize_release_card_overrides(card.get('card_overrides')),
            )
            for card, preview_rank in zip(cards, preview_ranks)
        ]
        execute_values(cur, """
            INSERT INTO internal.release_cards
                (edition_id, source_card_id, source_card_type, card_snapshot, card_number, tags, preview_rank, card_overrides)
            VALUES %s
            ON CONFLICT (edition_id, source_card_id) DO UPDATE SET
                source_card_type = EXCLUDED.source_card_type,
                card_snapshot    = EXCLUDED.card_snapshot,
                card_number      = EXCLUDED.card_number,
                tags             = EXCLUDED.tags,
                preview_rank     = EXCLUDED.preview_rank,
                card_overrides   = EXCLUDED.card_overrides,
                retired_at       = NULL,
                updated_at       = NOW()
        """, batch)

    _GAME_LOG_KEYS = ('game_logs', 'postseason_game_logs')

    @staticmethod
    def _strip_unused_game_logs(snapshot: dict) -> dict:
        """Drop an embedded card's game logs (~40% of `card_data`) unless its stats period reads them
        (`StatsPeriodType.uses_game_logs`). A period type that is missing or unrecognized keeps them."""
        card_data = snapshot.get('card_data') if isinstance(snapshot, dict) else None
        if not isinstance(card_data, dict) or not isinstance(card_data.get('stats'), dict):
            return snapshot
        period_type = (card_data.get('stats_period') or {}).get('type')
        try:
            if StatsPeriodType(period_type).uses_game_logs:
                return snapshot
        except ValueError:
            return snapshot
        stats = {key: value for key, value in card_data['stats'].items() if key not in PostgresDB._GAME_LOG_KEYS}
        return {**snapshot, 'card_data': {**card_data, 'stats': stats}}

    _RELEASE_CARD_MAX_PREVIEW_RANK = 3

    @staticmethod
    def _normalize_release_card_preview_ranks(cards: list) -> list[int | None]:
        """Each card's list-tile slot (1-3), dropping out-of-range values and repeats (first card keeps it)."""
        used: set[int] = set()
        ranks: list[int | None] = []
        for card in cards:
            rank = card.get('preview_rank')
            valid = (
                isinstance(rank, int) and not isinstance(rank, bool)
                and 1 <= rank <= PostgresDB._RELEASE_CARD_MAX_PREVIEW_RANK and rank not in used
            )
            if valid:
                used.add(rank)
            ranks.append(rank if valid else None)
        return ranks

    _TAG_MAX_LENGTH = 24

    @staticmethod
    def _normalize_tags(tags) -> list[str]:
        """Uppercase, trim, and de-dupe (order preserved) tags on release cards and teams, like 'FOIL'."""
        if not isinstance(tags, list):
            return []
        normalized = [
            str(tag).strip().upper()[:PostgresDB._TAG_MAX_LENGTH]
            for tag in tags if isinstance(tag, str) and tag.strip()
        ]
        return list(dict.fromkeys(normalized))

    @staticmethod
    def _normalize_release_card_overrides(overrides) -> Optional[extras.Json]:
        """Per-card style overrides (`{"style": {field: value}}`), keeping only scalar style values.
        Empty overrides are stored as NULL so the card just follows its edition's style."""
        style = overrides.get('style') if isinstance(overrides, dict) else None
        if not isinstance(style, dict):
            return None
        style = {
            key: value for key, value in style.items()
            if isinstance(key, str) and (value is None or isinstance(value, (str, bool, int, float)))
        }
        return extras.Json({'style': style}) if style else None

    @staticmethod
    def _slugify(name: str, fallback: str) -> str:
        return re.sub(r'[^a-z0-9]+', '-', (name or '').lower()).strip('-') or fallback

    @staticmethod
    def _next_free_slug(base_slug: str, taken: set) -> str:
        """`base_slug`, or the first of `base_slug-2`, `-3`... not in `taken`."""
        slug, n = base_slug, 2
        while slug in taken:
            slug, n = f"{base_slug}-{n}", n + 1
        return slug

    @classmethod
    def _generate_edition_slug(cls, cur, release_id: str, name: str, edition_id: Optional[str] = None) -> str:
        """A readable slug for an edition, unique among the release's live editions (`foil`, then
        `foil-2`): it only appears after the release's own in card links (`/r/<release>/<edition>/...`).
        `edition_id` is the edition being renamed, so its current slug doesn't count as taken."""
        base_slug = cls._slugify(name, 'edition')
        cur.execute("""
            SELECT slug FROM internal.release_editions
             WHERE release_id = %s AND draft_of IS NULL AND retired_at IS NULL AND id IS DISTINCT FROM %s
               AND (slug = %s OR slug LIKE %s)
        """, (release_id, edition_id, base_slug, f"{base_slug}-%"))
        return cls._next_free_slug(base_slug, {row[0] for row in cur.fetchall()})

    @classmethod
    def _generate_release_slug(cls, cur, owner_id: str, name: str) -> str:
        """A readable slug for a release, unique among its owner's releases (`2026-base`, then
        `2026-base-2`): links are `/r/<owner>/<slug>`, so other users' releases don't count.
        Retired releases count too, so an old link never lands on a different release."""
        base_slug = cls._slugify(name, 'release')
        cur.execute("""
            SELECT slug FROM internal.releases WHERE created_by = %s AND (slug = %s OR slug LIKE %s)
        """, (owner_id, base_slug, f"{base_slug}-%"))
        return cls._next_free_slug(base_slug, {row[0] for row in cur.fetchall()})

    _RELEASE_ALLOWED_FIELDS = frozenset({'name', 'description', 'default_showdown_set', 'visibility', 'allow_remix', 'allow_comments', 'is_wip'})
    RELEASE_VISIBILITIES = ('listed', 'link', 'private')

    @staticmethod
    def _release_payload_fields(payload: dict) -> dict:
        return {k: v for k, v in payload.items() if k in PostgresDB._RELEASE_ALLOWED_FIELDS}

    # `is_published` only changes through `set_release_published`, after the publish review
    _EDITION_ALLOWED_FIELDS = frozenset({'name', 'attributes'})
    _EDITION_JSONB_FIELDS = frozenset({'attributes'})

    @staticmethod
    def _edition_payload_fields(payload: dict) -> dict:
        return {k: v for k, v in payload.items() if k in PostgresDB._EDITION_ALLOWED_FIELDS}

    @staticmethod
    def _serialize_edition_field(key: str, value) -> object:
        if key in PostgresDB._EDITION_JSONB_FIELDS and isinstance(value, dict):
            return extras.Json(value)
        return value

    @staticmethod
    def _serialize_release_row(row: dict) -> dict:
        row['id'] = str(row['id'])
        if row.get('slug') and row.get('created_by'):
            # The release's link is `/r/<share_path>`; the owner's id stands in when they have no username
            row['share_path'] = f"{quote(row.get('creator_username') or row['created_by'], safe='')}/{row['slug']}"
        if row.get('fork_parent_id'):
            row['fork_parent_id'] = str(row['fork_parent_id'])
        if row.get('created_at'):
            row['created_at'] = row['created_at'].isoformat()
        if row.get('updated_at'):
            row['updated_at'] = row['updated_at'].isoformat()
        if row.get('published_at'):
            row['published_at'] = row['published_at'].isoformat()
        if row.get('version_published_at'):
            row['version_published_at'] = row['version_published_at'].isoformat()
        if row.get('cards_added_at'):
            row['cards_added_at'] = row['cards_added_at'].isoformat()
        return row

    @staticmethod
    def _visitor_release_row(row: dict) -> dict:
        """A release row as someone other than its owner may see it: published editions only, with no
        working copies or pending-changes flag, so unannounced editions and edits stay private."""
        row['editions'] = [
            {key: value for key, value in edition.items() if key not in ('draft', 'pending_removal')}
            for edition in row.get('editions') or [] if edition.get('is_published')
        ]
        row['has_pending_changes'] = False
        return row

    @staticmethod
    def _serialize_edition_row(row: dict) -> dict:
        row['id'] = str(row['id'])
        row['release_id'] = str(row['release_id'])
        if row.get('draft_of'):
            row['draft_of'] = str(row['draft_of'])
        if row.get('published_at'):
            row['published_at'] = row['published_at'].isoformat()
        if row.get('created_at'):
            row['created_at'] = row['created_at'].isoformat()
        if row.get('updated_at'):
            row['updated_at'] = row['updated_at'].isoformat()
        return row

# ------------------------------------------------------------------------
# COMMENTS
# ------------------------------------------------------------------------

    # What can be commented on. Who may read and post is decided per subject in `api/comments.py`
    COMMENT_SUBJECT_TYPES = ('release', 'team', 'league')

    def build_comments_table(self) -> None:
        """Comments on anything in `COMMENT_SUBJECT_TYPES`, one level deep: a reply's `parent_id` is always a
        top-level comment, and `reply_to_user_id` names whose reply it answered. Deleting soft-deletes, so a
        deleted comment with replies can stay as a placeholder. A league's chat is its comments, none of them
        replies, with how far each manager has read in `league_chat_read`. Also adds the releases' owner toggle.
        Needs the release, team and league tables."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS internal;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.comments (
                    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    subject_type     TEXT NOT NULL,
                    subject_id       UUID NOT NULL,
                    parent_id        UUID REFERENCES internal.comments(id) ON DELETE CASCADE,
                    user_id          TEXT NOT NULL,
                    reply_to_user_id TEXT,
                    body             TEXT NOT NULL,
                    created_at       TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                    edited_at        TIMESTAMP WITH TIME ZONE,
                    deleted_at       TIMESTAMP WITH TIME ZONE,
                    deleted_by       TEXT
                );
            """)
            # Apart from the table, so one from before a subject was added takes it too
            subject_types = ', '.join(f"'{subject_type}'" for subject_type in self.COMMENT_SUBJECT_TYPES)
            cur.execute(f"""
                ALTER TABLE internal.comments
                    DROP CONSTRAINT IF EXISTS comments_subject_type_check,
                    ADD CONSTRAINT comments_subject_type_check CHECK (subject_type IN ({subject_types}));
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.league_chat_read (
                    league_id     UUID NOT NULL REFERENCES internal.league(league_id) ON DELETE CASCADE,
                    user_id       TEXT NOT NULL,
                    last_read_at  TIMESTAMP WITH TIME ZONE NOT NULL,  -- WHEN THE NEWEST MESSAGE THEY'VE SEEN WAS POSTED
                    PRIMARY KEY (league_id, user_id)
                );
            """)
            # A subject's top-level comments, newest first (and its `comment_count`)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_comments_subject_created_at
                    ON internal.comments (subject_type, subject_id, created_at DESC);
            """)
            # A thread's replies, oldest first
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_comments_parent_id_created_at
                    ON internal.comments (parent_id, created_at) WHERE parent_id IS NOT NULL;
            """)
            # Owner's toggle for comments on a release (see `ReleaseCommentSubject`). Turning it off hides
            # them; they come back if it's turned on again
            cur.execute("ALTER TABLE internal.releases ADD COLUMN IF NOT EXISTS allow_comments BOOLEAN NOT NULL DEFAULT TRUE;")
            # `subject_id` can't be a foreign key to several tables, so deleting a subject's row deletes its
            # comments here, whichever code path deletes it (teams are hard-deleted from the app, admin and
            # CLI; releases are normally retired instead). Args: the subject type and its id column
            cur.execute("""
                CREATE OR REPLACE FUNCTION internal.delete_subject_comments() RETURNS trigger AS $$
                BEGIN
                    DELETE FROM internal.comments
                     WHERE subject_type = TG_ARGV[0]
                       AND subject_id = (to_jsonb(OLD) ->> TG_ARGV[1])::uuid;
                    RETURN OLD;
                END;
                $$ LANGUAGE plpgsql;
            """)
            for table, subject_type, id_column in (
                ('internal.user_teams', 'team', 'team_id'),
                ('internal.releases', 'release', 'id'),
                ('internal.league', 'league', 'league_id'),
            ):
                trigger = f"trg_{subject_type}_delete_comments"
                cur.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table};")
                cur.execute(f"""
                    CREATE TRIGGER {trigger} AFTER DELETE ON {table}
                    FOR EACH ROW EXECUTE FUNCTION internal.delete_subject_comments('{subject_type}', '{id_column}');
                """)

    # The author's name and avatar ride along on every comment. A deleted comment keeps its place (and
    # id, for its replies) but none of its content
    _COMMENT_COLUMNS = """
        c.id, c.subject_type, c.subject_id, c.parent_id, c.created_at, c.edited_at,
        c.deleted_at IS NOT NULL AS is_deleted,
        CASE WHEN c.deleted_at IS NULL THEN c.user_id END AS user_id,
        CASE WHEN c.deleted_at IS NULL THEN c.body END AS body,
        CASE WHEN c.deleted_at IS NULL THEN p.username END AS username,
        CASE WHEN c.deleted_at IS NULL THEN us.avatar_url END AS avatar_url,
        CASE WHEN c.deleted_at IS NULL THEN us.default_primary_color END AS primary_color,
        CASE WHEN c.deleted_at IS NULL THEN rp.username END AS reply_to_username
    """
    _COMMENT_JOINS = """
        LEFT JOIN public.profiles p ON p.id::text = c.user_id
        LEFT JOIN internal.user_settings us ON us.user_id = c.user_id
        LEFT JOIN public.profiles rp ON rp.id::text = c.reply_to_user_id
    """
    # Live replies to the top-level comment `c`
    _COMMENT_REPLY_COUNT = """
        (SELECT COUNT(*) FROM internal.comments r WHERE r.parent_id = c.id AND r.deleted_at IS NULL)
    """

    @staticmethod
    def _serialize_comment_row(row: dict) -> dict:
        for key in ('id', 'subject_id', 'parent_id'):
            if row.get(key):
                row[key] = str(row[key])
        for key in ('created_at', 'edited_at'):
            if row.get(key):
                row[key] = row[key].isoformat()
        return row

    def get_comment(self, comment_id: str, include_deleted: bool = False) -> dict | None:
        """One comment's raw row (for permission checks), or None if it's gone. `include_deleted` also finds
        deleted ones, e.g. a deleted top-level comment whose thread still has live replies."""
        if not self.connection:
            return None
        deleted_clause = "" if include_deleted else "AND deleted_at IS NULL"
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(f"""
                SELECT id, subject_type, subject_id, parent_id, user_id, deleted_at IS NOT NULL AS is_deleted
                  FROM internal.comments WHERE id = %s {deleted_clause}
            """, (comment_id,))
            row = cur.fetchone()
            return self._serialize_comment_row(dict(row)) if row else None

    def get_comments(self, subject_type: str, subject_id: str, limit: int = 20, before: tuple[str, str] | None = None,
                     reply_preview: int = 3) -> dict:
        """A page of a subject's top-level comments, newest first, each with its first `reply_preview` replies
        (oldest first) and `reply_count`. A deleted comment only shows while it has live replies. `before` is
        the (created_at, id) of the last comment on the previous page. Returns `comments`, `next_cursor`, `total`."""
        if not self.connection:
            return {'comments': [], 'next_cursor': None, 'total': 0}
        cursor_clause = "AND (c.created_at, c.id) < (%(before_at)s::timestamptz, %(before_id)s::uuid)" if before else ""
        params = {
            'subject_type': subject_type, 'subject_id': subject_id, 'limit': limit + 1,
            'before_at': before[0] if before else None, 'before_id': before[1] if before else None,
        }
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(f"""
                SELECT {self._COMMENT_COLUMNS}, {self._COMMENT_REPLY_COUNT} AS reply_count
                  FROM internal.comments c
                  {self._COMMENT_JOINS}
                 WHERE c.subject_type = %(subject_type)s AND c.subject_id = %(subject_id)s AND c.parent_id IS NULL
                   AND (c.deleted_at IS NULL OR {self._COMMENT_REPLY_COUNT} > 0)
                   {cursor_clause}
                 ORDER BY c.created_at DESC, c.id DESC
                 LIMIT %(limit)s
            """, params)
            rows = [dict(r) for r in cur.fetchall()]
            has_more = len(rows) > limit
            rows = rows[:limit]

            replies_by_parent: dict[str, list[dict]] = {}
            parent_ids = [r['id'] for r in rows if r['reply_count']]
            if parent_ids and reply_preview > 0:
                cur.execute(f"""
                    SELECT * FROM (
                        SELECT {self._COMMENT_COLUMNS},
                               ROW_NUMBER() OVER (PARTITION BY c.parent_id ORDER BY c.created_at, c.id) AS position
                          FROM internal.comments c
                          {self._COMMENT_JOINS}
                         WHERE c.parent_id = ANY(%s::uuid[]) AND c.deleted_at IS NULL
                    ) ranked
                     WHERE position <= %s
                     ORDER BY created_at, id
                """, ([str(pid) for pid in parent_ids], reply_preview))
                for reply in cur.fetchall():
                    reply = dict(reply)
                    reply.pop('position', None)
                    replies_by_parent.setdefault(str(reply['parent_id']), []).append(self._serialize_comment_row(reply))


        total = self.count_comments(subject_type, subject_id)
        comments = []
        for row in rows:
            row = self._serialize_comment_row(row)
            row['replies'] = replies_by_parent.get(row['id'], [])
            comments.append(row)
        last = comments[-1] if has_more and comments else None
        return {
            'comments': comments,
            'next_cursor': f"{last['created_at']}|{last['id']}" if last else None,
            'total': total,
        }

    def count_comments(self, subject_type: str, subject_id: str) -> int:
        """Live comments and replies on a subject (the release list carries its own `comment_count`)."""
        if not self.connection:
            return 0
        with self.connection.cursor() as cur:
            cur.execute("""
                SELECT COUNT(*) FROM internal.comments
                 WHERE subject_type = %s AND subject_id = %s AND deleted_at IS NULL
            """, (subject_type, subject_id))
            return cur.fetchone()[0]

    def get_comment_replies(self, parent_id: str, after: tuple[str, str] | None = None, limit: int = 50) -> dict:
        """A page of a thread's live replies, oldest first, after the (created_at, id) `after`.
        Returns `replies` and `next_cursor`."""
        if not self.connection:
            return {'replies': [], 'next_cursor': None}
        cursor_clause = "AND (c.created_at, c.id) > (%(after_at)s::timestamptz, %(after_id)s::uuid)" if after else ""
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(f"""
                SELECT {self._COMMENT_COLUMNS}
                  FROM internal.comments c
                  {self._COMMENT_JOINS}
                 WHERE c.parent_id = %(parent_id)s AND c.deleted_at IS NULL
                   {cursor_clause}
                 ORDER BY c.created_at, c.id
                 LIMIT %(limit)s
            """, {
                'parent_id': parent_id, 'limit': limit + 1,
                'after_at': after[0] if after else None, 'after_id': after[1] if after else None,
            })
            rows = [self._serialize_comment_row(dict(r)) for r in cur.fetchall()]
        has_more = len(rows) > limit
        rows = rows[:limit]
        last = rows[-1] if has_more and rows else None
        return {'replies': rows, 'next_cursor': f"{last['created_at']}|{last['id']}" if last else None}

    def create_comment(self, subject_type: str, subject_id: str, user_id: str, body: str, parent_id: str | None = None) -> dict | None:
        """Add a comment, or a reply when `parent_id` is set. Replying to a reply attaches to its thread's
        top-level comment and records whose reply it answered. Returns the new comment as `get_comments`
        shows it, or None if the parent isn't a live comment on the same subject."""
        if not self.connection:
            return None
        reply_to_user_id = None
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            if parent_id:
                cur.execute("""
                    SELECT id, parent_id, user_id FROM internal.comments
                     WHERE id = %s AND subject_type = %s AND subject_id = %s AND deleted_at IS NULL
                """, (parent_id, subject_type, subject_id))
                parent = cur.fetchone()
                if parent is None:
                    return None
                if parent['parent_id']:
                    # A reply to a reply: same thread, aimed at that reply's author
                    reply_to_user_id = parent['user_id']
                    parent_id = str(parent['parent_id'])
            cur.execute("""
                INSERT INTO internal.comments (subject_type, subject_id, parent_id, user_id, reply_to_user_id, body)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id
            """, (subject_type, subject_id, parent_id, user_id, reply_to_user_id, body))
            new_id = cur.fetchone()['id']
            cur.execute(f"""
                SELECT {self._COMMENT_COLUMNS}, 0 AS reply_count
                  FROM internal.comments c
                  {self._COMMENT_JOINS}
                 WHERE c.id = %s
            """, (new_id,))
            row = self._serialize_comment_row(dict(cur.fetchone()))
        row['replies'] = []
        return row

    def delete_comment(self, comment_id: str, deleted_by: str) -> bool:
        """Soft-delete a live comment. Its replies stay (under a placeholder) until they're deleted too."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute("""
                UPDATE internal.comments SET deleted_at = NOW(), deleted_by = %s
                 WHERE id = %s AND deleted_at IS NULL
            """, (deleted_by, comment_id))
            return cur.rowcount > 0

    def get_comment_reply_target(self, comment_id: str) -> str | None:
        """Whose comment a reply answered: the reply it was aimed at, else its thread's top-level comment."""
        if not self.connection:
            return None
        with self.connection.cursor() as cur:
            cur.execute("""
                SELECT COALESCE(c.reply_to_user_id, p.user_id)
                  FROM internal.comments c
                  JOIN internal.comments p ON p.id = c.parent_id
                 WHERE c.id = %s
            """, (comment_id,))
            row = cur.fetchone()
            return row[0] if row else None

    def count_unread_league_chat(self, league_id: str, user_id: str) -> int:
        """Other people's messages in a league's chat since `user_id` last read it: all of them if they never have."""
        if not self.connection:
            return 0
        with self.connection.cursor() as cur:
            cur.execute("""
                SELECT COUNT(*) FROM internal.comments c
                 WHERE c.subject_type = 'league' AND c.subject_id = %(league_id)s::uuid AND c.deleted_at IS NULL
                   AND c.user_id <> %(user_id)s
                   AND c.created_at > COALESCE((SELECT last_read_at FROM internal.league_chat_read
                                                 WHERE league_id = %(league_id)s::uuid AND user_id = %(user_id)s), '-infinity')
            """, {'league_id': league_id, 'user_id': user_id})
            return cur.fetchone()[0]

    def mark_league_chat_read(self, league_id: str, user_id: str, message_id: str) -> None:
        """`user_id` has read a league's chat up to `message_id`, even if it has been deleted since. Never moves backwards."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("""
                INSERT INTO internal.league_chat_read (league_id, user_id, last_read_at)
                SELECT subject_id, %s, created_at FROM internal.comments
                 WHERE id = %s::uuid AND subject_type = 'league' AND subject_id = %s::uuid
                ON CONFLICT (league_id, user_id) DO UPDATE
                    SET last_read_at = GREATEST(league_chat_read.last_read_at, EXCLUDED.last_read_at)
            """, (user_id, message_id, league_id))

# ------------------------------------------------------------------------
# NOTIFICATIONS
# ------------------------------------------------------------------------

    def build_notifications_table(self) -> None:
        """In-app notifications: one row per recipient per event, kept until deleted (no retention yet).
        `kind` is a `NotificationKind` (core/notifications); new kinds need no DDL. A notification about a
        comment goes when the comment is hard-deleted, and hides while it's soft-deleted or its subject is
        gone (see `_NOTIFICATION_SUBJECTS`). Also adds the users' `notification_prefs`."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS internal;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.notifications (
                    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    user_id      TEXT NOT NULL,
                    kind         TEXT NOT NULL,
                    actor_id     TEXT,
                    subject_type TEXT NOT NULL,
                    subject_id   UUID NOT NULL,
                    comment_id   UUID REFERENCES internal.comments(id) ON DELETE CASCADE,
                    created_at   TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                    read_at      TIMESTAMP WITH TIME ZONE
                );
            """)
            # A user's notifications, newest first
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_notifications_user_created_at
                    ON internal.notifications (user_id, created_at DESC, id DESC);
            """)
            # The bell's unread count
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_notifications_user_unread
                    ON internal.notifications (user_id) WHERE read_at IS NULL;
            """)
            # The comment cascade above
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_notifications_comment_id
                    ON internal.notifications (comment_id) WHERE comment_id IS NOT NULL;
            """)
            # `skip_if_unread` and `mark_stale_notifications_read`
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_notifications_subject_unread
                    ON internal.notifications (subject_id, kind) WHERE read_at IS NULL;
            """)
            # Which groups a user has turned off (`NotificationPreferences`); a missing group is on
            cur.execute("ALTER TABLE internal.user_settings ADD COLUMN IF NOT EXISTS notification_prefs JSONB;")

    # What a notification can be about: (subject_type, joined table and alias, its key column, its name). A
    # notification whose subject row is gone (or a retired release) is hidden. New subjects add a row here and
    # to `NotificationSubjectType` in frontend/src/api/notifications.ts
    _NOTIFICATION_SUBJECTS = (
        ('release', "internal.releases r ON r.id = n.subject_id AND r.retired_at IS NULL", "r.id", "r.name"),
        ('team', "internal.user_teams t ON t.team_id = n.subject_id", "t.team_id", "t.name"),
        ('league', "internal.league lg ON lg.league_id = n.subject_id", "lg.league_id", "lg.name"),
        ('live_game', "internal.live_game lv ON lv.live_game_id = n.subject_id", "lv.live_game_id",
         "NULLIF(CONCAT_WS(' @ ', lv.setup #>> '{away,identity,name}', lv.setup #>> '{home,identity,name}'), '')"),
        ('sim_lobby', "internal.sim_lobby sl ON sl.lobby_id = n.subject_id", "sl.lobby_id", "sl.year || ' season sim'"),
        # AN INVITE TO TAKE OVER A LEAGUE TEAM, BY ITS SLOT. GONE ONCE IT'S USED, TURNED OFF OR REPLACED BY A NEWER ONE.
        # `USING`, SINCE THE FIRST ` ON ` HERE HAS TO BE THE NOTIFICATION'S
        ('league_invite', "(SELECT i.slot_id, i.code, i.created_at, l.name FROM internal.league_slot_invite i "
                          "JOIN internal.league_slot ls USING (slot_id) JOIN internal.league l USING (league_id) "
                          "WHERE ls.user_id IS NOT DISTINCT FROM i.user_id) li ON li.slot_id = n.subject_id AND li.created_at <= n.created_at",
         "li.slot_id", "li.name"),
    )
    # A recipient's notifications that still point at something: the subject exists, and the comment, if
    # any, isn't deleted. The list and the unread count both read from these
    _NOTIFICATION_FROM = (
        "FROM internal.notifications n\n"
        + "\n".join(
            f"LEFT JOIN {join.replace(' ON ', f' ON n.subject_type = {subject_type!r} AND ', 1)}"
            for subject_type, join, _key, _name in _NOTIFICATION_SUBJECTS
        )
        + "\nLEFT JOIN internal.comments c ON c.id = n.comment_id\n"
    )
    _NOTIFICATION_WHERE = (
        "WHERE n.user_id = %(user_id)s\n"
        + "AND (" + " OR ".join(f"{key} IS NOT NULL" for _type, _join, key, _name in _NOTIFICATION_SUBJECTS) + ")\n"
        + "AND (n.comment_id IS NULL OR c.deleted_at IS NULL)\n"
    )
    _NOTIFICATION_SUBJECT_NAME = "COALESCE(" + ", ".join(name for _type, _join, _key, name in _NOTIFICATION_SUBJECTS) + ")"
    NOTIFICATION_EXCERPT_LENGTH = 140

    def create_notifications(self, rows: list[dict], skip_if_unread: bool = False) -> list[str]:
        """Insert notifications and return their recipients. Each row has user_id, kind, actor_id,
        subject_type, subject_id and, optionally, comment_id. `skip_if_unread` leaves out a recipient who
        already has an unread notification of the same kind about the same subject."""
        if not self.connection or not rows:
            return []
        unread_clause = """
            WHERE NOT EXISTS (
                SELECT 1 FROM internal.notifications existing
                 WHERE existing.user_id = v.user_id AND existing.kind = v.kind AND existing.subject_type = v.subject_type
                   AND existing.subject_id = v.subject_id AND existing.read_at IS NULL
            )
        """ if skip_if_unread else ""
        with self.connection.cursor() as cur:
            inserted = execute_values(cur, f"""
                INSERT INTO internal.notifications (user_id, kind, actor_id, subject_type, subject_id, comment_id)
                SELECT v.user_id, v.kind, v.actor_id, v.subject_type, v.subject_id, v.comment_id
                  FROM (VALUES %s) AS v(user_id, kind, actor_id, subject_type, subject_id, comment_id)
                {unread_clause}
                RETURNING user_id
            """, [
                (row['user_id'], row['kind'], row.get('actor_id'), row['subject_type'], row['subject_id'], row.get('comment_id'))
                for row in rows
            ], template="(%s, %s, %s, %s, %s::uuid, %s::uuid)", fetch=True)
        return [row[0] for row in inserted]

    def get_notification_prefs(self, user_ids: list[str]) -> dict[str, dict]:
        """Each user's saved `notification_prefs` (users who never saved any are left out)."""
        if not self.connection or not user_ids:
            return {}
        with self.connection.cursor() as cur:
            cur.execute("""
                SELECT user_id, notification_prefs FROM internal.user_settings
                 WHERE user_id = ANY(%s) AND notification_prefs IS NOT NULL
            """, (list(user_ids),))
            return {row[0]: row[1] for row in cur.fetchall()}

    def get_notifications(self, user_id: str, limit: int = 20, before: tuple[str, str] | None = None, is_read: bool | None = None) -> dict:
        """A page of a user's notifications, newest first, with who did it, what it's about and, for a
        comment, the start of it. `before` is the (created_at, id) of the last one on the previous page.
        `is_read` keeps only the read or only the unread ones. Returns `notifications` and `next_cursor`."""
        if not self.connection:
            return {'notifications': [], 'next_cursor': None}
        cursor_clause = "AND (n.created_at, n.id) < (%(before_at)s::timestamptz, %(before_id)s::uuid)" if before else ""
        read_clause = "" if is_read is None else f"AND n.read_at IS {'NOT NULL' if is_read else 'NULL'}"
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(f"""
                SELECT n.id, n.kind, n.subject_type, n.subject_id, n.comment_id, n.created_at, n.read_at,
                       n.actor_id, p.username AS actor_username, us.avatar_url AS actor_avatar_url,
                       us.default_primary_color AS actor_primary_color,
                       {self._NOTIFICATION_SUBJECT_NAME} AS subject_name,
                       LEFT(c.body, %(excerpt)s) AS comment_excerpt, li.code AS invite_code
                  {self._NOTIFICATION_FROM}
                  LEFT JOIN public.profiles p ON p.id::text = n.actor_id
                  LEFT JOIN internal.user_settings us ON us.user_id = n.actor_id
                  {self._NOTIFICATION_WHERE}
                  {read_clause}
                  {cursor_clause}
                 ORDER BY n.created_at DESC, n.id DESC
                 LIMIT %(limit)s
            """, {
                'user_id': user_id, 'limit': limit + 1, 'excerpt': self.NOTIFICATION_EXCERPT_LENGTH,
                'before_at': before[0] if before else None, 'before_id': before[1] if before else None,
            })
            rows = [dict(r) for r in cur.fetchall()]
        has_more = len(rows) > limit
        rows = rows[:limit]
        for row in rows:
            for key in ('id', 'subject_id', 'comment_id'):
                if row.get(key):
                    row[key] = str(row[key])
            for key in ('created_at', 'read_at'):
                if row.get(key):
                    row[key] = row[key].isoformat()
        last = rows[-1] if has_more and rows else None
        return {'notifications': rows, 'next_cursor': f"{last['created_at']}|{last['id']}" if last else None}

    def get_unread_notification_summary(self, user_id: str) -> dict:
        """A user's `unread_count`, and `latest_unread_at`, when the newest of them arrived (None without any)."""
        if not self.connection:
            return {'unread_count': 0, 'latest_unread_at': None}
        with self.connection.cursor() as cur:
            cur.execute(f"SELECT COUNT(*), MAX(n.created_at) {self._NOTIFICATION_FROM} {self._NOTIFICATION_WHERE} AND n.read_at IS NULL",
                        {'user_id': user_id})
            count, latest = cur.fetchone()
        return {'unread_count': count, 'latest_unread_at': latest.isoformat() if latest else None}

    def mark_notifications_read(self, user_id: str, notification_ids: list[str] | None = None) -> None:
        """Mark a user's notifications read: the given ids, or all of them when `notification_ids` is None."""
        if not self.connection:
            return
        id_clause = "AND id = ANY(%(ids)s::uuid[])" if notification_ids is not None else ""
        with self.connection.cursor() as cur:
            cur.execute(f"""
                UPDATE internal.notifications SET read_at = NOW()
                 WHERE user_id = %(user_id)s AND read_at IS NULL {id_clause}
            """, {'user_id': user_id, 'ids': notification_ids})

    def mark_stale_notifications_read(self, kind: str, subject_type: str, subject_id: str, current_user_id: str | None = None) -> None:
        """Mark read everyone's unread notifications of one kind about one subject that no longer hold,
        all but `current_user_id`'s (e.g. "you're on the clock" for everyone but who's up now)."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("""
                UPDATE internal.notifications SET read_at = NOW()
                 WHERE kind = %(kind)s AND subject_type = %(subject_type)s AND subject_id = %(subject_id)s::uuid
                   AND read_at IS NULL AND user_id IS DISTINCT FROM %(current_user_id)s
            """, {'kind': kind, 'subject_type': subject_type, 'subject_id': subject_id, 'current_user_id': current_user_id})

    def delete_unread_notifications(self, user_id: str, kind: str, subject_type: str, subject_id: str) -> bool:
        """Delete a user's unread notifications of one kind about one subject, for news they turned out not
        to need. Returns whether there were any."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute("""
                DELETE FROM internal.notifications
                 WHERE user_id = %(user_id)s AND kind = %(kind)s AND subject_type = %(subject_type)s
                   AND subject_id = %(subject_id)s::uuid AND read_at IS NULL
            """, {'user_id': user_id, 'kind': kind, 'subject_type': subject_type, 'subject_id': subject_id})
            return cur.rowcount > 0

# -----------------------------------------------------------------------
# LOGGING TABLES
# -----------------------------------------------------------------------

    def create_custom_card_logging_table(self) -> None:
        """Create the log_custom_card_bot table if it does not exist."""

        if not self.connection:
            print("No database connection available for creating logging table.")
            return 
        
        # CHECK IF `INTERNAL` SCHEMA EXISTS
        schema_check_sql = """
            CREATE SCHEMA IF NOT EXISTS internal;
        """
        
        create_table_sql = """
            CREATE TABLE IF NOT EXISTS internal.log_custom_card_bot (
                id SERIAL PRIMARY KEY,
                name character varying(64),
                year text,
                set text,
                is_cooperstown boolean,
                is_super_season boolean,
                img_url character varying(2048),
                img_name character varying(512),
                error character varying(256),
                created_on timestamp without time zone DEFAULT now(),
                is_all_star_game boolean,
                expansion text,
                stats_offset integer,
                set_num text,
                is_holiday boolean,
                is_dark_mode boolean,
                is_rookie_season boolean,
                is_variable_spd_00_01 boolean,
                is_random boolean,
                is_automated_image boolean,
                is_foil boolean,
                is_stats_loaded_from_library boolean,
                is_img_loaded_from_library boolean,
                add_year_container boolean,
                ignore_showdown_library boolean,
                set_year_plus_one boolean,
                edition character varying(64),
                hide_team_logo boolean,
                date_override character varying(256),
                era character varying(64),
                image_parallel character varying(64),
                bref_id character varying(32),
                team character varying(32),
                data_source character varying(64),
                image_source character varying(64),
                scraper_load_time numeric(10,2),
                card_load_time numeric(10,2),
                is_secondary_color boolean,
                nickname_index integer,
                period character varying(64),
                period_start_date character varying(64),
                period_end_date character varying(64),
                period_split character varying(64),
                is_multi_colored boolean,
                stat_highlights_type character varying(64),
                glow_multiplier numeric(10,2),
                error_for_user text,
                user_inputs jsonb,
                historical_season_trends jsonb,
                version text,
                in_season_trends jsonb,
                storage_path text,
                thumbnail_storage_path text,
                user_id text,
                is_hidden boolean NOT NULL DEFAULT FALSE,
                card_result jsonb,
                generation_source character varying(64) NOT NULL DEFAULT 'web_customs_tab'
            );
        """

        index_sql = """
            CREATE UNIQUE INDEX IF NOT EXISTS log_custom_card_bot_id_idx ON internal.log_custom_card_bot(id int4_ops);
        """
        user_id_index_sql = """
            CREATE INDEX IF NOT EXISTS log_custom_card_bot_user_id
            ON internal.log_custom_card_bot (user_id);
        """
        migrate_is_hidden_sql = """
            ALTER TABLE internal.log_custom_card_bot
                ADD COLUMN IF NOT EXISTS is_hidden boolean NOT NULL DEFAULT FALSE;
        """
        migrate_generation_source_sql = """
            ALTER TABLE internal.log_custom_card_bot
                ADD COLUMN IF NOT EXISTS generation_source character varying(64) NOT NULL DEFAULT 'web_customs_tab';
        """
        # BRIN: rows are appended in time order, so a tiny block-range index makes the admin
        # dashboard's date-window scans read only recent blocks instead of the whole table
        created_on_index_sql = """
            CREATE INDEX IF NOT EXISTS log_custom_card_bot_created_on_brin
            ON internal.log_custom_card_bot USING brin (created_on);
        """
        # Failed builds only (~3% of rows): the admin Builder Failures tab reads every failure in
        # the period, which through the BRIN alone means reading the whole period's fat rows
        failed_created_on_index_sql = """
            CREATE INDEX IF NOT EXISTS log_custom_card_bot_failed_created_on_idx
            ON internal.log_custom_card_bot (created_on) WHERE error IS NOT NULL;
        """
        # Visitor ids (see ClientContext), structured failure detail, and end-to-end build time
        migrate_analytics_columns_sql = """
            ALTER TABLE internal.log_custom_card_bot
                ADD COLUMN IF NOT EXISTS anon_id text,
                ADD COLUMN IF NOT EXISTS session_id text,
                ADD COLUMN IF NOT EXISTS error_type character varying(128),
                ADD COLUMN IF NOT EXISTS error_stage character varying(32),
                ADD COLUMN IF NOT EXISTS error_detail text,
                ADD COLUMN IF NOT EXISTS request_duration numeric(10,2);
        """
        try:
            with self.connection.cursor() as cur:
                cur.execute(schema_check_sql)
                cur.execute(create_table_sql)
                cur.execute(index_sql)
                cur.execute(user_id_index_sql)
                cur.execute(migrate_is_hidden_sql)
                cur.execute(migrate_generation_source_sql)
                cur.execute(created_on_index_sql)
                cur.execute(failed_created_on_index_sql)
                cur.execute(migrate_analytics_columns_sql)
                self.connection.commit()
        except Exception as error:
            traceback.print_exc()
            print(f"Error creating internal.log_custom_card_bot table: {error}")
            self.connection.rollback()

    def create_log_player_search_table(self) -> None:
        """Create the log_player_search table if it does not exist."""

        if not self.connection:
            print("No database connection available for creating logging table.")
            return 
        
        create_table_sql = """
            CREATE TABLE IF NOT EXISTS internal.log_player_search (
                id SERIAL PRIMARY KEY,
                timestamp timestamp without time zone DEFAULT now(),
                filters jsonb,
                result_count integer,
                error text,
                user_id text
            );
        """
        migrate_user_id_sql = """
            ALTER TABLE internal.log_player_search
                ADD COLUMN IF NOT EXISTS user_id text;
        """
        user_id_index_sql = """
            CREATE INDEX IF NOT EXISTS log_player_search_user_id_idx
            ON internal.log_player_search (user_id);
        """
        timestamp_index_sql = """
            CREATE INDEX IF NOT EXISTS log_player_search_timestamp_brin
            ON internal.log_player_search USING brin ("timestamp");
        """
        migrate_client_ids_sql = """
            ALTER TABLE internal.log_player_search
                ADD COLUMN IF NOT EXISTS anon_id text,
                ADD COLUMN IF NOT EXISTS session_id text;
        """

        try:
            with self.connection.cursor() as cur:
                cur.execute(create_table_sql)
                cur.execute(migrate_user_id_sql)
                cur.execute(user_id_index_sql)
                cur.execute(timestamp_index_sql)
                cur.execute(migrate_client_ids_sql)
                self.connection.commit()
        except Exception as error:
            traceback.print_exc()
            print(f"Error creating internal.log_player_search table: {error}")
            self.connection.rollback()

    def create_log_card_image_generation_table(self) -> None:
        """Create the log_card_image_generation table if it does not exist."""

        if not self.connection:
            print("No database connection available for creating logging table.")
            return 
        
        create_table_sql = """
            CREATE TABLE IF NOT EXISTS internal.log_card_image_generation (
                id SERIAL PRIMARY KEY,
                timestamp timestamp without time zone DEFAULT now(),
                card_id character varying(32),
                error text,
                user_id text
            );
        """
        migrate_user_id_sql = """
            ALTER TABLE internal.log_card_image_generation
                ADD COLUMN IF NOT EXISTS user_id text;
        """
        user_id_index_sql = """
            CREATE INDEX IF NOT EXISTS log_card_image_generation_user_id_idx
            ON internal.log_card_image_generation (user_id);
        """
        timestamp_index_sql = """
            CREATE INDEX IF NOT EXISTS log_card_image_generation_timestamp_brin
            ON internal.log_card_image_generation USING brin ("timestamp");
        """
        migrate_client_ids_sql = """
            ALTER TABLE internal.log_card_image_generation
                ADD COLUMN IF NOT EXISTS anon_id text,
                ADD COLUMN IF NOT EXISTS session_id text;
        """

        try:
            with self.connection.cursor() as cur:
                cur.execute(create_table_sql)
                cur.execute(migrate_user_id_sql)
                cur.execute(user_id_index_sql)
                cur.execute(timestamp_index_sql)
                cur.execute(migrate_client_ids_sql)
                self.connection.commit()
        except Exception as error:
            traceback.print_exc()
            print(f"Error creating internal.log_card_image_generation table: {error}")
            self.connection.rollback()

    def create_log_card_id_lookup_table(self) -> None:
        """Create the log_card_id_lookup table if it does not exist."""

        if not self.connection:
            print("No database connection available for creating logging table.")
            return 
        
        create_table_sql = """
            CREATE TABLE IF NOT EXISTS internal.log_card_id_lookup (
                id SERIAL PRIMARY KEY,
                timestamp timestamp without time zone DEFAULT now(),
                card_id character varying(32),
                source character varying(128),
                error text,
                user_id text
            );
        """
        migrate_user_id_sql = """
            ALTER TABLE internal.log_card_id_lookup
                ADD COLUMN IF NOT EXISTS user_id text;
        """
        user_id_index_sql = """
            CREATE INDEX IF NOT EXISTS log_card_id_lookup_user_id_idx
            ON internal.log_card_id_lookup (user_id);
        """
        timestamp_index_sql = """
            CREATE INDEX IF NOT EXISTS log_card_id_lookup_timestamp_brin
            ON internal.log_card_id_lookup USING brin ("timestamp");
        """
        migrate_client_ids_sql = """
            ALTER TABLE internal.log_card_id_lookup
                ADD COLUMN IF NOT EXISTS anon_id text,
                ADD COLUMN IF NOT EXISTS session_id text;
        """

        try:
            with self.connection.cursor() as cur:
                cur.execute(create_table_sql)
                cur.execute(migrate_user_id_sql)
                cur.execute(user_id_index_sql)
                cur.execute(timestamp_index_sql)
                cur.execute(migrate_client_ids_sql)
                self.connection.commit()
        except Exception as error:
            traceback.print_exc()
            print(f"Error creating internal.log_card_id_lookup table: {error}")
            self.connection.rollback()

    def create_log_event_table(self) -> None:
        """Create internal.log_event: one row per product event the frontend reports (page views,
        session starts, sign-ins, ...). See `mlb_showdown_bot/api/events.py` for the allowed events."""

        if not self.connection:
            print("No database connection available for creating logging table.")
            return

        statements = [
            """
            CREATE TABLE IF NOT EXISTS internal.log_event (
                id bigserial PRIMARY KEY,
                created_at timestamptz NOT NULL DEFAULT now(),
                event character varying(64) NOT NULL,
                user_id text,
                anon_id text,
                session_id text,
                route character varying(256),
                properties jsonb,
                app_version text
            );
            """,
            "CREATE INDEX IF NOT EXISTS log_event_created_at_brin ON internal.log_event USING brin (created_at);",
            "CREATE INDEX IF NOT EXISTS log_event_event_created_at_idx ON internal.log_event (event, created_at);",
            "CREATE INDEX IF NOT EXISTS log_event_user_id_idx ON internal.log_event (user_id) WHERE user_id IS NOT NULL;",
            "CREATE INDEX IF NOT EXISTS log_event_anon_id_idx ON internal.log_event (anon_id);",
        ]
        try:
            with self.connection.cursor() as cur:
                for statement in statements:
                    cur.execute(statement)
                self.connection.commit()
        except Exception as error:
            traceback.print_exc()
            print(f"Error creating internal.log_event table: {error}")
            self.connection.rollback()

    def log_events(self, events: List[dict]) -> int:
        """Insert already-validated events (keys: event, user_id, anon_id, session_id, route,
        properties). Returns how many were written."""

        if not self.connection or not events:
            return 0

        sql = """
            INSERT INTO internal.log_event (event, user_id, anon_id, session_id, route, properties, app_version)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """
        rows = [
            (e['event'], e.get('user_id'), e.get('anon_id'), e.get('session_id'), e.get('route'),
             json.dumps(e['properties']) if e.get('properties') else None, __version__)
            for e in events
        ]
        try:
            with self.connection.cursor() as cur:
                cur.executemany(sql, rows)
                self.connection.commit()
            return len(rows)
        except Exception as error:
            traceback.print_exc()
            print(f"Error logging events to DB: {error}")
            self.connection.rollback()
            return 0

    def _serialize_card_result(self, card: ShowdownPlayerCard) -> dict:
        data = card.as_json(exclude={'realtime_game_logs': True})
        data.get('stats', {}).pop('game_logs', None)
        data.get('stats', {}).pop('postseason_game_logs', None)
        data.get('stats_period', {}).get('stats', {}).pop('game_logs', None)
        data.get('stats_period', {}).get('stats', {}).pop('postseason_game_logs', None)
        return data

    def log_custom_card_submission(self, card:ShowdownPlayerCard, user_inputs: dict[str: Any], additional_attributes: dict[str: Any],
                                   client: Optional[ClientContext] = None, generation_source: Optional[str] = None) -> str:
        """
        Store card submission data in the log_custom_card_bot table.

        Args:
            ShowdownPlayerCard: Card object to log.
            user_inputs: User inputs to log, including any additional attributes.
            additional_attributes: Additional attributes to log, if any.
            client: Visitor ids from the request headers, if it came from the web app.
            generation_source: Where the build came from (e.g. 'web_release_builder'). The column's
                default ('web_customs_tab') applies when omitted.

        Returns:
            The new row's id, or None if it wasn't logged.
        """

        if not self.connection:
            print("No database connection available for logging.")
            return None 
        
        # Helper function to convert enum values to strings
        def convert_enum_values(obj):
            """Recursively convert enum values to their string representation"""
            if hasattr(obj, 'value'):  # It's an enum
                return obj.value
            elif isinstance(obj, dict):
                return {k: convert_enum_values(v) for k, v in obj.items()}
            elif isinstance(obj, list):
                return [convert_enum_values(item) for item in obj]
            else:
                return obj
            
        user_inputs_converted = convert_enum_values(user_inputs)
            
        # BUILD CARD SUBMISSION OBJECT
        columns_not_on_card_object = [
            'error', 'error_for_user', 'scraper_load_time', 'historical_season_trends', 'in_season_trends',
            'error_type', 'error_stage', 'error_detail', 'request_duration',
        ]
        if card:
            # CARD IS POPULATED
            card_submission = {
                'name': card.name,
                'year': card.year, 
                'set': card.set.value, 
                'is_cooperstown': None,                                 # DEPRECATED
                'is_super_season': None,                                # DEPRECATED
                'img_url': card.image.source.url,
                'img_name': card.image.source.path, 
                'is_all_star_game': None,                               # DEPRECATED
                'expansion': card.image.expansion,
                'stats_offset': card.chart_version,
                'set_num': card.image.set_number,
                'is_holiday': None,                                     # DEPRECATED
                'is_dark_mode': card.image.is_dark_mode,
                'is_rookie_season': None,                               # DEPRECATED
                'is_variable_spd_00_01': card.is_variable_speed_00_01, 
                'is_random': None,                                      # DEPRECATED
                'is_automated_image': card.image.source.is_automated, 
                'is_foil': None,                                        # DEPRECATED
                'is_stats_loaded_from_library': False,                  # DEPRECATED
                'is_img_loaded_from_library': False,                    # DEPRECATED
                'add_year_container': card.image.show_year_text,
                'ignore_showdown_library': None,                        # DEPRECATED
                'set_year_plus_one': card.image.add_one_to_set_year,
                'edition': card.image.edition,
                'hide_team_logo': card.image.hide_team_logo,
                'date_override': card.date_override,
                'era': card.era.value if card.era else None, 
                'image_parallel': card.image.parallel.value if card.image.parallel else None, 
                'bref_id': card.bref_id, 
                'team': card.team.value, 
                'data_source': card.stats_period.source, 
                'image_source': card.image.source.type.value, 
                'card_load_time': card.load_time, 
                'is_secondary_color': card.image.use_secondary_color, 
                'nickname_index': card.image.nickname_index, 
                'period': card.stats_period.type.value if card.stats_period else None, 
                'period_start_date': card.stats_period.start_date if card.stats_period else None,
                'period_end_date': card.stats_period.end_date if card.stats_period else None,
                'period_split': card.stats_period.split if card.stats_period else None,
                'is_multi_colored': card.image.is_multi_colored if card.image else None,
                'stat_highlights_type': card.image.stat_highlights_type.value if card.image else None,
                'glow_multiplier': card.image.glow_multiplier if card.image else None,
                'storage_path': card.image.storage_path if card.image else None,
                'thumbnail_storage_path': card.image.thumbnail_storage_path if card.image else None,
                'user_id': card.user_id if card.user_id else None,
                'card_result': self._serialize_card_result(card),
            }
        else:
            # NO CARD GENERATED
            card_submission = {
                'name': user_inputs.get('name', None),
                'year': user_inputs.get('year', None),
                'set': user_inputs.get('set', None),
                'user_id': user_inputs.get('user_id', None)
            }

        # ADD ADDITIONAL ATTRIBUTES
        for key, value in additional_attributes.items():
            if key in columns_not_on_card_object:
                card_submission[key] = value

        # ADD USER INPUTS AND VERSION
        card_submission['user_inputs'] = user_inputs_converted
        card_submission['version'] = __version__
        if client:
            card_submission.update(client.as_columns())
        if generation_source:
            card_submission['generation_source'] = generation_source

        # INSERT INTO THE DATABASE
        column_list = list(card_submission.keys())
        columns = ', '.join(column_list)
        placeholders = ', '.join(['%s'] * len(column_list))
        values = list(card_submission.values())
        sql = f"INSERT INTO internal.log_custom_card_bot ({columns}) VALUES ({placeholders}) RETURNING id"
        try:
            with self.connection.cursor() as cur:
                cur.execute(sql, values)
                row = cur.fetchone()
                self.connection.commit()
                return str(row[0]) if row else None
        except Exception as error:
            traceback.print_exc()
            print(f"Error logging card submission to DB: {error}")
            self.connection.rollback()
            return None

    def log_player_search(self, filters: dict, result_count: int, error: str = None, user_id: str = None, client: Optional[ClientContext] = None) -> None:
        """
        Store player search data in the log_player_search table.

        Args:
            filters: Search filters used.
            result_count: Number of results returned.
            error: Error message if any.
            user_id: Verified user ID from JWT, if authenticated.
        """

        if not self.connection:
            print("No database connection available for logging.")
            return

        sql = """
            INSERT INTO internal.log_player_search (filters, result_count, error, user_id, anon_id, session_id)
            VALUES (%s, %s, %s, %s, %s, %s)
        """
        client = client or EMPTY_CLIENT_CONTEXT
        try:
            with self.connection.cursor() as cur:
                cur.execute(sql, (json.dumps(filters), result_count, error, user_id, client.anon_id, client.session_id))
                self.connection.commit()
        except Exception as error:
            traceback.print_exc()
            print(f"Error logging player search to DB: {error}")
            self.connection.rollback()
            return None

    def log_card_image_generation(self, card_id: str, error: str = None, user_id: str = None, client: Optional[ClientContext] = None) -> None:
        """
        Store card image generation data in the log_card_image_generation table.

        Args:
            card_id: ID of the card.
            error: Error message if any.
            user_id: Verified user ID from JWT, if authenticated.
        """

        if not self.connection:
            print("No database connection available for logging.")
            return

        sql = """
            INSERT INTO internal.log_card_image_generation (card_id, error, user_id, anon_id, session_id)
            VALUES (%s, %s, %s, %s, %s)
        """
        client = client or EMPTY_CLIENT_CONTEXT
        try:
            with self.connection.cursor() as cur:
                cur.execute(sql, (card_id, error, user_id, client.anon_id, client.session_id))
                self.connection.commit()
        except Exception as error:
            traceback.print_exc()
            print(f"Error logging card image generation to DB: {error}")
            self.connection.rollback()
            return None

    def log_card_id_lookup(self, card_id: str, source: str, error: str = None, user_id: str = None, client: Optional[ClientContext] = None) -> None:
        """
        Store card ID lookup data in the log_card_id_lookup table.

        Args:
            card_id: ID of the card.
            source: Source of the lookup.
            error: Error message if any.
            user_id: Verified user ID from JWT, if authenticated.
        """
        self.log_card_id_lookups(card_ids=[card_id], source=source, error=error, user_id=user_id, client=client)

    def log_card_id_lookups(self, card_ids: List[str], source: str, error: str = None, user_id: str = None, client: Optional[ClientContext] = None) -> None:
        """Store one log_card_id_lookup row per card ID in a single commit. See `log_card_id_lookup`."""

        if not self.connection:
            print("No database connection available for logging.")
            return
        if not card_ids:
            return

        sql = """
            INSERT INTO internal.log_card_id_lookup (card_id, source, error, user_id, anon_id, session_id)
            VALUES (%s, %s, %s, %s, %s, %s)
        """
        client = client or EMPTY_CLIENT_CONTEXT
        try:
            with self.connection.cursor() as cur:
                cur.executemany(sql, [(card_id, source, error, user_id, client.anon_id, client.session_id) for card_id in card_ids])
                self.connection.commit()
        except Exception as error:
            traceback.print_exc()
            print(f"Error logging card ID lookup to DB: {error}")
            self.connection.rollback()
            return None

    def fetch_custom_card_history(self, user_ids: Optional[list[str]] = None, limit: int = 20, offset: int = 0) -> list[dict]:
        """
        Fetch custom card submission history from the log_custom_card_bot table.

        Args:
            user_ids: Optional list of user IDs to filter by.
            limit: Maximum number of records to return.
            offset: Number of records to skip.
        Returns:
            List of custom card submission records.
        """

        if not self.connection:
            print("No database connection available for fetching custom card history.")
            return []
        
        sql = """
            SELECT id, name, year, set, created_on, user_id, user_inputs, error_for_user,
                   storage_path, img_url, img_name, thumbnail_storage_path
            FROM internal.log_custom_card_bot
        """
        params = []
        if user_ids:
            sql += " WHERE user_id = ANY(%s)"
            params.append(user_ids)
        sql += " ORDER BY created_on DESC LIMIT %s OFFSET %s"
        params.extend([limit, offset])
        
        try:
            with self.connection.cursor() as cur:
                cur.execute(sql, params)
                rows = cur.fetchall()
                history = []
                for row in rows:
                    history.append({
                        'id': row[0],
                        'name': row[1],
                        'year': row[2],
                        'set': row[3],
                        'created_on': row[4].isoformat(),
                        'user_id': row[5],
                        'user_inputs': row[6],
                        'error_for_user': row[7],
                        'storage_path': row[8],
                        'img_url': row[9],
                        'img_name': row[10],
                        'thumbnail_storage_path': row[11]
                    })
                return history
        except Exception as error:
            traceback.print_exc()
            print(f"Error fetching custom card history from DB: {error}")
            return []

# ------------------------------------------------------------------------
# PLAYER SEASON STATS
# ------------------------------------------------------------------------

    def upsert_player_season_stats_row(self, cursor, data:dict, conflict_strategy:str = "do_nothing") -> None:
        """Upsert record into stats archive. 
        Insert record if it does not exist, otherwise update the row's `stats` and `modified_date` values

        Args:
          cursor: psycopg Cursor object.
          data: data to store.
          conflict_strategy: "do_nothing", "update_all_columns", "update_all_exclude_stats", "update_stats_only"
        
        Returns:
          None
        """
        columns = data.keys()
        values = data.values()
        match conflict_strategy:
            case "do_nothing":
                insert_statement = '''
                    INSERT INTO player_season_stats (%s) VALUES %s
                    ON CONFLICT (id) DO NOTHING
                '''
            case "update_all_columns":
                insert_statement = '''
                    INSERT INTO player_season_stats (%s) VALUES %s
                    ON CONFLICT (id) DO UPDATE SET
                    (
                        year, historical_date, name, bref_id, mlb_id,
                        player_type, player_type_override, is_two_way,
                        primary_positions, secondary_positions,
                        g, gs, pa, ip, war,
                        lg_id, team_id, team_id_list, team_games_played_dict, team_override,
                        modified_date, stats, stats_modified_date
                    ) =
                    (
                        EXCLUDED.year, EXCLUDED.historical_date, EXCLUDED.name, EXCLUDED.bref_id, EXCLUDED.mlb_id,
                        EXCLUDED.player_type, EXCLUDED.player_type_override, EXCLUDED.is_two_way,
                        EXCLUDED.primary_positions, EXCLUDED.secondary_positions,
                        EXCLUDED.g, EXCLUDED.gs, EXCLUDED.pa, EXCLUDED.ip, EXCLUDED.war,
                        EXCLUDED.lg_id, EXCLUDED.team_id, EXCLUDED.team_id_list, EXCLUDED.team_games_played_dict, EXCLUDED.team_override,
                        NOW(), EXCLUDED.stats, NOW()
                    )
                '''
            case "update_all_exclude_stats":
                insert_statement = '''
                    INSERT INTO player_season_stats (%s) VALUES %s
                    ON CONFLICT (id) DO UPDATE SET
                    (
                        year, historical_date, name, bref_id, mlb_id,
                        player_type, player_type_override, is_two_way,
                        primary_positions, secondary_positions,
                        g, gs, pa, ip, war,
                        lg_id, team_id, team_id_list, team_games_played_dict, team_override,
                        modified_date
                    ) =
                    (
                        EXCLUDED.year, EXCLUDED.historical_date, EXCLUDED.name, EXCLUDED.bref_id, EXCLUDED.mlb_id,
                        EXCLUDED.player_type, EXCLUDED.player_type_override, EXCLUDED.is_two_way,
                        EXCLUDED.primary_positions, EXCLUDED.secondary_positions,
                        EXCLUDED.g, EXCLUDED.gs, EXCLUDED.pa, EXCLUDED.ip, EXCLUDED.war,
                        EXCLUDED.lg_id, EXCLUDED.team_id, EXCLUDED.team_id_list, EXCLUDED.team_games_played_dict, EXCLUDED.team_override,
                        NOW()
                    )
                '''
            case "update_stats_only":
                insert_statement = '''
                    INSERT INTO player_season_stats (%s) VALUES %s
                    ON CONFLICT (id) DO UPDATE SET
                    (stats_modified_date, stats) = (NOW(), EXCLUDED.stats)
                '''
        try:
            cursor.execute(insert_statement, (AsIs(','.join(columns)), tuple(values)))
        except Exception as e:
            print(f"ERROR upserting stats archive row for id {data.get('id')}: {e}")
            pass
        
    def upload_to_card_data(self, showdown_cards: list[ShowdownPlayerCard], batch_size: int = 1000) -> None:
        """Upload showdown cards to PostgreSQL database
        
        Args:
            showdown_cards: List of ShowdownPlayerCard objects to upload.
            batch_size: Number of cards to upload in each batch.
        
        Returns:
            None
        """
        
        print("UPLOADING TO DATABASE...")
        if self.connection is None:
            print("ERROR: NO CONNECTION TO DB")
            return
        
        rows = []
        for showdown in showdown_cards:
            card_data = showdown.as_json()

            # Clean up the data for JSON storage
            player_id = self._dim_card_player_id(showdown)
            card_data['player_id'] = player_id
            card_data['name'] = unidecode(card_data['name'])
            card_data['id'] = "-".join([player_id, showdown.set.value])

            rows.append((card_data['id'], card_data['player_id'], showdown.set.value, showdown.version, card_data))

        self.upsert_dim_card_rows(rows, batch_size=batch_size)

    def upsert_dim_card_rows(self, rows: list[tuple[str, str, str, str, dict]], batch_size: int = 1000) -> None:
        """Insert or replace dim_card rows, bumping `modified_date` so the next card_bot refresh picks them up.

        Args:
            rows: (id, player_id, showdown_set, version, card_data) tuples, e.g. from `upload_to_card_data` or
                copied from another environment's dim_card.
            batch_size: Rows written (and committed) per statement.
        """
        if self.connection is None:
            print("ERROR: NO CONNECTION TO DB")
            return

        # ENSURE TABLE IS ALREADY BUILT
        self.create_dim_card_table()

        cursor = self.connection.cursor()
        try:
            total_rows = len(rows)
            total_batches = (total_rows + batch_size - 1) // batch_size
            for i in range(0, total_rows, batch_size):
                batch = rows[i:i + batch_size]
                print(f"Uploading batch {(i // batch_size) + 1}/{total_batches} ({len(batch)} cards)...")
                execute_values(
                    cursor,
                    """
                        INSERT INTO internal.dim_card (id, player_id, showdown_set, version, card_data)
                        VALUES %s
                        ON CONFLICT (id)
                        DO UPDATE SET
                            version = EXCLUDED.version,
                            card_data = EXCLUDED.card_data,
                            modified_date = NOW()
                    """,
                    batch,
                    template=None,
                    page_size=batch_size,
                )
                self.connection.commit()
                print(f"  ✓ Uploaded {len(batch)} cards")

            print(f"✓ Successfully uploaded {total_rows} showdown cards to database")

        except Exception as e:
            print(f"ERROR uploading to database: {e}")
            self.connection.rollback()
            raise
        finally:
            cursor.close()

    def backfill_variable_speed_variants(self, batch_size: int = 500, limit: Optional[int] = None) -> int:
        """Add `variable_speed_variant` to archived 2000/2001 hitters built before it existed.
        Only speed and the speed points are computed (no chart rebuild), and `modified_date` is bumped
        so the next incremental card_bot refresh fills its variable speed columns.

        Args:
            batch_size: Cards loaded and updated per batch.
            limit: Optional cap on the number of cards processed.

        Returns:
            Number of cards updated.
        """
        if self.connection is None:
            print("ERROR: NO CONNECTION TO DB")
            return 0

        # LARGE UI-ONLY KEYS AREN'T NEEDED TO PRICE SPEED. THE UPDATE MERGES SERVER-SIDE, SO THEY'RE KEPT
        unused_keys = [key for key in CARD_DATA_DIAGNOSTIC_KEYS if key != 'points_breakdown']
        select_query = sql.SQL("""
            SELECT id, card_data - %s::text[] AS card_data
            FROM internal.dim_card
            WHERE showdown_set IN ('2000', '2001')
                AND card_data->'chart'->>'is_pitcher' = 'false'
                AND NOT card_data ? %s
                AND id > %s
            ORDER BY id
            LIMIT %s
        """)
        update_query = """
            UPDATE internal.dim_card AS d
            SET card_data = d.card_data || jsonb_build_object(%s, v.variant::jsonb), modified_date = NOW()
            FROM (VALUES %%s) AS v(id, variant)
            WHERE d.id = v.id
        """

        updated_count, last_id, failed_ids = 0, '', []
        while limit is None or updated_count + len(failed_ids) < limit:
            batch_limit = batch_size if limit is None else min(batch_size, limit - updated_count - len(failed_ids))
            rows = self.execute_query(query=select_query, filter_values=(unused_keys, VariableSpeedVariant.CARD_DATA_KEY, last_id, batch_limit)) or []
            if not rows:
                break
            last_id = rows[-1]['id']

            updates = []
            for row in rows:
                try:
                    variant = ShowdownPlayerCard(**row['card_data']).calculate_variable_speed_variant()
                except Exception:
                    traceback.print_exc()
                    variant = None
                if variant is None:
                    failed_ids.append(row['id'])
                    continue
                updates.append((row['id'], extras.Json(variant.model_dump(mode='json'))))

            if updates:
                with self.connection.cursor() as cursor:
                    execute_values(cursor, cursor.mogrify(update_query, (VariableSpeedVariant.CARD_DATA_KEY,)).decode(), updates, page_size=batch_size)
                self.connection.commit()
            updated_count += len(updates)
            print(f"  ✓ Added variable speed to {updated_count} cards (through {last_id})")

        if failed_ids:
            print(f"Could not compute variable speed for {len(failed_ids)} cards: {', '.join(failed_ids[:20])}{' ...' if len(failed_ids) > 20 else ''}")
        return updated_count

    @classmethod
    def _dim_card_player_id(cls, showdown: ShowdownPlayerCard) -> str:
        """dim_card.player_id for a card (matches player_season_stats.id, which card_bot uses as its id).
        A two-way card is its hitting side's id plus TwoWayCardId.TWO_WAY_SUFFIX, so it gets its own row."""
        bref_or_mlb_id = str(showdown.mlb_id) if showdown.mlb_id else showdown.bref_id
        if showdown.is_two_way:
            type_suffix = TwoWayCardId.TWO_WAY_SUFFIX
        else:
            type_suffix = f'({showdown.player_type_override.value})' if showdown.player_type_override else None
        id_fields = [field for field in [showdown.year, bref_or_mlb_id, type_suffix] if field is not None]
        return "-".join(id_fields).lower()

    @classmethod
    def dim_card_id(cls, showdown: ShowdownPlayerCard) -> str:
        """dim_card.id for a card - what `/cards/card` looks up. Differs from `ShowdownPlayerCard.id`."""
        return f"{cls._dim_card_player_id(showdown)}-{showdown.set.value}"

    def delete_superseded_card_versions(self, showdown_cards: list[ShowdownPlayerCard]) -> None:
        """Remove older-version card_bot rows for the given cards' player/set. dim_card holds one row
        per card id (the upsert overwrites its version), but card_bot keys on version, so a rebuild
        under a newer card version would otherwise leave the old row alongside the new one."""
        self.delete_superseded_card_bot_rows([(self._dim_card_player_id(card), card.set.value, card.version) for card in showdown_cards])

    def delete_superseded_card_bot_rows(self, card_keys: list[tuple[str, str, str]]) -> None:
        """Remove card_bot rows for these cards that are on another version (see `delete_superseded_card_versions`).

        Args:
            card_keys: (dim_card player_id, showdown_set, version) of each card just written.
        """
        if self.connection is None or not card_keys:
            return
        two_way_suffix, pitcher_suffix = f"-{TwoWayCardId.TWO_WAY_SUFFIX}", f"-{TwoWayCardId.PITCHER_SUFFIX}"
        keys: set[tuple[str, str, str]] = set()
        for player_id, showdown_set, version in card_keys:
            keys.add((player_id, showdown_set, version))
            # A TWO-WAY CARD'S PITCHING ROW (SEE build_card_bot_view)
            if player_id.endswith(two_way_suffix):
                keys.add((player_id + pitcher_suffix, showdown_set, version))

        # EXACT ID MATCHES IN BATCHES, SO THE (id, showdown_set, showdown_bot_version) INDEX IS USED
        # AND A LARGE TARGETED REBUILD STAYS UNDER THE STATEMENT TIMEOUT
        key_list, batch_size, removed = list(keys), 1000, 0
        with self.connection.cursor() as cursor:
            for start in range(0, len(key_list), batch_size):
                batch = key_list[start:start + batch_size]
                execute_values(cursor, """
                    DELETE FROM card_bot b
                    USING (VALUES %s) AS k(id, showdown_set, version)
                    WHERE b.id = k.id AND b.showdown_set = k.showdown_set AND b.showdown_bot_version <> k.version
                """, batch, page_size=len(batch))
                removed += max(cursor.rowcount, 0)
        print(f"✓ Removed {removed} superseded card_bot rows")

    # Rate stats: averaged across years (rates don't compound). Everything else is a counting stat and is summed.
    _RATE_STAT_NAMES = [
        'batting_avg', 'onbase_perc', 'slugging_perc', 'onbase_plus_slugging',
        'onbase_plus_slugging_plus', 'wRcPlus', 'earned_run_avg', 'whip', 'K/9', 'sprint_speed',
    ]

    def get_season_stat_ranges(self, seasons: int | list[int], player_type: str, pitcher_role: str | None = None) -> dict[str, dict[str, float]]:
        """Fetch min and max values for key stats for given season(s) and player type. Used for percentiles in the frontend.

        For a single season, returns the pre-computed per-year ranges directly.
        For multiple seasons, aggregates across years:
          - Rate stats (BA, OBP, SLG, ERA, etc.): weighted average by sample_size
          - Counting stats (HR, BB, SO, etc.): sum of min/max, matching how multi-year cards sum stats

        pitcher_role: 'SP' or 'RP' (only applies when player_type='PITCHER'). None returns all pitchers combined.
        """
        if self.connection is None:
            print("ERROR: NO CONNECTION TO DB")
            return {}

        if isinstance(seasons, int):
            seasons = [seasons]

        cursor = self.connection.cursor()
        try:
            if len(seasons) == 1:
                query = """
                    SELECT stat_name, stat_min, stat_max
                    FROM internal.dim_season_stat_ranges
                    WHERE year = %s
                        AND player_type = %s
                        AND (pitcher_role = %s OR %s IS NULL)
                """
                cursor.execute(query, (seasons[0], player_type, pitcher_role, pitcher_role))
            else:
                query = """
                    SELECT
                        stat_name,
                        CASE WHEN stat_name = ANY(%s)
                             THEN SUM(stat_min * sample_size) / NULLIF(SUM(sample_size), 0)
                             ELSE SUM(stat_min)
                        END AS stat_min,
                        CASE WHEN stat_name = ANY(%s)
                             THEN SUM(stat_max * sample_size) / NULLIF(SUM(sample_size), 0)
                             ELSE SUM(stat_max)
                        END AS stat_max
                    FROM internal.dim_season_stat_ranges
                    WHERE year = ANY(%s)
                        AND player_type = %s
                        AND (pitcher_role = %s OR %s IS NULL)
                    GROUP BY stat_name
                """
                cursor.execute(query, (
                    self._RATE_STAT_NAMES, self._RATE_STAT_NAMES,
                    seasons, player_type, pitcher_role, pitcher_role,
                ))

            results = cursor.fetchall()
            return {
                row[0]: {
                    'min': float(row[1]) if row[1] is not None else None,
                    'max': float(row[2]) if row[2] is not None else None,
                }
                for row in results
            }
        except Exception as e:
            print(f"ERROR fetching season stat ranges: {e}")
            return {}
        finally:
            cursor.close()

# ------------------------------------------------------------------------
# STATUSES
# ------------------------------------------------------------------------

    def update_feature_status(self, feature_name:str, is_disabled:bool, message:str=None) -> bool:
        """Update the status of a feature in the feature_status table.
        
        Args:
            feature_name: Name of the feature to update.
            is_disabled: New status of the feature (True for disabled, False for enabled).
            message: Optional message associated with the status update.

        Returns:
            bool: True if the update was successful, False otherwise.
        """
        if self.connection is None:
            print("ERROR: NO CONNECTION TO DB")
            return False

        cursor = self.connection.cursor()

        # CHECK IF TABLE EXISTS
        table_check_query = """
            SELECT EXISTS (
                SELECT FROM information_schema.tables
                WHERE table_name = 'feature_status'
            );
        """
        cursor.execute(table_check_query)
        table_exists = cursor.fetchone()[0]
        if not table_exists:
            create_table_query = """
                CREATE TABLE feature_status (
                    feature_name VARCHAR(100) PRIMARY KEY,
                    is_disabled BOOLEAN NOT NULL,
                    message TEXT,
                    updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
                );
            """
            cursor.execute(create_table_query)
            self.connection.commit()

        try:
            update_query = """
                INSERT INTO feature_status (feature_name, is_disabled, message, updated_at)
                VALUES (%s, %s, %s, NOW())
                ON CONFLICT (feature_name) DO UPDATE SET
                    is_disabled = EXCLUDED.is_disabled,
                    message = EXCLUDED.message,
                    updated_at = NOW()
            """
            cursor.execute(update_query, (feature_name, is_disabled, message))
            self.connection.commit()
            return cursor.rowcount > 0

        except Exception as e:
            print(f"ERROR updating feature status: {e}")
            self.connection.rollback()
            return False
        finally:
            cursor.close()

    def get_feature_statuses(self) -> dict[str, dict[str, any]]:
        """Check the status of features in the feature_status table.
        Used to show users if certain features are disabled.
        
        Returns:
            dict: A dictionary with feature names as keys and their status info as values.
        """
        if self.connection is None:
            print("ERROR: NO CONNECTION TO DB")
            return {}

        cursor = self.connection.cursor()

        try:
            query = """
                SELECT feature_name, is_disabled, message, updated_at AT TIME ZONE 'UTC' AT TIME ZONE 'America/New_York' as updated_at
                FROM feature_status
                WHERE is_disabled
            """
            cursor.execute(query)
            results = cursor.fetchall()

            # Map results to a dictionary
            feature_statuses = {
                row[0]: {
                    'name': row[0],
                    'is_disabled': row[1],
                    'message': row[2],
                    'updated_at': row[3]
                }
                for row in results
            }
            return feature_statuses

        except Exception as e:
            print(f"ERROR checking feature statuses: {e}")
            return {}
        finally:
            cursor.close()

# ------------------------------------------------------------------------
# TRENDS
# ------------------------------------------------------------------------

    def fetch_total_card_count(self) -> int:
        """Fetch total count of cards in the database with support for lists and min/max filtering."""

        sql_query = sql.SQL("""
            SELECT COUNT(*) AS total_count
            FROM internal.log_custom_card_bot
            WHERE length(coalesce(error, '')) = 0
        """)
        raw_data = self.execute_query(query=sql_query)
        if len(raw_data) == 0:
            return 0
        return raw_data[0].get('total_count', 0)

    def fetch_trending_cards(self, set:str, limit:int=10) -> list[dict]:
        """Fetch trending cards from the card_trending table.
        
        Args:
            set: The showdown set to filter trending cards by.
            limit: Number of trending cards to fetch.
        
        Returns:
            List of trending cards as dictionaries.
        """
        sql_query = sql.SQL("""
            SELECT 
                player_id, views_this_week, views_last_week, 
                wow_change, wow_percent, trending_score, 
                card_data, showdown_set, version, 
                card_modified_date, trends_calculated_date
            FROM public.card_trending
            WHERE showdown_set = %s
            ORDER BY trends_calculated_date DESC, trending_score DESC
            LIMIT %s
        """)
        raw_data = self.execute_query(query=sql_query, filter_values=(set, limit))
        return raw_data

    def fetch_popular_cards(self, set:str, limit:int=10) -> list[dict]:
        """Fetch all-time popular cards from the card_popular table.
        
        Args:
            set: The showdown set to filter popular cards by.
            limit: Number of popular cards to fetch.
        
        Returns:
            List of popular cards as dictionaries.
        """
        sql_query = sql.SQL("""
            SELECT *
            FROM public.card_popularity_all_time
            WHERE showdown_set = %s
            ORDER BY last_refreshed DESC, num_creations DESC
            LIMIT %s
        """)
        raw_data = self.execute_query(query=sql_query, filter_values=(set, limit))
        return raw_data

    def fetch_latest_spotlight_cards(self, set:str, limit:int=4) -> list[dict]:
        """Fetch latest spotlight cards from the card_spotlight table.

        Only rows from the newest publish are returned, so a spotlight with fewer
        cards than `limit` never backfills with cards from an older spotlight.
        Every row in one publish shares a timestamp (one insert transaction).

        Args:
            set: The showdown set to filter spotlight cards by.
            limit: Number of spotlight cards to fetch.

        Returns:
            List of spotlight cards as dictionaries.
        """

        sql_query = sql.SQL("""
            SELECT *
            FROM public.card_spotlight
            WHERE showdown_set = %s
              AND spotlight_published_date = (
                  SELECT MAX(spotlight_published_date)
                  FROM public.card_spotlight
                  WHERE showdown_set = %s
              )
            ORDER BY sort_index
            LIMIT %s
        """)
        raw_data = self.execute_query(query=sql_query, filter_values=(set, set, limit))
        return raw_data

    def fetch_card_of_the_day(self, set:str) -> dict[str, any]:
        """Fetch the current Card of the Day from the card_of_the_day table.
        
        Returns:
            Dictionary representing the Card of the Day.
        """

        sql_query = sql.SQL("""
            SELECT *
            FROM public.card_of_the_day
            WHERE showdown_set = %s
            ORDER BY last_refreshed DESC
            LIMIT 1
        """)
        raw_data = self.execute_query(query=sql_query, filter_values=(set,))
        if len(raw_data) == 0:
            return {}
        return raw_data[0]

    def refresh_all_trends(self) -> None:
        """Refresh all trend-related tables and materialized views."""
        print("Refreshing trending cards...")
        self.refresh_trending_cards()
        print("✓ Trending cards refreshed.")
        self.refresh_all_time_cards()
        print("✓ All-time cards refreshed.")

    def refresh_trending_cards(self) -> None:
        """
        Build or refresh the trending_cards table. Inserts the top 10 trending cards based on views in the last week.
        Duplicates across each showdown set.
        """

        if not self.connection:
            print("No database connection available for refreshing trending cards.")
            return

        cursor = self.connection.cursor()

        # CREATE TABLE IF NOT EXISTS
        create_table_sql = '''
            CREATE TABLE IF NOT EXISTS public.card_trending (
                player_id VARCHAR(50),
                views_this_week INT,
                views_last_week INT,
                wow_change INT,
                wow_percent FLOAT,
                trending_score FLOAT,
                card_data JSONB,
                showdown_set VARCHAR(50),
                version VARCHAR(50),
                card_modified_date TIMESTAMP WITHOUT TIME ZONE,
                trends_calculated_date TIMESTAMP WITHOUT TIME ZONE
            );
        '''
        create_index_sql = '''
            CREATE UNIQUE INDEX IF NOT EXISTS idx_card_trending_player_set
            ON public.card_trending (player_id, showdown_set, trends_calculated_date);
        '''
        try:
            cursor.execute(create_table_sql)
            cursor.execute(create_index_sql)
            self.connection.commit()
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"ERROR creating trending_cards table: {e}")
            return
        finally:
            cursor.close()

        new_trending_cards_sql = '''
            WITH 

            dates AS (

                SELECT distinct
                    max(created_on)::date as current_week_end,
                    max(created_on)::date - interval '7 day' as current_week_start,
                    max(created_on)::date - interval '14 day' as last_week_start
                FROM internal.log_custom_card_bot
            ),

            current_week AS (
                SELECT 
                    year || '-' || bref_id as player_id,
                    max(name) as name,
                    COUNT(*) as views_this_week
                FROM internal.log_custom_card_bot, dates
                WHERE created_on >= current_week_start 
                and error is null 
                and bref_id is not null
                and left(bref_id, 5) <> 'fict_' -- FICTIONAL PLAYERS HAVE NO CARD TO JOIN TO
                and created_on <= current_week_end
                and length(year) = 4
                GROUP BY 1
            ),

            last_week AS (

                SELECT 
                    year || '-' || bref_id as player_id,
                    COUNT(*) as views_last_week
                FROM internal.log_custom_card_bot, dates
                WHERE created_on >= last_week_start
                AND created_on < current_week_start
                and error is null and bref_id is not null
                and left(bref_id, 5) <> 'fict_' -- FICTIONAL PLAYERS HAVE NO CARD TO JOIN TO
                and length(year) = 4
                GROUP BY 1

            ),

            wow AS (

                SELECT 
                    c.player_id,
                    c.views_this_week,
                    COALESCE(l.views_last_week, 0) as views_last_week,
                    
                    -- Week-over-week change
                    c.views_this_week - COALESCE(l.views_last_week, 0) as wow_change,
                    
                    -- Percent change (handle division by zero)
                    CASE 
                        WHEN COALESCE(l.views_last_week, 0) = 0 THEN 100.0
                        ELSE ((c.views_this_week - l.views_last_week)::FLOAT / l.views_last_week * 100)
                    END as wow_percent,
                    
                    -- Trending score: prioritize growth + absolute volume
                    (
                        (c.views_this_week * 0.7) + 
                        ((c.views_this_week - COALESCE(l.views_last_week, 0)) * 2.0)
                    )
                    -- REMOVE WEIRD CASES
                    * (case when l.views_last_week < 5 and c.views_this_week > 30 then 0.25 else 1.0 end) as trending_score
                    
                FROM current_week c
                LEFT JOIN last_week l ON c.player_id = l.player_id
                WHERE c.views_this_week >= 5  -- Minimum threshold to avoid noise
                and l.views_last_week >= 1
                ORDER BY trending_score desc
                LIMIT 10
            )
            
            select
                wow.*,
                dc.card_data,
                dc.showdown_set,
                dc.version,
                dc.modified_date as card_modified_date,
                now() as trends_calculated_date
            from wow
            left join internal.dim_card dc on wow.player_id = dc.player_id
        '''
        try:
            new_trending_cards = self.execute_query(query=new_trending_cards_sql)
        except Exception as e:
            print(f"ERROR fetching new trending cards: {e}")
            return
        
        # INSERT NEW RECORDS
        insert_sql = '''
            INSERT INTO public.card_trending (
                player_id, views_this_week, views_last_week, 
                wow_change, wow_percent, trending_score, 
                card_data, showdown_set, version, 
                card_modified_date, trends_calculated_date
            ) VALUES %s
        '''
        insert_values = []
        for card in new_trending_cards:
            insert_values.append((
                card['player_id'],
                card['views_this_week'],
                card['views_last_week'],
                card['wow_change'],
                card['wow_percent'],
                card['trending_score'],
                card['card_data'],
                card['showdown_set'],
                card['version'],
                card['card_modified_date'],
                card['trends_calculated_date']
            ))
        try:
            cursor = self.connection.cursor()
            execute_values(cursor, insert_sql, insert_values)
            self.connection.commit()
            cursor.close()
        except Exception as e:
            print(f"ERROR inserting new trending cards: {e}")

    def refresh_all_time_cards(self) -> None:
        """Refresh all-time cards materialized view."""

        # CHECK CONNECTION
        if not self.connection:
            print("No database connection available for refreshing all-time cards.")
            return

        # CHECK IF VIEW EXISTS
        check_view_sql = '''
            SELECT EXISTS (
                SELECT 1
                FROM pg_matviews
                WHERE matviewname = 'card_popularity_all_time'
            );
        '''
        cursor = self.connection.cursor()
        cursor.execute(check_view_sql)
        view_exists = cursor.fetchone()[0]

        if not view_exists:
            print("All-time cards materialized view does not exist. Creating it now...")
            create_view_sql = '''
                CREATE MATERIALIZED VIEW public.card_popularity_all_time AS
                with

                most_common_creations as (

                    select
                        year || '-' || bref_id as player_id,
                        bref_id,
                        min(created_on) as first_date,
                        max(created_on) as last_date,
                        count(*) as num_creations
                    from internal.log_custom_card_bot
                    where bref_id is not null
                    and left(bref_id, 5) <> 'fict_' -- FICTIONAL PLAYERS HAVE NO CARD TO JOIN TO
                    and length(coalesce(error, '')) = 0
                    group by 1,2
                    order by count(*) desc 
                    limit 100

                ),

                add_cards as (

                    select
                        cnt.*,
                        dc.card_data,
                        dc.showdown_set,
                        dc.version,
                        dc.modified_date as card_modified_date,
                        now() as last_refreshed
                    from most_common_creations as cnt
                    left join internal.dim_card as dc
                        on cnt.player_id = dc.player_id

                )

                select *
                from add_cards;
            '''
            try:
                cursor.execute(create_view_sql)
                self.connection.commit()
                print("✓ All-time cards materialized view created.")
            except Exception as e:
                print(f"ERROR creating all-time cards materialized view: {e}")
                self.connection.rollback()
                return
            finally:
                cursor.close()

        else:
            print("Refreshing all-time cards...")
            refresh_sql = '''
                REFRESH MATERIALIZED VIEW public.card_popularity_all_time;
            '''
            try:
                cursor = self.connection.cursor()
                cursor.execute(refresh_sql)
                self.connection.commit()
                cursor.close()
                print("✓ All-time cards refreshed.")
            except Exception as e:
                print(f"ERROR refreshing all-time cards: {e}")

    def publish_new_spotlight(self, player_ids: list[str], message: str) -> None:
        """Publish new spotlight cards to the spotlight table.
        
        Args:
            player_ids: List of player IDs to spotlight.
            message: Message or reason for spotlighting the cards.
        
        Returns:
            None
        """
        if not self.connection:
            print("No database connection available for publishing spotlight cards.")
            return
        
        cursor = self.connection.cursor()
        
        # CREATE TABLE IF NOT EXISTS
        create_table_sql = '''
            CREATE TABLE IF NOT EXISTS public.card_spotlight (
                player_id VARCHAR(50),
                card_data JSONB,
                sort_index INT,
                spotlight_reason TEXT,
                showdown_set VARCHAR(50),
                version VARCHAR(50),
                card_modified_date TIMESTAMP WITHOUT TIME ZONE,
                spotlight_published_date TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
            );
        '''
        create_index_sql = '''
            CREATE INDEX IF NOT EXISTS card_spotlight_published_date_idx
            ON public.card_spotlight (showdown_set, spotlight_published_date DESC);
        '''
        try:
            cursor.execute(create_table_sql)
            cursor.execute(create_index_sql)
            self.connection.commit()
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"ERROR creating spotlight table: {e}")
            return
        finally:
            cursor.close()

        # FETCH CARD DATA FOR PLAYER IDS
        format_strings = ','.join(['%s'] * len(player_ids))
        fetch_cards_sql = f'''
            SELECT 
                player_id,
                card_data,
                showdown_set,
                version,
                modified_date as card_modified_date
            FROM internal.dim_card
            WHERE player_id IN ({format_strings})
        '''
        try:
            cards_data = self.execute_query(query=fetch_cards_sql, filter_values=tuple(player_ids))
        except Exception as e:
            print(f"ERROR fetching spotlight card data: {e}")
            return
        
        # INSERT NEW SPOTLIGHT RECORDS
        insert_sql = '''
            INSERT INTO public.card_spotlight (
                player_id, card_data, sort_index, spotlight_reason, showdown_set, version, card_modified_date
            ) VALUES %s
        '''
        insert_values = []
        for card in cards_data:
            sort_index = player_ids.index(card['player_id']) if card['player_id'] in player_ids else len(player_ids)
            insert_values.append((
                card['player_id'],
                card['card_data'],
                sort_index,
                message,
                card['showdown_set'],
                card['version'],
                card['card_modified_date']
            ))
        try:
            cursor = self.connection.cursor()
            execute_values(cursor, insert_sql, insert_values)
            self.connection.commit()
            cursor.close()
            print(f"✓ Published {len(insert_values)} spotlight cards.")
        except Exception as e:
            print(f"ERROR inserting spotlight cards: {e}")

    def refresh_card_of_the_day(self) -> None:
        """Refresh the card_of_the_day materialized view."""
        
        if not self.connection:
            print("No database connection available for refreshing card of the day.")
            return

        # CREATE TABLE IF IT DOESN'T EXIST
        create_table_sql = '''
            CREATE TABLE IF NOT EXISTS public.card_of_the_day (
                card_date DATE,
                player_id VARCHAR(50),
                card_data JSONB,
                showdown_set VARCHAR(50),
                version VARCHAR(50),
                card_modified_date TIMESTAMP WITHOUT TIME ZONE,
                last_refreshed TIMESTAMP WITHOUT TIME ZONE
            );
        '''
        index_sql = '''
            CREATE INDEX IF NOT EXISTS card_of_the_day_last_refreshed_idx
            ON public.card_of_the_day (last_refreshed DESC, showdown_set);
        '''
        # CREATE A VIEW FOR THE SQL LOGIC
        random_card_view = '''
            CREATE OR REPLACE VIEW internal.dim_random_card as (
                with 

                selected_id as (

                    select
                        year || '-' || player_id as player_id
                    from internal.dim_auto_image
                    where 
                        (year || '-' || player_id) not in (
                            select player_id
                            from public.card_of_the_day
                            where card_date >= current_date - interval '90 day'
                        ) and (year || '-' || player_id) in (
                            select player_id from internal.dim_card
                        )
                    order by random()
                    limit 1

                ),

                cards as (

                    select 
                        player_id,
                        card_data,
                        showdown_set,
                        version,
                        modified_date
                    from internal.dim_card
                    where player_id = (select * from selected_id)

                )

                select *
                from cards
            );
        '''
        cursor = self.connection.cursor()
        try:
            cursor.execute(create_table_sql)
            cursor.execute(index_sql)
            cursor.execute(random_card_view)
            self.connection.commit()
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"ERROR creating card_of_the_day table: {e}")
            cursor.close()
            return
        
        # REFRESH LOGIC: Pick a random card from the dim_card table for today
        refresh_sql = '''
            SELECT 
                player_id,
                card_data,
                showdown_set,
                version,
                modified_date
            FROM internal.dim_random_card;
        '''
        try:
            card_data = self.execute_query(query=refresh_sql)
        except Exception as e:
            print(f"ERROR fetching card of the day data: {e}")
            cursor.close()
            return
        
        if len(card_data) == 0:
            print("No new card found for card of the day.")
            cursor.close()
            return
        
        insert_sql = '''
            INSERT INTO public.card_of_the_day (
                card_date, player_id, card_data, showdown_set, version, card_modified_date, last_refreshed
            ) VALUES (%s, %s, %s, %s, %s, %s, NOW())
        '''
        try:
            for card in card_data:
                cursor.execute(insert_sql, (
                    datetime.now().date(),
                    card['player_id'],
                    card['card_data'],
                    card['showdown_set'],
                    card['version'],
                    card['modified_date']
                ))
            self.connection.commit()
            card_player_name = card_data[0]['card_data'].get('name', 'Unknown Player')
            card_player_year = card_data[0]['card_data'].get('year', 'Unknown Year')
            print(f"✓ Card of the day refreshed: {card_player_name} ({card_player_year})")
        except Exception as e:
            print(f"ERROR inserting card of the day: {e}")
            self.connection.rollback()
        finally:
            cursor.close()

# ------------------------------------------------------------------------
# WBC
# ------------------------------------------------------------------------

    def store_wbc_roster_history(self, wbc_players: list[dict]) -> None:
        """Store WBC player list by year in the database. Used for reference when users create WBC cards.
        
        Args:
            wbc_players: List of dictionaries containing WBC player information. Each dictionary is a row in the DB.
        
        Returns:
            None
        """
        if self.connection is None:
            print("ERROR: NO CONNECTION TO DB")
            return
        
        print(f"Storing {len(wbc_players)} WBC players in the database...")
        cursor = self.connection.cursor()

        # CREATE TABLE IF NOT EXISTS
        create_table_sql = '''
            CREATE TABLE IF NOT EXISTS internal.dim_wbc_roster_history (
                id VARCHAR(255) PRIMARY KEY,
                player_id VARCHAR(50),
                full_name VARCHAR(255),
                position VARCHAR(50),
                team_id VARCHAR(50),
                team VARCHAR(50),
                season INT,
                modified_date TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
            );
        '''
        index_sql = '''
            CREATE INDEX IF NOT EXISTS idx_wbc_roster_history_player_season
            ON internal.dim_wbc_roster_history (player_id, season);
        '''
        try:
            cursor.execute(create_table_sql)
            cursor.execute(index_sql)
            self.connection.commit()
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"ERROR creating wbc_roster_history table: {e}")
            return

        # UPSERT PLAYERS
        upsert_sql = '''
            INSERT INTO internal.dim_wbc_roster_history (id, player_id, full_name, position, team_id, team, season, modified_date)
            VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (id) DO UPDATE SET
                full_name = EXCLUDED.full_name,
                position = EXCLUDED.position,
                team_id = EXCLUDED.team_id,
                team = EXCLUDED.team,
                season = EXCLUDED.season,
                modified_date = NOW()
        '''
        try:
            for player in wbc_players:
                cursor.execute(upsert_sql, (
                    f"{player['player_id']}-{player['season']}",
                    player['player_id'],
                    player['full_name'],
                    player['position'],
                    player['team_id'],
                    player['team'],
                    player['season']
                ))
            self.connection.commit()
            print(f"✓ Successfully stored {len(wbc_players)} WBC players in the database.")
        except Exception as e:
            print(f"ERROR upserting WBC players: {e}")
            self.connection.rollback()
        finally:
            cursor.close()

    def build_wbc_card_table(self, wbc_rosters: List[WbcShowdownCardRecord]) -> None:
        """Build the public.card_wbc table if it doesn't exist. This table is used to store generated WBC cards for users to view without needing to regenerate them every time."""

        if self.connection is None:
            print("ERROR: NO CONNECTION TO DB")
            return
        
        cursor = self.connection.cursor()
        # CREATE TABLE IF NOT EXISTS
        create_table_sql = '''
            CREATE TABLE IF NOT EXISTS public.card_wbc (
                id VARCHAR(255) PRIMARY KEY,

                -- WBC ROSTER
                name VARCHAR(255),
                position VARCHAR(50),
                wbc_season INT,
                wbc_team VARCHAR(50),
                wbc_team_id INT,
                
                -- SHOWDOWN DATA
                showdown_set VARCHAR(50),
                showdown_bot_version character varying(10),
                card_data JSONB,
                card_id VARCHAR(255),

                -- IDS
                bref_id character varying(10),
                mlb_id INT,

                -- SET
                expansion character varying(20),
                edition character varying(20),
                year INT,
                
                -- POSITIONS
                is_pitcher boolean,
                player_type character varying(50),
                player_type_override character varying(50),

                -- STATS
                g integer,
                gs integer,
                pa integer,
                real_ip integer,
                lg_id character varying(10),
                team_id character varying(10),
                
                -- CARD ATTRIBUTES
                points integer,

                organization character varying(50),
                league character varying(50),
                team character varying(50),
                stat_source character varying(50),

                positions_and_defense jsonb,
                positions_and_defense_string character varying(100),
                positions_list text[],
                ip integer,
                speed integer,
                hand character varying(10),
                speed_letter character varying(5),
                speed_full character varying(20),
                speed_or_ip integer,
                icons_list text[],

                -- STATS AND AWARDS
                awards_list text[],
                stat_highlights_list jsonb,

                -- CHART
                command integer,
                outs integer,
                is_chart_outlier boolean,
                chart_values jsonb,
                chart_ranges jsonb,

                -- STYLE
                color_primary character varying(20),
                color_secondary character varying(20),

                modified_date TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
            );
        '''
        index_sql = '''
            CREATE INDEX IF NOT EXISTS idx_card_wbc_showdown_set
            ON public.card_wbc (showdown_set);
        '''

        try:
            cursor.execute(create_table_sql)
            cursor.execute(index_sql)
            self.connection.commit()
            print("✓ card_wbc table is ready.")
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"ERROR creating card_wbc table: {e}")
        finally:
            cursor.close()

        # Upsert WBC cards
        upsert_sql = '''
            INSERT INTO public.card_wbc (
                id, name, position, wbc_season, wbc_team, wbc_team_id, 
                showdown_set, showdown_bot_version, card_data,
                bref_id, mlb_id, expansion, edition, year, player_type, player_type_override,
                g, gs, pa, real_ip, lg_id, team_id,
                points, organization, league, team,
                positions_and_defense, positions_and_defense_string, positions_list,
                ip, speed, hand, speed_letter, speed_full, speed_or_ip,
                icons_list, awards_list,
                command, outs, is_chart_outlier, chart_values, chart_ranges,
                stat_source, card_id, 
                color_primary, color_secondary, stat_highlights_list, is_pitcher,
                modified_date
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, 
                %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s, %s, %s, %s,
                %s, %s,
                %s, %s, %s, %s, %s,
                %s, %s, 
                %s, %s, %s, %s,
                NOW()
            )
            ON CONFLICT (id) DO UPDATE SET
                name = EXCLUDED.name,
                position = EXCLUDED.position,
                wbc_season = EXCLUDED.wbc_season,
                wbc_team = EXCLUDED.wbc_team,
                wbc_team_id = EXCLUDED.wbc_team_id,
                showdown_set = EXCLUDED.showdown_set,
                showdown_bot_version = EXCLUDED.showdown_bot_version,
                card_data = EXCLUDED.card_data,
                bref_id = EXCLUDED.bref_id,
                mlb_id = EXCLUDED.mlb_id,
                expansion = EXCLUDED.expansion,
                edition = EXCLUDED.edition,
                year = EXCLUDED.year,
                player_type = EXCLUDED.player_type,
                player_type_override = EXCLUDED.player_type_override,
                g = EXCLUDED.g,
                gs = EXCLUDED.gs,
                pa = EXCLUDED.pa,
                real_ip = EXCLUDED.real_ip,
                lg_id = EXCLUDED.lg_id,
                team_id = EXCLUDED.team_id,
                points = EXCLUDED.points,
                organization = EXCLUDED.organization,
                league = EXCLUDED.league,
                team = EXCLUDED.team,
                positions_and_defense = EXCLUDED.positions_and_defense,
                positions_and_defense_string = EXCLUDED.positions_and_defense_string,
                positions_list = EXCLUDED.positions_list,
                ip = EXCLUDED.ip,
                speed = EXCLUDED.speed,
                hand = EXCLUDED.hand,
                speed_letter = EXCLUDED.speed_letter,
                speed_full = EXCLUDED.speed_full,
                speed_or_ip = EXCLUDED.speed_or_ip,
                icons_list = EXCLUDED.icons_list,
                awards_list = EXCLUDED.awards_list,
                command = EXCLUDED.command,
                outs = EXCLUDED.outs,
                is_chart_outlier = EXCLUDED.is_chart_outlier,
                chart_values = EXCLUDED.chart_values,
                chart_ranges = EXCLUDED.chart_ranges,
                modified_date = NOW(),
                stat_source = EXCLUDED.stat_source,
                card_id = EXCLUDED.card_id,
                color_primary = EXCLUDED.color_primary,
                color_secondary = EXCLUDED.color_secondary,
                stat_highlights_list = EXCLUDED.stat_highlights_list,
                is_pitcher = EXCLUDED.is_pitcher
        '''
        try:
            cursor = self.connection.cursor()
            for roster_slot in wbc_rosters:
                cursor.execute(upsert_sql, (
                    f"{roster_slot.wbc_season}-{roster_slot.mlb_id}-{roster_slot.showdown_set.value}",
                    roster_slot.name,
                    roster_slot.position,
                    roster_slot.wbc_season,
                    roster_slot.wbc_team.value,
                    roster_slot.wbc_team_id,
                    roster_slot.showdown_set.value,
                    roster_slot.card_data.version,
                    json.dumps(roster_slot.card_data.as_json()),
                    roster_slot.bref_id,
                    roster_slot.mlb_id,
                    roster_slot.card_data.image.expansion,
                    roster_slot.card_data.image.edition,
                    roster_slot.card_data.stats_period.year_int,
                    roster_slot.card_data.player_type.value.upper() if roster_slot.card_data.player_type else None,
                    roster_slot.card_data.player_type_override.value.upper() if roster_slot.card_data.player_type_override else None,
                    roster_slot.card_data.stats.get('G', 0),
                    roster_slot.card_data.stats.get('GS', 0),
                    roster_slot.card_data.stats.get('PA', 0),
                    roster_slot.card_data.stats.get('IP', 0),
                    roster_slot.card_data.stats.get('lg_ID', None),
                    roster_slot.card_data.stats.get('team', None),
                    roster_slot.card_data.points,
                    roster_slot.stat_source,
                    roster_slot.card_data.league,
                    roster_slot.card_data.team,
                    json.dumps(roster_slot.card_data.positions_and_defense_for_visuals),
                    roster_slot.card_data.positions_and_defense_string,
                    [p.value for p in roster_slot.card_data.positions_list],
                    roster_slot.card_data.ip,
                    roster_slot.card_data.speed.speed if roster_slot.card_data.speed else None,
                    roster_slot.card_data.hand.value if roster_slot.card_data.hand else None,
                    roster_slot.card_data.speed.letter if roster_slot.card_data.speed else None,
                    roster_slot.card_data.speed.full_string if roster_slot.card_data.speed else None,
                    roster_slot.card_data.ip or roster_slot.card_data.speed.speed,
                    [i.value for i in roster_slot.card_data.icons],
                    [a for a in roster_slot.card_data.stats.get("awards", "").split(",") if a],
                    roster_slot.card_data.chart.command if roster_slot.card_data.chart else None,
                    roster_slot.card_data.chart.outs_full if roster_slot.card_data.chart else None,
                    roster_slot.card_data.chart.is_command_out_anomaly if roster_slot.card_data.chart else False,
                    json.dumps(roster_slot.card_data.chart.values if roster_slot.card_data.chart else {}),
                    json.dumps(roster_slot.card_data.chart.ranges if roster_slot.card_data.chart else {}),
                    roster_slot.stat_source,
                    f"{roster_slot.wbc_season}-{roster_slot.mlb_id}-{roster_slot.showdown_set.value}",
                    roster_slot.card_data.image.color_primary,
                    roster_slot.card_data.image.color_secondary,
                    json.dumps(roster_slot.card_data.image.stat_highlights_list),
                    roster_slot.card_data.chart.is_pitcher if roster_slot.card_data.chart else roster_slot.card_data.is_pitcher
                ))
            self.connection.commit()
            print(f"✓ Successfully upserted {len(wbc_rosters)} WBC cards into the database.")
        except Exception as e:
            print(f"ERROR upserting WBC cards: {e}")
            import traceback
            traceback.print_exc()
            self.connection.rollback()
        finally:
            cursor.close()

    def fetch_wbc_roster_cards(self, wbc_season:int, wbc_team_id:int, showdown_set:str) -> dict[str, ShowdownPlayerCard]:
        """Fetch WBC roster cards for a given season and team. Used to display WBC rosters on the frontend.

        Args:
            wbc_season: The WBC season (year) to look up.
            wbc_team_id: The WBC team ID to look up.
            showdown_set: The showdown set to filter the cards by (e.g. '2000', '2001', 'CLASSIC').

        Returns:
            A dictionary mapping player IDs to their ShowdownPlayerCard data for the specified season and team
        """
        
        if self.connection is None:
            print("ERROR: NO CONNECTION TO DB")
            return {}
        
        query_sql = '''
            SELECT 
                year::text || '-' || mlb_id::text as player_id,
                card_data
            FROM public.card_wbc
            WHERE wbc_season = %s AND wbc_team_id = %s AND showdown_set = %s
        '''
        try:
            results = self.execute_query(query=query_sql, filter_values=(wbc_season, wbc_team_id, showdown_set))
            card_dict: dict[str, ShowdownPlayerCard] = {}
            for row in results:
                player_id = row['player_id']
                card_data_json = row['card_data']
                if card_data_json is not None:
                    try:
                        card_data = ShowdownPlayerCard(**card_data_json)
                        card_dict[player_id] = card_data
                    except Exception as e:
                        print(f"ERROR parsing card data for player ID {player_id}: {e}")
                        continue
            return card_dict
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"ERROR fetching WBC roster cards for season {wbc_season} and team {wbc_team_id}: {e}")
            return {}
                
    def fetch_wbc_player_ids_and_team(self, year:int) -> Optional[dict[str, str]]:
        """Fetch WBC player IDs and their teams for a given season. Used to assign WBC Teams to players.

        Args:
            year: The WBC season (year) to look up.
        
        Returns:
            A dictionary mapping player IDs to their team abbreviations for the specified season, or None if there's an error.
        """

        if self.connection is None:
            print("ERROR: NO CONNECTION TO DB")
            return None
        
        cursor = self.connection.cursor()
        query_sql = '''
            SELECT player_id, team
            FROM internal.dim_wbc_roster_history
            WHERE season = %s
        '''
        try:
            cursor.execute(query_sql, (year,))
            results = cursor.fetchall()
            player_team_map = {row[0]: row[1] for row in results}
            return player_team_map
        except Exception as e:
            print(f"ERROR fetching WBC player IDs and teams for season {year}: {e}")
            return None
        finally:
            cursor.close()

    def fetch_wbc_team_for_player(self, year:int, mlb_id:Optional[int] = None, bref_id:Optional[str] = None) -> Optional[tuple[str, int]]:
        """Look for the season in the wbc_player_history table, and return the team they were on that season. 
        This is used for WBC card generation to determine what team to show on the card.
        
        Rosters are keyed by MLB ID, so bref_id is only needed for callers without one (it requires a row in dim_player_id_map).

        Args:
            year: The season (year) to look up.
            mlb_id: The player's MLB ID to look up.
            bref_id: The player's Baseball Reference ID to look up.

        Returns:
            A tuple containing the team abbreviation and season year if found, or None if not found or if there's an error.
        """
        
        if self.connection is None:
            print("ERROR: NO CONNECTION TO DB")
            return None
        
        cursor = self.connection.cursor()
        query_sql = '''
            SELECT team, season
            FROM internal.dim_wbc_roster_history as wbc
            LEFT JOIN internal.dim_player_id_map as bref_lookup
                ON wbc.player_id::text = bref_lookup.mlb_id::text
            WHERE (wbc.player_id::text = %s OR bref_lookup.bref_id = %s) AND 
            (wbc.season = %s OR (wbc.season - 1) = %s)
            ORDER BY wbc.modified_date DESC, wbc.season
            LIMIT 1;
        '''
        try:
            cursor.execute(query_sql, (str(mlb_id) if mlb_id else None, bref_id, year, year))
            result = cursor.fetchone()
            if result:
                return result
            else:
                return None
        except Exception as e:
            print(f"ERROR fetching WBC team for player {mlb_id or bref_id} in season {year}: {e}")
            return None
        finally:
            cursor.close()
    
    def fetch_wbc_rosters_and_mlb_card_matches(self, seasons: list[int] = None, showdown_sets:list[str] = None) -> list[WbcShowdownCardRecord]:
        """Fetch WBC rosters along with their corresponding MLB card data for a given season. Used for WBC card generation and reference.

        Args:
            seasons: The WBC seasons (years) to look up.
            showdown_sets: The showdown sets to filter the cards by (e.g. ['2000', '2001', 'CLASSIC']). If None, will include all showdown sets.

        Returns:
            A list of dictionaries containing WBC roster information and corresponding MLB card data for the specified seasons, or an empty list if there's an error.
        """

        # Pull down card information
        showdown_sets_filter = ''
        if showdown_sets:
            placeholders = ','.join(['%s'] * len(showdown_sets))
            showdown_sets_filter = f"AND showdown_set IN ({placeholders})"
        if seasons:
            seasons_placeholders = ','.join(['%s'] * len(seasons))
            showdown_sets_filter += f" AND wbc_season IN ({seasons_placeholders})"
        get_cards_sql = f'''
            with

            wbc_rosters as (
                select
                    wbc.player_id as mlb_id,
                    bref_ids.bref_id,
                    wbc.team as wbc_team,
                    wbc.season as wbc_season,
                    wbc.team_id as wbc_team_id,
                    wbc.position,
                    wbc.full_name as name,
                    v.showdown_set,
                    (wbc.season - 1)::text || '-' || bref_ids.bref_id || '-' || v.showdown_set as card_id
                from internal.dim_wbc_roster_history as wbc 
                left join internal.dim_player_id_map as bref_ids 
                    on wbc.player_id::int = bref_ids.mlb_id
                CROSS JOIN (
                    VALUES
                    ('2000'::text),
                    ('2001'::text),
                    ('2002'::text),
                    ('2003'::text),
                    ('2004'::text),
                    ('2005'::text),
                    ('CLASSIC'::text),
                    ('EXPANDED'::text)
                ) AS v(showdown_set)
            ),

            cards as (
                select 
                    wbc_rosters.*,
                    card.card_data
                from wbc_rosters
                left join internal.dim_card as card
                    on wbc_rosters.card_id = card.id
            )

            select *
            from cards
            where true {showdown_sets_filter}'''
        try:
            filter_values = tuple(showdown_sets) if showdown_sets else tuple()
            if seasons:
                filter_values += tuple(seasons)
            cards_data = self.execute_query(query=get_cards_sql, filter_values=filter_values)
            return [WbcShowdownCardRecord(**card) for card in cards_data]
        except Exception as e:
            print(f"ERROR fetching WBC card data: {e}")
            return []

    def wbc_card_search(self, name:str, set: str, wbc_season: int, exclude_mlb_players: bool = True) -> Optional[ShowdownPlayerCard]:
        """Search for WBC cards based on various input parameters. Used for WBC card generation and reference.

        Args:
            name: The player's name to search for (can be full name or partial), or their bref or MLB ID.
            set: The showdown set to filter the cards by (e.g. '2000', '2001', 'CLASSIC').
            wbc_season: The WBC season (year) to filter the cards by.

        Returns:
            A ShowdownPlayerCard instance containing the card data for the first matching WBC card, or None if no matching card is found or if there's an error.
        """
        if self.connection is None:
            print("ERROR: NO CONNECTION TO DB")
            return None
        
        query_sql = '''
            SELECT 
                card_data,
                mlb_id
            FROM public.card_wbc
            WHERE true
                AND (name ILIKE %s OR bref_id = %s OR mlb_id::text = %s)
                AND showdown_set = %s
                AND wbc_season = %s
        '''
        if exclude_mlb_players:
            query_sql += " AND stat_source != 'MLB'"
        query_sql += " LIMIT 1;"
        try:
            filter_values = (
                f"%{unidecode(name)}%",
                name,
                name,
                set,
                wbc_season
            )
            results = self.execute_query(query=query_sql, filter_values=filter_values)
            if results and len(results) > 0:
                card_data_json = results[0]['card_data']
                if card_data_json is not None:
                    try:
                        card_data = ShowdownPlayerCard(**card_data_json)
                        card_data.mlb_id = card_data.mlb_id or results[0]['mlb_id']
                        return card_data
                    except Exception as e:
                        print(f"ERROR parsing WBC card data: {e}")
                        return None
            return None
        except Exception as e:
            print(f"ERROR searching for WBC cards with name {name} and set {set}: {e}")
            return None

# -----------------------------------------------------------------------
# NPB AND KBO DATA
# -----------------------------------------------------------------------

    def store_league_fangraphs_leaderboard_stats(self, league:str, stat_type:str, data:list[dict]) -> None:
        """Store league stats from Fangraphs leaderboard in the database. Used for reference when users create cards for NPB and KBO players.
        
        Args:
            league: The league these stats are for (e.g. 'NPB' or 'KBO').
            stat_type: The type of stats being stored (e.g. 'hitting' or 'pitching').
            data: List of dictionaries containing player stats to store in the database. Each dictionary represents a player's stats as returned from the Fangraphs API.
        
        """
        if self.connection is None:
            print("ERROR: NO CONNECTION TO DB")
            return
        
        print(f"Storing {len(data)} rows of {league} stats in the database...")
        cursor = self.connection.cursor()
        table_name = f"internal.dim_fangraphs_leaderboard_{league.lower()}_{stat_type.lower()}"

        # CREATE TABLE IF NOT EXISTS
        create_table_sql = f'''
            CREATE TABLE IF NOT EXISTS {table_name} (
                id VARCHAR(255) PRIMARY KEY,
                fangraphs_minor_id VARCHAR(50),
                player_name VARCHAR(255),
                team VARCHAR(255),
                team_id INT,
                position VARCHAR(50),
                season INT,
                stats JSONB,
                modified_date TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
            );
        '''
        
        try:
            cursor.execute(create_table_sql)
            self.connection.commit()
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"ERROR creating dim_fangraphs_leaderboard_{league.lower()} table: {e}")
            return

        # UPSERT STATS
        upsert_sql = f'''
            INSERT INTO {table_name} (
                id, fangraphs_minor_id, player_name, team, team_id, position,
                season, stats, modified_date
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, NOW()
            )
            ON CONFLICT (id) DO UPDATE SET
                fangraphs_minor_id = EXCLUDED.fangraphs_minor_id,
                player_name = EXCLUDED.player_name,
                team = EXCLUDED.team,
                team_id = EXCLUDED.team_id,
                position = EXCLUDED.position,
                season = EXCLUDED.season,
                stats = EXCLUDED.stats,
                modified_date = NOW()
        '''
        try:

            for player_stats in data:
                player_id = player_stats.get('playerids', None)
                player_name_href = player_stats.get('Name', '')
                player_position = player_name_href.split('position=')[1].split('"')[0] if player_name_href and 'position=' in player_name_href else None
                if not player_id:
                    continue
                cursor.execute(upsert_sql, (
                    f"{player_stats.get('Season')}-{player_stats.get('minormasterid')}",
                    player_stats.get('minormasterid'),
                    player_stats.get('PlayerName', 'Unknown Player'),
                    player_stats.get('Team', 'Unknown Team'),
                    player_stats.get('teamid'),
                    player_position,
                    player_stats.get('Season'),
                    json.dumps(player_stats)
                ))
            self.connection.commit()
            print(f"✓ Successfully stored {len(data)} rows of {league} stats in the database.")
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"ERROR upserting {league} stats: {e}")
            self.connection.rollback()
        finally:
            cursor.close()

    def fetch_league_fangraphs_leaderboard_stats(self, league:str, stat_type:str, seasons:Optional[list[int]] = None) -> list[FangraphsLeaderboardRecord]:
        """Fetch league stats from the dim_fangraphs_leaderboard_{league} table for a given season. Used for reference when users create cards for NPB and KBO players.

        Args:
            league: The league these stats are for (e.g. 'NPB' or 'KBO').
            stat_type: The type of stats being fetched (e.g. 'hitting' or 'pitching').
            seasons: The list of seasons (years) to fetch stats for.

        Returns:
            A list of FangraphsLeaderboardRecord instances containing player stats for the specified league, stat type, and season, or an empty list if there's an error.
        """

        if self.connection is None:
            print("ERROR: NO CONNECTION TO DB")
            return []
        
        cursor = self.connection.cursor()
        table_name = f"internal.dim_fangraphs_leaderboard_{league.lower()}_{stat_type.lower()}"
        query_sql = f'''
            SELECT *
            FROM {table_name}
            WHERE true {"AND season = %s" if seasons else ""}
            ORDER BY season DESC, modified_date DESC
        '''
        try:
            results = self.execute_query(query=query_sql, filter_values=(tuple(seasons) if seasons else tuple()))
            
            leaderboard_records = [
                FangraphsLeaderboardRecord(stat_type=stat_type, league=league, **row)
                for row in results
            ]
            return leaderboard_records
        except Exception as e:
            print(f"ERROR fetching {league} stats for seasons {seasons}: {e}")
            return []
        finally:
            cursor.close()

    def store_fangraphs_fielding_stats(self, season: int, data: list[dict]) -> None:
        """Append a snapshot of Fangraphs MLB fielding leaderboard stats (including DRS) to the database.

        Used so card generation can read a cached snapshot instead of hitting Fangraphs live every time
        (Fangraphs blocks requests from some hosts, e.g. GitHub Actions runners, with a Cloudflare challenge).

        Every call appends a brand-new snapshot (all rows sharing one snapshot_date) rather than overwriting
        the previous one, so historical snapshots build up over time — mirrors internal.dim_roster_history.

        Args:
            season: The season these fielding stats are for.
            data: List of raw dictionaries as returned from FangraphsAPIClient.fetch_leaderboard_stats(stat_type="fld", ...).
        """
        if self.connection is None:
            print("ERROR: NO CONNECTION TO DB")
            return

        print(f"Storing {len(data)} rows of MLB fielding stats for {season} in the database...")
        cursor = self.connection.cursor()
        table_name = "internal.dim_fangraphs_leaderboard_mlb_fld"

        create_table_sql = f'''
            CREATE TABLE IF NOT EXISTS {table_name} (
                id VARCHAR(255),
                player_id INT,
                player_name VARCHAR(255),
                team VARCHAR(255),
                position VARCHAR(50),
                season INT,
                stats JSONB,
                snapshot_date TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                modified_date TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
            );
        '''
        index_sql = f'''
            CREATE INDEX IF NOT EXISTS idx_fangraphs_fld_player_season
            ON {table_name} (player_id, season);
            CREATE INDEX IF NOT EXISTS idx_fangraphs_fld_season_snapshot_date
            ON {table_name} (season, snapshot_date);
        '''

        try:
            cursor.execute(create_table_sql)
            cursor.execute(index_sql)
            self.connection.commit()
        except Exception as e:
            traceback.print_exc()
            print(f"ERROR creating {table_name} table: {e}")
            return

        insert_sql = f'''
            INSERT INTO {table_name} (
                id, player_id, player_name, team, position, season, stats, snapshot_date, modified_date
            )
            VALUES %s
        '''
        snapshot_timestamp = datetime.now()
        rows = []
        for player_stats in data:
            player_id = player_stats.get('playerid')
            position = player_stats.get('Pos')
            if not player_id or not position:
                continue
            rows.append((
                f"{season}-{position}-{player_id}",
                player_id,
                player_stats.get('PlayerName', 'Unknown Player'),
                player_stats.get('TeamName', 'Unknown Team'),
                position,
                season,
                json.dumps(player_stats),
                snapshot_timestamp,
            ))

        try:
            execute_values(cursor, insert_sql, rows, template="(%s, %s, %s, %s, %s, %s, %s, %s, NOW())", page_size=500)
            self.connection.commit()
            print(f"✓ Successfully stored {len(rows)} rows of MLB fielding stats in the database (snapshot_date={snapshot_timestamp}).")
        except Exception as e:
            traceback.print_exc()
            print(f"ERROR storing MLB fielding stats: {e}")
            self.connection.rollback()
        finally:
            cursor.close()

    def fetch_fangraphs_fielding_stats(self, player_ids: Optional[list[int]] = None, season: Optional[int] = None, as_of_date: Optional[date] = None) -> list[dict]:
        """Fetch a cached snapshot of Fangraphs MLB fielding stats (including DRS) from the database.

        Multiple historical snapshots may exist per season (see store_fangraphs_fielding_stats). This
        returns rows from a single snapshot_date: the latest one if as_of_date is omitted, or otherwise
        the snapshot_date closest to as_of_date (whichever direction) — e.g. for a DATE_RANGE stats period,
        pass the period's end_date to get the fielding profile as of that point in the season.

        Returns raw dicts in the same shape as FangraphsAPIClient.fetch_leaderboard_stats(stat_type="fld", ...)
        (i.e. Fangraphs' original field names, e.g. "DRS", "xMLBAMID", "Pos") so callers can use them as a
        drop-in replacement for a live fetch.

        Args:
            player_ids: Optional list of Fangraphs player ids to filter to.
            season: Season to filter to. Required to resolve "latest"/"closest" snapshot_date.
            as_of_date: Optional date to find the closest snapshot_date to. Defaults to the latest snapshot.

        Returns:
            A list of raw Fangraphs fielding stat dicts, or an empty list if none are cached / on error.
        """
        if self.connection is None:
            print("ERROR: NO CONNECTION TO DB")
            return []
        if season is None:
            print("ERROR: season is required to fetch a Fangraphs fielding stats snapshot")
            return []

        cursor = self.connection.cursor()
        table_name = "internal.dim_fangraphs_leaderboard_mlb_fld"

        filters = ["season = %s"]
        filter_values: list = [season]
        if player_ids:
            filters.append("player_id IN %s")
            filter_values.append(tuple(player_ids))
        where_clause = " AND ".join(filters)

        if as_of_date is not None:
            snapshot_date_subquery = f'''
                SELECT snapshot_date FROM {table_name}
                WHERE season = %s
                ORDER BY ABS(snapshot_date::date - %s::date) ASC
                LIMIT 1
            '''
            snapshot_date_filter_values = (season, as_of_date)
        else:
            snapshot_date_subquery = f'''
                SELECT MAX(snapshot_date) FROM {table_name}
                WHERE season = %s
            '''
            snapshot_date_filter_values = (season,)

        query_sql = f'''
            SELECT stats
            FROM {table_name}
            WHERE {where_clause}
            AND snapshot_date = ({snapshot_date_subquery})
        '''
        try:
            results = self.execute_query(query=query_sql, filter_values=tuple(filter_values) + snapshot_date_filter_values)
            return [row['stats'] for row in results]
        except Exception as e:
            print(f"ERROR fetching MLB fielding stats for player_ids {player_ids}, season {season}: {e}")
            return []
        finally:
            cursor.close()

    def store_bref_award_voting(self, season: int, results: list[AwardVotingResult]) -> None:
        """Append a snapshot of Baseball Reference award voting placements (MVP, CYA, ROY) to the database.

        Used so MLB API card generation can show voting placements (ex: "2ND IN AL MVP"), which the MLB API doesn't provide.

        Mirrors store_fangraphs_fielding_stats (every snapshot shares one snapshot_date), except a new snapshot
        is only appended when the placements differ from the latest one, since voting rarely changes once published.

        Args:
            season: The season these placements are for.
            results: Placements as returned from BaseballReferenceAwardVotingScraper.fetch().
        """
        if self.connection is None:
            print("ERROR: NO CONNECTION TO DB")
            return

        if len(results) == 0:
            print(f"No award voting results for {season}, skipping snapshot.")
            return

        cursor = self.connection.cursor()
        table_name = "internal.dim_bref_award_voting"

        create_table_sql = f'''
            CREATE TABLE IF NOT EXISTS {table_name} (
                id VARCHAR(255),
                bref_id VARCHAR(50),
                player_name VARCHAR(255),
                team VARCHAR(50),
                season INT,
                league VARCHAR(10),
                award VARCHAR(10),
                rank INT,
                points_won FLOAT,
                votes_first FLOAT,
                share_pct INT,
                snapshot_date TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                modified_date TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
            );
        '''
        index_sql = f'''
            CREATE INDEX IF NOT EXISTS idx_bref_award_voting_season_snapshot_date
            ON {table_name} (season, snapshot_date);
        '''

        try:
            cursor.execute(create_table_sql)
            cursor.execute(index_sql)
            self.connection.commit()
        except Exception as e:
            traceback.print_exc()
            print(f"ERROR creating {table_name} table: {e}")
            return

        # SKIP IF NOTHING CHANGED SINCE THE LATEST SNAPSHOT
        def comparison_key(r: AwardVotingResult) -> tuple:
            return (r.league, r.award.value, r.rank, r.bref_id, r.points_won, r.votes_first, r.share_pct)
        latest_results = self.fetch_bref_award_voting(seasons=[season])
        if latest_results and sorted(map(comparison_key, latest_results)) == sorted(map(comparison_key, results)):
            print(f"Award voting for {season} is unchanged since the latest snapshot, skipping.")
            cursor.close()
            return

        insert_sql = f'''
            INSERT INTO {table_name} (
                id, bref_id, player_name, team, season, league, award, rank, points_won, votes_first, share_pct, snapshot_date, modified_date
            )
            VALUES %s
        '''
        snapshot_timestamp = datetime.now()
        rows = [
            (r.id, r.bref_id, r.player_name, r.team, r.season, r.league, r.award.value, r.rank, r.points_won, r.votes_first, r.share_pct, snapshot_timestamp)
            for r in results
        ]

        try:
            execute_values(cursor, insert_sql, rows, template="(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())", page_size=500)
            self.connection.commit()
            print(f"✓ Successfully stored {len(rows)} award voting placements for {season} (snapshot_date={snapshot_timestamp}).")
        except Exception as e:
            traceback.print_exc()
            print(f"ERROR storing award voting placements: {e}")
            self.connection.rollback()
        finally:
            cursor.close()

    def fetch_bref_award_voting(self, seasons: list[int], mlb_ids: Optional[list[int]] = None) -> list[AwardVotingResult]:
        """Fetch award voting placements from the latest snapshot of each season.

        mlb_id is joined from internal.dim_player_id_map so MLB API players can be matched without a bref_id.

        Args:
            seasons: Seasons to fetch.
            mlb_ids: Optional list of MLB player ids to filter to.

        Returns:
            List of AwardVotingResult, or an empty list if none are cached / on error.
        """
        if self.connection is None or not seasons:
            return []

        table_name = "internal.dim_bref_award_voting"
        mlb_id_filter = "AND id_map.mlb_id = ANY(%s)" if mlb_ids else ""
        query_sql = f'''
            SELECT v.*, id_map.mlb_id
            FROM {table_name} v
            JOIN (
                SELECT season, MAX(snapshot_date) AS snapshot_date
                FROM {table_name}
                WHERE season = ANY(%s)
                GROUP BY season
            ) latest USING (season, snapshot_date)
            LEFT JOIN LATERAL (
                SELECT mlb_id FROM internal.dim_player_id_map m WHERE m.bref_id = v.bref_id LIMIT 1
            ) id_map ON TRUE
            WHERE 1=1 {mlb_id_filter}
        '''
        # SEASONS CAN ARRIVE AS STRINGS FROM API PAYLOADS, WHICH PSYCOPG SENDS AS text[] AGAINST AN INT COLUMN
        season_values = [int(s) for s in seasons]
        filter_values = (season_values, list(mlb_ids)) if mlb_ids else (season_values,)
        try:
            results = self.execute_query(query=query_sql, filter_values=filter_values)
            return [AwardVotingResult(**row) for row in results]
        except Exception as e:
            print(f"ERROR fetching award voting for seasons {seasons}: {e}")
            return []

# -----------------------------------------------------------------------
# MLB API ADDITIONS
# -----------------------------------------------------------------------

    def store_rosters(self, rosters: list[dict]) -> None:
        """Store team rosters in the database. Used for reference when attaching player cards to the game schedule.

        Args:
            rosters: A list of dictionaries containing roster information for each team. Each dictionary represents a player's roster information as returned from the MLB API.
        """

        if self.connection is None:
            print("ERROR: NO CONNECTION TO DB")
            return
        
        print(f"Storing {len(rosters)} players in the database...")
        cursor = self.connection.cursor()

        # CREATE TABLE IF NOT EXISTS
        create_table_sql = '''
            CREATE TABLE IF NOT EXISTS internal.dim_roster_history (
                id VARCHAR(255),
                player_id VARCHAR(50),
                full_name VARCHAR(255),
                position VARCHAR(50),
                team_id VARCHAR(50),
                team VARCHAR(50),
                season INT,
                snapshot_date TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                modified_date TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
            );
        '''
        index_sql = '''
            CREATE INDEX IF NOT EXISTS idx_roster_history_player_season
            ON internal.dim_roster_history (player_id, season);
        '''
        index_sql_2 = '''
            CREATE INDEX IF NOT EXISTS idx_roster_history_season_snapshot_date
            ON internal.dim_roster_history (season, snapshot_date);
        '''
        alter_sql = '''
            ALTER TABLE internal.dim_roster_history
                ADD COLUMN IF NOT EXISTS status VARCHAR(50);
        '''
        try:
            cursor.execute(create_table_sql)
            cursor.execute(index_sql)
            cursor.execute(index_sql_2)
            cursor.execute(alter_sql)
            self.connection.commit()
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"ERROR creating roster_history table: {e}")
            return

        # UPSERT PLAYERS
        upsert_sql = '''
            INSERT INTO internal.dim_roster_history (id, player_id, full_name, position, team_id, team, season, status, snapshot_date, modified_date)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
        '''
        try:
            snapshot_timestamp = datetime.now()
            values = [
                (
                    f"{player['player_id']}-{player['season']}",
                    player['player_id'],
                    player['full_name'],
                    player['position'],
                    player['team_id'],
                    player['team'],
                    player['season'],
                    player.get('status'),
                    snapshot_timestamp
                )
                for player in rosters
            ]
            cursor.executemany(upsert_sql, values)
            self.connection.commit()
            print(f"✓ Successfully stored {len(rosters)} players in the database.")
        except Exception as e:
            print(f"ERROR upserting roster players: {e}")
            self.connection.rollback()
        finally:
            cursor.close()

    def add_player_cards_to_game_schedule(self, schedule: Schedule, showdown_set: str, is_wbc: bool, season: int) -> Schedule:
        """Attach showdown cards to key schedule game players based on game state.

        Args:
            game_scheduled: A GameScheduled instance containing information about the scheduled game, including the game ID.
            showdown_set: The showdown set to filter the cards by (e.g. '2000', '2001', 'CLASSIC').
            is_wbc: A boolean indicating whether the game is part of the World Baseball Classic (WBC).
            season: The season (year) of the game schedule, used to filter the cards by season.

        Returns:
            A Schedule instance with state-aware card data added, or the original Schedule if no data is found or if there's an error.
        """

        # Get unique MLB IDs for the players we need cards for, based on game state.
        # Final (F): winning + losing pitchers
        # Not started (P/S): probable pitchers
        # In progress/other: current batter + current pitcher
        player_ids: set[int] = set()
        for date in schedule.dates:
            if not date.games:
                continue
            for game in date.games:
                game_state = game.status.coded_game_state if game.status else None

                if game_state == 'F':
                    if game.decisions:
                        if game.decisions.winner and game.decisions.winner.id:
                            player_ids.add(game.decisions.winner.id)
                        if game.decisions.loser and game.decisions.loser.id:
                            player_ids.add(game.decisions.loser.id)
                    continue

                if game_state in ['P', 'S']:
                    if not game.teams:
                        continue
                    for team in [game.teams.away, game.teams.home]:
                        if team.probable_pitcher and team.probable_pitcher.id:
                            player_ids.add(team.probable_pitcher.id)
                    continue

                if game.linescore:
                    if game.linescore.offense and game.linescore.offense.batter and game.linescore.offense.batter.id:
                        player_ids.add(game.linescore.offense.batter.id)
                    if game.linescore.defense and game.linescore.defense.pitcher and game.linescore.defense.pitcher.id:
                        player_ids.add(game.linescore.defense.pitcher.id)

        if not player_ids:
            print("No eligible game-state players found in the schedule.")
            return schedule

        # Fetch cards for all targeted players in the schedule
        card_dict = self.fetch_compact_cards_by_mlb_id(
            mlb_ids=list(player_ids), 
            showdown_set=showdown_set, 
            is_wbc=is_wbc, 
            season=season
        )
        if not card_dict:
            print("No player cards found in the database for schedule enrichment.")
            return schedule
        
        # Add card data to the schedule based on game state
        for date in schedule.dates:
            if not date.games:
                continue
            for game in date.games:
                game_state = game.status.coded_game_state if game.status else None

                if game_state == 'F':
                    if game.decisions:
                        if game.decisions.winner and game.decisions.winner.id:
                            winner_card = card_dict.get(game.decisions.winner.id)
                            if winner_card:
                                if game.teams:
                                    for tl in [game.teams.home, game.teams.away]:
                                        if tl and tl.is_winner and tl.team and tl.team.abbreviation:
                                            winner_card.update_with_mlb_api_team(tl.team.abbreviation, year=season)
                                            break
                                game.decisions.winner.card = winner_card
                        if game.decisions.loser and game.decisions.loser.id:
                            loser_card = card_dict.get(game.decisions.loser.id)
                            if loser_card:
                                if game.teams:
                                    for tl in [game.teams.home, game.teams.away]:
                                        if tl and not tl.is_winner and tl.team and tl.team.abbreviation:
                                            loser_card.update_with_mlb_api_team(tl.team.abbreviation, year=season)
                                            break
                                game.decisions.loser.card = loser_card
                    continue

                if game_state in ['P', 'S']:
                    if not game.teams:
                        continue
                    for team in [game.teams.away, game.teams.home]:
                        if team.probable_pitcher and team.probable_pitcher.id:
                            pitcher_card = card_dict.get(team.probable_pitcher.id)
                            if pitcher_card:
                                if team.team and team.team.abbreviation:
                                    pitcher_card.update_with_mlb_api_team(team.team.abbreviation, year=season)
                                team.probable_pitcher.card = pitcher_card
                    continue

                if game.linescore:
                    if game.linescore.offense and game.linescore.offense.batter and game.linescore.offense.batter.id:
                        batter_card = card_dict.get(game.linescore.offense.batter.id)
                        if batter_card:
                            offense_team_ref = game.linescore.offense.team
                            if offense_team_ref and offense_team_ref.id and game.teams:
                                for tl in [game.teams.away, game.teams.home]:
                                    if tl and tl.team and tl.team.id == offense_team_ref.id and tl.team.abbreviation:
                                        batter_card.update_with_mlb_api_team(tl.team.abbreviation, year=season)
                                        break
                            game.linescore.offense.batter.card = batter_card
                    if game.linescore.defense and game.linescore.defense.pitcher and game.linescore.defense.pitcher.id:
                        pitcher_card = card_dict.get(game.linescore.defense.pitcher.id)
                        if pitcher_card:
                            defense_team_ref = game.linescore.defense.team
                            if defense_team_ref and defense_team_ref.id and game.teams:
                                for tl in [game.teams.away, game.teams.home]:
                                    if tl and tl.team and tl.team.id == defense_team_ref.id and tl.team.abbreviation:
                                        pitcher_card.update_with_mlb_api_team(tl.team.abbreviation, year=season)
                                        break
                            game.linescore.defense.pitcher.card = pitcher_card
        
        return schedule
        
# -----------------------------------------------------------------------
# SIMULATION JOBS
# -----------------------------------------------------------------------

    # A season sim takes 15-30s - too long for a request under Heroku's 30s router timeout, and
    # too heavy to hold one of three gunicorn workers. The row is the shared state: whichever
    # worker runs the sim writes progress here, and any worker can serve the client's polling.
    # Only the projected summary is stored; the full ~6 MB result is discarded (see summary.py).

    SIM_JOB_TTL_HOURS = 24 * 7
    # Backstop only - the worker's own in-process watchdog (`_SIM_MAX_RUNTIME_SECONDS` in
    # api/sim.py) fails a wedged job with a stack trace. This just catches the case that watchdog
    # can't: the whole thread/process dying with it (dyno restart, OOM, crash).
    #
    # MUST STAY ABOVE `_SIM_MAX_RUNTIME_SECONDS`. Reaping is not a neutral observation - it flips
    # the row terminal, and the worker's next progress write then raises `SimCancelled` and throws
    # away a season that was still being computed. So this window has to clear the longest stretch
    # a *healthy* run goes without writing, which is not the per-game loop (that ticks every
    # second) but the silent tail: `Postseason.simulate` takes no callback, and neither does
    # `SeasonSummaryBuilder.build` or the multi-MB `record_sim_season` insert after it.
    SIM_JOB_STALE_MINUTES = 5

    def build_sim_job_table(self) -> None:
        """Create the sim_job table."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS internal;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.sim_job (
                    job_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    user_id         TEXT,
                    team_id         UUID,
                    status          TEXT NOT NULL DEFAULT 'queued',
                    phase           TEXT,
                    games_completed INT  NOT NULL DEFAULT 0,
                    games_total     INT  NOT NULL DEFAULT 0,
                    config          JSONB,
                    summary         JSONB,
                    error           TEXT,
                    created_at      TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                    updated_at      TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                    finished_at     TIMESTAMP WITHOUT TIME ZONE,
                    expires_at      TIMESTAMP WITHOUT TIME ZONE
                );
            """)
            # STRUCTURED DETAIL FOR A FAILURE THE `error` TEXT ONLY SUMMARIZES - CURRENTLY THE
            # GAME STATE CAPTURED WHEN A SIMULATED GAME GETS STUCK (SEE `GameStuckError`).
            cur.execute("ALTER TABLE internal.sim_job ADD COLUMN IF NOT EXISTS error_context JSONB;")
            # RUNNING GAME-BY-GAME RECORD FOR THE TAKEOVER CLUB, STREAMED WHILE THE SEASON PLAYS SO
            # THE WEB PROGRESS SCREEN CAN ANIMATE ITS WIN% CHART LIVE (SEE `update_sim_job_progress`).
            # `progress_games_total` IS THAT CLUB'S FULL SCHEDULED GAME COUNT, SO THE CHART CAN FIX
            # ITS X-AXIS INSTEAD OF RESCALING AS POINTS ARRIVE.
            cur.execute("ALTER TABLE internal.sim_job ADD COLUMN IF NOT EXISTS progress_games JSONB;")
            cur.execute("ALTER TABLE internal.sim_job ADD COLUMN IF NOT EXISTS progress_games_total INT;")
            # FORENSICS FOR A HUNG JOB: the last raw setup/roster breadcrumb the worker emitted,
            # and the process it ran on (see `reap_stale_sim_jobs` / `update_sim_job_progress`).
            cur.execute("ALTER TABLE internal.sim_job ADD COLUMN IF NOT EXISTS last_status TEXT;")
            cur.execute("ALTER TABLE internal.sim_job ADD COLUMN IF NOT EXISTS dyno TEXT;")
            # WORKER PROCESS RSS AT START/END OF THE RUN (SEE `record_sim_job_memory`).
            cur.execute("ALTER TABLE internal.sim_job ADD COLUMN IF NOT EXISTS memory JSONB;")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sim_job_user_id ON internal.sim_job (user_id, created_at DESC);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sim_job_team_id ON internal.sim_job (team_id, created_at DESC);")
            # DRIVES BOTH THE STALE-JOB REAPER AND TTL CLEANUP
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sim_job_status ON internal.sim_job (status) WHERE status IN ('queued', 'running');")

            # RENAMED FROM sim_leaderboard: THE TABLE IS THE PERMANENT RECORD OF A PLAYED SEASON,
            # NOT JUST A RANKING ROW.
            cur.execute("""
                DO $$
                BEGIN
                    IF EXISTS (SELECT 1 FROM information_schema.tables
                                WHERE table_schema = 'internal' AND table_name = 'sim_leaderboard')
                       AND NOT EXISTS (SELECT 1 FROM information_schema.tables
                                        WHERE table_schema = 'internal' AND table_name = 'sim_season')
                    THEN
                        ALTER TABLE internal.sim_leaderboard RENAME TO sim_season;
                    END IF;
                END $$;
            """)

            # The permanent record of a played season. Job rows are transient progress tracking
            # and expire; this holds the full result summary so a season stays viewable forever.
            # Team branding is snapshotted because the team can be edited afterwards, but
            # eligibility is *not* - `is_public` is joined live at read time so making a team
            # private immediately removes it from other users' view.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.sim_season (
                    entry_id           BIGSERIAL PRIMARY KEY,
                    job_id             UUID,
                    user_id            TEXT,
                    team_id            UUID REFERENCES internal.user_teams(team_id) ON DELETE CASCADE,
                    team_name          TEXT,
                    team_abbreviation  TEXT,
                    primary_color      TEXT,
                    secondary_color    TEXT,
                    year               INT  NOT NULL,
                    showdown_set       TEXT,
                    replaced_abbr      TEXT,
                    wins               INT  NOT NULL DEFAULT 0,
                    losses             INT  NOT NULL DEFAULT 0,
                    win_pct            FLOAT NOT NULL DEFAULT 0,
                    points             INT  NOT NULL DEFAULT 0,
                    division           TEXT,
                    division_rank      INT,
                    made_playoffs      BOOLEAN DEFAULT FALSE,
                    is_champion        BOOLEAN DEFAULT FALSE,
                    longest_win_streak INT DEFAULT 0,
                    seed               INT,
                    summary            JSONB,
                    created_at         TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
                );
            """)
            # The viewable result moved here from sim_job, which now only tracks progress.
            cur.execute("ALTER TABLE internal.sim_season ADD COLUMN IF NOT EXISTS summary JSONB;")
            cur.execute("ALTER TABLE internal.sim_job DROP COLUMN IF EXISTS summary;")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sim_season_year ON internal.sim_season (year, wins DESC);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sim_season_user ON internal.sim_season (user_id, created_at DESC);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sim_season_team ON internal.sim_season (team_id, created_at DESC);")
            # One entry per job, so a retried write can never double-count a season.
            cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_sim_season_job ON internal.sim_season (job_id);")

    def build_challenge_tables(self) -> None:
        """Create the challenge_template/challenge_instance tables and link them into
        sim_season (the played result) and user_teams (the team built for one).

        Templates are hand-authored and rarely change; instances are generated on a schedule from
        them (see the `challenges rotate` CLI command) and expire after a week. Must run after
        `build_sim_job_table` and `build_user_teams_tables` - it ALTERs both of those tables.
        """
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS internal;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.challenge_template (
                    template_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    slug            TEXT NOT NULL UNIQUE,
                    title           TEXT NOT NULL,
                    description     TEXT NOT NULL,
                    goal_type       TEXT NOT NULL,   -- 'made_playoffs' | 'win_division' | 'win_pennant' | 'win_world_series' | 'min_wins' | 'beat_team_record'
                    goal_value      JSONB,           -- e.g. {"min_wins": 90} or {"target_abbr": "NYY"}
                    pts_limit       INT,             -- null = no cap
                    roster_size     INT NOT NULL DEFAULT 25,          -- minimum roster size a team needs to take this on
                    year_pool       TEXT NOT NULL DEFAULT 'any',      -- 'any' | comma list of years | 'random_range:1977,2024'
                    replaces_pool   TEXT NOT NULL DEFAULT 'any',      -- 'any' | 'worst_record' | comma list of abbrs
                    -- Same shape/semantics as user_teams.player_filters (min_year/max_year/team/
                    -- hand/etc, applied generically by fetch_card_list) - restricts which players
                    -- are eligible for a team built against this template. Null = no restriction.
                    player_filters  JSONB,
                    active          BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at      TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
                );
            """)
            cur.execute("ALTER TABLE internal.challenge_template ADD COLUMN IF NOT EXISTS player_filters JSONB;")
            # MINIMUM ROSTER SIZE A TEAM NEEDS TO TAKE ON THE CHALLENGE - THE "USE AN EXISTING
            # TEAM" PICKER FILTERS TO THIS, AND A CHALLENGE'S "NEW TEAM" IS PRE-SIZED TO IT.
            # COPIED ONTO THE INSTANCE AT GENERATION TIME, SAME AS pts_limit.
            cur.execute("ALTER TABLE internal.challenge_template ADD COLUMN IF NOT EXISTS roster_size INT NOT NULL DEFAULT 25;")
            # PRESENTATION GROUPING FOR THE CHALLENGES LIST (accent color + one-of-each weekly
            # rotation) - 'legendary' | 'budget_cap' | 'superteam' | 'themed'. NOT A MECHANIC; THE
            # goal_type/pts_limit/player_filters DO THE ACTUAL WORK. READ VIA A JOIN FROM THE
            # INSTANCE (DISPLAY-ONLY, SO IT DOESN'T NEED SNAPSHOTTING LIKE pts_limit DOES).
            cur.execute("ALTER TABLE internal.challenge_template ADD COLUMN IF NOT EXISTS category TEXT NOT NULL DEFAULT 'themed';")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.challenge_instance (
                    instance_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    template_id     UUID NOT NULL REFERENCES internal.challenge_template(template_id),
                    year            INT NOT NULL,
                    replaces_abbr   TEXT NOT NULL,
                    pts_limit       INT,             -- copied from the template at generation time
                    roster_size     INT NOT NULL DEFAULT 25,  -- copied from the template at generation time
                    player_filters  JSONB,           -- copied from the template at generation time
                    starts_at       TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
                    expires_at      TIMESTAMP WITHOUT TIME ZONE NOT NULL,
                    created_at      TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
                );
            """)
            cur.execute("ALTER TABLE internal.challenge_instance ADD COLUMN IF NOT EXISTS player_filters JSONB;")
            cur.execute("ALTER TABLE internal.challenge_instance ADD COLUMN IF NOT EXISTS roster_size INT NOT NULL DEFAULT 25;")
            # ONLY SET FOR A `beat_team_record` GOAL - THE REAL HISTORICAL CLUB (NAME/W/L) ITS
            # TARGET_ABBR NAMES, OR - FOR A `BeatTarget` SENTINEL LIKE "BEST_RECORD" - WHICHEVER
            # REAL CLUB THAT ACTUALLY WAS THAT SEASON, RESOLVED ONCE AT GENERATION TIME AGAINST
            # THE MLB STATS API SO THE CHALLENGE CARD CAN NAME IT WITHOUT A LIVE LOOKUP. DISPLAY
            # FLAVOR ONLY: THE ACTUAL PASS/FAIL CHECK RE-RESOLVES A SENTINEL DYNAMICALLY AGAINST
            # THE PLAYED (SIMULATED) SEASON'S OWN STANDINGS, SINCE THAT CAN DIFFER FROM HISTORY.
            cur.execute("ALTER TABLE internal.challenge_instance ADD COLUMN IF NOT EXISTS beat_team_record JSONB;")
            # NOT A PARTIAL INDEX: NOW() ISN'T IMMUTABLE, SO IT CAN'T APPEAR IN AN INDEX
            # PREDICATE (ONLY IN A QUERY'S WHERE CLAUSE). THE TABLE IS TINY (A HANDFUL OF ROWS
            # PER TEMPLATE) SO A PLAIN INDEX ON expires_at IS PLENTY.
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_challenge_instance_active
                    ON internal.challenge_instance (expires_at);
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_challenge_instance_template
                    ON internal.challenge_instance (template_id);
            """)

            # LINKS A PLAYED SEASON BACK TO THE CHALLENGE IT WAS ATTEMPTING. `ON DELETE SET NULL`
            # SO PRUNING OLD INSTANCE ROWS NEVER ORPHANS OR BLOCKS DELETING A HISTORICAL SEASON -
            # THE SEASON KEEPS ITS OWN YEAR/REPLACED_ABBR/RESULT REGARDLESS OF WHETHER THE
            # INSTANCE ROW STILL EXISTS.
            cur.execute("""
                ALTER TABLE internal.sim_season ADD COLUMN IF NOT EXISTS challenge_instance_id UUID
                    REFERENCES internal.challenge_instance(instance_id) ON DELETE SET NULL;
            """)
            cur.execute("ALTER TABLE internal.sim_season ADD COLUMN IF NOT EXISTS challenge_result TEXT;")  # 'passed' | 'failed', null if not a challenge run
            # `is_champion` IS THE WORLD SERIES WINNER; THIS IS THE DISTINCT LEAGUE/PENNANT WINNER
            # (THE CHAMPIONSHIP-ROUND SERIES, ONE STEP BEFORE THE WORLD SERIES).
            cur.execute("ALTER TABLE internal.sim_season ADD COLUMN IF NOT EXISTS won_pennant BOOLEAN;")
            # ACTUAL ROSTER COST AT SIM TIME - DISTINCT FROM THE EXISTING `points` COLUMN, WHICH IS
            # STANDINGS POINTS FROM THE SIM ENGINE, NOT BUDGET SPENT. POWERS THE WINS-PER-POINT "GM
            # EFFICIENCY" LEADERBOARD SORT FOR EVERY SEASON, NOT JUST CHALLENGE RUNS.
            cur.execute("ALTER TABLE internal.sim_season ADD COLUMN IF NOT EXISTS roster_points INT;")
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_sim_season_challenge_instance
                    ON internal.sim_season (challenge_instance_id, user_id) WHERE challenge_instance_id IS NOT NULL;
            """)

            # TAGS A TEAM WITH THE TEMPLATE (NOT INSTANCE) IT WAS BUILT FOR, SO "MY CHALLENGE
            # TEAMS" STAYS MEANINGFUL AFTER THAT WEEK'S INSTANCE EXPIRES AND ROTATES OUT.
            cur.execute("""
                ALTER TABLE internal.user_teams ADD COLUMN IF NOT EXISTS origin_template_id UUID
                    REFERENCES internal.challenge_template(template_id) ON DELETE SET NULL;
            """)

    def get_challenge_instance(self, instance_id: str, user_id: str | None = None) -> dict | None:
        """A single challenge instance joined to its template, active or not - the caller checks
        `expires_at` itself, since a just-expired instance still needs to explain why it 404s.
        This is the shareable challenge-detail page's lookup, so it must resolve regardless of
        expiration. When user_id is given, attaches the caller's own best attempt, same as
        `fetch_active_challenges` does for the list."""
        if not self.connection:
            return None
        rows = self.execute_query(
            """
            SELECT i.instance_id, i.template_id, i.year, i.replaces_abbr, i.pts_limit, i.roster_size, i.player_filters, i.beat_team_record, i.expires_at,
                   t.slug, t.title, t.description, t.goal_type, t.goal_value, t.category,
                   attempt.challenge_result, attempt.attempted_at,
                   stats.entrants, stats.passes
              FROM internal.challenge_instance i
              JOIN internal.challenge_template t ON t.template_id = i.template_id
              LEFT JOIN LATERAL (
                  SELECT s.challenge_result, s.created_at AS attempted_at
                    FROM internal.sim_season s
                   WHERE s.challenge_instance_id = i.instance_id AND s.user_id = %(user_id)s
                   ORDER BY (s.challenge_result = 'passed') DESC, s.created_at DESC
                   LIMIT 1
              ) attempt ON TRUE
              LEFT JOIN LATERAL (
                  SELECT COUNT(*)::int AS entrants,
                         COUNT(*) FILTER (WHERE per_team.passed)::int AS passes
                    FROM (
                        SELECT bool_or(s.challenge_result = 'passed') AS passed
                          FROM internal.sim_season s
                         WHERE s.challenge_instance_id = i.instance_id
                         GROUP BY s.team_id
                    ) per_team
              ) stats ON TRUE
             WHERE i.instance_id = %(instance_id)s
            """,
            {'instance_id': instance_id, 'user_id': user_id},
        )
        if not rows:
            return None
        row = rows[0]
        row['instance_id'] = str(row['instance_id'])
        row['template_id'] = str(row['template_id'])
        return row

    def get_latest_challenge_player_filters(self, template_id: str) -> dict | None:
        """`player_filters` of the newest instance of `template_id` (falling back to the template's
        own when it has no instance yet). A challenge team only carries `origin_template_id`, and
        its stored `player_filters` deliberately leave out the challenge's roster rules
        (`required_players`, `min_team_defense_*`), so drafting looks them up here."""
        if not self.connection or not template_id:
            return None
        rows = self.execute_query(
            """
            SELECT COALESCE(
                       (SELECT i.player_filters FROM internal.challenge_instance i
                         WHERE i.template_id = t.template_id
                         ORDER BY i.created_at DESC LIMIT 1),
                       t.player_filters
                   ) AS player_filters
              FROM internal.challenge_template t
             WHERE t.template_id = %(template_id)s
            """,
            {'template_id': template_id},
        )
        return (rows[0].get('player_filters') or None) if rows else None

    def fetch_active_challenges(self, user_id: str | None = None) -> list[dict]:
        """Active (unexpired) challenge instances joined to their template, soonest-expiring
        first. When user_id is given, attaches the caller's own best attempt at each instance -
        a pass beats a fail, and among same-result attempts the most recent wins."""
        if not self.connection:
            return []
        rows = self.execute_query(
            """
            SELECT i.instance_id, i.template_id, i.year, i.replaces_abbr, i.pts_limit, i.roster_size, i.player_filters, i.beat_team_record, i.expires_at,
                   t.slug, t.title, t.description, t.goal_type, t.goal_value, t.category,
                   attempt.challenge_result, attempt.attempted_at,
                   stats.entrants, stats.passes
              FROM internal.challenge_instance i
              JOIN internal.challenge_template t ON t.template_id = i.template_id
              LEFT JOIN LATERAL (
                  SELECT s.challenge_result, s.created_at AS attempted_at
                    FROM internal.sim_season s
                   WHERE s.challenge_instance_id = i.instance_id AND s.user_id = %(user_id)s
                   ORDER BY (s.challenge_result = 'passed') DESC, s.created_at DESC
                   LIMIT 1
              ) attempt ON TRUE
              LEFT JOIN LATERAL (
                  SELECT COUNT(*)::int AS entrants,
                         COUNT(*) FILTER (WHERE per_team.passed)::int AS passes
                    FROM (
                        SELECT bool_or(s.challenge_result = 'passed') AS passed
                          FROM internal.sim_season s
                         WHERE s.challenge_instance_id = i.instance_id
                         GROUP BY s.team_id
                    ) per_team
              ) stats ON TRUE
             WHERE i.expires_at > NOW()
             ORDER BY i.expires_at ASC
            """,
            {'user_id': user_id},
        )
        for row in rows:
            row['instance_id'] = str(row['instance_id'])
            row['template_id'] = str(row['template_id'])
        return rows

    def remember(self, key: str, compute: Callable[[], Any]) -> Any:
        """`compute()`. `ReplayPostgresDB`, whose commands are rerun until every statement has a
        result, returns the first run's value instead, so a random pick can't change between runs."""
        return compute()

    def prune_expired_challenge_instances(self, older_than_days: int = 30) -> int:
        """Delete instance rows expired more than `older_than_days` ago. Returns the count
        removed. Safe at any time - `sim_season.challenge_instance_id` is ON DELETE SET NULL,
        so a played season is never orphaned or blocked by this."""
        if not self.connection:
            return 0
        with self.connection.cursor() as cur:
            cur.execute(
                "DELETE FROM internal.challenge_instance WHERE expires_at < NOW() - make_interval(days => %s) RETURNING instance_id",
                (older_than_days,),
            )
            return len(cur.fetchall())

    def create_challenge_template(
        self, slug: str, title: str, description: str, goal_type: str, goal_value: dict | None,
        pts_limit: int | None, year_pool: str, replaces_pool: str, active: bool = True,
        player_filters: dict | None = None, category: str = 'themed', roster_size: int = 25,
    ) -> str:
        if not self.connection:
            raise RuntimeError("No database connection")
        with self.connection.cursor() as cur:
            cur.execute(
                """
                INSERT INTO internal.challenge_template
                    (slug, title, description, goal_type, goal_value, pts_limit, roster_size, year_pool, replaces_pool, active, player_filters, category)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING template_id
                """,
                (
                    slug, title, description, goal_type,
                    extras.Json(goal_value) if goal_value is not None else None,
                    pts_limit, roster_size, year_pool, replaces_pool, active,
                    extras.Json(player_filters) if player_filters is not None else None,
                    category,
                ),
            )
            return str(cur.fetchone()[0])

    def list_challenge_templates(self) -> list[dict]:
        """Every template, active or not - for CLI/admin listing (contrast with
        `list_active_challenge_templates`, which the generator uses and only wants active ones).

        Each row also carries `last_instanced_at` (newest instance `created_at`, or null) and
        `live_instance_count` (unexpired instances) so the admin UI can show rotation status
        without a second query."""
        rows = self.execute_query(
            "SELECT t.template_id, t.slug, t.title, t.description, t.goal_type, t.goal_value, "
            "t.pts_limit, t.roster_size, t.year_pool, t.replaces_pool, t.active, t.player_filters, "
            "t.category, t.created_at, MAX(i.created_at) AS last_instanced_at, "
            "COUNT(i.instance_id) FILTER (WHERE i.expires_at > NOW()) AS live_instance_count "
            "FROM internal.challenge_template t "
            "LEFT JOIN internal.challenge_instance i ON i.template_id = t.template_id "
            "GROUP BY t.template_id ORDER BY t.created_at DESC"
        )
        for row in rows:
            row['template_id'] = str(row['template_id'])
        return rows

    _CHALLENGE_TEMPLATE_EDITABLE = (
        'slug', 'title', 'description', 'goal_type', 'goal_value', 'pts_limit', 'roster_size',
        'year_pool', 'replaces_pool', 'active', 'player_filters', 'category',
    )

    def update_challenge_template(self, template_id: str, fields: dict) -> dict | None:
        """Patch an existing template. Only keys in `_CHALLENGE_TEMPLATE_EDITABLE` are applied;
        `goal_value` / `player_filters` are JSON-encoded. Returns the updated row, or None if no
        template has that id."""
        if not self.connection:
            raise RuntimeError("No database connection")
        updates = {k: v for k, v in fields.items() if k in self._CHALLENGE_TEMPLATE_EDITABLE}
        if not updates:
            return self.get_challenge_template(template_id)
        json_cols = {'goal_value', 'player_filters'}
        set_clause = ', '.join(f"{col} = %s" for col in updates)
        values = [
            extras.Json(val) if col in json_cols and val is not None else val
            for col, val in updates.items()
        ]
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                f"UPDATE internal.challenge_template SET {set_clause} "
                "WHERE template_id = %s RETURNING *",
                (*values, template_id),
            )
            row = cur.fetchone()
        if row:
            row = dict(row)
            row['template_id'] = str(row['template_id'])
        return row

    def delete_challenge_template(self, template_id: str) -> str:
        """Delete a template. Returns 'not_found', 'in_use' (a live instance still references it -
        deactivate instead), or 'ok' (deleted, along with any of its already-expired instances)."""
        if not self.connection:
            raise RuntimeError("No database connection")
        with self.connection.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM internal.challenge_template WHERE template_id = %s", (template_id,)
            )
            if cur.fetchone() is None:
                return 'not_found'
            cur.execute(
                "SELECT 1 FROM internal.challenge_instance "
                "WHERE template_id = %s AND expires_at > NOW() LIMIT 1",
                (template_id,),
            )
            if cur.fetchone() is not None:
                return 'in_use'
            cur.execute("DELETE FROM internal.challenge_instance WHERE template_id = %s", (template_id,))
            cur.execute("DELETE FROM internal.challenge_template WHERE template_id = %s", (template_id,))
        return 'ok'

    def expire_challenge_instance(self, instance_id: str) -> str:
        """Take a live instance offline by setting its `expires_at` to now. Returns 'not_found',
        'already_expired', or 'ok'. The row (and any attempts) is kept; the next rotation prunes it."""
        if not self.connection:
            raise RuntimeError("No database connection")
        with self.connection.cursor() as cur:
            cur.execute(
                "UPDATE internal.challenge_instance SET expires_at = NOW() "
                "WHERE instance_id = %s AND expires_at > NOW()",
                (instance_id,),
            )
            if cur.rowcount:
                return 'ok'
            cur.execute("SELECT 1 FROM internal.challenge_instance WHERE instance_id = %s", (instance_id,))
            return 'already_expired' if cur.fetchone() else 'not_found'

    def list_active_challenge_templates(self) -> list[dict]:
        """Every template flagged active, each with `last_instanced_at` (the newest instance's
        `created_at`, or null if never generated) - the generator rotates one template per
        category per cycle, least-recently-instanced first.

        `goal_type`/`goal_value` are included so the generator can enforce goal-specific
        constraints (e.g. a `beat_team_record` instance must never replace the target club).
        """
        return self.execute_query(
            "SELECT t.template_id, t.slug, t.title, t.pts_limit, t.roster_size, t.year_pool, "
            "t.replaces_pool, t.player_filters, t.category, t.goal_type, t.goal_value, "
            "MAX(i.created_at) AS last_instanced_at "
            "FROM internal.challenge_template t "
            "LEFT JOIN internal.challenge_instance i ON i.template_id = t.template_id "
            "WHERE t.active = TRUE "
            "GROUP BY t.template_id"
        )

    def get_challenge_template(self, template_id: str) -> dict | None:
        """One template by id, active or not, with all columns."""
        rows = self.execute_query(
            "SELECT * FROM internal.challenge_template WHERE template_id = %s", (template_id,)
        )
        if not rows:
            return None
        rows[0]['template_id'] = str(rows[0]['template_id'])
        return rows[0]

    def get_challenge_template_by_slug(self, slug: str) -> dict | None:
        """One template by slug, active or not - backs `challenges instance <slug>`, the manual
        override that instances a specific template outside the category rotation."""
        rows = self.execute_query(
            "SELECT template_id, slug, title, pts_limit, roster_size, year_pool, replaces_pool, "
            "player_filters, category, goal_type, goal_value, active "
            "FROM internal.challenge_template WHERE slug = %s",
            (slug,),
        )
        return rows[0] if rows else None

    def has_unexpired_challenge_instance(self, template_id: str) -> bool:
        rows = self.execute_query(
            "SELECT 1 FROM internal.challenge_instance WHERE template_id = %s AND expires_at > NOW() LIMIT 1",
            (template_id,),
        )
        return bool(rows)

    def has_unexpired_challenge_instance_for_category(self, category: str) -> bool:
        """True if any active-or-not template in `category` has a live instance - the category
        rotation skips a whole category while one of its challenges is still playable."""
        rows = self.execute_query(
            "SELECT 1 FROM internal.challenge_instance i "
            "JOIN internal.challenge_template t ON t.template_id = i.template_id "
            "WHERE t.category = %s AND i.expires_at > NOW() LIMIT 1",
            (category,),
        )
        return bool(rows)

    def create_challenge_instance(
        self, template_id: str, year: int, replaces_abbr: str, pts_limit: int | None,
        expires_in_days: int = 7, player_filters: dict | None = None, roster_size: int = 25,
        beat_team_record: dict | None = None,
    ) -> str:
        if not self.connection:
            raise RuntimeError("No database connection")
        with self.connection.cursor() as cur:
            cur.execute(
                """
                INSERT INTO internal.challenge_instance (template_id, year, replaces_abbr, pts_limit, roster_size, player_filters, beat_team_record, expires_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, NOW() + make_interval(days => %s))
                RETURNING instance_id
                """,
                (
                    template_id, year, replaces_abbr, pts_limit, roster_size,
                    extras.Json(player_filters) if player_filters is not None else None,
                    extras.Json(beat_team_record) if beat_team_record is not None else None,
                    expires_in_days,
                ),
            )
            return str(cur.fetchone()[0])

    def create_sim_job(self, user_id: str | None, team_id: str | None, config: dict) -> str:
        """Insert a queued job and return its id."""
        if not self.connection:
            raise RuntimeError("No database connection")
        with self.connection.cursor() as cur:
            cur.execute(
                """
                INSERT INTO internal.sim_job (user_id, team_id, status, phase, config, expires_at)
                VALUES (%s, %s, 'queued', 'Queued', %s, NOW() + %s * INTERVAL '1 hour')
                RETURNING job_id
                """,
                (user_id, team_id, extras.Json(config), self.SIM_JOB_TTL_HOURS),
            )
            return str(cur.fetchone()[0])

    def merge_sim_job_config(self, job_id: str, patch: dict) -> None:
        """Shallow-merge keys into a job's stored `config` echo.

        The echo is written at queue time, but the fields naming the real clubs involved
        (`replaces`, `focus_abbr`, `takeovers`) aren't known until the worker resolves them against
        the season's standings - an MLB Stats API call that deliberately does not happen in the
        request. This is how the worker fills them in once it has them, so the progress screen can
        name the club the user is playing as.

        Purely cosmetic: `||` on a missing/NULL config would yield NULL, so the COALESCE keeps a
        job whose echo somehow went missing from losing its config entirely.
        """
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute(
                """
                UPDATE internal.sim_job
                   SET config = COALESCE(config, '{}'::jsonb) || %s::jsonb
                 WHERE job_id = %s
                """,
                (extras.Json(patch), job_id),
            )

    def ensure_sim_job_progress_column(self) -> None:
        """Lazily add the `sim_job` live-progress + forensic columns so a deploy that hasn't run
        `build_sim_job_table` still streams progress and records where a hung job died
        (`last_status`, `dyno`). Called once per worker run rather than on every progress write,
        which fires ~once a second."""
        if not self.connection:
            return
        global _sim_job_forensic_columns_ready
        with self.connection.cursor() as cur:
            cur.execute("ALTER TABLE internal.sim_job ADD COLUMN IF NOT EXISTS progress_games JSONB;")
            cur.execute("ALTER TABLE internal.sim_job ADD COLUMN IF NOT EXISTS progress_games_total INT;")
            cur.execute("ALTER TABLE internal.sim_job ADD COLUMN IF NOT EXISTS last_status TEXT;")
            cur.execute("ALTER TABLE internal.sim_job ADD COLUMN IF NOT EXISTS dyno TEXT;")
            cur.execute("ALTER TABLE internal.sim_job ADD COLUMN IF NOT EXISTS memory JSONB;")
        _sim_job_forensic_columns_ready = True

    def update_sim_job_progress(
        self, job_id: str, phase: str | None = None, games_completed: int | None = None,
        games_total: int | None = None, progress_games: list | None = None,
        progress_games_total: int | None = None, last_status: str | None = None,
        dyno: str | None = None,
    ) -> bool:
        """Mark the job running and record progress. Called from the worker thread on its own
        connection - it cannot share the one the simulation is using.

        `progress_games` is the takeover club's running game-by-game record so far - streamed so
        the web progress screen can animate a live win% chart - and `progress_games_total` is that
        club's full scheduled game count (the chart's fixed x-axis max). `last_status` is the most
        recent raw setup/roster breadcrumb and `dyno` the worker's process id - both purely for
        explaining a hung job. COALESCE keeps the last value when a write omits any of them, so a
        plain progress tick never wipes them. Assumes `ensure_sim_job_progress_column` has already
        run this process (the worker calls it before the first progress write).

        Returns False if the row has left the queued/running state out from under it - a user
        cancel, or the in-process watchdog (`_SIM_MAX_RUNTIME_SECONDS`) failing it for running too
        long - which the worker treats as a signal to stop simulating (see `SimCancelled`).
        """
        if not self.connection:
            return True
        with self.connection.cursor() as cur:
            cur.execute(
                """
                UPDATE internal.sim_job
                   SET status          = 'running',
                       phase           = COALESCE(%s, phase),
                       games_completed = COALESCE(%s, games_completed),
                       games_total     = COALESCE(%s, games_total),
                       progress_games  = COALESCE(%s, progress_games),
                       progress_games_total = COALESCE(%s, progress_games_total),
                       last_status     = COALESCE(%s, last_status),
                       dyno            = COALESCE(%s, dyno),
                       updated_at      = NOW()
                 WHERE job_id = %s AND status IN ('queued', 'running')
                """,
                (phase, games_completed, games_total,
                 extras.Json(progress_games) if progress_games is not None else None,
                 progress_games_total, last_status, dyno, job_id),
            )
            return cur.rowcount > 0

    def record_sim_job_memory(self, job_id: str, memory: dict) -> None:
        """Store the worker process's memory readings for a run (`rss_start_mb`, `rss_end_mb`,
        `peak_start_mb`, `peak_end_mb`). Written after the job is terminal, so unlike the progress
        writes this has no status guard. Ensures the column itself, so a run that failed before
        `ensure_sim_job_progress_column` still records its memory."""
        if not self.connection:
            return
        if not _sim_job_forensic_columns_ready:
            self.ensure_sim_job_progress_column()
        with self.connection.cursor() as cur:
            cur.execute(
                "UPDATE internal.sim_job SET memory = %s WHERE job_id = %s",
                (extras.Json(memory), job_id),
            )

    def finish_sim_job(self, job_id: str, error: str | None = None, error_context: dict | None = None) -> None:
        """Terminal update. The result itself lives on `sim_season`, not here.

        `error_context` is optional structured detail for the failure (e.g. the game state a
        `GameStuckError` carries), stored alongside the human-readable `error` summary. The
        `error_context` column is added lazily here rather than by a migration step so a deploy
        that hasn't run `build_sim_job_table` still completes jobs normally.

        Only touches a job still in `queued`/`running` - so a race with a user cancel, or with the
        worker's own watchdog timing it out, can't stomp a row that already reached a terminal
        state back to failed/succeeded.
        """
        if not self.connection:
            return
        status = 'failed' if error else 'succeeded'
        phase = 'Failed' if error else 'Complete'
        with self.connection.cursor() as cur:
            if error_context is not None:
                # ONLY TOUCHED ON A STRUCTURED FAILURE - THE COMMON SUCCESS/CANCEL PATHS NEVER
                # NAME THIS COLUMN, SO A DEPLOY THAT HASN'T RUN `build_sim_job_table` STILL WORKS.
                cur.execute("ALTER TABLE internal.sim_job ADD COLUMN IF NOT EXISTS error_context JSONB;")
                cur.execute(
                    """
                    UPDATE internal.sim_job
                       SET status = %s, error = %s, error_context = %s, phase = %s,
                           updated_at = NOW(), finished_at = NOW()
                     WHERE job_id = %s AND status IN ('queued', 'running')
                    """,
                    (status, error, extras.Json(error_context), phase, job_id),
                )
            else:
                cur.execute(
                    """
                    UPDATE internal.sim_job
                       SET status = %s, error = %s, phase = %s,
                           updated_at = NOW(), finished_at = NOW()
                     WHERE job_id = %s AND status IN ('queued', 'running')
                    """,
                    (status, error, phase, job_id),
                )

    def cancel_sim_job(self, job_id: str, user_id: str) -> bool:
        """User-initiated cancel. Only affects a job still in flight and owned by this user.

        The worker thread notices on its next progress write (see `update_sim_job_progress`) and
        stops simulating - this just flips the terminal state so the API responds immediately.
        """
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute(
                """
                UPDATE internal.sim_job
                   SET status = 'cancelled', error = 'Cancelled by user.', phase = 'Cancelled',
                       updated_at = NOW(), finished_at = NOW()
                 WHERE job_id = %s AND user_id = %s AND status IN ('queued', 'running')
                """,
                (job_id, user_id),
            )
            return cur.rowcount > 0

    def is_sim_job_cancelled(self, job_id: str) -> bool:
        """Cheap terminal-state check, used right after a simulation finishes to catch a cancel
        that landed in the window since the last progress write."""
        if not self.connection:
            return False
        rows = self.execute_query("SELECT status FROM internal.sim_job WHERE job_id = %s", (job_id,))
        return bool(rows) and rows[0]['status'] == 'cancelled'

    def is_sim_job_terminal(self, job_id: str) -> bool:
        """True if the job has reached any terminal state (succeeded / failed / cancelled) or no
        longer exists. The worker's `finally` guard uses this to decide whether it still needs to
        close the row out itself rather than leave it for the stale-job reaper."""
        if not self.connection:
            return True
        rows = self.execute_query("SELECT status FROM internal.sim_job WHERE job_id = %s", (job_id,))
        return not rows or rows[0]['status'] in ('succeeded', 'failed', 'cancelled')

    def get_sim_job(self, job_id: str, user_id: str | None = None) -> dict | None:
        """Fetch a job's progress. A job with no user_id is public; otherwise owner-only."""
        if not self.connection:
            return None
        self.reap_stale_sim_jobs()
        rows = self.execute_query(
            """
            SELECT job_id, user_id, team_id, status, phase, games_completed, games_total,
                   config, error, progress_games, progress_games_total, created_at, updated_at, finished_at,
                   last_status, dyno
              FROM internal.sim_job
             WHERE job_id = %s AND (user_id IS NULL OR user_id = %s)
            """,
            (job_id, user_id),
        )
        if not rows:
            return None
        row = dict(rows[0])
        row['job_id'] = str(row['job_id'])
        row['team_id'] = str(row['team_id']) if row['team_id'] else None
        return row

    def get_active_sim_job(self, user_id: str) -> dict | None:
        """This user's in-flight job, if any - at most one, since starting a new one is blocked
        while another is queued/running. Reaps stale rows first so a job nobody has polled can't
        permanently block a new one from starting."""
        if not self.connection:
            return None
        self.reap_stale_sim_jobs()
        rows = self.execute_query(
            """
            SELECT job_id, team_id, phase, games_completed, games_total, created_at
              FROM internal.sim_job
             WHERE user_id = %s AND status IN ('queued','running')
             ORDER BY created_at DESC
             LIMIT 1
            """,
            (user_id,),
        )
        if not rows:
            return None
        row = dict(rows[0])
        row['job_id'] = str(row['job_id'])
        row['team_id'] = str(row['team_id']) if row['team_id'] else None
        return row

    def reap_stale_sim_jobs(self) -> None:
        """Fail jobs whose worker stopped reporting.

        The runner is a thread inside the web process, so a dyno restart or crash leaves a row
        stuck in 'running' forever. Anything silent past the stale window is declared dead - the
        recorded `error` captures the last phase, the last raw setup breadcrumb, how far into the
        schedule it got, how long it had been silent, and which process it was on, so the row
        says *where* it died instead of just that it did.
        """
        if not self.connection:
            return
        global _sim_job_forensic_columns_ready
        with self.connection.cursor() as cur:
            if not _sim_job_forensic_columns_ready:
                cur.execute("ALTER TABLE internal.sim_job ADD COLUMN IF NOT EXISTS last_status TEXT;")
                cur.execute("ALTER TABLE internal.sim_job ADD COLUMN IF NOT EXISTS dyno TEXT;")
                cur.execute("ALTER TABLE internal.sim_job ADD COLUMN IF NOT EXISTS memory JSONB;")
                _sim_job_forensic_columns_ready = True
            cur.execute(
                """
                UPDATE internal.sim_job
                   SET status = 'failed', finished_at = NOW(), updated_at = NOW(),
                       phase = 'Failed',
                       error = COALESCE(
                           error,
                           'Simulation stopped responding'
                           || ' in phase "' || COALESCE(NULLIF(phase, ''), '?') || '"'
                           || CASE WHEN games_total > 0
                                   THEN ' at game ' || games_completed || '/' || games_total
                                   ELSE '' END
                           || CASE WHEN NULLIF(last_status, '') IS NOT NULL
                                   THEN ' (last: ' || last_status || ')' ELSE '' END
                           || ' - silent for '
                           || EXTRACT(EPOCH FROM (NOW() - COALESCE(updated_at, created_at, NOW())))::int || 's'
                           || CASE WHEN dyno IS NOT NULL THEN ' on ' || dyno ELSE '' END
                       )
                 WHERE status IN ('queued','running')
                   AND updated_at < NOW() - %s * INTERVAL '1 minute'
                """,
                (self.SIM_JOB_STALE_MINUTES,),
            )
            cur.execute("DELETE FROM internal.sim_job WHERE expires_at IS NOT NULL AND expires_at < NOW()")

    def record_sim_season(
        self, job_id: str, user_id: str | None, team_id: str | None, team: dict, summary: dict,
        challenge_instance_id: str | None = None, challenge_result: str | None = None,
        won_pennant: bool | None = None, roster_points: int | None = None,
    ) -> None:
        """Permanently record a played season, result included. Idempotent on job_id.

        `challenge_instance_id`/`challenge_result`/`won_pennant` are only set for a challenge run
        (all null otherwise); `roster_points` is set for every run - it powers the wins-per-point
        leaderboard sort regardless of whether this was a challenge.
        """
        if not self.connection:
            return
        team_season = summary.get('team') or {}
        identity = team_season.get('identity') or {}
        with self.connection.cursor() as cur:
            cur.execute(
                """
                INSERT INTO internal.sim_season (
                    job_id, user_id, team_id, team_name, team_abbreviation,
                    primary_color, secondary_color, year, showdown_set, replaced_abbr,
                    wins, losses, win_pct, points, division, division_rank,
                    made_playoffs, is_champion, longest_win_streak, seed, summary,
                    challenge_instance_id, challenge_result, won_pennant, roster_points
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (job_id) DO NOTHING
                """,
                (
                    job_id, user_id, team_id,
                    team.get('name') or identity.get('name'),
                    team.get('abbreviation') or identity.get('abbreviation'),
                    # An open sim has no takeover team, so fall back to the club's real colors
                    team.get('primary_color') or identity.get('primary_color'),
                    team.get('secondary_color') or identity.get('secondary_color'),
                    summary.get('year'), summary.get('set'), team_season.get('replaced_abbr'),
                    team_season.get('wins', 0), team_season.get('losses', 0),
                    team_season.get('win_pct', 0), team_season.get('points', 0),
                    team_season.get('division'), team_season.get('division_rank'),
                    team_season.get('made_playoffs', False), team_season.get('is_champion', False),
                    team_season.get('longest_win_streak', 0), summary.get('seed'),
                    extras.Json(summary),
                    challenge_instance_id, challenge_result, won_pennant, roster_points,
                ),
            )

    def fetch_sim_leaderboard(
        self, user_id: str | None = None, year: int | None = None, per_season_limit: int = 25,
        sort: str = 'wins',
    ) -> list[dict]:
        """Seasons that have been played, each with its ranked entries - one row per team,
        showing that team's best run at the season.

        Entries rank within their own group: a challenge run only competes against other runs at
        the same challenge instance, and open-play runs (no challenge) only against each other -
        comparing wins across different budgets/goals would be meaningless otherwise. Rows arrive
        ordered so callers can split each season into an open-play group followed by one group per
        challenge instance, alphabetically by title.

        Visibility is joined live against `user_teams.is_public`, so a team turned private drops
        off other users' boards immediately. A user always sees their own entries, which is why
        a rank is "among the entries this viewer can see" rather than a global position.

        Args:
          user_id: Viewer. Used to mark their own rows and to include their private teams.
          year: Restrict to a single season.
          per_season_limit: Teams kept per season, per group.
          sort: 'wins' (default - best record) or 'efficiency' (best wins per roster point spent,
            the "GM efficiency" view - works for every season, not just challenge runs). Anything
            else falls back to 'wins'.
        """
        if not self.connection:
            return []
        # NOT AN F-STRING OF THE `sort` ARGUMENT ITSELF - CHOSEN FROM TWO FIXED SQL LITERALS BY
        # STRICT EQUALITY, SO THIS CANNOT BECOME A SQL INJECTION VECTOR.
        rank_order = (
            "(CASE WHEN roster_points > 0 THEN wins::float / roster_points ELSE 0 END) DESC, wins DESC, created_at ASC"
            if sort == 'efficiency' else
            "wins DESC, win_pct DESC, is_champion DESC, created_at ASC"
        )
        rows = self.execute_query(
            f"""
            -- COLUMNS ARE ENUMERATED RATHER THAN `l.*`: THE SUMMARY BLOB IS ~70 KB A ROW AND
            -- MUST NOT BE CARRIED THROUGH THE WINDOW FUNCTIONS JUST TO BE DISCARDED.
            WITH visible AS (
                SELECT l.entry_id, l.job_id, l.team_id, l.team_name, l.team_abbreviation,
                       l.primary_color, l.secondary_color, l.year, l.showdown_set, l.replaced_abbr,
                       l.wins, l.losses, l.win_pct, l.points, l.division, l.division_rank,
                       l.made_playoffs, l.is_champion, l.longest_win_streak, l.seed, l.created_at,
                       l.roster_points, l.challenge_instance_id, l.challenge_result,
                       ct.title AS challenge_title, ct.slug AS challenge_slug, ct.description AS challenge_description,
                       ci.starts_at AS challenge_starts_at, ci.expires_at AS challenge_expires_at,
                       p.username AS creator_username,
                       us.avatar_url AS creator_avatar_url,
                       us.default_primary_color AS creator_primary_color,
                       (l.user_id IS NOT DISTINCT FROM %(user_id)s) AS is_own
                  FROM internal.sim_season l
                  JOIN internal.user_teams t ON t.team_id = l.team_id
                  LEFT JOIN public.profiles p ON p.id::text = l.user_id
                  LEFT JOIN internal.user_settings us ON us.user_id = l.user_id
                  LEFT JOIN internal.challenge_instance ci ON ci.instance_id = l.challenge_instance_id
                  LEFT JOIN internal.challenge_template ct ON ct.template_id = ci.template_id
                 WHERE (t.is_public = TRUE OR l.user_id IS NOT DISTINCT FROM %(user_id)s)
                   AND (%(year)s IS NULL OR l.year = %(year)s)
            ),
            -- One row per team per group per season: its best run. Without this a team that
            -- replays a season/challenge would occupy several slots and crowd out everyone else.
            best_per_team AS (
                SELECT *,
                       ROW_NUMBER() OVER (
                           PARTITION BY year, team_id, challenge_instance_id ORDER BY {rank_order}
                       ) AS run_rank,
                       COUNT(*) OVER (PARTITION BY year, team_id, challenge_instance_id) AS attempts
                  FROM visible
            ),
            ranked AS (
                SELECT *,
                       ROW_NUMBER() OVER (
                           PARTITION BY year, challenge_instance_id ORDER BY {rank_order}
                       ) AS rank
                  FROM best_per_team
                 WHERE run_rank = 1
            )
            SELECT entry_id, job_id, team_id, team_name, team_abbreviation,
                   primary_color, secondary_color, year, showdown_set, replaced_abbr,
                   wins, losses, win_pct, points, division, division_rank,
                   made_playoffs, is_champion, longest_win_streak, seed, created_at,
                   roster_points, challenge_instance_id, challenge_result,
                   challenge_title, challenge_slug, challenge_description,
                   challenge_starts_at, challenge_expires_at, creator_username,
                   creator_avatar_url, creator_primary_color, is_own, rank, attempts
              FROM ranked
             WHERE rank <= %(limit)s
             ORDER BY year DESC, (challenge_instance_id IS NOT NULL) ASC, challenge_title ASC,
                      challenge_instance_id ASC, rank ASC
            """,
            {'user_id': user_id, 'year': year, 'limit': per_season_limit},
        )
        for row in rows:
            row['job_id'] = str(row['job_id']) if row['job_id'] else None
            row['team_id'] = str(row['team_id']) if row['team_id'] else None
            row['challenge_instance_id'] = str(row['challenge_instance_id']) if row['challenge_instance_id'] else None
        return rows

    # COLUMNS SHARED BY THE HISTORY LIST AND THE LEADERBOARD. THE SUMMARY IS DELIBERATELY ABSENT -
    # IT IS ~70 KB A ROW AND ONLY THE DETAIL FETCH NEEDS IT.
    _SIM_SEASON_LIST_COLUMNS = """
        s.entry_id, s.job_id, s.team_id, s.team_name, s.team_abbreviation,
        s.primary_color, s.secondary_color, s.year, s.showdown_set, s.replaced_abbr,
        s.wins, s.losses, s.win_pct, s.points, s.division, s.division_rank,
        s.made_playoffs, s.is_champion, s.longest_win_streak, s.seed, s.created_at,
        s.challenge_instance_id, s.challenge_result, s.won_pennant, s.roster_points,
        p.username AS creator_username,
        us.avatar_url AS creator_avatar_url,
        us.default_primary_color AS creator_primary_color
    """

    # Pairs with `_SIM_SEASON_LIST_COLUMNS` - every query selecting those columns must also carry
    # these joins so the creator's username/avatar resolve (both keyed by the auth user id as text).
    _SIM_SEASON_LIST_JOINS = """
        LEFT JOIN public.profiles p ON p.id::text = s.user_id
        LEFT JOIN internal.user_settings us ON us.user_id = s.user_id
    """

    @staticmethod
    def _stringify_sim_season_ids(rows: list[dict]) -> list[dict]:
        for row in rows:
            row['job_id'] = str(row['job_id']) if row.get('job_id') else None
            row['team_id'] = str(row['team_id']) if row.get('team_id') else None
            row['challenge_instance_id'] = str(row['challenge_instance_id']) if row.get('challenge_instance_id') else None
        return rows

    def fetch_sim_season(self, job_id: str, user_id: str | None = None) -> dict | None:
        """One played season with its full result.

        Readable when the team is public or the viewer owns the season, matching the leaderboard's
        visibility rule so a link shared from the board resolves for whoever can already see it.
        An open sim has no `team_id` at all (no roster to own), so it is always readable - a
        `LEFT JOIN` rather than an inner join, or the row would never resolve for anyone.
        """
        if not self.connection:
            return None
        rows = self.execute_query(
            f"""
            SELECT {self._SIM_SEASON_LIST_COLUMNS}, s.summary,
                   (s.user_id IS NOT DISTINCT FROM %s) AS is_own
              FROM internal.sim_season s
              LEFT JOIN internal.user_teams t ON t.team_id = s.team_id
              {self._SIM_SEASON_LIST_JOINS}
             WHERE s.job_id = %s
               AND (s.team_id IS NULL OR t.is_public = TRUE OR s.user_id IS NOT DISTINCT FROM %s)
            """,
            (user_id, job_id, user_id),
        )
        if not rows:
            return None
        season = self._stringify_sim_season_ids(rows)[0]
        if season.get('challenge_instance_id'):
            season['challenge_standing'] = self.get_challenge_standing(job_id, user_id)
        return season

    def get_challenge_standing(self, job_id: str, user_id: str | None = None) -> dict | None:
        """Where one challenge run lands on its instance's leaderboard - for the result screen's
        "Attempt #N / #rank of M / New best" callout.

        Returns None for a non-challenge run. `rank`/`attempts`/`best_job_id` describe the run's
        team within the `(year, challenge_instance)` group, collapsed to each team's best run and
        ranked by record (matching the leaderboard's default 'wins' sort). Visibility mirrors
        `fetch_sim_leaderboard`: public teams plus the viewer's own.
        """
        if not self.connection:
            return None
        target_rows = self.execute_query(
            """
            SELECT s.year, s.team_id, s.challenge_instance_id, s.wins, s.roster_points, ci.pts_limit
              FROM internal.sim_season s
              JOIN internal.challenge_instance ci ON ci.instance_id = s.challenge_instance_id
             WHERE s.job_id = %(job_id)s AND s.challenge_instance_id IS NOT NULL
            """,
            {'job_id': job_id},
        )
        if not target_rows:
            return None
        target = target_rows[0]
        rows = self.execute_query(
            """
            WITH visible AS (
                SELECT s.job_id, s.team_id, s.wins, s.win_pct, s.is_champion, s.created_at
                  FROM internal.sim_season s
                  JOIN internal.user_teams ut ON ut.team_id = s.team_id
                 WHERE s.year = %(year)s
                   AND s.challenge_instance_id = %(instance_id)s
                   AND (ut.is_public = TRUE OR s.user_id IS NOT DISTINCT FROM %(user_id)s)
            ),
            best_per_team AS (
                SELECT *,
                       ROW_NUMBER() OVER (
                           PARTITION BY team_id
                           ORDER BY wins DESC, win_pct DESC, is_champion DESC, created_at ASC
                       ) AS run_rank,
                       COUNT(*) OVER (PARTITION BY team_id) AS attempts
                  FROM visible
            )
            SELECT job_id, team_id, attempts,
                   ROW_NUMBER() OVER (
                       ORDER BY wins DESC, win_pct DESC, is_champion DESC, created_at ASC
                   ) AS rank
              FROM best_per_team
             WHERE run_rank = 1
             ORDER BY rank
            """,
            {'year': target['year'], 'instance_id': target['challenge_instance_id'], 'user_id': user_id},
        )
        team_id = str(target['team_id'])
        my_row = next((r for r in rows if str(r['team_id']) == team_id), None)
        best_job_id = str(my_row['job_id']) if my_row else None
        return {
            'rank': my_row['rank'] if my_row else None,
            'entrants': len(rows),
            'attempts': my_row['attempts'] if my_row else 1,
            'is_best': best_job_id == str(job_id),
            'best_job_id': best_job_id,
            'roster_points': target['roster_points'],
            'pts_limit': target['pts_limit'],
            'wins': target['wins'],
        }

    def fetch_user_sim_seasons(
        self, user_id: str, limit: int = 100, team_id: str | None = None, challenges_only: bool = False,
    ) -> list[dict]:
        """A user's own played seasons, newest first. Every run, not just their best."""
        if not self.connection:
            return []
        rows = self.execute_query(
            f"""
            SELECT {self._SIM_SEASON_LIST_COLUMNS}, TRUE AS is_own
              FROM internal.sim_season s
              {self._SIM_SEASON_LIST_JOINS}
             WHERE s.user_id = %s
               AND (%s IS NULL OR s.team_id = %s::uuid)
               AND (NOT %s OR s.challenge_instance_id IS NOT NULL)
             ORDER BY s.created_at DESC
             LIMIT %s
            """,
            (user_id, team_id, team_id, challenges_only, limit),
        )
        return self._stringify_sim_season_ids(rows)

    def fetch_team_sim_seasons(self, team_id: str, viewer_user_id: str | None = None, limit: int = 10) -> list[dict]:
        """Every season played with a given team, newest first, regardless of who ran it.

        A public team can be simulated by any signed-in user (`get_team`'s own visibility rule),
        so its history can span multiple users - unlike `fetch_user_sim_seasons`, which is one
        viewer's own runs. Visibility here is at the team level: callers are expected to already
        know the viewer can see this team (they're looking at its detail page), so the only check
        is that the team is public or the viewer owns it - not a per-row owner check.
        """
        if not self.connection:
            return []
        rows = self.execute_query(
            f"""
            SELECT {self._SIM_SEASON_LIST_COLUMNS}, (s.user_id IS NOT DISTINCT FROM %(viewer)s) AS is_own
              FROM internal.sim_season s
              JOIN internal.user_teams t ON t.team_id = s.team_id
              {self._SIM_SEASON_LIST_JOINS}
             WHERE s.team_id = %(team_id)s::uuid
               AND (t.is_public = TRUE OR t.user_id IS NOT DISTINCT FROM %(viewer)s)
             ORDER BY s.created_at DESC
             LIMIT %(limit)s
            """,
            {'team_id': team_id, 'viewer': viewer_user_id, 'limit': limit},
        )
        return self._stringify_sim_season_ids(rows)

    def fetch_recent_sim_seasons(
        self, exclude_user_id: str | None = None, limit: int = 5, challenges_only: bool = False,
    ) -> list[dict]:
        """The most recently played seasons across every OTHER user, newest first - a community
        activity feed rather than a ranking. Same visibility rule as the leaderboard (public teams,
        or team-less open sims), which works because challenge teams default to public - dropping a
        team to private removes its runs here too. The viewer's own runs are excluded when
        `exclude_user_id` is given so "Community" doesn't just echo their own "Mine" list.
        """
        if not self.connection:
            return []
        rows = self.execute_query(
            f"""
            SELECT {self._SIM_SEASON_LIST_COLUMNS}, FALSE AS is_own
              FROM internal.sim_season s
              LEFT JOIN internal.user_teams t ON t.team_id = s.team_id
              {self._SIM_SEASON_LIST_JOINS}
             WHERE (s.team_id IS NULL OR t.is_public = TRUE)
               AND (%(exclude_user)s IS NULL OR s.user_id IS DISTINCT FROM %(exclude_user)s)
               AND (NOT %(challenges_only)s OR s.challenge_instance_id IS NOT NULL)
             ORDER BY s.created_at DESC
             LIMIT %(limit)s
            """,
            {'exclude_user': exclude_user_id, 'limit': limit, 'challenges_only': challenges_only},
        )
        return self._stringify_sim_season_ids(rows)

    # ----------------------------------------------------------
    # MARK: - SIM LOBBY (MULTIPLAYER)
    # ----------------------------------------------------------

    # UNCLAIMED/ABANDONED LOBBIES DON'T LINGER THE WAY A PLAYED SEASON DOES - THEY EXPIRE FAST.
    SIM_LOBBY_TTL_HOURS = 24 * 3

    def build_sim_lobby_tables(self) -> None:
        """Create the sim_lobby + sim_lobby_member tables.

        `sim_season` stays one row per job with `team_id NULL` for a lobby's run, same as a solo
        open sim - membership (who claimed which club, with which team) lives entirely here.
        """
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS internal;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.sim_lobby (
                    lobby_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    host_user_id    TEXT NOT NULL,
                    join_code       TEXT NOT NULL UNIQUE,
                    year            INT  NOT NULL,
                    showdown_set    TEXT NOT NULL,
                    config          JSONB,
                    status          TEXT NOT NULL DEFAULT 'open',  -- open | running | finished
                    job_id          UUID,
                    created_at      TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                    expires_at      TIMESTAMP WITHOUT TIME ZONE
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sim_lobby_host ON internal.sim_lobby (host_user_id, created_at DESC);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sim_lobby_status ON internal.sim_lobby (status) WHERE status IN ('open','running');")

            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.sim_lobby_member (
                    lobby_id    UUID NOT NULL REFERENCES internal.sim_lobby(lobby_id) ON DELETE CASCADE,
                    user_id     TEXT NOT NULL,
                    club_abbr   TEXT NOT NULL,
                    team_id     UUID REFERENCES internal.user_teams(team_id) ON DELETE SET NULL,  -- NULL = follow only
                    joined_at   TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                    UNIQUE (lobby_id, club_abbr),  -- ONE CLAIMANT PER CLUB
                    UNIQUE (lobby_id, user_id)     -- ONE CLUB PER MEMBER
                );
            """)
            # HOW A MEMBER TAKING OVER A CLUB MANAGES IT (`ManagerPreference`). NULL = NEUTRAL
            cur.execute("ALTER TABLE internal.sim_lobby_member ADD COLUMN IF NOT EXISTS manager_preference JSONB;")

    def create_sim_lobby(self, host_user_id: str, join_code: str, year: int, showdown_set: str, config: dict) -> str:
        """Insert a new open lobby and return its id."""
        if not self.connection:
            raise RuntimeError("No database connection")
        with self.connection.cursor() as cur:
            cur.execute(
                """
                INSERT INTO internal.sim_lobby (host_user_id, join_code, year, showdown_set, config, expires_at)
                VALUES (%s, %s, %s, %s, %s, NOW() + %s * INTERVAL '1 hour')
                RETURNING lobby_id
                """,
                (host_user_id, join_code, year, showdown_set, extras.Json(config), self.SIM_LOBBY_TTL_HOURS),
            )
            return str(cur.fetchone()[0])

    @staticmethod
    def _stringify_sim_lobby_ids(row: dict) -> dict:
        row['lobby_id'] = str(row['lobby_id'])
        row['job_id'] = str(row['job_id']) if row.get('job_id') else None
        return row

    def get_sim_lobby(self, lobby_id: str) -> dict | None:
        """One lobby's own row. Visibility/membership checks belong to the caller - a lobby is
        joined by code/link, so there is no owner-only read restriction here."""
        if not self.connection:
            return None
        self.reap_stale_sim_lobbies()
        rows = self.execute_query(
            """
            SELECT lobby_id, host_user_id, join_code, year, showdown_set, config, status, job_id, created_at, expires_at
              FROM internal.sim_lobby WHERE lobby_id = %s::uuid
            """,
            (lobby_id,),
        )
        if not rows:
            return None
        return self._stringify_sim_lobby_ids(dict(rows[0]))

    def get_sim_lobby_by_code(self, join_code: str) -> dict | None:
        if not self.connection:
            return None
        self.reap_stale_sim_lobbies()
        rows = self.execute_query("SELECT lobby_id FROM internal.sim_lobby WHERE join_code = %s", (join_code,))
        if not rows:
            return None
        return self.get_sim_lobby(str(rows[0]['lobby_id']))

    def get_sim_lobby_members(self, lobby_id: str) -> list[dict]:
        if not self.connection:
            return []
        rows = self.execute_query(
            """
            SELECT m.user_id, m.club_abbr, m.team_id, m.joined_at, m.manager_preference,
                   t.name AS team_name, t.abbreviation AS team_abbreviation
              FROM internal.sim_lobby_member m
              LEFT JOIN internal.user_teams t ON t.team_id = m.team_id
             WHERE m.lobby_id = %s::uuid
             ORDER BY m.joined_at ASC
            """,
            (lobby_id,),
        )
        for row in rows:
            row['team_id'] = str(row['team_id']) if row['team_id'] else None
        return rows

    def claim_sim_lobby_club(self, lobby_id: str, user_id: str, club_abbr: str, team_id: str | None, manager_preference: dict | None = None) -> bool:
        """Insert or update the caller's own claim, so a member can switch clubs/teams before
        start. Returns False (instead of raising) when another member already holds `club_abbr` -
        the `(lobby_id, club_abbr)` unique constraint catches a race the app-level check can't
        (two members claiming the same club at once). The connection pool runs in autocommit
        mode, so a caught violation here doesn't leave the connection's next query stuck behind
        an aborted transaction.
        """
        if not self.connection:
            raise RuntimeError("No database connection")
        with self.connection.cursor() as cur:
            try:
                cur.execute(
                    """
                    INSERT INTO internal.sim_lobby_member (lobby_id, user_id, club_abbr, team_id, manager_preference)
                    VALUES (%s::uuid, %s, %s, %s::uuid, %s)
                    ON CONFLICT (lobby_id, user_id) DO UPDATE
                       SET club_abbr = EXCLUDED.club_abbr, team_id = EXCLUDED.team_id,
                           manager_preference = EXCLUDED.manager_preference
                    """,
                    (lobby_id, user_id, club_abbr, team_id, extras.Json(manager_preference) if manager_preference else None),
                )
            except psycopg2.errors.UniqueViolation:
                return False
        return True

    def leave_sim_lobby(self, lobby_id: str, user_id: str) -> None:
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute(
                "DELETE FROM internal.sim_lobby_member WHERE lobby_id = %s::uuid AND user_id = %s",
                (lobby_id, user_id),
            )

    def set_sim_lobby_running(self, lobby_id: str, job_id: str) -> None:
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute(
                "UPDATE internal.sim_lobby SET status = 'running', job_id = %s::uuid WHERE lobby_id = %s::uuid",
                (job_id, lobby_id),
            )

    def finish_sim_lobby(self, lobby_id: str) -> None:
        """Marks a running lobby's job as done. Called lazily from the lobby-state route once the
        underlying `sim_job` resolves, rather than from the worker thread - the worker doesn't
        know it's running for a lobby, only `sim_job.config`/`sim_lobby.job_id` link the two."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("UPDATE internal.sim_lobby SET status = 'finished' WHERE lobby_id = %s::uuid", (lobby_id,))

    def get_sim_lobby_by_job(self, job_id: str) -> dict | None:
        """The lobby a sim job was started for, if any (`lobby_id`, `host_user_id`, `year`)."""
        if not self.connection:
            return None
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT lobby_id::text AS lobby_id, host_user_id, year
                  FROM internal.sim_lobby WHERE job_id = %s::uuid
            """, (job_id,))
            row = cur.fetchone()
            return dict(row) if row else None

    def reap_stale_sim_lobbies(self) -> None:
        """Expire lobbies nobody ever started - a running/finished lobby is left alone even past
        its `expires_at`, since its job/result rows are the durable record at that point."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("DELETE FROM internal.sim_lobby WHERE status = 'open' AND expires_at IS NOT NULL AND expires_at < NOW()")

    # ----------------------------------------------------------
    # MARK: - LEAGUES
    # ----------------------------------------------------------

    def build_league_tables(self) -> None:
        """Create the league tables: league, league_slot, league_slot_manager, league_season, league_team, league_draft_pick.

        A slot is one team's place in a league for as long as the league runs. Who manages it can change
        (`league_slot_manager` keeps everyone who has), and one person can manage several. A league team
        is an ordinary `user_teams` row (source 'league') so lineup editing and sim
        loading work unchanged; `league_team` just ties it to a slot and a season. Seasons are
        never rewritten once complete, so a league's history reads straight from them.
        """
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS internal;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.league (
                    league_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    name                  VARCHAR(80) NOT NULL,
                    commissioner_user_id  TEXT NOT NULL,
                    join_code             TEXT NOT NULL UNIQUE,
                    showdown_set          TEXT NOT NULL,
                    edition_ids           UUID[] NOT NULL DEFAULT '{}',
                    settings              JSONB NOT NULL DEFAULT '{}',
                    status                TEXT NOT NULL DEFAULT 'open',  -- open | active | archived
                    created_at            TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                    updated_at            TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_league_commissioner ON internal.league (commissioner_user_id);")

            # WHO CAN FIND IT: 'invite' NEEDS THE CODE OR LINK TO SEE OR JOIN, 'viewable' ONLY TO JOIN (ANYONE WITH ITS
            # LINK CAN LOOK, SIGNED IN OR NOT), 'public' IS VIEWABLE TOO, AND LISTED FOR ANYONE TO JOIN WHILE IT HAS SEATS. `requires_approval` HOLDS EVERY JOIN, CODE OR NOT, FOR
            # THE COMMISSIONER.
            cur.execute("""
                ALTER TABLE internal.league
                    ADD COLUMN IF NOT EXISTS visibility        TEXT    NOT NULL DEFAULT 'invite',
                    ADD COLUMN IF NOT EXISTS requires_approval BOOLEAN NOT NULL DEFAULT FALSE,
                    -- `{changed_at, rules}` PER EDIT SINCE THE LAST SEASON STARTED, OLDEST FIRST: THE RULES AS THEY WERE BEFORE IT
                    ADD COLUMN IF NOT EXISTS rule_changes      JSONB   NOT NULL DEFAULT '[]',
                    -- ITS OWN LOOK, NOT ITS TEAMS'. NULL UNTIL THE COMMISSIONER SETS ONE
                    ADD COLUMN IF NOT EXISTS primary_color     TEXT,
                    ADD COLUMN IF NOT EXISTS secondary_color   TEXT,
                    ADD COLUMN IF NOT EXISTS logo_url          TEXT,
                    -- MEMBERS WHO RUN IT ALONGSIDE `commissioner_user_id`. ONE WHO LEAVES COMES OFF (`_drop_departed_commissioners`)
                    ADD COLUMN IF NOT EXISTS co_commissioner_user_ids TEXT[] NOT NULL DEFAULT '{}',
                    -- TEAMS SHOW THEIR MLB CLUB'S ABBREVIATION AND COLORS (`LeagueClubLooks`)
                    ADD COLUMN IF NOT EXISTS uses_club_looks   BOOLEAN NOT NULL DEFAULT FALSE,
                    -- SHOWN IN PUBLIC LEAGUES, WHILE ANYONE CAN VIEW IT
                    ADD COLUMN IF NOT EXISTS is_listed         BOOLEAN NOT NULL DEFAULT FALSE;
            """)
            # APART FROM THE COLUMN, SO TABLES FROM BEFORE 'viewable' GET IT TOO
            cur.execute("""
                ALTER TABLE internal.league
                    DROP CONSTRAINT IF EXISTS league_visibility_check,
                    ADD CONSTRAINT league_visibility_check CHECK (visibility IN ('invite', 'viewable', 'public'));
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_league_open_public
                    ON internal.league (updated_at DESC) WHERE visibility = 'public' AND status = 'open';
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_league_listed ON internal.league (updated_at DESC) WHERE is_listed;")

            # A declined row stays, so the same person can't ask again; the commissioner can still approve it
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.league_join_request (
                    league_id     UUID NOT NULL REFERENCES internal.league(league_id) ON DELETE CASCADE,
                    user_id       TEXT NOT NULL,
                    display_name  VARCHAR(40) NOT NULL,
                    status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'declined')),
                    requested_at  TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (league_id, user_id)
                );
            """)

            # SLOTS USED TO BE MEMBERS, ONE PER PERSON. THE IDS CARRY OVER, SO TEAMS, PICKS AND SEASONS STAY LINKED.
            cur.execute("""
                DO $$
                DECLARE linked TEXT;
                BEGIN
                    IF to_regclass('internal.league_member') IS NOT NULL AND to_regclass('internal.league_slot') IS NULL THEN
                        ALTER TABLE internal.league_member RENAME TO league_slot;
                        ALTER TABLE internal.league_slot DROP CONSTRAINT IF EXISTS league_member_league_id_user_id_key;
                        ALTER INDEX IF EXISTS internal.idx_league_member_user RENAME TO idx_league_slot_user;
                        FOREACH linked IN ARRAY ARRAY['league_slot', 'league_team', 'league_draft_pick', 'league_entry'] LOOP
                            IF to_regclass('internal.' || linked) IS NOT NULL THEN
                                EXECUTE format('ALTER TABLE internal.%I RENAME COLUMN member_id TO slot_id', linked);
                            END IF;
                        END LOOP;
                    END IF;
                END $$;
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.league_slot (
                    slot_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    league_id     UUID NOT NULL REFERENCES internal.league(league_id) ON DELETE CASCADE,
                    user_id       TEXT,                 -- WHO MANAGES IT NOW. NULL = CPU TEAM
                    display_name  VARCHAR(40) NOT NULL,
                    draft_slot    INT,                  -- 0-BASED, SET WHEN A DRAFT STARTS
                    joined_at     TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_league_slot_league ON internal.league_slot (league_id);")
            # The CPU drafts for this manager until it's switched off. `user_id` stays put: the team, and every
            # past season, is still theirs.
            cur.execute("ALTER TABLE internal.league_slot ADD COLUMN IF NOT EXISTS is_cpu_controlled BOOLEAN NOT NULL DEFAULT FALSE;")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_league_slot_user ON internal.league_slot (user_id) WHERE user_id IS NOT NULL;")
            # HOW ITS MANAGER HAS THE SIM RUN THE TEAM (`ManagerPreference`). NULL = NEUTRAL
            cur.execute("ALTER TABLE internal.league_slot ADD COLUMN IF NOT EXISTS manager_preference JSONB;")

            # WHERE THE SLOT SITS IN ITS LEAGUE. A LEAGUE ONLY USES THE ONES ITS SETTINGS TURN ON (`LeagueAlignment`)
            cur.execute("""
                ALTER TABLE internal.league_slot
                    ADD COLUMN IF NOT EXISTS mlb_club    TEXT,                          -- WHOSE SCHEDULE IT PLAYS
                    ADD COLUMN IF NOT EXISTS division    TEXT,                          -- ONE OF THE LEAGUE'S OWN
                    ADD COLUMN IF NOT EXISTS card_teams  TEXT[] NOT NULL DEFAULT '{}';  -- CLUBS ITS CARDS MAY COME FROM
            """)
            cur.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS uq_league_slot_club
                    ON internal.league_slot (league_id, mlb_club) WHERE mlb_club IS NOT NULL;
            """)

            # EVERYONE WHO HAS MANAGED A SLOT, EACH UNTIL THE NEXT ONE'S `started_at`
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.league_slot_manager (
                    slot_id       UUID NOT NULL REFERENCES internal.league_slot(slot_id) ON DELETE CASCADE,
                    started_at    TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT clock_timestamp(),
                    user_id       TEXT,                 -- NULL = CPU TEAM
                    display_name  VARCHAR(40) NOT NULL,
                    PRIMARY KEY (slot_id, started_at)
                );
            """)
            # A LINK THAT HANDS ONE SLOT TO WHOEVER USES IT. ONLY GOOD WHILE `user_id` STILL MANAGES THE SLOT
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.league_slot_invite (
                    slot_id     UUID PRIMARY KEY REFERENCES internal.league_slot(slot_id) ON DELETE CASCADE,
                    code        TEXT NOT NULL UNIQUE,
                    user_id     TEXT,                 -- WHO MANAGED IT WHEN THE LINK WAS MADE. NULL = CPU TEAM
                    created_by  TEXT NOT NULL,        -- THE COMMISSIONER WHO MADE IT
                    created_at  TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
                );
            """)
            cur.execute("""
                INSERT INTO internal.league_slot_manager (slot_id, started_at, user_id, display_name)
                SELECT ls.slot_id, COALESCE(ls.joined_at, NOW()), ls.user_id, ls.display_name
                  FROM internal.league_slot ls
                 WHERE NOT EXISTS (SELECT 1 FROM internal.league_slot_manager sm WHERE sm.slot_id = ls.slot_id);
            """)

            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.league_season (
                    season_id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    league_id         UUID NOT NULL REFERENCES internal.league(league_id) ON DELETE CASCADE,
                    season_number     INT  NOT NULL,
                    status            TEXT NOT NULL DEFAULT 'drafting',  -- drafting | setup | regular | postseason | complete
                    config            JSONB NOT NULL DEFAULT '{}',
                    seed              BIGINT,
                    champion_team_id  UUID,
                    awards            JSONB,
                    summary           JSONB,
                    created_at        TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                    completed_at      TIMESTAMP WITHOUT TIME ZONE,
                    UNIQUE (league_id, season_number)
                );
            """)

            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.league_team (
                    season_id  UUID NOT NULL REFERENCES internal.league_season(season_id) ON DELETE CASCADE,
                    slot_id    UUID NOT NULL REFERENCES internal.league_slot(slot_id) ON DELETE CASCADE,
                    team_id    UUID NOT NULL UNIQUE REFERENCES internal.user_teams(team_id) ON DELETE CASCADE,
                    PRIMARY KEY (season_id, slot_id)
                );
            """)
            # THE TEAM'S OWN `{abbreviation, primary_color, secondary_color}` WHILE IT SHOWS ITS MLB CLUB'S. NULL = IT SHOWS ITS OWN
            cur.execute("ALTER TABLE internal.league_team ADD COLUMN IF NOT EXISTS own_look JSONB;")

            # WHILE LINEUPS ARE BEING SET (`LeagueReadiness`): WHEN A MANAGER SAID THEIRS IS, AND WHEN EVERY TEAM COUNTS AS READY
            cur.execute("ALTER TABLE internal.league_team ADD COLUMN IF NOT EXISTS ready_at TIMESTAMP WITH TIME ZONE;")
            cur.execute("ALTER TABLE internal.league_season ADD COLUMN IF NOT EXISTS ready_by TIMESTAMP WITH TIME ZONE;")

            # `card_data` freezes the full card at pick time, so it plays the same all season even
            # if the archive card behind the release snapshot is rebuilt. No FK on release_card_id:
            # the card may later leave its edition, and the pick must survive that.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.league_draft_pick (
                    season_id        UUID NOT NULL REFERENCES internal.league_season(season_id) ON DELETE CASCADE,
                    overall_pick     INT  NOT NULL,     -- 1-BASED
                    round            INT  NOT NULL,     -- 1-BASED
                    slot_id          UUID NOT NULL REFERENCES internal.league_slot(slot_id) ON DELETE CASCADE,
                    release_card_id  UUID NOT NULL,
                    card_data        JSONB NOT NULL,
                    is_auto          BOOLEAN NOT NULL DEFAULT FALSE,
                    picked_at        TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW(),
                    PRIMARY KEY (season_id, overall_pick),
                    UNIQUE (season_id, release_card_id)  -- ONE COPY OF A CARD PER LEAGUE SEASON
                );
            """)
            # The same archived card can sit in several of a league's editions under different
            # release ids; keying uniqueness on the source card too keeps it to one copy.
            cur.execute("ALTER TABLE internal.league_draft_pick ADD COLUMN IF NOT EXISTS source_card_id TEXT;")
            cur.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS uq_league_draft_pick_source
                    ON internal.league_draft_pick (season_id, source_card_id);
            """)

            # The id a pick's roster slot holds: a release card's UUID, or a Bot / WOTC card id (text)
            cur.execute("""
                DO $$ BEGIN
                    IF (SELECT data_type FROM information_schema.columns
                         WHERE table_schema = 'internal' AND table_name = 'league_draft_pick' AND column_name = 'release_card_id') = 'uuid' THEN
                        ALTER TABLE internal.league_draft_pick ALTER COLUMN release_card_id TYPE TEXT USING release_card_id::text;
                    END IF;
                END $$;
            """)

            # LEAGUES WITHOUT A DRAFT: THE TEAM EACH MANAGER HAS ENTERED FOR THE NEXT SEASON, AND THE CARDS
            # OF A STARTED SEASON'S TEAMS, FROZEN LIKE A PICK'S `card_data` (A CARD CAN BE ON SEVERAL TEAMS).
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.league_entry (
                    slot_id     UUID PRIMARY KEY REFERENCES internal.league_slot(slot_id) ON DELETE CASCADE,
                    team_id     UUID NOT NULL REFERENCES internal.user_teams(team_id) ON DELETE CASCADE,
                    entered_at  TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
                );
            """)
            # WHY A TEAM ALREADY ENTERED NO LONGER FITS, AS OF THE LAST CHECK. EMPTY = IT FITS
            cur.execute("ALTER TABLE internal.league_entry ADD COLUMN IF NOT EXISTS problems TEXT[] NOT NULL DEFAULT '{}';")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_league_entry_team ON internal.league_entry (team_id);")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.league_card (
                    season_id  UUID NOT NULL REFERENCES internal.league_season(season_id) ON DELETE CASCADE,
                    card_id    TEXT NOT NULL,
                    card_data  JSONB NOT NULL,
                    PRIMARY KEY (season_id, card_id)
                );
            """)

            # THUMBNAILS OF A TEAM'S BEST CARDS FOR ITS TILE, IN ITS MANAGER'S IMAGES (`LeagueTeamPreviews`). A TEAM IS
            # COPIED FOR EACH SEASON, SO ITS ROWS NEVER OUTLIVE THE CARDS THEY SHOW. THE FILES ARE SHARED BY CONTENT HASH
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.league_card_image (
                    team_id         UUID NOT NULL REFERENCES internal.user_teams(team_id) ON DELETE CASCADE,
                    card_id         TEXT NOT NULL,
                    thumbnail_path  TEXT NOT NULL,
                    rendered_at     TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (team_id, card_id)
                );
            """)

            # SEASON PLAY: `state` IS THE SIM'S CARRY-OVER BETWEEN CHUNKS (RECORDS, ROTATION
            # POSITIONS, BULLPEN WORKLOAD, PLAYER STAT TOTALS, THE BRACKET); `job_*` TRACKS THE ONE
            # CHUNK THAT CAN RUN AT A TIME.
            cur.execute("""
                ALTER TABLE internal.league_season
                    ADD COLUMN IF NOT EXISTS state          JSONB,
                    ADD COLUMN IF NOT EXISTS job_status     TEXT NOT NULL DEFAULT 'idle',  -- idle | running | failed
                    ADD COLUMN IF NOT EXISTS job_progress   INT  NOT NULL DEFAULT 0,
                    ADD COLUMN IF NOT EXISTS job_total      INT  NOT NULL DEFAULT 0,
                    ADD COLUMN IF NOT EXISTS job_error      TEXT,
                    ADD COLUMN IF NOT EXISTS job_started_at TIMESTAMP WITHOUT TIME ZONE;
            """)

            # THE LEAGUE'S SETTINGS, SET AND EDITIONS AS THE SEASON STARTED WITH THEM (`LeagueRules`)
            cur.execute("ALTER TABLE internal.league_season ADD COLUMN IF NOT EXISTS rules JSONB;")
            cur.execute("""
                UPDATE internal.league_season s
                   SET rules = jsonb_build_object('settings', l.settings, 'showdown_set', l.showdown_set, 'edition_ids', to_jsonb(l.edition_ids))
                  FROM internal.league l
                 WHERE l.league_id = s.league_id AND s.rules IS NULL;
            """)

            # WHAT THE COMMISSIONER CALLS IT (NULL FOR "SEASON N"), AND WHETHER IT'S LEFT OUT OF THE LEAGUE'S HISTORY
            cur.execute("""
                ALTER TABLE internal.league_season
                    ADD COLUMN IF NOT EXISTS name    TEXT,
                    ADD COLUMN IF NOT EXISTS is_test BOOLEAN NOT NULL DEFAULT FALSE;
            """)

            # THE LAST DAY PLAYED, AND THE LAST DAY EACH SLOT'S MANAGER HAS WATCHED THE RECAP OF. GAMES FROM BEFORE
            # RECAPS EXISTED COUNT AS WATCHED.
            cur.execute("""
                DO $$ BEGIN
                    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                                    WHERE table_schema = 'internal' AND table_name = 'league_season' AND column_name = 'last_day') THEN
                        ALTER TABLE internal.league_season ADD COLUMN last_day INT NOT NULL DEFAULT 0;
                        UPDATE internal.league_season SET last_day = COALESCE((state->>'last_day')::int, 0) WHERE state IS NOT NULL;
                        ALTER TABLE internal.league_slot
                            ADD COLUMN recap_season INT NOT NULL DEFAULT 0,
                            ADD COLUMN recap_day    INT NOT NULL DEFAULT 0;
                        UPDATE internal.league_slot ls SET recap_season = s.season_number, recap_day = s.last_day
                          FROM (SELECT DISTINCT ON (league_id) league_id, season_number, last_day
                                  FROM internal.league_season ORDER BY league_id, season_number DESC) s
                         WHERE s.league_id = ls.league_id;
                    END IF;
                END $$;
            """)

            # ONE ROW PER GAME. REGULAR-SEASON ROWS ARE WRITTEN UP FRONT WHEN THE SEASON STARTS
            # (status 'scheduled') AND FILLED IN AS CHUNKS PLAY THEM; POSTSEASON ROWS ARE WRITTEN AS
            # THEY'RE PLAYED. `result` IS THE GAME'S GameResult (LINESCORE + BOX SCORES, NO LOG).
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.league_game (
                    season_id     UUID NOT NULL REFERENCES internal.league_season(season_id) ON DELETE CASCADE,
                    game_index    INT  NOT NULL,
                    day           INT  NOT NULL,
                    round         TEXT NOT NULL DEFAULT 'REG',   -- REG | WC | DIV | CS | WS
                    series_id     TEXT,
                    home_key      TEXT NOT NULL,                 -- SCHEDULE KEY (TEAM ABBREVIATION)
                    away_key      TEXT NOT NULL,
                    home_score    INT,
                    away_score    INT,
                    status        TEXT NOT NULL DEFAULT 'scheduled',  -- scheduled | final
                    result        JSONB,
                    PRIMARY KEY (season_id, game_index)
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_league_game_day ON internal.league_game (season_id, day);")

            # A SEASON SO FAR AS ONE ROW PER TEAM AND PER PLAYER, REWRITTEN AFTER EVERY CHUNK (`LeagueSeasonTotals`),
            # FOR REPORTS THAT READ SEVERAL SEASONS
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.league_team_season (
                    season_id              UUID NOT NULL REFERENCES internal.league_season(season_id) ON DELETE CASCADE,
                    slot_id                UUID NOT NULL REFERENCES internal.league_slot(slot_id) ON DELETE CASCADE,
                    team_key               TEXT NOT NULL,             -- SCHEDULE KEY (TEAM ABBREVIATION)
                    wins                   INT  NOT NULL,             -- REGULAR SEASON, LIKE EVERYTHING NOT NAMED POSTSEASON
                    losses                 INT  NOT NULL,
                    runs_scored            INT  NOT NULL,
                    runs_allowed           INT  NOT NULL,
                    league                 TEXT,                      -- AL | NL ON AN MLB SCHEDULE
                    division               TEXT,
                    is_division_winner     BOOLEAN NOT NULL,
                    playoff_seed           INT,
                    finish                 TEXT,                      -- LAST ROUND REACHED (WC | DIV | CS | WS), CHAMPION, OR NULL
                    postseason_wins        INT  NOT NULL,
                    postseason_losses      INT  NOT NULL,
                    longest_win_streak     INT  NOT NULL,
                    longest_losing_streak  INT  NOT NULL,
                    PRIMARY KEY (season_id, slot_id)
                );
            """)
            # `FieldingTally.as_dict`. NULL FOR A SEASON PLAYED BEFORE IT WAS KEPT
            cur.execute("ALTER TABLE internal.league_team_season ADD COLUMN IF NOT EXISTS fielding JSONB;")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_league_team_season_slot ON internal.league_team_season (slot_id);")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.league_player_season (
                    season_id         UUID NOT NULL REFERENCES internal.league_season(season_id) ON DELETE CASCADE,
                    slot_id           UUID NOT NULL REFERENCES internal.league_slot(slot_id) ON DELETE CASCADE,
                    card_id           TEXT NOT NULL,
                    stage             TEXT NOT NULL,                  -- REG | POST
                    player_type       TEXT NOT NULL,                  -- Hitter | Pitcher
                    player_id         TEXT NOT NULL,                  -- BREF ID: THE SAME FOR EVERY CARD OF A PLAYER
                    name              TEXT NOT NULL,
                    card_year         TEXT,
                    card_team         TEXT,
                    card_source       TEXT NOT NULL,
                    points            INT  NOT NULL,
                    command           REAL NOT NULL,
                    position          TEXT,                           -- THE CARD'S OWN
                    roster_position   TEXT,                           -- WHERE THE TEAM HAS IT
                    totals            JSONB NOT NULL,                 -- `Stats.totals`
                    positions_played  JSONB NOT NULL DEFAULT '{}',    -- PLATE APPEARANCES BY POSITION
                    expected          JSONB,                          -- CHANCE OF EACH RESULT PER PA, FROM THE CHARTS (`MatchupOdds`)
                    PRIMARY KEY (season_id, slot_id, card_id, stage)
                );
            """)
            # FIELDING OR ARM AT EACH POSITION PLAYED. NULL UNTIL `get_league_seasons_without_totals` HAS AN OLD SEASON REBUILT
            cur.execute("ALTER TABLE internal.league_player_season ADD COLUMN IF NOT EXISTS fielding JSONB;")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_league_player_season_slot ON internal.league_player_season (slot_id);")

    @contextmanager
    def _transaction(self):
        """Explicit transaction on the (autocommit) connection, yielding a dict cursor. Commits on
        a clean exit, rolls back and re-raises otherwise. BEGIN/COMMIT only - never SET or
        set_session, which would leak onto the shared pooled connection."""
        with self.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("BEGIN")
            try:
                yield cur
            except Exception:
                cur.execute("ROLLBACK")
                raise
            cur.execute("COMMIT")

    @staticmethod
    def _stringify_uuid_fields(row: dict, fields: tuple[str, ...]) -> dict:
        for field in fields:
            value = row.get(field)
            if isinstance(value, list):
                row[field] = [str(v) for v in value]
            elif value is not None:
                row[field] = str(value)
        return row

    _LEAGUE_UUID_FIELDS = ('league_id', 'edition_ids')
    LEAGUE_VISIBILITIES = ('invite', 'viewable', 'public')
    # An open public league drops off the list after this long with no joins or changes
    _OPEN_LEAGUE_STALE_DAYS = 14
    # An edition anyone may see the cards of (`e` release_editions, `r` releases)
    _EDITION_IS_SHARED = "(e.is_published AND r.visibility <> 'private')"
    # Whether every edition in league `l`'s card pool is shared. Read live, so a release that goes private
    # later takes its public leagues out of view with it.
    _LEAGUE_POOL_IS_SHARED = f"""NOT EXISTS (
        SELECT 1 FROM internal.release_editions e JOIN internal.releases r ON r.id = e.release_id
         WHERE e.id = ANY(l.edition_ids) AND NOT {_EDITION_IS_SHARED}
    )"""
    # edition_ids::text[] - psycopg2 doesn't parse uuid[] into a list
    _LEAGUE_COLUMNS = f"""l.league_id, l.name, l.commissioner_user_id, l.co_commissioner_user_ids, l.join_code, l.showdown_set, l.edition_ids::text[] AS edition_ids,
        l.settings, l.status, l.visibility, l.requires_approval, l.is_listed, {_LEAGUE_POOL_IS_SHARED} AS is_pool_shared,
        l.rule_changes, l.uses_club_looks, l.primary_color, l.secondary_color, l.logo_url, l.created_at, l.updated_at"""

    def create_league(self, commissioner_user_id: str, commissioner_display_name: str, name: str, join_code: str,
                      showdown_set: str, edition_ids: list[str], settings: dict, visibility: str = 'invite',
                      requires_approval: bool = False, is_listed: bool = False, primary_color: str | None = None, secondary_color: str | None = None) -> str:
        """Insert a league, with its commissioner managing the first slot. Returns the league id."""
        if not self.connection:
            raise RuntimeError("No database connection")
        with self._transaction() as cur:
            cur.execute(
                """
                INSERT INTO internal.league (name, commissioner_user_id, join_code, showdown_set, edition_ids, settings,
                                             visibility, requires_approval, is_listed, primary_color, secondary_color)
                VALUES (%s, %s, %s, %s, %s::uuid[], %s, %s, %s, %s, %s, %s)
                RETURNING league_id
                """,
                (name, commissioner_user_id, join_code, showdown_set, edition_ids, extras.Json(settings), visibility, requires_approval, is_listed,
                 primary_color, secondary_color),
            )
            league_id = str(cur.fetchone()['league_id'])
            self._insert_league_slot(cur, league_id, commissioner_user_id, commissioner_display_name)
        return league_id

    def get_league(self, league_id: str) -> dict | None:
        """One league's row. Membership checks belong to the caller."""
        if not self.connection:
            return None
        rows = self.execute_query(
            f"SELECT {self._LEAGUE_COLUMNS} FROM internal.league l WHERE l.league_id = %s::uuid", (league_id,)
        )
        return self._stringify_uuid_fields(dict(rows[0]), self._LEAGUE_UUID_FIELDS) if rows else None

    def get_league_by_code(self, join_code: str) -> dict | None:
        if not self.connection:
            return None
        rows = self.execute_query(
            f"SELECT {self._LEAGUE_COLUMNS} FROM internal.league l WHERE l.join_code = %s", (join_code,)
        )
        return self._stringify_uuid_fields(dict(rows[0]), self._LEAGUE_UUID_FIELDS) if rows else None

    def is_league_join_code_taken(self, join_code: str) -> bool:
        if not self.connection:
            return False
        return bool(self.execute_query("SELECT 1 FROM internal.league WHERE join_code = %s", (join_code,)))

    def list_user_leagues(self, user_id: str) -> list[dict]:
        """Leagues `user_id` belongs to, newest first."""
        return self._list_leagues(user_id, """
            EXISTS (SELECT 1 FROM internal.league_slot m WHERE m.league_id = l.league_id AND m.user_id = %(user_id)s)
              AND l.status <> 'archived'
             ORDER BY l.updated_at DESC
        """)

    def list_open_leagues(self, user_id: str, limit: int) -> list[dict]:
        """Public leagues `user_id` could still join: not drafted, with a seat left and a card pool anyone may
        see, and not gone quiet. Closest to full first, since those start soonest."""
        member_count = "(SELECT COUNT(*) FROM internal.league_slot mm WHERE mm.league_id = l.league_id)"
        return self._list_leagues(user_id, f"""
            l.visibility = 'public' AND l.status = 'open'
              AND l.updated_at > NOW() - INTERVAL '{self._OPEN_LEAGUE_STALE_DAYS} days'
              AND NOT EXISTS (SELECT 1 FROM internal.league_slot m WHERE m.league_id = l.league_id AND m.user_id = %(user_id)s)
              AND {member_count} < (l.settings->>'team_count')::int
              AND {self._LEAGUE_POOL_IS_SHARED}
             ORDER BY {member_count}::float / (l.settings->>'team_count')::int DESC, l.updated_at DESC
             LIMIT %(limit)s
        """, limit=limit)

    def list_public_leagues(self, user_id: str | None, limit: int) -> list[dict]:
        """Leagues their commissioners show in Public Leagues, for anyone to look through (`user_id` None when signed out), latest changed first.
        One whose card pool has gone private is left out, since only its members can open it."""
        return self._list_leagues(user_id, f"""
            l.is_listed AND l.visibility IN ('viewable', 'public') AND l.status <> 'archived' AND {self._LEAGUE_POOL_IS_SHARED}
             ORDER BY l.updated_at DESC
             LIMIT %(limit)s
        """, limit=limit)

    # WHETHER A TEAM IS READY FOR ITS SEASON TO START (`LeagueReadiness`), OF `league_team lt`, ITS `league_slot ls` AND
    # ITS `league_season s`
    _LEAGUE_TEAM_IS_READY = "(ls.user_id IS NULL OR ls.is_cpu_controlled OR lt.ready_at IS NOT NULL OR COALESCE(s.ready_by <= NOW(), FALSE))"

    def _list_leagues(self, user_id: str | None, where: str, **params) -> list[dict]:
        """List rows for the leagues matching `where` (conditions on `l`, then any ORDER BY / LIMIT): the
        commissioner's name, slot count (`member_count`), `user_id`'s own join request, and the latest season's
        number/status, teams in draft-slot order, standings, champion, draft progress and how many games
        each of `user_id`'s teams has that they haven't watched the replay of (NULL or empty before the first draft starts). `LeagueListItem` shapes these rows for the list."""
        if not self.connection:
            return []
        rows = self.execute_query(
            f"""
            SELECT l.league_id, l.name, l.commissioner_user_id, l.co_commissioner_user_ids, l.showdown_set, l.edition_ids::text[] AS edition_ids, l.settings, l.status,
                   l.visibility, l.requires_approval, l.is_listed, l.primary_color, l.secondary_color, l.logo_url, l.created_at, l.updated_at,
                   (SELECT cm.display_name FROM internal.league_slot cm
                     WHERE cm.league_id = l.league_id AND cm.user_id = l.commissioner_user_id ORDER BY cm.joined_at LIMIT 1) AS commissioner_name,
                   (SELECT jr.status FROM internal.league_join_request jr
                     WHERE jr.league_id = l.league_id AND jr.user_id = %(user_id)s) AS my_request_status,
                   (SELECT COUNT(*) FROM internal.league_slot mm WHERE mm.league_id = l.league_id) AS member_count,
                   s.season_number AS current_season_number, s.status AS current_season_status,
                   s.name AS current_season_name, COALESCE(s.is_test, FALSE) AS current_season_is_test,
                   s.champion_team_id, s.config->>'games_per_team' AS games_per_team,
                   s.summary->'standings'->'divisions' AS standing_divisions,
                   (SELECT COUNT(*) FROM internal.league_draft_pick p WHERE p.season_id = s.season_id) AS picks_made,
                   COALESCE((
                       SELECT json_agg(
                                  json_build_object(
                                      'team_id', t.team_id, 'user_id', t.user_id, 'name', t.name, 'abbreviation', t.abbreviation,
                                      'primary_color', t.primary_color, 'secondary_color', t.secondary_color,
                                      'logo_url', t.logo_url, 'avatar_url', tus.avatar_url,
                                      'is_ready', {self._LEAGUE_TEAM_IS_READY}
                                  ) ORDER BY ls.draft_slot NULLS LAST
                              )
                         FROM internal.league_team lt
                         JOIN internal.user_teams t ON t.team_id = lt.team_id
                         JOIN internal.league_slot ls ON ls.slot_id = lt.slot_id
                         LEFT JOIN internal.user_settings tus ON tus.user_id = t.user_id
                        WHERE lt.season_id = s.season_id
                   ), '[]'::json) AS teams,
                   (
                       SELECT json_agg(json_build_object('regular', unwatched.regular, 'postseason', unwatched.postseason))
                         FROM internal.league_slot me
                         JOIN internal.league_team mt ON mt.slot_id = me.slot_id AND mt.season_id = s.season_id
                         JOIN internal.user_teams mine ON mine.team_id = mt.team_id
                        CROSS JOIN LATERAL (SELECT CASE WHEN me.recap_season = s.season_number THEN me.recap_day ELSE 0 END AS day) watched
                        CROSS JOIN LATERAL (
                            SELECT COUNT(*) FILTER (WHERE lg.round = 'REG') AS regular, COUNT(*) FILTER (WHERE lg.round <> 'REG') AS postseason
                              FROM internal.league_game lg
                             WHERE lg.season_id = s.season_id AND lg.status = 'final' AND lg.day > watched.day
                               AND mine.abbreviation IN (lg.home_key, lg.away_key)
                        ) unwatched
                        WHERE me.league_id = l.league_id AND me.user_id = %(user_id)s
                          AND me.recap_season <= s.season_number AND watched.day < s.last_day
                   ) AS unwatched_games
              FROM internal.league l
              LEFT JOIN LATERAL (
                  SELECT season_id, season_number, name, is_test, status, config, summary, champion_team_id, last_day, ready_by FROM internal.league_season
                   WHERE league_id = l.league_id ORDER BY season_number DESC LIMIT 1
              ) s ON TRUE
             WHERE {where}
            """,
            {'user_id': user_id, **params},
        )
        return [self._stringify_uuid_fields(dict(row), (*self._LEAGUE_UUID_FIELDS, 'champion_team_id')) for row in rows]

    def update_league(self, league_id: str, name: str | None = None,
                      status: str | None = None, visibility: str | None = None, requires_approval: bool | None = None,
                      primary_color: str | None = None, secondary_color: str | None = None, uses_club_looks: bool | None = None,
                      is_listed: bool | None = None) -> None:
        """Update a league's name, status, colors, whether teams show as their MLB clubs, who can join and/or whether it's in Public Leagues. Its rules go through `set_league_rules`
        and its logo through `set_league_logo`."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute(
                """
                UPDATE internal.league
                   SET name       = COALESCE(%s, name),
                       status     = COALESCE(%s, status),
                       visibility = COALESCE(%s, visibility),
                       requires_approval = COALESCE(%s, requires_approval),
                       primary_color   = COALESCE(%s, primary_color),
                       secondary_color = COALESCE(%s, secondary_color),
                       uses_club_looks = COALESCE(%s, uses_club_looks),
                       is_listed = COALESCE(%s, is_listed),
                       updated_at = NOW()
                 WHERE league_id = %s::uuid
                """,
                (name, status, visibility, requires_approval, primary_color, secondary_color, uses_club_looks, is_listed, league_id),
            )

    def set_league_logo(self, league_id: str, logo_url: str | None) -> None:
        """Set a league's logo, or clear it with None."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("UPDATE internal.league SET logo_url = %s, updated_at = NOW() WHERE league_id = %s::uuid", (logo_url, league_id))

    def set_league_commissioners(self, league_id: str, old_head_id: str, head_id: str, co_ids: list[str]) -> bool:
        """Set who runs a league. Returns False if `old_head_id` isn't its head commissioner anymore, or `head_id` has no team in it."""
        if not self.connection:
            raise RuntimeError("No database connection")
        with self._transaction() as cur:
            cur.execute(
                """
                UPDATE internal.league l
                   SET commissioner_user_id = %s, co_commissioner_user_ids = %s::text[], updated_at = NOW()
                 WHERE l.league_id = %s::uuid AND l.commissioner_user_id = %s
                   AND EXISTS (SELECT 1 FROM internal.league_slot m WHERE m.league_id = l.league_id AND m.user_id = %s)
                """,
                (head_id, co_ids, league_id, old_head_id, head_id),
            )
            is_set = cur.rowcount > 0
            self._drop_departed_commissioners(cur, league_id)
        return is_set

    @staticmethod
    def _drop_departed_commissioners(cur, league_id: str) -> None:
        """Take anyone without a team in the league off its co-commissioners."""
        cur.execute(
            """
            UPDATE internal.league l
               SET co_commissioner_user_ids = ARRAY(
                       SELECT co.user_id FROM UNNEST(l.co_commissioner_user_ids) WITH ORDINALITY AS co(user_id, place)
                        WHERE EXISTS (SELECT 1 FROM internal.league_slot m WHERE m.league_id = l.league_id AND m.user_id = co.user_id)
                        ORDER BY co.place
                   )
             WHERE l.league_id = %s::uuid AND l.co_commissioner_user_ids <> '{}'
            """,
            (league_id,),
        )

    _LEAGUE_RULE_CHANGES_KEPT = 5

    def _with_league_rule_change(self, changes: list[dict], replaced: dict) -> list[dict]:
        return [*changes, {'changed_at': datetime.now(timezone.utc).isoformat(), 'rules': replaced}][-self._LEAGUE_RULE_CHANGES_KEPT:]

    def set_league_rules(self, league_id: str, rules: dict, clubs: dict[str, str | None], replaced: dict | None = None) -> bool:
        """Replace a league's rules (`LeagueRules.as_row`) and give `clubs`' slots their new club codes. `replaced`
        is the old rules, to keep for showing members what changed. False if a season is under way, or
        someone joined and there's no longer room under the new team count."""
        if not self.connection:
            raise RuntimeError("No database connection")
        try:
            with self._transaction() as cur:
                # A SEASON STARTING TOUCHES THIS ROW TOO, SO ONE OF THE TWO WAITS AND SEES WHAT THE OTHER DID
                cur.execute("SELECT rule_changes FROM internal.league WHERE league_id = %s::uuid FOR UPDATE", (league_id,))
                league = cur.fetchone()
                cur.execute(
                    """
                    SELECT EXISTS (SELECT 1 FROM internal.league_season WHERE league_id = %(id)s::uuid AND status <> 'complete') AS is_playing,
                           (SELECT COUNT(*) FROM internal.league_slot WHERE league_id = %(id)s::uuid) AS slot_count
                    """,
                    {'id': league_id},
                )
                now = cur.fetchone()
                if league is None or now['is_playing'] or now['slot_count'] > rules['settings']['team_count']:
                    raise _LeagueWriteRejected()
                changes = league['rule_changes']
                if replaced is not None:
                    changes = self._with_league_rule_change(changes, replaced)
                cur.execute(
                    """
                    UPDATE internal.league SET settings = %s, showdown_set = %s, edition_ids = %s::uuid[], rule_changes = %s, updated_at = NOW()
                     WHERE league_id = %s::uuid
                    """,
                    (extras.Json(rules['settings']), rules['showdown_set'], rules['edition_ids'], extras.Json(changes), league_id),
                )
                for slot_id, club in clubs.items():
                    cur.execute("UPDATE internal.league_slot SET mlb_club = %s WHERE slot_id = %s::uuid AND league_id = %s::uuid", (club, slot_id, league_id))
        except _LeagueWriteRejected:
            return False
        return True

    def set_league_game_rules(self, league_id: str, season_id: str, game_rules: dict, replaced: dict) -> bool:
        """Change the simulation settings of a league and of the season it has under way. `replaced` is the rules
        they were part of, as in `set_league_rules`. False once the season has played a game or is playing one."""
        if not self.connection:
            raise RuntimeError("No database connection")
        try:
            with self._transaction() as cur:
                cur.execute("SELECT rule_changes FROM internal.league WHERE league_id = %s::uuid FOR UPDATE", (league_id,))
                league = cur.fetchone()
                # A SIM CLAIMS THIS SAME ROW BEFORE IT READS THE RULES, SO IT EITHER STOPS THIS OR PLAYS BY IT
                cur.execute(
                    f"""
                    UPDATE internal.league_season SET rules = jsonb_set(rules, '{{settings,game_rules}}', %s)
                     WHERE season_id = %s::uuid AND league_id = %s::uuid
                       AND status IN ('drafting', 'setup', 'regular') AND last_day = 0
                       AND (job_status <> 'running' OR job_started_at < NOW() - INTERVAL '{self._LEAGUE_JOB_STALE_MINUTES} minutes')
                    """,
                    (extras.Json(game_rules), season_id, league_id),
                )
                if league is None or cur.rowcount == 0:
                    raise _LeagueWriteRejected()
                cur.execute(
                    """
                    UPDATE internal.league SET settings = jsonb_set(settings, '{game_rules}', %s), rule_changes = %s, updated_at = NOW()
                     WHERE league_id = %s::uuid
                    """,
                    (extras.Json(game_rules), extras.Json(self._with_league_rule_change(league['rule_changes'], replaced)), league_id),
                )
        except _LeagueWriteRejected:
            return False
        return True

    def create_league_join_request(self, league_id: str, user_id: str, display_name: str) -> bool:
        """Ask to join. False if they already have (still pending, or declined)."""
        if not self.connection:
            raise RuntimeError("No database connection")
        with self.connection.cursor() as cur:
            cur.execute(
                """
                INSERT INTO internal.league_join_request (league_id, user_id, display_name)
                VALUES (%s::uuid, %s, %s) ON CONFLICT (league_id, user_id) DO NOTHING
                """,
                (league_id, user_id, display_name),
            )
            return cur.rowcount > 0

    def get_league_join_requests(self, league_id: str, user_id: str | None = None) -> list[dict]:
        """A league's join requests (or just `user_id`'s): pending ones first, oldest first."""
        if not self.connection:
            return []
        return self.execute_query(
            """
            SELECT q.user_id, q.display_name, q.status, q.requested_at, p.username, us.avatar_url
              FROM internal.league_join_request q
              LEFT JOIN public.profiles p ON p.id::text = q.user_id
              LEFT JOIN internal.user_settings us ON us.user_id = q.user_id
             WHERE q.league_id = %(league_id)s::uuid AND (%(user_id)s::text IS NULL OR q.user_id = %(user_id)s)
             ORDER BY q.status = 'declined', q.requested_at
            """,
            {'league_id': league_id, 'user_id': user_id},
        )

    def decline_league_join_request(self, league_id: str, user_id: str) -> bool:
        """Turn a pending request down. False if there isn't one."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute(
                "UPDATE internal.league_join_request SET status = 'declined' WHERE league_id = %s::uuid AND user_id = %s AND status = 'pending'",
                (league_id, user_id),
            )
            return cur.rowcount > 0

    def withdraw_league_join_request(self, league_id: str, user_id: str) -> bool:
        """The requester takes a pending request back. False if there isn't one."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute(
                "DELETE FROM internal.league_join_request WHERE league_id = %s::uuid AND user_id = %s AND status = 'pending'",
                (league_id, user_id),
            )
            return cur.rowcount > 0

    def get_league_slots(self, league_id: str) -> list[dict]:
        """Slots in the order they were filled (bots last among equals), each with its manager's profile
        username/avatar. Someone managing several teams is in here once for each."""
        if not self.connection:
            return []
        rows = self.execute_query(
            """
            SELECT m.slot_id, m.league_id, m.user_id, m.display_name, m.draft_slot, m.joined_at, m.is_cpu_controlled,
                   m.mlb_club, m.division, m.card_teams, m.recap_season, m.recap_day, m.manager_preference,
                   p.username, us.avatar_url
              FROM internal.league_slot m
              LEFT JOIN public.profiles p ON p.id::text = m.user_id
              LEFT JOIN internal.user_settings us ON us.user_id = m.user_id
             WHERE m.league_id = %s::uuid
             ORDER BY m.joined_at ASC, m.user_id NULLS LAST
            """,
            (league_id,),
        )
        return [self._stringify_uuid_fields(dict(row), ('slot_id', 'league_id')) for row in rows]

    # Who managed slot `ls` in season `s`: whoever had it when the season ended, or has it now if it hasn't.
    # `manager` is how they're shown. The CPU stepping in only counts for a season under way, since past ones don't record it
    _LEAGUE_SLOT_SEASON_MANAGER = """LATERAL (
        SELECT sm.user_id, sm.display_name,
               CASE WHEN sm.user_id IS NULL OR (ls.is_cpu_controlled AND s.completed_at IS NULL) THEN 'CPU'
                    ELSE COALESCE('@' || p.username, sm.display_name) END AS manager
          FROM internal.league_slot_manager sm
          LEFT JOIN public.profiles p ON p.id::text = sm.user_id
         WHERE sm.slot_id = ls.slot_id AND sm.started_at <= COALESCE(s.completed_at, 'infinity')
         ORDER BY sm.started_at DESC LIMIT 1
    )"""

    @staticmethod
    def _insert_league_slot(cur, league_id: str, user_id: str | None, display_name: str) -> str:
        # clock_timestamp(), not NOW(): slots added together keep the order they were given
        cur.execute(
            """
            WITH slot AS (
                INSERT INTO internal.league_slot (league_id, user_id, display_name, joined_at)
                VALUES (%s, %s, %s, clock_timestamp()) RETURNING slot_id, joined_at, user_id, display_name
            )
            INSERT INTO internal.league_slot_manager (slot_id, started_at, user_id, display_name)
            SELECT slot_id, joined_at, user_id, display_name FROM slot
            RETURNING slot_id
            """,
            (league_id, user_id, display_name),
        )
        return str(cur.fetchone()['slot_id'])

    def add_league_slots(self, league_id: str, managers: list[tuple[str | None, str]], max_slots: int, allow_extra: bool = False,
                         seats: list[dict] | None = None) -> list[str] | None:
        """Add a slot for each `(user_id, display_name)` manager (user_id None = CPU team) if they all fit
        under `max_slots`, clearing any join request they had. Locks the league row so two joins can't both take
        the last seat. `seats` gives each slot, in the same order, the `team_id` entered for it, its `mlb_club` and
        its `card_teams`. Returns the new slot ids, or None when the league is full or not open, one of the clubs is
        taken, or, unless `allow_extra`, when one of them already manages a team in it."""
        if not self.connection:
            raise RuntimeError("No database connection")
        try:
            with self._transaction() as cur:
                cur.execute("SELECT status FROM internal.league WHERE league_id = %s::uuid FOR UPDATE", (league_id,))
                league = cur.fetchone()
                if league is None or league['status'] != 'open':
                    raise _LeagueWriteRejected()
                cur.execute("SELECT COUNT(*) AS n FROM internal.league_slot WHERE league_id = %s::uuid", (league_id,))
                if cur.fetchone()['n'] + len(managers) > max_slots:
                    raise _LeagueWriteRejected()
                user_ids = [user_id for user_id, _ in managers if user_id]
                cur.execute("SELECT 1 FROM internal.league_slot WHERE league_id = %s::uuid AND user_id = ANY(%s) LIMIT 1", (league_id, user_ids))
                if cur.fetchone() and not allow_extra:
                    raise _LeagueWriteRejected()
                slot_ids = [self._insert_league_slot(cur, league_id, user_id, display_name) for user_id, display_name in managers]
                for slot_id, seat in zip(slot_ids, seats or []):
                    self._seat_league_team(cur, slot_id, seat)
                cur.execute(
                    "DELETE FROM internal.league_join_request WHERE league_id = %s::uuid AND user_id = ANY(%s)", (league_id, user_ids),
                )
                cur.execute("UPDATE internal.league SET updated_at = NOW() WHERE league_id = %s::uuid", (league_id,))
        except (psycopg2.errors.UniqueViolation, _LeagueWriteRejected):
            return None
        return slot_ids

    @classmethod
    def _seat_league_team(cls, cur, slot_id: str, seat: dict) -> None:
        """Enter `seat`'s team for a slot, and give it the club and card limit that go with it. With `copy_for`, a
        user id, it's their own private copy of the team that's entered. Drops a copy it replaces."""
        team_id, old_team_id = seat['team_id'], cls._league_entry_team(cur, slot_id)
        if seat.get('copy_for'):
            team_id = cls._copy_team_for_cpu(cur, team_id, seat['copy_for'])
        cur.execute(
            "UPDATE internal.league_slot SET mlb_club = %s, card_teams = %s::text[] WHERE slot_id = %s::uuid",
            (seat.get('mlb_club'), seat.get('card_teams') or [], slot_id),
        )
        cur.execute(cls._SET_LEAGUE_ENTRY, (slot_id, team_id))
        cls._drop_cpu_copy(cur, old_team_id)

    @classmethod
    def _copy_team_for_cpu(cls, cur, team_id: str, user_id: str) -> str:
        """Fork a team for a CPU team in `user_id`'s league, so nothing its owner does later changes the league."""
        columns = ', '.join(sorted(cls._USER_TEAM_FIELDS - {'is_public', 'is_archived', 'creation_source', 'forked_from_id', 'origin_template_id'}))
        cur.execute(
            f"""
            INSERT INTO internal.user_teams ({columns}, user_id, source, is_public, creation_source, forked_from_id)
            SELECT {columns}, %s, 'user', FALSE, 'league_cpu', team_id FROM internal.user_teams WHERE team_id = %s::uuid
            RETURNING team_id
            """,
            (user_id, team_id),
        )
        copy = cur.fetchone()
        if copy is None:  # DELETED SINCE IT WAS CHECKED
            raise _LeagueWriteRejected()
        copy_id = str(copy['team_id'])
        cls._copy_team_roster(cur, team_id, copy_id)
        cls._copy_team_lineups(cur, team_id, copy_id)
        cur.execute("UPDATE internal.user_teams SET fork_count = fork_count + 1 WHERE team_id = %s::uuid", (team_id,))
        return copy_id

    @staticmethod
    def _league_entry_team(cur, slot_id: str) -> str | None:
        cur.execute("SELECT team_id FROM internal.league_entry WHERE slot_id = %s::uuid", (slot_id,))
        entry = cur.fetchone()
        return str(entry['team_id']) if entry else None

    @staticmethod
    def _drop_cpu_copy(cur, team_id: str | None) -> None:
        """Delete a copy made for a CPU team once nothing has it entered. Leaves any other team alone."""
        if team_id:
            cur.execute(
                """
                DELETE FROM internal.user_teams t WHERE t.team_id = %s::uuid AND t.creation_source = 'league_cpu'
                   AND NOT EXISTS (SELECT 1 FROM internal.league_entry e WHERE e.team_id = t.team_id)
                """,
                (team_id,),
            )

    def set_league_cpu_team(self, league_id: str, slot_id: str, display_name: str, seat: dict) -> bool:
        """Have a CPU slot play `seat`'s team next season, under its name (past seasons keep the old one). False
        if it isn't a CPU slot, its club is taken, or a season is under way."""
        if not self.connection:
            raise RuntimeError("No database connection")
        try:
            with self._transaction() as cur:
                cur.execute("SELECT 1 FROM internal.league WHERE league_id = %s::uuid FOR UPDATE", (league_id,))
                cur.execute("SELECT 1 FROM internal.league_season WHERE league_id = %s::uuid AND status <> 'complete'", (league_id,))
                if cur.fetchone():
                    raise _LeagueWriteRejected()
                cur.execute(
                    "UPDATE internal.league_slot SET display_name = %s WHERE slot_id = %s::uuid AND league_id = %s::uuid AND user_id IS NULL",
                    (display_name, slot_id, league_id),
                )
                if cur.rowcount == 0:
                    raise _LeagueWriteRejected()
                cur.execute("INSERT INTO internal.league_slot_manager (slot_id, user_id, display_name) VALUES (%s::uuid, NULL, %s)", (slot_id, display_name))
                self._seat_league_team(cur, slot_id, seat)
        except (psycopg2.errors.UniqueViolation, _LeagueWriteRejected):
            return False
        return True

    def remove_league_slot(self, league_id: str, slot_id: str) -> bool:
        """Remove a slot while the league is still open (before any draft). Returns True if removed."""
        if not self.connection:
            return False
        with self._transaction() as cur:
            team_id = self._league_entry_team(cur, slot_id)
            cur.execute(
                """
                DELETE FROM internal.league_slot m
                 USING internal.league l
                 WHERE m.slot_id = %s::uuid AND m.league_id = %s::uuid
                   AND l.league_id = m.league_id AND l.status = 'open'
                """,
                (slot_id, league_id),
            )
            is_removed = cur.rowcount > 0
            if is_removed:
                self._drop_cpu_copy(cur, team_id)
                self._drop_departed_commissioners(cur, league_id)
        return is_removed

    def create_league_slot_invite(self, slot_id: str, user_id: str | None, code: str, created_by: str) -> str:
        """The code that hands a slot `user_id` manages (None for a CPU team) to whoever uses it: the one it already
        has, or `code` if there's none or the slot has changed hands since."""
        if not self.connection:
            raise RuntimeError("No database connection")
        with self._transaction() as cur:
            cur.execute(
                """
                INSERT INTO internal.league_slot_invite AS i (slot_id, code, user_id, created_by) VALUES (%s::uuid, %s, %s, %s)
                ON CONFLICT (slot_id) DO UPDATE
                   SET code = CASE WHEN i.user_id IS NOT DISTINCT FROM EXCLUDED.user_id THEN i.code ELSE EXCLUDED.code END,
                       created_at = CASE WHEN i.user_id IS NOT DISTINCT FROM EXCLUDED.user_id THEN i.created_at ELSE EXCLUDED.created_at END,
                       user_id = EXCLUDED.user_id, created_by = EXCLUDED.created_by
                RETURNING code
                """,
                (slot_id, code, user_id, created_by),
            )
            return cur.fetchone()['code']

    def delete_league_slot_invite(self, slot_id: str) -> None:
        if not self.connection:
            raise RuntimeError("No database connection")
        with self._transaction() as cur:
            cur.execute("DELETE FROM internal.league_slot_invite WHERE slot_id = %s::uuid", (slot_id,))

    def get_league_slot_invite(self, code: str) -> dict | None:
        """The slot a code hands over, its league and the commissioner who made it. None once it's used or off, or
        the slot has changed hands some other way."""
        if not self.connection:
            return None
        rows = self.execute_query(
            """
            SELECT i.code, i.slot_id, i.created_by, ls.league_id
              FROM internal.league_slot_invite i JOIN internal.league_slot ls ON ls.slot_id = i.slot_id
             WHERE i.code = %s AND ls.user_id IS NOT DISTINCT FROM i.user_id
            """,
            (code,),
        )
        return self._stringify_uuid_fields(dict(rows[0]), ('slot_id', 'league_id')) if rows else None

    def set_league_slot_manager(self, league_id: str, slot_id: str, user_id: str, display_name: str, inherited_fields: dict | None = None,
                                invite_code: str | None = None) -> bool:
        """Hand a slot, and its team in any season still going, to another manager. Past seasons stay with whoever
        ran the team then, and a team the old manager had entered for the next season comes out. With `inherited_fields`
        (a league of brought teams), the new one gets their own copy of its latest season's team, entered. With
        `invite_code`, uses up that invite. Returns False if it's no longer good, they already manage it, or games are being simulated."""
        if not self.connection:
            raise RuntimeError("No database connection")
        try:
            with self._transaction() as cur:
                # THE SEASON ROW LOCK KEEPS A SIM FROM STARTING (IT CLAIMS THAT ROW) UNTIL THIS IS DONE
                cur.execute(
                    "SELECT season_id, job_status FROM internal.league_season WHERE league_id = %s::uuid AND status <> 'complete' FOR UPDATE",
                    (league_id,),
                )
                seasons = cur.fetchall()
                if any(season['job_status'] == 'running' for season in seasons):
                    raise _LeagueWriteRejected()
                if invite_code is not None:
                    # DELETING IT LOCKS IT, SO ONLY ONE PERSON CAN USE IT
                    cur.execute(
                        """
                        DELETE FROM internal.league_slot_invite i USING internal.league_slot ls
                         WHERE i.slot_id = %s::uuid AND i.code = %s AND ls.slot_id = i.slot_id AND ls.user_id IS NOT DISTINCT FROM i.user_id
                        """,
                        (slot_id, invite_code),
                    )
                    if cur.rowcount == 0:
                        raise _LeagueWriteRejected()
                    cur.execute("DELETE FROM internal.league_join_request WHERE league_id = %s::uuid AND user_id = %s", (league_id, user_id))
                cur.execute(
                    """
                    UPDATE internal.league_slot SET user_id = %s, display_name = %s, is_cpu_controlled = FALSE, manager_preference = NULL
                     WHERE slot_id = %s::uuid AND league_id = %s::uuid AND user_id IS DISTINCT FROM %s
                    """,
                    (user_id, display_name, slot_id, league_id, user_id),
                )
                if cur.rowcount == 0:
                    raise _LeagueWriteRejected()
                cur.execute(
                    "INSERT INTO internal.league_slot_manager (slot_id, user_id, display_name) VALUES (%s::uuid, %s, %s)",
                    (slot_id, user_id, display_name),
                )
                # GAMES FROM BEFORE THEY TOOK OVER AREN'T THEIRS TO CATCH UP ON, SO NO REPLAY WAITS FOR THEM
                cur.execute(
                    """
                    UPDATE internal.league_slot ls SET recap_season = s.season_number, recap_day = s.last_day
                      FROM (SELECT season_number, last_day FROM internal.league_season
                             WHERE league_id = %s::uuid ORDER BY season_number DESC LIMIT 1) s
                     WHERE ls.slot_id = %s::uuid
                    """,
                    (league_id, slot_id),
                )
                old_team_id = self._league_entry_team(cur, slot_id)
                cur.execute("DELETE FROM internal.league_entry WHERE slot_id = %s::uuid", (slot_id,))
                self._drop_cpu_copy(cur, old_team_id)
                cur.execute(
                    """
                    UPDATE internal.user_teams t SET user_id = %s, updated_at = NOW()
                      FROM internal.league_team lt
                     WHERE t.team_id = lt.team_id AND lt.slot_id = %s::uuid AND lt.season_id = ANY(%s::uuid[])
                    """,
                    (user_id, slot_id, [str(season['season_id']) for season in seasons]),
                )
                # THE OLD MANAGER SAID IT WAS READY, NOT THE NEW ONE
                cur.execute(
                    "UPDATE internal.league_team SET ready_at = NULL WHERE slot_id = %s::uuid AND season_id = ANY(%s::uuid[])",
                    (slot_id, [str(season['season_id']) for season in seasons]),
                )
                if inherited_fields is not None:
                    self._enter_inherited_team(cur, slot_id, user_id, inherited_fields)
                self._drop_departed_commissioners(cur, league_id)
        except _LeagueWriteRejected:
            return False
        return True

    def set_league_slot_club(self, league_id: str, slot_id: str, club: str | None, can_swap: bool = False) -> bool:
        """Give a slot an MLB club, or none. If another slot has it, `can_swap` gives that one this slot's old club.
        Returns False if the club is taken and can't be swapped, or a season is under way."""
        if not self.connection:
            raise RuntimeError("No database connection")
        try:
            with self._transaction() as cur:
                # ONE CLUB CHANGE AT A TIME PER LEAGUE, SO TWO MANAGERS CAN'T BOTH TAKE ONE
                cur.execute("SELECT 1 FROM internal.league WHERE league_id = %s::uuid FOR UPDATE", (league_id,))
                cur.execute("SELECT 1 FROM internal.league_season WHERE league_id = %s::uuid AND status <> 'complete'", (league_id,))
                if cur.fetchone():
                    raise _LeagueWriteRejected()
                cur.execute(
                    "SELECT slot_id, mlb_club FROM internal.league_slot WHERE league_id = %s::uuid AND (slot_id = %s::uuid OR mlb_club = %s)",
                    (league_id, slot_id, club),
                )
                old_clubs = {str(row['slot_id']): row['mlb_club'] for row in cur.fetchall()}
                holder = next((other for other in old_clubs if other != slot_id), None)
                if slot_id not in old_clubs or (holder and not can_swap):
                    raise _LeagueWriteRejected()
                new_clubs = {slot_id: club, **({holder: old_clubs[slot_id]} if holder else {})}
                # EMPTIED FIRST: A CLUB CAN'T BE ON TWO SLOTS, EVEN HALFWAY THROUGH A SWAP
                cur.execute("UPDATE internal.league_slot SET mlb_club = NULL WHERE slot_id = ANY(%s::uuid[])", (list(new_clubs),))
                for changed_slot_id, new_club in new_clubs.items():
                    cur.execute("UPDATE internal.league_slot SET mlb_club = %s WHERE slot_id = %s::uuid", (new_club, changed_slot_id))
        except _LeagueWriteRejected:
            return False
        return True

    def update_league_slot(self, league_id: str, slot_id: str, division: str | None = None, card_teams: list[str] | None = None) -> bool:
        """Set a slot's division and/or the clubs its cards may come from. False while a season is under way."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute(
                """
                UPDATE internal.league_slot
                   SET division = COALESCE(%s, division), card_teams = COALESCE(%s::text[], card_teams)
                 WHERE slot_id = %s::uuid AND league_id = %s::uuid
                   AND NOT EXISTS (SELECT 1 FROM internal.league_season s WHERE s.league_id = %s::uuid AND s.status <> 'complete')
                """,
                (division, card_teams, slot_id, league_id, league_id),
            )
            return cur.rowcount > 0

    def place_league_slots(self, placements: dict[str, dict]) -> None:
        """Save the `{mlb_club, division}` each slot starts its season with."""
        if not self.connection or not placements:
            return
        with self.connection.cursor() as cur:
            execute_values(cur, """
                UPDATE internal.league_slot ls
                   SET mlb_club = COALESCE(v.mlb_club, ls.mlb_club), division = COALESCE(v.division, ls.division)
                  FROM (VALUES %s) AS v(slot_id, mlb_club, division)
                 WHERE ls.slot_id = v.slot_id
            """, [(slot_id, placed['mlb_club'], placed['division']) for slot_id, placed in placements.items()],
                template="(%s::uuid, %s::text, %s::text)")

    def mark_league_recap_seen(self, slot_ids: list[str], season_number: int, day: int) -> None:
        """The slots' manager has watched their teams' games through `day` of a season. Never moves backwards."""
        if not self.connection or not slot_ids:
            return
        with self.connection.cursor() as cur:
            cur.execute(
                """
                UPDATE internal.league_slot SET recap_season = %s, recap_day = %s
                 WHERE slot_id = ANY(%s::uuid[]) AND (recap_season, recap_day) < (%s, %s)
                """,
                (season_number, day, slot_ids, season_number, day),
            )

    def set_league_slot_manager_preference(self, slot_id: str, user_id: str, manager_preference: dict | None) -> bool:
        """Save how the sim runs a slot's team, or None for neutral. False if `user_id` doesn't manage it anymore."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute(
                "UPDATE internal.league_slot SET manager_preference = %s WHERE slot_id = %s::uuid AND user_id = %s",
                (extras.Json(manager_preference) if manager_preference else None, slot_id, user_id),
            )
            return cur.rowcount > 0

    def set_league_slot_cpu_controlled(self, league_id: str, slot_id: str, is_cpu_controlled: bool) -> bool:
        """Hand a manager's drafting to the CPU, or give it back. Returns True if that changed anything
        (False too for a CPU team, which has no manager to give it back to)."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute(
                """
                UPDATE internal.league_slot SET is_cpu_controlled = %s
                 WHERE slot_id = %s::uuid AND league_id = %s::uuid AND user_id IS NOT NULL AND is_cpu_controlled <> %s
                """,
                (is_cpu_controlled, slot_id, league_id, is_cpu_controlled),
            )
            return cur.rowcount > 0

    # `state` (the sim carry-over) is deliberately left out - only the season runner reads it, via
    # `get_league_season_state`.
    _LEAGUE_SEASON_COLUMNS = """season_id, league_id, season_number, name, is_test, status, config, rules, seed, champion_team_id, awards, summary,
        created_at, completed_at, last_day, ready_by, job_status, job_progress, job_total, job_error, job_started_at"""
    _LEAGUE_SEASON_UUID_FIELDS = ('season_id', 'league_id', 'champion_team_id')

    def start_league_season(self, league_id: str, season_number: int, status: str, draft_slots: dict[str, int],
                            teams: dict[str, dict], seed: int, rules: dict) -> str | None:
        """Create season `season_number` and one `user_teams` row per league slot (source 'league'),
        and set each one's draft slot. `teams` maps slot_id -> user_teams column values
        (name, abbreviation, colors, showdown_set, roster rules); `status` is 'drafting' for a
        draft, 'setup' when the teams come with a `roster` (slots of card_id, card_source and
        roster_position) and maybe `lineups_from_team_id`, a team whose saved lineups to copy. `rules`
        (`LeagueRules.as_row`) are the season's own copy. Returns the season id, or None if that season
        already exists or the league's rules are no longer `rules`."""
        if not self.connection:
            raise RuntimeError("No database connection")
        team_columns = ('user_id', 'name', 'abbreviation', 'primary_color', 'secondary_color', 'showdown_set',
                        'pts_limit', 'roster_size', 'min_bench', 'min_bullpen', 'num_starters', 'bench_pts_multiplier',
                        'logo_url', 'bullpen_order_custom', 'creation_source')
        try:
            with self._transaction() as cur:
                cur.execute(
                    """
                    SELECT 1 FROM internal.league
                     WHERE league_id = %s::uuid AND settings = %s::jsonb AND showdown_set = %s AND edition_ids = %s::uuid[]
                       FOR UPDATE
                    """,
                    (league_id, extras.Json(rules['settings']), rules['showdown_set'], rules['edition_ids']),
                )
                if cur.fetchone() is None:
                    raise _LeagueWriteRejected()
                cur.execute(
                    """
                    INSERT INTO internal.league_season (league_id, season_number, status, seed, rules)
                    VALUES (%s::uuid, %s, %s, %s, %s)
                    RETURNING season_id
                    """,
                    (league_id, season_number, status, seed, extras.Json(rules)),
                )
                season_id = str(cur.fetchone()['season_id'])
                for slot_id, draft_slot in draft_slots.items():
                    cur.execute(
                        "UPDATE internal.league_slot SET draft_slot = %s WHERE slot_id = %s::uuid AND league_id = %s::uuid",
                        (draft_slot, slot_id, league_id),
                    )
                for slot_id, team in teams.items():
                    # ONLY THE VALUES GIVEN - AN EXPLICIT NULL WOULD OVERRIDE A COLUMN'S DEFAULT
                    columns = [column for column in team_columns if team.get(column) is not None]
                    cur.execute(
                        f"""
                        INSERT INTO internal.user_teams ({', '.join(columns)}, source, is_public)
                        VALUES ({', '.join(['%s'] * len(columns))}, 'league', FALSE)
                        RETURNING team_id
                        """,
                        tuple(team[column] for column in columns),
                    )
                    team_id = cur.fetchone()['team_id']
                    cur.execute(
                        "INSERT INTO internal.league_team (season_id, slot_id, team_id) VALUES (%s::uuid, %s::uuid, %s)",
                        (season_id, slot_id, team_id),
                    )
                    if team.get('roster'):
                        extras.execute_values(
                            cur,
                            """
                            INSERT INTO internal.user_team_roster
                                (team_id, card_id, card_source, roster_position, sort_order, pick_source, updated_at) VALUES %s
                            """,
                            [(team_id, slot['card_id'], slot['card_source'], slot['roster_position'], index)
                             for index, slot in enumerate(team['roster'])],
                            template="(%s, %s, %s, %s, %s, 'IMPORTED', NOW())",
                        )
                    if team.get('lineups_from_team_id'):
                        self._copy_team_lineups(cur, team['lineups_from_team_id'], team_id)
                cur.execute(
                    "UPDATE internal.league SET status = 'active', rule_changes = '[]', updated_at = NOW() WHERE league_id = %s::uuid",
                    (league_id,),
                )
        except (psycopg2.errors.UniqueViolation, _LeagueWriteRejected):
            return None
        return season_id

    def cancel_league_draft(self, league_id: str, season_id: str) -> bool:
        """Delete a season that's still drafting, with its picks and its copies of the teams. If it was the league's first,
        the league opens again, without the CPU teams its start added. False when the season isn't drafting (or is gone)."""
        if not self.connection:
            raise RuntimeError("No database connection")
        try:
            with self._transaction() as cur:
                # SAME LOCK ORDER AS STARTING A SEASON. A PICK TAKES THE SEASON ROW, SO NONE CAN LAND HALFWAY THROUGH
                cur.execute("SELECT 1 FROM internal.league WHERE league_id = %s::uuid FOR UPDATE", (league_id,))
                cur.execute(
                    "SELECT season_number FROM internal.league_season WHERE season_id = %s::uuid AND league_id = %s::uuid AND status = 'drafting' FOR UPDATE",
                    (season_id, league_id),
                )
                season = cur.fetchone()
                if season is None:
                    raise _LeagueWriteRejected()
                cur.execute(
                    """
                    DELETE FROM internal.user_teams
                     WHERE source = 'league' AND team_id IN (SELECT team_id FROM internal.league_team WHERE season_id = %s::uuid)
                    """,
                    (season_id,),
                )
                cur.execute("DELETE FROM internal.league_season WHERE season_id = %s::uuid", (season_id,))
                if season['season_number'] == 1:
                    # A SEAT SOMEONE HAS EVER MANAGED STAYS, EVEN WITH NOBODY IN IT NOW
                    cur.execute(
                        """
                        DELETE FROM internal.league_slot ls
                         WHERE ls.league_id = %s::uuid AND ls.user_id IS NULL
                           AND NOT EXISTS (SELECT 1 FROM internal.league_slot_manager sm WHERE sm.slot_id = ls.slot_id AND sm.user_id IS NOT NULL)
                        """,
                        (league_id,),
                    )
                    cur.execute("UPDATE internal.league_slot SET draft_slot = NULL WHERE league_id = %s::uuid", (league_id,))
                    cur.execute("UPDATE internal.league SET status = 'open' WHERE league_id = %s::uuid", (league_id,))
                cur.execute("UPDATE internal.league SET updated_at = NOW() WHERE league_id = %s::uuid", (league_id,))
        except _LeagueWriteRejected:
            return False
        return True

    def get_league_carryovers(self, league_id: str, season_number: int) -> list[dict]:
        """Each slot's team from season `season_number`, for the season after it: `own_look` (its look, when the league
        showed its club's), whether its roster came from a team that was entered (`was_entered`), whether the slot has one
        entered now (`has_entry`), and whether that one is as it was when the season started (`is_entry_unchanged`)."""
        if not self.connection:
            return []
        rows = self.execute_query(
            """
            SELECT lt.slot_id, lt.team_id, lt.own_look, t.creation_source IS NOT DISTINCT FROM 'league_entry' AS was_entered,
                   e.slot_id IS NOT NULL AS has_entry,
                   COALESCE(e.entered_at <= s.created_at AND entered.updated_at <= s.created_at, FALSE) AS is_entry_unchanged
              FROM internal.league_season s
              JOIN internal.league_team lt ON lt.season_id = s.season_id
              JOIN internal.user_teams t ON t.team_id = lt.team_id
              LEFT JOIN internal.league_entry e ON e.slot_id = lt.slot_id
              LEFT JOIN internal.user_teams entered ON entered.team_id = e.team_id
             WHERE s.league_id = %s::uuid AND s.season_number = %s
            """,
            (league_id, season_number),
        )
        return [self._stringify_uuid_fields(dict(row), ('slot_id', 'team_id')) for row in rows]

    @staticmethod
    def _copy_team_roster(cur, from_team_id: str, to_team_id: str) -> None:
        cur.execute(
            """
            INSERT INTO internal.user_team_roster (team_id, card_id, card_source, roster_position, sort_order, draft_order, pick_source, updated_at)
            SELECT %s, card_id, card_source, roster_position, sort_order, draft_order, pick_source, NOW()
              FROM internal.user_team_roster WHERE team_id = %s
            """,
            (to_team_id, from_team_id),
        )

    @staticmethod
    def _copy_team_lineups(cur, from_team_id: str, to_team_id: str) -> None:
        cur.execute(
            """
            INSERT INTO internal.user_team_lineups (team_id, lineup_index, lineup_name, card_id, card_source, batting_order, updated_at)
            SELECT %s, lineup_index, lineup_name, card_id, card_source, batting_order, NOW()
              FROM internal.user_team_lineups WHERE team_id = %s
            """,
            (to_team_id, from_team_id),
        )

    def get_league_entries(self, league_id: str) -> list[dict]:
        """The team each slot has entered for the next season (leagues without a draft), as it is now, oldest entry
        first. `problems` is why it doesn't fit the league, as of the last check. `copied_from_id` is the team a CPU
        team's copy was made from."""
        if not self.connection:
            return []
        rows = self.execute_query(
            """
            SELECT e.slot_id, e.team_id, e.problems, t.user_id AS owner_user_id,
                   (CASE WHEN t.creation_source = 'league_cpu' THEN t.forked_from_id END)::text AS copied_from_id, t.name, t.abbreviation, t.primary_color, t.secondary_color, t.logo_url
              FROM internal.league_entry e
              JOIN internal.league_slot m ON m.slot_id = e.slot_id
              JOIN internal.user_teams t ON t.team_id = e.team_id
             WHERE m.league_id = %s::uuid
             ORDER BY e.entered_at, e.slot_id
            """,
            (league_id,),
        )
        return [self._stringify_uuid_fields(dict(row), ('slot_id', 'team_id')) for row in rows]

    def get_league_entry_cards(self, league_id: str) -> list[dict]:
        """Every card on the teams entered for a league's next season, with the slot it's entered for."""
        if not self.connection:
            return []
        rows = self.execute_query(
            """
            SELECT e.slot_id, r.card_id, r.card_source
              FROM internal.league_entry e
              JOIN internal.league_slot m ON m.slot_id = e.slot_id
              JOIN internal.user_team_roster r ON r.team_id = e.team_id
             WHERE m.league_id = %s::uuid
            """,
            (league_id,),
        )
        return [self._stringify_uuid_fields(dict(row), ('slot_id',)) for row in rows]

    @classmethod
    def _enter_inherited_team(cls, cur, slot_id: str, user_id: str, fields: dict) -> None:
        """Give `user_id` a Team Builder copy of the slot's latest season's team, set up with `fields`, and enter it for the
        next season. Does nothing before the first season. It's dated to that season's start, so until they edit it the
        season's own version carries over (`get_league_carryovers`)."""
        cur.execute(
            """
            SELECT t.team_id, t.name, t.logo_url, t.bullpen_order_custom, t.abbreviation, t.primary_color, t.secondary_color, lt.own_look, s.created_at
              FROM internal.league_team lt
              JOIN internal.league_season s ON s.season_id = lt.season_id
              JOIN internal.user_teams t ON t.team_id = lt.team_id
             WHERE lt.slot_id = %s::uuid
             ORDER BY s.season_number DESC LIMIT 1
            """,
            (slot_id,),
        )
        last = cur.fetchone()
        if last is None:
            return
        row = {
            **{key: last[key] for key in ('name', 'logo_url', 'bullpen_order_custom', *cls._LEAGUE_LOOK_FIELDS)},
            **(last['own_look'] or {}),
            **{key: extras.Json(value) if isinstance(value, dict) else value for key, value in fields.items()},
            'user_id': user_id, 'source': 'user', 'is_public': False, 'creation_source': 'league_handover', 'updated_at': last['created_at'],
        }
        cur.execute(
            f"INSERT INTO internal.user_teams ({', '.join(row)}) VALUES ({', '.join(['%s'] * len(row))}) RETURNING team_id", tuple(row.values()),
        )
        team_id = cur.fetchone()['team_id']
        cls._copy_team_roster(cur, last['team_id'], team_id)
        cls._copy_team_lineups(cur, last['team_id'], team_id)
        cur.execute(
            "INSERT INTO internal.league_entry (slot_id, team_id, entered_at) VALUES (%s::uuid, %s, %s)", (slot_id, team_id, last['created_at']),
        )

    # clock_timestamp(), not NOW(): teams entered together keep the order they were given
    _SET_LEAGUE_ENTRY = """
        INSERT INTO internal.league_entry (slot_id, team_id, entered_at) VALUES (%s::uuid, %s::uuid, clock_timestamp())
        ON CONFLICT (slot_id) DO UPDATE SET team_id = EXCLUDED.team_id, entered_at = EXCLUDED.entered_at, problems = '{}'
    """

    def set_league_entry(self, slot_id: str, team_id: str | None) -> None:
        """Enter a slot's team for the next season, or take it out (None)."""
        if not self.connection:
            return
        with self._transaction() as cur:
            old_team_id = self._league_entry_team(cur, slot_id)
            if team_id is None:
                cur.execute("DELETE FROM internal.league_entry WHERE slot_id = %s::uuid", (slot_id,))
            else:
                cur.execute(self._SET_LEAGUE_ENTRY, (slot_id, team_id))
            self._drop_cpu_copy(cur, old_team_id)

    def set_league_entry_problems(self, problems: dict[str, list[str]]) -> None:
        """Save what keeps each slot's entered team from fitting its league (slot id -> problems, empty if it fits)."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            for slot_id, found in problems.items():
                cur.execute(
                    "UPDATE internal.league_entry SET problems = %s::text[] WHERE slot_id = %s::uuid AND problems <> %s::text[]",
                    (found, slot_id, found),
                )

    def get_league_season(self, league_id: str, season_number: int | None = None) -> dict | None:
        """A league's season by number, or its latest when `season_number` is None."""
        if not self.connection:
            return None
        rows = self.execute_query(
            f"""
            SELECT {self._LEAGUE_SEASON_COLUMNS} FROM internal.league_season
             WHERE league_id = %s::uuid AND (%s::int IS NULL OR season_number = %s::int)
             ORDER BY season_number DESC
             LIMIT 1
            """,
            (league_id, season_number, season_number),
        )
        return self._stringify_uuid_fields(dict(rows[0]), self._LEAGUE_SEASON_UUID_FIELDS) if rows else None

    def get_league_season_state(self, season_id: str) -> dict:
        if not self.connection:
            return {}
        rows = self.execute_query("SELECT state FROM internal.league_season WHERE season_id = %s::uuid", (season_id,))
        return (rows[0]['state'] or {}) if rows else {}

    def get_league_season_calendar(self, season_id: str) -> dict:
        """Just the part of `get_league_season_state` that turns a day number into a date."""
        if not self.connection:
            return {}
        rows = self.execute_query(
            "SELECT state->>'year' AS year, state->>'start_date' AS start_date FROM internal.league_season WHERE season_id = %s::uuid", (season_id,))
        return dict(rows[0]) if rows else {}

    def get_league_season_names(self, league_id: str) -> list[dict]:
        """`{season_number, name, is_test}` for every season, oldest first."""
        if not self.connection:
            return []
        return [dict(row) for row in self.execute_query(
            "SELECT season_number, name, is_test FROM internal.league_season WHERE league_id = %s::uuid ORDER BY season_number", (league_id,))]

    def update_league_season_details(self, season_id: str, name: str | None, is_test: bool) -> None:
        """Set what a season is called (None for its number) and whether it's left out of the league's history."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("UPDATE internal.league_season SET name = %s, is_test = %s WHERE season_id = %s::uuid", (name, is_test, season_id))

    def update_league_season_config(self, season_id: str, config: dict) -> bool:
        """Replace a season's config before its regular season starts (while drafting or in setup)."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute(
                "UPDATE internal.league_season SET config = %s WHERE season_id = %s::uuid AND status IN ('drafting', 'setup')",
                (extras.Json(config), season_id),
            )
            return cur.rowcount > 0

    def set_league_season_ready_by(self, season_id: str, ready_by: datetime | None) -> bool:
        """Set or clear when every team counts as ready. False if the season isn't in `setup`."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute(
                "UPDATE internal.league_season SET ready_by = %s WHERE season_id = %s::uuid AND status = 'setup'",
                (ready_by, season_id),
            )
            return cur.rowcount > 0

    def set_league_team_ready(self, season_id: str, slot_id: str, is_ready: bool) -> bool:
        """Record that a team's manager is ready, or isn't anymore. False if the season isn't in `setup`."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute(
                """
                UPDATE internal.league_team lt SET ready_at = CASE WHEN %s THEN COALESCE(lt.ready_at, NOW()) END
                  FROM internal.league_season s
                 WHERE s.season_id = lt.season_id AND s.status = 'setup' AND lt.season_id = %s::uuid AND lt.slot_id = %s::uuid
                """,
                (is_ready, season_id, slot_id),
            )
            return cur.rowcount > 0

    def start_league_regular_season(self, season_id: str, games: list[dict], state: dict) -> bool:
        """`setup` -> `regular`: write every regular-season game and the opening sim state.
        False if the season wasn't in `setup` (someone else already started it)."""
        if not self.connection:
            raise RuntimeError("No database connection")
        try:
            with self._transaction() as cur:
                cur.execute(
                    "UPDATE internal.league_season SET status = 'regular', state = %s WHERE season_id = %s::uuid AND status = 'setup'",
                    (extras.Json(state), season_id),
                )
                if cur.rowcount == 0:
                    raise _LeagueWriteRejected()
                execute_values(cur, """
                    INSERT INTO internal.league_game (season_id, game_index, day, round, home_key, away_key)
                    VALUES %s
                """, [(season_id, g['game_index'], g['day'], 'REG', g['home_key'], g['away_key']) for g in games])
        except _LeagueWriteRejected:
            return False
        return True

    # A CHUNK THAT HASN'T REPORTED PROGRESS IN THIS LONG IS TREATED AS DEAD (ITS WORKER WAS KILLED
    # WITH THE DYNO), SO THE SEASON ISN'T LOCKED FOREVER.
    _LEAGUE_JOB_STALE_MINUTES = 10

    def claim_league_season_job(self, season_id: str, total: int) -> bool:
        """Mark a sim chunk as running. False if one is already running (and not stale)."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute(
                f"""
                UPDATE internal.league_season
                   SET job_status = 'running', job_progress = 0, job_total = %s, job_error = NULL, job_started_at = NOW()
                 WHERE season_id = %s::uuid
                   AND status IN ('regular', 'postseason')
                   AND (job_status <> 'running' OR job_started_at < NOW() - INTERVAL '{self._LEAGUE_JOB_STALE_MINUTES} minutes')
                """,
                (total, season_id),
            )
            return cur.rowcount > 0

    def update_league_season_job_progress(self, season_id: str, progress: int) -> None:
        """Bump the running chunk's progress. Also refreshes `job_started_at`, which doubles as a
        heartbeat for the stale-job check."""
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute(
                "UPDATE internal.league_season SET job_progress = %s, job_started_at = NOW() WHERE season_id = %s::uuid AND job_status = 'running'",
                (progress, season_id),
            )

    def fail_league_season_job(self, season_id: str, error: str) -> None:
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute(
                "UPDATE internal.league_season SET job_status = 'failed', job_error = %s WHERE season_id = %s::uuid",
                (error[:1000], season_id),
            )

    def save_league_chunk(self, season_id: str, played: list[dict], status: str, state: dict, summary: dict,
                          team_totals: list[dict], player_totals: list[dict],
                          champion_team_id: str | None = None, awards: dict | None = None) -> None:
        """Write everything one sim chunk produced, atomically: each played game (a scheduled
        regular-season row is filled in, a postseason row inserted), the new sim state and
        summary, its team and player rows, the season status, and - once it's complete - the champion and
        awards. Ends the running job."""
        if not self.connection:
            raise RuntimeError("No database connection")
        with self._transaction() as cur:
            if played:
                execute_values(cur, """
                    INSERT INTO internal.league_game
                        (season_id, game_index, day, round, series_id, home_key, away_key, home_score, away_score, status, result)
                    VALUES %s
                    ON CONFLICT (season_id, game_index) DO UPDATE SET
                        home_score = EXCLUDED.home_score, away_score = EXCLUDED.away_score,
                        status = EXCLUDED.status, result = EXCLUDED.result
                """, [
                    (season_id, g['game_index'], g['day'], g['round'], g.get('series_id'), g['home_key'], g['away_key'],
                     g['home_score'], g['away_score'], 'final', extras.Json(g['result']))
                    for g in played
                ], template="(%s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)")
            cur.execute(
                """
                UPDATE internal.league_season
                   SET status = %s, state = %s, summary = %s, last_day = %s,
                       champion_team_id = COALESCE(%s::uuid, champion_team_id),
                       awards = COALESCE(%s, awards),
                       completed_at = CASE WHEN %s = 'complete' THEN NOW() ELSE completed_at END,
                       job_status = 'idle', job_progress = job_total, job_error = NULL
                 WHERE season_id = %s::uuid
                """,
                (status, extras.Json(state), extras.Json(summary), state['last_day'], champion_team_id,
                 extras.Json(awards) if awards is not None else None, status, season_id),
            )
            self._write_league_season_totals(cur, season_id, team_totals, player_totals)

    _LEAGUE_TEAM_SEASON_COLUMNS = (
        'slot_id', 'team_key', 'wins', 'losses', 'runs_scored', 'runs_allowed', 'league', 'division', 'is_division_winner', 'playoff_seed',
        'finish', 'postseason_wins', 'postseason_losses', 'longest_win_streak', 'longest_losing_streak', 'fielding',
    )
    _LEAGUE_PLAYER_SEASON_COLUMNS = (
        'slot_id', 'card_id', 'stage', 'player_type', 'player_id', 'name', 'card_year', 'card_team', 'card_source', 'points', 'command',
        'position', 'roster_position', 'totals', 'positions_played', 'fielding', 'expected',
    )

    @classmethod
    def _write_league_season_totals(cls, cur, season_id: str, teams: list[dict], players: list[dict]) -> None:
        """Swap in a season's `LeagueSeasonTotals` rows."""
        for table, columns, rows in (('league_team_season', cls._LEAGUE_TEAM_SEASON_COLUMNS, teams), ('league_player_season', cls._LEAGUE_PLAYER_SEASON_COLUMNS, players)):
            cur.execute(f"DELETE FROM internal.{table} WHERE season_id = %s::uuid", (season_id,))
            if rows:
                execute_values(
                    cur, f"INSERT INTO internal.{table} (season_id, {', '.join(columns)}) VALUES %s",
                    [(season_id, *(extras.Json(row[column]) if isinstance(row[column], dict) else row[column] for column in columns)) for row in rows],
                    template=f"(%s::uuid, %s::uuid, {', '.join(['%s'] * (len(columns) - 1))})",
                )

    def save_league_season_totals(self, season_id: str, last_day: int, teams: list[dict], players: list[dict]) -> None:
        """Save rebuilt rows, unless the season has been played past `last_day` since. Its own save wrote newer ones."""
        with self._transaction() as cur:
            # LOCKED SO TWO REBUILDS TAKE TURNS: BOTH DELETING FIRST WOULD MAKE THE SECOND'S INSERT A DUPLICATE
            cur.execute("SELECT 1 FROM internal.league_season WHERE season_id = %s::uuid AND last_day = %s FOR UPDATE", (season_id, last_day))
            if cur.fetchone():
                self._write_league_season_totals(cur, season_id, teams, players)

    def get_league_seasons_without_totals(self, league_id: str) -> list[int]:
        """The numbers of seasons played before their team and player rows, or the players' fielding, were kept."""
        if not self.connection:
            return []
        return [row['season_number'] for row in self.execute_query(
            """
            SELECT s.season_number FROM internal.league_season s
             WHERE s.league_id = %s::uuid AND s.last_day > 0 AND s.job_status <> 'running'
               AND (NOT EXISTS (SELECT 1 FROM internal.league_team_season t WHERE t.season_id = s.season_id)
                    OR EXISTS (SELECT 1 FROM internal.league_player_season p WHERE p.season_id = s.season_id AND p.fielding IS NULL))
             ORDER BY s.season_number
            """,
            (league_id,),
        )]

    def get_league_team_seasons(self, league_id: str, season_id: str | None = None) -> list[dict]:
        """Every team's record in every season (or just one), oldest first, with its name then and who managed it."""
        if not self.connection:
            return []
        columns = ', '.join(f'ts.{column}' for column in self._LEAGUE_TEAM_SEASON_COLUMNS)
        rows = self.execute_query(
            f"""
            SELECT s.season_id, s.season_number, s.name AS season_name, s.is_test, s.status, {columns}, manager.user_id, manager.display_name, manager.manager,
                   t.team_id, t.name, t.abbreviation, t.primary_color, t.secondary_color, t.logo_url
              FROM internal.league_season s
              JOIN internal.league_team_season ts ON ts.season_id = s.season_id
              JOIN internal.league_slot ls ON ls.slot_id = ts.slot_id
              JOIN internal.league_team lt ON lt.season_id = s.season_id AND lt.slot_id = ts.slot_id
              JOIN internal.user_teams t ON t.team_id = lt.team_id
              LEFT JOIN {self._LEAGUE_SLOT_SEASON_MANAGER} manager ON TRUE
             WHERE s.league_id = %s::uuid AND (%s::uuid IS NULL OR s.season_id = %s::uuid)
             ORDER BY s.season_number, ts.wins DESC
            """,
            (league_id, season_id, season_id),
        )
        return [self._stringify_uuid_fields(dict(row), ('season_id', 'slot_id', 'team_id')) for row in rows]

    def get_league_player_seasons(self, league_id: str, season_id: str | None = None, card_id: str | None = None,
                                  stage: str | None = None, include_expected: bool = False) -> list[dict]:
        """Every player's season rows, oldest season first, narrowed to a season, a card or a stage."""
        if not self.connection:
            return []
        columns = ', '.join(f'ps.{column}' for column in self._LEAGUE_PLAYER_SEASON_COLUMNS if include_expected or column != 'expected')
        rows = self.execute_query(
            f"""
            SELECT s.season_id, s.season_number, {columns}
              FROM internal.league_season s
              JOIN internal.league_player_season ps ON ps.season_id = s.season_id
             WHERE s.league_id = %s::uuid
               AND (%s::uuid IS NULL OR s.season_id = %s::uuid)
               AND (%s::text IS NULL OR ps.card_id = %s::text)
               AND (%s::text IS NULL OR ps.stage = %s::text)
             ORDER BY s.season_number, ps.points DESC
            """,
            (league_id, season_id, season_id, card_id, card_id, stage, stage),
        )
        return [self._stringify_uuid_fields(dict(row), ('season_id', 'slot_id')) for row in rows]

    def get_league_season_stat_sums(self, league_id: str) -> list[dict]:
        """`{season_id, player_type, totals}`: every regular season's league-wide counting stats."""
        if not self.connection:
            return []
        return [self._stringify_uuid_fields(dict(row), ('season_id',)) for row in self.execute_query(
            """
            SELECT season_id, player_type, jsonb_object_agg(stat, total) AS totals
              FROM (SELECT ps.season_id, ps.player_type, item.key AS stat, SUM(item.value::float) AS total
                      FROM internal.league_player_season ps
                      JOIN internal.league_season s ON s.season_id = ps.season_id
                     CROSS JOIN LATERAL jsonb_each_text(ps.totals) item
                     WHERE s.league_id = %s::uuid AND ps.stage = 'REG'
                     GROUP BY 1, 2, 3) sums
             GROUP BY 1, 2
            """,
            (league_id,),
        )]

    def get_league_player_games(self, season_id: str, team_key: str, card_id: str) -> list[dict]:
        """A card's box score line in each game it played for a team, in order."""
        if not self.connection:
            return []
        return [dict(row) for row in self.execute_query(
            f"""
            SELECT {self._LEAGUE_GAME_LIST_COLUMNS}, line.value AS line
              FROM internal.league_game g
             CROSS JOIN LATERAL (SELECT g.result->(CASE WHEN g.home_key = %s THEN 'home_box_score' ELSE 'away_box_score' END) AS box) side
             CROSS JOIN LATERAL jsonb_array_elements(COALESCE(side.box->'batting', '[]') || COALESCE(side.box->'pitching', '[]')) line
             WHERE g.season_id = %s::uuid AND g.status = 'final' AND (g.home_key = %s OR g.away_key = %s)
               AND line.value->>'id' = %s
             ORDER BY g.game_index
            """,
            (team_key, season_id, team_key, team_key, card_id),
        )]

    def get_league_team_box_scores(self, season_id: str, team_key: str) -> list[dict]:
        """A team's own side of each regular season game it has played, in order: `batting` and `pitching` lines, and
        both teams' runs by inning."""
        if not self.connection:
            return []
        return [dict(row) for row in self.execute_query(
            """
            SELECT g.game_index, g.day, g.home_key = %s AS is_home, g.result->'linescore'->'innings' AS innings,
                   side.box->'batting' AS batting, side.box->'pitching' AS pitching
              FROM internal.league_game g
             CROSS JOIN LATERAL (SELECT g.result->(CASE WHEN g.home_key = %s THEN 'home_box_score' ELSE 'away_box_score' END) AS box) side
             WHERE g.season_id = %s::uuid AND g.status = 'final' AND g.round = 'REG' AND (g.home_key = %s OR g.away_key = %s)
               AND jsonb_typeof(side.box) = 'object'
             ORDER BY g.game_index
            """,
            (team_key, team_key, season_id, team_key, team_key),
        )]

    def get_league_team_cards(self, season_id: str, slot_id: str) -> list[dict]:
        """Every card on a team's roster this season with where it's rostered, whether or not it has played. Fields
        are named as in `league_player_season`, plus the card's `ip`."""
        if not self.connection:
            return []
        return [dict(row) for row in self.execute_query(
            """
            SELECT r.card_id, r.card_source, UPPER(r.roster_position) AS roster_position, kept.card_data->>'player_type' AS player_type,
                   COALESCE(kept.card_data->>'bref_id', r.card_id) AS player_id, kept.card_data->>'name' AS name,
                   kept.card_data->>'year' AS card_year, kept.card_data->>'team' AS card_team,
                   COALESCE((kept.card_data->>'points')::float, 0)::int AS points,
                   COALESCE((kept.card_data->'chart'->>'command')::float, 0) AS command,
                   COALESCE((kept.card_data->>'ip')::float, 0)::int AS ip
              FROM internal.league_team lt
              JOIN internal.user_team_roster r ON r.team_id = lt.team_id
             CROSS JOIN LATERAL (
                    SELECT card_data FROM internal.league_draft_pick WHERE season_id = lt.season_id AND release_card_id::text = r.card_id
                     UNION ALL
                    SELECT card_data FROM internal.league_card WHERE season_id = lt.season_id AND card_id = r.card_id
                     LIMIT 1
                   ) kept
             WHERE lt.season_id = %s::uuid AND lt.slot_id = %s::uuid
            """,
            (season_id, slot_id),
        )]

    def get_league_extreme_games(self, league_id: str) -> dict[str, dict]:
        """The league's most lopsided game (`margin`) and the one with the most runs by a team (`runs`), test seasons aside."""
        if not self.connection:
            return {}
        games = {}
        for record, amount in (('margin', 'ABS(home_score - away_score)'), ('runs', 'GREATEST(home_score, away_score)')):
            rows = self.execute_query(
                f"""
                SELECT s.season_number, {self._LEAGUE_GAME_LIST_COLUMNS.replace('status', 'g.status')}
                  FROM internal.league_game g JOIN internal.league_season s ON s.season_id = g.season_id
                 WHERE s.league_id = %s::uuid AND NOT s.is_test AND g.status = 'final'
                 ORDER BY {amount} DESC, s.season_number, g.game_index LIMIT 1
                """,
                (league_id,),
            )
            if rows:
                games[record] = dict(rows[0])
        return games

    _LEAGUE_GAME_LIST_COLUMNS = "game_index, day, round, series_id, home_key, away_key, home_score, away_score, status"

    def get_league_games(self, season_id: str, status: str | None = None, day: int | None = None,
                         team_key: str | None = None, include_result: bool = False, include_starters: bool = False) -> list[dict]:
        """A season's games in play order, optionally narrowed to a status, a day, or one team. `include_starters`
        adds just the two starting pitchers from each result."""
        if not self.connection:
            return []
        starters = ", result->'home_starting_pitcher' AS home_starting_pitcher, result->'away_starting_pitcher' AS away_starting_pitcher"
        rows = self.execute_query(
            f"""
            SELECT {self._LEAGUE_GAME_LIST_COLUMNS}{', result' if include_result else ''}{starters if include_starters else ''}
              FROM internal.league_game
             WHERE season_id = %s::uuid
               AND (%s::text IS NULL OR status = %s::text)
               AND (%s::int IS NULL OR day = %s::int)
               AND (%s::text IS NULL OR home_key = %s::text OR away_key = %s::text)
             ORDER BY game_index
            """,
            (season_id, status, status, day, day, team_key, team_key, team_key),
        )
        return [dict(row) for row in rows]

    def get_league_game(self, season_id: str, game_index: int) -> dict | None:
        if not self.connection:
            return None
        rows = self.execute_query(
            f"SELECT {self._LEAGUE_GAME_LIST_COLUMNS}, result FROM internal.league_game WHERE season_id = %s::uuid AND game_index = %s",
            (season_id, game_index),
        )
        return dict(rows[0]) if rows else None

    def get_league_draft_cards(self, season_id: str) -> dict[str, dict]:
        """Roster card id -> the full card frozen when it was drafted (or when the season started, for teams
        managers brought), for every card this season."""
        if not self.connection:
            return {}
        rows = self.execute_query(
            "SELECT release_card_id::text AS release_card_id, card_data FROM internal.league_draft_pick WHERE season_id = %s::uuid",
            (season_id,),
        )
        if not rows:  # NO DRAFT
            rows = self.execute_query(
                "SELECT card_id AS release_card_id, card_data FROM internal.league_card WHERE season_id = %s::uuid", (season_id,),
            )
        return {row['release_card_id']: row['card_data'] for row in rows}

    def get_league_card(self, league_id: str, card_id: str) -> dict | None:
        """The full card behind a roster card id, as frozen the last season the league had it."""
        return self.get_league_cards(league_id, [card_id]).get(card_id)

    def get_league_cards(self, league_id: str, card_ids: list[str]) -> dict[str, dict]:
        """Card id -> the full card, as frozen the last season the league had it. Leaves out cards it never had."""
        if not self.connection or not card_ids:
            return {}
        rows = self.execute_query(
            """
            SELECT DISTINCT ON (kept.card_id) kept.card_id, kept.card_data
              FROM internal.league_season s
             CROSS JOIN LATERAL (
                    SELECT release_card_id::text AS card_id, card_data FROM internal.league_draft_pick
                     WHERE season_id = s.season_id AND release_card_id::text = ANY(%s)
                     UNION ALL
                    SELECT card_id, card_data FROM internal.league_card WHERE season_id = s.season_id AND card_id = ANY(%s)
                   ) kept
             WHERE s.league_id = %s::uuid
             ORDER BY kept.card_id, s.season_number DESC
            """,
            (card_ids, card_ids, league_id),
        )
        return {row['card_id']: row['card_data'] for row in rows}

    def get_league_preview_slots(self, team_ids: list[str]) -> list[dict]:
        """Every roster slot on `team_ids`, with the draft fields of its card as kept for the team's season. `is_kept` is
        False, and those are null, for a team that isn't in a season or a card that isn't kept yet."""
        if not self.connection or not team_ids:
            return []
        return [dict(row) for row in self.execute_query(
            """
            SELECT r.team_id::text AS team_id, r.card_id, UPPER(r.card_source) AS card_source, UPPER(r.roster_position) AS roster_position,
                   kept.card_data IS NOT NULL AS is_kept, kept.card_data->>'name' AS name, (kept.card_data->>'points')::float AS points,
                   kept.card_data->>'player_type' AS player_type, kept.card_data->>'bref_id' AS bref_id
              FROM internal.user_team_roster r
              LEFT JOIN internal.league_team lt ON lt.team_id = r.team_id
              LEFT JOIN LATERAL (
                    SELECT card_data FROM internal.league_draft_pick WHERE season_id = lt.season_id AND release_card_id::text = r.card_id
                     UNION ALL
                    SELECT card_data FROM internal.league_card WHERE season_id = lt.season_id AND card_id = r.card_id
                     LIMIT 1
                   ) kept ON TRUE
             WHERE r.team_id = ANY(%s::uuid[])
            """,
            (team_ids,),
        )]

    def get_league_card_images(self, team_ids: list[str]) -> dict[tuple[str, str], str]:
        """(team id, card id) -> the thumbnail's storage path, for each card of `team_ids` that has one."""
        if not self.connection or not team_ids:
            return {}
        rows = self.execute_query(
            "SELECT team_id::text AS team_id, card_id, thumbnail_path FROM internal.league_card_image WHERE team_id = ANY(%s::uuid[])", (team_ids,),
        )
        return {(row['team_id'], row['card_id']): row['thumbnail_path'] for row in rows}

    def get_league_card_image_paths(self, card_ids: list[str]) -> dict[str, set[str]]:
        """Card id -> the thumbnails any league team has for it. They differ by image libraries, and by the card's content
        when it was rendered."""
        paths: dict[str, set[str]] = {}
        if not self.connection or not card_ids:
            return paths
        for row in self.execute_query("SELECT DISTINCT card_id, thumbnail_path FROM internal.league_card_image WHERE card_id = ANY(%s)", (card_ids,)):
            paths.setdefault(row['card_id'], set()).add(row['thumbnail_path'])
        return paths

    def save_league_card_images(self, images: dict[tuple[str, str], str]) -> None:
        """Keep thumbnails' storage paths, by (team id, card id)."""
        if not self.connection or not images:
            return
        team_ids, card_ids = zip(*images)
        with self.connection.cursor() as cur:
            cur.execute(
                """
                INSERT INTO internal.league_card_image (team_id, card_id, thumbnail_path)
                SELECT * FROM UNNEST(%s::uuid[], %s::text[], %s::text[])
                ON CONFLICT (team_id, card_id) DO UPDATE SET thumbnail_path = EXCLUDED.thumbnail_path, rendered_at = NOW()
                """,
                (list(team_ids), list(card_ids), list(images.values())),
            )

    def get_league_unfrozen_cards(self, season_id: str) -> list[dict]:
        """`{card_id, card_source}` for each rostered card of a brought-team season not in `league_card` yet."""
        if not self.connection:
            return []
        return [dict(row) for row in self.execute_query(
            """
            SELECT DISTINCT r.card_id, r.card_source
              FROM internal.league_team lt
              JOIN internal.user_team_roster r ON r.team_id = lt.team_id
             WHERE lt.season_id = %s::uuid
               AND NOT EXISTS (SELECT 1 FROM internal.league_card c WHERE c.season_id = lt.season_id AND c.card_id = r.card_id)
             ORDER BY r.card_id
            """,
            (season_id,),
        )]

    def freeze_league_cards(self, season_id: str, cards: dict[str, dict]) -> None:
        """Keep full cards (card_id -> card) for a season. One already kept stays as it is."""
        if not self.connection or not cards:
            return
        with self.connection.cursor() as cur:
            execute_values(
                cur, "INSERT INTO internal.league_card (season_id, card_id, card_data) VALUES %s ON CONFLICT DO NOTHING",
                [(season_id, card_id, extras.Json(card)) for card_id, card in cards.items()], template="(%s::uuid, %s, %s)",
            )

    def get_league_history(self, league_id: str) -> list[dict]:
        """Every season of a league, newest first, with its champion's identity and who managed it then."""
        if not self.connection:
            return []
        rows = self.execute_query(
            f"""
            SELECT s.season_id, s.season_number, s.name, s.is_test, s.status, s.awards, s.rules, s.completed_at, s.champion_team_id,
                   t.name AS champion_name, t.abbreviation AS champion_abbreviation,
                   t.primary_color AS champion_primary_color, t.secondary_color AS champion_secondary_color,
                   manager.manager AS champion_manager
              FROM internal.league_season s
              LEFT JOIN internal.user_teams t ON t.team_id = s.champion_team_id
              LEFT JOIN internal.league_team lt ON lt.team_id = s.champion_team_id
              LEFT JOIN internal.league_slot ls ON ls.slot_id = lt.slot_id
              LEFT JOIN {self._LEAGUE_SLOT_SEASON_MANAGER} manager ON TRUE
             WHERE s.league_id = %s::uuid
             ORDER BY s.season_number DESC
            """,
            (league_id,),
        )
        return [self._stringify_uuid_fields(dict(row), ('season_id', 'champion_team_id')) for row in rows]

    def copy_league_season(self, league_id: str, from_season_id: str, season_number: int, seed: int) -> str | None:
        """Keep a draft league's teams: create season `season_number` in `setup` with every team copied from
        `from_season_id` - a fresh `user_teams` row per slot carrying the same identity, roster
        slots and saved lineups - plus that season's rules and picks, so each card keeps the version it was frozen at. Returns the new season id, or None if that season already exists."""
        if not self.connection:
            raise RuntimeError("No database connection")
        try:
            with self._transaction() as cur:
                cur.execute(
                    """
                    INSERT INTO internal.league_season (league_id, season_number, status, seed, config, rules)
                    SELECT league_id, %s, 'setup', %s, config, rules FROM internal.league_season WHERE season_id = %s::uuid
                    RETURNING season_id
                    """,
                    (season_number, seed, from_season_id),
                )
                season_id = str(cur.fetchone()['season_id'])
                cur.execute(
                    """
                    SELECT lt.slot_id, lt.team_id, lt.own_look, ls.user_id
                      FROM internal.league_team lt JOIN internal.league_slot ls ON ls.slot_id = lt.slot_id
                     WHERE lt.season_id = %s::uuid
                    """,
                    (from_season_id,),
                )
                for old in cur.fetchall():
                    cur.execute(
                        """
                        INSERT INTO internal.user_teams
                            (user_id, name, abbreviation, primary_color, secondary_color, showdown_set, logo_url,
                             pts_limit, roster_size, min_bench, min_bullpen, num_starters, bench_pts_multiplier, bullpen_order_custom, source, is_public)
                        SELECT %s, name, abbreviation, primary_color, secondary_color, showdown_set, logo_url,
                               pts_limit, roster_size, min_bench, min_bullpen, num_starters, bench_pts_multiplier, bullpen_order_custom, 'league', FALSE
                          FROM internal.user_teams WHERE team_id = %s
                        RETURNING team_id
                        """,
                        (old['user_id'], old['team_id']),  # WHOEVER MANAGES THE SLOT NOW
                    )
                    new_team_id = cur.fetchone()['team_id']
                    self._copy_team_roster(cur, old['team_id'], new_team_id)
                    self._copy_team_lineups(cur, old['team_id'], new_team_id)
                    cur.execute(
                        "INSERT INTO internal.league_team (season_id, slot_id, team_id, own_look) VALUES (%s::uuid, %s, %s, %s)",
                        (season_id, old['slot_id'], new_team_id, extras.Json(old['own_look']) if old['own_look'] else None),
                    )
                cur.execute(
                    """
                    INSERT INTO internal.league_draft_pick
                        (season_id, overall_pick, round, slot_id, release_card_id, source_card_id, card_data, is_auto, picked_at)
                    SELECT %s::uuid, overall_pick, round, slot_id, release_card_id, source_card_id, card_data, is_auto, picked_at
                      FROM internal.league_draft_pick WHERE season_id = %s::uuid
                    """,
                    (season_id, from_season_id),
                )
                cur.execute("UPDATE internal.league SET updated_at = NOW() WHERE league_id = %s::uuid", (league_id,))
        except psycopg2.errors.UniqueViolation:
            return None
        return season_id

    LEAGUE_LOOK_STATUSES = ('drafting', 'setup')
    _LEAGUE_LOOK_FIELDS = ('abbreviation', 'primary_color', 'secondary_color')

    def set_league_team_looks(self, season_id: str, looks: dict[str, dict]) -> bool:
        """Show each of a season's teams in `looks` (slot id -> abbreviation and colors) that way, keeping its own look to
        give back once it's not in there. Returns False if the season has started, which fixes its abbreviations."""
        if not self.connection:
            raise RuntimeError("No database connection")
        with self._transaction() as cur:
            # THE SEASON ROW LOCK KEEPS IT FROM STARTING HALFWAY THROUGH
            cur.execute(
                "SELECT 1 FROM internal.league_season WHERE season_id = %s::uuid AND status = ANY(%s) FOR UPDATE",
                (season_id, list(self.LEAGUE_LOOK_STATUSES)),
            )
            if cur.fetchone() is None:
                return False
            cur.execute(
                """
                SELECT lt.slot_id::text AS slot_id, lt.team_id, lt.own_look, t.abbreviation, t.primary_color, t.secondary_color
                  FROM internal.league_team lt JOIN internal.user_teams t ON t.team_id = lt.team_id
                 WHERE lt.season_id = %s::uuid
                """,
                (season_id,),
            )
            for team in cur.fetchall():
                current = {field: team[field] for field in self._LEAGUE_LOOK_FIELDS}
                own = team['own_look'] or current
                club = looks.get(team['slot_id'])
                shown = club or own
                if shown != current:
                    cur.execute(
                        "UPDATE internal.user_teams SET abbreviation = %s, primary_color = %s, secondary_color = %s, updated_at = NOW() WHERE team_id = %s",
                        (*(shown[field] for field in self._LEAGUE_LOOK_FIELDS), team['team_id']),
                    )
                if (club is None) != (team['own_look'] is None):
                    cur.execute("UPDATE internal.league_team SET own_look = %s WHERE team_id = %s", (extras.Json(own) if club else None, team['team_id']))
        return True

    def update_league_season_status(self, season_id: str, from_status: str, to_status: str) -> bool:
        """Move a season from `from_status` to `to_status`. False if it wasn't in `from_status`
        (someone else already moved it)."""
        if not self.connection:
            return False
        with self.connection.cursor() as cur:
            cur.execute(
                """
                UPDATE internal.league_season
                   SET status = %s, completed_at = CASE WHEN %s = 'complete' THEN NOW() ELSE completed_at END
                 WHERE season_id = %s::uuid AND status = %s
                """,
                (to_status, to_status, season_id, from_status),
            )
            return cur.rowcount > 0

    def get_league_teams(self, season_id: str) -> list[dict]:
        """A season's teams with their identity and who managed them that season, in draft-slot order."""
        if not self.connection:
            return []
        rows = self.execute_query(
            f"""
            SELECT lt.season_id, lt.slot_id, lt.team_id, manager.user_id, manager.display_name, manager.manager, ls.draft_slot, ls.is_cpu_controlled,
                   t.name, t.abbreviation, t.primary_color, t.secondary_color, t.logo_url, lt.own_look IS NOT NULL AS has_club_look,
                   {self._LEAGUE_TEAM_IS_READY} AS is_ready
              FROM internal.league_team lt
              JOIN internal.league_season s ON s.season_id = lt.season_id
              JOIN internal.league_slot ls ON ls.slot_id = lt.slot_id
              JOIN internal.user_teams t ON t.team_id = lt.team_id
              LEFT JOIN {self._LEAGUE_SLOT_SEASON_MANAGER} manager ON TRUE
             WHERE lt.season_id = %s::uuid
             ORDER BY ls.draft_slot ASC NULLS LAST, ls.joined_at ASC
            """,
            (season_id,),
        )
        return [self._stringify_uuid_fields(dict(row), ('season_id', 'slot_id', 'team_id')) for row in rows]

    def get_league_draft_picks(self, season_id: str, include_card_data: bool = False) -> list[dict]:
        """A season's picks in order, each with the roster position its card holds now. Without
        `include_card_data`, each pick carries only the card fields the draft board shows, not the
        full frozen card."""
        if not self.connection:
            return []
        card_columns = "p.card_data" if include_card_data else """
                   p.card_data->>'name' AS name, p.card_data->>'year' AS year, p.card_data->>'team' AS team,
                   (p.card_data->>'points')::float AS points, p.card_data->>'player_type' AS player_type,
                   p.card_data->'positions_and_defense' AS positions_and_defense, p.card_data->>'bref_id' AS bref_id"""
        rows = self.execute_query(
            f"""
            SELECT p.overall_pick, p.round, p.slot_id, p.release_card_id, p.source_card_id, p.is_auto, p.picked_at,
                   r.roster_position, r.card_source, {card_columns}
              FROM internal.league_draft_pick p
              -- WHERE THE CARD SITS ON ITS TEAM NOW (THE OWNER MAY HAVE MOVED IT SINCE THE PICK)
              LEFT JOIN internal.league_team lt ON lt.season_id = p.season_id AND lt.slot_id = p.slot_id
              LEFT JOIN internal.user_team_roster r ON r.team_id = lt.team_id AND r.card_id = p.release_card_id::text
             WHERE p.season_id = %s::uuid
             ORDER BY p.overall_pick ASC
            """,
            (season_id,),
        )
        return [self._stringify_uuid_fields(dict(row), ('slot_id', 'release_card_id')) for row in rows]

    def get_league_edition_summaries(self, edition_ids: list[str], user_id: str | None) -> list[dict]:
        """Lightweight rows for the editions `user_id` may build a league from (published, or
        their own drafts), or all of them with None, for a league that already uses them: name, release, card count, whether anyone may see its cards, and the
        showdown sets those use."""
        if not self.connection or not edition_ids:
            return []
        rows = self.execute_query(
            f"""
            SELECT e.id::text AS edition_id, e.name, r.name AS release_name, e.is_published,
                   {self._EDITION_IS_SHARED} AS is_shared,
                   COUNT(rc.id) AS card_count,
                   ARRAY_REMOVE(ARRAY_AGG(DISTINCT rc.card_snapshot->>'showdown_set'), NULL) AS showdown_sets
              FROM internal.release_editions e
              JOIN internal.releases r ON r.id = e.release_id
              LEFT JOIN internal.release_cards rc ON rc.edition_id = e.id AND rc.retired_at IS NULL
             WHERE e.id = ANY(%s::uuid[]) AND (%s OR {self._EDITION_IS_SHARED} OR r.created_by = %s)
             GROUP BY e.id, r.name, r.visibility
            """,
            (edition_ids, user_id is None, user_id),
        )
        return [dict(row) for row in rows]

    def get_profile_username(self, user_id: str) -> str | None:
        if not self.connection:
            return None
        rows = self.execute_query("SELECT username FROM public.profiles WHERE id::text = %s", (user_id,))
        return rows[0]['username'] if rows else None

    def get_user_by_username(self, username: str) -> dict | None:
        """Who goes by a username (user_id, username, avatar_url, primary_color), in any case: the exact one first."""
        if not self.connection:
            return None
        rows = self.execute_query(
            """
            SELECT p.id::text AS user_id, p.username, us.avatar_url, us.default_primary_color AS primary_color
              FROM public.profiles p LEFT JOIN internal.user_settings us ON us.user_id = p.id::text
             WHERE LOWER(p.username) = LOWER(%s)
             ORDER BY p.username = %s DESC LIMIT 1
            """,
            (username, username),
        )
        return dict(rows[0]) if rows else None

    def get_league_team_context(self, team_id: str) -> dict | None:
        """The league season a `user_teams` row belongs to (league_id, season status, slot), or
        None for an ordinary team."""
        if not self.connection:
            return None
        rows = self.execute_query(
            """
            SELECT s.league_id, s.season_id, s.season_number, s.status AS season_status, s.job_status, lt.slot_id,
                   lt.own_look IS NOT NULL AS has_club_look
              FROM internal.league_team lt
              JOIN internal.league_season s ON s.season_id = lt.season_id
             WHERE lt.team_id = %s::uuid
            """,
            (team_id,),
        )
        return self._stringify_uuid_fields(dict(rows[0]), ('league_id', 'season_id', 'slot_id')) if rows else None

    def get_team_roster_cards(self, team_id: str) -> list[tuple[str, str]]:
        """`(card_source, card_id)` for every slot on a team's roster. Empty for a team that isn't saved, like a real club's."""
        if not self.connection or not _is_uuid(team_id):
            return []
        rows = self.execute_query(
            "SELECT card_source, card_id FROM internal.user_team_roster WHERE team_id = %s::uuid", (team_id,)
        )
        return [(row['card_source'], row['card_id']) for row in rows]

    # What the draft logic reads off a pool card (`c`): the same fields the card search shows, so draft
    # decisions (bot value, points cap) match what drafters see.
    _LEAGUE_DRAFT_CARD_COLUMNS = """
        c.pool_card_id AS release_card_id, c.pool_source_id AS source_card_id, c.name,
        COALESCE(c.pool_points, 0)::float AS points, UPPER(c.player_type) AS player_type,
        c.positions_and_defense, COALESCE(c.is_small_sample_size, FALSE) AS is_small_sample_size, c.bref_id"""

    # The CPU drafter and the points cap plan from a pool of this many cards per position group and points
    # end, plus an even spread of what's between. A Bot set has 58k cards, and only the extremes and a
    # few mid-priced options ever get picked.
    _LEAGUE_POOL_TOP_CARDS = 40
    _LEAGUE_POOL_CHEAPEST_CARDS = 60
    _LEAGUE_POOL_SPREAD_CARDS = 60

    def _league_pool_source(self, part: 'CardPoolPart', card_ids: list[str] | None = None) -> tuple[sql.Composable, list]:
        """FROM subquery (aliased `c`) of every card `part` takes, before its player filters, each with
        its `pool_card_id` (the id a pick and a roster slot hold), `pool_source_id` (the archived card behind
        it) and `pool_points`. `card_ids` looks up just those cards instead, two-way sides included and
        whether or not they're in the pool, with that in `in_pool_source`."""
        match part.source:
            case 'RELEASE':
                where, values = ("rc.id::text = ANY(%s)", [card_ids]) if card_ids is not None else \
                                ("rc.edition_id = ANY(%s::uuid[]) AND rc.retired_at IS NULL", [part.edition_ids])
                return sql.SQL(f"""(
                    SELECT card.*, rc.id::text AS pool_card_id, COALESCE(rc.source_card_id, rc.id::text) AS pool_source_id, card.points AS pool_points,
                           (rc.edition_id = ANY(%s::uuid[]) AND rc.retired_at IS NULL) AS in_pool_source
                      FROM internal.release_cards rc
                     CROSS JOIN LATERAL jsonb_populate_record(NULL::card_bot, rc.card_snapshot || jsonb_build_object('id', rc.id::text)) AS card
                     WHERE {where}
                ) c"""), [part.edition_ids, *values]
            case 'BOT' | 'WOTC':
                is_bot = part.source == 'BOT'
                # A RELEASE CARD'S SOURCE ID HAS NO SET ON IT, SO NEITHER DOES A BOT CARD'S: THEY HAVE TO MATCH
                table, points, source_id = ("card_bot", "COALESCE(cards.side_points, cards.points)", "cards.id") if is_bot else ("card_wotc", "cards.points", "cards.card_id")
                if card_ids is not None:
                    where, values = "cards.card_id = ANY(%s)", [card_ids]
                else:
                    where = f"cards.showdown_set = ANY(%s){f' AND cards.{self.SINGLE_ROLE_CARDS_CLAUSE}' if is_bot else ''}"
                    values = [list(part.showdown_sets)]
                return sql.SQL(f"""(
                    SELECT cards.*, cards.card_id AS pool_card_id, {source_id}::text AS pool_source_id, {points} AS pool_points,
                           cards.showdown_set = ANY(%s) AS in_pool_source
                      FROM {table} cards WHERE {where}
                ) c"""), [list(part.showdown_sets), *values]
            case _:
                raise ValueError(f"Unknown league card pool source: {part.source}")

    def _league_pool_filters(self, part: 'CardPoolPart') -> tuple[sql.Composable, list]:
        """`part`'s player restrictions as one condition on `c`."""
        clauses, values = self._card_list_filter_clauses(part.source.lower(), dict(part.filters))
        return sql.SQL(" AND ").join([sql.SQL("TRUE"), *clauses]), values

    # Recent `count_league_card_pool` results: (database, pool) -> (rows, when)
    _league_pool_counts: dict[tuple[str, str], tuple[list[dict], datetime]] = {}
    _LEAGUE_POOL_COUNT_LIFETIME = timedelta(minutes=10)

    def _league_pool_claims(self, pool: 'LeagueCardPool') -> tuple[sql.Composable, list]:
        """Query for what there is to draft from `pool`: a `claim` for each card (the archived card behind it), or for each
        player when each can only go once, with the `kinds` of card it covers, like "HITTER:2B,SS". A player has one for each of his cards."""
        column = "COALESCE(c.bref_id, c.pool_card_id)" if pool.one_card_per_player else "c.pool_source_id"
        selects, values = [], []
        for part in pool.parts:
            source, source_values = self._league_pool_source(part)
            filters, filter_values = self._league_pool_filters(part)
            selects.append(sql.SQL("""
                SELECT DISTINCT {column}::text AS claim, UPPER(c.player_type) || ':' || COALESCE(ARRAY_TO_STRING(c.positions_list, ','), '') AS kind
                  FROM {source} WHERE {filters}
            """).format(column=sql.SQL(column), source=source, filters=filters))
            values += source_values + filter_values
        # ONE CLAIM FOR WHAT TWO SOURCES SHARE: A PLAYER, OR A RELEASE'S COPY OF A BOT CARD
        return sql.SQL("SELECT claim, ARRAY_AGG(DISTINCT kind ORDER BY kind) AS kinds FROM ({cards}) cards GROUP BY claim").format(
            cards=sql.SQL(" UNION ").join(selects)), values

    def fetch_league_card_pool_claims(self, pool: 'LeagueCardPool') -> list[dict]:
        """Each card (or player) in `pool` with what it can play: `{claim, kinds}`. Tens of thousands for a whole Bot set."""
        if not self.connection:
            return []
        claims, values = self._league_pool_claims(pool)
        return [dict(row) for row in self.execute_query(claims, tuple(values))]

    def count_league_card_pool(self, pool: 'LeagueCardPool', max_age: timedelta | None = None) -> list[dict]:
        """How many cards a league could draft from `pool`, or players when each can only go once, by what they
        play (`PoolSupply.from_rows`): `card_count` of them for each list of `kinds`. `max_age` takes a count
        made that recently (up to `_LEAGUE_POOL_COUNT_LIFETIME`), instead of always counting."""
        if not self.connection:
            return []
        key, now = (self.env_var_name, repr(pool)), datetime.now()
        counted = self._league_pool_counts.get(key)
        if max_age and counted and now - counted[1] < max_age:
            return counted[0]
        claims, values = self._league_pool_claims(pool)
        rows = [dict(row) for row in self.execute_query(
            sql.SQL("SELECT kinds, COUNT(*) AS card_count FROM ({claims}) claims GROUP BY kinds").format(claims=claims), tuple(values))]
        for old_key, (_, counted_at) in list(self._league_pool_counts.items()):
            if now - counted_at > self._LEAGUE_POOL_COUNT_LIFETIME:
                self._league_pool_counts.pop(old_key, None)
        self._league_pool_counts[key] = (rows, now)
        return rows

    def fetch_league_draft_card(self, card_id: str, pool: 'LeagueCardPool') -> dict | None:
        """One card's draft fields, only if it's in `pool`. None when it isn't, or no longer exists."""
        card = next(iter(self.fetch_league_cards(pool, [card_id])), None)
        return card if card and card['is_in_pool'] and not card['is_two_way_card'] else None

    def fetch_league_cards(self, pool: 'LeagueCardPool', card_ids: list[str]) -> list[dict]:
        """Draft fields for each of `card_ids` found in `pool`'s card sources, with its `card_source` and `is_in_pool` for
        whether the league's sets and restrictions allow it."""
        if not self.connection or not card_ids:
            return []
        return [card for part in pool.parts for card in self._fetch_league_cards(part, list(card_ids))]

    def _fetch_league_cards(self, part: 'CardPoolPart', card_ids: list[str]) -> list[dict]:
        source, source_values = self._league_pool_source(part, card_ids=card_ids)
        filters, filter_values = self._league_pool_filters(part)
        return [{**row, 'card_source': part.source} for row in self.execute_query(
            sql.SQL("""
                SELECT DISTINCT ON (c.pool_card_id) {columns}, c.year::text AS year, c.team, {is_two_way} AS is_two_way_card,
                       COALESCE(c.in_pool_source AND {filters}, FALSE) AS is_in_pool
                  FROM {source}
                 ORDER BY c.pool_card_id
            """).format(
                columns=sql.SQL(self._LEAGUE_DRAFT_CARD_COLUMNS), source=source, filters=filters,
                is_two_way=sql.SQL("FALSE" if part.source == 'WOTC' else "COALESCE(c.is_two_way_card, FALSE)"),
            ),
            tuple(filter_values + source_values),
        )]

    def fetch_league_card_pool(self, season_id: str | None, pool: 'LeagueCardPool') -> list[dict]:
        """`pool`'s cards not drafted yet this season (nor any card of a drafted player, when each can only
        go once), one row per source card (a card in several editions appears once, and a release's copy of a Bot card stands in
        for it). Draft fields and `card_source` only, no `card_data`. `season_id` None = the whole pool, before any season exists.

        A Bot or WOTC pool is thinned to the cards worth planning with (see `_LEAGUE_POOL_TOP_CARDS`);
        check a single card with `fetch_league_draft_card`."""
        if not self.connection:
            return []
        cards: dict[str, dict] = {}
        for part in sorted(pool.parts, key=lambda part: part.source != 'RELEASE'):
            for card in self._fetch_league_card_pool(season_id, part, pool.one_card_per_player):
                cards.setdefault(card['source_card_id'], card)
        return list(cards.values())

    def _fetch_league_card_pool(self, season_id: str | None, part: 'CardPoolPart', one_card_per_player: bool) -> list[dict]:
        source, source_values = self._league_pool_source(part)
        filters, filter_values = self._league_pool_filters(part)
        drafted = "SELECT {column} FROM internal.league_draft_pick p WHERE p.season_id = %s::uuid AND {column} IS NOT NULL"
        conditions = [
            f"c.pool_card_id NOT IN ({drafted.format(column='p.release_card_id::text')})",
            f"c.pool_source_id NOT IN ({drafted.format(column='p.source_card_id')})",
        ]
        if one_card_per_player:
            player_ids = drafted.format(column="p.card_data->>'bref_id'")
            conditions.append(f"(c.bref_id IS NULL OR c.bref_id NOT IN ({player_ids}))")
        rows = self.execute_query(
            sql.SQL("""
                WITH pool AS (
                    SELECT DISTINCT ON (c.pool_source_id) {columns}, c.positions_list
                      FROM {source}
                     WHERE {filters} AND {undrafted}
                     ORDER BY c.pool_source_id, c.pool_card_id
                ), ranked AS (
                    SELECT pool.*, ROW_NUMBER() OVER by_points AS points_rank,
                           COUNT(*) OVER (PARTITION BY player_type, positions_list) AS group_size
                      FROM pool WINDOW by_points AS (PARTITION BY player_type, positions_list ORDER BY points DESC, release_card_id)
                )
                SELECT release_card_id, source_card_id, name, points, player_type, positions_and_defense, is_small_sample_size, bref_id
                  FROM ranked
                 WHERE %s
                    OR points_rank <= %s
                    OR points_rank > group_size - %s
                    OR points_rank %% GREATEST(1, group_size / %s) = 0
            """).format(columns=sql.SQL(self._LEAGUE_DRAFT_CARD_COLUMNS), source=source, filters=filters,
                        undrafted=sql.SQL(" AND ".join(conditions))),
            tuple(source_values + filter_values + [season_id] * len(conditions)
                  + [part.source == 'RELEASE', self._LEAGUE_POOL_TOP_CARDS, self._LEAGUE_POOL_CHEAPEST_CARDS, self._LEAGUE_POOL_SPREAD_CARDS]),
        )
        return [{**row, 'card_source': part.source} for row in rows]

    def get_league_roster_slots(self, season_id: str) -> list[dict]:
        """Every league team's current roster slots this season (slot_id, card_id, roster_position),
        in draft order, with each drafted card's draft fields (points, player type, bref id). Read
        from user_team_roster rather than the picks so a slot the owner moved (e.g. SS to 2B) is
        counted where it is now."""
        if not self.connection:
            return []
        rows = self.execute_query(
            """
            SELECT lt.slot_id, r.card_id, r.card_id AS release_card_id, r.roster_position, p.release_card_id IS NOT NULL AS is_drafted,
                   COALESCE((rc.card_snapshot->>'points')::float, (p.card_data->>'points')::float, 0) AS points,
                   UPPER(COALESCE(rc.card_snapshot->>'player_type', p.card_data->>'player_type')) AS player_type,
                   COALESCE(rc.card_snapshot->>'bref_id', p.card_data->>'bref_id') AS bref_id
              FROM internal.league_team lt
              JOIN internal.user_team_roster r ON r.team_id = lt.team_id
              LEFT JOIN internal.league_draft_pick p ON p.season_id = lt.season_id AND p.release_card_id::text = r.card_id
              LEFT JOIN internal.release_cards rc ON rc.id = CASE WHEN r.card_source = 'RELEASE' THEN p.release_card_id::text::uuid END
             WHERE lt.season_id = %s::uuid
             ORDER BY lt.slot_id, p.overall_pick NULLS LAST, r.draft_order NULLS LAST, r.id
            """,
            (season_id,),
        )
        return [self._stringify_uuid_fields(dict(row), ('slot_id',)) for row in rows]

    # A pick's card id, source card id, frozen card and `is_auto`, by card source. Binds `is_auto`, then the card id.
    _LEAGUE_PICK_CARD_SELECT = {
        'RELEASE': f"""rc.id, rc.source_card_id, {_RELEASE_CARD_DATA_COLUMN}, %s
                          FROM {_RELEASE_CARD_DATA_FROM}
                         WHERE rc.id = %s::uuid AND {_RELEASE_CARD_DATA_COLUMN} IS NOT NULL""",
        'BOT': """d.id, regexp_replace(d.id, '-[^-]+$', ''), d.card_data, %s
                          FROM internal.dim_card d
                         WHERE d.id = %s AND d.card_data IS NOT NULL""",
        'WOTC': """w.card_id, w.card_id, w.card_data, %s
                          FROM card_wotc w
                         WHERE w.card_id = %s AND w.card_data IS NOT NULL LIMIT 1""",
    }

    def record_league_draft_pick(self, season_id: str, overall_pick: int, round: int, slot_id: str, team_id: str,
                                 release_card_id: str, card_source: str, roster_position: str, is_auto: bool,
                                 expected_positions: list[str] | None = None) -> bool:
        """Record one pick and add the card to the team's roster, atomically. The pick's
        `card_data` (and source card id) are copied from the card's `card_source` in the same statement,
        freezing the card as drafted.

        The caller validates the pick against the board as it read it; this re-checks under a
        lock on the season row that the board hasn't moved since (still drafting, exactly
        `overall_pick - 1` picks made, and - given `expected_positions` - the team's roster
        positions unchanged by a move) and lets the unique constraints reject a card that's
        already gone. Returns False when any check fails, so the caller can re-read and retry.
        """
        if not self.connection:
            raise RuntimeError("No database connection")
        try:
            with self._transaction() as cur:
                cur.execute(
                    """
                    SELECT s.status,
                           (SELECT COUNT(*) FROM internal.league_draft_pick p WHERE p.season_id = s.season_id) AS picks_made
                      FROM internal.league_season s
                     WHERE s.season_id = %s::uuid
                       FOR UPDATE
                    """,
                    (season_id,),
                )
                season = cur.fetchone()
                if season is None or season['status'] != 'drafting' or season['picks_made'] != overall_pick - 1:
                    raise _LeagueWriteRejected()
                if expected_positions is not None:
                    cur.execute("SELECT roster_position FROM internal.user_team_roster WHERE team_id = %s::uuid", (team_id,))
                    if sorted(row['roster_position'] for row in cur.fetchall()) != sorted(expected_positions):
                        raise _LeagueWriteRejected()
                cur.execute(
                    f"""
                    WITH pick AS (
                        INSERT INTO internal.league_draft_pick
                            (season_id, overall_pick, round, slot_id, release_card_id, source_card_id, card_data, is_auto)
                        SELECT %s::uuid, %s, %s, %s::uuid, {self._LEAGUE_PICK_CARD_SELECT[card_source]}
                        RETURNING release_card_id
                    ), slot AS (
                        INSERT INTO internal.user_team_roster
                            (team_id, card_id, card_source, roster_position, sort_order, draft_order, pick_source, updated_at)
                        SELECT %s::uuid, release_card_id::text, %s, %s, %s, %s, 'DRAFT', NOW() FROM pick
                        RETURNING team_id
                    )
                    UPDATE internal.user_teams t SET updated_at = NOW()
                      FROM slot WHERE t.team_id = slot.team_id
                    RETURNING t.team_id
                    """,
                    (season_id, overall_pick, round, slot_id, is_auto, release_card_id,
                     team_id, card_source, roster_position, overall_pick, overall_pick),
                )
                if cur.fetchone() is None:  # THE CARD (OR ITS CARD DATA) IS GONE
                    raise _LeagueWriteRejected()
        except (_LeagueWriteRejected, psycopg2.errors.UniqueViolation):
            return False
        return True

    def move_league_roster_slots(self, season_id: str, team_id: str, expected_positions: list[str],
                                 moves: list[tuple[str, str, str]]) -> bool:
        """Apply `moves` - `(card_id, from_position, to_position)` - to a league team's roster,
        atomically. The caller validated them against the roster as it read it
        (`expected_positions`); this re-checks under the same season-row lock a pick takes that
        the roster hasn't changed since, the season isn't over and no sim chunk is running.
        Returns False otherwise."""
        if not self.connection:
            raise RuntimeError("No database connection")
        try:
            with self._transaction() as cur:
                cur.execute(
                    "SELECT status, job_status FROM internal.league_season WHERE season_id = %s::uuid FOR UPDATE",
                    (season_id,),
                )
                season = cur.fetchone()
                if season is None or season['status'] == 'complete' or season['job_status'] == 'running':
                    raise _LeagueWriteRejected()
                cur.execute("SELECT roster_position FROM internal.user_team_roster WHERE team_id = %s::uuid", (team_id,))
                if sorted(row['roster_position'] for row in cur.fetchall()) != sorted(expected_positions):
                    raise _LeagueWriteRejected()
                for card_id, from_position, to_position in moves:
                    cur.execute(
                        """
                        UPDATE internal.user_team_roster SET roster_position = %s, updated_at = NOW()
                         WHERE team_id = %s::uuid AND card_id = %s AND roster_position = %s
                        """,
                        (to_position, team_id, card_id, from_position),
                    )
                    if cur.rowcount != 1:
                        raise _LeagueWriteRejected()
                cur.execute("UPDATE internal.user_teams SET updated_at = NOW() WHERE team_id = %s::uuid", (team_id,))
        except _LeagueWriteRejected:
            return False
        return True

    # ----------------------------------------------------------
    # MARK: - SIMULATED MLB GAMES
    # ----------------------------------------------------------

    # EVERYTHING A LIST ROW NEEDS. THE `result` BLOB IS DELIBERATELY EXCLUDED - IT IS ~200 KB AND
    # ONLY THE DETAIL VIEW READS IT.
    _SIM_GAME_LIST_COLUMNS = """
        g.sim_id, g.user_id, g.game_pk, g.season, g.showdown_set, g.game_date,
        g.away_abbr, g.home_abbr, g.away_score, g.home_score,
        g.is_takeover, g.takeover_inning, g.seed, g.created_at,
        p.username AS creator_username,
        us.avatar_url AS creator_avatar_url,
        us.default_primary_color AS creator_primary_color,
        us.default_secondary_color AS creator_secondary_color
    """

    # Pairs with `_SIM_GAME_LIST_COLUMNS` - every query selecting those columns must also carry
    # these joins so the creator's username/avatar resolve (both keyed by the auth user id as text).
    _SIM_GAME_LIST_JOINS = """
        LEFT JOIN public.profiles p ON p.id::text = g.user_id
        LEFT JOIN internal.user_settings us ON us.user_id = g.user_id
    """

    def build_sim_game_table(self) -> None:
        """Create the sim_game table - the permanent record of a simulated real MLB game.

        Unlike a season sim there is no job row: one game runs in milliseconds and is returned
        synchronously, so this is written on the request path rather than by a worker.
        """
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS internal;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.sim_game (
                    sim_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    user_id         TEXT,
                    game_pk         BIGINT NOT NULL,
                    season          INT,
                    showdown_set    TEXT,
                    game_date       DATE,
                    away_abbr       TEXT,
                    home_abbr       TEXT,
                    away_score      INT NOT NULL DEFAULT 0,
                    home_score      INT NOT NULL DEFAULT 0,
                    is_takeover     BOOLEAN NOT NULL DEFAULT FALSE,
                    takeover_inning INT,
                    seed            BIGINT,
                    result          JSONB,
                    created_at      TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sim_game_user ON internal.sim_game (user_id, created_at DESC);")
            # BACKS "OTHER PEOPLE'S SIMS OF THIS GAME", WHICH IS THE ONLY WAY TO DISCOVER ONE.
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sim_game_game_pk ON internal.sim_game (game_pk, created_at DESC);")

    def build_sim_faceoff_tables(self) -> None:
        """Create the Faceoff tables: one `sim_faceoff` per matchup and one `sim_faceoff_game` per
        game played, so a series needs no schema change.

        Team ids deliberately carry no foreign key. A replay is built entirely from the snapshot in
        `teams`, so it has to outlive the teams that played it.
        """
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS internal;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.sim_faceoff (
                    faceoff_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    user_id             TEXT NOT NULL,
                    challenger_team_id  UUID,
                    opponent_team_id    UUID,
                    best_of             INT NOT NULL DEFAULT 1,
                    challenger_wins     INT NOT NULL DEFAULT 0,
                    opponent_wins       INT NOT NULL DEFAULT 0,
                    winner_side         TEXT,
                    is_own_matchup      BOOLEAN NOT NULL DEFAULT FALSE,
                    seed                BIGINT,
                    teams               JSONB NOT NULL,
                    rules               JSONB NOT NULL,
                    created_at          TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
                );
            """)
            # THE RULES IT WAS PLAYED UNDER (`GameRules`), FOR A REMATCH. ADDED AFTER THE TABLE, BEFORE
            # FACEOFFS WERE RELEASED: A TEST ROW FROM BEFORE GETS `{}` (THE STANDARD RULES), THEN EVERY
            # INSERT MUST SAY.
            cur.execute("ALTER TABLE internal.sim_faceoff ADD COLUMN IF NOT EXISTS rules JSONB NOT NULL DEFAULT '{}'::jsonb;")
            cur.execute("ALTER TABLE internal.sim_faceoff ALTER COLUMN rules DROP DEFAULT;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.sim_faceoff_game (
                    faceoff_id        UUID NOT NULL REFERENCES internal.sim_faceoff(faceoff_id) ON DELETE CASCADE,
                    game_number       INT NOT NULL,
                    home_side         TEXT NOT NULL,
                    challenger_score  INT NOT NULL DEFAULT 0,
                    opponent_score    INT NOT NULL DEFAULT 0,
                    result            JSONB NOT NULL,
                    PRIMARY KEY (faceoff_id, game_number)
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sim_faceoff_user ON internal.sim_faceoff (user_id, created_at DESC);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sim_faceoff_challenger ON internal.sim_faceoff (challenger_team_id, created_at DESC);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sim_faceoff_opponent ON internal.sim_faceoff (opponent_team_id, created_at DESC);")

    # Readable by its creator, or by anyone while both teams are public. Joined live, like sim
    # history: making a team private hides its Faceoffs, and a deleted team (no row to join) leaves
    # them with the creator alone.
    _SIM_FACEOFF_VISIBLE = """
        (f.user_id = %(viewer)s OR (challenger.is_public IS TRUE AND opponent.is_public IS TRUE))
    """
    _SIM_FACEOFF_COLUMNS = """
               f.faceoff_id, f.user_id, f.challenger_team_id, f.opponent_team_id, f.best_of,
               f.challenger_wins, f.opponent_wins, f.winner_side, f.is_own_matchup, f.created_at, f.rules,
               f.teams #> '{challenger,identity}' AS challenger_identity,
               f.teams #> '{opponent,identity}' AS opponent_identity,
               (f.user_id = %(viewer)s) IS TRUE AS is_mine,
               (
                   SELECT json_agg(json_build_object(
                       'game_number', g.game_number, 'home_side', g.home_side,
                       'challenger_score', g.challenger_score, 'opponent_score', g.opponent_score
                   ) ORDER BY g.game_number)
                     FROM internal.sim_faceoff_game g
                    WHERE g.faceoff_id = f.faceoff_id
               ) AS game_scores
    """
    _SIM_FACEOFF_JOINS = """
          FROM internal.sim_faceoff f
          LEFT JOIN internal.user_teams challenger ON challenger.team_id = f.challenger_team_id
          LEFT JOIN internal.user_teams opponent ON opponent.team_id = f.opponent_team_id
    """

    def record_sim_faceoff(self, user_id: str, result: dict, is_own_matchup: bool) -> str | None:
        """Store a played Faceoff and its games together, returning its id.

        Args:
          result: A `FaceoffResult` dumped in JSON mode. Its games go to their own rows; everything
            else is projected into `sim_faceoff`, so listing Faceoffs never parses a game log.
        """
        if not self.connection:
            return None
        with self.transaction() as cur:
            return self.insert_sim_faceoff(cur, user_id=user_id, result=result, is_own_matchup=is_own_matchup)

    @classmethod
    def insert_sim_faceoff(cls, cur, user_id: str, result: dict, is_own_matchup: bool) -> str:
        """`record_sim_faceoff`'s inserts, on a cursor the caller's transaction owns (e.g. a live
        game's final out, when the game was a Faceoff)."""
        teams = {side: result[side] for side in ('challenger', 'opponent')}
        cur.execute(
            """
            INSERT INTO internal.sim_faceoff (
                user_id, challenger_team_id, opponent_team_id, best_of, challenger_wins,
                opponent_wins, winner_side, is_own_matchup, seed, teams, rules
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING faceoff_id
            """,
            (
                user_id, teams['challenger'].get('team_id'), teams['opponent'].get('team_id'),
                result.get('best_of'), result.get('challenger_wins'), result.get('opponent_wins'),
                result.get('winner_side'), is_own_matchup, result.get('seed'), extras.Json(teams),
                extras.Json(result['rules']),
            ),
        )
        faceoff_id = str(cur.fetchone()[0])
        games = result.get('games') or []
        scores = [cls._faceoff_game_scores(entry) for entry in games]
        execute_values(
            cur,
            """
            INSERT INTO internal.sim_faceoff_game (
                faceoff_id, game_number, home_side, challenger_score, opponent_score, result
            ) VALUES %s
            """,
            [
                (faceoff_id, entry['game_number'], entry['home_side'], challenger, opponent, extras.Json(entry['game']))
                for entry, (challenger, opponent) in zip(games, scores)
            ],
        )
        return faceoff_id

    @staticmethod
    def _faceoff_game_scores(entry: dict) -> tuple[int, int]:
        """(challenger, opponent) runs for one game, which home/away alone doesn't say."""
        game = entry.get('game') or {}
        home, away = game.get('home_score', 0), game.get('away_score', 0)
        return (away, home) if entry.get('home_side') == 'opponent' else (home, away)

    def fetch_sim_faceoff(self, faceoff_id: str, viewer: str | None = None) -> dict | None:
        """One Faceoff with its team snapshots and every game, or None if the viewer can't see it."""
        if not self.connection:
            return None
        rows = self.execute_query(
            f"""
            SELECT f.teams, f.seed, {self._SIM_FACEOFF_COLUMNS}
            {self._SIM_FACEOFF_JOINS}
             WHERE f.faceoff_id = %(faceoff_id)s::uuid AND {self._SIM_FACEOFF_VISIBLE}
            """,
            {'faceoff_id': faceoff_id, 'viewer': viewer},
        )
        if not rows:
            return None
        faceoff = self._stringify_sim_faceoff_ids(rows)[0]
        faceoff['games'] = self.execute_query(
            """
            SELECT game_number, home_side, challenger_score, opponent_score, result AS game
              FROM internal.sim_faceoff_game
             WHERE faceoff_id = %s::uuid
             ORDER BY game_number
            """,
            (faceoff_id,),
        )
        return faceoff

    def fetch_sim_faceoffs_for_user(self, user_id: str, limit: int = 20) -> list[dict]:
        """A user's own Faceoffs, newest first, including games between their own teams."""
        if not self.connection:
            return []
        rows = self.execute_query(
            f"""
            SELECT {self._SIM_FACEOFF_COLUMNS}
            {self._SIM_FACEOFF_JOINS}
             WHERE f.user_id = %(viewer)s
             ORDER BY f.created_at DESC
             LIMIT %(limit)s
            """,
            {'viewer': user_id, 'limit': limit},
        )
        return self._stringify_sim_faceoff_ids(rows)

    def fetch_sim_faceoffs_for_team(self, team_id: str, viewer: str | None = None, limit: int = 20) -> list[dict]:
        """Faceoffs a team played against other users' teams, newest first. Games between one
        user's own teams stay out of this: they're practice, and live in that user's history."""
        if not self.connection:
            return []
        rows = self.execute_query(
            f"""
            SELECT {self._SIM_FACEOFF_COLUMNS}
            {self._SIM_FACEOFF_JOINS}
             WHERE (f.challenger_team_id = %(team_id)s::uuid OR f.opponent_team_id = %(team_id)s::uuid)
               AND NOT f.is_own_matchup
               AND {self._SIM_FACEOFF_VISIBLE}
             ORDER BY f.created_at DESC
             LIMIT %(limit)s
            """,
            {'team_id': team_id, 'viewer': viewer, 'limit': limit},
        )
        return self._stringify_sim_faceoff_ids(rows)

    def count_recent_faceoff_games(self, user_id: str, hours: int = 1) -> int:
        """Games a user has played in the last `hours`, which is what a Faceoff rate limit counts:
        a best-of-7 costs up to seven."""
        if not self.connection:
            return 0
        rows = self.execute_query(
            """
            SELECT COUNT(*) AS count
              FROM internal.sim_faceoff_game g
              JOIN internal.sim_faceoff f ON f.faceoff_id = g.faceoff_id
             WHERE f.user_id = %s AND f.created_at > NOW() - make_interval(hours => %s)
            """,
            (user_id, hours),
        )
        return int(rows[0]['count']) if rows else 0

    @staticmethod
    def _stringify_sim_faceoff_ids(rows: list[dict]) -> list[dict]:
        """UUIDs and timestamps come back as objects `jsonify` won't take."""
        for row in rows:
            for key in ('faceoff_id', 'challenger_team_id', 'opponent_team_id', 'created_at'):
                if row.get(key) is not None:
                    row[key] = str(row[key])
        return rows

    # ------------------------------------------------------------------
    # LIVE GAMES (GAMES PEOPLE PLAY BY HAND - SEE `core/simulation/live_game.py`)
    # ------------------------------------------------------------------

    _LIVE_GAME_SIDES = ('away', 'home')

    def build_live_game_tables(self) -> None:
        """Create the live game tables: one `live_game` per game and one `live_game_action` per
        thing a player did. The game itself is never stored mid-play; it's rebuilt from `setup`,
        `seed` and the actions. `seq` on the game is the number of actions so far, and an action is
        only written while it still matches, which is what stops two clicks from both landing.

        Each seat (away, home) has a controller ('human' or 'sim'), the user playing it, and the
        team that was asked for (`*_team_ref`; null while an invitee is still to bring their own).
        `setup` holds each filled seat's club with every card frozen as it was when the seat was
        filled, so an edit to a team or a card can't change a game in progress. `context_kind` /
        `context_ref` say what the game is for ('open' when it's for nothing but itself), so a
        feature built on live games (a league fixture, a Faceoff) can find its games and record
        their results. Team ids carry no foreign key: a game outlives the teams that played it.
        """
        if not self.connection:
            return
        with self.connection.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS internal;")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.live_game (
                    live_game_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    invite_code      TEXT UNIQUE,
                    status           TEXT NOT NULL DEFAULT 'invited',
                    created_by       TEXT NOT NULL,
                    context_kind     TEXT NOT NULL DEFAULT 'open',
                    context_ref      TEXT,
                    away_controller  TEXT NOT NULL DEFAULT 'human',
                    home_controller  TEXT NOT NULL DEFAULT 'human',
                    away_user_id     TEXT,
                    home_user_id     TEXT,
                    away_team_ref    JSONB,
                    home_team_ref    JSONB,
                    settings         JSONB NOT NULL DEFAULT '{}'::jsonb,
                    setup            JSONB NOT NULL DEFAULT '{}'::jsonb,
                    seed             BIGINT,
                    seq              INT NOT NULL DEFAULT 0,
                    pending_side     TEXT,
                    winner_side      TEXT,
                    result           JSONB,
                    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    last_action_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS internal.live_game_action (
                    live_game_id  UUID NOT NULL REFERENCES internal.live_game(live_game_id) ON DELETE CASCADE,
                    seq           INT NOT NULL,
                    user_id       TEXT,
                    action        JSONB NOT NULL,
                    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (live_game_id, seq)
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_live_game_away_user ON internal.live_game (away_user_id, last_action_at DESC);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_live_game_home_user ON internal.live_game (home_user_id, last_action_at DESC);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_live_game_context ON internal.live_game (context_kind, context_ref);")

    _LIVE_GAME_COLUMNS = """
        live_game_id, invite_code, status, created_by, context_kind, context_ref,
        away_controller, home_controller, away_user_id, home_user_id, away_team_ref, home_team_ref,
        settings, seed, seq, pending_side, winner_side, created_at, last_action_at
    """

    def create_live_game(
        self, created_by: str, seats: dict, setup: dict, settings: dict, invite_code: str | None = None,
        context_kind: str = 'open', context_ref: str | None = None, seed: int | None = None, pending_side: str | None = None,
    ) -> str | None:
        """Store a new game. Started (`active`) when every seat is filled, else `invited` until
        whoever has the invite takes the open seat.

        Args:
          seats: Per side ('away', 'home'): `controller`, `user_id` and `team_ref`.
          setup: Per filled side: the frozen club (see `build_live_game_tables`).
        """
        if not self.connection:
            return None
        is_ready = all(side in setup for side in self._LIVE_GAME_SIDES)
        with self.transaction() as cur:
            cur.execute(
                """
                INSERT INTO internal.live_game (
                    invite_code, status, created_by, context_kind, context_ref,
                    away_controller, home_controller, away_user_id, home_user_id, away_team_ref, home_team_ref,
                    settings, setup, seed, pending_side
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING live_game_id
                """,
                (
                    invite_code, 'active' if is_ready and invite_code is None else 'invited', created_by, context_kind, context_ref,
                    seats['away']['controller'], seats['home']['controller'], seats['away'].get('user_id'), seats['home'].get('user_id'),
                    extras.Json(seats['away'].get('team_ref')), extras.Json(seats['home'].get('team_ref')),
                    extras.Json(settings), extras.Json(setup), seed, pending_side,
                ),
            )
            return str(cur.fetchone()[0])

    def fetch_live_game(self, live_game_id: str | None = None, invite_code: str | None = None, include_setup: bool = True) -> dict | None:
        """One live game, by id or by invite code, with each seated player's username
        (`away_username`, `home_username`)."""
        if not self.connection or not (live_game_id or invite_code):
            return None
        where = "live_game_id = %s::uuid" if live_game_id else "invite_code = %s"
        rows = self.execute_query(
            f"""
            SELECT {self._LIVE_GAME_COLUMNS}{', setup, result' if include_setup else ''},
                   (SELECT p.username FROM public.profiles p WHERE p.id::text = g.away_user_id::text) AS away_username,
                   (SELECT p.username FROM public.profiles p WHERE p.id::text = g.home_user_id::text) AS home_username
              FROM internal.live_game g WHERE {where}
            """,
            (live_game_id or invite_code,),
        )
        return self._stringify_live_game(rows[0]) if rows else None

    def accept_live_game(
        self, live_game_id: str, side: str, user_id: str, seed: int, pending_side: str | None,
        side_setup: dict | None = None, team_ref: dict | None = None,
    ) -> bool:
        """Take the open seat (with a club, when the invitee brings their own) and start the game.
        False if someone else got there first."""
        if not self.connection or side not in self._LIVE_GAME_SIDES:
            return False
        with self.transaction() as cur:
            cur.execute(
                f"""
                UPDATE internal.live_game
                   SET {side}_user_id = %s, seed = %s, status = 'active', pending_side = %s, last_action_at = NOW(),
                       {side}_team_ref = COALESCE(%s::jsonb, {side}_team_ref),
                       setup = CASE WHEN %s::jsonb IS NULL THEN setup ELSE setup || jsonb_build_object(%s, %s::jsonb) END
                 WHERE live_game_id = %s::uuid AND status = 'invited' AND {side}_user_id IS NULL AND {side}_controller = 'human'
                """,
                (
                    user_id, seed, pending_side, extras.Json(team_ref) if team_ref else None,
                    extras.Json(side_setup) if side_setup else None, side, extras.Json(side_setup) if side_setup else None,
                    live_game_id,
                ),
            )
            return cur.rowcount == 1

    def fetch_live_game_actions(self, live_game_id: str) -> list[dict]:
        if not self.connection:
            return []
        rows = self.execute_query(
            "SELECT action FROM internal.live_game_action WHERE live_game_id = %s::uuid ORDER BY seq",
            (live_game_id,),
        )
        return [row['action'] for row in rows]

    def append_live_game_action(
        self, live_game_id: str, expected_seq: int, user_id: str | None, action: dict, pending_side: str | None,
        final: dict | None = None, on_final=None,
    ) -> bool:
        """Record one action if the game is still at `expected_seq`. False when another action
        landed first.

        Args:
          final: Set when this action ends the game: `result` (the `GameResult`, JSON) and
            `winner_side`, stored on the game.
          on_final: Called with the open cursor once a final is stored, so whatever the game was
            for (its context) can record the result in the same transaction.
        """
        if not self.connection:
            return False
        with self.transaction() as cur:
            cur.execute(
                """
                UPDATE internal.live_game
                   SET seq = seq + 1, pending_side = %s, last_action_at = NOW(),
                       status = CASE WHEN %s THEN 'final' ELSE status END,
                       winner_side = %s, result = %s
                 WHERE live_game_id = %s::uuid AND seq = %s AND status = 'active'
                """,
                (
                    pending_side, final is not None, (final or {}).get('winner_side'),
                    extras.Json(final['result']) if final else None, live_game_id, expected_seq,
                ),
            )
            if cur.rowcount != 1:
                return False
            cur.execute(
                "INSERT INTO internal.live_game_action (live_game_id, seq, user_id, action) VALUES (%s::uuid, %s, %s, %s)",
                (live_game_id, expected_seq, user_id, extras.Json(action)),
            )
            if final is not None and on_final is not None:
                on_final(cur)
            return True

    def fetch_live_games_for_user(self, user_id: str, limit: int = 20, context_kind: str | None = None) -> list[dict]:
        """Every live game a user plays a seat in, most recently played first, optionally only
        those for one context (e.g. a league's games)."""
        if not self.connection:
            return []
        rows = self.execute_query(
            f"""
            SELECT {self._LIVE_GAME_COLUMNS},
                   setup #> '{{away,identity}}' AS away_identity,
                   setup #> '{{home,identity}}' AS home_identity
              FROM internal.live_game
             WHERE (away_user_id = %(user)s OR home_user_id = %(user)s OR (created_by = %(user)s AND status = 'invited'))
               AND status <> 'cancelled'
               AND (%(context_kind)s::text IS NULL OR context_kind = %(context_kind)s)
             ORDER BY last_action_at DESC
             LIMIT %(limit)s
            """,
            {'user': user_id, 'limit': limit, 'context_kind': context_kind},
        )
        return [self._stringify_live_game(row) for row in rows]

    def cancel_live_game(self, live_game_id: str, user_id: str) -> bool:
        """Withdraw an invite nobody has taken yet."""
        if not self.connection:
            return False
        with self.transaction() as cur:
            cur.execute(
                "UPDATE internal.live_game SET status = 'cancelled' WHERE live_game_id = %s::uuid AND created_by = %s AND status = 'invited'",
                (live_game_id, user_id),
            )
            return cur.rowcount == 1

    @staticmethod
    def _stringify_live_game(row: dict) -> dict:
        """UUIDs come back as objects `jsonify` won't take. Timestamps stay datetimes: the idle
        timer compares against `last_action_at`, and the API formats them on the way out."""
        if row.get('live_game_id') is not None:
            row['live_game_id'] = str(row['live_game_id'])
        return row

    def record_sim_game(self, user_id: str | None, result: dict) -> str | None:
        """Store one simulated game and return its id.

        Args:
          result: An `MLBGameSimResult` dumped in JSON mode. The scalar columns are projected out
            of it so listing a user's games never has to parse the blob.
        """
        if not self.connection:
            return None

        game = result.get('game') or {}
        setup = result.get('setup') or {}
        start_state = setup.get('start_state') or {}
        with self.connection.cursor() as cur:
            cur.execute(
                """
                INSERT INTO internal.sim_game (
                    user_id, game_pk, season, showdown_set, game_date,
                    away_abbr, home_abbr, away_score, home_score,
                    is_takeover, takeover_inning, seed, result
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING sim_id
                """,
                (
                    user_id, result.get('game_pk'), result.get('season'), result.get('showdown_set'),
                    game.get('date'),
                    game.get('away_team'), game.get('home_team'),
                    game.get('away_score', 0), game.get('home_score', 0),
                    bool(result.get('is_takeover')),
                    start_state.get('inning') if result.get('is_takeover') else None,
                    result.get('seed'),
                    extras.Json(result),
                ),
            )
            row = cur.fetchone()
        # THE RAW CURSOR RETURNS TUPLES - ONLY `execute_query` USES A DICT CURSOR.
        return str(row[0]) if row else None

    def fetch_sim_game(self, sim_id: str, user_id: str | None = None) -> dict | None:
        """One simulated game with its full result.

        Readable by anyone with the link. A simulated game carries no private roster - it is two
        real MLB clubs - so there is nothing here to gate, and a shareable URL is the point.
        `user_id` only marks the row as the viewer's own.
        """
        if not self.connection:
            return None
        rows = self.execute_query(
            f"""
            SELECT {self._SIM_GAME_LIST_COLUMNS}, g.result,
                   (g.user_id IS NOT DISTINCT FROM %s) AS is_own
              FROM internal.sim_game g
              {self._SIM_GAME_LIST_JOINS}
             WHERE g.sim_id = %s::uuid
            """,
            (user_id, sim_id),
        )
        return self._stringify_sim_game_ids(rows)[0] if rows else None

    def fetch_sim_games_for_game(self, game_pk: int, user_id: str | None = None, limit: int = 10) -> list[dict]:
        """Previous simulations of one real game, newest first."""
        if not self.connection:
            return []
        rows = self.execute_query(
            f"""
            SELECT {self._SIM_GAME_LIST_COLUMNS}, (g.user_id IS NOT DISTINCT FROM %s) AS is_own
              FROM internal.sim_game g
              {self._SIM_GAME_LIST_JOINS}
             WHERE g.game_pk = %s
             ORDER BY g.created_at DESC
             LIMIT %s
            """,
            (user_id, int(game_pk), limit),
        )
        return self._stringify_sim_game_ids(rows)

    def count_sim_games_for_game(self, game_pk: int) -> int:
        """How many simulations of one real game have been stored (uncapped, unlike the list)."""
        if not self.connection:
            return 0
        rows = self.execute_query(
            "SELECT COUNT(*) AS count FROM internal.sim_game WHERE game_pk = %s",
            (int(game_pk),),
        )
        return int(rows[0]['count']) if rows else 0

    @staticmethod
    def _stringify_sim_game_ids(rows: list[dict]) -> list[dict]:
        """UUIDs and dates come back as objects psycopg won't hand to `jsonify`."""
        for row in rows:
            if row.get('sim_id') is not None:
                row['sim_id'] = str(row['sim_id'])
            if row.get('game_date') is not None:
                row['game_date'] = str(row['game_date'])
            if row.get('created_at') is not None:
                row['created_at'] = str(row['created_at'])
        return rows
