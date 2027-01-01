"""What a card's results should come to over the long run, worked out from the charts instead of rolled.

Setting a player's real line beside this tells a bad card from bad luck. It reads the same pitch and swing
`PlateAppearance` plays, so a change to how those are rolled has to be made here too. What the runners do
afterwards isn't part of it.
"""

from collections import defaultdict
from typing import Iterable

from ..shared.player_position import PlayerType
from .plate_appearance import PlateAppearance
from .player import SimPlayer
from .result import Result
from .rules import SEASON_RULES, GameRules


class MatchupOdds:
    """The chance of each plate appearance result between cards. Handedness and fatigue are left out:
    neither is on for a club the sim manages in a league season."""

    DIE = range(1, 21)

    def __init__(self, rules: GameRules = SEASON_RULES) -> None:
        self._pitch_rolls = self._roll_odds(PlateAppearance.PITCH_NUDGE_CHANCE, rules)
        self._swing_rolls = self._roll_odds(PlateAppearance.SWING_NUDGE_CHANCE, rules)
        self._charts: dict[str, dict[Result, float]] = {}

    @classmethod
    def _roll_odds(cls, nudge_chance: float, rules: GameRules) -> dict[int, float]:
        """Dice total -> its chance, nudges included."""
        nudges = PlateAppearance.nudge_odds(nudge_chance) if rules.random_roll_adjustments else {0: 1.0}
        odds: dict[int, float] = defaultdict(float)
        for die in cls.DIE:
            for nudge, chance in nudges.items():
                odds[max(die + nudge, 1)] += chance / len(cls.DIE)
        return dict(odds)

    def pitcher_advantage(self, control: float, on_base: float) -> float:
        return sum(chance for roll, chance in self._pitch_rolls.items() if roll + control > on_base)

    def chart(self, player: SimPlayer) -> dict[Result, float]:
        """The chance of each result on a player's own chart."""
        if player.id not in self._charts:
            odds: dict[Result, float] = defaultdict(float)
            for roll, chance in self._swing_rolls.items():
                odds[player.result_for_roll(roll)] += chance
            self._charts[player.id] = dict(odds)
        return self._charts[player.id]

    def against(self, player: SimPlayer, opponents: Iterable[tuple[SimPlayer, float]]) -> dict[str, float]:
        """The chance of each result (as its `StatCategory` key) in one of `player`'s plate appearances, facing
        `opponents` in proportion to their weights. Empty without any."""
        is_hitter = player.player_type == PlayerType.HITTER
        odds: dict[Result, float] = defaultdict(float)
        total = own_chart = 0.0
        advantage: dict[float, float] = {}
        for opponent, weight in opponents:
            command = opponent.chart.command
            if command not in advantage:
                pitcher_edge = self.pitcher_advantage(command, player.chart.command) if is_hitter else self.pitcher_advantage(player.chart.command, command)
                advantage[command] = 1 - pitcher_edge if is_hitter else pitcher_edge
            own = advantage[command]
            total += weight
            own_chart += weight * own
            for result, chance in self.chart(opponent).items():
                odds[result] += weight * (1 - own) * chance
        if total == 0:
            return {}
        for result, chance in self.chart(player).items():
            odds[result] += own_chart * chance
        return {result.value: chance / total for result, chance in odds.items()}
