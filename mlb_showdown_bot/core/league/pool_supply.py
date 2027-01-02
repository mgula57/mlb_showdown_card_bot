"""Whether a card pool can fill every roster in a league, position by position, before and during a draft.

A pool can have plenty of cards and still be short at catcher or starting pitcher. This weighs every
group of roster spots against the cards that could fill any of them, so a card that plays two positions is
only counted once (Hall's theorem: every spot can be filled exactly when no group of spots outnumbers its cards).
"""

from collections import Counter
from dataclasses import dataclass
from datetime import timedelta
from functools import cached_property
from itertools import chain, combinations
from typing import Callable, Iterable, Optional

from ..card.team_builder.autofill import OFFENSE_POSITIONS
from .card_pool import LeagueCardPool
from .draft import DraftBoard, DraftCard, DraftRoster
from .settings import LeagueSettings

# ROSTER SPOTS THAT TAKE A PARTICULAR KIND OF CARD. ANY HITTER FITS THE REST: FIRST BASE, DH AND THE BENCH
_FIELD_SPOTS = tuple(pos for pos in OFFENSE_POSITIONS if pos not in ('1B', 'DH'))
_HITTER, _STARTER, _RELIEVER = 'HITTER', 'STARTER', 'RELIEVER'
# A PICK PAST THE ROSTER'S MINIMUMS: A HITTER OR A RELIEVER, NEVER A STARTER
_DEPTH = 'DEPTH'


@dataclass(frozen=True)
class SpotSupply:
    """The cards there are for a group of roster spots, against how many the league needs."""

    spots: str      # "starting pitchers", "players at C"
    needed: int
    available: int


@dataclass(frozen=True)
class _SpotGroup:
    label: str
    filled_by: frozenset[str]   # A CARD THAT COVERS ANY OF THESE FILLS ONE OF THE GROUP'S SPOTS
    spots: frozenset[str]       # EVERY SPOT ONLY THOSE CARDS CAN FILL

    @classmethod
    def of(cls, label: str, *kinds: str) -> '_SpotGroup':
        spots = set(kinds)
        if _HITTER in spots:
            spots.update(_FIELD_SPOTS)
            if _RELIEVER in spots:
                spots.add(_DEPTH)
        return cls(label, frozenset(kinds), frozenset(spots))

    @classmethod
    def all(cls) -> list['_SpotGroup']:
        """Every group worth checking, the narrowest first."""
        pitchers = [('starting pitchers', (_STARTER,)), ('relievers', (_RELIEVER,)), ('pitchers', (_STARTER, _RELIEVER))]
        fields = chain.from_iterable(combinations(_FIELD_SPOTS, size) for size in range(1, len(_FIELD_SPOTS) + 1))
        hitters = [(f"players at {cls._joined(spots)}", spots) for spots in fields] + [('hitters', (_HITTER,))]
        # A TWO-WAY PLAYER WHO CAN ONLY GO ONCE COUNTS TOWARD BOTH, SO HITTERS AND PITCHERS CAN BE SHORT TOGETHER
        both = [(f"{label} and {pitcher_label}", kinds + pitcher) for label, kinds in hitters for pitcher_label, pitcher in pitchers]
        return [cls.of(label, *kinds) for label, kinds in [*pitchers, *hitters, *both]]

    @staticmethod
    def _joined(spots: tuple[str, ...]) -> str:
        return spots[0] if len(spots) == 1 else f"{', '.join(spots[:-1])} and {spots[-1]}"


_GROUPS = _SpotGroup.all()
# THE GROUPS A PERSON WOULD THINK OF, FOR SAYING WHERE A POOL IS THINNEST
_PLAIN_GROUPS = [_SpotGroup.of('starting pitchers', _STARTER), _SpotGroup.of('relievers', _RELIEVER), _SpotGroup.of('hitters', _HITTER),
                 *(_SpotGroup.of(f"players at {spot}", spot) for spot in _FIELD_SPOTS)]


