import json
import shlex
from dataclasses import dataclass, field
from enum import Enum
from time import sleep
from typing import Optional

from ..database.postgres_db import PostgresDB
from ..card.showdown_player_card import PlayerType
from ..card.two_way_card_id import TwoWayCardId
from ..card.sets import Set
from ..version import __version__
from .player_stats import PlayerStats
from .two_way_seasons import TwoWaySeasons


class TwoWayBackfillAction(Enum):
    """What a two-way season needs before its archive rows can be paired into a two-way card."""

    ADD_PITCHER = "add_pitcher"  # HITTER ROW ONLY: SCRAPE + INSERT THE `-(pitcher)` ROW
    SPLIT = "split"              # PITCHER ROW ONLY (UNSUFFIXED ID): MOVE IT TO `-(pitcher)`, SCRAPE + WRITE A HITTER ROW
    FIX_STATS = "fix_stats"      # BOTH ROWS EXIST, BUT ONE HOLDS THE OTHER SIDE'S STATS: RESCRAPE THAT SIDE
    FLAG = "flag"                # BOTH ROWS EXIST: SET is_two_way ON BOTH
    DONE = "done"                # BOTH ROWS EXIST AND ARE FLAGGED
    SKIP = "skip"                # NOTHING TO PAIR (EX: NO ARCHIVE ROW, OR NO GAMES IN THE OTHER ROLE)

    @property
    def is_pending(self) -> bool:
        return self not in (TwoWayBackfillAction.DONE, TwoWayBackfillAction.SKIP)


@dataclass
class TwoWaySeasonPlan:
    """One `TwoWaySeasons` entry and what the backfill will do to it."""
    bref_id: str
    year: int
    name: Optional[str]
    action: TwoWayBackfillAction
    reason: str = ""
    # A ROW SCRAPED WITHOUT A TYPE OVERRIDE HOLDS WHICHEVER SIDE BREF GUESSED FROM GAMES PLAYED, NOT ITS OWN
    rescrape_hitter: bool = False   # THE HITTER ROW HOLDS PITCHING STATS
    rescrape_pitcher: bool = False  # THE PITCHER ROW (OR THE ROW A SPLIT MOVES THERE) HOLDS HITTING STATS

    @property
    def hitter_id(self) -> str:
        return f"{self.year}-{self.bref_id}"

    @property
    def pitcher_id(self) -> str:
        return f"{self.hitter_id}-(pitcher)"

    @property
    def label(self) -> str:
        return f"{self.name or self.bref_id} {self.year}"

    @property
    def scrape_count(self) -> int:
        return int(self.action in (TwoWayBackfillAction.ADD_PITCHER, TwoWayBackfillAction.SPLIT)) + int(self.rescrape_hitter) + int(self.rescrape_pitcher)

    @property
    def fix_label(self) -> str:
        fixes = [side for side, needed in (('hitter', self.rescrape_hitter), ('pitcher', self.rescrape_pitcher)) if needed]
        return f" (rescrape {' + '.join(fixes)})" if fixes else ""


@dataclass
class TwoWayBackfillResult:
    """Running tally for a backfill run."""
    plans: list[TwoWaySeasonPlan] = field(default_factory=list)
    pitcher_rows_added: int = 0
    seasons_split: int = 0
    hitter_rows_fixed: int = 0
    pitcher_rows_fixed: int = 0
    seasons_flagged: int = 0
    failed: int = 0
    requests: int = 0
    aborted_reason: Optional[str] = None
    failed_ids: list[str] = field(default_factory=list)

    @property
    def rebuild_plans(self) -> list[TwoWaySeasonPlan]:
        """Every season that now has both rows. Includes seasons that were already done, since some never got
        two-way cards (ex: the old pitcher-card skip for Mercer, Sudhoff, Dunn and Howell)."""
        return [plan for plan in self.plans if plan.action != TwoWayBackfillAction.SKIP and plan.hitter_id not in self.failed_ids]

    def count(self, action: TwoWayBackfillAction) -> int:
        return sum(1 for plan in self.plans if plan.action == action)


