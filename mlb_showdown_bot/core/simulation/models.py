from datetime import date, datetime
from enum import Enum
from random import Random
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from ..card.sets import Set
from ..card.team_builder.team import CardSource, Team as BuilderTeam
from ..data.mlb_season_averages import MLB_SEASON_AVGS
from ..shared.player_position import PlayerSubType, PositionSlotParent
from .rules import GameRules
from .runners import Runners
from .stats import Stats


class GameStuckError(RuntimeError):
    """Raised by `Game.simulate` when the play loop fails to make progress - a half-inning that
    never records its third out, or a game that runs far past any plausible extra-inning length.

    Almost always a bug in the chart/steal/advance logic that leaves an inning unable to end.
    Rather than let the worker thread spin until the stale-job reaper kills it with a generic
    "stopped responding" message, this fails fast and carries `context` - a small dict of game
    state (teams, inning, score, counts, last play) that the sim log stores so the failure can be
    diagnosed without the full game log.
    """

    def __init__(self, message: str, *, context: dict) -> None:
        super().__init__(message)
        self.context = context


class PostseasonRound(Enum):
    WILDCARD = "WC"
    DIVISIONAL = "DIV"
    CHAMPIONSHIP = "CS"
    WORLD_SERIES = "WS"

    @property
    def next_round(self) -> Optional['PostseasonRound']:
        match self.value:
            case "WC": return PostseasonRound.DIVISIONAL
            case "DIV": return PostseasonRound.CHAMPIONSHIP
            case "CS": return PostseasonRound.WORLD_SERIES
            case _: return None

    @property
    def previous_round(self) -> Optional['PostseasonRound']:
        match self.value:
            case "DIV": return PostseasonRound.WILDCARD
            case "CS": return PostseasonRound.DIVISIONAL
            case "WS": return PostseasonRound.CHAMPIONSHIP
            case _: return None

    @property
    def game_num_index_addition(self) -> int:
        match self.value:
            case "WC" : return 10000
            case "DIV": return 100000
            case "CS" : return 1000000
            case "WS" : return 10000000


class PostseasonFormat(Enum):
    WILDCARD_1 = "WC1" # WILDCARD IS BEST NON-DIVISION WINNER, GOES TO DIVISION SERIES
    WILDCARD_2 = "WC2" # 1 GAME WILDCARD
    WILDCARD_3 = "WC3" # 3 GAME WILD CARD SERIES
    CHAMPIONSHIP_SERIES = "LCS" # 2 BEST TEAMS IN EACH LEAGUE GO TO LCS
    WORLD_SERIES = "WS" # 2 BEST TEAMS GO TO WORLD SERIES
    DYNAMIC = "DYNAMIC"

    @property
    def is_wildcard_round(self) -> bool:
        match self.value:
            case "LCS" | "WS" | "WC1": return False
            case _: return True

    @property
    def teams_per_league(self) -> int:
        match self.value:
            case "WC1": return 4
            case "WC2": return 5
            case "WC3": return 6
            case "LCS": return 2
            case "WS": return 1

    def num_games(self, round: PostseasonRound) -> int:
        """The most games a series in `round` can go."""
        match round:
            case PostseasonRound.WILDCARD: return self.num_games_wildcard
            case PostseasonRound.DIVISIONAL: return self.num_games_division
            case PostseasonRound.CHAMPIONSHIP: return self.num_games_championship_series
            case PostseasonRound.WORLD_SERIES: return self.num_games_world_series

    @property
    def num_games_wildcard(self) -> int:
        match self.value:
            case "WC2": return 1
            case "WC3": return 3
            case _: return 0

    @property
    def num_games_division(self) -> int:
        return 5

    @property
    def num_games_championship_series(self) -> int:
        match self.value:
            case "LCS": return 5
            case _: return 7

    @property
    def num_games_world_series(self) -> int:
        return 7

    @property
    def rounds(self) -> list[PostseasonRound]:
        match self.value:
            case "WS": return [PostseasonRound.WORLD_SERIES]
            case "LCS": return [PostseasonRound.CHAMPIONSHIP, PostseasonRound.WORLD_SERIES]
            case "WC1": return [PostseasonRound.DIVISIONAL, PostseasonRound.CHAMPIONSHIP, PostseasonRound.WORLD_SERIES]
            case _: return [PostseasonRound.WILDCARD, PostseasonRound.DIVISIONAL, PostseasonRound.CHAMPIONSHIP, PostseasonRound.WORLD_SERIES]

    @property
    def year_range(self) -> list[int]:
        match self.value:
            case "WS": return list(range(1884, 1969))
            case "LCS": return list(range(1969, 1995))
            case "WC1": return list(range(1995, 2012))
            case "WC2": return list(range(2012, 2022))
            case "WC3": return list(range(2022, 2030))
            case _: return []


