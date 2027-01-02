from enum import Enum
from random import Random
from typing import Callable, Optional

from ..shared.hand import Hand
from ..shared.icon import Icon
from ..shared.player_position import PlayerType, PositionSlot
from .controller import RollKind
from .inning import Inning
from .models import NEUTRAL_MANAGER, ManagerPreference, league_steal_factor
from .narration import PlateAppearanceNarrator
from .player import SimPitcher, SimPlayer
from .result import Result
from .rules import SEASON_RULES, GameRules, RunnersSentRule, StealRateRule
from .runners import Runner, Runners
from .stats import StatCategory, Stats


# PRE-RESOLVED StatCategory KEYS - THESE ARE LOOKED UP ON EVERY PLATE APPEARANCE
_PA = StatCategory.PA.value
_AB = StatCategory.AB.value
_HITS = StatCategory.HITS.value
_IP = StatCategory.IP.value
_EARNED_RUNS = StatCategory.EARNED_RUNS.value
_RBI = StatCategory.RBI.value
_RUNS = StatCategory.RUNS.value
_SB = StatCategory.SB.value
_CS = StatCategory.CS.value
_GDP = StatCategory.GDP.value
_GDPa = StatCategory.GDPa.value
_HADV = StatCategory.HITTER_ADVANTAGE.value
_PADV = StatCategory.PITCHER_ADVANTAGE.value
_OWN_CHART_OUT = StatCategory.OWN_CHART_OUT.value
_HR = StatCategory.HOMERUNS.value
_HR_OWN_CHART = StatCategory.HR_OWN_CHART.value
_XB = StatCategory.EXTRA_BASE_SAFE.value
_XBA = StatCategory.EXTRA_BASE_ATTEMPTS.value
_SWING_21_PLUS = StatCategory.SWING_ROLL_21_PLUS.value
_SH = StatCategory.SH.value
_IBB = StatCategory.IBB.value



def _stat_event(id: str, totals: dict[str, float], name: str = "", player_type=None, position=None, team=None, speed: int = 0, command: float = 0, positions_played: Optional[dict[str, int]] = None) -> Stats:
    """Build a per-event Stats line, skipping Pydantic validation.

    These are created several times per plate appearance from values the sim already controls, so
    validation is pure overhead here. Every field is passed explicitly because `model_construct`
    bypasses validators and field coercion.
    """
    return Stats.model_construct(
        id=id, name=name, player_type=player_type, position=position, team=team,
        points=0, speed=speed, command=command, real_ops=None, totals=totals,
        positions_played=positions_played or {},
    )


class PlateAppearanceState(Enum):
    PITCH = "p"
    SWING = "s"


class Roll:

    def __init__(self, roll=0, result=Result.NONE, runner: Runner = None, adjustment: int = 0, base: int = 0, defense: int = 0, target: int = 0) -> None:
        self.roll = roll
        self.result = result
        self.runner = runner
        self.adjustment = adjustment
        # THE BASE THE RUNNER OCCUPIED WHEN THIS ROLL HAPPENED. CAPTURED BECAUSE A SUCCESSFUL STEAL
        # OR ADVANCE MUTATES `runner.base` IMMEDIATELY, SO READING IT BACK LATER (AS THE
        # PLAY-BY-PLAY NARRATION DOES) WOULD REPORT WHERE THEY ENDED UP, NOT WHERE THEY RAN FROM.
        self.base = base
        # STEAL / EXTRA-BASE / DOUBLE-PLAY ROLLS ONLY: THE DEFENSE THE ROLL WAS ADDED TO (CATCHER ARM,
        # OUTFIELD OR INFIELD DEFENSE) AND THE RUNNER'S EFFECTIVE SPEED (SPEED + BASE BONUS) IT WAS COMPARED AGAINST -
        # OUT WHEN `defense + roll > target`. 0 ON EVERY OTHER ROLL.
        self.defense = defense
        self.target = target

    def is_empty(self) -> bool:
        return self.result == Result.NONE

