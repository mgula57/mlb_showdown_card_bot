from typing import Annotated, Any, Literal, Optional, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..card.team_builder.autofill import OFFENSE_POSITIONS
from ..card.team_builder.team import MAX_STARTERS, WOTC_SETS
from ..simulation.rules import FatigueRule, GameKind, GameRules


DEFAULT_BENCH_PTS_MULTIPLIER = 0.2
DEFAULT_TWO_WAY_PTS_MULTIPLIER = 0.5


class LuxuryTax(BaseModel):
    """Turns the league's points cap into a soft cap: picks may go over it, and every team pays
    `buy_in` plus a tax on the points it ends up over the cap. The cost formula lives in the
    frontend (`luxuryTaxCost` in components/leagues/draft/draftView.ts)."""

    buy_in: int = Field(default=50, ge=0)
    type: Literal['linear', 'exponential'] = 'linear'


PoolSource = Literal['RELEASE', 'BOT', 'WOTC']
# WHAT BROUGHT TEAMS MAY SHARE: ANY CARD, NOT THE SAME SEASON OF A PLAYER, OR NOT THE SAME PLAYER AT ALL
TeamOverlap = Literal['allowed', 'card', 'player']
# round_robin = A BALANCED SCHEDULE THE LEAGUE MAKES UP; mlb = A REAL SEASON'S, EACH SLOT PLAYING ONE CLUB'S GAMES
ScheduleSource = Literal['round_robin', 'mlb']
# WHICH TEAMS' CARDS A SLOT MAY USE: ANY, ITS MLB CLUB'S FRANCHISE, OR THE FRANCHISES THE COMMISSIONER GIVES IT
CardTeamLimit = Literal['none', 'club', 'custom']
MLB_CLUB_COUNT = 30
LeagueAward = Literal['mvp', 'cy_young', 'rookie_of_year', 'silver_sluggers', 'gold_gloves', 'series_mvps']
# NO ROOKIE OF THE YEAR: A LEAGUE'S CARDS COME FROM ANY POINT IN A CAREER, SO NOBODY IS REALLY A ROOKIE
DEFAULT_AWARDS: tuple[LeagueAward, ...] = ('mvp', 'cy_young', 'silver_sluggers', 'gold_gloves', 'series_mvps')


class LeaguePlayerFilters(BaseModel):
    """Which players the card pool is limited to. Same keys as a team's `player_filters`, so the pool
    query and the card search read them the same way. Empty means no limit."""

    model_config = ConfigDict(extra='forbid')

    min_year: Optional[int] = Field(default=None, ge=1800, le=2100)
    max_year: Optional[int] = Field(default=None, ge=1800, le=2100)
    organization: list[str] = Field(default_factory=list, max_length=50)
    league: list[str] = Field(default_factory=list, max_length=50)
    team: list[str] = Field(default_factory=list, max_length=200)
    hand: list[str] = Field(default_factory=list, max_length=3)
    # ['false'] LEAVES OUT SMALL SAMPLE SIZES, AS THE CARD SEARCH'S OWN FILTER DOES
    include_small_sample_size: list[Literal['true', 'false']] = Field(default_factory=list, max_length=1)
    # WOTC ONLY. WHICH EXPANSIONS OF A SET ARE IN ('2003-BS'), A SET WITH NONE HERE BEING ALL IN, AND WHICH SPECIAL
    # EDITIONS OF ANY SET, LIKE SUPER SEASON ('NONE' = REGULAR CARDS)
    set_expansion: list[Annotated[str, Field(pattern=r'^200[0-5]-(BS|TD|PR|PM|ASG)$')]] = Field(default_factory=list, max_length=30)
    edition: list[Literal['NONE', 'CC', 'SS', 'ASG', 'RS']] = Field(default_factory=list, max_length=5)

    @model_validator(mode='after')
    def _years_in_order(self) -> 'LeaguePlayerFilters':
        if self.min_year and self.max_year and self.min_year > self.max_year:
            raise ValueError("The first year can't be after the last year")
        return self

    def as_filters(self) -> dict:
        """Only the limits that are set - an empty list would match nothing."""
        return {key: value for key, value in self.model_dump().items() if value not in (None, [])}