class ManagerPreference(BaseModel):
    """Per-run, team-wide manager tendencies for ONE club.

    Every field is a 1-5 level, neutral at its default: 3, or 1 for the two habits no manager has until he's
    given them (`score_awareness`, `platoon_use`). A neutral instance is a mathematical no-op at
    every decision point it touches (each derived scalar below returns the exact constant the
    engine hardcodes today), so a sim where every club is neutral is byte-identical to one with
    no manager preferences at all. Deliberately NOT persisted to a `BuilderTeam` or a DB team
    row - it is chosen per simulation, in the setup form. A league seat does keep its manager's
    (`league_slot.manager_preference`), since a season there is many sims.
    """

    steal_aggression: int = Field(default=3, ge=1, le=5)         # 1 = rarely runs, 5 = runs constantly
    baserunning_aggression: int = Field(default=3, ge=1, le=5)   # taking the extra base on hits / tag-ups
    bullpen_hook: int = Field(default=3, ge=1, le=5)             # INNINGS FOR EVERY PITCHER: 1 = quick hook, 5 = slow hook
    closer_usage: int = Field(default=3, ge=1, le=5)            # 1 = save-only, 5 = earlier / non-save spots

    starter_leash: int = Field(default=3, ge=1, le=5)           # 1 = out at the first trouble, 5 = pitches through it
    ace_usage: int = Field(default=3, ge=1, le=5)               # 1 = everyone takes his turn, 5 = the ace as often as he can go
    score_awareness: int = Field(default=1, ge=1, le=5)         # 1 = runs the same whatever the score, 5 = only when it matters
    platoon_use: int = Field(default=1, ge=1, le=5)             # 1 = ignores hands, 5 = plays every matchup. NEEDS `platoon_roll_adjustment`
    rest_regulars: int = Field(default=3, ge=1, le=5)           # 1 = plays them every day, 5 = rests them often
    bench_use: int = Field(default=3, ge=1, le=5)               # 1 = sticks with his starters, 5 = goes to the bench. NEEDS `sim_substitutions`
    small_ball: int = Field(default=3, ge=1, le=5)              # 1 = hardly ever, 5 = any excuse to. NEEDS `bunts_and_walks`

    @property
    def is_neutral(self) -> bool:
        return self == NEUTRAL_MANAGER

    @classmethod
    def varied(cls, rng: Random) -> 'ManagerPreference':
        """A manager with habits of his own, mostly mild ones (`SeasonSimulationConfig.varied_managers`)."""
        return cls(**{
            name: rng.choices(range(1, 6), weights=(1, 3, 4, 3, 1) if field.default == 3 else (4, 3, 3, 2, 1))[0]
            for name, field in cls.model_fields.items()
        })

    # DERIVED SCALARS - EACH RETURNS ITS EXACT NO-OP VALUE AT LEVEL 3, SO THE NEUTRAL CASE IS AN
    # IDENTITY FOR EVERY DECISION POINT (SEE `PlateAppearance` / `SimPitcher` / `Bullpen`).

    @property
    def steal_attempt_factor(self) -> float:
        """Multiplies the runner's success-probability contribution to the steal-attempt %.
        {1: 0.40, 2: 0.70, 3: 1.00, 4: 1.30, 5: 1.60}"""
        return 1.0 + (self.steal_aggression - 3) * 0.30

    @property
    def advance_probability_threshold(self) -> float:
        """Minimum P(safe) at which a runner is sent for the extra base. Lower = more aggressive.
        {1: 0.74, 2: 0.62, 3: 0.50, 4: 0.38, 5: 0.26}"""
        return 0.50 - (self.baserunning_aggression - 3) * 0.12

    @property
    def hook_ip_adjustment(self) -> float:
        """Innings added to a pitcher's fatigue threshold. Negative = quicker hook.
        {1: -1.0, 2: -0.5, 3: 0.0, 4: +0.5, 5: +1.0}"""
        return (self.bullpen_hook - 3) * 0.5

    @property
    def starter_run_leash(self) -> int:
        """Runs added to what a starter can give up before he's pulled. Negative = shorter leash.
        {1: -2, 2: -1, 3: 0, 4: +1, 5: +2}"""
        return self.starter_leash - 3

    @property
    def closer_nonsave_fit_multiplier(self) -> float:
        """Replaces the hardcoded 0.5 closer-in-non-save penalty in `SimPitcher.situational_fit`.
        {1: 0.00, 2: 0.25, 3: 0.50, 4: 0.75, 5: 1.00}"""
        return 0.50 + (self.closer_usage - 3) * 0.25

    @property
    def closer_save_inning(self) -> int:
        """Earliest inning that counts as a save situation for automatic closer entry.
        {1-3: 9, 4: 8, 5: 7}"""
        return 9 - max(0, self.closer_usage - 3)

    @property
    def dominant_start_chance(self) -> float:
        """The chance each batter that a starter who's dealing stays in past his IP.
        {1: 0.05, 2: 0.20, 3: 0.35, 4: 0.50, 5: 0.65}"""
        return 0.35 + (self.starter_leash - 3) * 0.15

    @property
    def rotation_by_rest(self) -> Optional[bool]:
        """Whether his regular-season starters go by rest, so days off skip the back of the rotation. None leaves
        it to the rules (`GameRules.rotation`). {1-2: False, 3: None, 4-5: True}"""
        return None if self.ace_usage == 3 else self.ace_usage > 3

    def days_between_starts(self, is_postseason: bool) -> int:
        """Days from one start to the next before he'd start a man again. 5 is 4 days' rest, and 4 is short rest.
        Postseason {1: 7, 2: 6, 3: 5, 4-5: 4}, regular season {1-4: 5, 5: 4}"""
        if is_postseason:
            return max(8 - self.ace_usage, 4)
        return 4 if self.ace_usage == 5 else 5

    def _by_score(self, run_margin: int, inning: int) -> tuple[float, float]:
        """How far gone the game is and how tight it is late, 0 to 1 each, as much as he cares. `run_margin` is his
        club's lead (below 0, behind)."""
        weight = (self.score_awareness - 1) / 4
        lopsided = min(max(abs(run_margin) - 3, 0) / 3, 1.0)
        return weight * lopsided, weight * (inning >= 7 and abs(run_margin) <= 1)

    def steal_score_factor(self, run_margin: int, inning: int) -> float:
        """Multiplies how often he sends a runner to steal. At 5, never with a margin of 6, and half again as often in
        a one-run game late."""
        lopsided, tight = self._by_score(run_margin, inning)
        return (1.0 - lopsided) * (1.0 + 0.5 * tight)

    def send_threshold(self, run_margin: int, inning: int) -> float:
        """The odds of being safe he wants before sending a runner for an extra base: `advance_probability_threshold`,
        up to 0.25 more in a lopsided game and 0.05 less in a one-run game late."""
        lopsided, tight = self._by_score(run_margin, inning)
        return self.advance_probability_threshold + 0.25 * lopsided - 0.05 * tight

    @property
    def platoon_ops(self) -> float:
        """OPS he adds to a hitter with the platoon advantage, and takes from one without it, when he picks who plays.
        {1: 0, 2: 0.010, 3: 0.020, 4: 0.030, 5: 0.040}, so at 5 it's a real-life split of 80 points."""
        return (self.platoon_use - 1) * 0.010

    @property
    def platoon_reliever_weight(self) -> float:
        """How much better a reliever fits for having the same hand as everyone due up. {1: 0 ... 5: 0.20}"""
        return (self.platoon_use - 1) * 0.05

    @property
    def rest_factor(self) -> float:
        """Multiplies his regulars' days off. {1: 0.0, 2: 0.5, 3: 1.0, 4: 1.5, 5: 2.0}"""
        return (self.rest_regulars - 1) * 0.5

    @property
    def sub_gain_factor(self) -> float:
        """Multiplies how much better a bench player has to be to come in. {1: 2.0, 2: 1.5, 3: 1.0, 4: 0.7, 5: 0.4}"""
        return 1.0 + (3 - self.bench_use) * (0.5 if self.bench_use < 3 else 0.3)

    @property
    def small_ball_ops(self) -> float:
        """OPS he bends by to call a bunt or an intentional walk. {1: -0.08, 2: -0.04, 3: 0.0, 4: 0.04, 5: 0.08}"""
        return (self.small_ball - 3) * 0.040


NEUTRAL_MANAGER = ManagerPreference()


# THE SIM'S OWN BASELINE SB/TEAM-GAME OUTPUT AT `PlateAppearance.check_and_execute_steal`'S
# EXISTING HARDCODED CONSTANTS (A NEUTRAL MANAGER, NO YEAR SCALING) - MEASURED BY SIMULATING 1000
# GAMES OF REPLACEMENT-LEVEL 2023 ROSTERS VIA THE tests/test_manager_preference.py STUB HARNESS.
# REAL SEASONS ARE SCALED AGAINST THIS SO STEAL FREQUENCY TRACKS THAT YEAR'S ACTUAL SB/TEAM-GAME
# RATE (`MLB_SEASON_AVGS[year]['SB']`) INSTEAD OF A FLAT CONSTANT THAT ONLY HAPPENED TO MATCH
# WHATEVER IMPLICIT ERA THE FORMULA WAS ORIGINALLY TUNED FOR.
_REFERENCE_SB_RATE_PER_TEAM_GAME = 1.4