@dataclass
class TwoWayCardCopyPlan:
    """The dim_card rows a `--copy_cards` run copies from the source archive."""
    keys: list[tuple[str, str, str, str]] = field(default_factory=list)  # (id, player_id, showdown_set, version)
    season_cards: int = 0       # TwoWaySeasons cards (hitter, pitcher and two-way, every set)
    other_two_way_cards: int = 0  # TWO-WAY CARDS FOR SEASONS OUTSIDE TwoWaySeasons (2026+ MLB API, EX: OHTANI 2026)
    incomplete: list[str] = field(default_factory=list)  # PLAYER IDS THE SOURCE DOESN'T HAVE IN EVERY SET AT THIS VERSION
    skipped: list[str] = field(default_factory=list)     # OTHER TWO-WAY CARDS WHOSE STATS ROWS AREN'T IN THE TARGET


class TwoWaySeasonBackfill:
    """Gives every `TwoWaySeasons` entry its two archive rows: a hitter row (`{year}-{bref_id}`) and a pitcher row
    (`{year}-{bref_id}-(pitcher)`), both with `is_two_way` set. Card builds then pair them into a two-way card.

    A season archived before it was tagged has only one row, because the player list keeps a player as a hitter
    or a pitcher, not both. And a row scraped without a type override holds whichever side Baseball Reference
    guessed from games played: a hitter row holds pitching stats when the player pitched more games than he
    fielded (ex: Win Mercer), and a pitcher row holds hitting stats the other way around (ex: Leon Day 1943).
    Those sides are rescraped with the override.

      - Hitter row only: the pitching side is scraped from Baseball Reference and inserted.
      - Pitcher row only (ex: Bullet Rogan 1924): that row holds the unsuffixed id the hitter row needs. Its stats
        are kept and moved to the `-(pitcher)` id, and the hitting side is scraped into the unsuffixed id.
        Its old single-role cards share that id, so the next card build overwrites them with the hitter cards.

    Each season is written in one statement only after its scrape succeeds, so a stopped run leaves no half-built
    seasons. Rerun the same command to pick up where it left off.

    Notes:
      - 2026+ seasons come from the MLB API and aren't in `TwoWaySeasons`.
      - Rows aren't removed for seasons that are no longer tagged.
    """

    MAX_RATE_LIMIT_RETRIES = 3
    RATE_LIMIT_BACKOFF_SECONDS = 90.0
    MAX_CONSECUTIVE_FAILURES = 5

    # COLUMNS A NEW SIDE COPIES FROM THE SEASON'S EXISTING ROW (SAME PLAYER, SAME SEASON)
    SHARED_COLUMNS = [
        'year', 'bref_id', 'historical_date', 'name', 'mlb_id',
        'lg_id', 'team_id', 'team_id_list', 'team_games_played_dict', 'team_override',
    ]

    def __init__(self, db: PostgresDB, delay: float = 10.0, source_db: Optional[PostgresDB] = None) -> None:
        """
        Args:
            db: The archive to backfill.
            delay: Seconds to sleep after each Baseball Reference scrape.
            source_db: Another archive that already finished this backfill (ex: dev for a prod run). Each side's
                stats are copied from its row there instead of scraped from Baseball Reference.
        """
        self.db = db
        self.delay = 0.0 if source_db else delay
        self.source_db = source_db
        self._source_rows: dict[str, dict] = {}

