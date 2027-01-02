"""Days off for a built team's regulars, and who fills in.

A built team has a set lineup, and its bench plays by starting when a regular sits. Each regular has a share of games he
should start: by his points and position, or by the games he really played (`GameRules.real_playing_time`), with his days
off scaled by `GameRules.bench_usage`. He sits once he's ahead of his share, if someone on the bench can cover.

Real clubs have no set lineup. `SimPlayer.player_rest_rating` picks theirs.
"""

from typing import Optional

from ..shared.player_position import PositionSlot
from .player import SimPlayer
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

    def __init__(self, owed: Optional[dict[str, float]] = None) -> None:
        # PLAYER ID -> STARTS HE'S OWED. NEGATIVE = AHEAD OF HIS SHARE
        self.owed: dict[str, float] = dict(owed or {})

    @classmethod
    def share(cls, player: SimPlayer, is_regular: bool, rules: GameRules) -> float:
        """The share of the team's games he should start, 0 to 1."""
        real_share = player.real_games_share if rules.real_playing_time else None
        if not is_regular:
            return cls._BENCH_SHARE if real_share is None else real_share
        rest = 1 - real_share if real_share is not None else 1 / (cls._STREAK_PER_REST_GAME * player.expected_games_between_rest + 1)
        return max(1 - rest * rules.bench_usage / 100, cls._MIN_REGULAR_SHARE)

    def _credit(self, player: SimPlayer, is_regular: bool, rules: GameRules) -> float:
        """Starts he's owed counting today's game. Below 0, a regular is due a day off."""
        return self.owed.get(player.id, 0.0) + self.share(player, is_regular, rules)

    def lineup(self, players: list[SimPlayer], rules: GameRules, can_rest: bool = True) -> dict[str, PositionSlot]:
        """Player id -> today's spot: the set lineup, with fill-ins for the regulars who sit. Empty for a team without
        a full set lineup."""
        regulars = {p.id: p for p in players if p.preset_position_slot is not None}
        lineup = {p.id: p.preset_position_slot for p in regulars.values()}
        if len(lineup) != LINEUP_SIZE or len(set(lineup.values())) != LINEUP_SIZE:
            return {}
        if not can_rest:
            return lineup

        credit = {p.id: self._credit(p, p.id in regulars, rules) for p in players}
        due = sorted((p for p in regulars.values() if credit[p.id] < -self._EPSILON), key=lambda p: credit[p.id])
        bench = sorted((p for p in players if p.id not in regulars), key=lambda p: (credit[p.id], p.points), reverse=True)
        due_ids = {p.id for p in due}
        for resting in due:
            slot = lineup[resting.id]
            fill_in = next(iter(PositionEligibility.players_for_slot(bench, slot)), None)
            if fill_in is not None:
                moves = {fill_in.id: slot}
            else:
                # NOBODY ON THE BENCH PLAYS THERE, BUT SOMEONE ELSE IN THE LINEUP MIGHT, WITH THE BENCH TAKING HIS SPOT
                movable = [p for p in players if p.id in lineup and p.id not in due_ids]
                fill_in, moves = next((
                    (sub, {mover.id: slot, sub.id: lineup[mover.id]})
                    for mover in PositionEligibility.players_for_slot(movable, slot)
                    for sub in PositionEligibility.players_for_slot(bench, lineup[mover.id])
                ), (None, {}))
            if fill_in is None:
                continue
            del lineup[resting.id]
            lineup.update(moves)
            bench.remove(fill_in)
        return lineup

    def record(self, players: list[SimPlayer], starter_ids: set[str], rules: GameRules) -> None:
        """Count a game toward everyone's share."""
        for player in players:
            credit = self._credit(player, player.preset_position_slot is not None, rules) - (player.id in starter_ids)
            self.owed[player.id] = max(-self._MAX_OWED, min(credit, self._MAX_OWED))