def league_steal_factor(year: Optional[int]) -> float:
    """Scales steal-attempt probability by how a given year's real per-team-game SB rate compares
    to the sim's own reference rate. 1.0 (no-op) for a year with no league-average data (very old
    or future years) so this can never zero out or blow up the attempt roll."""
    year_avgs = MLB_SEASON_AVGS.get(year) if year is not None else None
    real_sb_rate = year_avgs.get('SB') if year_avgs else None
    if real_sb_rate is None:
        return 1.0
    return max(0.15, min(2.5, real_sb_rate / _REFERENCE_SB_RATE_PER_TEAM_GAME))


class SeasonSimulationConfig(BaseModel):
    """User-facing inputs for a season simulation. JSON-serializable so it can back an API endpoint."""

    year: int
    set: Set = Set._2000
    pct_of_games: Optional[float] = None
    games_limit: Optional[int] = None       # LEAGUE-WIDE GAMES, EVERY CLUB'S COMBINED
    games_per_club: Optional[int] = None    # THE SAME LIMIT AS GAMES FOR EACH CLUB, ON AVERAGE
    simulate_postseason: bool = True
    postseason_format: PostseasonFormat = PostseasonFormat.DYNAMIC
    # MOST GAMES A SERIES CAN GO, FOR ROUNDS THAT DON'T PLAY THE FORMAT'S. A ROUND THE FORMAT DOESN'T HAVE IS IGNORED.
    postseason_series_lengths: dict[PostseasonRound, Literal[1, 3, 5, 7]] = {}
    seed: Optional[int] = None

    # THE RULES EVERY GAME OF THE SEASON AND POSTSEASON IS PLAYED UNDER (`rules.py`), HANDEDNESS
    # (`platoon_roll_adjustment`) INCLUDED.
    rules: GameRules = Field(default_factory=GameRules.season)

    @model_validator(mode='before')
    @classmethod
    def _rules_from_legacy_fields(cls, data):
        """A config stored before `rules` kept handedness at the top level."""
        if isinstance(data, dict) and 'platoon_roll_adjustment' in data:
            data = dict(data)
            legacy = data.pop('platoon_roll_adjustment')
            if 'rules' not in data:
                data['rules'] = GameRules.season(platoon_roll_adjustment=int(legacy or 0))
        return data

    # ROSTER REQUIREMENTS
    min_pa: int = 100
    min_ip_sp: int = 50
    min_ip_rp: int = 30
    # WHEN ENABLED, ANY CARD BELOW THE FULL-SAMPLE PA REFERENCE (600) IS REBUILT WITH ITS RATE
    # STATS REGRESSED TOWARD THAT YEAR'S REPLACEMENT LEVEL BEFORE ROSTER TIERING/POINTS-SORTING -
    # SEE `Roster._regressed_to_replacement_if_small_sample`. KEEPS A CALLUP'S OR SPOT STARTER'S
    # HOT SMALL SAMPLE FROM OUTVALUING A PROVEN REGULAR'S FULL SEASON PURELY ON NOISE. REAL
    # PA/GS/IP (WHAT TIERING GATES ON) ARE UNCHANGED EITHER WAY.
    regress_small_sample_stats: bool = False
    # BEFORE OPENING DAY ONLY (A SEASON SIMMED ON LAST YEAR'S CARDS): CARDS UNDER 60 GAMES (OR
    # THE EQUIVALENT STARTS / RELIEF APPEARANCES) ARE REGRESSED TOWARD LEAGUE AVERAGE, IN PLACE
    # OF `regress_small_sample_stats` - SEE `Roster._normalized_if_preseason_small_sample`.
    normalize_preseason_small_samples: bool = True
    # RE-PROCESS EVERY LOADED CARD THROUGH THE CURRENT `ShowdownPlayerCard` FORMULAS (SEE
    # `ShowdownPlayerCard.rebuilt`) INSTEAD OF TRUSTING THE ARCHIVED PAYLOAD - FOR MEASURING A
    # FORMULA CHANGE'S EFFECT ON SIM RESULTS BEFORE RE-ARCHIVING. WOTC CARDS ARE LEFT AS-IS.
    rebuild_cards: bool = False

    # 40-MAN ROSTER / INJURIES. REAL-SEASON TEAMS ONLY - BUILDER/TOURNAMENT TEAMS KEEP THEIR
    # USER-DEFINED ROSTERS, NEVER SUBJECT TO ROSTER LIMITS, OR TO INJURIES UNLESS `injure_built_teams`.
    active_roster_size: int = 26
    full_roster_size: int = 40
    enable_injuries: bool = False
    injury_severity_multiplier: float = 1.0  # SCALES EVERY PLAYER'S HAZARD. 0.0 DISABLES INJURIES.
    # WITH `enable_injuries`, TEAMS TAKING OVER A CLUB GET HURT TOO (`BuiltRoster`), COVERED BY THEIR OWN BENCH.
    injure_built_teams: bool = False

    # CUSTOM LEAGUE / TOURNAMENT MODE. WHEN POPULATED, SIMULATES A ROUND ROBIN
    # BETWEEN THE SUBMITTED TEAMS INSTEAD OF A REAL MLB SEASON.
    custom_teams: list[BuilderTeam] = []
    tournament_name: Optional[str] = None
    tournament_games: Optional[int] = None

    # SEASON TAKEOVER. A BUILDER TEAM REPLACES ONE REAL CLUB IN AN OTHERWISE REAL MLB SEASON,
    # INHERITING ITS SCHEDULE, DIVISION AND OPPONENTS. DELIBERATELY SEPARATE FROM `custom_teams`,
    # WHICH SWAPS THE ENTIRE LEAGUE OUT FOR A ROUND ROBIN - THE TWO ARE MUTUALLY EXCLUSIVE.
    #
    # `takeover_team`/`takeover_replaces_abbr` ARE THE ORIGINAL SINGLE-TAKEOVER FIELDS (STILL
    # HOW A TEAM CHALLENGE RUN POPULATES THIS). `takeovers` IS THE OPEN-SIM GENERALIZATION - ANY
    # NUMBER OF CLUBS REPLACED IN ONE RUN, KEYED BY ERA-CORRECT SCHEDULE ABBREVIATION. USE
    # `all_takeovers` TO READ EITHER FORM WITHOUT CARING WHICH POPULATED IT.
    takeover_team: Optional[BuilderTeam] = None
    takeover_replaces_abbr: Optional[str] = None  # ERA-CORRECT ABBREVIATION, E.G. "TBD" FOR 1998
    takeovers: dict[str, BuilderTeam] = {}  # ERA-CORRECT ABBREVIATION -> BUILDER TEAM

    include_game_logs: bool = False
    include_box_scores: bool = False
    # KEEP EACH FINISHED GAME'S `Inning`/`Runners` MODELS. OFF, THEY'RE DROPPED IN `finalize_game`
    # ONCE THE LINESCORE IS BUILT - ~40 KB A GAME, ~100 MB OVER A FULL SEASON.
    keep_game_innings: bool = False

    # REST-OF-SEASON PROJECTION. WHEN ENABLED, EVERY CLUB'S REAL RECORD AS OF `resume_as_of_date`
    # (DEFAULT: TODAY) SEEDS ITS SIMULATED ONE, AND ONLY GAMES AFTER THAT DATE ARE SIMULATED - SEE
    # `Schedule`'s `start_date` AND `Season._build_season_teams`'s SEEDING.
    resume_from_real_season: bool = False
    resume_as_of_date: Optional[date] = None
    # ADDITIONALLY MERGE EACH PLAYER'S REAL SEASON STATS TO DATE INTO THEIR SIMULATED TOTALS -
    # ONLY MEANINGFUL WHEN `resume_from_real_season` IS ALSO SET. A SEPARATE FLAG FROM THAT ONE
    # SINCE THE ARCHIVE HOLDS ONE CURRENT SNAPSHOT PER PLAYER-YEAR, NOT A HISTORY - THE MERGED
    # STATS REFLECT "AS OF THE ARCHIVE'S LAST SCRAPE", WHICH MAY NOT LINE UP WITH
    # `resume_as_of_date` EXACTLY, SO A USER WHO ONLY WANTS SEEDED STANDINGS CAN SKIP THIS.
    merge_real_stats: bool = False

    # POSTSEASON-ONLY RESUME. WHEN TRUE, NO REGULAR-SEASON GAMES ARE SIMULATED AT ALL - EVERY
    # CLUB'S RECORD IS SEEDED FROM THE REAL FINAL STANDINGS (THE API LAYER ALWAYS SETS
    # `resume_from_real_season` ALONGSIDE THIS FOR THAT REASON), AND THE POSTSEASON BRACKET ITSELF
    # IS SEEDED FROM REAL RESULTS PLAYED SO FAR - SEE `RealPostseasonBracket` / `Postseason.simulate`.
    # ONLY VALID FOR A TAKEOVER-FREE RUN: A TAKEOVER CLUB REPLACES A REAL CLUB'S ROSTER, SO SEEDING
    # IN THAT CLUB'S ACTUAL POSTSEASON RESULTS WOULD HAND IT SERIES WINS IT NEVER PLAYED.
    # `Season.simulate` RAISES IF BOTH `is_takeover` AND THIS ARE SET.
    resume_from_real_postseason: bool = False

    # TRADE DEADLINE. WHEN ENABLED, A PLAYER WHO WAS REALLY TRADED MID-SEASON STARTS THE SIM ON HIS
    # REAL FIRST CLUB AND MOVES TO HIS REAL NEXT CLUB ON AN ERA-APPROPRIATE DEADLINE DATE (SEE
    # `trade_deadline.TradeDeadline`), INSTEAD OF SPENDING THE WHOLE SIM ON THE ONE CLUB HIS CARD
    # RESOLVED TO. SEASON STAT TOTALS ARE UNCHANGED (ONE CARD, ONE STATLINE) - ONLY WHICH CLUB GETS
    # HIS PRODUCTION IN WHICH HALF OF THE RACE. NO-OP FOR TOURNAMENTS AND FOR TAKEOVER CLUBS.
    enable_trade_deadline: bool = False
    # WHEN TRUE, A SELLING CLUB THAT IS STILL CONTENDING IN THE *SIMULATED* STANDINGS AT THE
    # DEADLINE KEEPS ITS PLAYER (THE REAL TRADE IS CANCELLED FOR THAT RUN). ONLY MEANINGFUL
    # ALONGSIDE `enable_trade_deadline`; ONLY THE SELL SIDE IS GATED.
    trade_deadline_respects_standings: bool = False

    # OFFSEASON FREE AGENTS. ONLY APPLY BEFORE OPENING DAY, WHEN CLUBS ARE BUILT FROM LIVE 40-MANS
    # (SEE `UpcomingSeasonRosters`) AND AN UNSIGNED FREE AGENT IS ON NO CLUB. `return_free_agents`
    # PUTS EACH ONE BACK ON THE CLUB HE LEFT; `free_agent_signings` (MLB ID -> SCHEDULE
    # ABBREVIATION) SENDS SPECIFIC ONES TO CHOSEN CLUBS, AND WINS OVER A RETURN. A PLAYER WHO HAS
    # SIGNED IS NEVER MOVED. NO-OP FOR ANY OTHER SEASON.
    return_free_agents: bool = False
    free_agent_signings: dict[int, str] = {}

    # STANDINGS PTS DISPLAY. A BUILDER/TOURNAMENT TEAM'S BENCH SLOTS COST LESS THAN THEIR CARD'S
    # FULL POINTS AT DRAFT TIME (SEE `Team.bench_pts_multiplier`), SO THE RAW SUM OF EVERY ACTIVE
    # PLAYER'S POINTS OVERSTATES WHAT THE TEAM ACTUALLY SPENT. DEFAULT ON - IT IS A NO-OP FOR
    # REAL-SEASON TEAMS (NO `bench_player_ids`/`bench_pts_multiplier` IS EVER SET FOR THOSE), SO
    # THIS ONLY CHANGES DISPLAYED PTS FOR BUILDER/TOURNAMENT/TAKEOVER ROSTERS.
    apply_bench_pts_multiplier_to_points: bool = True

    # MANAGER PREFERENCE. PER-RUN ONLY - NEVER PERSISTED TO A BuilderTeam OR A DB TEAM ROW.
    # `manager_preference` PAIRS WITH `takeover_team` (A TEAM CHALLENGE RUN); `manager_preferences`
    # PAIRS WITH `takeovers` (AN OPEN SIM), KEYED BY THE SAME ERA-CORRECT SCHEDULE ABBREVIATION.
    # A CLUB WITH NO ENTRY (EVERY REAL CLUB, UNLESS `varied_managers`) PLAYS NEUTRAL, WHICH IS A NO-OP. USE
    # `all_manager_preferences` TO READ EITHER FORM.
    manager_preference: Optional[ManagerPreference] = None
    manager_preferences: dict[str, ManagerPreference] = {}
    # EVERY CLUB NOBODY TOOK OVER GETS A MANAGER WITH HABITS OF HIS OWN (`ManagerPreference.varied`).
    varied_managers: bool = False

    @property
    def all_manager_preferences(self) -> dict[str, ManagerPreference]:
        """Every club with a custom manager this run, keyed by schedule abbreviation. Mirrors
        `all_takeovers` - merges the legacy single field with the dict, dict wins on collision."""
        merged: dict[str, ManagerPreference] = {}
        if self.manager_preference is not None and self.takeover_replaces_abbr:
            merged[self.takeover_replaces_abbr] = self.manager_preference
        merged.update(self.manager_preferences)
        return merged

    @property
    def is_tournament(self) -> bool:
        return len(self.custom_teams) > 0

    @property
    def all_takeovers(self) -> dict[str, BuilderTeam]:
        """Every club replaced by a builder team this run, keyed by schedule abbreviation.

        Merges the legacy single-takeover fields with `takeovers` so every existing caller (a
        Team Challenge run, which only ever sets `takeover_team`/`takeover_replaces_abbr`) keeps
        working unchanged, while an open sim can populate `takeovers` directly with any number of
        clubs. `takeovers` wins on a key collision.
        """
        merged: dict[str, BuilderTeam] = {}
        if self.takeover_team is not None and self.takeover_replaces_abbr:
            merged[self.takeover_replaces_abbr] = self.takeover_team
        merged.update(self.takeovers)
        return merged

    @property
    def is_takeover(self) -> bool:
        return len(self.all_takeovers) > 0

    @property
    def card_sources(self) -> dict[str, str]:
        """card_id -> CardSource.value for every builder-drafted player in this sim (tournament
        custom teams and/or any takeover roster). Every other statline belongs to a real-season
        card straight from the bot archive - `CardSource.BOT` is the correct default for those,
        not just an absence of data, so callers resolving a player's source should fall back to
        it rather than leaving `card_source` unset.
        """
        sources: dict[str, str] = {}
        for team in self.custom_teams:
            sources.update({slot.card_id: slot.card_source.value for slot in team.roster})
        for team in self.all_takeovers.values():
            sources.update({slot.card_id: slot.card_source.value for slot in team.roster})
        return sources

    @property
    def league_name(self) -> str:
        return self.tournament_name or "CUSTOM LEAGUE"

    @property
    def should_collect_box_scores(self) -> bool:
        """Tournaments are small enough (tens of games) that box scores are effectively free and
        are exactly what that UI wants; a full MLB season only collects them if asked."""
        return self.include_box_scores or self.is_tournament


