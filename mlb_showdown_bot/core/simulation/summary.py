from datetime import datetime
from typing import Optional

from pydantic import BaseModel

from ..card.team_builder.team import CardSource
from ..shared.player_position import PlayerSubType, PlayerType
from .awards import AwardsBuilder, SeasonAwards
from .club_roster import MostUsedRosterBuilder, SimClubRoster
from .models import (
    DeadlineTrade, ManagerPreference, OffseasonMove, OutlierEntry, SeasonSimulationResult, SimGameStarter,
    SimTeamIdentity, StandingsResult, TeamRecord, TransactionType,
)
from .reporting import HITTER_CATEGORIES, PITCHER_CATEGORIES
from .stats import SimStatLine, StatCategory, Stats, builder_sim_id, real_card_id

# LEADERBOARD DEPTH. SMALL ON PURPOSE - THE FULL 1100-PLAYER `player_stats` LIST IS ~390 KB AND
# THE RESULT SCREEN ONLY EVER SHOWS A TOP TEN.
_LEADERBOARD_LIMIT = 10

# TOP-N EACH DIRECTION FOR THE OUTLIERS SECTION - MATCHES `SeasonReport.print_outliers`'S DEFAULT.
_OUTLIERS_LIMIT = 10

# The per-team stats tables list anyone past `result.stats_min_pa` / `stats_min_ip[_rp]` (~250 /
# ~60 / ~30 over a full season) - a loose "played enough to show" floor. The League Leaders boards
# hold themselves to a stiffer "qualified to rank" bar instead: the hitter board uses the real
# batting-title cut (3.1 PA per team game, ~502 over 162), and the pitching boards make a similar
# jump off `stats_min_ip[_rp]` - ~120 IP for a starter (2x), ~45 for a reliever (1.5x - sim
# relievers throw well short of a real bullpen's workload) over a full year. Scaling off the
# per-team floors keeps all of them in step for shortened / resumed schedules.
_FULL_SEASON_MIN_PA = 250
_FULL_SEASON_QUALIFIED_PA = 502
_FULL_SEASON_MIN_IP, _FULL_SEASON_QUALIFIED_IP = 60, 120
_FULL_SEASON_MIN_IP_RP, _FULL_SEASON_QUALIFIED_IP_RP = 30, 45

# (STAT, IS_DESC) PER LEADERBOARD - KEYS PlayerSubType.value IN THE BUILT `top_players` DICT.
_LEADERBOARD_STATS: dict[PlayerSubType, tuple[str, bool]] = {
    PlayerSubType.POSITION_PLAYER: ('ops', True),
    PlayerSubType.STARTING_PITCHER: ('era', False),
    PlayerSubType.RELIEF_PITCHER: ('era', False),
}

# THE LEAGUE LEADERS TAB'S STAT TILES (`leaderBoards.ts`), AND WHETHER EACH NEEDS ENOUGH PLAYING TIME TO COUNT. ONLY
# USED FOR A TEAM'S OWN RUN, WHERE THE CLIENT DOESN'T HAVE EVERY PLAYER TO RANK ITSELF.
_STAT_LEADERS_LIMIT = 5
_STAT_LEADERS: dict[PlayerType, dict[StatCategory, bool]] = {
    PlayerType.HITTER: {
        StatCategory.HOMERUNS: False, StatCategory.RBI: False, StatCategory.BA: True, StatCategory.OPS: True,
        StatCategory.SB: False, StatCategory.HITS: False, StatCategory.RUNS: False, StatCategory.DOUBLES: False,
        StatCategory.TRIPLES: False, StatCategory.BB: False, StatCategory.OBP: True, StatCategory.wRC_PLUS: True,
    },
    PlayerType.PITCHER: {
        StatCategory.WINS: False, StatCategory.ERA: True, StatCategory.SO: False, StatCategory.SAVES: False,
        StatCategory.WHIP: True, StatCategory.IP: False, StatCategory.SO9: True,
    },
}
_LOW_IS_BEST = {StatCategory.ERA, StatCategory.WHIP}


class SimGameLine(BaseModel):
    """One of the team's games, trimmed to what a schedule/streak view needs.

    Linescores and box scores are dropped - they are 3.2 MB of the 6.1 MB result and nothing on
    the season screen reads them.
    """

    date: str
    opponent: str
    opponent_identity: Optional[SimTeamIdentity] = None
    is_home: bool
    runs_scored: int
    runs_allowed: int
    is_win: bool
    wins: int      # RUNNING RECORD AFTER THIS GAME - BACKS THE 162-0 STREAK CHART
    losses: int
    starter_id: Optional[str] = None  # KEYS INTO `SeasonSimSummary.starters`
    opponent_starter_id: Optional[str] = None


