"""Card icons in play, as the tabletop's advanced rules have them. Optional: only a game played with
icons on (a live game that chose it) keeps an `IconBook`. Every other game, the season sim's included,
plays without them, and the engine never asks.

  - 20: one pitch an inning, +3 Control, called before the pitch.
  - RP: once a game, a reliever or closer gets +3 Control for the rest of a half-inning, from the 7th.
  - G: once a game, +10 to the throw he's part of (the catcher's arm on a steal, the outfield's
    throw on an extra base). The double play's turn isn't a throw a person rolls, so it's left out.
  - SB: once a game, steal an open base (never home) without a throw.
  - V: twice a game, the batter rerolls an out. With `GameRules.pitcher_v`, a pitcher's makes the
    batter reroll a hit or a walk (a house rule).
  - HR: once a game, the batter turns a 2B or 3B into a HR.
  - S: once a game, the batter turns a 1B or 1B+ into a 2B.
  - K: once a game, the pitcher turns any result but a strikeout into one.
  - CY: after a 1-2-3 inning (three up, three down, no double play), +1 IP, no limit.
  - R, RY: nothing outside strategy cards.

Who calls an icon is up to that club's manager. The sim's own (an autopilot side in a game with
icons) uses `IconPolicy`.
"""

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Optional

from ..shared.icon import Icon
from ..shared.player_position import PositionSlot
from .inning import Inning
from .player import SimPitcher, SimPlayer
from .result import Result

if TYPE_CHECKING:
    from .team import SimTeam

# USES A GAME. 20 IS ONCE AN INNING INSTEAD; CY HAS NO LIMIT.
USES_PER_GAME = {Icon.K: 1, Icon.G: 1, Icon.HR: 1, Icon.V: 2, Icon.SB: 1, Icon.S: 1, Icon.RP: 1}
PITCH_ICON_CONTROL = 3
GOLD_GLOVE_BONUS = 10
RP_FIRST_INNING = 7

# ICONS A MANAGER CALLS (THE REST WORK ON THEIR OWN OR DO NOTHING).
CALLED_ICONS = (Icon._20, Icon.RP, Icon.G, Icon.SB, Icon.V, Icon.HR, Icon.S, Icon.K)


class IconMoment(str, Enum):
    """Where in a plate appearance an icon is called."""

    PITCH = "pitch"      # BEFORE THE PITCH (20, RP), BY THE DEFENSE
    THROW = "throw"      # WITH A THROW ON A RUNNER (G), BY THE DEFENSE
    RESULT = "result"    # ON THE SWING'S RESULT (V, HR, S BY THE OFFENSE; K BY THE DEFENSE)


@dataclass
class IconCall:
    """One chance to call icons: when, which ones, who for, and what the manager needs to judge it."""

    moment: IconMoment
    options: list[Icon]
    inning: Inning
    player: SimPlayer
    runners_on: int = 0
    result: Optional[Result] = None
    # A THROW: THE DEFENSE AND THE RUNNER'S TARGET (OUT WHEN DEFENSE + THE ROLL > TARGET).
    throw_odds: Optional[tuple[int, int]] = None