class SimTeamIdentity(BaseModel):
    """Team branding for rendering. Real-season teams resolve this from the `shared.Team` enum
    (year-aware colors); builder/tournament teams pass their own colors straight through."""

    abbreviation: str
    name: str = ""
    primary_color: Optional[str] = None    # "rgb(r, g, b)"
    secondary_color: Optional[str] = None  # "rgb(r, g, b)"
    league: Optional[str] = None


class TeamRecord(BaseModel):
    name: str  # SCHEDULE KEY. FOR A TAKEOVER TEAM THIS IS THE CLUB IT REPLACED - RENDER `identity`
    identity: Optional[SimTeamIdentity] = None
    league: Optional[str] = None
    division: Optional[str] = None
    points: int = 0
    wins: int = 0
    losses: int = 0
    win_pct: float = 0.0
    games_back: Optional[float] = None  # None FOR DIVISION LEADER, OR LEVEL WITH THEM
    playoff_seeding: Optional[int] = None


class StandingsResult(BaseModel):
    divisions: dict[str, list[TeamRecord]] = {}  # KEY: DIVISION NAME, VALUE: TEAMS SORTED BY RECORD


class BoxScoreBattingStats(BaseModel):
    at_bats: int = 0
    runs: int = 0
    hits: int = 0
    doubles: int = 0
    triples: int = 0
    home_runs: int = 0
    rbi: int = 0
    base_on_balls: int = 0
    strike_outs: int = 0
    stolen_bases: int = 0
    caught_stealing: int = 0
    ground_into_double_play: int = 0
    plate_appearances: int = 0
    summary: str = ""