class SimPostseasonGameLine(BaseModel):
    """One game within a postseason series, trimmed the same way `SimGameLine` trims the regular
    season - no linescore/log/box score, just enough for a per-game results table plus the two
    starting pitchers (as clickable card chips)."""

    date: str
    home_team: str
    away_team: str
    home_score: int = 0
    away_score: int = 0
    winner: Optional[str] = None
    home_starting_pitcher: Optional[SimGameStarter] = None
    away_starting_pitcher: Optional[SimGameStarter] = None


class SimSeriesLine(BaseModel):
    """A postseason series, with its games trimmed down for a results breakdown."""

    round: str
    league: Optional[str] = None
    length: Optional[int] = None  # BEST OF THIS MANY GAMES
    home_team: str
    away_team: str
    home_team_wins: int = 0
    away_team_wins: int = 0
    winner: Optional[str] = None
    games: list[SimPostseasonGameLine] = []


class SimSeasonGameLine(BaseModel):
    """One game of the season, trimmed the same way `SimGameLine` trims a single team's games -
    no linescore/log/box score. Populated only in open-sim mode (`team_abbr` is None), where it
    backs every club's schedule/streak view instead of just one team's `SimGameLine` list."""

    date: str
    home_team: str
    away_team: str
    home_score: int = 0
    away_score: int = 0
    home_starter_id: Optional[str] = None  # KEYS INTO `SeasonSimSummary.starters`
    away_starter_id: Optional[str] = None


class SimTransaction(BaseModel):
    """A 40-man roster move, trimmed for the result screen - the stat-engine ids and the
    `PositionSlotParent` group the CLI `Transaction` also carries are dropped, since nothing on
    the screen resolves a card from a transaction row."""

    date: str
    team: str                                # SCHEDULE KEY
    type: str                                # TransactionType.value: "IL" | "ACT" | "UP" | "DOWN"
    player_name: str
    position: str = ""
    related_player_name: Optional[str] = None  # THE REPLACEMENT / THE PLAYER REPLACED
    il_days: Optional[int] = None
    return_date: Optional[str] = None
    games_missed: Optional[int] = None
    detail: str = ""


class SimOffseasonMove(BaseModel):
    """An `OffseasonMove` with the player's sim statline beside his real one from the card's
    season, in the same categories, so the result screen can show how the move played out."""

    player_id: str
    player_name: str
    position: str = ""
    player_type: str = ""
    from_team: Optional[str] = None
    to_team: str
    is_sim_signing: bool = False
    card_source: Optional[str] = None
    sim: Optional[SimStatLine] = None   # NONE IF HE NEVER APPEARED (E.G. STUCK IN THE RESERVES)
    real: Optional[SimStatLine] = None  # NONE WHEN HIS CARD CARRIES NO REAL COUNTING STATS


class SimTeamSeason(BaseModel):
    """How the user's team finished."""

    identity: Optional[SimTeamIdentity] = None
    replaced_abbr: Optional[str] = None
    wins: int = 0
    losses: int = 0
    win_pct: float = 0.0
    points: int = 0
    division: Optional[str] = None
    division_rank: Optional[int] = None
    division_size: Optional[int] = None
    games_back: Optional[float] = None
    playoff_seeding: Optional[int] = None
    made_playoffs: bool = False
    is_champion: bool = False
    longest_win_streak: int = 0
    longest_losing_streak: int = 0


class OutlierGroup(BaseModel):
    """Biggest sim-vs-real-life OPS gaps for one `PlayerType`, split by direction. `positive`
    means "outperformed real life" for both types - a hitter ranked by sim OPS minus real OPS
    descending, a pitcher by sim OPS-against minus real ascending (a lower OPS-against is the
    pitcher's good direction). See `SeasonSimulationResult.top_outliers`."""

    positive: list[OutlierEntry] = []
    negative: list[OutlierEntry] = []


