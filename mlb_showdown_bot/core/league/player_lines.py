"""`league_player_season` rows as statlines, for every report that shows them."""

from typing import Iterable, Optional

from ..shared.player_position import PlayerType
from ..simulation.reporting import HITTER_CATEGORIES, PITCHER_CATEGORIES
from ..simulation.stats import SimStatLine, StatCategory, Stats


class LeaguePlayerLines:

    # ON TOP OF WHAT THE SEASON TABLES SHOW
    EXTRA_CATEGORIES = {PlayerType.HITTER: [StatCategory.HITS], PlayerType.PITCHER: [StatCategory.SO]}

    IDENTITY = ('card_id', 'card_source', 'player_id', 'player_type', 'name', 'card_year', 'card_team', 'points', 'command')

    @classmethod
    def identity(cls, row: dict) -> dict:
        """What a report needs to name a card and open it."""
        return {key: row[key] for key in cls.IDENTITY}

    @staticmethod
    def stats(row: dict) -> Stats:
        return Stats(
            id=row['card_id'], name=row['name'], player_type=PlayerType(row['player_type']), position=row.get('position'),
            points=row.get('points') or 0, command=row.get('command') or 0, totals=dict(row['totals']),
        )

    @classmethod
    def total(cls, rows: Iterable[dict]) -> Stats:
        """Several rows of one kind of player added up."""
        combined: Optional[Stats] = None
        for row in rows:
            if combined is None:
                combined = cls.stats(row)
            else:
                combined.merge_totals(row['totals'])
        return combined

    @classmethod
    def values(cls, stats: Stats, league: Optional[Stats] = None, weights: Optional[dict[str, float]] = None) -> dict[str, float]:
        """Every stat shown for a player, rates included. OPS+ and wRC+ need the league's totals, and are left out without them."""
        categories = [*(HITTER_CATEGORIES if stats.player_type == PlayerType.HITTER else PITCHER_CATEGORIES), *cls.EXTRA_CATEGORIES[stats.player_type]]
        if league is None:
            categories = [category for category in categories if category not in (StatCategory.OPS_PLUS, StatCategory.wRC_PLUS)]
        return SimStatLine.build(stats, categories, league_stats=league, woba_weights=weights or {}).stats