class PitcherAppearance(BaseModel):
    """A pitcher who has already appeared when a takeover begins, in order of entry.

    `start_inning`/`end_inning` are `Inning.inning_num_full` values (inning number plus the
    fraction of outs recorded, so 5.33 is one out into the 5th). `SimPitcher.innings_pitched`
    is simply `end - start` in those units, so the faithful way to seed a real pitcher is
    `start_inning = <current inning_num_full> - <real innings pitched>` rather than the inning
    they actually entered - that way `is_tired` reads their true workload.

    The remaining fields are the pitcher's real box line up to the takeover - seeded into
    `team.stats` by `SimTeam.resume_from` so the final box score blends the already-played
    portion with whatever the sim adds on top, rather than showing the simulated slice alone.
    """

    player_id: str
    start_inning: float = 1.0
    end_inning: Optional[float] = None   # None = STILL IN THE GAME
    runs_allowed: int = 0
    innings_pitched: float = 0.0
    hits: int = 0
    walks: int = 0
    strikeouts: int = 0
    home_runs: int = 0
    batters_faced: int = 0


class CompletedHalfInning(BaseModel):
    """A half-inning already played before a takeover. Only the runs matter - they are what the
    linescore renders; outs and baserunners are gone by definition."""

    inning: int
    is_top: bool
    runs: int = 0


class TeamStartState(BaseModel):
    runs_scored: int = 0
    hits: int = 0                                        # CARRIED INTO THE LINESCORE ONLY
    lineup_index: int = 0                                # 0-8, THE SPOT OF THE *NEXT* BATTER
    pitchers_used: list[PitcherAppearance] = []          # IN ORDER OF ENTRY
    # THE CURRENT LINEUP'S REAL BOX LINE UP TO THE TAKEOVER, KEYED BY PLAYER ID - SEEDED INTO
    # `team.stats` BY `SimTeam.resume_from` ALONGSIDE `pitchers_used` ABOVE, FOR THE SAME REASON.
    batting_stats: dict[str, BoxScoreBattingStats] = {}


class GameStartState(BaseModel):
    """Mid-game state for a game the simulation is resuming rather than starting.

    Absent means simulate from the first pitch, which is every season/tournament game.
    """

    inning: int = 1
    is_top: bool = True
    outs: int = 0
    runs: int = 0                                        # RUNS ALREADY IN *THIS* HALF-INNING
    runners: Runners = Field(default_factory=Runners)
    completed_innings: list[CompletedHalfInning] = []
    away: TeamStartState = Field(default_factory=TeamStartState)
    home: TeamStartState = Field(default_factory=TeamStartState)