# ------------------------------------------------------------------------
# PLAN
# ------------------------------------------------------------------------

    def plan(self, player_ids: list[str] = None) -> list[TwoWaySeasonPlan]:
        """What each tagged season needs, read from the archive."""
        seasons = [(bref_id, year) for bref_id, year in TwoWaySeasons.all() if not player_ids or bref_id in player_ids]
        ids = [f"{year}-{bref_id}" for bref_id, year in seasons]
        rows = self.db.execute_query(
            query="""
                SELECT id, name, player_type, is_two_way, stats->'positions' AS positions, stats->>'type' AS stats_type
                FROM player_season_stats
                WHERE historical_date IS NULL AND (id = ANY(%s) OR id = ANY(%s))
            """,
            filter_values=(ids, [f"{row_id}-(pitcher)" for row_id in ids]),
        )
        rows_by_id = {row['id']: row for row in rows}
        plans = [self._plan_season(bref_id, year, rows_by_id) for bref_id, year in seasons]
        return sorted(plans, key=lambda plan: (plan.year, plan.bref_id))

    @staticmethod
    def _plan_season(bref_id: str, year: int, rows_by_id: dict[str, dict]) -> TwoWaySeasonPlan:
        plan = TwoWaySeasonPlan(bref_id=bref_id, year=year, name=None, action=TwoWayBackfillAction.SKIP)
        base_row, pitcher_row = rows_by_id.get(plan.hitter_id), rows_by_id.get(plan.pitcher_id)
        plan.name = (base_row or pitcher_row or {}).get('name')

        if base_row is None:
            plan.reason = "no archive row"
            return plan

        positions: dict = base_row.get('positions') or {}
        pitching_games = (positions.get('P') or {}).get('g') or 0
        fielding_games = sum((data or {}).get('g') or 0 for position, data in positions.items() if position not in ('P', 'OF'))
        is_hitter_row = base_row['player_type'] == PlayerType.HITTER.name
        holds = lambda row, player_type: str((row or {}).get('stats_type') or '').upper() == player_type.name
        plan.rescrape_hitter = is_hitter_row and not holds(base_row, PlayerType.HITTER)
        pitching_row = pitcher_row if pitcher_row is not None else (None if is_hitter_row else base_row)
        plan.rescrape_pitcher = pitching_row is not None and not holds(pitching_row, PlayerType.PITCHER)

        if pitcher_row is not None:
            if not is_hitter_row:
                plan.reason = "unsuffixed row is a pitcher's, but a (pitcher) row exists too"
            elif plan.rescrape_hitter or plan.rescrape_pitcher:
                plan.action = TwoWayBackfillAction.FIX_STATS
            elif base_row['is_two_way'] and pitcher_row['is_two_way']:
                plan.action = TwoWayBackfillAction.DONE
            else:
                plan.action = TwoWayBackfillAction.FLAG
            return plan

        if is_hitter_row:
            plan.action, plan.reason = (TwoWayBackfillAction.ADD_PITCHER, "") if pitching_games > 0 else (TwoWayBackfillAction.SKIP, "no pitching games")
            plan.rescrape_hitter = plan.rescrape_hitter and plan.action == TwoWayBackfillAction.ADD_PITCHER
        else:
            plan.action, plan.reason = (TwoWayBackfillAction.SPLIT, "") if fielding_games > 0 else (TwoWayBackfillAction.SKIP, "no games in the field")
            plan.rescrape_pitcher = plan.rescrape_pitcher and plan.action == TwoWayBackfillAction.SPLIT
        return plan

