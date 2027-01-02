"""League draft: snake order, roster fit, the bot drafter, and the orchestrator that records picks.

A league draft is a snake draft of `roster_size` rounds. Every pick lands straight on the
manager's `user_teams` roster in a concrete roster position, so the team is a normal team-builder
team the moment the draft ends. The server is the only judge of whose turn it is and whether a
card fits: clients just poll the board and submit a card id.
"""

import random
from collections import Counter
from dataclasses import dataclass, field
from functools import cached_property
from itertools import islice
from typing import Callable, Collection, Optional

from ..card.team_builder.autofill import OFFENSE_POSITIONS
from ..card.team_builder.team import ROTATION_ROLES
from ..shared.player_position import Position, PositionSlot
from .card_pool import LeagueCardPool
from .cpu_clubs import CpuClubs
from .settings import LeagueSettings


class DraftError(Exception):
    """A pick the rules don't allow. The message is safe to show the drafter."""


class DraftConflict(Exception):
    """The board moved between reading it and writing the pick - someone else picked first.
    The client should re-read the board and try again."""


# ---------------------------------------------------------------------------
# MARK: - ORDER
# ---------------------------------------------------------------------------

class SnakeOrder:
    """Pick order for a snake draft: slot 0 → T-1 in odd rounds, T-1 → 0 in even rounds.
    Picks are 1-based, slots 0-based."""

    def __init__(self, team_count: int, rounds: int) -> None:
        self.team_count = team_count
        self.rounds = rounds

    @property
    def total_picks(self) -> int:
        return self.team_count * self.rounds

    def round_for_pick(self, overall_pick: int) -> int:
        return (overall_pick - 1) // self.team_count + 1

    def slot_for_pick(self, overall_pick: int) -> int:
        index = (overall_pick - 1) % self.team_count
        return index if self.round_for_pick(overall_pick) % 2 == 1 else self.team_count - 1 - index

    def upcoming(self, from_pick: int, count: int) -> list[tuple[int, int]]:
        """`(overall_pick, slot)` for the next `count` picks starting at `from_pick`."""
        last = min(self.total_picks, from_pick + count - 1)
        return [(pick, self.slot_for_pick(pick)) for pick in range(from_pick, last + 1)]


# ---------------------------------------------------------------------------
# MARK: - CARDS AND ROSTERS
# ---------------------------------------------------------------------------

# Scarcest defensive spots first, so a card that can play several fills the one that's
# hardest to cover. DH comes after every field spot.
_FIELD_FILL_ORDER = ['C', 'SS', '2B', 'CF', '3B', 'LF', 'RF', '1B']
_BULLPEN_POSITIONS = ('RP', 'CL')


# Card positions that can man each lineup spot - the same rule the sim uses.
_FIELD_VALID_POSITIONS: dict[str, frozenset[Position]] = {
    pos: frozenset(PositionSlot('CA' if pos == 'C' else pos).valid_positions) for pos in OFFENSE_POSITIONS
}


@dataclass
class DraftCard:
    """The fields the draft reads off a pool card (a `_LEAGUE_DRAFT_CARD_COLUMNS` row)."""

    release_card_id: str  # THE CARD'S ID IN ITS POOL: A RELEASE CARD ID, OR A BOT / WOTC CARD ID
    source_card_id: Optional[str]
    name: str
    points: float
    is_pitcher: bool
    positions: set[Position]
    is_small_sample: bool = False
    player_id: Optional[str] = None  # BREF ID - TIES A TWO-WAY PLAYER'S HITTING AND PITCHING CARDS
    card_source: Optional[str] = None  # ONLY ON CARDS READ FROM THE POOL

    @classmethod
    def from_row(cls, row: dict) -> 'DraftCard':
        positions: set[Position] = set()
        for key in (row.get('positions_and_defense') or {}):
            try:
                positions.add(Position(key))
            except ValueError:
                continue
        return cls(
            release_card_id=str(row['release_card_id']),
            source_card_id=row.get('source_card_id'),
            name=row.get('name') or '',
            points=float(row.get('points') or 0),
            is_pitcher=(row.get('player_type') or '').upper() == 'PITCHER',
            positions=positions,
            is_small_sample=bool(row.get('is_small_sample_size')),
            player_id=row.get('bref_id'),
            card_source=row.get('card_source'),
        )

    @property
    def is_starter(self) -> bool:
        return self.is_pitcher and Position.SP in self.positions

    def claim(self, one_card_per_player: bool) -> str:
        """What drafting this card uses up: the card, or the whole player under `one_card_per_player`."""
        return self.player_id if one_card_per_player and self.player_id else self.release_card_id

    def is_same_card(self, other: 'DraftCard', one_card_per_player: bool = False) -> bool:
        """Whether drafting one takes the other too: the same archived card (it can sit in several
        editions), or under `one_card_per_player` any card of the same player."""
        return (
            self.claim(one_card_per_player) == other.claim(one_card_per_player)
            or (self.source_card_id is not None and self.source_card_id == other.source_card_id)
        )

    def can_play(self, field_position: str) -> bool:
        """Whether this hitter's card covers a lineup spot. The auto-drafter fills needs with these."""
        return not self.is_pitcher and bool(self.positions & _FIELD_VALID_POSITIONS[field_position])

    def can_be_placed(self, field_position: str) -> bool:
        """Whether a drafter may put this hitter in a lineup spot: one his card covers, or first
        base, which any hitter may play out of position (fielding -1, or -2 with no position)."""
        return self.can_play(field_position) or (field_position == '1B' and not self.is_pitcher)


