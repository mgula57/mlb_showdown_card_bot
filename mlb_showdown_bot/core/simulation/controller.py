"""Who makes a game's decisions: the seam between the play loop and whoever is managing each club.
What the game allows is a separate question, answered by its rules (`rules.py`).

`Game.simulate` asks its controller at each point where a manager would act: whether to change
pitchers, whether to pinch hit or pinch run, how to set the defense, and (for a game people play)
when to roll each die. `AutoController`, the default, gives the answers the sim always has, so seasons, takeovers and Faceoffs are unchanged by this seam. A game
two people play passes a controller that answers from their recorded actions instead
(`core/simulation/live_game.py`), and the engine stays the one engine for every kind of game.
"""

from enum import Enum
from typing import TYPE_CHECKING, Optional

from ..shared.player_position import PositionSlot
from .defense import DefenseAssignment, DefenseRules
from .inning import Inning
from .player import OPS_PER_FIELDING, SimPitcher, SimPlayer

if TYPE_CHECKING:
    from ..shared.icon import Icon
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

    def is_managed_by_person(self, team: 'SimTeam') -> bool:
        """Whether a person is managing `team` right now, rather than the sim's manager. Rules
        that treat the two differently read it (`GameRules.fatigue`)."""
        return False

    def choose_pitcher(self, team: 'SimTeam', suggested: Optional[SimPitcher], inning: Inning) -> Optional[SimPitcher]:
        """The pitcher to bring in before the next plate appearance, or None to stay with the
        current one. `suggested` is the sim manager's own call (None when it would stay)."""
        return suggested

    def choose_pinch_hitter(self, team: 'SimTeam', due_up: SimPlayer, inning: Inning) -> Optional[SimPlayer]:
        """A bench player to bat for `due_up`, or None to let him hit."""
        return None

    def answer_pitching_change(self, team: 'SimTeam', due_up: SimPlayer, inning: Inning) -> Optional[SimPlayer]:
        """After the defense changes pitchers, the club at bat may pinch hit again (for `due_up`, a
        pinch hitter just sent up included): a bench player, or None to let him hit."""
        return None

    def choose_pinch_runners(self, team: 'SimTeam', inning: Inning) -> list[tuple[SimPlayer, SimPlayer]]:
        """(bench player, runner he replaces) for each pinch runner `team` (at bat) puts in before
        the next batter."""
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
        """Whether `team` (in the field) walks `hitter` on purpose instead of pitching to him."""
        return False

    def choose_bunt(self, team: 'SimTeam', inning: Inning) -> bool:
        """Whether `team` (at bat) lays down a sacrifice bunt instead of swinging. Asked once a
        plate appearance, after the defense's walk call."""
        return False

    def choose_icons(self, team: 'SimTeam', call: 'IconCall') -> list['Icon']:
        """The icons `team` calls from `call.options`, in a game played with icons
        (`icons.IconBook`). The sim's manager calls them by `IconPolicy`."""
        from .icons import IconPolicy
        return IconPolicy.choose(call)

    def called_steal_icon(self, team: 'SimTeam') -> bool:
        """Whether `team` called its runner's SB icon with the steal it just made (a free base,
        no throw)."""
        return False

    def before_roll(self, kind: RollKind, team: 'SimTeam', inning: Inning) -> None:
        """Called just before `team` rolls `kind`. A played game stops here until that player rolls."""
        return None

    # BASERUNNING CALLS. EACH `options` IS A LIST OF `plate_appearance.Roll`S WITH NO DIE YET: THE
    # RUNNER, THE BASE HE'D LEAVE, AND THE THROW'S TEST (OUT WHEN `defense` + THE ROLL > `target`).
    # NONE FROM ANY OF THEM HANDS THE CALL TO THE SIM'S OWN MANAGER, WHICH SENDS ONE RUNNER UNLESS
    # THE RULES LET IT SEND MORE (`GameRules.runners_sent`).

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
    """The sim's own manager, for both clubs.

    The moves it only makes when the rules ask for them (`sim_substitutions`, `bunts_and_walks`) live here and
    not in `GameController`, which would change how stored live games with a side on autopilot replay. Every one
    is a late-inning move, and brings in only a player who can legally take the spot he's filling, so the club
    always has a legal defense.
    """

    # PINCH HITTING: FROM THIS INNING, TIED OR BEHIND BY AT MOST THIS MANY, FOR THIS MUCH MORE OPS
    _PINCH_HIT_INNING, _PINCH_HIT_MAX_DEFICIT, _PINCH_HIT_OPS_GAIN = 7, 4, 0.060
    # PINCH RUNNING: FOR THE TYING OR GO-AHEAD RUN
    _PINCH_RUN_INNING, _SLOW_RUNNER_SPEED, _PINCH_RUN_SPEED_GAIN = 8, 12, 5
    # A BETTER GLOVE: WITH A LEAD OF 1 TO 3
    _GLOVE_INNING, _GLOVE_MAX_LEAD, _GLOVE_GAIN, _MAX_GLOVES = 8, 3, 2, 2
    # NO RUNNER OR GLOVE IS WORTH LOSING A BAT THIS MUCH BETTER
    _MAX_OPS_LOST = 0.150
    # AN INTENTIONAL WALK: A GREAT HITTER WITH A MUCH WEAKER ONE ON DECK
    _SMALL_BALL_INNING, _WALK_MIN_OPS, _WALK_OPS_GAP = 7, 0.850, 0.150
    _BUNT_MAX_OPS = 0.680

    def choose_pinch_hitter(self, team: 'SimTeam', due_up: SimPlayer, inning: Inning) -> Optional[SimPlayer]:
        if not team.rules.sim_substitutions or inning.inning < self._PINCH_HIT_INNING or not -self._PINCH_HIT_MAX_DEFICIT <= team.lead <= 0:
            return None
        if not team.can_be_pinch_hit_for(due_up):
            return None
        slot, pitcher, needed = due_up.position_slot, team.opponent.current_pitcher(), self._PINCH_HIT_OPS_GAIN * team.manager.sub_gain_factor

        def gain(sub: SimPlayer) -> float:
            # HE HAS TO STAY IN AND FIELD
            fielding_lost = max(due_up.defense_for_position_slot(slot) - sub.defense_for_position_slot(slot), 0)
            platoon = team.platoon_ops(sub, pitcher) - team.platoon_ops(due_up, pitcher)
            return sub.projected_ops - due_up.projected_ops + platoon - fielding_lost * OPS_PER_FIELDING

        subs = [sub for sub in self._subs_for(team, slot, inning) if team.can_pinch_hit(sub, inning) and gain(sub) >= needed]
        return max(subs, key=gain, default=None)

    def choose_pinch_runners(self, team: 'SimTeam', inning: Inning) -> list[tuple[SimPlayer, SimPlayer]]:
        if not team.rules.sim_substitutions or inning.inning < self._PINCH_RUN_INNING or team.lead not in (-1, 0) or not inning.runners.count():
            return []
        lead_runner = max(inning.runners.runners, key=lambda runner: runner.base)
        player = next((p for p in team.batting_order if p.id == lead_runner.id), None)
        if player is None or player.speed > self._SLOW_RUNNER_SPEED:
            return []
        subs = [
            sub for sub in self._subs_for(team, player.position_slot, inning)
            if sub.speed >= player.speed + self._PINCH_RUN_SPEED_GAIN * team.manager.sub_gain_factor and player.projected_ops - sub.projected_ops <= self._MAX_OPS_LOST
        ]
        fastest = max(subs, key=lambda sub: (sub.speed, sub.projected_ops), default=None)
        return [(fastest, player)] if fastest is not None else []

    def choose_defense(self, team: 'SimTeam', inning: Inning) -> Optional[list[DefenseAssignment]]:
        if not team.rules.sim_substitutions or inning.inning < self._GLOVE_INNING or not 1 <= team.lead <= self._GLOVE_MAX_LEAD:
            return None
        gloves = {}
        for player in team.batting_order:
            slot = player.position_slot
            gain = lambda sub: sub.defense_for_position_slot(slot) - player.defense_for_position_slot(slot)
            subs = [
                sub for sub in self._subs_for(team, slot, inning, is_fielding=True)
                if gain(sub) >= self._GLOVE_GAIN * team.manager.sub_gain_factor and player.projected_ops - sub.projected_ops <= self._MAX_OPS_LOST
            ] if slot != PositionSlot.DH else []
            if subs:
                sub = max(subs, key=lambda sub: (gain(sub), sub.projected_ops))
                gloves[player.id] = (gain(sub), sub)
        entering: dict[str, SimPlayer] = {}
        for player_id, (_, sub) in sorted(gloves.items(), key=lambda item: -item[1][0]):
            if len(entering) < self._MAX_GLOVES and sub not in entering.values():
                entering[player_id] = sub
        if not entering:
            return None
        return [DefenseAssignment(for_player_id=p.id, player_id=entering.get(p.id, p).id, position=p.position_slot) for p in team.batting_order]

    @staticmethod
    def _subs_for(team: 'SimTeam', slot: PositionSlot, inning: Inning, is_fielding: bool = False) -> list[SimPlayer]:
        """Bench players who can take over `slot` and field it when the club next takes the field (this inning,
        when it's already out there). The last catcher on the bench is kept for catching."""
        next_in_field = inning.inning + (0 if is_fielding or inning.is_top else 1)
        bench = team.bench_hitters()
        catchers = [sub for sub in bench if sub.qualifies_at(PositionSlot.CA)]
        return [
            sub for sub in bench
            if slot in DefenseRules.eligible_slots(sub)
            and (slot == PositionSlot.DH or not team.is_backup(sub) or team.rules.backups_can_field(next_in_field))
            and (slot == PositionSlot.CA or catchers != [sub])
        ]

    def choose_intentional_walk(self, team: 'SimTeam', hitter: SimPlayer, inning: Inning) -> bool:
        if not team.rules.bunts_and_walks or inning.inning < self._SMALL_BALL_INNING or inning.outs == 0 or abs(team.lead) > 1:
            return False
        if inning.runners.runner_for_base(1) is not None or not inning.runners.count() or hitter.projected_ops < self._WALK_MIN_OPS - team.manager.small_ball_ops:
            return False
        return hitter.projected_ops - team.opponent.on_deck().projected_ops >= self._WALK_OPS_GAP - team.manager.small_ball_ops

    def choose_bunt(self, team: 'SimTeam', inning: Inning) -> bool:
        if not team.rules.bunts_and_walks or inning.inning < self._SMALL_BALL_INNING or inning.outs or team.lead not in (-1, 0):
            return False
        return team.batting_order[team.lineup_index].projected_ops < self._BUNT_MAX_OPS + team.manager.small_ball_ops

    def called_steal_icon(self, team: 'SimTeam') -> bool:
        """It takes the free base whenever one is worth having (`PlateAppearance.check_and_execute_steal`).
        Not in `GameController`, which would change how stored live games with a side on autopilot replay."""
        return True


AUTO_CONTROLLER = AutoController()