class IconBook:
    """What each player has left of his icons this game, and the icons in effect now."""

    def __init__(self, pitcher_v: bool = False) -> None:
        # WHETHER A PITCHER'S V DOES ANYTHING (`GameRules.pitcher_v`)
        self._pitcher_v = pitcher_v
        self._used: dict[tuple[str, Icon], int] = {}
        # (PITCHER, HALF-INNING) A 20 WAS THROWN IN, AND THE HALF-INNING EACH RP IS ON FOR.
        self._twenty: set[tuple[str, tuple[int, bool]]] = set()
        self._rp_on: dict[str, tuple[int, bool]] = {}
        # THE HALF-INNING BEING PLAYED, FOR CY: (PITCHER IDS, PLATE APPEARANCES, ANYONE REACHED OR A DP).
        self._half: Optional[tuple[int, bool]] = None
        self._half_pitchers: set[str] = set()
        self._half_pas = 0
        self._half_clean = True

    # ------------------------------------------------------------------
    # USES
    # ------------------------------------------------------------------

    def left(self, player: SimPlayer, icon: Icon) -> int:
        """Uses of `icon` he has left this game (0 without it on his card)."""
        if not player.has_icon(icon) or (icon == Icon.V and isinstance(player, SimPitcher) and not self._pitcher_v):
            return 0
        return USES_PER_GAME.get(icon, 1) - self._used.get((player.id, icon), 0)

    def use(self, player: SimPlayer, icon: Icon) -> None:
        self._used[(player.id, icon)] = self._used.get((player.id, icon), 0) + 1

    def remaining(self, players: list[SimPlayer]) -> dict[str, list[Icon]]:
        """Each player's icons he can still call, a twice-a-game V listed once per use left."""
        remaining: dict[str, list[Icon]] = {}
        for player in players:
            icons: list[Icon] = []
            for icon in CALLED_ICONS:
                # 20 COMES BACK EVERY INNING, SO IT'S NEVER USED UP.
                count = int(player.has_icon(icon)) if icon == Icon._20 else max(self.left(player, icon), 0)
                icons.extend([icon] * count)
            if icons:
                remaining[player.id] = icons
        return remaining

    # ------------------------------------------------------------------
    # BEFORE THE PITCH: 20, RP
    # ------------------------------------------------------------------

    @staticmethod
    def _half_key(inning: Inning) -> tuple[int, bool]:
        return (inning.inning, inning.is_top)

    def pitch_options(self, pitcher: SimPitcher, inning: Inning) -> list[Icon]:
        options = []
        if pitcher.has_icon(Icon._20) and (pitcher.id, self._half_key(inning)) not in self._twenty:
            options.append(Icon._20)
        is_reliever = pitcher.position_slot == PositionSlot.BP
        if is_reliever and inning.inning >= RP_FIRST_INNING and self.left(pitcher, Icon.RP) > 0:
            options.append(Icon.RP)
        return options

    def pitch_control(self, pitcher: SimPitcher, inning: Inning, called: list[Icon]) -> int:
        """Control the pitch gets from icons: any called now (each spent), plus an RP still on."""
        options = self.pitch_options(pitcher, inning)
        for icon in called:
            if icon not in options:
                continue
            if icon == Icon._20:
                self._twenty.add((pitcher.id, self._half_key(inning)))
            else:
                self.use(pitcher, icon)
                self._rp_on[pitcher.id] = self._half_key(inning)
        bonus = PITCH_ICON_CONTROL if Icon._20 in called and Icon._20 in options else 0
        if self._rp_on.get(pitcher.id) == self._half_key(inning):
            bonus += PITCH_ICON_CONTROL
        return bonus

    # ------------------------------------------------------------------
    # A THROW: G
    # ------------------------------------------------------------------

    def gold_glove_for(self, fielding: 'SimTeam', is_steal: bool) -> Optional[SimPlayer]:
        """The fielder in on the throw with a G left: the catcher on a steal, an outfielder on an
        extra base."""
        slots = (PositionSlot.CA,) if is_steal else (PositionSlot.LF, PositionSlot.CF, PositionSlot.RF)
        return next((p for slot in slots if (p := fielding.position_map.get(slot)) is not None and self.left(p, Icon.G) > 0), None)

    # ------------------------------------------------------------------
    # ON THE RESULT: V, HR, S, K
    # ------------------------------------------------------------------

    def offense_result_options(self, hitter: SimPlayer, result: Result) -> list[Icon]:
        options = []
        if result.is_out and self.left(hitter, Icon.V) > 0:
            options.append(Icon.V)
        if result in (Result.DOUBLE, Result.TRIPLE) and self.left(hitter, Icon.HR) > 0:
            options.append(Icon.HR)
        if result in (Result.SINGLE, Result.SINGLE_PLUS) and self.left(hitter, Icon.S) > 0:
            options.append(Icon.S)
        return options

    def defense_result_options(self, pitcher: SimPitcher, result: Result) -> list[Icon]:
        options = []
        if not result.is_out and self.left(pitcher, Icon.V) > 0:
            options.append(Icon.V)
        if result != Result.SO and self.left(pitcher, Icon.K) > 0:
            options.append(Icon.K)
        return options

    # ------------------------------------------------------------------
    # CY: A 1-2-3 INNING
    # ------------------------------------------------------------------

    def record_plate_appearance(self, inning: Inning, pitcher: SimPitcher, reached: bool, double_play: bool) -> None:
        key = self._half_key(inning)
        if self._half != key:
            self._half, self._half_pitchers, self._half_pas, self._half_clean = key, set(), 0, True
        self._half_pitchers.add(pitcher.id)
        self._half_pas += 1
        self._half_clean = self._half_clean and not reached and not double_play

    def end_half_inning(self, inning: Inning, pitcher: SimPitcher) -> None:
        """At the third out: a 1-2-3 inning by one pitcher with CY earns him an inning of IP."""
        is_one_two_three = self._half == self._half_key(inning) and self._half_pas == 3 and self._half_clean and self._half_pitchers == {pitcher.id}
        if is_one_two_three and pitcher.has_icon(Icon.CY):
            pitcher.icon_bonus_ip += 1


class IconPolicy:
    """The sim manager's icon calls, for a side on autopilot in a game played with icons."""

    @staticmethod
    def choose(call: IconCall) -> list[Icon]:
        options, runners_on, result = call.options, call.runners_on, call.result
        late = call.inning.inning >= RP_FIRST_INNING
        match call.moment:
            case IconMoment.PITCH:
                return [icon for icon in options if icon == Icon.RP or (icon == Icon._20 and (runners_on > 0 or late))]
            case IconMoment.THROW:
                # ONLY WHEN THE +10 TURNS A LIKELY SAFE INTO A LIKELY OUT.
                defense, target = call.throw_odds or (0, 0)
                return [Icon.G] if Icon.G in options and target - defense > 10 and target - defense - GOLD_GLOVE_BONUS < 10 else []
            case IconMoment.RESULT:
                if Icon.HR in options:
                    return [Icon.HR]
                if Icon.S in options:
                    return [Icon.S]
                is_hit = result is not None and result.is_hit
                if Icon.K in options and (result == Result.HOMERUN or (late and is_hit and runners_on > 0)):
                    return [Icon.K]
                # A HITTER'S IS FOR AN OUT. A PITCHER'S ISN'T SPENT ON A WALK, SINCE THE REROLL COULD BE WORSE.
                is_worth_rerolling = result is not None and (result.is_out or is_hit)
                if Icon.V in options and is_worth_rerolling and (late or runners_on > 0 or result == Result.HOMERUN):
                    return [Icon.V]
        return []