class PricedPool:
    """Pool cards sorted cheapest first. Sorting is most of the work of estimating a roster's cost, so a
    caller making many estimates off one pool builds this once and passes it to each."""

    def __init__(self, cards: list[DraftCard], bench_pts_multiplier: float) -> None:
        self.cards = cards
        self.bench_pts_multiplier = bench_pts_multiplier

    @cached_property
    def by_points(self) -> list[DraftCard]:
        return sorted(self.cards, key=lambda c: c.points)

    @cached_property
    def by_depth_cost(self) -> list[DraftCard]:
        """With hitters at the bench discount."""
        return sorted(self.cards, key=self.depth_cost)

    def depth_cost(self, card: DraftCard) -> float:
        return card.points if card.is_pitcher else card.points * self.bench_pts_multiplier


@dataclass
class DraftRoster:
    """One team's roster as the draft sees it: which roster positions are filled.

    Hard needs are the 9 lineup spots, the rotation, and the bench/bullpen minimums. Every pick
    either fills one, or (only while there are more picks left than needs) adds depth on the
    bench or in the bullpen.

    `cards` runs parallel to `positions`. A card counts toward the team's points (and the cap) at
    a discount on the bench, and a two-way player's pitching card counts at a discount when the
    team also has his hitting card."""

    settings: LeagueSettings
    positions: list[str] = field(default_factory=list)
    cards: list[DraftCard] = field(default_factory=list)

    def card_points(self, card: DraftCard, position: str, is_two_way_pitcher: bool = False) -> float:
        """What `card` counts for in `position`."""
        points = card.points * (self.settings.bench_pts_multiplier if position == 'BE' else 1.0)
        return points * (self.settings.two_way_pts_multiplier if is_two_way_pitcher else 1.0)

    @property
    def slot_points(self) -> list[float]:
        """What each card counts for, in roster order."""
        hitter_ids = {card.player_id for card in self.cards if not card.is_pitcher and card.player_id is not None}
        return [
            self.card_points(card, position, card.is_pitcher and card.player_id in hitter_ids)
            for position, card in zip(self.positions, self.cards)
        ]

    @property
    def points(self) -> float:
        return sum(self.slot_points)

    @property
    def picks_left(self) -> int:
        return self.settings.roster_size - len(self.positions)

    @property
    def open_field_positions(self) -> list[str]:
        return [pos for pos in OFFENSE_POSITIONS if pos not in self.positions]

    @property
    def open_rotation_roles(self) -> list[str]:
        return [role for role in ROTATION_ROLES[:self.settings.num_starters] if role not in self.positions]

    @property
    def bullpen_count(self) -> int:
        return sum(1 for pos in self.positions if pos in _BULLPEN_POSITIONS)

    @property
    def bench_count(self) -> int:
        return self.positions.count('BE')

    @property
    def hard_needs(self) -> int:
        return (
            len(self.open_field_positions)
            + len(self.open_rotation_roles)
            + max(0, self.settings.min_bullpen - self.bullpen_count)
            + max(0, self.settings.min_bench - self.bench_count)
        )

    @property
    def slack(self) -> int:
        """Picks left beyond what the hard needs still require."""
        return self.picks_left - self.hard_needs

    def _need_and_depth_slot(self, card: DraftCard) -> tuple[Optional[str], Optional[str]]:
        """The roster position `card` would fill as a hard need (or None), and the depth position
        it could take instead once needs are covered (or None if it has none)."""
        if card.is_pitcher:
            if card.is_starter:
                # Starters only ever fill rotation roles - the bullpen is relievers and closers.
                open_roles = self.open_rotation_roles
                return (open_roles[0] if open_roles else None), None
            return ('RP' if self.bullpen_count < self.settings.min_bullpen else None), 'RP'
        open_field = self.open_field_positions
        for pos in _FIELD_FILL_ORDER:
            if pos in open_field and card.can_play(pos):
                return pos, 'BE'
        if 'DH' in open_field:
            return 'DH', 'BE'
        return ('BE' if self.bench_count < self.settings.min_bench else None), 'BE'

    def slot_for(self, card: DraftCard) -> Optional[str]:
        """Roster position `card` takes if drafted now, or None if it doesn't fit."""
        if self.picks_left <= 0:
            return None
        need, depth = self._need_and_depth_slot(card)
        if need:
            return need
        return depth if depth and self.slack > 0 else None

    def legal_slots(self, card: DraftCard) -> list[str]:
        """Every roster position the drafter may choose for `card` now: an open spot it can
        play, or a bench/bullpen spot while under the minimum or with picks to spare."""
        if self.picks_left <= 0:
            return []
        if card.is_starter:
            return self.open_rotation_roles
        if card.is_pitcher:
            return ['RP'] if self.bullpen_count < self.settings.min_bullpen or self.slack > 0 else []
        slots = [pos for pos in self.open_field_positions if card.can_be_placed(pos)]
        if self.bench_count < self.settings.min_bench or self.slack > 0:
            slots.append('BE')
        return slots

    def fills_need(self, card: DraftCard) -> bool:
        return self._need_and_depth_slot(card)[0] is not None

    def fallback_slot(self, card: DraftCard, is_other_kind_left: bool) -> Optional[str]:
        """Where `card` goes when nothing left in the pool fits this roster (e.g. no catchers
        remain): the first open lineup or rotation spot of its kind, played out of position. Those
        come before the bench and bullpen, since a season can't start with one empty. None when the spots still
        open are for the other kind of card (hitter or pitcher) and the pool has some (`is_other_kind_left`).
        Without any, this one covers them, so a thin pool never deadlocks the draft."""
        if self.picks_left <= 0:
            return None
        own, other = self.open_field_positions, self.open_rotation_roles
        if card.is_pitcher:
            own, other = other, own
        if own:
            return own[0]
        if other:
            return None if is_other_kind_left else other[0]
        return 'RP' if card.is_pitcher else 'BE'

    @staticmethod
    def can_fill(slot: str, card: DraftCard) -> bool:
        """Whether `card` belongs in `slot`, taken or not, without playing out of position."""
        if slot in OFFENSE_POSITIONS:
            return card.can_play(slot)
        if slot == 'BE':
            return not card.is_pitcher
        return card.is_pitcher and card.is_starter == (slot in ROTATION_ROLES)

    def with_pick(self, slot: str, card: DraftCard) -> 'DraftRoster':
        """This roster as it would stand after drafting `card` into `slot`."""
        return DraftRoster(settings=self.settings, positions=self.positions + [slot], cards=self.cards + [card])

    def add(self, slot: str, card: DraftCard) -> None:
        self.positions.append(slot)
        self.cards.append(card)

    def cheapest_fill(self, pool: list['DraftCard'] | PricedPool, exclude: Optional[DraftCard] = None, competitors: int = 0) -> tuple[float, set[str]]:
        """Lowest points it would take to fill out the roster from `pool` - every remaining hard
        need (greedy, scarcest lineup spot first) plus the depth picks after them - and what that
        fill uses up (`DraftCard.claim`). A need nothing left in
        the pool can fill costs 0 - it'll be filled out of position.

        `competitors` > 0 assumes that many other teams take the cheapest fitting card ahead of
        this one for each need, so the estimate holds up while rival teams drain the bargains."""
        # Each need draws from the pool cheapest first, priced in the spot it fills: a hitter
        # on the bench counts at the bench discount
        by_player = self.settings.one_card_per_player
        priced = pool if isinstance(pool, PricedPool) else PricedPool(pool, self.settings.bench_pts_multiplier)
        full_price = (lambda: priced.by_points, lambda c: c.points)
        bench_price = (lambda: priced.by_depth_cost, priced.depth_cost)
        needs: list[tuple[Callable[[DraftCard], bool], tuple[Callable[[], list[DraftCard]], Callable[[DraftCard], float]]]] = [
            ((lambda c, pos=pos: c.can_play(pos)), full_price) for pos in _FIELD_FILL_ORDER + ['DH'] if pos in self.open_field_positions
        ]
        needs += [(lambda c: c.is_starter, full_price)] * len(self.open_rotation_roles)
        needs += [(lambda c: c.is_pitcher and not c.is_starter, full_price)] * max(0, self.settings.min_bullpen - self.bullpen_count)
        needs += [(lambda c: not c.is_pitcher, bench_price)] * max(0, self.settings.min_bench - self.bench_count)
        # Every roster still drafts all the way to roster_size, so the depth picks past the hard
        # needs cost points too (bench or bullpen - anything but a starter)
        needs += [(lambda c: not c.is_starter, bench_price)] * max(0, self.slack)

        used: set[str] = set()
        taken_by_others = {exclude.claim(by_player)} if exclude else set()

        def fitting_cards(matches: Callable[[DraftCard], bool], ordered: list[DraftCard]):
            return (c for c in ordered if matches(c) and c.claim(by_player) not in used and c.claim(by_player) not in taken_by_others)

        cost = 0.0
        previous_need, fitting = None, iter(())
        for need in needs:
            matches, (ordered_cards, cost_of) = need
            # The next need of the same kind carries on where the last stopped: whatever it passed is still gone
            if need is not previous_need:
                previous_need, fitting = need, fitting_cards(matches, ordered_cards())
            for _ in range(competitors):
                rival_pick = next(fitting, None)
                if rival_pick is not None:
                    taken_by_others.add(rival_pick.claim(by_player))
            card = next(fitting, None)
            if card is not None:
                used.add(card.claim(by_player))
                cost += cost_of(card)
        return cost, used

    def rejection_reason(self, card: DraftCard) -> str:
        if self.picks_left <= 0:
            return "Your roster is full."
        if card.is_starter:
            return "Your rotation is full."
        if self.slack <= 0:
            return "Your remaining picks are needed for open lineup, rotation, bench or bullpen spots."
        return "That card doesn't fit any open spot on your roster."


