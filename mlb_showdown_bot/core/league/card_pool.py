"""Which cards a league plays with: where they come from, and the restrictions on top.

`PostgresDB`'s league pool queries take one of these, so the draft, the brought-team check and the
size checks all agree on what's in the pool.
"""

from dataclasses import dataclass, field
from typing import ClassVar, Optional

from ..card.team_builder.team import BOT_SETS, WOTC_SETS
from .settings import LeagueSettings, PoolSource


@dataclass(frozen=True)
class LeagueCardPool:
    """`edition_ids` for a RELEASE pool; a BOT or WOTC pool is every card of `showdown_set`."""

    source: PoolSource
    showdown_set: str
    edition_ids: list[str] = field(default_factory=list)
    filters: dict = field(default_factory=dict)  # SAME KEYS AS A TEAM'S `player_filters`
    one_card_per_player: bool = False

    SETS_BY_SOURCE: ClassVar[dict[str, list[str]]] = {'BOT': BOT_SETS, 'WOTC': WOTC_SETS}

    @classmethod
    def from_settings(cls, settings: LeagueSettings, showdown_set: str, edition_ids: Optional[list[str]] = None) -> 'LeagueCardPool':
        return cls(
            source=settings.pool_source,
            showdown_set=showdown_set,
            edition_ids=list(edition_ids or []),
            filters=settings.player_filters.as_filters(),
            one_card_per_player=settings.one_card_per_player,
        )

    @classmethod
    def from_league(cls, league: dict) -> 'LeagueCardPool':
        return cls.from_settings(LeagueSettings(**(league.get('settings') or {})), league.get('showdown_set') or '', league.get('edition_ids'))