class SeasonSimSummary(BaseModel):
    """Everything the season result screen renders, and nothing else.

    Built in the worker straight after `simulate()` so the full ~6 MB `SeasonSimulationResult`
    can be freed and only this (~100 KB) is ever persisted.
    """

    # META
    year: int
    set: str
    seed: Optional[int] = None
    runtime_seconds: float = 0.0
    schedule_length: int = 0
    original_schedule_length: int = 0
    generated_at: datetime

    # NONE IN OPEN-SIM MODE (`team_abbr` UNSET) - THERE IS NO SINGLE FOCUS TEAM, SO THE CLIENT
    # PICKS ONE VIA `useClubSeason` INSTEAD. SET FOR A TAKEOVER/CHALLENGE RUN, AS BEFORE.
    team: Optional[SimTeamSeason] = None
    games: list[SimGameLine] = []
    players: list[SimStatLine] = []

    # EVERY GAME OF THE SEASON, ONCE - ONLY POPULATED IN OPEN-SIM MODE. BACKS THE CLUB BROWSER
    # (`useClubSeason`) SO SWITCHING FOCUS CLUB NEVER NEEDS A REFETCH. EMPTY FOR A TAKEOVER RUN,
    # WHICH ALREADY HAS ITS OWN TEAM-SCOPED `games` LIST ABOVE.
    season_games: list[SimSeasonGameLine] = []

    # EVERY PITCHER WHO STARTED ONE OF THE REGULAR-SEASON GAMES ABOVE, BY CARD ID. THE GAMES ONLY CARRY THE ID, SINCE
    # REPEATING EACH STARTER ON EVERY GAME WOULD BLOAT A FULL SEASON. EMPTY ON SUMMARIES PERSISTED BEFORE THIS FIELD.
    starters: dict[str, SimGameStarter] = {}

    # SCHEDULE KEY -> (WINS, LOSSES) EACH CLUB STARTED THE SIM WITH - POPULATED ONLY FOR A
    # REST-OF-SEASON PROJECTION. EMPTY (EVERY CLUB STARTED 0-0) FOR A FULL-SEASON SIM.
    seeded_records: dict[str, tuple[int, int]] = {}

    # LEAST-STALE stats_modified_date ACROSS EVERY PLAYER WHOSE REAL STATS WERE MERGED IN. NONE
    # UNLESS THE RUN USED `config.merge_real_stats` - THE ARCHIVE HOLDS ONE CURRENT SNAPSHOT PER
    # PLAYER-YEAR, NOT A HISTORY, SO THIS MAY LAG THE RUN'S OWN resume_as_of_date. SHOW THIS DATE,
    # NOT THAT ONE, WHEN DESCRIBING WHAT THE MERGED STATS COVER.
    real_stats_as_of: Optional[datetime] = None

    # SCHEDULE KEYS OF EVERY CLUB REPLACED BY A BUILDER TEAM THIS RUN, FOR BADGING THEM IN A
    # CLUB PICKER. EMPTY FOR A PLAIN SIM.
    takeover_abbrs: list[str] = []

    # SCHEDULE KEY -> A DEPTH CHART FOR THE TEAM PERFORMANCE TAB'S FIELD VIEW (SEE `club_roster.py`): EVERY
    # TAKEOVER CLUB'S AND LEAGUE/TOURNAMENT TEAM'S DRAFTED ROSTER AS IT RAN, PLUS - WHEN THE
    # SUMMARY FOLLOWS A REAL CLUB - THAT CLUB'S MOST-USED ROSTER. EMPTY ON SUMMARIES PERSISTED BEFORE THIS FIELD EXISTED (THE CLIENT
    # THEN SKIPS THE FIELD VIEW).
    club_rosters: dict[str, SimClubRoster] = {}

    # SCHEDULE KEY -> THE CUSTOM MANAGER TENDENCIES THAT CLUB PLAYED WITH THIS RUN. ONLY NON-NEUTRAL
    # PROFILES ARE RECORDED (EMPTY FOR A PLAIN SIM), SO THE RESULT/LEADERBOARD SCREENS CAN SHOW
    # WHAT STRATEGY A RUN USED.
    manager_preferences: dict[str, ManagerPreference] = {}

    # PLAYERS RELOCATED BY THE IN-SIM TRADE DEADLINE (`config.enable_trade_deadline`), CHRONOLOGICAL.
    # EMPTY FOR A RUN THAT DIDN'T USE IT OR WHERE NO REAL MID-SEASON TRADE SURVIVED THE FILTERS.
    deadline_trades: list[DeadlineTrade] = []

    # PRE-OPENING DAY SIMS ONLY: PLAYERS ON A NEW CLUB (OFFSEASON TRADES/SIGNINGS, PLUS THE RUN'S
    # FREE AGENT PLACEMENTS) WITH THEIR SIM vs REAL STATLINES. EMPTY OTHERWISE, AND ON SUMMARIES
    # PERSISTED BEFORE THIS FIELD EXISTED.
    offseason_moves: list[SimOffseasonMove] = []

    # 40-MAN ROSTER MOVES (IL / ACTIVATION / CALLUP), CHRONOLOGICAL. EMPTY UNLESS THE RUN USED
    # `config.enable_injuries`. The OPTION ("DOWN") rows are dropped - they only ever say a
    # backfill went back to the reserve pool, which the matching ACTIVATION row already implies.
    # `injury_summary` IS THE PER-CLUB ROLL-UP (KEY: SCHEDULE KEY, VALUE: {stints, games_missed,
    # callups}) FROM `SeasonSimulationResult.injury_summary_by_team` - kept so a club view doesn't
    # re-aggregate the whole list.
    transactions: list[SimTransaction] = []
    injury_summary: dict[str, dict[str, int]] = {}

    standings: StandingsResult
    postseason: list[SimSeriesLine] = []
    champion: Optional[str] = None

    # SCHEDULE KEY -> BRANDING, FOR EVERY TEAM IN THE LEAGUE. STANDINGS ROWS, GAME OPPONENTS AND
    # POSTSEASON SERIES ALL REFER TO TEAMS BY SCHEDULE KEY, WHICH FOR THE TAKEOVER TEAM IS THE
    # CLUB IT REPLACED - THIS IS HOW THE UI RESOLVES ANY OF THEM BACK TO A NAME AND COLORS.
    identities: dict[str, SimTeamIdentity] = {}

    # KEYED BY PlayerSubType.value ('position_player' / 'starting_pitcher' / 'relief_pitcher').
    top_players: dict[str, list[SimStatLine]] = {}

    # EVERYONE IN THE LEAGUE'S TOP FIVE IN ANY OF `_STAT_LEADERS`, ONCE EACH. EMPTY IN OPEN-SIM MODE, WHERE `players`
    # ALREADY HAS EVERYONE, AND ON SUMMARIES PERSISTED BEFORE THIS FIELD EXISTED.
    stat_leaders: list[SimStatLine] = []

    # SIM vs REAL LEAGUE AVERAGES. EMPTY WHEN THE SEASON HAS NO REAL BASELINE.
    league_totals: dict[str, SimStatLine] = {}
    real_league_averages: dict[str, SimStatLine] = {}

    # KEYED BY PlayerType.value ('Hitter' / 'Pitcher'). EMPTY WHEN THE SEASON HAS NO REAL
    # BASELINE (A TOURNAMENT). ABSENT ON SUMMARIES PERSISTED BEFORE THIS FIELD EXISTED.
    outliers: dict[str, OutlierGroup] = {}

    awards: SeasonAwards = SeasonAwards()