class RunnerRef(BaseModel):
    """A baserunner's identity and associated base. `base` is 1-3 for a runner still on, 4 for one
    who scored, and the base they were retired trying to reach for one who was thrown/forced out.

    `reason` is only meaningful on `GameLogEntry.scored` / `.retired` and tells a replay which of a
    plate appearance's beats the event belongs to: "steal" (pre-pitch) | "advance" (post-hit
    extra-base send) | "forced" (erased on the swing itself, e.g. a DP or fielder's choice) for a
    retired runner; "swing" | "advance" for one who scored. Empty on logs written before the
    per-beat split existed - consumers then treat the whole entry as a single beat."""
    id: str
    name: str
    base: int
    reason: str = ""
    # `GameLogEntry.scored` ONLY: THE PITCHER CHARGED WITH THE RUN. EMPTY WHEN IT'S NOBODY'S (`placed_runner`), None ON
    # LOGS WRITTEN BEFORE THIS EXISTED. A PINCH RUNNER CAN'T BE TRACED BACK TO WHO LET HIS MAN ON WITHOUT IT.
    pitcher_id: Optional[str] = None


class RunnerRollLog(BaseModel):
    """One baserunning dice roll within a plate appearance - a steal attempt, an extra-base send, or
    a double-play turn - so a replay can show the die alongside the beat it drives. `base` is the base the
    runner was on when they went (the one they ran FROM); `result` is `Result` value "safe"/"out"."""
    runner_id: str
    runner: str
    base: int
    roll: int
    result: str
    # WHAT THE ROLL WAS COMPARED AGAINST: OUT WHEN `defense + roll > target`. `defense` IS THE
    # CATCHER'S ARM (STEAL), THE OUTFIELD DEFENSE (EXTRA BASE) OR THE INFIELD DEFENSE (DOUBLE PLAY,
    # WHERE THE "RUNNER" IS THE BATTER, `base` 0); `target` IS THE RUNNER'S SPEED
    # INCLUDING THE BASE BONUS. 0 ON LOGS WRITTEN BEFORE THESE EXISTED.
    defense: int = 0
    target: int = 0


class GameLogEntry(BaseModel):
    inning: int
    is_top: bool
    outs: int
    bases: str          # EX: "■□□"
    away_score: int
    home_score: int
    pitcher: str
    # PLAYER IDS SO A RENDERED LOG CAN RESOLVE CARDS. THE ID SPACE IS WHATEVER THE SimTeam WAS BUILT
    # WITH: A BUILDER TEAM'S card_id, OR AN MLB PLAYER ID FOR A REAL-GAME SIM.
    pitcher_id: str = ""
    hitter: str
    hitter_id: str = ""
    runs_scored: int = 0   # RUNS ON THIS PLATE APPEARANCE - AVOIDS INFERRING A SCORING PLAY BY DIFFING SCORES
    pitch_roll: int
    pitch_result: str
    swing_roll: int
    swing_result: str
    # READER-FACING NARRATION, WORDED LIKE THE MLB FEED SO A SIMULATED PLAY LOG READS THE SAME AS
    # A REAL ONE. `detail`/`summary` BELOW STAY AS THEY WERE - THEY ARE THE CLI'S DICE-LEVEL VIEW.
    event: str = ""         # BADGE LABEL, EX: "Single", "Grounded Into DP"
    description: str = ""   # EX: "Freddy Fermin singles. Gavin Sheets to 2nd."
    detail: str = ""    # STEALS, DPS, ADVANCES, ROLL ADJUSTMENTS
    summary: str = ""   # FULL HUMAN READABLE LINE
    # RUNNER IDENTITY. `bases` ABOVE IS OCCUPANCY ONLY - THESE MAKE THE POST-PA BASE STATE
    # ADDRESSABLE BY PLAYER, WHICH IS WHAT LETS A REPLAY SLIDE A NAMED CARD FROM FIRST TO SECOND
    # RATHER THAN FADING ONE OCCUPANCY SQUARE OUT AND ANOTHER IN. EMPTY ON LOGS WRITTEN BEFORE
    # THIS EXISTED - CONSUMERS FALL BACK TO OCCUPANCY-ONLY WHEN SO.
    bases_detail: list[RunnerRef] = Field(default_factory=list)
    scored: list[RunnerRef] = Field(default_factory=list)
    retired: list[RunnerRef] = Field(default_factory=list)
    # THE RUNNER PUT ON 2ND TO START THIS HALF-INNING (`GameRules.extra_inning_runner`), ON ITS FIRST PLATE
    # APPEARANCE ONLY. HE NEVER BATTED HIS WAY ON, SO A REPLAY HAS NO EARLIER PLAY TO FIND HIM IN.
    placed_runner: Optional[RunnerRef] = None
    # POST-PHASE BASE SNAPSHOTS FOR A REPLAY THAT ANIMATES BASERUNNING APART FROM THE SWING. SAME
    # SHAPE AS `bases_detail`, EMITTED ONLY WHEN THAT PHASE ACTUALLY MOVED SOMEONE SO SIMPLE PLAYS
    # AND OLDER STORED SIMS STAY BYTE-FOR-BYTE THE SAME (None = "no split needed, use one beat").
    #   bases_after_steal - after pre-pitch steal attempts resolve
    #   bases_after_swing  - after the ball-in-play advancement + any DP, BEFORE extra-base sends
    bases_after_steal: Optional[list[RunnerRef]] = None
    bases_after_swing: Optional[list[RunnerRef]] = None
    # THE DICE BEHIND THOSE TWO BASERUNNING BEATS. A "SINGLE+" FREE STEAL HAS NO ROLL AND ISN'T LISTED.
    steal_rolls: list[RunnerRollLog] = Field(default_factory=list)
    advance_rolls: list[RunnerRollLog] = Field(default_factory=list)
    # THE DOUBLE-PLAY TURN ON A GROUND BALL, WHEN ONE WAS ATTEMPTED. "out" = THE DP WAS TURNED.
    double_play_roll: Optional[RunnerRollLog] = None


class InningLineScore(BaseModel):
    """One row of the linescore. A side's `runs` is None when that half-inning was never played
    (e.g. the home team wins in the top of the 9th and never bats in the bottom)."""

    num: int
    ordinal_num: str
    away_runs: Optional[int] = None
    home_runs: Optional[int] = None


class TeamLineScoreTotals(BaseModel):
    runs: int = 0
    hits: int = 0
    errors: int = 0   # THE SIM DOES NOT MODEL FIELDING ERRORS - ALWAYS 0, KEPT FOR SHAPE PARITY
    left_on_base: int = 0


class LineScoreResult(BaseModel):
    innings: list[InningLineScore] = []
    scheduled_innings: int = 9
    away: TeamLineScoreTotals = TeamLineScoreTotals()
    home: TeamLineScoreTotals = TeamLineScoreTotals()


class BoxScoreBatter(BaseModel):
    id: str
    name: str = ""
    position: str = ""
    batting_order: int = 0
    is_substitute: bool = False   # CAME IN FOR THE PLAYER LISTED BEFORE HIM IN THE SAME SPOT IN THE ORDER
    is_in_lineup: bool = True
    stats: BoxScoreBattingStats = BoxScoreBattingStats()