class SpotDemand:
    """How many of each roster spot a league still has to fill."""

    def __init__(self, counts: Counter) -> None:
        self.counts = counts

    @classmethod
    def of_rosters(cls, rosters: Iterable[DraftRoster]) -> 'SpotDemand':
        counts: Counter = Counter()
        for roster in rosters:
            counts.update(spot if spot in _FIELD_SPOTS else _HITTER for spot in roster.open_field_positions)
            counts[_HITTER] += max(0, roster.settings.min_bench - roster.bench_count)
            counts[_STARTER] += len(roster.open_rotation_roles)
            counts[_RELIEVER] += max(0, roster.settings.min_bullpen - roster.bullpen_count)
            counts[_DEPTH] += max(0, roster.slack)
        return cls(counts)

    @classmethod
    def of_league(cls, settings: LeagueSettings, team_count: int) -> 'SpotDemand':
        """Every spot on `team_count` empty rosters."""
        return cls.of_rosters([DraftRoster(settings=settings)] * team_count)

    def needed(self, group: _SpotGroup) -> int:
        return sum(self.counts[spot] for spot in group.spots)


class PoolSupply:
    """How many of a pool's cards (or players, when each can only go once) can fill each mix of roster spots."""

    # A SPOT WITH FEWER THAN THIS MANY CARDS FOR EACH ONE NEEDED IS THIN
    THIN_RATIO = 1.5

    def __init__(self, counts: dict[frozenset[str], int]) -> None:
        self.counts = counts

    @classmethod
    def from_rows(cls, rows: Iterable[dict]) -> 'PoolSupply':
        """From `count_league_card_pool` rows: `card_count` cards (or players) that each cover all of `kinds`, which
        are written like "HITTER:2B,SS"."""
        counts: Counter = Counter()
        for row in rows:
            counts[cls.spots_covered(row['kinds'])] += row['card_count']
        return cls(counts)

    @classmethod
    def spots_covered(cls, kinds: Iterable[str]) -> frozenset[str]:
        return frozenset(chain.from_iterable(map(cls._spots_for_kind, kinds)))

    @staticmethod
    def _spots_for_kind(kind: str) -> set[str]:
        player_type, _, positions = kind.partition(':')
        card = DraftCard.from_row({
            'release_card_id': '', 'player_type': player_type,
            'positions_and_defense': dict.fromkeys(filter(None, positions.split(','))),
        })
        if card.is_pitcher:
            return {_STARTER if card.is_starter else _RELIEVER}
        return {_HITTER, *(spot for spot in _FIELD_SPOTS if card.can_play(spot))}

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    def available(self, group: _SpotGroup) -> int:
        """Cards that can fill at least one of the group's spots."""
        return sum(count for covered, count in self.counts.items() if covered & group.filled_by)

    def without(self, covered: frozenset[str]) -> 'PoolSupply':
        """What's left once a card covering these spots is gone."""
        return PoolSupply({**self.counts, covered: self.counts.get(covered, 0) - 1})

    def shortage(self, demand: SpotDemand, margin: int = 0) -> Optional[SpotSupply]:
        """The narrowest group of spots this can't fill with `margin` cards to spare, or None when it can fill them all."""
        for group in _GROUPS:
            needed = demand.needed(group)
            if needed and (available := self.available(group)) < needed + margin:
                return SpotSupply(spots=group.label, needed=needed, available=available)
        return None

    def thinnest(self, demand: SpotDemand) -> Optional[SpotSupply]:
        """The kind of spot with the fewest cards for each one needed."""
        supplies = [SpotSupply(group.label, demand.needed(group), self.available(group)) for group in _PLAIN_GROUPS]
        return min((supply for supply in supplies if supply.needed), key=lambda supply: supply.available / supply.needed, default=None)

    def problem(self, settings: LeagueSettings, team_count: int, one_card_per_player: bool) -> Optional[str]:
        """Why this can't fill `team_count` rosters, or None when it can."""
        needed = settings.roster_size * team_count
        teams = f"{team_count} team{'' if team_count == 1 else 's'} of {settings.roster_size} need{'s' if team_count == 1 else ''}"
        if self.total < needed:
            counted = 'players' if one_card_per_player else 'cards'
            return f"This card pool has {self.total} {counted}, but {teams} {needed}. Widen the card pool or shrink the rosters."
        shortage = self.shortage(SpotDemand.of_league(settings, team_count))
        if shortage:
            return f"This card pool has {shortage.available} {shortage.spots}, but {teams} {shortage.needed}. Widen the card pool or change the rosters."
        return None