# ------------------------------------------------------------------------
# RUN
# ------------------------------------------------------------------------

    def run(self, player_ids: list[str] = None, limit: Optional[int] = None, dry_run: bool = False) -> TwoWayBackfillResult:
        """Backfill every tagged season that still needs it.

        Args:
            player_ids: Restrict to these bref ids.
            limit: Max seasons to write (scraped or flagged).
            dry_run: Plan only, without scraping or writing.
        """
        result = TwoWayBackfillResult(plans=self.plan(player_ids))
        todo = [plan for plan in result.plans if plan.action.is_pending]
        if limit:
            todo = todo[:limit]
            result.plans = [plan for plan in result.plans if not plan.action.is_pending or plan in todo]
        if dry_run or not todo:
            return result
        if self.source_db:
            self._source_rows = self._fetch_source_rows(todo)

        scrapes_left = sum(plan.scrape_count for plan in todo)
        consecutive_failures = 0
        for index, plan in enumerate(todo, start=1):
            print(f"  {index}/{len(todo)}: {plan.label:<30} {(plan.action.value + plan.fix_label):<36} ({self._remaining_label(scrapes_left)})")
            scrapes_left -= plan.scrape_count
            try:
                # SCRAPE EVERYTHING FIRST SO A FAILED SCRAPE WRITES NOTHING
                needs_hitter = plan.rescrape_hitter or plan.action == TwoWayBackfillAction.SPLIT
                needs_pitcher = plan.rescrape_pitcher or plan.action == TwoWayBackfillAction.ADD_PITCHER
                hitter_stats = self._scrape_side(plan, PlayerType.HITTER, result) if needs_hitter else None
                pitcher_stats = self._scrape_side(plan, PlayerType.PITCHER, result) if needs_pitcher else None
                match plan.action:
                    case TwoWayBackfillAction.FLAG | TwoWayBackfillAction.FIX_STATS:
                        self._flag(plan, hitter_stats, pitcher_stats)
                        result.seasons_flagged += 1
                    case TwoWayBackfillAction.ADD_PITCHER:
                        self._add_pitcher(plan, pitcher_stats, hitter_stats)
                        result.pitcher_rows_added += 1
                    case TwoWayBackfillAction.SPLIT:
                        self._split(plan, hitter_stats)
                        if pitcher_stats:
                            # A SEPARATE STATEMENT: IF IT FAILS, A RERUN PLANS THIS SEASON AS fix_stats
                            self._flag(plan, pitcher_stats=pitcher_stats)
                        result.seasons_split += 1
                result.hitter_rows_fixed += int(plan.rescrape_hitter)
                result.pitcher_rows_fixed += int(plan.rescrape_pitcher)
            except Exception as error:
                print(f"    ✗ {type(error).__name__}: {error}")
                result.failed += 1
                result.failed_ids.append(plan.hitter_id)
                consecutive_failures = consecutive_failures + 1 if isinstance(error, TimeoutError) else 0
                if consecutive_failures >= self.MAX_CONSECUTIVE_FAILURES:
                    result.aborted_reason = f"{consecutive_failures} consecutive rate-limit/gateway failures. Rerun later; finished seasons are saved."
                    break
                continue
            consecutive_failures = 0

        return result

    def _fetch_source_rows(self, plans: list[TwoWaySeasonPlan]) -> dict[str, dict]:
        """Both sides' rows in `source_db` for these seasons, by id, in one query."""
        ids = [row_id for plan in plans for row_id in (plan.hitter_id, plan.pitcher_id)]
        rows = self.source_db.execute_query(
            query="""
                SELECT id, is_two_way, stats
                FROM player_season_stats
                WHERE historical_date IS NULL AND id = ANY(%s)
            """,
            filter_values=(ids,),
        )
        return {row['id']: row for row in rows}

    def _scrape_side(self, plan: TwoWaySeasonPlan, player_type: PlayerType, result: TwoWayBackfillResult) -> dict:
        """Full stats for one side of the season, checked to be that side. From `source_db` when set, otherwise
        scraped from Baseball Reference."""
        if self.source_db:
            return self._source_side(plan, player_type)
        side = PlayerStats(year=plan.year, type=player_type, data={'bref_id': plan.bref_id, 'name': plan.name})
        for attempt in range(self.MAX_RATE_LIMIT_RETRIES + 1):
            try:
                result.requests += 1
                side.scrape_stats_data()
                sleep(self.delay)
                break
            except TimeoutError as error:
                if attempt >= self.MAX_RATE_LIMIT_RETRIES or '429' not in str(error):
                    raise
                wait = self.RATE_LIMIT_BACKOFF_SECONDS * (attempt + 1)
                print(f"    rate limited, waiting {wait:.0f}s (retry {attempt + 1}/{self.MAX_RATE_LIMIT_RETRIES})")
                sleep(wait)

        return self._checked_stats(side.stats, player_type)

    def _source_side(self, plan: TwoWaySeasonPlan, player_type: PlayerType) -> dict:
        """One side's stats copied from its finished, two-way-flagged row in `source_db`."""
        row_id = plan.pitcher_id if player_type == PlayerType.PITCHER else plan.hitter_id
        row = self._source_rows.get(row_id)
        if row is None or not row['is_two_way']:
            raise LookupError(f"{row_id} isn't backfilled in the source archive")
        stats = row['stats']
        return self._checked_stats(json.loads(stats) if isinstance(stats, str) else stats, player_type)