class BoxScorePitchingStats(BaseModel):
    innings_pitched: str = "0.0"   # "5.2" FORMAT, MATCHES THE REAL MLB API
    outs: int = 0
    hits: int = 0
    runs: int = 0                  # == earned_runs - THE SIM DOES NOT DISTINGUISH UNEARNED RUNS
    earned_runs: int = 0
    base_on_balls: int = 0
    strike_outs: int = 0
    home_runs: int = 0
    batters_faced: int = 0
    era: float = 0.0
    summary: str = ""
    note: str = ""                 # PITCHER OF RECORD, MLB FEED SHAPE - "(W)", "(L)", "(SV)", "(BS, W)"


class BoxScorePitcher(BaseModel):
    id: str
    name: str = ""
    position: str = "SP"   # "SP" | "RP"
    order: int = 0          # 0 = STARTER, THEN ORDER OF ENTRY
    is_substitute: bool = False
    entered_in_inning: Optional[float] = None
    team_runs_at_entry: Optional[int] = None    # THE SCORE AS HE CAME IN. None IN GAMES STORED BEFORE IT WAS KEPT
    opp_runs_at_entry: Optional[int] = None
    stats: BoxScorePitchingStats = BoxScorePitchingStats()


class TeamBoxScore(BaseModel):
    team: SimTeamIdentity
    batting: list[BoxScoreBatter] = []
    pitching: list[BoxScorePitcher] = []
    batting_totals: BoxScoreBattingStats = BoxScoreBattingStats()
    pitching_totals: BoxScorePitchingStats = BoxScorePitchingStats()


class SimGameStarter(BaseModel):
    """The arm that opened one game, trimmed to what a clickable card chip needs - name plus
    the command/points to show without a card fetch, plus the `(id, card_source)` pair to open
    the real Showdown card on click (the same one `SimStatLine` carries). `card_source` is left
    None by the engine and filled in by `SeasonSummaryBuilder`, which has `config.card_sources`.
    """

    id: str
    name: str = ""
    team: str = ""          # SCHEDULE KEY, FOR IDENTITY COLORS
    points: int = 0
    command: float = 0
    card_source: Optional[str] = None


class GameResult(BaseModel):
    index: int
    date: date
    home_team: str
    away_team: str
    home_score: int = 0
    away_score: int = 0
    winner: Optional[str] = None
    log: list[GameLogEntry] = []

    home_team_identity: Optional[SimTeamIdentity] = None
    away_team_identity: Optional[SimTeamIdentity] = None
    linescore: Optional[LineScoreResult] = None
    home_box_score: Optional[TeamBoxScore] = None
    away_box_score: Optional[TeamBoxScore] = None
    # THE STARTING PITCHERS FOR THIS GAME - CAPTURED AT `finalize_game` TIME (`SimTeam._pitchers_used`
    # IS REBUILT EACH GAME, SO IT CAN'T BE READ BACK LATER FROM `as_result`).
    home_starting_pitcher: Optional[SimGameStarter] = None
    away_starting_pitcher: Optional[SimGameStarter] = None
    innings_played: int = 9
    is_extra_innings: bool = False


class SeriesResult(BaseModel):
    round: PostseasonRound
    league: Optional[str] = None
    length: Optional[int] = None  # BEST OF THIS MANY GAMES
    home_team: str
    away_team: str
    home_team_seed: Optional[int] = None
    away_team_seed: Optional[int] = None
    home_team_wins: int = 0
    away_team_wins: int = 0
    winner: Optional[str] = None
    games: list[GameResult] = []
    # PER-PLAYER STATS ACCUMULATED ACROSS THIS SERIES, FOR THE WINNING TEAM'S CONTRIBUTORS ONLY -
    # POPULATED ONLY FOR THE CHAMPIONSHIP / WORLD SERIES ROUNDS (`AwardsBuilder.series_mvps` picks
    # the MVP from these). Empty for every other round.
    player_stats: list[Stats] = []


class PostseasonResult(BaseModel):
    format: PostseasonFormat
    rounds: dict[str, list[SeriesResult]] = {}  # KEY: PostseasonRound VALUE
    world_series_winner: Optional[str] = None
    # EVERY PLAYER WHO APPEARED (ANY PA OR IP) - THEIR LINE ACROSS THE WHOLE POSTSEASON, ALL ROUNDS.
    player_stats: list[Stats] = []


class TransactionType(Enum):
    INJURY = "IL"
    ACTIVATION = "ACT"
    CALLUP = "UP"
    OPTION = "DOWN"


class Transaction(BaseModel):
    """A single 40-man roster move (injury, activation, callup, or option). JSON-serializable
    for the API and the CLI `--show_transactions` table."""

    date: date
    team: str
    type: TransactionType
    player_id: str
    player_name: str
    position: str = ""                                    # PRIMARY POSITION STRING
    group: PositionSlotParent = PositionSlotParent.NONE
    il_days: Optional[int] = None
    return_date: Optional[date] = None
    games_missed: Optional[int] = None                     # ESTIMATED FROM il_days * SCHEDULE DENSITY, SET ON THE INJURY TRANSACTION
    related_player_id: Optional[str] = None                # THE REPLACEMENT / THE PLAYER REPLACED
    related_player_name: Optional[str] = None
    detail: str = ""


class DeadlineTrade(BaseModel):
    """One player relocated by the in-sim trade deadline (`config.enable_trade_deadline`).

    Records only trades that were actually applied - a move skipped by the trivial-stint floor or
    held back by the standings gate never produces one. JSON-serializable for the API/summary.
    """

    date: date
    player_id: str                 # BARE card_id (REAL-POOL STAT-ENGINE ID)
    player_name: str
    position: str = ""             # PRIMARY POSITION STRING
    player_type: str = ""          # PlayerType.value
    from_team: str                 # SCHEDULE KEY THE PLAYER LEFT
    to_team: str                   # SCHEDULE KEY THE PLAYER JOINED
    from_team_record: str = ""     # "48-59" AT THE MOMENT OF THE MOVE
    to_team_record: str = ""


class OffseasonMove(BaseModel):
    """A player who starts a pre-Opening Day sim on a different club than the one on his card
    (last season's): a real offseason trade or signing, or a free agent this run placed
    (`config.free_agent_signings` / `return_free_agents`). JSON-serializable for the summary.
    """

    player_id: str                 # BARE card_id (REAL-POOL STAT-ENGINE ID)
    player_name: str
    position: str = ""             # PRIMARY POSITION STRING
    player_type: str = ""          # PlayerType.value
    from_team: Optional[str] = None  # CLUB ON HIS CARD. NONE WHEN THE CARD HAS NO CLUB
    to_team: str                   # SCHEDULE KEY HE PLAYS FOR THIS RUN
    is_sim_signing: bool = False   # PLACED BY THIS RUN'S FREE AGENT OPTIONS, NOT A REAL MOVE
    # HIS CARD-YEAR REAL COUNTING STATS, `Stats.totals`-SHAPED (SEE `real_stats_to_totals`), SO THE
    # SUMMARY CAN RENDER A REAL STATLINE IN THE SAME CATEGORIES AS HIS SIM ONE.
    real_totals: dict[str, float] = {}