# ---------------------------------------------------------------------------
# MARK: - BOT
# ---------------------------------------------------------------------------

class LeagueDraftBot:
    """Picks for bot seats, and for a human seat the commissioner auto-picks for.

    Best available by points, nudged by need: a pick that only adds depth is discounted, a
    small-sample card is discounted unless it's headed for the bench, and a lineup spot few
    remaining cards can play gets a boost. The final choice is a weighted draw from the top few
    so bots don't all draft identically."""

    DEPTH_DISCOUNT = 0.6
    BENCH_DISCOUNT = 0.75
    SMALL_SAMPLE_DISCOUNT = 0.85
    SCARCITY_BOOST = 1.15
    TOP_CHOICE_WEIGHTS = (0.6, 0.25, 0.15)

    def __init__(self, rng: random.Random) -> None:
        self.rng = rng

    def choose(self, roster: DraftRoster, pool: list[DraftCard], team_count: int, pts_cap: Optional[int] = None,
               leaves_enough: Callable[[DraftCard, str], bool] = lambda card, slot: True) -> Optional[tuple[DraftCard, str]]:
        """The `(card, roster_position)` to draft, or None if the pool is empty. `leaves_enough` is whether a pick
        leaves the other teams the cards they need (`PoolReserve`)."""
        # Lineup spots so few remaining cards can play that every team can't get one
        scarce = {pos for pos in roster.open_field_positions if pos != 'DH' and sum(1 for c in pool if c.can_play(pos)) <= team_count}
        reserve_cache: dict[str, tuple[float, set[str]]] = {}
        # Where a card goes depends only on its positions, so it's worked out once per kind of card
        slots: dict[tuple[bool, frozenset[Position]], tuple[Optional[str], bool]] = {}
        scored: list[tuple[float, DraftCard, str]] = []
        for card in pool:
            kind = (card.is_pitcher, frozenset(card.positions))
            if kind not in slots:
                slots[kind] = (roster.slot_for(card), roster.fills_need(card))
            slot, fills_need = slots[kind]
            if slot is not None:
                scored.append((self._score(card, slot, fills_need, scarce), card, slot))
        scored.sort(key=lambda entry: entry[0], reverse=True)

        # Best first, so the cap (the slow check) is only worked out until enough cards fit under it
        priced_pool = PricedPool(pool, roster.settings.bench_pts_multiplier)
        spent, player_ids = roster.points, {card.player_id for card in roster.cards}

        def fits_cap(card: DraftCard, slot: str) -> bool:
            if pts_cap and slot in reserve_cache and card.player_id not in player_ids:
                # Clearly over: skip the full check, which adds up the whole roster again
                reserve, used = reserve_cache[slot]
                if (card.claim(roster.settings.one_card_per_player) not in used
                        and spent + roster.card_points(card, slot) + reserve > pts_cap + 0.01):
                    return False
            return LeagueDraft.fits_points_cap(roster, card, slot, priced_pool, pts_cap, reserve_cache, competitors=team_count - 1)

        top = list(islice((entry for entry in scored if leaves_enough(entry[1], entry[2]) and fits_cap(entry[1], entry[2])), len(self.TOP_CHOICE_WEIGHTS)))

        if not top:
            # Nothing fits (a thin pool, or nothing affordable under the cap): take the best card, or the
            # cheapest when a cap is what's in the way.
            # Only out of position when no card at all fits a spot the roster still has to fill.
            fallbacks = [(card, slot) for _, card, slot in scored]
            fallbacks = [entry for entry in fallbacks if leaves_enough(*entry)] or fallbacks
            if not fallbacks:
                kinds_left = {card.is_pitcher for card in pool}
                fallbacks = [(card, roster.fallback_slot(card, is_other_kind_left=(not card.is_pitcher) in kinds_left)) for card in pool]
            fallbacks = [(card, slot) for card, slot in fallbacks if slot is not None]
            if not fallbacks:
                return None
            return min(fallbacks, key=lambda entry: entry[0].points) if pts_cap else max(fallbacks, key=lambda entry: entry[0].points)

        _, card, slot = self.rng.choices(top, weights=self.TOP_CHOICE_WEIGHTS[:len(top)])[0]
        return card, slot

    @staticmethod
    def swap_for_cheaper(roster: DraftRoster, pool: list[DraftCard], pts_cap: int) -> Optional[DraftCard]:
        """Trade one card of a finished roster that's over the cap for a cheaper one in the same spot: whichever
        swap lands closest under the cap, or saves the most if none gets there. Returns the card brought in,
        or None if nothing in the pool is cheaper."""
        spent = roster.points
        best: Optional[tuple[tuple[bool, float], int, DraftCard]] = None
        for index, (slot, card) in enumerate(zip(roster.positions, roster.cards)):
            for other in pool:
                saved = roster.card_points(card, slot) - roster.card_points(other, slot)
                if saved <= 0 or not roster.can_fill(slot, other):
                    continue
                after = spent - saved
                rank = (True, after) if after <= pts_cap else (False, -after)
                if best is None or rank > best[0]:
                    best = (rank, index, other)
        if best is None:
            return None
        _, index, other = best
        roster.cards[index] = other
        return other

    def _score(self, card: DraftCard, slot: str, fills_need: bool, scarce: set[str]) -> float:
        score = card.points
        if not fills_need:
            score *= self.DEPTH_DISCOUNT
        if slot == 'BE':
            score *= self.BENCH_DISCOUNT
        elif card.is_small_sample:
            score *= self.SMALL_SAMPLE_DISCOUNT
        if slot in scarce:
            score *= self.SCARCITY_BOOST
        return score


