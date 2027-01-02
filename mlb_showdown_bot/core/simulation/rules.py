"""The rules a game is played under, whatever kind of game it is.

`GameRules` says what the game allows. Who makes each call is a separate question, answered by the
game's controller (`controller.py`). Every game takes one: `Game.simulate(rules=...)`. A season keeps
its rules on `SeasonSimulationConfig.rules`, a league on `LeagueSettings.game_rules`, a live game on `LiveMatchSettings.rules`, a Faceoff on
its result. So a rule added here reaches every kind of game without new plumbing.

Games come in three kinds (`GameKind`), each with its preset: a season sim, a live game people play,
and a single game the sim plays for both clubs (a Faceoff or an MLB game sim). The last two show
their dice, so both play the tabletop's rules.

ADDING A RULE
  1. Add a field. Its default must be how every game played before it worked: games are stored
     with their rules and replayed from them, and a stored game without the new field gets the
     default.
  2. Read it in the engine (`Game.simulate`, `PlateAppearance`, `DefenseRules`), from
     `game.rules` / `team.rules`, never from a separate argument.
  3. Set it in a preset (`season`, `tabletop`) if one of them plays by it.
  4. If players choose it, give the field `json_schema_extra=_choosable(...)`: its section
     (`RuleSection`, the editor's grouping), label, help line, a summary of a few words, options, and the kinds of game it's chosen for (leave a kind out when its games can't
     use it, like a dice nudge the live board wouldn't show; `option_kinds` does the same for one
     option). That puts it in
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
    # ONE GAME THE SIM PLAYS FOR BOTH CLUBS: FACEOFFS AND MLB GAME SIMS. THE DICE ARE SHOWN
    SIMULATED = 'simulated'
    # LIVE GAMES, A FACEOFF PLAYED LIVE INCLUDED: THE DICE ARE SHOWN, AND PEOPLE MAKE THE CALLS
    TABLETOP = 'tabletop'


class FatigueRule(str, Enum):
    """Whether a pitcher left in past his IP loses Control for it (`SimPitcher.fatigue_penalty`)."""

    # A CLUB A PERSON MANAGES PAYS IT. THE SIM'S MANAGER IS EXEMPT: IT PULLS TIRED PITCHERS ITSELF
    # AND SOMETIMES LETS A DOMINANT STARTER RUN LONG ON PURPOSE. ONLY A LIVE GAME HAS SUCH A CLUB, SO
    # IT'S ONLY OFFERED THERE: ANYWHERE ELSE IT'S THE SAME AS OFF.
    MANAGED = 'managed'
    ALWAYS = 'always'
    OFF = 'off'


class StarterHookRule(str, Enum):
    """What the sim's manager goes by to pull a starter who's giving up runs (`SimPitcher.is_tired`)."""

    # THE RUNS HE'S ALLOWED, WEIGHED AGAINST THE SCORE AND HOW WORN THE BULLPEN IS (`SimTeam.starter_slack`).
    SITUATION = 'situation'
    # THE RUNS ALONE
    RUNS = 'runs'


class StealRateRule(str, Enum):
    """How often the sim's manager sends runners to steal (`PlateAppearance.steal_attempt_probability`)."""

    # SCALED TO THE SEASON'S REAL STOLEN BASES (`league_steal_factor`)
    ERA = 'era'
    # THE SAME IN EVERY SEASON
    FLAT = 'flat'
    # ONLY WHAT THE CARDS GIVE: A 1B+'S FREE BASE, AND THE SB ICON
    CARDS = 'cards'


class RunnersSentRule(str, Enum):
    """How many runners the sim's manager sends for an extra base on one hit."""

    ONE = 'one'
    # THE RULEBOOK'S: ANY NUMBER GO, THE DEFENSE THROWS AT ONE, AND THE REST ARE SAFE
    ALL = 'all'