class LeagueSettings(BaseModel):
    """Rules a league's commissioner sets before the first draft. Stored as `league.settings`."""

    team_count: int = Field(default=8, ge=2, le=30)
    roster_size: int = Field(default=20, ge=len(OFFENSE_POSITIONS) + 1, le=40)
    min_bench: int = Field(default=2, ge=0)
    min_bullpen: int = Field(default=5, ge=0)
    num_starters: int = Field(default=4, ge=1, le=MAX_STARTERS)
    pts_cap: Optional[int] = Field(default=None, ge=1)  # NONE = NO CAP
    luxury_tax: Optional[LuxuryTax] = None  # NONE = NO TAX; NEEDS pts_cap
    draft_order_mode: Literal['random', 'manual'] = 'random'
    cpu_fill: bool = False  # SEATS STILL OPEN WHEN THE FIRST DRAFT STARTS GO TO CPU TEAMS
    # 'bring' SKIPS THE DRAFT: EACH MANAGER ENTERS A TEAM BUILDER TEAM THAT FITS THE RULES
    roster_mode: Literal['draft', 'bring'] = 'draft'
    # RELEASE = THE LEAGUE'S EDITIONS; BOT = EVERY CARD OF THE LEAGUE'S SHOWDOWN SET; WOTC = EVERY CARD OF `wotc_sets`.
    # `pool_source` IS FROM WHEN A LEAGUE HAD JUST ONE, AND STAYS THE FIRST OF `pool_sources`: READ THAT INSTEAD
    pool_source: PoolSource = 'RELEASE'
    pool_sources: list[PoolSource] = Field(default_factory=list)
    # WOTC SETS WERE MADE TO BE PLAYED TOGETHER, SO A LEAGUE CAN MIX THEM. EMPTY = JUST THE LEAGUE'S SHOWDOWN SET
    wotc_sets: list[str] = Field(default_factory=list)
    player_filters: LeaguePlayerFilters = Field(default_factory=LeaguePlayerFilters)
    # DRAFTING ANY OF A PLAYER'S CARDS TAKES ALL OF THEM (EVERY YEAR, HITTING AND PITCHING)
    one_card_per_player: bool = False
    # BROUGHT TEAMS ONLY: WHETHER TWO TEAMS MAY SHARE A CARD, AND WHETHER ONE TEAM IS LIMITED TO A SINGLE
    # SEASON OF EACH PLAYER (HIS HITTING AND PITCHING CARDS FROM ONE SEASON COUNT AS ONE)
    team_overlap: TeamOverlap = 'allowed'
    one_version_per_player: bool = False
    # WHAT A BENCH CARD, AND A TWO-WAY PLAYER'S PITCHING CARD NEXT TO HIS HITTING CARD, COST AS A SHARE OF
    # FULL POINTS. ONLY BROUGHT TEAMS CAN CHANGE THEM: THE DRAFT ROOM ASSUMES THE DEFAULTS
    bench_pts_multiplier: float = Field(default=DEFAULT_BENCH_PTS_MULTIPLIER, ge=0, le=1)
    two_way_pts_multiplier: float = Field(default=DEFAULT_TWO_WAY_PTS_MULTIPLIER, ge=0, le=1)
    schedule_source: ScheduleSource = 'round_robin'
    schedule_year: Optional[int] = Field(default=None, ge=1998, le=2100)  # MLB HAS HAD 30 CLUBS SINCE 1998
    # A ROUND ROBIN'S DIVISION NAMES (EMPTY = ONE TABLE). WITH AN MLB SCHEDULE THEY COME FROM THE CLUBS
    divisions: list[str] = Field(default_factory=list, max_length=8)
    # BROUGHT TEAMS ONLY
    card_team_limit: CardTeamLimit = 'none'
    # THE AWARDS GIVEN OUT ONCE A SEASON IS OVER. EMPTY = NONE
    awards: list[LeagueAward] = Field(default_factory=lambda: list(DEFAULT_AWARDS))
    # WHAT EVERY GAME OF A SEASON, POSTSEASON INCLUDED, IS SIMMED UNDER. MISSING MEANS A LEAGUE OR SEASON FROM
    # BEFORE THIS WAS A SETTING, WHICH KEEPS PLAYING WITHOUT FATIGUE. A NEW LEAGUE STARTS FROM `GameRules.league`
    game_rules: GameRules = Field(default_factory=lambda: GameRules.league(fatigue=FatigueRule.OFF))

    @field_validator('game_rules', mode='before')
    @classmethod
    def _game_rules_over_defaults(cls, value: Any) -> Any:
        """Any rule left out plays as new leagues do by default."""
        return value if isinstance(value, GameRules) else GameRules.from_request(value, GameKind.SEASON, base=GameRules.league())

    @property
    def is_mlb_schedule(self) -> bool:
        return self.schedule_source == 'mlb'

    @property
    def hard_minimum(self) -> int:
        """Slots every roster must fill: the 9 lineup spots, the rotation, and the bench and
        bullpen minimums. Anything past this up to `roster_size` is the drafter's choice."""
        return len(OFFENSE_POSITIONS) + self.num_starters + self.min_bench + self.min_bullpen

    @property
    def hard_cap(self) -> Optional[int]:
        """The cap picks can't go over: `pts_cap`, unless a luxury tax lets teams pay to exceed it."""
        return None if self.luxury_tax else self.pts_cap

    @property
    def is_draft(self) -> bool:
        return self.roster_mode == 'draft'

    @model_validator(mode='after')
    def _awards_in_order(self) -> 'LeagueSettings':
        self.awards = [award for award in get_args(LeagueAward) if award in self.awards]
        return self

    @model_validator(mode='after')
    def _pool_sources_in_order(self) -> 'LeagueSettings':
        # A SINGLE SOURCE THAT ISN'T IN THE LIST WAS SET AFTER IT, BY SOMETHING THAT ONLY KNOWS THE ONE
        is_replaced = 'pool_source' in self.model_fields_set and self.pool_source not in self.pool_sources
        chosen = [self.pool_source] if is_replaced or not self.pool_sources else self.pool_sources
        self.pool_sources = [source for source in ('BOT', 'WOTC', 'RELEASE') if source in chosen]
        self.pool_source = self.pool_sources[0]
        return self

    @model_validator(mode='after')
    def _brought_teams_need_a_set(self) -> 'LeagueSettings':
        if not self.is_draft and 'RELEASE' in self.pool_sources:
            raise ValueError("Teams can't be built from release cards, so a league without a draft needs a Bot or WOTC card pool")
        if not self.is_draft and self.one_card_per_player:
            raise ValueError("One card per player only applies to a draft")
        if not self.is_draft and self.luxury_tax:
            raise ValueError("A luxury tax only applies to a draft")
        return self

    @model_validator(mode='after')
    def _brought_team_rules_need_brought_teams(self) -> 'LeagueSettings':
        if self.is_draft and (self.team_overlap != 'allowed' or self.one_version_per_player):
            raise ValueError("Limits on repeated cards and players only apply to brought teams. A draft has one card per player instead")
        if self.is_draft and (self.bench_pts_multiplier, self.two_way_pts_multiplier) != (DEFAULT_BENCH_PTS_MULTIPLIER, DEFAULT_TWO_WAY_PTS_MULTIPLIER):
            raise ValueError("Bench and two-way points can only be changed for brought teams")
        return self

    @model_validator(mode='after')
    def _schedule_fits_league(self) -> 'LeagueSettings':
        if self.is_mlb_schedule:
            if not self.schedule_year:
                raise ValueError("Pick which MLB season's schedule to play")
            if self.team_count != MLB_CLUB_COUNT:
                raise ValueError(f"An MLB schedule needs {MLB_CLUB_COUNT} teams, one for each club")
            if self.divisions:
                raise ValueError("With an MLB schedule, divisions come from the clubs")
        elif self.schedule_year:
            raise ValueError("Only an MLB schedule has a season to pick")
        return self

    @model_validator(mode='after')
    def _divisions_are_usable(self) -> 'LeagueSettings':
        self.divisions = [name.strip() for name in self.divisions]
        if any(not name or len(name) > 20 for name in self.divisions):
            raise ValueError("Every division needs a name of 20 characters or fewer")
        if len({name.casefold() for name in self.divisions}) < len(self.divisions):
            raise ValueError("Every division needs its own name")
        if len(self.divisions) == 1:
            raise ValueError("A league needs at least 2 divisions, or none")
        if len(self.divisions) * 2 > self.team_count:
            raise ValueError("Every division needs at least 2 teams")
        return self

    @model_validator(mode='after')
    def _card_team_limit_fits(self) -> 'LeagueSettings':
        if self.card_team_limit != 'none' and self.is_draft:
            raise ValueError("Limiting each team to certain clubs' cards only works with brought teams")
        if self.card_team_limit == 'club' and not self.is_mlb_schedule:
            raise ValueError("Teams only have an MLB club to be limited to with an MLB schedule")
        return self

    @model_validator(mode='after')
    def _wotc_choices_need_wotc_cards(self) -> 'LeagueSettings':
        if 'WOTC' not in self.pool_sources:
            if self.player_filters.set_expansion or self.player_filters.edition:
                raise ValueError("Only WOTC cards can be limited to certain expansions or editions")
            self.wotc_sets = []
        elif len(self.pool_sources) > 1 and not self.wotc_sets:
            raise ValueError("Pick at least one WOTC set for the card pool")
        if set(self.wotc_sets) - set(WOTC_SETS):
            raise ValueError("WOTC only made the 2000 to 2005 sets")
        self.wotc_sets = [showdown_set for showdown_set in WOTC_SETS if showdown_set in self.wotc_sets]
        return self

    @model_validator(mode='after')
    def _small_samples_need_real_stats(self) -> 'LeagueSettings':
        if self.pool_sources == ['WOTC'] and self.player_filters.include_small_sample_size == ['false']:
            raise ValueError("WOTC cards have no real stats, so small sample sizes can't be left out")
        return self

    @model_validator(mode='after')
    def _luxury_tax_needs_cap(self) -> 'LeagueSettings':
        if self.luxury_tax and not self.pts_cap:
            raise ValueError("A luxury tax needs a points cap to tax teams over")
        return self

    @model_validator(mode='after')
    def _roster_fits_minimums(self) -> 'LeagueSettings':
        if self.hard_minimum > self.roster_size:
            raise ValueError(
                f"Roster size {self.roster_size} is smaller than the {self.hard_minimum} slots the lineup, "
                f"rotation, bench and bullpen minimums need"
            )
        return self
