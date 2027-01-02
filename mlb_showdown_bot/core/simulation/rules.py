"""The rules a game is played under, whatever kind of game it is.

`GameRules` says what the game allows. Who makes each call is a separate question, answered by the
game's controller (`controller.py`). Every game takes one: `Game.simulate(rules=...)`. A season keeps
its rules on `SeasonSimulationConfig.rules`, a league on `LeagueSettings.game_rules`, a live game on `LiveMatchSettings.rules`, a Faceoff on
its result. So a rule added here reaches every kind of game without new plumbing.

Games come in two kinds (`GameKind`), each with its preset: a season sim, and a tabletop game (a
live game or Faceoff), whose dice are shown.

ADDING A RULE
  1. Add a field. Its default must be how every game played before it worked: games are stored
     with their rules and replayed from them, and a stored game without the new field gets the
     default.
  2. Read it in the engine (`Game.simulate`, `PlateAppearance`, `DefenseRules`), from
     `game.rules` / `team.rules`, never from a separate argument.
  3. Set it in a preset (`season`, `tabletop`) if one of them plays by it.
  4. If players choose it, give the field `json_schema_extra=_choosable(...)`: its section
     (`RuleSection`, the editor's grouping), label, help line, a summary of a few words, options, and the kinds of game it's chosen for (leave a kind out when its games can't
     use it, like a dice nudge the live board wouldn't show). That puts it in
     `GameRules.catalog()`, which every rules editor (Account page, game and season setup) draws
     itself from, and in what a saved ruleset keeps (`saved_choices`). The client sends it in a
     game's `rules`, and `GameRules.from_request` takes it for the kinds it's chosen for.
"""

from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..card.utils.shared_functions import convert_number_to_ordinal


class GameKind(str, Enum):
    """The kinds of game a player sets rules for, each with its preset (`GameRules.preset`)."""

    # SEASON SIMS: OPEN SIMS, LOBBIES, A TEAM TAKING OVER A CLUB, AND LEAGUE SEASONS (WHOSE
    # COMMISSIONER CHOOSES, OVER `GameRules.league`)
    SEASON = 'season'
    # LIVE GAMES AND FACEOFFS: THE DICE ARE SHOWN
    TABLETOP = 'tabletop'


class FatigueRule(str, Enum):
    """Whether a pitcher left in past his IP loses Control for it (`SimPitcher.fatigue_penalty`)."""

    # A CLUB A PERSON MANAGES PAYS IT. THE SIM'S MANAGER IS EXEMPT: IT PULLS TIRED PITCHERS ITSELF
    # AND SOMETIMES LETS A DOMINANT STARTER RUN LONG ON PURPOSE.
    MANAGED = 'managed'
    ALWAYS = 'always'
    OFF = 'off'


class StarterHookRule(str, Enum):
    """What the sim's manager goes by to pull a starter who's giving up runs (`SimPitcher.is_tired`)."""

    # THE RUNS HE'S ALLOWED, WEIGHED AGAINST THE SCORE AND HOW WORN THE BULLPEN IS (`SimTeam.starter_slack`).
    SITUATION = 'situation'
    # THE RUNS ALONE
    RUNS = 'runs'


class RuleSection(str, Enum):
    """The groups a rules editor shows the rules in, in this order."""

    CARDS = 'cards'
    PITCHING = 'pitching'
    DICE = 'dice'
    SUBSTITUTIONS = 'substitutions'

    @property
    def label(self) -> str:
        return {
            RuleSection.CARDS: 'Cards',
            RuleSection.PITCHING: 'Pitching',
            RuleSection.DICE: 'Dice Rolls',
            RuleSection.SUBSTITUTIONS: 'Substitutions',
        }[self]


class RuleSectionDescriptor(BaseModel):
    key: RuleSection
    label: str


class RuleOption(BaseModel):
    value: Any
    label: str