class ExtraInningRunnerRule(str, Enum):
    """Whether each half-inning from the 10th starts with a runner on 2nd. Never in the postseason."""

    OFF = 'off'
    ON = 'on'
    # ONLY IN SEASONS THAT HAD HIM (`EXTRA_INNING_RUNNER_SINCE`)
    ERA = 'era'


class FreshArmsRule(str, Enum):
    """How much a reliever's recent innings count against him when the sim picks who comes in."""

    OFF = 'off'
    STANDARD = 'standard'
    STRONG = 'strong'

    @property
    def workload_scale(self) -> float:
        """How heavily his recent innings weigh (`SimPitcher.situational_fit`)."""
        return {FreshArmsRule.OFF: 0.0, FreshArmsRule.STANDARD: 1.0, FreshArmsRule.STRONG: 2.0}[self]


class TiredControlRule(str, Enum):
    """Control a pitcher loses for each inning past his IP."""

    ONE = 'one'
    # 1 FOR THE FIRST, 2 FOR EACH ONE AFTER IT
    RISING = 'rising'
    TWO = 'two'
    THREE = 'three'

    def control_lost(self, innings_over: int) -> int:
        """All he's lost by the time he's `innings_over` past his IP."""
        if self == TiredControlRule.RISING:
            return max(2 * innings_over - 1, 0)
        return {TiredControlRule.ONE: 1, TiredControlRule.TWO: 2, TiredControlRule.THREE: 3}[self] * innings_over


class TiredRelieverRule(str, Enum):
    """What a reliever who's over the bullpen's rest limits can do today."""

    SIT = 'sit'
    # THE RULEBOOK'S: HE STARTS AT IP 0, SO HE'S PAST IT FROM HIS FIRST PITCH
    PITCH = 'pitch'


class RotationRule(str, Enum):
    """Who starts a regular-season game. The postseason always goes by rest."""

    # THE NEXT MAN UP, HOWEVER MANY DAYS OFF THERE WERE
    TURN = 'turn'
    # THE HIGHEST IN THE ROTATION WHO'S RESTED (`Rotation.starter_for_date`), SO DAYS OFF SKIP THE BACK OF IT
    REST = 'rest'


# THE FIRST SEASON EXTRA INNINGS STARTED WITH A RUNNER ON 2ND, AND THE FIRST INNING HE'S THERE
EXTRA_INNING_RUNNER_SINCE = 2020
FIRST_EXTRA_INNING = 10


class RulePart(str, Enum):
    """The parts of a rules editor, each holding some of its sections, in this order."""

    IN_GAME = 'in_game'
    # WHAT CARRIES FROM ONE GAME TO THE NEXT, SO IT MEANS NOTHING IN A GAME ON ITS OWN
    BETWEEN_GAMES = 'between_games'
    # HOW THE SIM MANAGES A CLUB, WHICH A PERSON PLAYING DECIDES FOR THEMSELVES, AND ITS DICE NUDGES
    SIM_ONLY = 'sim_only'

    @property
    def label(self) -> str:
        return {RulePart.IN_GAME: 'In a Game', RulePart.BETWEEN_GAMES: 'Between Games', RulePart.SIM_ONLY: 'Sim Only'}[self]


class RuleSection(str, Enum):
    """The groups a rules editor shows the rules in, in this order. A part's sections go together."""

    CARDS = 'cards'
    PITCHING = 'pitching'
    BASES = 'bases'
    SUBSTITUTIONS = 'substitutions'
    ROTATION = 'rotation'
    BULLPEN_REST = 'bullpen_rest'
    DAYS_OFF = 'days_off'
    MANAGING = 'managing'
    DICE = 'dice'

    @property
    def label(self) -> str:
        return {
            RuleSection.CARDS: 'Cards',
            RuleSection.PITCHING: 'Pitching',
            RuleSection.BASES: 'On the Bases',
            RuleSection.SUBSTITUTIONS: 'Substitutions',
            RuleSection.ROTATION: 'Rotation',
            RuleSection.BULLPEN_REST: 'Bullpen Rest',
            RuleSection.DAYS_OFF: 'Days Off',
            RuleSection.MANAGING: 'Managing',
            RuleSection.DICE: 'Dice Rolls',
        }[self]

    @property
    def part(self) -> RulePart:
        if self in (RuleSection.ROTATION, RuleSection.BULLPEN_REST, RuleSection.DAYS_OFF):
            return RulePart.BETWEEN_GAMES
        return RulePart.SIM_ONLY if self in (RuleSection.MANAGING, RuleSection.DICE) else RulePart.IN_GAME


