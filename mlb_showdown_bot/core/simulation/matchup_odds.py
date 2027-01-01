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
    """The chance of each plate appearance result between cards under a game's rules. Fatigue and icons are
    left out: both hang on how a game is going, not on who's facing whom."""

    DIE = range(1, 21)

    def __init__(self, rules: GameRules = SEASON_RULES) -> None:
        self._pitch_rolls = self._roll_odds(PlateAppearance.PITCH_NUDGE_CHANCE, rules)
        self._swing_rolls = self._roll_odds(PlateAppearance.SWING_NUDGE_CHANCE, rules)
        self._platoon_shift = rules.platoon_roll_adjustment
        self._charts: dict[tuple[str, int], dict[Result, float]] = {}

    @classmethod
    def _roll_odds(cls, nudge_chance: float, rules: GameRules) -> dict[int, float]:
        """Dice total -> its chance, nudges included."""
        nudges = PlateAppearance.nudge_odds(nudge_chance) if rules.random_roll_adjustments else {0: 1.0}
        odds: dict[int, float] = defaultdict(float)
        for die in cls.DIE:
            for nudge, chance in nudges.items():
                odds[max(die + nudge, 1)] += chance / len(cls.DIE)
        return dict(odds)

    def handedness(self, hitter: SimPlayer, pitcher: SimPlayer) -> int:
        """How far the matchup's handedness moves its rolls toward the hitter (negative is toward the pitcher)."""
        return PlateAppearance.platoon_edge(hitter, pitcher) * self._platoon_shift if self._platoon_shift else 0

    def pitcher_advantage(self, control: float, on_base: float, handedness: int = 0) -> float:
        return sum(chance for roll, chance in self._pitch_rolls.items() if roll + control - handedness > on_base)

    def chart(self, player: SimPlayer, handedness: int = 0) -> dict[Result, float]:
        """The chance of each result on a player's own chart. A higher swing is better for whoever's chart it is."""
        shift = handedness if player.player_type == PlayerType.HITTER else -handedness
        key = (player.id, shift)
        if key not in self._charts:
            odds: dict[Result, float] = defaultdict(float)
            for roll, chance in self._swing_rolls.items():
                odds[player.result_for_roll(max(roll + shift, 1))] += chance
            self._charts[key] = dict(odds)
        return self._charts[key]

    def against(self, player: SimPlayer, opponents: Iterable[tuple[SimPlayer, float]]) -> dict[str, float]:
        """The chance of each result (as its `StatCategory` key) in one of `player`'s plate appearances, facing
        `opponents` in proportion to their weights. Empty without any."""
        is_hitter = player.player_type == PlayerType.HITTER
        odds: dict[Result, float] = defaultdict(float)
        total = 0.0
        own_chart: dict[int, float] = defaultdict(float)  # HANDEDNESS -> HOW OFTEN IT'S READ OFF THEIR OWN CHART
        advantage: dict[tuple[float, int], float] = {}
        for opponent, weight in opponents:
            command = opponent.chart.command
            hand = self.handedness(player, opponent) if is_hitter else self.handedness(opponent, player)
            if (command, hand) not in advantage:
                pitcher_edge = self.pitcher_advantage(command, player.chart.command, hand) if is_hitter else self.pitcher_advantage(player.chart.command, command, hand)
                advantage[command, hand] = 1 - pitcher_edge if is_hitter else pitcher_edge
            own = advantage[command, hand]
            total += weight
            own_chart[hand] += weight * own
            for result, chance in self.chart(opponent, hand).items():
                odds[result] += weight * (1 - own) * chance
        if total == 0:
            return {}
        for hand, share in own_chart.items():
            for result, chance in self.chart(player, hand).items():
                odds[result] += share * chance
        return {result.value: chance / total for result, chance in odds.items()}
