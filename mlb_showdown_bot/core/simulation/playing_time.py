"""Days off for a built team's regulars, and who fills in.

A built team has a set lineup, and its bench plays by starting when a regular sits. Each regular has a share of games he
should start: by his points and position, or by the games he really played (`GameRules.real_playing_time`), with his days
off scaled by `GameRules.bench_usage` and his manager's `rest_factor`. He sits once he's ahead of his share, if someone
on the bench can cover. A manager who platoons also sits regulars against a pitcher of the same hand.

Real clubs have no set lineup. `SimPlayer.player_rest_rating` picks theirs.
"""

from typing import Callable, Optional

from ..shared.player_position import PositionSlot
from .player import OPS_PER_FIELDING, SimPlayer
from .player_group import PositionEligibility
from .rules import GameRules

LINEUP_SIZE = 9


class PlayingTime:
    """One team's, kept from game to game."""

    # GAMES A REGULAR STARTS IN A ROW PER GAME OF `expected_games_between_rest`. A 162-GAME SEASON COMES TO ABOUT 157
    # STARTS FOR A STAR, 143 FOR A CHEAP REGULAR OR GOOD CATCHER, AND 116 FOR A CHEAP CATCHER
    _STREAK_PER_REST_GAME = 2.5
    # HOWEVER LITTLE HE REALLY PLAYED, A REGULAR STILL STARTS SOMETIMES
    _MIN_REGULAR_SHARE = 0.1
    # ONLY SPREADS STARTS AMONG THE BENCH: THEIR REGULARS DECIDE HOW MANY THERE ARE
    _BENCH_SHARE = 0.25
    # STARTS A PLAYER CAN BE AHEAD OF OR BEHIND HIS SHARE, SO NOBODY SPENDS MONTHS MAKING UP FOR A THIN BENCH
    _MAX_OWED = 3.0
    _EPSILON = 1e-9

    def __init__(self, owed: Optional[dict[str, float]] = None, rest_factor: float = 1.0) -> None:
        # PLAYER ID -> STARTS HE'S OWED. NEGATIVE = AHEAD OF HIS SHARE
        self.owed: dict[str, float] = dict(owed or {})
        # HOW MUCH HIS MANAGER RESTS THE REGULARS (`ManagerPreference.rest_factor`)
        self.rest_factor = rest_factor

    def share(self, player: SimPlayer, is_regular: bool, rules: GameRules) -> float:
        """The share of the team's games he should start, 0 to 1."""
        real_share = player.real_games_share if rules.real_playing_time else None
        if not is_regular:
            return self._BENCH_SHARE if real_share is None else real_share
        rest = 1 - real_share if real_share is not None else 1 / (self._STREAK_PER_REST_GAME * player.expected_games_between_rest + 1)
        return max(1 - rest * rules.bench_usage / 100 * self.rest_factor, self._MIN_REGULAR_SHARE)

    def _credit(self, player: SimPlayer, is_regular: bool, rules: GameRules) -> float:
        """Starts he's owed counting today's game. Below 0, a regular is due a day off."""
        return self.owed.get(player.id, 0.0) + self.share(player, is_regular, rules)

    def lineup(
        self, players: list[SimPlayer], rules: GameRules, can_rest: bool = True, platoon_ops: Optional[Callable[[SimPlayer], float]] = None,
    ) -> dict[str, PositionSlot]:
        """Player id -> today's spot: the set lineup, with fill-ins for the regulars who sit. Empty for a team without
        a full set lineup. `platoon_ops` is what a manager who platoons adds to each hitter's OPS for tonight's starter."""
        regulars = {p.id: p for p in players if p.preset_position_slot is not None}
        lineup = {p.id: p.preset_position_slot for p in regulars.values()}
        if len(lineup) != LINEUP_SIZE or len(set(lineup.values())) != LINEUP_SIZE:
            return {}
        bench = [p for p in players if p.id not in regulars]
        if can_rest:
            self._rest_regulars(lineup, regulars, bench, players, rules)
        if platoon_ops is not None:
            self._platoon(lineup, regulars, bench, platoon_ops)
        return lineup

    def _rest_regulars(self, lineup: dict[str, PositionSlot], regulars: dict[str, SimPlayer], bench: list[SimPlayer], players: list[SimPlayer], rules: GameRules) -> None:
        """Sit the regulars who are due a day off. Changes `lineup` and `bench`."""
        credit = {p.id: self._credit(p, p.id in regulars, rules) for p in players}
        due = sorted((p for p in regulars.values() if credit[p.id] < -self._EPSILON), key=lambda p: credit[p.id])
        bench.sort(key=lambda p: (credit[p.id], p.points), reverse=True)
        due_ids = {p.id for p in due}
        for resting in due:
            movable = [p for p in players if p.id in lineup and p.id not in due_ids]
            fill_in, moves = self.cover(lineup[resting.id], lineup, movable, bench)
            if fill_in is None:
                continue
            del lineup[resting.id]
            lineup.update(moves)
            bench.remove(fill_in)

    @staticmethod
    def _platoon(lineup: dict[str, PositionSlot], regulars: dict[str, SimPlayer], bench: list[SimPlayer], platoon_ops: Callable[[SimPlayer], float]) -> None:
        """Sit regulars on the wrong side of tonight's matchup for bench players on the right side of it, where that
        makes up for the bat and the glove. Changes `lineup` and `bench`."""
        for regular in sorted((p for p in regulars.values() if p.id in lineup and platoon_ops(p) < 0), key=lambda p: p.projected_ops):
            slot = lineup[regular.id]
            worth = lambda p: p.projected_ops + platoon_ops(p) + p.defense_for_position_slot(slot) * OPS_PER_FIELDING
            subs = [p for p in PositionEligibility.players_for_slot(bench, slot) if platoon_ops(p) > 0 and worth(p) > worth(regular)]
            if subs:
                sub = max(subs, key=worth)
                del lineup[regular.id]
                lineup[sub.id] = slot
                bench.remove(sub)

    @staticmethod
    def cover(
        slot: PositionSlot, lineup: dict[str, PositionSlot], movable: list[SimPlayer], bench: list[SimPlayer],
    ) -> tuple[Optional[SimPlayer], dict[str, PositionSlot]]:
        """Who comes off the `bench` (best first) to cover `slot`, and everyone's new spot: him there, or someone
        `movable` in the lineup sliding over with him taking that spot. (None, {}) when nobody can."""
        fill_in = next(iter(PositionEligibility.players_for_slot(bench, slot)), None)
        if fill_in is not None:
            return fill_in, {fill_in.id: slot}
        return next((
            (sub, {mover.id: slot, sub.id: lineup[mover.id]})
            for mover in PositionEligibility.players_for_slot(movable, slot)
            for sub in PositionEligibility.players_for_slot(bench, lineup[mover.id])
        ), (None, {}))

    def record(self, players: list[SimPlayer], starter_ids: set[str], rules: GameRules) -> None:
        """Count a game toward everyone's share."""
        for player in players:
            credit = self._credit(player, player.preset_position_slot is not None, rules) - (player.id in starter_ids)
            self.owed[player.id] = max(-self._MAX_OWED, min(credit, self._MAX_OWED))