class RuleDescriptor(BaseModel):
    """A rule a player can choose, as the rules editor shows it."""

    key: str
    # THE EDITOR'S GROUP FOR IT. THE CATALOG LISTS RULES IN `RuleSection` ORDER.
    section: RuleSectionDescriptor
    label: str
    description: str
    # WHAT IT DOES IN A FEW WORDS, FOR A TILE SHOWING ITS VALUE
    summary: str
    # A TOGGLE IS ON/OFF; A CHOICE PICKS ONE OF `options`.
    kind: Literal['toggle', 'choice']
    options: list[RuleOption] = []
    # THE KINDS OF GAME IT'S CHOSEN FOR. THE OTHERS PLAY THEIR PRESET'S VALUE.
    game_kinds: list[GameKind]
    # THE VALUE A GAME GETS WHEN NOBODY CHOSE (ITS GAME KINDS' PRESET).
    default: Any


def _choosable(
    section: RuleSection, label: str, description: str, options: Optional[list[tuple[Any, str]]] = None,
    game_kinds: tuple[GameKind, ...] = tuple(GameKind), *, summary: str,
) -> dict:
    """A field's metadata for the rules editor. Marks it as a rule players choose."""
    return {
        'choosable': True,
        'section': section.value,
        'label': label,
        'description': description,
        'summary': summary,
        'options': [{'value': value, 'label': text} for value, text in (options or [])],
        'game_kinds': [kind.value for kind in game_kinds],
    }


_INNINGS = range(1, 10)