# ------------------------------------------------------------------------
# COPY CARDS
# ------------------------------------------------------------------------

    CARD_COPY_BATCH_SIZE = 250

    def card_copy_plan(self, plans: list[TwoWaySeasonPlan]) -> TwoWayCardCopyPlan:
        """Which of `source_db`'s current-version dim_card rows a card copy writes (read-only).

        Copied: every set's hitter, pitcher and two-way card for these seasons, plus the source's two-way cards
        for seasons outside TwoWaySeasons (2026+ comes from the MLB API, ex: Ohtani 2026) when the target has
        both of their stats rows. Copying instead of rebuilding is the same card: the source built it with this
        code from the same stats (the backfill copied them), and both upsert the same dim_card id.
        """
        two_way_suffix, pitcher_suffix = f"-{TwoWayCardId.TWO_WAY_SUFFIX}", f"-{TwoWayCardId.PITCHER_SUFFIX}"
        season_ids = [row_id for plan in plans for row_id in (plan.hitter_id, plan.pitcher_id, plan.hitter_id + two_way_suffix)]
        # EVERY TAGGED SEASON, NOT ONLY `plans`: A SEASON LEFT OUT (FAILED OR SKIPPED) ISN'T PICKED UP AS AN "OTHER" CARD
        tagged_two_way_ids = [f"{year}-{bref_id}{two_way_suffix}" for bref_id, year in TwoWaySeasons.all()]
        rows = self.source_db.execute_query(
            query="""
                SELECT id, player_id, showdown_set, version
                FROM internal.dim_card
                WHERE version = %(version)s
                    AND (player_id = ANY(%(season_ids)s)
                        OR (right(player_id, length(%(suffix)s)) = %(suffix)s AND NOT player_id = ANY(%(tagged)s)))
            """,
            filter_values={'version': __version__, 'season_ids': season_ids, 'suffix': two_way_suffix, 'tagged': tagged_two_way_ids},
        )
        copy_plan = TwoWayCardCopyPlan()
        season_id_set = set(season_ids)
        season_rows = [row for row in rows if row['player_id'] in season_id_set]
        other_rows = [row for row in rows if row['player_id'] not in season_id_set]

        # OTHER TWO-WAY CARDS NEED BOTH STATS ROWS IN THE TARGET, OR card_bot CAN'T JOIN THEM
        other_stats_ids = {row['player_id'][:-len(two_way_suffix)] for row in other_rows}
        stats_ids_wanted = list(other_stats_ids | {stats_id + pitcher_suffix for stats_id in other_stats_ids})
        target_stats_ids = {row['id'] for row in self.db.execute_query(
            query="SELECT id FROM player_season_stats WHERE historical_date IS NULL AND id = ANY(%s)",
            filter_values=(stats_ids_wanted,),
        )} if stats_ids_wanted else set()
        for stats_id in sorted(other_stats_ids):
            if stats_id not in target_stats_ids or stats_id + pitcher_suffix not in target_stats_ids:
                copy_plan.skipped.append(f"{stats_id}{two_way_suffix} (stats rows missing in the target)")
        other_rows = [row for row in other_rows if row['player_id'][:-len(two_way_suffix)] in target_stats_ids
                      and row['player_id'][:-len(two_way_suffix)] + pitcher_suffix in target_stats_ids]

        set_count = len(Set)
        sets_by_id: dict[str, int] = {}
        for row in season_rows:
            sets_by_id[row['player_id']] = sets_by_id.get(row['player_id'], 0) + 1
        copy_plan.incomplete = sorted(row_id for row_id in season_id_set if sets_by_id.get(row_id, 0) < set_count)
        copy_plan.season_cards, copy_plan.other_two_way_cards = len(season_rows), len(other_rows)
        copy_plan.keys = [(row['id'], row['player_id'], row['showdown_set'], row['version']) for row in season_rows + other_rows]
        return copy_plan

    def copy_cards(self, copy_plan: TwoWayCardCopyPlan) -> int:
        """Copy the planned dim_card rows from `source_db` into the target in batches, then remove the target's
        card_bot rows those cards supersede (other versions), as a targeted card rebuild does. Returns rows copied."""
        copied = 0
        for start in range(0, len(copy_plan.keys), self.CARD_COPY_BATCH_SIZE):
            batch_ids = [key[0] for key in copy_plan.keys[start:start + self.CARD_COPY_BATCH_SIZE]]
            rows = self.source_db.execute_query(
                query="SELECT id, player_id, showdown_set, version, card_data FROM internal.dim_card WHERE id = ANY(%s) AND version = %s",
                filter_values=(batch_ids, __version__),
            )
            # execute_query RETURNS [] ON AN ERROR, SO A SHORT BATCH STOPS THE COPY INSTEAD OF SKIPPING CARDS
            if len(rows) != len(batch_ids):
                raise RuntimeError(f"expected {len(batch_ids)} cards from the source, got {len(rows)} (batch starting {batch_ids[0]})")
            self.db.upsert_dim_card_rows([(row['id'], row['player_id'], row['showdown_set'], row['version'], row['card_data']) for row in rows], batch_size=self.CARD_COPY_BATCH_SIZE)
            copied += len(rows)
        self.db.delete_superseded_card_bot_rows([(player_id, showdown_set, version) for _, player_id, showdown_set, version in copy_plan.keys])
        return copied

    @staticmethod
    def _checked_stats(stats: Optional[dict], player_type: PlayerType) -> dict:
        """The stats, after checking they're for `player_type` (a side without an override can hold the other side's)."""
        stats = stats or {}
        stats_type = str(stats.get('type') or '').upper()
        if stats_type != player_type.name:
            raise ValueError(f"expected {player_type.value} stats, got '{stats.get('type')}'")
        return stats