class RulePartDescriptor(BaseModel):
    key: RulePart
    label: str


class RuleSectionDescriptor(BaseModel):
    key: RuleSection
    label: str
    part: RulePartDescriptor


class RuleOption(BaseModel):
    value: Any
    label: str
    # THE KINDS OF GAME IT'S OFFERED FOR
    game_kinds: list[GameKind]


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
    # THE VALUE EACH KIND OF GAME GETS WHEN NOBODY CHOSE (ITS PRESET)
    defaults: dict[GameKind, Any]
    # THE ONE A SAVED RULESET, WHICH COVERS EVERY KIND, STARTS FROM: A LIVE GAME'S IF IT'S CHOSEN FOR THOSE
    default: Any


def _choosable(
    section: RuleSection, label: str, description: str, options: Optional[list[tuple[Any, str]]] = None,
    game_kinds: tuple[GameKind, ...] = tuple(GameKind), *, summary: str,
    option_kinds: Optional[dict[Any, tuple[GameKind, ...]]] = None,
) -> dict:
    """A field's metadata for the rules editor. Marks it as a rule players choose. `option_kinds` limits
    an option to some of `game_kinds`."""
    return {
        'choosable': True,
        'section': section.value,
        'label': label,
        'description': description,
        'summary': summary,
        'options': [
            {'value': value, 'label': text, 'game_kinds': [kind.value for kind in (option_kinds or {}).get(value, game_kinds)]}
            for value, text in (options or [])
        ],
        'game_kinds': [kind.value for kind in game_kinds],
    }