class SeasonSummaryBuilder:
    """Projects a `SeasonSimulationResult` down to the fields the result screen needs.

    The parallel of `SeasonReport`, which can only print. Column sets are shared with it so the
    web tables and the CLI tables never drift.
    """

    def __init__(self, result: SeasonSimulationResult, team_abbr: Optional[str] = None) -> None:
        self.result = result
        # SCHEDULE KEY OF THE TEAM THE SUMMARY IS CENTERED ON. NONE MEANS OPEN-SIM MODE - THE
        # SUMMARY COVERS EVERY CLUB AND THE CLIENT PICKS A FOCUS CLUB ITSELF.
        self.team_abbr = team_abbr

    @property
    def roster_player_ids(self) -> dict[str, set[str]]:
        """Schedule key -> stat-engine player ids on that club's takeover roster, for every
        takeover this run (see `SeasonSimulationConfig.all_takeovers`).

        Statlines report the builder team's own abbreviation, which is deliberately not the
        schedule key the takeover runs under, so matching on team would find nothing here.
        `from_builder_team` keys each drafted player under `builder_sim_id(schedule_key, card_id)`
        (the schedule key being the replaced club's abbr), so membership is the exact filter.
        Empty when there is no takeover.
        """
        return {
            abbr: {builder_sim_id(abbr, slot.card_id) for slot in team.roster}
            for abbr, team in self.result.config.all_takeovers.items()
        }

    def build(self) -> SeasonSimSummary:
        result = self.result
        is_open_sim = self.team_abbr is None
        record, division, rank, size = (None, None, None, None) if is_open_sim else self._find_record()
        games = [] if is_open_sim else self._build_games()
        season_games = self._build_season_games() if is_open_sim else []
        postseason = self._build_postseason()

        return SeasonSimSummary(
            year=result.config.year,
            set=result.config.set.value,
            seed=result.config.seed,
            runtime_seconds=round(result.runtime_seconds, 1),
            schedule_length=result.schedule_length,
            original_schedule_length=result.original_schedule_length,
            generated_at=result.ended_at,
            team=None if is_open_sim else self._build_team_season(record, division, rank, size, games, postseason),
            games=games,
            season_games=season_games,
            starters=self._build_starters(),
            players=self._build_players(),
            standings=result.standings,
            postseason=postseason,
            identities=self._build_identities(),
            champion=result.postseason.world_series_winner if result.postseason else None,
            top_players={sub_type.value: self._leaderboard(sub_type) for sub_type in PlayerSubType},
            stat_leaders=[] if is_open_sim else self._stat_leaders(),
            league_totals=self._league_lines(result.league_totals),
            real_league_averages=self._league_lines(result.real_league_averages),
            outliers=self._outliers(),
            awards=AwardsBuilder(result=result).build(),
            takeover_abbrs=list(self.roster_player_ids.keys()),
            club_rosters=self._build_club_rosters(),
            manager_preferences={
                abbr: pref for abbr, pref in result.config.all_manager_preferences.items()
                if not pref.is_neutral
            },
            seeded_records=result.seeded_records,
            real_stats_as_of=result.real_stats_as_of,
            deadline_trades=sorted(result.deadline_trades, key=lambda t: (t.date, t.to_team)),
            offseason_moves=self._build_offseason_moves(),
            transactions=self._build_transactions(),
            injury_summary=result.injury_summary_by_team(),
        )

    def _build_offseason_moves(self) -> list[SimOffseasonMove]:
        """Every offseason mover with his sim and real statlines, league-wide even when the summary
        follows one club (`team_abbr`): it's a few dozen rows, and the tab's own "This club" /
        "All clubs" toggle does the scoping."""
        stats_by_id = {real_card_id(stats.id): stats for stats in self.result.player_stats}
        moves: list[SimOffseasonMove] = []
        for move in self.result.offseason_moves:
            try:
                player_type = PlayerType(move.player_type)
            except ValueError:
                continue
            sim_stats = stats_by_id.get(move.player_id)
            real_line = None
            if move.real_totals:
                real_stats = Stats(id=move.player_id, name=move.player_name, player_type=player_type, position=move.position, team=move.from_team)
                real_stats.merge_totals(move.real_totals)
                # NO LEAGUE CONTEXT FOR THE CARD'S SEASON HERE, SO OPS+/wRC+ COME OUT 0 AND THE
                # SCREEN SHOWS ONLY CONTEXT-FREE STATS
                real_line = SimStatLine.build(stats=real_stats, categories=self._categories(player_type), league_stats=None, woba_weights={})
            moves.append(SimOffseasonMove(
                player_id=move.player_id, player_name=move.player_name, position=move.position,
                player_type=move.player_type, from_team=move.from_team, to_team=move.to_team,
                is_sim_signing=move.is_sim_signing,
                card_source=self.result.config.card_sources.get(move.player_id, CardSource.BOT.value),
                sim=self._line(sim_stats, player_type) if sim_stats else None,
                real=real_line,
            ))
        return moves

    def _build_transactions(self) -> list[SimTransaction]:
        """Trimmed IL/activation/callup rows (`result.transactions` is already date-sorted).
        OPTION rows are dropped - see `SeasonSimSummary.transactions`. A takeover/challenge
        summary is scoped to its one club; an open sim keeps every club's so the club switcher
        can show any of them."""
        return [
            SimTransaction(
                date=str(t.date), team=t.team, type=t.type.value,
                player_name=t.player_name, position=t.position,
                related_player_name=t.related_player_name,
                il_days=t.il_days,
                return_date=str(t.return_date) if t.return_date else None,
                games_missed=t.games_missed, detail=t.detail,
            )
            for t in self.result.transactions
            if t.type != TransactionType.OPTION
            and (self.team_abbr is None or t.team == self.team_abbr)
        ]

    # ------------------------------------------------------------------
    # TEAM
    # ------------------------------------------------------------------

    def _build_identities(self) -> dict[str, SimTeamIdentity]:
        """Schedule key -> branding, plus an alias for a takeover roster's own abbreviation.

        Standings/schedule/postseason all key off the schedule key, which for a takeover team is
        the replaced club's abbreviation (see `SimTeam.from_builder_team`). Player statlines,
        though, report the builder team's own abbreviation - so without the alias, resolving a
        takeover player's team colors by `SimStatLine.team` would miss every entry here.
        """
        identities = {
            record.name: record.identity
            for records in self.result.standings.divisions.values()
            for record in records
            if record.identity is not None
        }
        for replaces_abbr, takeover_team in self.result.config.all_takeovers.items():
            replaced_identity = identities.get(replaces_abbr)
            if replaced_identity is not None:
                identities[takeover_team.abbreviation] = replaced_identity
        return identities

    def _find_record(self) -> tuple[Optional[TeamRecord], Optional[str], Optional[int], Optional[int]]:
        """The team's standings row plus where it finished in its division."""
        for division, records in self.result.standings.divisions.items():
            for index, record in enumerate(records):
                if record.name == self.team_abbr:
                    return record, division, index + 1, len(records)
        return None, None, None, None

    def _build_team_season(self, record: Optional[TeamRecord], division: Optional[str], rank: Optional[int], size: Optional[int], games: list[SimGameLine], postseason: list[SimSeriesLine]) -> SimTeamSeason:
        postseason_teams = {
            team
            for series in postseason
            for team in (series.home_team, series.away_team)
        }
        champion = self.result.postseason.world_series_winner if self.result.postseason else None
        wins, losses = self._longest_streaks(games)

        if record is None:
            return SimTeamSeason(replaced_abbr=self.team_abbr, longest_win_streak=wins, longest_losing_streak=losses)

        return SimTeamSeason(
            identity=record.identity,
            replaced_abbr=self.team_abbr,
            wins=record.wins,
            losses=record.losses,
            win_pct=record.win_pct,
            points=record.points,
            division=division,
            division_rank=rank,
            division_size=size,
            games_back=record.games_back,
            playoff_seeding=record.playoff_seeding,
            made_playoffs=self.team_abbr in postseason_teams,
            is_champion=champion == self.team_abbr,
            longest_win_streak=wins,
            longest_losing_streak=losses,
        )

    @staticmethod
    def _longest_streaks(games: list[SimGameLine]) -> tuple[int, int]:
        best_win = best_loss = run = 0
        last: Optional[bool] = None
        for game in games:
            run = run + 1 if game.is_win == last else 1
            last = game.is_win
            if game.is_win:
                best_win = max(best_win, run)
            else:
                best_loss = max(best_loss, run)
        return best_win, best_loss

    # ------------------------------------------------------------------
    # GAMES
    # ------------------------------------------------------------------

    def _build_games(self) -> list[SimGameLine]:
        lines: list[SimGameLine] = []
        # 0-0 UNLESS THIS IS A REST-OF-SEASON PROJECTION, IN WHICH CASE THE RUNNING RECORD PICKS
        # UP FROM WHERE THE REAL SEASON LEFT OFF - SEE `SeasonSimulationConfig.resume_from_real_season`.
        wins, losses = self.result.seeded_records.get(self.team_abbr, (0, 0))
        for game in self.result.games:
            is_home = game.home_team == self.team_abbr
            if not is_home and game.away_team != self.team_abbr:
                continue
            scored = game.home_score if is_home else game.away_score
            allowed = game.away_score if is_home else game.home_score
            is_win = scored > allowed
            wins, losses = (wins + 1, losses) if is_win else (wins, losses + 1)
            lines.append(SimGameLine(
                date=str(game.date),
                opponent=game.away_team if is_home else game.home_team,
                opponent_identity=game.away_team_identity if is_home else game.home_team_identity,
                is_home=is_home,
                runs_scored=scored,
                runs_allowed=allowed,
                is_win=is_win,
                wins=wins,
                losses=losses,
                starter_id=self._starter_id(game.home_starting_pitcher if is_home else game.away_starting_pitcher),
                opponent_starter_id=self._starter_id(game.away_starting_pitcher if is_home else game.home_starting_pitcher),
            ))
        return lines

    def _build_season_games(self) -> list[SimSeasonGameLine]:
        """Every game of the season, once - the club browser (`useClubSeason` on the frontend)
        derives each club's own schedule/streaks from this instead of a `SimGameLine` list per
        club, which would duplicate every game 30x over."""
        return [
            SimSeasonGameLine(
                date=str(game.date),
                home_team=game.home_team,
                away_team=game.away_team,
                home_score=game.home_score,
                away_score=game.away_score,
                home_starter_id=self._starter_id(game.home_starting_pitcher),
                away_starter_id=self._starter_id(game.away_starting_pitcher),
            )
            for game in self.result.games
        ]

    @staticmethod
    def _starter_id(starter: Optional[SimGameStarter]) -> Optional[str]:
        return starter.id if starter else None

    def _build_starters(self) -> dict[str, SimGameStarter]:
        """Everyone who started one of the games this summary lists: the whole league's in an open sim, else the
        focus team's own games."""
        starters: dict[str, SimGameStarter] = {}
        for game in self.result.games:
            if self.team_abbr is not None and self.team_abbr not in (game.home_team, game.away_team):
                continue
            for starter in (game.home_starting_pitcher, game.away_starting_pitcher):
                if starter and starter.id not in starters:
                    starters[starter.id] = self._starter_line(starter)
        return starters

    # ------------------------------------------------------------------
    # STATS
    # ------------------------------------------------------------------

    def _categories(self, player_type: PlayerType) -> list[StatCategory]:
        return HITTER_CATEGORIES if player_type == PlayerType.HITTER else PITCHER_CATEGORIES

    def _line(self, stats: Stats, player_type: PlayerType) -> SimStatLine:
        """Every player-facing statline carries a `(id, card_source)` pair `useCardMap` on the
        frontend can resolve straight to a real card - not just the user's own roster. Builder-
        drafted players (tournament teams, a takeover roster) resolve via `config.card_sources`;
        every other player is a real-season card from the bot archive (`CardSource.BOT`).
        """
        return SimStatLine.build(
            stats=stats,
            categories=self._categories(player_type),
            league_stats=self.result.league_totals.get(player_type.value),
            woba_weights=self.result.woba_weights,
            card_source=self.result.config.card_sources.get(real_card_id(stats.id), CardSource.BOT.value),
        )

    def _build_players(self) -> list[SimStatLine]:
        """In open-sim mode (`team_abbr` is None), every player in the season - and every
        takeover roster's statlines get their `team` rewritten from the builder team's own
        abbreviation to the schedule key it actually plays under, so the club browser can filter
        on `team` the same way for a takeover club as for a real one (see `roster_player_ids`).

        Otherwise, unchanged: only the focus team's own players, `team` left as reported.
        """
        selected = self._selected_stats()
        lines = self._lines_by_schedule_key(selected) if self.team_abbr is None else [self._line(stats, stats.player_type) for stats in selected]
        return sorted(lines, key=lambda line: (line.player_type or '', -line.points))

    def _lines_by_schedule_key(self, selected: list[Stats]) -> list[SimStatLine]:
        """Statlines whose `team` is the schedule key, for takeover rosters too."""
        abbr_by_id = {sim_id: abbr for abbr, sim_ids in self.roster_player_ids.items() for sim_id in sim_ids}
        lines = [(stats, self._line(stats, stats.player_type)) for stats in selected]
        return [line.model_copy(update={'team': abbr_by_id.get(stats.id, line.team)}) for stats, line in lines]

    def _stat_leaders(self) -> list[SimStatLine]:
        """The league's top few in each stat, as one list without repeats."""
        leaders: dict[tuple[str, PlayerType], Stats] = {}
        for player_type, boards in _STAT_LEADERS.items():
            sub_types = [sub_type for sub_type in PlayerSubType if sub_type.parent_type == player_type]
            for category, is_rate in boards.items():
                # AN AVERAGE IS RANKED SEPARATELY FOR STARTERS AND RELIEVERS
                for sub_type in (sub_types if is_rate else [None]):
                    min_pa, min_ip = self._qualifying_minimums(sub_type) if sub_type else (0, 0)
                    for stats in self.result.top_players(
                        player_type=player_type.value, stat=category.value, limit=_STAT_LEADERS_LIMIT,
                        is_desc=category not in _LOW_IS_BEST, min_pa=min_pa, min_ip=min_ip, player_sub_type=sub_type,
                    ):
                        leaders[(stats.id, player_type)] = stats
        return self._lines_by_schedule_key(list(leaders.values()))

    def _selected_stats(self) -> list[Stats]:
        """The statlines `players` covers: every player in an open sim, else the focus club's own."""
        if self.team_abbr is None:
            return [stats for stats in self.result.player_stats if stats.player_type is not None]
        roster_ids = self.roster_player_ids.get(self.team_abbr)
        on_team = (
            (lambda stats: stats.id in roster_ids) if roster_ids is not None
            else (lambda stats: stats.team == self.team_abbr)
        )
        return [stats for stats in self.result.player_stats if stats.player_type is not None and on_team(stats)]

    def _build_club_rosters(self) -> dict[str, SimClubRoster]:
        """Takeover clubs' and league/tournament teams' drafted rosters (only the focus one
        outside an open sim), plus a most-used roster for a followed real club. An open sim's
        other real clubs get none - one per club would roughly double the stored summary."""
        config = self.result.config
        # A CUSTOM TEAM'S SCHEDULE KEY IS ITS OWN ABBREVIATION
        drafted_teams = {**{team.abbreviation: team for team in config.custom_teams}, **config.all_takeovers}
        rosters = {
            abbr: SimClubRoster.from_team(team)
            for abbr, team in drafted_teams.items()
            if self.team_abbr is None or abbr == self.team_abbr
        }
        if self.team_abbr is not None and self.team_abbr not in rosters:
            card_sources = config.card_sources
            rosters[self.team_abbr] = MostUsedRosterBuilder(
                stats=self._selected_stats(),
                card_source_for=lambda card_id: card_sources.get(card_id, CardSource.BOT.value),
            ).build()
        return rosters

    def _qualifying_minimums(self, player_sub_type: PlayerSubType) -> tuple[int, int]:
        """(PA, IP) it takes to rank, stiffer than the per-team tables' floor: the batting title's for a hitter, and
        the pitching equivalent for each kind of pitcher."""
        match player_sub_type:
            case PlayerSubType.POSITION_PLAYER:
                return round(self.result.stats_min_pa * _FULL_SEASON_QUALIFIED_PA / _FULL_SEASON_MIN_PA), 0
            case PlayerSubType.RELIEF_PITCHER:
                return 0, round(self.result.stats_min_ip_rp * _FULL_SEASON_QUALIFIED_IP_RP / _FULL_SEASON_MIN_IP_RP)
            case _:
                return 0, round(self.result.stats_min_ip * _FULL_SEASON_QUALIFIED_IP / _FULL_SEASON_MIN_IP)

    def _leaderboard(self, player_sub_type: PlayerSubType) -> list[SimStatLine]:
        player_type = player_sub_type.parent_type
        stat, is_desc = _LEADERBOARD_STATS[player_sub_type]
        min_pa, min_ip = self._qualifying_minimums(player_sub_type)
        leaders = self.result.top_players(
            player_type=player_type.value, stat=stat, limit=_LEADERBOARD_LIMIT, is_desc=is_desc,
            min_pa=min_pa, min_ip=min_ip, player_sub_type=player_sub_type,
        )
        return [self._line(stats, player_type) for stats in leaders]

    def _league_lines(self, totals: dict[str, Stats]) -> dict[str, SimStatLine]:
        lines: dict[str, SimStatLine] = {}
        for type_value, stats in totals.items():
            try:
                player_type = PlayerType(type_value)
            except ValueError:
                continue
            lines[type_value] = self._line(stats, player_type)
        return lines

    def _outlier_line(self, entry: OutlierEntry, source_stats: Optional[Stats], player_type: PlayerType) -> OutlierEntry:
        """Fill in `card_source` the same way `_starter_line` resolves a `SimGameStarter`'s -
        `top_outliers` leaves it None since the model layer has no `config` to resolve against.
        Also rewrites `id` down to the bare card_id: `top_outliers` builds `OutlierEntry.id` from
        the raw stat-engine id, which is still builder-prefixed (see `builder_sim_id`) for a
        drafted player (tournament/takeover roster - where a WOTC-sourced card is most likely to
        show up), so left alone it wouldn't match a real `card_id` and the frontend couldn't link
        the card. Every other statline (`SimStatLine.build`, `SimGameStarter`) already does this
        rewrite at construction time - `OutlierEntry` is the one place that doesn't.

        `stats` gets the same full category map a League Leaders row carries (`self._line`), built
        from `source_stats` (the pre-rewrite `Stats` object `top_outliers` selected this entry
        from) - purely re-formatting numbers already accumulated during the sim, no new real-life
        data. `source_stats` is only None if the player somehow isn't in `player_stats` anymore,
        which shouldn't happen; `stats` just stays empty then rather than erroring."""
        bare_id = real_card_id(entry.id)
        return entry.model_copy(update={
            'id': bare_id,
            'card_source': self.result.config.card_sources.get(bare_id, CardSource.BOT.value),
            'stats': self._line(source_stats, player_type).stats if source_stats is not None else {},
        })

    def _outliers(self) -> dict[str, OutlierGroup]:
        """Biggest sim-vs-real-life OPS gaps, split by `PlayerType` and direction - the web
        analogue of `SeasonReport.print_outliers`. Empty for a tournament, which has no real-life
        baseline (`Stats.real_ops` is never set - see `top_outliers`'s `real_ops is None` guard)."""
        result = self.result
        stats_by_id = {s.id: s for s in result.player_stats}
        groups: dict[str, OutlierGroup] = {}
        for player_type in [PlayerType.HITTER, PlayerType.PITCHER]:
            min_pa = result.stats_min_pa if player_type == PlayerType.HITTER else 0
            min_ip = result.stats_min_ip if player_type == PlayerType.PITCHER else 0
            # HITTERS: A HIGHER SIM OPS THAN REAL LIFE IS "POSITIVE". PITCHERS ARE THE OPPOSITE -
            # A LOWER OPS-AGAINST THAN REAL LIFE IS THE "POSITIVE" (BETTER) DIRECTION. SAME
            # REVERSAL `SeasonReport.print_outliers` USES.
            positive_is_desc = player_type == PlayerType.HITTER
            positive = result.top_outliers(player_type=player_type.value, limit=_OUTLIERS_LIMIT, is_desc=positive_is_desc, min_pa=min_pa, min_ip=min_ip)
            negative = result.top_outliers(player_type=player_type.value, limit=_OUTLIERS_LIMIT, is_desc=not positive_is_desc, min_pa=min_pa, min_ip=min_ip)
            groups[player_type.value] = OutlierGroup(
                positive=[self._outlier_line(e, stats_by_id.get(e.id), player_type) for e in positive],
                negative=[self._outlier_line(e, stats_by_id.get(e.id), player_type) for e in negative],
            )
        return groups

    # ------------------------------------------------------------------
    # POSTSEASON
    # ------------------------------------------------------------------

    def _starter_line(self, starter: Optional[SimGameStarter]) -> Optional[SimGameStarter]:
        """Fill in `card_source` (the engine leaves it None) the same way `_line` resolves a
        statline's - a builder-drafted arm via `config.card_sources`, everyone else a BOT card."""
        if starter is None:
            return None
        return starter.model_copy(update={
            'card_source': self.result.config.card_sources.get(real_card_id(starter.id), CardSource.BOT.value),
        })

    def _build_postseason(self) -> list[SimSeriesLine]:
        if self.result.postseason is None:
            return []
        return [
            SimSeriesLine(
                round=round_value,
                league=series.league,
                length=series.length,
                home_team=series.home_team,
                away_team=series.away_team,
                home_team_wins=series.home_team_wins,
                away_team_wins=series.away_team_wins,
                winner=series.winner,
                games=[
                    SimPostseasonGameLine(
                        date=str(game.date), home_team=game.home_team, away_team=game.away_team,
                        home_score=game.home_score, away_score=game.away_score, winner=game.winner,
                        home_starting_pitcher=self._starter_line(game.home_starting_pitcher),
                        away_starting_pitcher=self._starter_line(game.away_starting_pitcher),
                    )
                    for game in series.games
                ],
            )
            for round_value, series_list in self.result.postseason.rounds.items()
            for series in series_list
        ]