# ------------------------------------------------------------------------
# DB
# ------------------------------------------------------------------------

    @classmethod
    def _side_columns(cls, player_type: PlayerType, stats: dict) -> dict:
        """Filter columns for a freshly scraped side, matching what the player list stores for that type."""
        positions: dict = stats.get('positions') or {}
        is_pitcher = player_type == PlayerType.PITCHER
        fielding_positions = sorted(
            [position for position, data in positions.items() if position not in ('P', 'OF') and ((data or {}).get('g') or 0) > 0],
            key=lambda position: -((positions[position] or {}).get('g') or 0),
        )
        return {
            'player_type': player_type.name,
            'player_type_override': '(pitcher)' if is_pitcher else None,
            'primary_positions': ['P'] if is_pitcher else fielding_positions,
            'secondary_positions': [],
            'g': cls._number(stats.get('G'), int),
            'gs': cls._number(stats.get('GS'), int) if is_pitcher else 0,
            'pa': None if is_pitcher else cls._number(stats.get('PA'), int),
            'ip': cls._number(stats.get('IP'), float) if is_pitcher else None,
            'war': cls._number(stats.get('bWAR'), float),
            'stats': json.dumps(stats),
        }

    # FLAGS THE HITTER ROW, AND REPLACES ITS STATS WHEN A RESCRAPE WAS NEEDED
    HITTER_ROW_UPDATE = """
        UPDATE player_season_stats
        SET is_two_way = TRUE, modified_date = NOW(),
            stats = COALESCE(%(hitter_stats)s::jsonb, stats),
            stats_modified_date = CASE WHEN %(hitter_stats)s IS NULL THEN stats_modified_date ELSE NOW() END
        WHERE id = %(hitter_id)s AND historical_date IS NULL
    """

    def _flag(self, plan: TwoWaySeasonPlan, hitter_stats: Optional[dict] = None, pitcher_stats: Optional[dict] = None) -> None:
        """Flag both rows, rewriting either row's stats if they were rescraped."""
        with self.db.connection.cursor() as cursor:
            cursor.execute(f"""
                WITH hitter AS ({self.HITTER_ROW_UPDATE} RETURNING 1)
                UPDATE player_season_stats
                SET is_two_way = TRUE, modified_date = NOW(),
                    stats = COALESCE(%(pitcher_stats)s::jsonb, stats),
                    stats_modified_date = CASE WHEN %(pitcher_stats)s IS NULL THEN stats_modified_date ELSE NOW() END
                WHERE id = %(pitcher_id)s AND historical_date IS NULL
            """, {**self._hitter_params(plan, hitter_stats), 'pitcher_stats': json.dumps(pitcher_stats) if pitcher_stats else None})

    def _add_pitcher(self, plan: TwoWaySeasonPlan, stats: dict, hitter_stats: Optional[dict] = None) -> None:
        """Insert the pitcher row (copying the hitter row's season fields) and flag the hitter row, in one statement."""
        new_columns = self._side_columns(PlayerType.PITCHER, stats)
        shared = ', '.join(self.SHARED_COLUMNS)
        new_names = ', '.join(new_columns)
        new_values = ', '.join(f'%({name})s' for name in new_columns)
        with self.db.connection.cursor() as cursor:
            cursor.execute(f"""
                WITH inserted AS (
                    INSERT INTO player_season_stats (id, {shared}, {new_names}, is_two_way, created_date, modified_date, stats_modified_date)
                    SELECT %(pitcher_id)s, {shared}, {new_values}, TRUE, NOW(), NOW(), NOW()
                    FROM player_season_stats
                    WHERE id = %(hitter_id)s AND historical_date IS NULL
                    RETURNING 1
                )
                {self.HITTER_ROW_UPDATE} AND EXISTS (SELECT 1 FROM inserted)
            """, {**new_columns, **self._hitter_params(plan, hitter_stats)})
            if cursor.rowcount != 1:
                raise RuntimeError(f"{plan.pitcher_id} was not inserted")

    def _split(self, plan: TwoWaySeasonPlan, hitter_stats: dict) -> None:
        """Copy the pitcher row to the `-(pitcher)` id, then turn the unsuffixed row into the hitter row, in one statement."""
        new_columns = self._side_columns(PlayerType.HITTER, hitter_stats)
        shared = ', '.join(self.SHARED_COLUMNS)
        moved = ', '.join(['player_type', 'primary_positions', 'secondary_positions', 'g', 'gs', 'pa', 'ip', 'war', 'stats', 'created_date', 'stats_modified_date'])
        assignments = ', '.join(f'{name} = %({name})s' for name in new_columns)
        with self.db.connection.cursor() as cursor:
            cursor.execute(f"""
                WITH moved AS (
                    INSERT INTO player_season_stats (id, {shared}, {moved}, player_type_override, is_two_way, modified_date)
                    SELECT %(pitcher_id)s, {shared}, {moved}, '(pitcher)', TRUE, NOW()
                    FROM player_season_stats
                    WHERE id = %(hitter_id)s AND historical_date IS NULL AND player_type = 'PITCHER'
                    RETURNING 1
                )
                UPDATE player_season_stats
                SET {assignments}, is_two_way = TRUE, modified_date = NOW(), stats_modified_date = NOW()
                WHERE id = %(hitter_id)s AND historical_date IS NULL AND EXISTS (SELECT 1 FROM moved)
            """, {**new_columns, 'hitter_id': plan.hitter_id, 'pitcher_id': plan.pitcher_id})
            if cursor.rowcount != 1:
                raise RuntimeError(f"{plan.hitter_id} was not split")

