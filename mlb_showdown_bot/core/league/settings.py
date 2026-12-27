from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..card.team_builder.autofill import OFFENSE_POSITIONS
from ..card.team_builder.team import MAX_STARTERS


class LuxuryTax(BaseModel):
    """Turns the league's points cap into a soft cap: picks may go over it, and every team pays
    `buy_in` plus a tax on the points it ends up over the cap. The cost formula lives in the
    frontend (`luxuryTaxCost` in components/leagues/draft/draftView.ts)."""

    buy_in: int = Field(default=50, ge=0)
    type: Literal['linear', 'exponential'] = 'linear'


PoolSource = Literal['RELEASE', 'BOT', 'WOTC']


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

    team_count: int = Field(default=8, ge=2, le=12)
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
    # RELEASE = THE LEAGUE'S EDITIONS; BOT / WOTC = EVERY CARD OF THE LEAGUE'S SHOWDOWN SET
    pool_source: PoolSource = 'RELEASE'
    player_filters: LeaguePlayerFilters = Field(default_factory=LeaguePlayerFilters)
    # DRAFTING ANY OF A PLAYER'S CARDS TAKES ALL OF THEM (EVERY YEAR, HITTING AND PITCHING)
    one_card_per_player: bool = False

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
    def _brought_teams_need_a_set(self) -> 'LeagueSettings':
        if not self.is_draft and self.pool_source == 'RELEASE':
            raise ValueError("Teams can't be built from release cards, so a league without a draft needs a Bot or WOTC card pool")
        if not self.is_draft and self.one_card_per_player:
            raise ValueError("One card per player only applies to a draft")
        if not self.is_draft and self.luxury_tax:
            raise ValueError("A luxury tax only applies to a draft")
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
