"""Who makes a game's decisions: the seam between the play loop and whoever is managing each club.

`Game.simulate` asks its controller at each point where a manager would act: whether to change
pitchers, whether to pinch hit or pinch run, how to set the defense, and (for a game people play)
when to roll each die. `AutoController`, the default, gives the answers the sim always has, so seasons, takeovers and Faceoffs are unchanged by this seam. A game
two people play passes a controller that answers from their recorded actions instead
(`core/simulation/live_game.py`), and the engine stays the one engine for every kind of game.
"""

from enum import Enum
from typing import TYPE_CHECKING, Optional

from .inning import Inning
from .player import SimPitcher, SimPlayer

if TYPE_CHECKING:
    from ..shared.icon import Icon
    from .defense import DefenseAssignment
    from .icons import IconCall
    from .team import SimTeam


class RollKind(str, Enum):
    """A die a person rolls in a played game. The defense rolls the pitch and every throw on the
    bases (a runner stealing, a runner sent for an extra base); the offense rolls the swing."""

    PITCH = "pitch"
    SWING = "swing"
    STEAL = "steal"
    ADVANCE = "advance"


class GameController:
    """Answers the play loop's decisions. The base class is the sim's own manager (`AutoController`).

    Every hook runs at a fixed point in the loop, and a controller must answer from what it's given
    and its own inputs alone, never from the game's `rng`. The same seed and the same answers then
    always replay the same game, which is what lets a played game be rebuilt from its seed and its
    list of actions.
    """

    def applies_fatigue(self, team: 'SimTeam') -> bool:
        """Whether `team`'s pitcher, left in past his IP, loses control for it
        (`SimPitcher.fatigue_penalty`). Only for a club a person manages: the sim's manager pulls
        tired pitchers itself and sometimes lets a dominant starter run long on purpose."""
        return False

    def choose_pitcher(self, team: 'SimTeam', suggested: Optional[SimPitcher], inning: Inning) -> Optional[SimPitcher]:
        """The pitcher to bring in before the next plate appearance, or None to stay with the
        current one. `suggested` is the sim manager's own call (None when it would stay)."""
        return suggested

    def choose_pinch_hitter(self, team: 'SimTeam', due_up: SimPlayer, inning: Inning) -> Optional[SimPlayer]:
        """A bench player to bat for `due_up`, or None to let him hit. The sim's manager never pinch hits."""
        return None

    def answer_pitching_change(self, team: 'SimTeam', due_up: SimPlayer, inning: Inning) -> Optional[SimPlayer]:
        """After the defense changes pitchers, the club at bat may pinch hit again (for `due_up`, a
        pinch hitter just sent up included): a bench player, or None to let him hit."""
        return None

    def choose_pinch_runners(self, team: 'SimTeam', inning: Inning) -> list[tuple[SimPlayer, SimPlayer]]:
        """(bench player, runner he replaces) for each pinch runner `team` (at bat) puts in before
        the next batter. The sim's manager never pinch runs."""
        return []

    def choose_defense(self, team: 'SimTeam', inning: Inning) -> Optional[list['DefenseAssignment']]:
        """A defensive change (`defense.DefenseAssignment`s for the whole lineup) as `team` takes the
        field or changes pitchers, or None to stand pat."""
        return None

    def fix_defense(self, team: 'SimTeam', inning: Inning, suggested: list['DefenseAssignment'], problems: list[str]) -> Optional[list['DefenseAssignment']]:
        """`team` is taking the field without a legal defense (after a pinch hitter or runner): the
        lineup it fields instead, or None for the sim manager's `suggested` one."""
        return None

    def choose_intentional_walk(self, team: 'SimTeam', hitter: SimPlayer, inning: Inning) -> bool:
        """Whether `team` (in the field) walks `hitter` on purpose instead of pitching to him. The
        sim's manager never does."""
        return False

    def choose_bunt(self, team: 'SimTeam', inning: Inning) -> bool:
        """Whether `team` (at bat) lays down a sacrifice bunt instead of swinging. Asked once a
        plate appearance, after the defense's walk call; the sim's manager never bunts."""
        return False

    def choose_icons(self, team: 'SimTeam', call: 'IconCall') -> list['Icon']:
        """The icons `team` calls from `call.options`, in a game played with icons
        (`icons.IconBook`). The sim's manager calls them by `IconPolicy`."""
        from .icons import IconPolicy
        return IconPolicy.choose(call)

    def called_steal_icon(self, team: 'SimTeam') -> bool:
        """Whether `team` called its runner's SB icon with the steal it just made (a free base,
        no throw). The sim's manager never does."""
        return False

    def before_roll(self, kind: RollKind, team: 'SimTeam', inning: Inning) -> None:
        """Called just before `team` rolls `kind`. A played game stops here until that player rolls."""
        return None

    # BASERUNNING CALLS. EACH `options` IS A LIST OF `plate_appearance.Roll`S WITH NO DIE YET: THE
    # RUNNER, THE BASE HE'D LEAVE, AND THE THROW'S TEST (OUT WHEN `defense` + THE ROLL > `target`).
    # NONE FROM ANY OF THEM HANDS THE CALL TO THE SIM'S OWN MANAGER, WHICH NEVER SENDS MORE THAN
    # ONE RUNNER AT A TIME.

    def choose_steals(self, team: 'SimTeam', options: list) -> Optional[list[str]]:
        """Ids of the runners `team` (at bat) sends to steal before the pitch, from `options`.
        An empty list steals no one."""
        return None

    def choose_sends(self, team: 'SimTeam', options: list) -> Optional[list[str]]:
        """Ids of the runners `team` (at bat) sends for an extra base after the ball is in play.
        An empty list holds everyone."""
        return None

    def choose_throw_target(self, team: 'SimTeam', kind: RollKind, options: list) -> Optional[str]:
        """The id of the one runner `team` (in the field) throws at when more than one is running.
        The rest are safe."""
        return None


class AutoController(GameController):
    """The sim's own manager, for both clubs."""


AUTO_CONTROLLER = AutoController()