class PlateAppearance:

    # HOW OFTEN A PITCH OR SWING ROLL IS NUDGED (`random_plus_or_minus_to_roll`)
    PITCH_NUDGE_CHANCE, SWING_NUDGE_CHANCE = 0.15, 0.35
    # HOW OFTEN EACH ROLL MOVES A PIP FOR HANDEDNESS, PER STEP OF `platoon_roll_adjustment`. A PIP ON EVERY ROLL IS
    # WORTH ABOUT .525 OPS BETWEEN A SAME- AND AN OPPOSITE-HANDED PITCHER, SO A STEP COMES TO ABOUT .065, A REAL-LIFE SPLIT
    PLATOON_NUDGE_CHANCE = 0.125

    def __init__(self, hitter: SimPlayer, pitcher: SimPitcher, inning: Inning, rng: Random, was_last_result_single_plus: bool = False, manager: Optional[ManagerPreference] = None, year: Optional[int] = None, rules: GameRules = SEASON_RULES, pitcher_fatigue: int = 0, throw_gate: Optional[Callable[[RollKind], None]] = None,
                 choose_steals: Optional[Callable[[list['Roll']], Optional[list[str]]]] = None,
                 choose_sends: Optional[Callable[[list['Roll']], Optional[list[str]]]] = None,
                 choose_throw_target: Optional[Callable[[RollKind, list['Roll']], Optional[str]]] = None,
                 pitch_control_bonus: int = 0,
                 run_margin: int = 0,
                 throw_bonus: Optional[Callable[[RollKind, 'Roll'], int]] = None,
                 result_icons: Optional[Callable[['PlateAppearance'], None]] = None,
                 steal_icon: Optional[Callable[[Runner], bool]] = None) -> None:
        self.state = PlateAppearanceState.PITCH
        self.hitter = hitter
        self.pitcher = pitcher
        self.rng = rng
        # THE HITTING TEAM'S MANAGER - GOVERNS THE DECISION TO ATTEMPT A STEAL OR SEND A RUNNER,
        # NEVER THE FAIRNESS ROLL. A NEUTRAL MANAGER IS AN EXACT NO-OP.
        self.manager = manager or NEUTRAL_MANAGER
        # HOW FAR AHEAD THE HITTING TEAM IS, FOR A MANAGER WHO RUNS BY THE SCORE (`score_awareness`)
        self.run_margin = run_margin
        # HOW THIS YEAR'S REAL MLB SB/TEAM-GAME RATE COMPARES TO THE SIM'S OWN REFERENCE RATE -
        # SEE `league_steal_factor`. 1.0 (NO-OP) WHEN `year` IS UNSET OR HAS NO LEAGUE-AVERAGE DATA,
        # AND WHEN EVERY SEASON RUNS ALIKE (`StealRateRule.FLAT`).
        self.league_steal_factor = league_steal_factor(year) if rules.steal_rate != StealRateRule.FLAT else 1.0
        # THE GAME'S RULES (`rules.py`): HANDEDNESS (`platoon_roll_adjustment`) AND THE RANDOM
        # +/- NUDGES (`random_roll_adjustments`) ARE READ HERE.
        self.rules = rules
        # CONTROL THE PITCHER HAS LOST TO FATIGUE (`SimPitcher.fatigue_penalty`). 0 OUTSIDE A GAME
        # PEOPLE MANAGE.
        self.pitcher_fatigue = pitcher_fatigue
        # CALLED JUST BEFORE THE FIELDING CLUB THROWS ON A STEAL OR AN EXTRA-BASE SEND. A GAME PEOPLE
        # PLAY STOPS THERE UNTIL THAT CLUB ROLLS (`GameController.before_roll`); IT NEVER TOUCHES THE RNG.
        self.throw_gate = throw_gate
        # THE THROW BEING WAITED ON (RUNNER, BASE, DEFENSE AND TARGET; NO ROLL YET) WHILE `throw_gate` HOLDS PLAY.
        self.awaiting_throw: Optional[Roll] = None
        # A MANAGER'S BASERUNNING CALLS (SEE `GameController.choose_steals` / `choose_sends` /
        # `choose_throw_target`). LEFT OUT, OR ANSWERING None, THE SIM'S OWN LOGIC DECIDES.
        self.choose_steals = choose_steals
        self.choose_sends = choose_sends
        self.choose_throw_target = choose_throw_target
        # ICONS, IN A GAME PLAYED WITH THEM (`icons.py`): CONTROL CALLED FOR THIS PITCH (20, RP), A
        # THROW'S BONUS (G), THE RESULT'S ICONS (V, HR, S, K) AND A FREE STEAL (SB). EACH HOOK DOES
        # ITS OWN ASKING AND SPENDING; LEFT OUT, NO ICON PLAYS.
        self.pitch_control_bonus = pitch_control_bonus
        self.throw_bonus = throw_bonus
        self.result_icons = result_icons
        self.steal_icon = steal_icon
        # (PLAYER ID, PLAYER NAME, ICON) FOR EACH ICON PLAYED IN THIS PLATE APPEARANCE.
        self.icons_used: list[tuple[str, str, Icon]] = []
        # A MANAGER'S CALL IN PLACE OF THE PITCH: AN INTENTIONAL WALK ("ibb") OR A SACRIFICE BUNT ("bunt").
        self.call: Optional[str] = None
        # (ID, NAME, BASE) OF THE RUNNER PUT ON TO START THIS EXTRA INNING, ON ITS FIRST PLATE APPEARANCE.
        self.placed_runner: Optional[tuple[str, str, int]] = None
        self.pitch = Roll()
        self.swing = Roll()
        self.double_play_roll = None
        self.steal_attempts = []
        self.advance_attempts = []
        # THE RUNNER THE SIM'S OWN MANAGER COULD HAVE SENT, WHETHER OR NOT HE WENT (NO ROLL). THE ONE THE THROW
        # WOULD GO TO WHEN SEVERAL COULD (`RunnersSentRule.ALL`), AND LEFT None WHEN A PERSON MAKES THE CALL.
        self.steal_chance: Optional[Roll] = None
        self.send_chance: Optional[Roll] = None
        self.runners = inning.runners
        self.outs_start = inning.outs
        self.inning_number = inning.inning
        self.outs = 0
        self.runs_scored = 0
        self.pitcher_runs_allowed = {} # KEY: pitcher_id, VALUE: num runs allowed
        self.runners_scored = []
        self.was_last_result_single_plus = was_last_result_single_plus
        # BASE STATE AS THE HITTER STEPPED IN, BEFORE ANY STEAL. `runners_before_swing` BELOW IS
        # TAKEN AFTER STEALS RESOLVE, SO IT CANNOT SEE A RUNNER CAUGHT STEALING - THEY'RE ALREADY
        # REMOVED FROM `self.runners` BY THEN. `retired_runners` WALKS BOTH SNAPSHOTS SO A
        # CAUGHT-STEALING RUNNER IS STILL ACCOUNTED FOR IN THE STRUCTURED GAME LOG, EVEN THOUGH
        # NARRATION DESCRIBES THEM SEPARATELY (VIA `steal_attempts`, NOT THIS DIFF).
        self.runners_at_start: list[tuple[str, str, int]] = inning.runners.snapshot()
        # BASE STATE AS THE BALL WAS PUT IN PLAY - (id, name, base) TUPLES RATHER THAN THE Runner
        # OBJECTS, WHICH ARE MUTATED IN PLACE AS THE PLAY RESOLVES. THIS IS WHAT THE NARRATION
        # DIFFS AGAINST TO WORK OUT WHO ADVANCED, SCORED, OR WAS RETIRED. SET IN `execute_swing`,
        # AFTER ANY STEALS, SO A RUNNER WHO STOLE SECOND AND THEN TOOK THIRD ON A HIT IS DESCRIBED
        # AS DOING BOTH.
        self.runners_before_swing: list[tuple[str, str, int]] = []
        # POST-PHASE BASE SNAPSHOTS - (id, name, base) TUPLES - CONSUMED BY THE GAME LOG SO A REPLAY
        # CAN ANIMATE STEALS (PRE-PITCH) AND EXTRA-BASE SENDS (POST-HIT) AS THEIR OWN BEATS. STAY
        # None UNLESS THAT PHASE ACTUALLY HAPPENED.
        self.bases_snapshot_after_steal: Optional[list[tuple[str, str, int]]] = None
        self.bases_snapshot_after_swing: Optional[list[tuple[str, str, int]]] = None
        # RUNNERS WHO SCORED ON A POST-HIT EXTRA-BASE SEND SPECIFICALLY (NOT ON THE SWING ITSELF) -
        # LETS THE LOG TAG `scored` WITH WHICH BEAT THE RUN BELONGS TO.
        self.scored_on_advance: list[Runner] = []

    def execute_pitch(self) -> None:
        if self.total_outs < 3:
            random_adjustment = self.random_plus_or_minus_to_roll(occurance_probability=self.PITCH_NUDGE_CHANCE)
            dice_roll = self.__random_dice_roll(adjustment=random_adjustment)
            # A NUDGE TOWARD THE HITTER BRINGS total_pitch DOWN (MORE LIKELY HITTER_ADVANTAGE)
            total_pitch = dice_roll + self.pitcher.chart.command + self.pitch_control_bonus - self.pitcher_fatigue - self._platoon_nudge()
            result = (Result.HITTER_ADVANTAGE if total_pitch <= self.hitter.chart.command else Result.PITCHER_ADVANTAGE)
            self.pitch = Roll(roll = dice_roll, result=result, adjustment=random_adjustment)

    def execute_swing(self) -> None:
        if self.total_outs < 3:
            hitter_has_advantage = self.pitch.result == Result.HITTER_ADVANTAGE
            player_with_advantage = self.hitter if hitter_has_advantage else self.pitcher
            random_adjustment = self.random_plus_or_minus_to_roll(occurance_probability=self.SWING_NUDGE_CHANCE)
            # OUTS ARE THE LOW ROLLS ON BOTH CHARTS, SO A NUDGE TOWARD THE HITTER IS UP WHICHEVER IT'S READ OFF
            dice_roll = self.__random_dice_roll(adjustment=random_adjustment + self._platoon_nudge())
            self.swing = Roll(roll = dice_roll, result=player_with_advantage.result_for_roll(dice_roll), adjustment=random_adjustment)
            self.runners_before_swing = self.runners.snapshot()
            if self.result_icons is not None:
                self.result_icons(self)
            self._resolve_swing()

    def _resolve_swing(self) -> None:
        """Put the swing's result into play: the out, and every runner's move."""
        self.outs += int(self.swing.result.is_out)
        self.pitcher_runs_allowed, self.runners_scored = self.runners.move(result=self.swing.result,outs=self.total_outs,hitter=self.hitter,pitcher=self.pitcher, is_double_play_attempt=self.is_double_play_opportunity)
        self.runs_scored = sum(self.pitcher_runs_allowed.values())

    # ------------------------------------------------------------------
    # ICONS ON THE RESULT, AND A MANAGER'S CALLS IN PLACE OF THE PITCH
    # ------------------------------------------------------------------

    def play_result_icon(self, player: SimPlayer, icon: Icon) -> None:
        """Change the swing's result with an icon, before it's put into play: V rerolls the swing on
        the same chart, HR makes it a home run, S a double, K a strikeout."""
        self.icons_used.append((player.id, player.name, icon))
        match icon:
            case Icon.V:
                chart = self.hitter if self.pitch.result == Result.HITTER_ADVANTAGE else self.pitcher
                dice_roll = self.__random_dice_roll()
                self.swing = Roll(roll=dice_roll, result=chart.result_for_roll(dice_roll))
            case Icon.HR:
                self.swing = Roll(roll=self.swing.roll, result=Result.HOMERUN, adjustment=self.swing.adjustment)
            case Icon.S:
                self.swing = Roll(roll=self.swing.roll, result=Result.DOUBLE, adjustment=self.swing.adjustment)
            case Icon.K:
                self.swing = Roll(roll=self.swing.roll, result=Result.SO, adjustment=self.swing.adjustment)

    @staticmethod
    def can_bunt(runners: Runners) -> bool:
        """A sacrifice bunt needs someone to move up, and nobody on 3rd."""
        return runners.count() > 0 and runners.runner_for_base(3) is None

    def execute_intentional_walk(self) -> None:
        """The defense puts the batter on: no pitch, no swing, runners move up only if forced."""
        self.call = 'ibb'
        if self.total_outs >= 3:
            return
        self.swing = Roll(result=Result.BB)
        self.runners_before_swing = self.runners.snapshot()
        self._resolve_swing()

    def execute_bunt(self) -> None:
        """A sacrifice bunt (the 2004 rule): no pitch; the swing is read off the pitcher's chart. On
        a PU the batter pops out and the runners hold; on anything else he's out and every runner
        moves up one."""
        self.call = 'bunt'
        if self.total_outs >= 3:
            return
        dice_roll = self.__random_dice_roll()
        chart_result = self.pitcher.result_for_roll(dice_roll)
        self.swing = Roll(roll=dice_roll, result=Result.PU if chart_result == Result.PU else Result.SAC)
        self.runners_before_swing = self.runners.snapshot()
        self._resolve_swing()

    def _platoon_nudge(self) -> int:
        """The pip handedness moves this roll: +1 toward the hitter, -1 toward the pitcher, or 0."""
        chance = self.platoon_nudge_odds(self.hitter, self.pitcher, self.rules)
        if not chance or self.rng.random() >= abs(chance):
            return 0
        return 1 if chance > 0 else -1

    @classmethod
    def platoon_nudge_odds(cls, hitter: SimPlayer, pitcher: SimPlayer, rules: GameRules) -> float:
        """How often handedness moves a roll a pip in this matchup, below 0 when that's toward the pitcher."""
        if not rules.platoon_roll_adjustment:
            return 0.0
        return cls.platoon_edge(hitter, pitcher) * rules.platoon_roll_adjustment * cls.PLATOON_NUDGE_CHANCE

    @staticmethod
    def platoon_edge(hitter: SimPlayer, pitcher: SimPlayer) -> int:
        """+1 when the hitter has the handedness advantage (batting opposite the pitcher's
        throwing hand), -1 when they share a hand. A switch hitter always gets to pick the
        opposite side of the plate from the pitcher, so they always count as advantaged."""
        if hitter.hand == Hand.SWITCH:
            return 1
        return 1 if hitter.hand != pitcher.hand else -1

    @staticmethod
    def nudge_odds(occurance_probability: float) -> dict[int, float]:
        """The chance of each nudge `random_plus_or_minus_to_roll` can give."""
        odds = {nudge: 0.0 for nudge in range(-3, 4)}
        reached = 0
        for widest, share in ((3, 4), (2, 2), (1, 1)):
            limit = int(occurance_probability * 100 / share)  # IT DRAWS WHOLE NUMBERS UP TO 100
            for nudge in range(-widest, widest + 1):
                odds[nudge] += (limit - reached) / 100 / (2 * widest + 1)
            reached = limit
        odds[0] += 1 - reached / 100
        return odds

    def random_plus_or_minus_to_roll(self, occurance_probability:float = 0.25) -> int:
        """A small symmetric nudge to a dice roll so identical matchups don't replay identically.
        A nudge lands on `occurance_probability` of rolls; within that, the wider swings are the
        rarer ones - the smallest slice (`/4`) is ±3, the next (`/2`) ±2, the rest ±1. Always 0
        (and no RNG is consumed) when `random_roll_adjustments` is off."""
        if not self.rules.random_roll_adjustments:
            return 0
        randomizer = self.rng.randint(1, 100)
        if randomizer <= occurance_probability * 100 / 4: return self.rng.randint(-3, 3)
        elif randomizer <= occurance_probability * 100 / 2: return self.rng.randint(-2, 2)
        elif randomizer <= occurance_probability * 100: return self.rng.randint(-1, 1)

        return 0

    def check_and_execute_double_play(self, infield_defense: int) -> None:
        """ Validate situation calls for double play attempt. Return Roll object. """

        if not self.is_double_play_opportunity:
            # NO OPPORTUNITY FOR DOUBLE PLAY
            return None

        dice_roll = self.__random_dice_roll()
        double_play_result = Result.OUT if ( (infield_defense + dice_roll) > self.hitter.speed ) else Result.SAFE
        runner = self.runners.runner_for_base(1)
        # `base=0`: THE BATTER RUNNING FROM HOME TO FIRST. `defense`/`target` MIRROR THE TEST ABOVE
        # SO A REPLAY CAN SHOW THE ROLL THE SAME WAY IT SHOWS A STEAL OR AN EXTRA-BASE SEND.
        self.double_play_roll = Roll(roll=dice_roll, result=double_play_result, runner=runner, base=0, defense=infield_defense, target=self.hitter.speed)
        self.outs += int(double_play_result.is_out)

        # `Runners.move` provisionally puts the hitter on first pending this roll (see the DP branch
        # there). A completed DP retires them at first; a SAFE roll is a fielder's choice and they
        # stay put.
        if double_play_result == Result.OUT:

            if runner is not None:
                self.runners.remove_runner(runner.base)

            # REMOVE RUN IF 3 OUTS
            if self.total_outs == 3 and self.runs_scored > 0:
                self.runs_scored -= 1

                # REMOVE EARNED RUN
                pitcher_id = list(self.pitcher_runs_allowed.keys())[0]
                self.pitcher_runs_allowed[pitcher_id] = 0

                # REMOVE RUNNER
                self.runners_scored = []

    def check_and_execute_steal(self, catcher: SimPlayer) -> None:
        catcher_arm = self.catcher_arm(catcher)
        # ASKED BEFORE THE 1B+ STEAL SO A MANAGER'S CALL IS ALWAYS READ IN THE PLATE APPEARANCE IT
        # WAS MADE FOR, EVEN WHEN THE 1B+ TAKES ITS PLACE.
        options = self.steal_options(self.runners, catcher_arm)
        chosen_ids = self.choose_steals(options) if self.choose_steals is not None and options else None

        if self.check_and_execute_single_plus_steal():
            return

        if chosen_ids is not None:
            chosen = self.runnable([option for option in options if option.runner.id in chosen_ids], self.runners)
            if chosen and not (len(chosen) == 1 and self._steal_with_icon(chosen[0].runner)):
                self._run_on_one_throw(RollKind.STEAL, chosen, self.steal_attempts)
            if chosen:
                self.bases_snapshot_after_steal = self.runners.snapshot()
            return

        if self.runners.count() < 1 or self.runners.bases_occupied == [3]:
            return

        runner_on_first = self.runners.runner_for_base(1)
        runner_on_second = self.runners.runner_for_base(2)
        for runner in [runner_on_first, runner_on_second]:
            if runner:
                is_base_open = self.runners.runner_for_base(runner.base + 1) is None
                if is_base_open:
                    # 3RD WITH 2 OUTS IS HARDLY WORTH A BASE, SO THE ICON WAITS
                    if (runner.base == 1 or self.outs_start < 2) and self._steal_with_icon(runner):
                        continue
                    if self.rules.steal_rate == StealRateRule.CARDS:
                        continue
                    option = self.steal_option(runner, catcher_arm)
                    self.steal_chance = option
                    if self.rng.random() < self.steal_attempt_probability(option, catcher_arm):
                        self._run_on_one_throw(RollKind.STEAL, [option], self.steal_attempts)

        if self.steal_attempts:
            self.bases_snapshot_after_steal = self.runners.snapshot()

    def _steal_with_icon(self, runner: Runner) -> bool:
        """SB icon: if his club calls it, `runner` takes the next base without a throw. Returns whether it did."""
        if self.steal_icon is None or not self.steal_icon(runner):
            return False
        self.icons_used.append((runner.id, runner.name, Icon.SB))
        self.steal_attempts.append(Roll(result=Result.SAFE, runner=runner, base=runner.base))
        self.runners.advance_runner(runner.base)
        return True

    def steal_attempt_probability(self, option: Roll, catcher_arm: int) -> float:
        """How often the sim's manager sends the runner in `option` against `catcher_arm`, from his odds of being
        safe, the outs and the base he's going to."""
        # START AT 1% CHANCE
        probability_of_steal_attempt = 1

        # ADD RUNNER'S PROBABILITY OF SUCCESS, SCALED BY THE MANAGER'S STEAL AGGRESSION
        # (`steal_attempt_factor` IS EXACTLY 1.0 FOR A NEUTRAL MANAGER).
        probability_of_safe = self.probability_of_advance(defense=catcher_arm, speed=option.target)
        probability_of_steal_attempt += (probability_of_safe * 85) * self.manager.steal_attempt_factor

        # REMOVE IF 2 OUTS AND RUNNER IS ON SECOND
        if self.outs_start == 2 and option.base == 2:
            probability_of_steal_attempt -= 40

        probability_of_steal_attempt = max(min(probability_of_steal_attempt, 90),1) # ALWAYS LEAVE ROOM TO NOT ATTEMPT

        # THE ABOVE SCORE ONCE GATED A randint(35, 100) DRAW, WHICH IS EQUIVALENT TO A CLOSED-FORM
        # ATTEMPT PROBABILITY OF (score - 34) / 66 FOR ANY SCORE >= 35 (AND EXACTLY 0 BELOW IT - THE
        # GATE'S OWN FLOOR). `league_steal_factor` SCALES THAT FINAL PROBABILITY DIRECTLY, NOT THE
        # SCORE FEEDING INTO IT - SCALING THE SCORE INSTEAD WOULD PUSH BORDERLINE RUNNERS BELOW THE
        # GATE'S 35 FLOOR AND WIPE OUT THEIR ATTEMPTS ENTIRELY RATHER THAN SMOOTHLY THROTTLING
        # EVERYONE THE WAY A REAL YEAR-OVER-YEAR LEAGUE RATE CHANGE WOULD.
        return max(0.0, min(1.0, ((probability_of_steal_attempt - 34) / 66) * self.league_steal_factor * self.manager.steal_score_factor(self.run_margin, self.inning_number)))

    @property
    def send_threshold(self) -> float:
        """The odds of being safe the sim's manager wants before he sends a runner for an extra base."""
        return self.manager.send_threshold(self.run_margin, self.inning_number)

    def check_and_execute_single_plus_steal(self) -> bool:
        """1B+: the batter who hit it takes second automatically on the next plate appearance of
        the same half-inning, as long as second is open. No throw, no roll - recorded as a
        successful steal so it flows through SB stats, narration, and the replay like any other.
        Counts as this plate appearance's one steal, so no other runner tries to steal behind it.
        Returns True when it happened."""
        if not self.single_plus_steal_due(self.was_last_result_single_plus, self.runners):
            return False

        runner = self.runners.runner_for_base(1)
        self.steal_attempts.append(Roll(result=Result.SAFE, runner=runner, base=runner.base))
        self.runners.advance_runner(runner.base)
        self.bases_snapshot_after_steal = self.runners.snapshot()
        return True

    def check_and_execute_advance(self, outfield_defense:int, probability_threshold: Optional[float] = None) -> None:

        # BASE STATE AS THE BALL-IN-PLAY ADVANCEMENT (AND ANY DOUBLE PLAY) LEFT IT, BEFORE ANY
        # EXTRA-BASE SEND ROLLED HERE - THE REPLAY DIFFS THE SWING BEAT AGAINST THIS, THEN THE
        # SEND BEAT FROM THIS TO THE FINAL STATE. ONLY SURFACED IN THE LOG WHEN A SEND ACTUALLY
        # HAPPENED (SEE `Game.simulate`).
        self.bases_snapshot_after_swing = self.runners.snapshot()

        # THE MANAGER SETS THE SEND THRESHOLD, EXACTLY 0.5 FOR A NEUTRAL ONE. AN EXPLICIT ARG STILL WINS.
        threshold = self.send_threshold if probability_threshold is None else probability_threshold

        result_is_advancable = self.total_outs < 3 if self.swing.result == Result.FB else self.swing.result.is_advanceable
        if self.runners.count() < 1 or not result_is_advancable or self.runners.bases_occupied == [1]:
            # NO OPPORTUNITY FOR ADVANCE
            return

        if self.choose_sends is not None:
            options = self.send_options(outfield_defense)
            chosen_ids = self.choose_sends(options) if options else None
            if chosen_ids is not None:
                chosen = self.runnable([option for option in options if option.runner.id in chosen_ids], self.runners)
                if chosen:
                    self._run_on_one_throw(RollKind.ADVANCE, chosen, self.advance_attempts)
                return

        if self.rules.runners_sent == RunnersSentRule.ALL:
            self._send_any_number(self.send_options(outfield_defense), threshold)
            return

        runner_on_second = self.runners.runner_for_base(2) if not self.swing.result == Result.DOUBLE else None
        runner_on_third = self.runners.runner_for_base(3)
        for runner in [runner_on_second, runner_on_third]:
            if runner:
                is_base_open = self.runners.runner_for_base(runner.base + 1) is None
                if is_base_open:
                    # RULEBOOK TARGET: THE RUNNER'S SPEED, +5 IF HE'S GOING HOME, +5 MORE IF THERE
                    # WERE 2 OUTS BEFORE THE SWING.
                    runner_bonus = (5 if runner.base == 3 else 0) + (5 if self.outs_start == 2 else 0)

                    self.send_chance = Roll(runner=runner, base=runner.base, defense=outfield_defense, target=runner.speed + runner_bonus)
                    probability_of_safe = self.probability_of_advance(defense=outfield_defense, speed=runner.speed, runner_bonus=runner_bonus)
                    if probability_of_safe >= threshold:
                        dice_roll, defense = self._throw_roll(RollKind.ADVANCE, Roll(runner=runner, base=runner.base, defense=outfield_defense, target=runner.speed + runner_bonus))
                        advance_result = Result.OUT if ( (defense + dice_roll) > (runner.speed + runner_bonus) ) else Result.SAFE
                        advance_roll = Roll(roll=dice_roll, result=advance_result, runner=runner, base=runner.base, defense=defense, target=runner.speed + runner_bonus)
                        self.advance_attempts.append(advance_roll)
                        self.outs += int(advance_result.is_out)
                        if advance_result == Result.SAFE:
                            if (runner.base + 1) == 4:
                                self.runs_scored += 1
                                self.update_pitcher_runs_dict(pitcher_id=runner.pitcher_id)
                                self.runners_scored.append(runner)
                                self.scored_on_advance.append(runner)
                                self.runners.remove_runner(runner.base)
                            else:
                                self.runners.advance_runner(runner.base)
                        else:
                            self.runners.remove_runner(runner.base)

    def _send_any_number(self, options: list[Roll], threshold: float) -> None:
        """The sim's manager sends every runner it can while the one the defense would throw at is still safe often
        enough (`threshold`), holding whoever makes it too risky, and anyone stuck behind him."""
        while options:
            self.send_chance = self._likeliest_out(options)
            if self.probability_of_advance(defense=self.send_chance.defense, speed=self.send_chance.target) >= threshold:
                self._run_on_one_throw(RollKind.ADVANCE, options, self.advance_attempts)
                return
            options = self.runnable([option for option in options if option is not self.send_chance], self.runners)

    def _throw_roll(self, kind: RollKind, attempt: Roll) -> tuple[int, int]:
        """The fielding club's die on a throw to a base, and the defense it's added to (the
        attempt's, plus a G icon called with it). `throw_gate` is called first, with `attempt` (no
        roll yet) held in `awaiting_throw`, so a game people play can wait on it."""
        if self.throw_gate is not None:
            self.awaiting_throw = attempt
            self.throw_gate(kind)
            self.awaiting_throw = None
        bonus = self.throw_bonus(kind, attempt) if self.throw_bonus is not None else 0
        return self.__random_dice_roll(), attempt.defense + bonus

    # ------------------------------------------------------------------
    # A MANAGER'S BASERUNNING CALLS (TABLETOP RULES): ANY RUNNER WHO CAN GO MAY GO, THE DEFENSE
    # THROWS AT ONE OF THEM, AND EVERY OTHER RUNNER IS SAFE.
    # ------------------------------------------------------------------

    @staticmethod
    def catcher_arm(catcher: Optional[SimPlayer]) -> int:
        """The defense a steal is thrown against: the catcher's arm, 0 with nobody behind the plate."""
        return catcher.defense_for_position_slot(PositionSlot.CA) if catcher else 0

    @staticmethod
    def steal_option(runner: Runner, catcher_arm: int) -> Roll:
        """A steal's throw, before the die: out when the catcher's arm + the roll > the runner's
        Speed. Stealing 3rd adds +5 to the throw, kept as -5 on the runner's target."""
        return Roll(runner=runner, base=runner.base, defense=catcher_arm, target=runner.speed + (-5 if runner.base == 2 else 0))

    @staticmethod
    def single_plus_steal_due(was_last_result_single_plus: bool, runners: Runners) -> bool:
        """Whether the batter who just hit a 1B+ takes 2nd by himself on this pitch (2nd is open)."""
        return was_last_result_single_plus and runners.runner_for_base(1) is not None and runners.runner_for_base(2) is None

    @staticmethod
    def steal_options(runners: Runners, catcher_arm: int) -> list[Roll]:
        """The runners who may steal now: on 1st or 2nd, with the base ahead open or its runner able
        to go too (a double steal). Home is never stolen."""
        candidates = [runner for runner in (runners.runner_for_base(2), runners.runner_for_base(1)) if runner is not None]
        return PlateAppearance.runnable([PlateAppearance.steal_option(runner, catcher_arm) for runner in candidates], runners)

    def send_options(self, outfield_defense: int) -> list[Roll]:
        """The runners who may try for an extra base on this ball in play: anyone on 2nd or 3rd
        but the batter. Target is his Speed, +5 going home, +5 with 2 outs before the swing."""
        two_out_bonus = 5 if self.outs_start == 2 else 0
        candidates = [runner for runner in (self.runners.runner_for_base(3), self.runners.runner_for_base(2)) if runner is not None and runner.id != self.hitter.id]
        options = [
            Roll(runner=runner, base=runner.base, defense=outfield_defense, target=runner.speed + (5 if runner.base == 3 else 0) + two_out_bonus)
            for runner in candidates
        ]
        return self.runnable(options, self.runners)

    @staticmethod
    def runnable(options: list[Roll], runners: Runners) -> list[Roll]:
        """`options` whose runner can actually move up: the base ahead is home, open, or held by a
        runner who is also going. Lead runners first."""
        going: set[str] = set()
        kept: list[Roll] = []
        for option in sorted(options, key=lambda o: -o.base):
            ahead = runners.runner_for_base(option.base + 1) if option.base < 3 else None
            if ahead is None or ahead.id in going:
                going.add(option.runner.id)
                kept.append(option)
        return kept

    def _run_on_one_throw(self, kind: RollKind, chosen: list[Roll], attempts: list[Roll]) -> None:
        """Run every runner in `chosen` (lead runner first) on a single throw: the fielding club
        picks who it throws at, the die decides him, and everyone else moves up safely."""
        target = chosen[0]
        if len(chosen) > 1:
            target_id = self.choose_throw_target(kind, chosen) if self.choose_throw_target is not None else None
            target = next((option for option in chosen if option.runner.id == target_id), None) or self._likeliest_out(chosen)

        dice_roll, defense = self._throw_roll(kind, target)
        thrown_out = (defense + dice_roll) > target.target

        for option in chosen:  # LEAD RUNNER FIRST, SO NOBODY MOVES ONTO A BASE STILL TAKEN
            runner = option.runner
            is_out = option is target and thrown_out
            attempts.append(Roll(
                roll=dice_roll if option is target else 0, result=Result.OUT if is_out else Result.SAFE,
                runner=runner, base=option.base, defense=defense if option is target else option.defense, target=option.target,
            ))
            if is_out:
                self.outs += 1
                self.runners.remove_runner(runner.base)
            elif kind == RollKind.ADVANCE and runner.base == 3:
                # A RUN SCORED ON A SEND STANDS EVEN WHEN THE THROW RETIRES SOMEONE ELSE FOR THE THIRD OUT.
                self.runs_scored += 1
                self.update_pitcher_runs_dict(pitcher_id=runner.pitcher_id)
                self.runners_scored.append(runner)
                self.scored_on_advance.append(runner)
                self.runners.remove_runner(runner.base)
            else:
                self.runners.advance_runner(runner.base)

    @staticmethod
    def _likeliest_out(chosen: list[Roll]) -> Roll:
        """The sim's pick of who to throw at: the runner easiest to retire, the lead runner on a tie."""
        return min(chosen, key=lambda option: (option.target - option.defense, -option.base))

    def probability_of_advance(self, defense:int, speed:int, runner_bonus:int = 0):
        return max(0, (speed + runner_bonus - defense) / 20.0)

    def __random_dice_roll(self, adjustment: int = 0) -> int:
        return max( self.rng.randint(1, 20) + adjustment , 1 )

    @property
    def is_double_play_opportunity(self) -> bool:
        return self.total_outs < 3 and self.swing.result == Result.GB and (self.runners.runner_for_base(1) is not None)

    @property
    def _pitcher_had_advantage(self) -> bool:
        return self.pitch.result == Result.PITCHER_ADVANTAGE

    @property
    def _hitter_had_advantage(self) -> bool:
        return self.pitch.result == Result.HITTER_ADVANTAGE

    @property
    def _result_totals(self) -> dict[str, int]:
        """The result's own stat: its count, a sacrifice as SH, an intentional walk as BB and IBB."""
        if self.swing.result == Result.SAC:
            return {_SH: 1}
        totals = {self.swing.result.value: 1}
        if self.call == 'ibb':
            totals[_IBB] = 1
        return totals

    @property
    def pitcher_stats(self) -> Stats:
        return _stat_event(
            id=self.pitcher.id,
            name=self.pitcher.name,
            player_type=PlayerType.PITCHER,
            position=self.pitcher.position_slot.value,
            team=self.pitcher.team,
            command=self.pitcher.chart.command,
            totals={
                _PA: 1,
                _AB: int(self.swing.result.count_as_ab),
                _HITS: int(self.swing.result.is_hit),
                **self._result_totals,
                _IP: (self.outs / 3.0),
                _EARNED_RUNS: self.pitcher_runs_allowed.get(self.pitcher.id, 0),
                _HADV: int(self._hitter_had_advantage),
                _PADV: int(self._pitcher_had_advantage),
                _OWN_CHART_OUT: int(self._pitcher_had_advantage and self.swing.result.is_out),
                _HR_OWN_CHART: int(self._pitcher_had_advantage and self.swing.result.value == _HR),
                _SWING_21_PLUS: int(self._pitcher_had_advantage and self.swing.roll > 20),
            },
        )

    @property
    def hitter_stats(self) -> Stats:
        return _stat_event(
            id=self.hitter.id,
            name=self.hitter.name,
            player_type=PlayerType.HITTER,
            position=self.hitter.position_slot.value,
            team=self.hitter.team,
            command=self.hitter.chart.command,
            positions_played={self.hitter.position_slot.value: 1},
            totals={
                _PA: 1,
                _AB: int(self.swing.result.count_as_ab),
                _HITS: int(self.swing.result.is_hit),
                **self._result_totals,
                _RBI: 0 if self.outs > 1 else self.runs_scored,
                _HADV: int(self._hitter_had_advantage),
                _PADV: int(self._pitcher_had_advantage),
                _OWN_CHART_OUT: int(self._hitter_had_advantage and self.swing.result.is_out),
                _SWING_21_PLUS: int(self._hitter_had_advantage and self.swing.roll > 20),
            },
        )

    @property
    def runner_steals_stats_dict(self) -> dict[str, Stats]:
        data: dict[str, Stats] = {}
        for steal_attempt in self.steal_attempts:
            runner = steal_attempt.runner
            key = _SB if steal_attempt.result == Result.SAFE else _CS
            existing = data.get(runner.id)
            if existing is None:
                data[runner.id] = _stat_event(id=runner.id, name=runner.name, player_type=PlayerType.HITTER, totals={key: 1})
            else:
                existing.totals[key] = existing.totals.get(key, 0) + 1
        return data

    @property
    def runner_advances_stats_dict(self) -> dict[str, Stats]:
        return {runner.id: _stat_event(id=runner.id, name=runner.name, player_type=PlayerType.HITTER, totals={_RUNS: 1}) for runner in self.runners_scored}

    @property
    def runner_extra_base_stats_dict(self) -> dict[str, Stats]:
        """Extra-base send attempts (2nd/3rd sent on a hit) - `check_and_execute_advance`'s rolls,
        keyed by the runner who was sent. Mirrors `runner_steals_stats_dict`'s per-runner merge
        shape, but tracks attempt/success as a GDP/GDPa-style pair rather than SB/CS-style
        opposite counters, since a send that scores the runner is still a "safe" extra base."""
        data: dict[str, Stats] = {}
        for advance_attempt in self.advance_attempts:
            runner = advance_attempt.runner
            totals = {_XBA: 1, _XB: int(advance_attempt.result == Result.SAFE)}
            existing = data.get(runner.id)
            if existing is None:
                data[runner.id] = _stat_event(id=runner.id, name=runner.name, player_type=PlayerType.HITTER, totals=totals)
            else:
                existing.totals[_XBA] = existing.totals.get(_XBA, 0) + 1
                existing.totals[_XB] = existing.totals.get(_XB, 0) + totals[_XB]
        return data

    @property
    def retired_runners(self) -> list[tuple[str, str, int, str]]:
        """Runners retired on the bases this plate appearance: (id, name, base retired AT, reason).
        `reason` is "steal" | "advance" | "forced" - "forced" covers a runner erased by a fielder's
        choice or double play with no throw/steal roll of their own. This is the single source both
        the narration ("X out at 2nd.") and the structured game log (`GameLogEntry.retired`) read,
        so the two can never disagree about WHO was retired - narration additionally uses `reason`
        to skip a redundant "forced" sentence when the batter's own DP/FC sentence already covers it.

        Walks BOTH `runners_at_start` (pre-steal) and `runners_before_swing` (post-steal,
        pre-swing) - see the comment on `runners_at_start` for why a caught-stealing runner needs
        the earlier snapshot.
        """
        scored_ids = {runner.id for runner in self.runners_scored}
        on_base_ids = {runner.id for runner in self.runners.runners}
        thrown_out = {attempt.runner.id: attempt.base for attempt in self.advance_attempts if attempt.result == Result.OUT}
        caught_stealing = {attempt.runner.id: attempt.base for attempt in self.steal_attempts if attempt.result == Result.OUT}

        retired: list[tuple[str, str, int, str]] = []
        seen_ids: set[str] = set()
        for runner_id, name, base in [*self.runners_at_start, *self.runners_before_swing]:
            if runner_id in seen_ids or runner_id == self.hitter.id or runner_id in scored_ids or runner_id in on_base_ids:
                continue
            seen_ids.add(runner_id)
            if runner_id in caught_stealing:
                retired.append((runner_id, name, caught_stealing[runner_id] + 1, "steal"))
            elif runner_id in thrown_out:
                retired.append((runner_id, name, thrown_out[runner_id] + 1, "advance"))
            else:
                retired.append((runner_id, name, base + 1, "forced"))
        return retired

    def double_play_stats_dict(self, is_pitcher: bool) -> dict[str, Stats]:
        if self.double_play_roll is None:
            return {}
        dp_runner = self.double_play_roll.runner
        stats_totals = {
            _GDP: int(self.double_play_roll.result.is_out),
            _GDPa: 1,
        }
        if is_pitcher:
            return {self.pitcher.id: _stat_event(id=self.pitcher.id, player_type=PlayerType.PITCHER, totals=stats_totals)}
        return {dp_runner.id: _stat_event(id=dp_runner.id, name=dp_runner.name, player_type=PlayerType.HITTER, speed=dp_runner.speed, totals=stats_totals)}

    def prior_pitcher_stats_dict(self) -> dict[str, Stats]:
        return {id: _stat_event(id=id, name=id, player_type=PlayerType.PITCHER, totals={_EARNED_RUNS: runs}) for id, runs in self.pitcher_runs_allowed.items() if id and id != self.pitcher.id}

    @property
    def total_outs(self) -> int:
        return self.outs_start + self.outs

    def last_steal_attempt(self) -> Roll:
        return None if len(self.steal_attempts) == 0 else self.steal_attempts[-1]

    def last_advance_attempt(self) -> Roll:
        return None if len(self.advance_attempts) == 0 else self.advance_attempts[-1]

    def update_pitcher_runs_dict(self, pitcher_id: str) -> None:
        existing_runs_allowed = self.pitcher_runs_allowed.get(pitcher_id, 0)
        self.pitcher_runs_allowed[pitcher_id] = existing_runs_allowed + 1

    @property
    def detail_str(self) -> str:
        """Extra events beyond the pitch/swing (steals, advances, double plays, roll adjustments)."""
        last_steal_attempt = self.last_steal_attempt()
        last_advance_attempt = self.last_advance_attempt()
        return \
            (f" (SB: {last_steal_attempt.result.value} | {last_steal_attempt.runner.name} SPD {last_steal_attempt.runner.speed})" if last_steal_attempt else "") \
            + (f" (ADV: {last_advance_attempt.result.value})" if last_advance_attempt else "") \
            + (f" (DP: {self.double_play_roll.result.value})" if self.double_play_roll else "") \
            + (f" (PADJ: {self.pitch.adjustment})" if self.pitch.adjustment else "") \
            + (f" (SADJ: {self.swing.adjustment})" if self.swing.adjustment else "") \
            + (f" (>20 SWING: {self.swing.roll})" if self.swing.roll > 20 else "")

    @property
    def narration(self) -> 'PlateAppearanceNarrator':
        """Reader-facing wording for this plate appearance. Only valid once every step has run."""
        return PlateAppearanceNarrator(self)

    def summary_str(self) -> str:
        return \
            f"{self.pitcher.name.split(' ')[-1]} v {self.hitter.name.split(' ')[-1]}   P:{self.pitch.result.value.upper()} ({self.pitch.roll})   S:{self.swing.result.value.upper()} ({self.swing.roll})" \
            + self.detail_str