# ---------------------------------------------------------------------------
# MARK: - ORCHESTRATOR
# ---------------------------------------------------------------------------

@dataclass
class DraftBoard:
    """The draft as read from the DB at one moment."""

    order: SnakeOrder
    teams: list[dict]                  # league_team rows, in draft-slot order
    picks: list[dict]                  # league_draft_pick rows, in pick order
    rosters: dict[str, DraftRoster]    # slot_id -> roster
    one_card_per_player: bool = False

    @property
    def next_pick(self) -> int:
        return len(self.picks) + 1

    @property
    def is_complete(self) -> bool:
        return len(self.picks) >= self.order.total_picks

    @property
    def on_the_clock(self) -> Optional[dict]:
        if self.is_complete:
            return None
        return self.teams[self.order.slot_for_pick(self.next_pick)]

    def pick_taking(self, card: DraftCard) -> Optional[dict]:
        """The pick that already took `card` (or, under `one_card_per_player`, its player), if any."""
        return next((pick for pick in self.picks if DraftCard.from_row(pick).is_same_card(card, self.one_card_per_player)), None)


class LeagueDraft:
    """Runs one league season's draft against the DB: starting it, validating and recording
    picks, and making bot picks until a human is on the clock."""

    def __init__(self, db, league: dict, season: dict) -> None:
        from .rules import LeagueRules  # IMPORTS DraftError FROM HERE, THROUGH THE ALIGNMENT

        self.db = db
        self.league = LeagueRules.in_season(league, season)
        self.season = season
        self.settings = LeagueSettings(**(self.league.get('settings') or {}))
        self.card_pool = LeagueCardPool.from_league(self.league)

    @cached_property
    def reserve(self) -> 'PoolReserve':
        from .pool_supply import PoolReserve  # IMPORTS DraftCard FROM HERE

        return PoolReserve(self.db, self.card_pool)

    @staticmethod
    def is_cpu_seat(team: dict) -> bool:
        """Whether the CPU picks for this team: it has no manager, or its manager handed it over."""
        return not team.get('user_id') or bool(team.get('is_cpu_controlled'))

    # MARK: Start

    @staticmethod
    def start(db, league: dict, league_slots: list[dict], season_number: int, manual_order: Optional[list[str]] = None) -> str:
        """Create season `season_number` in the `drafting` state: set each league slot's place in
        the order (random, or `manual_order` as a list of slot ids) and give each an empty league team.
        With the `cpu_fill` setting, CPU teams first take the seats nobody joined (after everyone
        in a manual order). Returns the season id."""
        from .alignment import LeagueAlignment  # IMPORTS DraftError FROM HERE
        from .rules import LeagueRules

        settings = LeagueSettings(**(league.get('settings') or {}))
        if not settings.is_draft:
            raise DraftError("Managers bring their own teams to this league, so there's no draft.")
        open_seats = LeagueDraft.open_cpu_seats(league, settings, league_slots)
        team_count = len(league_slots) + open_seats

        seed = random.SystemRandom().getrandbits(62)
        if manual_order and sorted(manual_order) != sorted(m['slot_id'] for m in league_slots):
            raise DraftError("The draft order must list every team exactly once.")

        LeagueDraft.check_pool(db, LeagueCardPool.from_league(league), settings, team_count)

        placements = LeagueAlignment(settings).place(league_slots, open_seats, random.Random(seed))
        # ONLY ONCE NOTHING ELSE CAN STOP THE DRAFT, SO A FAILED START LEAVES THE SEATS OPEN
        if open_seats:
            league_slots = league_slots + LeagueDraft._add_cpu_slots(db, league, league_slots, open_seats, settings.team_count, random.Random(seed))
        slot_ids = [m['slot_id'] for m in league_slots]
        db.place_league_slots(dict(zip(slot_ids, placements)))
        if manual_order:
            ordered = list(manual_order) + [slot_id for slot_id in slot_ids if slot_id not in manual_order]
        else:
            ordered = slot_ids[:]
            random.Random(seed).shuffle(ordered)

        slots_by_id = {m['slot_id']: m for m in league_slots}
        identities = LeagueDraft._team_identities([slots_by_id[slot_id] for slot_id in ordered])
        teams = {
            slot_id: {
                'user_id': slots_by_id[slot_id].get('user_id'),
                **identities[slot],
                **LeagueDraft.team_rules(league, settings),
            }
            for slot, slot_id in enumerate(ordered)
        }
        season_id = db.start_league_season(
            league_id=league['league_id'],
            season_number=season_number,
            status='drafting',
            draft_slots={slot_id: slot for slot, slot_id in enumerate(ordered)},
            teams=teams,
            seed=seed,
            rules=LeagueRules.snapshot(league),
        )
        if season_id is None:
            raise DraftConflict(f"Season {season_number} has already started, or the rules just changed. Refresh and try again.")
        return season_id

    @staticmethod
    def team_rules(league: dict, settings: LeagueSettings) -> dict:
        """The `user_teams` columns every team in the league gets from its settings."""
        return {
            'showdown_set': league['showdown_set'],
            'pts_limit': settings.pts_cap,
            'roster_size': settings.roster_size,
            'min_bench': settings.min_bench,
            'min_bullpen': settings.min_bullpen,
            'num_starters': settings.num_starters,
            'bench_pts_multiplier': settings.bench_pts_multiplier,
        }

    @staticmethod
    def open_cpu_seats(league: dict, settings: LeagueSettings, league_slots: list[dict]) -> int:
        """Seats CPU teams take when a season starts. Raises DraftError if the league's teams would be
        too few or too many to start."""
        # SLOTS ARE FIXED ONCE THE FIRST SEASON STARTS, SO LATER SEASONS HAVE NO SEATS TO FILL
        is_filling = settings.cpu_fill and league.get('status') == 'open'
        open_seats = max(0, settings.team_count - len(league_slots)) if is_filling else 0
        if len(league_slots) + open_seats < 2:
            raise DraftError(f"A league needs at least 2 teams to {'draft' if settings.is_draft else 'start'}.")
        if len(league_slots) > settings.team_count:
            raise DraftError(f"This league is set to {settings.team_count} teams but has {len(league_slots)}.")
        return open_seats

    @staticmethod
    def check_pool(db, card_pool: LeagueCardPool, settings: LeagueSettings, team_count: int) -> None:
        """Raise DraftError unless the card pool can fill every spot on `team_count` rosters, under the cap if there is one."""
        from .pool_supply import PoolSupply  # IMPORTS DraftCard FROM HERE

        problem = PoolSupply.from_rows(db.count_league_card_pool(card_pool)).problem(settings, team_count, card_pool.one_card_per_player)
        if problem:
            raise DraftError(problem)
        if settings.hard_cap:
            pool = [DraftCard.from_row(row) for row in db.fetch_league_card_pool(None, card_pool)]
            minimum = LeagueDraft.minimum_points_per_team(pool, settings, team_count)
            if minimum > settings.hard_cap:
                raise DraftError(
                    f"The {settings.pts_cap}-point cap is too low for this card pool: {team_count} full rosters "
                    f"need at least {round(minimum)} points each. Raise the cap or widen the card pool."
                )

    @staticmethod
    def _add_cpu_slots(db, league: dict, league_slots: list[dict], count: int, max_slots: int, rng: random.Random) -> list[dict]:
        """Seat `count` CPU teams, each named for its club, and return them as league slot rows."""
        clubs = CpuClubs.pick(count, taken_names=[m['display_name'] for m in league_slots], rng=rng)
        slot_ids = db.add_league_slots(league['league_id'], [(None, club.name) for club in clubs], max_slots=max_slots)
        if slot_ids is None:
            raise DraftConflict("Someone just took a seat, or the draft already started. Refresh and try again.")
        return [{'slot_id': slot_id, 'user_id': None, 'display_name': club.name} for slot_id, club in zip(slot_ids, clubs)]

    @staticmethod
    def minimum_points_per_team(pool: list[DraftCard], settings: LeagueSettings, team_count: int) -> float:
        """Rough floor on what the priciest of `team_count` rosters costs if every team drafts as
        cheaply as possible: teams fill one after another from what's left, so later teams pay
        for the bargains earlier teams took."""
        remaining = list(pool)
        worst = 0.0
        for _ in range(team_count):
            cost, used = DraftRoster(settings=settings).cheapest_fill(remaining)
            worst = max(worst, cost)
            remaining = [card for card in remaining if card.claim(settings.one_card_per_player) not in used]
        return worst

    # STARTING (PRIMARY, SECONDARY) COLORS, ONE PAIR PER DRAFT SLOT - OWNERS CAN CHANGE THEIRS
    TEAM_COLORS = [
        ('rgb(12,35,64)', 'rgb(232,92,38)'), ('rgb(134,38,51)', 'rgb(255,255,255)'), ('rgb(0,90,60)', 'rgb(255,199,44)'),
        ('rgb(38,38,38)', 'rgb(253,90,30)'), ('rgb(0,45,114)', 'rgb(225,37,49)'), ('rgb(95,37,159)', 'rgb(255,255,255)'),
        ('rgb(0,116,129)', 'rgb(255,255,255)'), ('rgb(180,32,40)', 'rgb(20,30,60)'), ('rgb(0,51,102)', 'rgb(196,206,212)'),
        ('rgb(39,37,31)', 'rgb(253,184,39)'), ('rgb(0,48,135)', 'rgb(255,255,255)'), ('rgb(196,30,58)', 'rgb(255,255,255)'),
    ]

    @staticmethod
    def _team_identities(league_slots: list[dict]) -> list[dict]:
        """Starting name, abbreviation and colors for each slot's team, in draft-slot order: a CPU
        team's are its club's (just its name, if it's not one of ours), a manager's come from their display name and
        slot (numbered from their second team on)."""
        clubs = [None if m.get('user_id') else CpuClubs.by_name(m['display_name']) for m in league_slots]
        abbreviations = LeagueDraft._unique_abbreviations([
            club.abbreviation if club else m['display_name'] for m, club in zip(league_slots, clubs)
        ])
        identities = []
        teams_named: Counter = Counter()
        for slot, (league_slot, club, abbreviation) in enumerate(zip(league_slots, clubs, abbreviations)):
            primary, secondary = (
                (club.primary_color, club.secondary_color) if club
                else LeagueDraft.TEAM_COLORS[slot % len(LeagueDraft.TEAM_COLORS)]
            )
            manager = league_slot['display_name']
            teams_named[manager] += 1
            identities.append({
                'name': manager if not league_slot.get('user_id') else f"{manager}'s Team{f' {teams_named[manager]}' if teams_named[manager] > 1 else ''}",
                'abbreviation': abbreviation,
                'primary_color': primary,
                'secondary_color': secondary,
            })
        return identities

    @staticmethod
    def _unique_abbreviations(names: list[str], max_letters: int = 3) -> list[str]:
        """A distinct 2-4 character abbreviation per team - the season's schedule and stats key
        teams by it, so two teams can never share one."""
        taken: set[str] = set()
        abbreviations = []
        for name in names:
            letters = ''.join(ch for ch in name.upper() if ch.isalnum())
            base = letters[:max_letters] if len(letters) >= 2 else 'TM'
            abbreviation, n = base, 2
            while abbreviation in taken:
                abbreviation = f"{base[:3]}{n}"
                n += 1
            taken.add(abbreviation)
            abbreviations.append(abbreviation)
        return abbreviations

    # MARK: Board

    def board(self) -> DraftBoard:
        season_id = self.season['season_id']
        teams = self.db.get_league_teams(season_id)
        rosters = {team['slot_id']: DraftRoster(settings=self.settings) for team in teams}
        for slot in self.db.get_league_roster_slots(season_id):
            roster = rosters.get(slot['slot_id'])
            if roster is not None:
                roster.add(slot['roster_position'], DraftCard.from_row(slot))
        return DraftBoard(
            order=SnakeOrder(len(teams), self.settings.roster_size),
            teams=teams,
            picks=self.db.get_league_draft_picks(season_id),
            rosters=rosters,
            one_card_per_player=self.settings.one_card_per_player,
        )

    def state(self, viewer_slot_ids: Collection[str] = (), upcoming_count: Optional[int] = None) -> dict:
        """The draft as the draft room shows it: teams, picks, who's on the clock, the next
        picks, and the open roster needs of each of the viewer's teams."""
        board = self.board()
        on_the_clock = board.on_the_clock
        upcoming = board.order.upcoming(board.next_pick, upcoming_count or len(board.teams) * 4)
        return {
            'status': self.season.get('status'),
            'total_picks': board.order.total_picks,
            'rounds': board.order.rounds,
            'next_pick': None if board.is_complete else board.next_pick,
            'current_round': None if board.is_complete else board.order.round_for_pick(board.next_pick),
            'on_the_clock_slot_id': on_the_clock['slot_id'] if on_the_clock else None,
            'upcoming': [
                {'overall_pick': pick, 'round': board.order.round_for_pick(pick), 'slot_id': board.teams[slot]['slot_id']}
                for pick, slot in upcoming
            ],
            'teams': board.teams,
            'picks': board.picks,
            # EACH OF THE VIEWER'S TEAMS, BY SLOT ID
            'my_rosters': {
                slot_id: {
                    'picks_left': roster.picks_left,
                    'points': roster.points,
                    'open_field_positions': roster.open_field_positions,
                    'open_rotation_roles': roster.open_rotation_roles,
                    'bullpen_count': roster.bullpen_count,
                    'bench_count': roster.bench_count,
                    'hard_needs': roster.hard_needs,
                    'slack': roster.slack,
                }
                for slot_id, roster in board.rosters.items() if slot_id in viewer_slot_ids
            },
        }

    def _pool(self) -> list[DraftCard]:
        rows = self.db.fetch_league_card_pool(self.season['season_id'], self.card_pool)
        return [DraftCard.from_row(row) for row in rows]

    @staticmethod
    def fits_points_cap(roster: DraftRoster, card: DraftCard, slot: str, pool: list[DraftCard] | PricedPool, pts_cap: Optional[int],
                        reserve_cache: Optional[dict[str, tuple[float, set[str]]]] = None, competitors: int = 0) -> bool:
        """Whether drafting `card` into `slot` still leaves room under `pts_cap` to fill every
        remaining hard need with the cheapest cards left that can fill them.

        `reserve_cache` (slot -> cheapest fill) lets a caller checking many cards compute each
        slot's reserve once: it's exact for any card the fill didn't use, so only a card that is
        itself part of the cheapest fill needs its own recompute. `competitors` is passed through
        to `cheapest_fill` (bots plan conservatively; a human pick is checked exactly)."""
        if not pts_cap:
            return True
        after = roster.with_pick(slot, card)
        cached = reserve_cache.get(slot) if reserve_cache is not None else None
        if cached is None:
            cached = after.cheapest_fill(pool, competitors=competitors)
            if reserve_cache is not None:
                reserve_cache[slot] = cached
        reserve, used = cached
        if card.claim(roster.settings.one_card_per_player) in used:
            reserve, _ = after.cheapest_fill(pool, exclude=card, competitors=competitors)
        return after.points + reserve <= pts_cap

    # MARK: Picks

    def make_pick(self, acting_slot_ids: Collection[str], is_commissioner: bool, release_card_id: Optional[str],
                  roster_position: Optional[str] = None) -> dict:
        """Draft `release_card_id` for the team on the clock, or let the bot choose when it's
        None (an auto-pick). `roster_position` is the drafter's chosen spot (one of
        `DraftRoster.legal_slots`); without one the card takes the first open spot it fits.
        Only someone managing the team on the clock (`acting_slot_ids` are the caller's), or the commissioner, may pick.
        Raises DraftError for a disallowed pick and DraftConflict if the board moved meanwhile."""
        if self.season.get('status') != 'drafting':
            raise DraftError("This season isn't drafting.")
        board = self.board()
        team = board.on_the_clock
        if team is None:
            raise DraftError("The draft is complete.")
        if team['slot_id'] not in acting_slot_ids and not is_commissioner:
            raise DraftError("It's not your pick.")

        if release_card_id is None:
            return self._auto_pick(board, team, self._pool())

        row = self.db.fetch_league_draft_card(release_card_id, self.card_pool)
        if row is None:
            raise DraftError("That card isn't in this league's card pool.")
        card = DraftCard.from_row(row)
        taken_by = board.pick_taking(card)
        if taken_by is not None:
            is_other_card = self.settings.one_card_per_player and taken_by['release_card_id'] != card.release_card_id
            raise DraftError(
                f"{card.name} is off the board: this league allows one card per player, and another of their cards went at pick {taken_by['overall_pick']}."
                if is_other_card else f"{card.name} has already been drafted."
            )

        roster = board.rosters[team['slot_id']]
        if roster_position is not None and roster_position not in roster.legal_slots(card):
            raise DraftError(f"{card.name} can't be drafted into {roster_position}.")
        slot = roster_position or roster.slot_for(card)
        pool: Optional[list[DraftCard]] = None
        if slot is None:
            pool = self._pool()
            if any(roster.slot_for(other) for other in pool):
                raise DraftError(roster.rejection_reason(card))
            slot = roster.fallback_slot(card, is_other_kind_left=any(other.is_pitcher != card.is_pitcher for other in pool))
            if slot is None:
                raise DraftError(roster.rejection_reason(card))
        # UNDER A LUXURY TAX THE CAP IS SOFT - GOING OVER IS ALLOWED, IT JUST COSTS MORE
        if self.settings.hard_cap:
            pool = pool if pool is not None else self._pool()
            if not self.fits_points_cap(roster, card, slot, pool, self.settings.hard_cap):
                raise DraftError(f"Drafting {card.name} would leave too few points under the {self.settings.hard_cap}-point cap to fill your roster.")
        shortage = self.reserve.pick_check(board, team['slot_id'])(card, slot)
        if shortage:
            raise DraftError(f"Drafting {card.name} would leave {shortage.available} {shortage.spots} in the pool, and teams still need {shortage.needed}. Pick someone else, or auto-pick.")
        return self._record(board, team, card, slot, is_auto=False)

    def run_bot_picks(self, limit: Optional[int] = None) -> list[dict]:
        """Make picks while a CPU seat (`is_cpu_seat`) is on the clock. Returns the picks made.

        Reads the board and pool once and keeps them current in memory between picks; each
        pick's write still re-checks the board under a lock. If that finds the board has moved,
        another request is already making these picks (a draft room restarting a run it thinks has
        stalled), so this one stops and leaves the rest to it."""
        made: list[dict] = []
        if self.season.get('status') != 'drafting':
            return made
        board = self.board()
        pool = self._pool()
        while limit is None or len(made) < limit:
            team = board.on_the_clock
            if team is None or not self.is_cpu_seat(team):
                break
            try:
                made.append(self._auto_pick(board, team, pool))
            except DraftConflict:
                break
        return made

    def _auto_pick(self, board: DraftBoard, team: dict, pool: list[DraftCard]) -> dict:
        roster = board.rosters[team['slot_id']]
        shortage_after = self.reserve.pick_check(board, team['slot_id'])
        choice = LeagueDraftBot(self._pick_rng(board.next_pick)).choose(
            # BOTS PLAN UNDER THE CAP EVEN WHEN A LUXURY TAX MAKES IT SOFT
            roster, pool, team_count=len(board.teams), pts_cap=self.settings.pts_cap,
            leaves_enough=lambda card, slot: shortage_after(card, slot) is None,
        )
        if choice is None:
            raise DraftError("No cards are left to draft.")
        card, slot = choice
        pick = self._record(board, team, card, slot, is_auto=True)
        pool[:] = [other for other in pool if not other.is_same_card(card, self.settings.one_card_per_player)]
        return pick

    def _pick_rng(self, overall_pick: int) -> random.Random:
        """Seeded per pick, so an auto-pick retried after a conflict draws the same way."""
        return random.Random((self.season.get('seed') or 0) + overall_pick)

    def _record(self, board: DraftBoard, team: dict, card: DraftCard, slot: str, is_auto: bool) -> dict:
        """Write the pick, then advance `board` in memory to match."""
        overall_pick = board.next_pick
        round = board.order.round_for_pick(overall_pick)
        recorded = self.db.record_league_draft_pick(
            season_id=self.season['season_id'],
            overall_pick=overall_pick,
            round=round,
            slot_id=team['slot_id'],
            team_id=team['team_id'],
            release_card_id=card.release_card_id,
            card_source=card.card_source,
            roster_position=slot,
            is_auto=is_auto,
            # The owner may move players between positions mid-draft; the pick was checked against these
            expected_positions=board.rosters[team['slot_id']].positions,
        )
        if not recorded:
            raise DraftConflict("Someone else picked first. Refresh the board and try again.")

        pick = {
            'overall_pick': overall_pick,
            'round': round,
            'slot_id': team['slot_id'],
            'release_card_id': card.release_card_id,
            'source_card_id': card.source_card_id,
            'card_source': card.card_source,
            'name': card.name,
            'points': card.points,
            'player_type': 'PITCHER' if card.is_pitcher else 'HITTER',
            'bref_id': card.player_id,
            'roster_position': slot,
            'is_auto': is_auto,
        }
        board.picks.append(pick)
        board.rosters[team['slot_id']].add(slot, card)

        if board.is_complete:
            self.db.update_league_season_status(self.season['season_id'], 'drafting', 'setup')
            self.season['status'] = 'setup'
        return pick