class GameRules(BaseModel):
    """What a game allows. Defaults are how the sim played before each rule was added."""

    # UNKNOWN KEYS (A RULE A NEWER CLIENT SENDS, OR ONE SINCE REMOVED) ARE DROPPED, NOT AN ERROR.
    model_config = ConfigDict(frozen=True, extra='ignore')

    # THE CARDS' ICONS (THE TABLETOP'S ADVANCED RULES, `icons.py`).
    icons: bool = Field(False, json_schema_extra=_choosable(
        RuleSection.CARDS, 'Icons',
        'Play the icons on each card (V, K, HR, 20 and the rest), called by each manager as the advanced rules have them. Cards from sets before 2003 have none.',
        summary='Special abilities on the cards',
    ))
    fatigue: FatigueRule = Field(FatigueRule.MANAGED, json_schema_extra=_choosable(
        RuleSection.PITCHING, 'Pitcher fatigue',
        'A pitcher left in past his IP loses 1 Control for each inning over, and 1 IP for every 3 runs he allows.',
        [
            (FatigueRule.MANAGED.value, 'Clubs a person plays'),
            (FatigueRule.ALWAYS.value, 'Every club'),
            (FatigueRule.OFF.value, 'Off'),
        ],
        summary='Tired pitchers lose Control',
    ))
    # THE DEFAULT IS HOW GAMES PLAYED BEFORE THIS WAS A RULE. EVERY PRESET PLAYS BY THE SITUATION.
    starter_hook: StarterHookRule = Field(StarterHookRule.RUNS, json_schema_extra=_choosable(
        RuleSection.PITCHING, 'Pulling starters',
        'How the sim decides to pull a starter who\'s giving up runs. By the situation, he stays in longer when the bullpen has worked a lot lately or the game is lopsided. By runs alone, he\'s out at 5 runs, or sooner if they come early.',
        [
            (StarterHookRule.SITUATION.value, 'By the situation'),
            (StarterHookRule.RUNS.value, 'By runs alone'),
        ],
        summary='When the sim goes to the bullpen',
    ))
    # SMALL RANDOM +/- NUDGES ON THE PITCH AND SWING, A STAND-IN FOR STRATEGY CARDS
    # (`PlateAppearance.random_plus_or_minus_to_roll`). OFF WHEREVER THE DICE ARE SHOWN, SO THEY'RE
    # THE RAW D20S: CHOSEN FOR SEASONS ONLY.
    random_roll_adjustments: bool = Field(True, json_schema_extra=_choosable(
        RuleSection.DICE, 'Random roll nudges',
        'Now and then a pitch or swing roll moves up or down 1 to 3, a stand-in for strategy cards, so the same matchup doesn\'t always play out the same way.',
        summary='Some rolls shift by 1 to 3',
        game_kinds=(GameKind.SEASON,),
    ))
    # HANDEDNESS: HOW MANY PIPS A SAME- OR OPPOSITE-HANDED MATCHUP SHIFTS THE PITCH AND SWING
    # (`PlateAppearance._platoon_edge`). 0 IS OFF. SEASONS ONLY: THE LIVE BOARD DOESN'T SHOW IT.
    platoon_roll_adjustment: int = Field(0, ge=0, le=3, json_schema_extra=_choosable(
        RuleSection.DICE, 'Handedness',
        'Same-handed matchups (RHP vs RHB, LHP vs LHB) move the pitch and swing rolls toward the pitcher; opposite-handed ones, including every switch hitter, toward the hitter. 1 is roughly real career platoon splits.',
        [(0, 'Off'), (1, '1'), (2, '2'), (3, '3')],
        summary='Roll edge for lefty/righty matchups',
        game_kinds=(GameKind.SEASON,),
    ))
    # A BUILT TEAM'S BENCH PLAYS BY STARTING ON A REGULAR'S DAY OFF (`playing_time.py`). THIS SCALES THE DAYS OFF, IN PERCENT.
    bench_usage: int = Field(100, ge=0, le=400, json_schema_extra=_choosable(
        RuleSection.SUBSTITUTIONS, 'Bench starts',
        'How often regulars on teams you build get a day off, which is when bench players start. At standard, stars sit about 5 games in 162, cheaper regulars about 20 and cheap catchers about 45. It can\'t go past what the bench can cover, and nobody sits in the postseason.',
        [(0, 'Never'), (25, '0.25x'), (50, '0.5x'), (75, '0.75x'), (100, 'Standard'), (150, '1.5x'), (200, '2x'), (300, '3x'), (400, '4x')],
        summary='How often regulars sit',
        game_kinds=(GameKind.SEASON,),
    ))
    real_playing_time: bool = Field(False, json_schema_extra=_choosable(
        RuleSection.SUBSTITUTIONS, 'Real-life games played',
        'Regulars on teams you build start about as often as they really played: someone who played 120 of 162 games sits about a quarter of the time, as long as the bench can cover. Bench starts scales their days off from there. Off, days off go by points and position.',
        summary='Regulars play as often as they really did',
        game_kinds=(GameKind.SEASON,),
    ))
    # THE FIRST INNING A BACKUP (A BENCH PLAYER BOUGHT AT THE BENCH DISCOUNT) CAN TAKE THE FIELD OR
    # PINCH HIT IN. THE HOME CLUB CAN PINCH HIT WITH ONE IN THE BOTTOM OF THE INNING BEFORE.
    backup_inning: int = Field(7, ge=min(_INNINGS), le=max(_INNINGS), json_schema_extra=_choosable(
        RuleSection.SUBSTITUTIONS, 'Backups can come in',
        'The first inning a backup (a bench player bought at the bench discount) can pinch hit or take the field. The home club can pinch hit with one in the bottom of the inning before.',
        [(inning, convert_number_to_ordinal(inning)) for inning in _INNINGS],
        summary='First inning bench players can enter',
    ))

    # ------------------------------------------------------------------
    # PRESETS
    # ------------------------------------------------------------------

    @classmethod
    def season(cls, **overrides: Any) -> 'GameRules':
        """Season and postseason games."""
        return cls.model_validate({'starter_hook': StarterHookRule.SITUATION, **overrides})

    @classmethod
    def league(cls, **overrides: Any) -> 'GameRules':
        """League games. A `season` whose pitchers all tire: the sim's manager runs every club, so under
        MANAGED nobody would."""
        return cls.season(**{'fatigue': FatigueRule.ALWAYS, **overrides})

    @classmethod
    def tabletop(cls, **overrides: Any) -> 'GameRules':
        """A game whose dice are shown (a Faceoff, a live game, an MLB game sim): raw d20s."""
        return cls.model_validate({'random_roll_adjustments': False, 'starter_hook': StarterHookRule.SITUATION, **overrides})

    @classmethod
    def preset(cls, game_kind: GameKind, **overrides: Any) -> 'GameRules':
        return cls.season(**overrides) if game_kind == GameKind.SEASON else cls.tabletop(**overrides)

    @classmethod
    def from_request(
        cls, raw: Optional[dict], game_kind: GameKind = GameKind.TABLETOP, base: Optional['GameRules'] = None,
    ) -> 'GameRules':
        """Rules a client chose for a game of `game_kind`, over `base` (its preset, left out). Only
        the rules chosen for that kind are taken; the rest stay as `base` has them, so a saved
        ruleset can be sent whole. Raises `ValueError` with a message safe to show."""
        if raw is not None and not isinstance(raw, dict):
            raise ValueError('rules must be an object.')
        base = base or cls.preset(game_kind)
        keys = cls.choosable_keys(game_kind)
        return cls._validated({**base.model_dump(), **{key: value for key, value in (raw or {}).items() if key in keys}})

    @classmethod
    def _validated(cls, data: dict) -> 'GameRules':
        try:
            return cls.model_validate(data)
        except ValidationError as exc:
            problem = exc.errors()[0]
            raise ValueError(f"rules.{'.'.join(str(part) for part in problem['loc'])}: {problem['msg']}") from exc

    # ------------------------------------------------------------------
    # THE ONES PLAYERS CHOOSE
    # ------------------------------------------------------------------

    @classmethod
    def choosable_keys(cls, game_kind: Optional[GameKind] = None) -> list[str]:
        """The rules players choose, for `game_kind` (any kind, left out)."""
        keys = []
        for key, field in cls.model_fields.items():
            meta = field.json_schema_extra or {}
            if meta.get('choosable') and (game_kind is None or game_kind.value in meta['game_kinds']):
                keys.append(key)
        return keys

    @classmethod
    def catalog(cls) -> list[RuleDescriptor]:
        """Every rule players choose, for the rules editor: by section (`RuleSection` order), then
        in field order within one."""
        descriptors = []
        for key in cls.choosable_keys():
            meta = cls.model_fields[key].json_schema_extra
            game_kinds = [GameKind(kind) for kind in meta['game_kinds']]
            section = RuleSection(meta['section'])
            descriptors.append(RuleDescriptor(
                key=key,
                section=RuleSectionDescriptor(key=section, label=section.label),
                label=meta['label'],
                description=meta['description'],
                summary=meta['summary'],
                kind='toggle' if cls.model_fields[key].annotation is bool else 'choice',
                options=meta['options'],
                game_kinds=game_kinds,
                default=cls.preset(game_kinds[0]).choices()[key],
            ))
        section_order = list(RuleSection)
        return sorted(descriptors, key=lambda rule: section_order.index(rule.section.key))

    def choices(self) -> dict[str, Any]:
        """Just the rules players choose, as JSON."""
        dumped = self.model_dump(mode='json')
        return {key: dumped[key] for key in self.choosable_keys()}

    @classmethod
    def saved_choices(cls, raw: Optional[dict]) -> dict[str, Any]:
        """A saved ruleset: every rule players choose, for every kind of game, each over its
        default. A game takes the ones for its kind (`from_request`). Raises `ValueError`."""
        if raw is not None and not isinstance(raw, dict):
            raise ValueError('rules must be an object.')
        defaults = {rule.key: rule.default for rule in cls.catalog()}
        chosen = {key: value for key, value in (raw or {}).items() if key in defaults}
        return cls._validated({**defaults, **chosen}).choices()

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