# ------------------------------------------------------------------------
# HELPERS
# ------------------------------------------------------------------------

    @staticmethod
    def _hitter_params(plan: TwoWaySeasonPlan, hitter_stats: Optional[dict]) -> dict:
        return {
            'hitter_id': plan.hitter_id,
            'pitcher_id': plan.pitcher_id,
            'hitter_stats': json.dumps(hitter_stats) if hitter_stats else None,
        }

    @staticmethod
    def _number(value, cast: type):
        """BREF stats are sometimes strings (ex: bWAR '2.6'); blanks become None."""
        try:
            return cast(float(value)) if value not in (None, '') else None
        except (TypeError, ValueError):
            return None

    def _remaining_label(self, scrapes_left: int) -> str:
        minutes = round(scrapes_left * (self.delay + 3.0) / 60.0, 1)
        return f"~{minutes} MINS LEFT" if minutes < 120 else f"~{round(minutes / 60.0, 1)} HOURS LEFT"

    @staticmethod
    def card_rebuild_command(plans: list[TwoWaySeasonPlan], env: str) -> Optional[str]:
        """The `database run` command that rebuilds cards for the given seasons' players."""
        if not plans:
            return None
        years = '+'.join(str(year) for year in sorted({plan.year for plan in plans}))
        ids = ','.join(sorted({plan.bref_id for plan in plans}))
        return f"showdown_bot database run -e {env} -y {shlex.quote(years)} -pil {shlex.quote(ids)} -cards -pg -exp"
