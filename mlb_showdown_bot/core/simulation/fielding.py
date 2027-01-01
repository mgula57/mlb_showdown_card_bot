"""What a club's defense was worth: the three plays its Fielding and Arm decide, in runs.

- CA: the catcher's Arm on steals.
- IF: the infield's Fielding on double plays.
- OF: the outfield's Fielding on runners trying for an extra base.

Every plate appearance where a play could have happened is a chance, so a club nobody runs on gets credit too.
Read off a finished plate appearance, so keeping it never touches a roll. Only the sim's own manager is covered: a
league season has nobody else making the calls.
"""

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Callable, ClassVar, Iterable, Optional

from .plate_appearance import PlateAppearance, Roll
from .result import Result


class FieldingGroup(str, Enum):
    CATCHER = 'CA'
    INFIELD = 'IF'
    OUTFIELD = 'OF'


class RunExpectancy:
    """The runs a half-inning still has in it, by who's on and how many are out (MLB, 2010-15)."""

    TABLE = {
        frozenset(): (0.481, 0.254, 0.098),
        frozenset({1}): (0.859, 0.509, 0.224),
        frozenset({2}): (1.100, 0.664, 0.319),
        frozenset({1, 2}): (1.437, 0.884, 0.429),
        frozenset({3}): (1.350, 0.950, 0.353),
        frozenset({1, 3}): (1.784, 1.130, 0.478),
        frozenset({2, 3}): (1.964, 1.376, 0.580),
        frozenset({1, 2, 3}): (2.292, 1.541, 0.752),
    }

    @classmethod
    def value(cls, bases: Iterable[int], outs: int) -> float:
        return cls.TABLE[frozenset(bases)][outs] if outs < 3 else 0.0


@dataclass
class FieldingLine:
    """One group's plays. `runs` is what they added to the offense, below zero when the defense came out ahead."""

    # RATINGS TO WORK EVERY CHANCE OUT AT, WHICH TELLS WHAT A GROUP'S RATING IS WORTH APART FROM THE DICE AND
    # FROM WHO WAS RUNNING
    CURVE_RATINGS: ClassVar[tuple[int, ...]] = tuple(range(-4, 25, 4))

    chances: int = 0
    attempts: int = 0
    outs: int = 0
    rating: float = 0       # THE GROUP'S FIELDING OR ARM, ADDED UP OVER ITS CHANCES
    runs: float = 0
    curve: list[float] = field(default_factory=lambda: [0.0] * len(FieldingLine.CURVE_RATINGS))  # `runs` TO EXPECT AT EACH OF THOSE

    @property
    def average_rating(self) -> float:
        return self.rating / self.chances if self.chances else 0

    def expected_runs(self, rating: float) -> float:
        """What the same chances should have cost with this rating."""
        rating = min(max(rating, self.CURVE_RATINGS[0]), self.CURVE_RATINGS[-1])
        below = max(index for index, known in enumerate(self.CURVE_RATINGS[:-1]) if known <= rating)
        start, end = self.CURVE_RATINGS[below:below + 2]
        return self.curve[below] + (self.curve[below + 1] - self.curve[below]) * (rating - start) / (end - start)

    def add(self, other: 'FieldingLine') -> None:
        self.chances += other.chances
        self.attempts += other.attempts
        self.outs += other.outs
        self.rating += other.rating
        self.runs += other.runs
        self.curve = [mine + theirs for mine, theirs in zip(self.curve, other.curve)]


class FieldingTally:
    """One club's fielding in a game the sim manages, by group."""

    def __init__(self) -> None:
        self.lines = {group: FieldingLine() for group in FieldingGroup}

    def added_to(self, saved: Optional[dict]) -> dict:
        """`saved` (from an earlier call, or None) with this tally added."""
        totals = {}
        for group, line in self.lines.items():
            total = FieldingLine(**(saved or {}).get(group.value, {}))
            total.add(line)
            totals[group.value] = {**asdict(total), 'runs': round(total.runs, 3), 'curve': [round(runs, 3) for runs in total.curve]}
        return totals

    # ------------------------------------------------------------------
    # MARK: - PLAYS
    # ------------------------------------------------------------------

    def record(self, play: PlateAppearance) -> None:
        """Add a finished plate appearance this club was in the field for."""
        if play.steal_chance is not None:
            bases = {base for _, _, base in play.runners_at_start}
            self._record_run(FieldingGroup.CATCHER, play.steal_chance, play.steal_attempts, bases, play.outs_start,
                             lambda arm: play.steal_attempt_probability(play.steal_chance, arm))
        if play.double_play_roll is not None:
            self._record_double_play(play)
        if play.send_chance is not None:
            bases = {base for _, _, base in play.bases_snapshot_after_swing}
            outs = play.total_outs - sum(attempt.result == Result.OUT for attempt in play.advance_attempts)
            target = play.send_chance.target
            self._record_run(FieldingGroup.OUTFIELD, play.send_chance, play.advance_attempts, bases, outs,
                             lambda fielding: float(play.probability_of_advance(fielding, target) >= play.manager.advance_probability_threshold))

    def _record_run(self, group: FieldingGroup, chance: Roll, attempts: list[Roll], bases: set[int], outs: int, goes: Callable[[int], float]) -> None:
        """A runner who could try for the next base, and what came of it. `goes` is how often he tries against a rating."""
        before = RunExpectancy.value(bases, outs)
        held = bases - {chance.base}
        safe = (1 + RunExpectancy.value(held, outs) if chance.base == 3 else RunExpectancy.value(held | {chance.base + 1}, outs)) - before
        out = RunExpectancy.value(held, outs + 1) - before
        is_out = any(attempt.result == Result.OUT for attempt in attempts)
        self.lines[group].add(FieldingLine(
            chances=1, attempts=int(bool(attempts)), outs=int(is_out), rating=chance.defense, runs=(out if is_out else safe) if attempts else 0,
            curve=[goes(rating) * self._cost(chance, rating, safe, out) for rating in FieldingLine.CURVE_RATINGS],
        ))

    def _record_double_play(self, play: PlateAppearance) -> None:
        """The runner on 1st is already out. The throw is for the batter, measured from him beating it."""
        roll = play.double_play_roll
        outs = play.outs_start + 1 + sum(attempt.result == Result.OUT for attempt in play.steal_attempts)
        others = [base + 1 for _, _, base in play.runners_before_swing if base != 1]
        scored, bases = others.count(4), {base for base in others if base < 4}
        safe = RunExpectancy.value(bases | {1}, outs) + scored
        out = RunExpectancy.value(bases, outs + 1) + (scored if outs < 2 else 0) - safe  # NO RUN SCORES ON AN INNING-ENDING ONE
        is_out = roll.result == Result.OUT
        self.lines[FieldingGroup.INFIELD].add(FieldingLine(
            chances=1, attempts=1, outs=int(is_out), rating=roll.defense, runs=out if is_out else 0,
            curve=[self._cost(roll, rating, 0, out) for rating in FieldingLine.CURVE_RATINGS],
        ))

    @staticmethod
    def _cost(throw: Roll, rating: int, safe: float, out: float) -> float:
        """The runs a throw costs on average: he's out when a d20 plus the rating beats his Speed."""
        out_chance = min(max((20 - throw.target + rating) / 20, 0.0), 1.0)
        return out_chance * out + (1 - out_chance) * safe