class OutlierEntry(BaseModel):
    id: str
    name: str
    team: Optional[str] = None
    player_type: str
    # NONE HERE - THE ENGINE/MODEL LAYER NEVER RESOLVES CardSource, ONLY `SeasonSummaryBuilder`
    # DOES (IT ALONE HAS `config.card_sources`). SAME CONVENTION AS `SimGameStarter.card_source`.
    card_source: Optional[str] = None
    sim_ops: float
    real_ops: float
    diff: float
    # FULL SIM-SIDE STAT LINE (SAME CATEGORY MAP AS A LEAGUE-LEADERS ROW's `SimStatLine.stats`) -
    # FOR THE CARD DETAIL MODAL'S "CARD VS REAL STATS" PANEL WHEN OPENED FROM THIS OUTLIER ENTRY.
    # NO NEW REAL-LIFE DATA HERE - OPS ABOVE REMAINS THE ONLY REAL-LIFE VALUE THIS ENTRY CARRIES.
    # EMPTY HERE (LEFT FOR `SeasonSummaryBuilder._outlier_line` TO FILL) SINCE `reporting.py`'S
    # CATEGORY LISTS CAN'T BE IMPORTED HERE WITHOUT A CIRCULAR IMPORT (reporting.py IMPORTS THIS
    # MODULE).
    stats: dict[str, float] = {}


class SeasonSimulationResult(BaseModel):
    """Full output of a season simulation. JSON-serializable for API/frontend use."""

    config: SeasonSimulationConfig
    started_at: datetime
    ended_at: datetime

    schedule_length: int
    original_schedule_length: int
    # PER-CLUB GAME COUNTS (schedule_length IS LEAGUE-WIDE GAMES, e.g. 2430). 0 = UNKNOWN.
    games_per_team: int = 0
    original_games_per_team: int = 0
    stats_min_pa: int
    stats_min_ip: int      # QUALIFYING IP FOR STARTERS
    stats_min_ip_rp: int   # QUALIFYING IP FOR RELIEVERS/CLOSERS - LOWER, SINCE THEY THROW FAR FEWER INNINGS

    standings: StandingsResult
    player_stats: list[Stats] = []
    league_totals: dict[str, Stats] = {}          # KEY: PlayerType VALUE
    real_league_averages: dict[str, Stats] = {}   # KEY: PlayerType VALUE (EMPTY FOR TOURNAMENTS)
    woba_weights: dict[str, float] = {}

    games: list[GameResult] = []
    postseason: Optional[PostseasonResult] = None
    transactions: list[Transaction] = []

    # PLAYERS RELOCATED BY THE IN-SIM TRADE DEADLINE. EMPTY UNLESS `config.enable_trade_deadline`
    # AND AT LEAST ONE REAL MID-SEASON TRADE SURVIVED THE STINT FLOOR / STANDINGS GATE.
    deadline_trades: list[DeadlineTrade] = []

    # PLAYERS ON A NEW CLUB BEFORE OPENING DAY (OFFSEASON TRADES/SIGNINGS AND THIS RUN'S FREE AGENT
    # PLACEMENTS). EMPTY FOR ANY SEASON THAT ISN'T A PRE-OPENING DAY SIM. TAKEOVER CLUBS EXCLUDED.
    offseason_moves: list[OffseasonMove] = []

    # SCHEDULE ABBREVIATION -> (WINS, LOSSES) EACH CLUB STARTED THIS RUN WITH. EMPTY (EVERY CLUB
    # STARTED 0-0) UNLESS `config.resume_from_real_season` - SEE `Season._build_season_teams`.
    seeded_records: dict[str, tuple[int, int]] = {}

    # LEAST-STALE stats_modified_date ACROSS EVERY MERGED PLAYER'S REAL STATLINE. NONE UNLESS
    # `config.merge_real_stats` - SEE `PlayerLoader.load_real_season_stats`. SURFACE THIS RATHER
    # THAN `config.resume_as_of_date` WHEN DESCRIBING WHAT THE MERGED STATS COVER.
    real_stats_as_of: Optional[datetime] = None

    @property
    def runtime_seconds(self) -> float:
        return (self.ended_at - self.started_at).total_seconds()

    def top_players(self, player_type: str, stat: str, limit: int = 20, is_desc: bool = True, min_pa: int = 0, min_ip: int = 0, player_sub_type: Optional[PlayerSubType] = None) -> list[Stats]:
        """Ordered leaderboard filtered by playing time minimums. `player_sub_type` further restricts
        to STARTING_PITCHER/RELIEF_PITCHER (or POSITION_PLAYER), used to split leaderboards by role."""
        league_stats = self.league_totals.get(player_type)
        eligible = [
            s for s in self.player_stats
            if s.player_type is not None and s.player_type.value == player_type
            and s.stat_by_key('pa') >= min_pa and s.stat_by_key('ip') >= min_ip
            and (player_sub_type is None or s.player_sub_type == player_sub_type)
        ]
        eligible.sort(key=lambda s: s.stat_by_key(stat, league_stats=league_stats, woba_weights=self.woba_weights), reverse=is_desc)
        return eligible[:limit] if limit else eligible

    def top_outliers(self, player_type: str, limit: int = 5, is_desc: bool = True, min_pa: int = 0, min_ip: int = 0) -> list[OutlierEntry]:
        """Largest sim vs real-life OPS gaps."""
        entries: list[OutlierEntry] = []
        for s in self.player_stats:
            if s.player_type is None or s.player_type.value != player_type or s.real_ops is None:
                continue
            if s.stat_by_key('pa') < min_pa or s.stat_by_key('ip') < min_ip:
                continue
            entries.append(OutlierEntry(
                id=s.id, name=s.name, team=s.team, player_type=player_type,
                sim_ops=s.ops, real_ops=s.real_ops, diff=round(s.ops - s.real_ops, 3),
            ))
        entries.sort(key=lambda e: e.diff, reverse=is_desc)
        return entries[:limit] if limit else entries

    def transactions_for_team(self, team: str) -> list[Transaction]:
        return [t for t in self.transactions if t.team == team]

    def injury_summary_by_team(self) -> dict[str, dict[str, int]]:
        """Per-team counts of IL stints, total games missed, and callups."""
        summary: dict[str, dict[str, int]] = {}
        for t in self.transactions:
            team_summary = summary.setdefault(t.team, {"stints": 0, "games_missed": 0, "callups": 0})
            if t.type == TransactionType.INJURY:
                team_summary["stints"] += 1
                team_summary["games_missed"] += t.games_missed or 0
            elif t.type == TransactionType.CALLUP:
                team_summary["callups"] += 1
        return summary