_INNINGS = range(1, 10)
# GAMES THE SIM MANAGES FOR BOTH CLUBS, WHERE HOW IT MANAGES IS A RULE TO CHOOSE
_SIM_MANAGED = (GameKind.SEASON, GameKind.SIMULATED)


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
    # NOT THE RULEBOOK'S: ITS V REROLLS OUTS ONLY, WHICH NEVER HELPS A PITCHER.
    pitcher_v: bool = Field(False, json_schema_extra=_choosable(
        RuleSection.CARDS, 'V icon for pitchers',
        'Twice a game, a pitcher with the V icon can make the batter reroll a hit or a walk. Needs icons on. Off, only hitters use their V, to reroll an out, as in the official rules.',
        summary='Pitchers can reroll a hit or walk',
    ))
    fatigue: FatigueRule = Field(FatigueRule.MANAGED, json_schema_extra=_choosable(
        RuleSection.PITCHING, 'Pitcher fatigue',
        'A pitcher left in past his IP loses 1 Control for each inning over, and 1 IP for every 3 runs he allows. The bullpen rules can cost relievers more.',
        [
            (FatigueRule.MANAGED.value, 'Clubs a person plays'),
            (FatigueRule.ALWAYS.value, 'Every club'),
            (FatigueRule.OFF.value, 'Off'),
        ],
        summary='Tired pitchers lose Control',
        option_kinds={FatigueRule.MANAGED.value: (GameKind.TABLETOP,)},
    ))
    # THE DEFAULT IS HOW GAMES PLAYED BEFORE THIS WAS A RULE. EVERY PRESET PLAYS BY THE SITUATION.
    starter_hook: StarterHookRule = Field(StarterHookRule.RUNS, json_schema_extra=_choosable(
        RuleSection.MANAGING, 'Pulling starters',
        'How the sim decides to pull a starter who\'s giving up runs. By the situation, he stays in longer when the bullpen has worked a lot lately or the game is lopsided. By runs alone, he\'s out at 5 runs, or sooner if they come early.',
        [
            (StarterHookRule.SITUATION.value, 'By the situation'),
            (StarterHookRule.RUNS.value, 'By runs alone'),
        ],
        summary='When the sim goes to the bullpen',
    ))
    rotation: RotationRule = Field(RotationRule.TURN, json_schema_extra=_choosable(
        RuleSection.ROTATION, 'Rotation on off days',
        'In strict turn, the next starter pitches however many days off there were. By rest, the best starter with 4 days off pitches, so off days skip the back of the rotation. The postseason always goes by rest.',
        [
            (RotationRule.TURN.value, 'Strict turn'),
            (RotationRule.REST.value, 'By rest'),
        ],
        summary='Who starts after a day off',
        game_kinds=(GameKind.SEASON,),
    ))
    # A PITCHER TIRING DURING A GAME, STARTERS INCLUDED. THE CONTROL IS ONLY LOST WHERE `fatigue` APPLIES; RUNS AND WALKS ALSO
    # COUNT TOWARD WHEN THE SIM PULLS HIM (`SimPitcher.is_tired`).
    tired_control_loss: TiredControlRule = Field(TiredControlRule.ONE, json_schema_extra=_choosable(
        RuleSection.PITCHING, 'Control lost past his IP',
        'What a pitcher loses for each inning he pitches in past his IP. "-1, then -2" is 1 for the first and 2 more for each one after. Needs pitcher fatigue on.',
        [
            (TiredControlRule.ONE.value, '-1 each'),
            (TiredControlRule.RISING.value, '-1, then -2'),
            (TiredControlRule.TWO.value, '-2 each'),
            (TiredControlRule.THREE.value, '-3 each'),
        ],
        summary='How much a tired pitcher loses',
    ))
    runs_per_ip: int = Field(3, ge=0, le=3, json_schema_extra=_choosable(
        RuleSection.PITCHING, 'Runs that tire a pitcher',
        'A pitcher loses 1 IP each time he allows this many runs, so he tires sooner. It only lasts for that game.',
        [(0, 'Never'), (1, 'Every run'), (2, 'Every 2'), (3, 'Every 3')],
        summary='Runs that cost a pitcher an inning',
    ))
    walks_per_ip: int = Field(0, ge=0, le=4, json_schema_extra=_choosable(
        RuleSection.PITCHING, 'Walks that tire a pitcher',
        'A pitcher loses 1 IP each time he walks this many batters, on top of any runs. Intentional walks don\'t count. It only lasts for that game.',
        [(0, 'Never'), (2, 'Every 2'), (3, 'Every 3'), (4, 'Every 4')],
        summary='Walks that cost a pitcher an inning',
    ))
    # BULLPEN REST. WHO'S TOO TIRED TO PITCH IS SETTLED BEFORE THE GAME (`Bullpen.rested_ids`), BY HIS
    # INNINGS OVER A FEW DAYS, DAYS PITCHED IN A ROW AND GOING PAST HIS IP. `tired_relievers` SAYS WHAT THAT
    # MEANS, AND `reliever_fresh_arms` ONLY WEIGHS ON WHO COMES IN.
    # 0 IS NO LIMIT. SEASONS ONLY: ONE GAME HAS NO DAYS BEFORE IT.
    reliever_innings_limit: int = Field(2, ge=0, le=4, json_schema_extra=_choosable(
        RuleSection.BULLPEN_REST, 'Innings limit',
        'A reliever who pitched this many innings over the last few days sits out today. A low limit can leave nobody rested some days, and then whoever is pitching stays in.',
        [(0, 'No limit'), (1, '1 IP'), (2, '2 IP'), (3, '3 IP'), (4, '4 IP')],
        summary='Innings that earn a reliever a day off',
        game_kinds=(GameKind.SEASON,),
    ))
    reliever_innings_days: int = Field(2, ge=1, le=3, json_schema_extra=_choosable(
        RuleSection.BULLPEN_REST, 'Innings counted over',
        'How many days back the innings limit looks. More days means more rest.',
        [(1, '1 day'), (2, '2 days'), (3, '3 days')],
        summary='How far back the innings limit looks',
        game_kinds=(GameKind.SEASON,),
    ))
    reliever_days_in_a_row: int = Field(0, ge=0, le=3, json_schema_extra=_choosable(
        RuleSection.BULLPEN_REST, 'Days in a row',
        'A reliever who pitched this many days in a row sits out the next one, however short his outings were. At 1, nobody pitches on back-to-back days.',
        [(0, 'No limit'), (1, '1 day'), (2, '2 days'), (3, '3 days')],
        summary='Days pitched in a row before a day off',
        game_kinds=(GameKind.SEASON,),
    ))
    reliever_over_ip_rest: int = Field(0, ge=0, le=3, json_schema_extra=_choosable(
        RuleSection.BULLPEN_REST, 'Rest after going past his IP',
        'How many days a reliever sits after throwing more innings in a day than his IP. Only the innings he threw count, not runs or walks.',
        [(0, 'None'), (1, '1 day'), (2, '2 days'), (3, '3 days')],
        summary='Days off for going past his IP',
        game_kinds=(GameKind.SEASON,),
    ))
    tired_relievers: TiredRelieverRule = Field(TiredRelieverRule.SIT, json_schema_extra=_choosable(
        RuleSection.BULLPEN_REST, 'Relievers who need rest',
        'What happens to a reliever the rest rules above would sit. If he can pitch at IP 0, he comes in only when nobody rested is left, and loses Control from his first pitch if pitcher fatigue is on.',
        [(TiredRelieverRule.SIT.value, 'Sit out'), (TiredRelieverRule.PITCH.value, 'Can pitch at IP 0')],
        summary='Whether a tired reliever can pitch',
        game_kinds=(GameKind.SEASON,),
    ))
    reliever_fresh_arms: FreshArmsRule = Field(FreshArmsRule.STANDARD, json_schema_extra=_choosable(
        RuleSection.BULLPEN_REST, 'Favor fresh arms',
        'How much recent innings count against a reliever when the sim picks between the ones who can pitch. Off, it goes by the situation alone. Closers still get their save chances.',
        [(FreshArmsRule.OFF.value, 'Off'), (FreshArmsRule.STANDARD.value, 'Standard'), (FreshArmsRule.STRONG.value, 'Strong')],
        summary='How much recent work counts',
        game_kinds=(GameKind.SEASON,),
    ))
    # BASERUNNING AND THE CALLS AROUND IT
    steal_rate: StealRateRule = Field(StealRateRule.ERA, json_schema_extra=_choosable(
        RuleSection.MANAGING, 'Stealing',
        'By era, runners go as often as they did that season. At the same rate, every season runs alike. With cards only, the only steals are a 1B+ batter taking 2nd and the SB icon.',
        [
            (StealRateRule.ERA.value, 'By era'),
            (StealRateRule.FLAT.value, 'Same rate'),
            (StealRateRule.CARDS.value, 'Cards only'),
        ],
        summary='How often runners go',
        game_kinds=_SIM_MANAGED,
    ))
    runners_sent: RunnersSentRule = Field(RunnersSentRule.ONE, json_schema_extra=_choosable(
        RuleSection.MANAGING, 'Extra bases',
        'How many runners the sim sends for an extra base on a hit or fly ball. With any number, the defense throws at one of them and the rest are safe, as the official rules have it.',
        [
            (RunnersSentRule.ONE.value, 'One runner'),
            (RunnersSentRule.ALL.value, 'Any number'),
        ],
        summary='Runners sent on one hit',
        game_kinds=_SIM_MANAGED,
    ))
    bunts_and_walks: bool = Field(False, json_schema_extra=_choosable(
        RuleSection.MANAGING, 'Bunts and intentional walks',
        'From the 7th inning of a close game, the sim bunts runners over with weak hitters and walks a great hitter to get to a weaker one.',
        summary='Late-game small ball',
        game_kinds=_SIM_MANAGED,
    ))
    # THE RUNNER IS UNEARNED: HE COUNTS FOR THE SCORE BUT IS CHARGED TO NO PITCHER (`SimTeam.place_extra_inning_runner`).
    extra_inning_runner: ExtraInningRunnerRule = Field(ExtraInningRunnerRule.OFF, json_schema_extra=_choosable(
        RuleSection.BASES, 'Extra-innings runner',
        'Every half-inning from the 10th on starts with a runner on 2nd, the last batter of the inning before. He\'s unearned if he scores. Never in a season\'s postseason.',
        [
            (ExtraInningRunnerRule.OFF.value, 'Off'),
            (ExtraInningRunnerRule.ON.value, 'On'),
            (ExtraInningRunnerRule.ERA.value, f'From {EXTRA_INNING_RUNNER_SINCE}'),
        ],
        summary='Runner on 2nd from the 10th',
        option_kinds={ExtraInningRunnerRule.ERA.value: (GameKind.SEASON,)},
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
    # HANDEDNESS: HOW OFTEN A SAME- OR OPPOSITE-HANDED MATCHUP MOVES THE PITCH AND SWING A PIP
    # (`PlateAppearance.PLATOON_NUDGE_CHANCE`, TIMES THIS). 0 IS OFF. SEASONS ONLY: THE LIVE BOARD DOESN'T SHOW IT.
    platoon_roll_adjustment: int = Field(0, ge=0, le=3, json_schema_extra=_choosable(
        RuleSection.DICE, 'Handedness',
        'Same-handed matchups (RHP vs RHB, LHP vs LHB) move some pitch and swing rolls toward the pitcher; opposite-handed ones, including every switch hitter, toward the hitter. Real-life is a split of about 65 points of OPS.',
        [(0, 'Off'), (1, 'Real-life'), (2, '2x'), (3, '3x')],
        summary='Roll edge for lefty/righty matchups',
        game_kinds=(GameKind.SEASON,),
    ))
    sim_substitutions: bool = Field(False, json_schema_extra=_choosable(
        RuleSection.MANAGING, 'In-game substitutions',
        'Late in close games, the sim pinch hits for weak hitters, pinch runs for slow runners, and brings in better gloves to protect a lead.',
        summary='The sim uses its bench mid-game',
        game_kinds=_SIM_MANAGED,
    ))
    # THE FIRST INNING A BACKUP (A BENCH PLAYER BOUGHT AT THE BENCH DISCOUNT) CAN TAKE THE FIELD OR
    # PINCH HIT IN. THE HOME CLUB CAN PINCH HIT WITH ONE IN THE BOTTOM OF THE INNING BEFORE. WHERE THE
    # SIM MANAGES, IT ONLY MATTERS WITH `sim_substitutions` ON, WHICH NEVER STARTS BEFORE THE 7TH.
    backup_inning: int = Field(7, ge=min(_INNINGS), le=max(_INNINGS), json_schema_extra=_choosable(
        RuleSection.SUBSTITUTIONS, 'Backups can come in',
        'The first inning a backup (a bench player bought at the bench discount) can pinch hit or take the field. The home club can pinch hit with one in the bottom of the inning before. In games the sim manages, this needs in-game substitutions, which start in the 7th.',
        [(inning, convert_number_to_ordinal(inning)) for inning in _INNINGS],
        summary='First inning bench players can enter',
    ))
    # A BUILT TEAM'S BENCH PLAYS BY STARTING ON A REGULAR'S DAY OFF (`playing_time.py`). THIS SCALES THE DAYS OFF, IN PERCENT.
    bench_usage: int = Field(100, ge=0, le=400, json_schema_extra=_choosable(
        RuleSection.DAYS_OFF, 'Bench starts',
        'How often regulars on teams you build get a day off, which is when bench players start. At standard, stars sit about 5 games in 162, cheaper regulars about 20 and cheap catchers about 45. It can\'t go past what the bench can cover, and nobody sits in the postseason.',
        [(0, 'Never'), (25, '0.25x'), (50, '0.5x'), (75, '0.75x'), (100, 'Standard'), (150, '1.5x'), (200, '2x'), (300, '3x'), (400, '4x')],
        summary='How often regulars sit',
        game_kinds=(GameKind.SEASON,),
    ))
    real_playing_time: bool = Field(False, json_schema_extra=_choosable(
        RuleSection.DAYS_OFF, 'Real-life games played',
        'Regulars on teams you build start about as often as they really played: someone who played 120 of 162 games sits about a quarter of the time, as long as the bench can cover. Bench starts scales their days off from there. Off, days off go by points and position.',
        summary='Regulars play as often as they really did',
        game_kinds=(GameKind.SEASON,),
    ))

    # ------------------------------------------------------------------
    # PRESETS
    # ------------------------------------------------------------------

    @classmethod
    def season(cls, **overrides: Any) -> 'GameRules':
        """Season and postseason games. The sim manages every club, so none pays for fatigue by default."""
        return cls.model_validate({'starter_hook': StarterHookRule.SITUATION, 'fatigue': FatigueRule.OFF, **overrides})

    @classmethod
    def league(cls, **overrides: Any) -> 'GameRules':
        """League games. A `season` whose pitchers all tire."""
        return cls.season(**{'fatigue': FatigueRule.ALWAYS, **overrides})

    @classmethod
    def tabletop(cls, **overrides: Any) -> 'GameRules':
        """A live game. Its dice are shown, so they're raw d20s."""
        return cls.model_validate({'random_roll_adjustments': False, 'starter_hook': StarterHookRule.SITUATION, **overrides})

    @classmethod
    def simulated(cls, **overrides: Any) -> 'GameRules':
        """One game the sim plays for both clubs (a Faceoff, an MLB game sim): the `tabletop`'s, except
        that no club is a person's to pay for fatigue."""
        return cls.tabletop(**{'fatigue': FatigueRule.OFF, **overrides})

    @classmethod
    def preset(cls, game_kind: GameKind, **overrides: Any) -> 'GameRules':
        presets = {GameKind.SEASON: cls.season, GameKind.SIMULATED: cls.simulated, GameKind.TABLETOP: cls.tabletop}
        return presets[game_kind](**overrides)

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
            defaults = {kind: cls.preset(kind).choices()[key] for kind in game_kinds}
            descriptors.append(RuleDescriptor(
                key=key,
                section=RuleSectionDescriptor(key=section, label=section.label, part=RulePartDescriptor(key=section.part, label=section.part.label)),
                label=meta['label'],
                description=meta['description'],
                summary=meta['summary'],
                kind='toggle' if cls.model_fields[key].annotation is bool else 'choice',
                options=meta['options'],
                game_kinds=game_kinds,
                defaults=defaults,
                default=defaults.get(GameKind.TABLETOP, defaults[game_kinds[0]]),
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

    def has_extra_inning_runner(self, year: int) -> bool:
        """Whether extra innings start with a runner on 2nd in a game played in `year`."""
        if self.extra_inning_runner == ExtraInningRunnerRule.ERA:
            return year >= EXTRA_INNING_RUNNER_SINCE
        return self.extra_inning_runner == ExtraInningRunnerRule.ON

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
