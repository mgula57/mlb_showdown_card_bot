"""The rules a game is played under, whatever kind of game it is.

`GameRules` says what the game allows. Who makes each call is a separate question, answered by the
game's controller (`controller.py`). Every game takes one: `Game.simulate(rules=...)`. A season keeps
its rules on `SeasonSimulationConfig.rules`, a live game on `LiveMatchSettings.rules`, a Faceoff on
its result. So a rule added here reaches every kind of game without new plumbing.

ADDING A RULE
  1. Add a field. Its default must be how every game played before it worked: games are stored
     with their rules and replayed from them, and a stored game without the new field gets the
     default.
  2. Read it in the engine (`Game.simulate`, `PlateAppearance`, `DefenseRules`), from
     `game.rules` / `team.rules`, never from a separate argument.
  3. Set it in a preset (`season`, `tabletop`) if one of them plays by it.
  4. If players choose it, the client sends it in `rules` (a live game or Faceoff request) and
     `GameRules.from_request` checks it.
"""

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, ValidationError

from ..card.utils.shared_functions import convert_number_to_ordinal


class FatigueRule(str, Enum):
    """Whether a pitcher left in past his IP loses Control for it (`SimPitcher.fatigue_penalty`)."""

    # A CLUB A PERSON MANAGES PAYS IT. THE SIM'S MANAGER IS EXEMPT: IT PULLS TIRED PITCHERS ITSELF
    # AND SOMETIMES LETS A DOMINANT STARTER RUN LONG ON PURPOSE.
    MANAGED = 'managed'
    ALWAYS = 'always'
    OFF = 'off'


class GameRules(BaseModel):
    """What a game allows. Defaults are the sim as seasons have always played it."""

    # UNKNOWN KEYS (A RULE A NEWER CLIENT SENDS, OR ONE SINCE REMOVED) ARE DROPPED, NOT AN ERROR.
    model_config = ConfigDict(frozen=True, extra='ignore')

    # THE CARDS' ICONS (THE TABLETOP'S ADVANCED RULES, `icons.py`).
    icons: bool = False
    fatigue: FatigueRule = FatigueRule.MANAGED
    # SMALL RANDOM +/- NUDGES ON THE PITCH AND SWING, A STAND-IN FOR STRATEGY CARDS
    # (`PlateAppearance.random_plus_or_minus_to_roll`). OFF WHEREVER THE DICE ARE SHOWN, SO THEY'RE
    # THE RAW D20S.
    random_roll_adjustments: bool = True
    # HANDEDNESS: HOW MANY PIPS A SAME- OR OPPOSITE-HANDED MATCHUP SHIFTS THE PITCH AND SWING
    # (`PlateAppearance._platoon_edge`). 0 IS OFF.
    platoon_roll_adjustment: int = 0
    # THE FIRST INNING A BACKUP (A BENCH PLAYER BOUGHT AT THE BENCH DISCOUNT) CAN TAKE THE FIELD OR
    # PINCH HIT IN. THE HOME CLUB CAN PINCH HIT WITH ONE IN THE BOTTOM OF THE INNING BEFORE.
    backup_inning: int = 7

    # ------------------------------------------------------------------
    # PRESETS
    # ------------------------------------------------------------------

    @classmethod
    def season(cls, **overrides: Any) -> 'GameRules':
        """Season, postseason and league games: the sim as it has always played."""
        return cls.model_validate(overrides)

    @classmethod
    def tabletop(cls, **overrides: Any) -> 'GameRules':
        """A game whose dice are shown (a Faceoff, a live game, an MLB game sim): raw d20s."""
        return cls.model_validate({'random_roll_adjustments': False, **overrides})

    @classmethod
    def from_request(cls, raw: Optional[dict], base: Optional['GameRules'] = None) -> 'GameRules':
        """Rules a client chose, over `base` (the tabletop's, left out). Raises `ValueError` with a
        message safe to show."""
        if raw is not None and not isinstance(raw, dict):
            raise ValueError('rules must be an object.')
        base = base or cls.tabletop()
        try:
            return cls.model_validate({**base.model_dump(), **(raw or {})})
        except ValidationError as exc:
            problem = exc.errors()[0]
            raise ValueError(f"rules.{'.'.join(str(part) for part in problem['loc'])}: {problem['msg']}") from exc

    # ------------------------------------------------------------------
    # READING THEM
    # ------------------------------------------------------------------

    def applies_fatigue(self, managed_by_person: bool) -> bool:
        """Whether a club's pitcher pays for fatigue, given whether a person manages the club."""
        if self.fatigue == FatigueRule.MANAGED:
            return managed_by_person
        return self.fatigue == FatigueRule.ALWAYS

    def backups_can_field(self, inning: int) -> bool:
        return inning >= self.backup_inning

    def backups_can_pinch_hit(self, inning: int, is_top: bool) -> bool:
        return inning >= self.backup_inning or (inning == self.backup_inning - 1 and not is_top)

    @property
    def backup_rule_text(self) -> str:
        """The backup rule, as a player reads it in an error."""
        inning, home_inning = (convert_number_to_ordinal(n) for n in (self.backup_inning, self.backup_inning - 1))
        return f"from the {inning} inning (the bottom of the {home_inning} at home)"


SEASON_RULES = GameRules.season()
