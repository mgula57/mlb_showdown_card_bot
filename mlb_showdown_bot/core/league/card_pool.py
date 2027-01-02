"""Which cards a league plays with: where they come from, and the restrictions on top.

`PostgresDB`'s league pool queries take one of these, so the draft, the brought-team check and the
size checks all agree on what's in the pool.
"""

from dataclasses import dataclass, field
from typing import ClassVar, Optional

from ..card.team_builder.player_filters import filters_for_source
from ..card.team_builder.team import BOT_SETS, WOTC_SETS
from .settings import LeagueSettings, PoolSource


@dataclass(frozen=True)
class CardPoolPart:
    """The cards a pool takes from one source: `edition_ids`' for RELEASE, else every card of `showdown_sets`."""

    source: PoolSource
    showdown_sets: tuple[str, ...]  # OLDEST FIRST. MORE THAN ONE IS WOTC ONLY
    edition_ids: list[str]
    filters: dict  # JUST THE ONES THE SOURCE CAN ANSWER

    SETS_BY_SOURCE: ClassVar[dict[str, list[str]]] = {'BOT': BOT_SETS, 'WOTC': WOTC_SETS}

    @property
    def has_known_sets(self) -> bool:
        return set(self.showdown_sets) <= set(self.SETS_BY_SOURCE.get(self.source, self.showdown_sets))


@dataclass(frozen=True)
class LeagueCardPool:
    """Every card a league plays with, from any mix of card sources."""

    sources: tuple[PoolSource, ...]
    showdown_set: str  # OF THE BOT AND RELEASE CARDS, WHICH SHARE ONE. A WOTC-ONLY POOL'S IS ITS NEWEST
    wotc_sets: tuple[str, ...] = ()
    edition_ids: list[str] = field(default_factory=list)
    filters: dict = field(default_factory=dict)  # SAME KEYS AS A TEAM'S `player_filters`
    one_card_per_player: bool = False

    @classmethod
    def from_settings(cls, settings: LeagueSettings, showdown_set: str, edition_ids: Optional[list[str]] = None) -> 'LeagueCardPool':
        # LEAGUES FROM BEFORE `wotc_sets` ONLY HAVE THEIR SHOWDOWN SET
        wotc_sets = (tuple(settings.wotc_sets) or (showdown_set,)) if 'WOTC' in settings.pool_sources else ()
        return cls(
            sources=tuple(settings.pool_sources),
            showdown_set=wotc_sets[-1] if settings.pool_sources == ['WOTC'] else showdown_set,
            wotc_sets=wotc_sets,
            edition_ids=list(edition_ids or []),
            filters=settings.player_filters.as_filters(),
            one_card_per_player=settings.one_card_per_player,
        )

    @classmethod
    def from_league(cls, league: dict) -> 'LeagueCardPool':
        return cls.from_settings(LeagueSettings(**(league.get('settings') or {})), league.get('showdown_set') or '', league.get('edition_ids'))

    @property
    def parts(self) -> list[CardPoolPart]:
        return [
            CardPoolPart(
                source=source,
                showdown_sets=self.wotc_sets if source == 'WOTC' else (self.showdown_set,),
                edition_ids=self.edition_ids if source == 'RELEASE' else [],
                filters=filters_for_source(self.filters, source),
            )
            for source in self.sources
        ]

    @property
    def sets_by_source(self) -> dict[str, list[str]]:
        return {part.source: list(part.showdown_sets) for part in self.parts}