class PoolReserve:
    """Keeps a draft's picks from leaving another team with no card for a spot it has to fill.

    Only matters once the pool is down to about what the teams need: `check_pool` makes sure a draft starts with enough,
    and stopping just the picks that would break that keeps it so. A pool that's short anyway (cards were taken out of it
    since) stops nothing."""

    # THE WHOLE POOL HARDLY CHANGES DURING A DRAFT, AND IT'S ONLY USED TO RULE OUT A SHORTAGE
    MAX_COUNT_AGE = timedelta(minutes=10)

    def __init__(self, db, card_pool: LeagueCardPool) -> None:
        self.db = db
        self.card_pool = card_pool

    def pick_check(self, board: DraftBoard, slot_id: str) -> Callable[[DraftCard, str], Optional[SpotSupply]]:
        """What the team's pick of a card for a roster position would leave short, or None when it's fine. Good for one pick."""
        demand, roster = SpotDemand.of_rosters(board.rosters.values()), board.rosters[slot_id]
        # EACH PICK TAKES ONE CARD FROM A GROUP AT MOST, SO USUALLY THE WHOLE POOL'S COUNT SETTLES IT
        whole_pool = PoolSupply.from_rows(self.db.count_league_card_pool(self.card_pool, max_age=self.MAX_COUNT_AGE))
        if whole_pool.shortage(demand, margin=len(board.picks) + 1) is None:
            return lambda card, slot: None
        left = self._left(board)
        if left.shortage(demand):
            return lambda card, slot: None

        shortages: dict[tuple[frozenset[str], str], Optional[SpotSupply]] = {}

        def check(card: DraftCard, slot: str) -> Optional[SpotSupply]:
            covered = self._covered_by_claim.get(self._claim(card))
            if covered is None:
                return None
            if (covered, slot) not in shortages:
                rosters = {**board.rosters, slot_id: roster.with_pick(slot, card)}
                shortages[covered, slot] = left.without(covered).shortage(SpotDemand.of_rosters(rosters.values()))
            return shortages[covered, slot]
        return check

    def move_shortage(self, board: DraftBoard, slot_id: str, positions: list[str]) -> Optional[SpotSupply]:
        """What moving a team's players into `positions` would leave short, by opening a spot the pool can't spare a card for."""
        left = self._left(board)
        if left.shortage(SpotDemand.of_rosters(board.rosters.values())):
            return None
        roster = board.rosters[slot_id]
        moved = DraftRoster(settings=roster.settings, positions=positions, cards=roster.cards)
        return left.shortage(SpotDemand.of_rosters({**board.rosters, slot_id: moved}.values()))

    def _claim(self, card: DraftCard) -> str:
        """The card as the pool's queries count it: its player, or the archived card behind it."""
        by_player = self.card_pool.one_card_per_player
        return card.claim(by_player) if by_player else card.source_card_id or card.release_card_id

    @cached_property
    def _covered_by_claim(self) -> dict[str, frozenset[str]]:
        return {row['claim']: PoolSupply.spots_covered(row['kinds']) for row in self.db.fetch_league_card_pool_claims(self.card_pool)}

    def _left(self, board: DraftBoard) -> PoolSupply:
        drafted = {self._claim(DraftCard.from_row(pick)) for pick in board.picks}
        return PoolSupply(Counter(covered for claim, covered in self._covered_by_claim.items() if claim not in drafted))
