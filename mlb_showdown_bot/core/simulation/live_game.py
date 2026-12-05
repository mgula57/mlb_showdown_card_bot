"""A game people play by hand: each seat manages one club, rolls its dice and makes its moves.

What the game is for lives outside it. Two friends, a league fixture, one of your teams against a
club from baseball history: each is a live game between two clubs (any `MatchupClub`), with each
seat played by a person or by the sim. A seat the sim plays is on autopilot from the first pitch
and can't be taken off it.

Nothing about a game in progress is stored but its setup (both clubs, frozen when the game was
created, and a seed) and the ordered list of what each player did. `LiveMatch.replay` rebuilds the
game from those every time, running the same engine as every other sim with a `ScriptedController`
that answers from the action list and stops at the first roll nobody has made yet. A replay is a
few milliseconds for a full game, survives any restart, and can't drift from what was played.

The server's random number generator decides every die. A player's Roll only says "go", so no
client can choose a number.

Turn order, per plate appearance: the defense rolls the pitch, then the offense rolls the swing.
A throw on the bases is the defense's roll too: a runner stealing goes on the pitch, so the defense
throws before the pitch is shown, and a runner sent for an extra base after the ball is in play
waits on the defense's throw before the plate appearance ends.
A substitution is never a turn of its own. Either club can queue one at any time, and it applies at
the next point it can, in the rulebook's order once the defense rolls the pitch (the club at bat
pinch runs and pinch hits, then the defense changes pitchers):
  - a pitching change before that club's next pitch roll is resolved (so on its own pitch turn,
    before the roll that's about to be made);
  - a pinch hitter when the batter he's named for next comes up, provided that batter isn't
    already at the plate and, if he started, has batted once;
  - a pinch runner on the next pitch, for a runner on base now;
  - a defensive change (`DEFENSE`, the whole lineup's spots) when the club next takes the field or
    changes pitchers.
Two of them are turns the game waits on:
  - after a pitching change the club at bat may pinch hit again, or let the batter hit
    (`ANSWER_CHANGE`);
  - a club taking the field without a legal defense (after a pinch hitter or runner) sets one
    (`SET_DEFENSE`), from the sim's suggestion or its own.
Backups (a discounted bench) wait until the 7th to pinch hit or take the field (`defense.py`).
Baserunning is each manager's call, as on the tabletop:
  - a steal is queued by the club at bat while the defense is about to pitch (`STEAL`, its runners),
    and runs on that pitch;
  - after a ball in play that lets runners try for an extra base, the game waits on the club at bat
    to send any of them or hold (`SEND`);
  - when more than one runner goes, the game waits on the defense to pick the one it throws at
    (`THROW_AT`); the others are safe.
Autopilot hands a side's decisions to the sim's own manager, from the point it's switched on.
In a game with every roll by hand (`LiveMatchSettings.every_roll_by_hand`, every game opened since
it was added) a side on autopilot, the sim's seat included, still waits for each of its rolls, and
any player seated in the game makes them, so every die on the field is thrown from a button.
"""

from datetime import date, datetime, timedelta, timezone
from enum import Enum
from random import Random
from typing import Optional

from pydantic import BaseModel

from ..card.showdown_player_card import ShowdownPlayerCard
from ..shared.player_position import PositionSlot
from .controller import GameController, RollKind
from .defense import DefenseAssignment, DefenseRules
from .game import Game
from .inning import Inning
from .matchup import MatchupClub, MatchupError, build_club, play_game, setup_game
from .models import GameLogEntry, GameResult
from .plate_appearance import PlateAppearance, Roll
from .result import Result
from .player import SimPitcher, SimPlayer
from .stats import StatCategory, real_card_id
from .team import SimTeam


class LiveMatchError(MatchupError):
    """An action that can't be taken now. The message is safe to show the player."""


class LiveSide(str, Enum):
    AWAY = 'away'
    HOME = 'home'

    @property
    def other(self) -> 'LiveSide':
        return LiveSide.HOME if self == LiveSide.AWAY else LiveSide.AWAY

    @property
    def schedule_key(self) -> str:
        """The name the club in this seat plays under in the engine (see `build_club`)."""
        return self.value.upper()


class LiveActionKind(str, Enum):
    ROLL = 'roll'
    PITCHING_CHANGE = 'pitching_change'
    PINCH_HIT = 'pinch_hit'
    AUTOPILOT = 'autopilot'
    # BASERUNNING: A STEAL IS QUEUED LIKE A SUBSTITUTION; A SEND OR A THROW IS A TURN THE GAME WAITS ON.
    STEAL = 'steal'
    SEND = 'send'
    THROW_AT = 'throw_at'
    # LINEUP: A PINCH RUNNER OR A DEFENSIVE CHANGE IS QUEUED; AN ANSWER TO A PITCHING CHANGE AND A
    # DEFENSE SET TO TAKE THE FIELD ARE TURNS.
    PINCH_RUN = 'pinch_run'
    DEFENSE = 'defense'
    ANSWER_CHANGE = 'answer_change'
    SET_DEFENSE = 'set_defense'


# ACTIONS THE GAME STOPS AND WAITS FOR, IN ORDER. EVERYTHING ELSE IS QUEUED UNTIL IT CAN APPLY.
_TURN_KINDS = frozenset({LiveActionKind.ROLL, LiveActionKind.SEND, LiveActionKind.THROW_AT, LiveActionKind.ANSWER_CHANGE, LiveActionKind.SET_DEFENSE})
# CALLS MADE BEFORE THE PLATE APPEARANCE STARTS, SO NO MATCHUP IS LOCKED IN WHILE THE GAME WAITS ON ONE.
_BEFORE_PITCH_DECISIONS = frozenset({LiveActionKind.ANSWER_CHANGE, LiveActionKind.SET_DEFENSE})


class LiveAction(BaseModel):
    """One thing a player did, in the order it happened. Card ids are bare (as the client knows them)."""

    side: LiveSide
    kind: LiveActionKind
    roll: Optional[RollKind] = None
    # PITCHING_CHANGE: THE RELIEVER COMING IN. PINCH_HIT / PINCH_RUN / ANSWER_CHANGE: THE BENCH
    # PLAYER GOING IN (NONE ON AN ANSWER LETS THE BATTER HIT). THROW_AT: THE RUNNER THROWN AT.
    player_id: Optional[str] = None
    # STEAL / SEND: THE RUNNERS GOING. AN EMPTY SEND HOLDS EVERYONE.
    player_ids: Optional[list[str]] = None
    # PINCH_HIT: THE LINEUP PLAYER HE BATS FOR. PINCH_RUN: THE RUNNER HE RUNS FOR.
    for_player_id: Optional[str] = None
    # DEFENSE / SET_DEFENSE: EVERY BATTING SLOT'S PLAYER AND SPOT AFTER THE CHANGE.
    defense: Optional[list[DefenseAssignment]] = None
    # AUTOPILOT: ON OR OFF.
    enabled: Optional[bool] = None
    # AUTOPILOT: SWITCHED ON BY THE IDLE TIMER RATHER THAN THE PLAYER.
    by_timeout: bool = False


class LiveMatchSettings(BaseModel):
    """Chosen when the game is created."""

    # A SIDE THAT HASN'T MOVED FOR THIS LONG WHILE IT'S ITS TURN GOES ON AUTOPILOT. NONE TURNS THE
    # TIMER OFF, FOR A GAME PLAYED A TURN AT A TIME OVER HOURS OR DAYS.
    idle_autopilot_minutes: Optional[int] = None
    # EVERY ROLL WAITS FOR A PLAYER, A SIDE ON AUTOPILOT'S TOO (ANY SEATED PLAYER ROLLS FOR IT). OFF
    # FOR GAMES STORED BEFORE IT, WHOSE ACTIONS HAVE NO ROLLS FOR THOSE SIDES.
    every_roll_by_hand: bool = False


class RunnerOption(BaseModel):
    """A runner who can go: the base he'd leave and the throw's test (out when `defense` + the
    roll > `target`). `blocked_by` is the runner on the base ahead, who has to go too."""

    runner_id: str
    runner: str
    base: int
    defense: int
    target: int
    blocked_by: Optional[str] = None

    @classmethod
    def from_rolls(cls, options: list[Roll]) -> list['RunnerOption']:
        by_base = {option.base: option for option in options}
        return [
            cls(
                runner_id=real_card_id(option.runner.id), runner=option.runner.name, base=option.base,
                defense=option.defense, target=option.target,
                blocked_by=real_card_id(by_base[option.base + 1].runner.id) if option.base + 1 in by_base else None,
            )
            for option in options
        ]


class PendingRoll(BaseModel):
    """The turn the game is waiting on: a roll, or (`decision`) a baserunning call."""

    side: LiveSide
    # NONE WHILE THE GAME WAITS ON A DECISION RATHER THAN A DIE.
    roll: Optional[RollKind] = None
    # SEND (THE CLUB AT BAT SENDS RUNNERS OR HOLDS THEM), THROW_AT (THE DEFENSE PICKS ITS THROW),
    # ANSWER_CHANGE (THE CLUB AT BAT PINCH HITS AFTER A PITCHING CHANGE, OR DOESN'T) OR SET_DEFENSE
    # (THE CLUB TAKING THE FIELD MAKES ITS DEFENSE LEGAL).
    decision: Optional[LiveActionKind] = None
    # THROW_AT: WHETHER THE RUNNERS ARE STEALING OR TRYING FOR AN EXTRA BASE.
    throw_kind: Optional[RollKind] = None
    # THE RUNNERS THE DECISION IS ABOUT.
    options: list[RunnerOption] = []
    # SET_DEFENSE: THE SIM MANAGER'S LEGAL DEFENSE, AND WHAT'S WRONG WITH THE ONE ON THE FIELD.
    suggested_defense: list[DefenseAssignment] = []
    problems: list[str] = []
    # SET ONCE THE PLATE APPEARANCE HAS STARTED (EVERY ROLL BUT THE PITCH): THE MATCHUP IS LOCKED IN.
    pitcher_id: Optional[str] = None
    hitter_id: Optional[str] = None
    # THE DICE ALREADY ROLLED IN THIS PLATE APPEARANCE, ONCE THEY HAVE BEEN.
    pitch_roll: Optional[int] = None
    pitch_result: Optional[str] = None
    swing_roll: Optional[int] = None
    # A THROW (STEAL, ADVANCE): THE RUNNER, THE BASE HE'S LEAVING, AND THE TEST - OUT WHEN
    # `defense` + THE ROLL > `target` (HIS SPEED WITH THE BASE'S BONUS).
    runner_id: Optional[str] = None
    runner: Optional[str] = None
    base: Optional[int] = None
    defense: Optional[int] = None
    target: Optional[int] = None


class LiveSideState(BaseModel):
    """What one club can do right now, for its manager's controls."""

    side: LiveSide
    autopilot: bool
    pitcher_id: str
    # TAKEN OFF THE NEXT PITCH FOR FATIGUE: INNINGS PAST HIS IP, LESS 1 IP PER 3 RUNS (`SimPitcher.fatigue_penalty`).
    pitcher_fatigue: int = 0
    # WHETHER THE SIM'S MANAGER WOULD PULL HIM NOW. A HINT, NEVER FORCED ON A PERSON.
    pitcher_is_tired: bool = False
    available_reliever_ids: list[str] = []
    bench_ids: list[str] = []
    # BATTING ORDER, CURRENT OCCUPANT OF EACH SLOT.
    lineup_ids: list[str] = []
    due_up_id: str
    # THE BATTER LOCKED IN AT THE PLATE, WHO CAN NO LONGER BE PINCH HIT FOR.
    at_bat_id: Optional[str] = None
    queued: list[LiveAction] = []
    # THE CLUB AT BAT, WHILE THE DEFENSE IS ABOUT TO PITCH: THE RUNNERS WHO CAN STEAL ON IT, AND
    # EVERY RUNNER ON BASE (WHO CAN BE PINCH RUN FOR).
    steal_options: list[RunnerOption] = []
    runner_ids: list[str] = []
    # EACH LINEUP PLAYER'S SPOT, AND THE SPOTS EACH LINEUP OR BENCH PLAYER MAY PLAY.
    positions: dict[str, PositionSlot] = {}
    eligible_positions: dict[str, list[PositionSlot]] = {}
    # STARTERS WHO HAVEN'T BATTED YET, SO CAN'T BE PINCH HIT FOR.
    unbatted_ids: list[str] = []
    # BENCH PLAYERS BOUGHT AT THE BENCH DISCOUNT, AND WHETHER THEY CAN PINCH HIT IN THE CLUB'S NEXT
    # TURN AT BAT AND TAKE THE FIELD IN ITS NEXT TURN IN IT (`field_inning`).
    backup_ids: list[str] = []
    backups_can_pinch_hit: bool = True
    backups_can_field: bool = True
    field_inning: int = 1


class LiveSituation(BaseModel):
    """Where the game stands between plays: the half-inning being played and its outs."""

    inning: int
    is_top: bool
    outs: int = 0


class LiveMatchState(BaseModel):
    seq: int
    game: GameResult
    is_final: bool = False
    winner_side: Optional[LiveSide] = None
    pending: Optional[PendingRoll] = None
    # THE PLATE APPEARANCE THE GAME STOPPED IN THE MIDDLE OF, AS FAR AS IT'S GOT (A STEAL, A SWING),
    # WHILE IT WAITS ON A LATER ROLL IN IT. NOT IN `game.log`, WHICH HOLDS FINISHED PLAYS ONLY.
    play_in_progress: Optional[GameLogEntry] = None
    situation: Optional[LiveSituation] = None
    # EVERY PLAYER ON BOTH CLUBS, BARE CARD ID TO NAME, SO THE CLIENT CAN NAME WHO'S UP OR WARMING
    # UP BEFORE THE CARDS HAVE LOADED.
    player_names: dict[str, str] = {}
    sides: dict[LiveSide, LiveSideState] = {}


class _AwaitingRoll(Exception):
    def __init__(self, pending: PendingRoll) -> None:
        super().__init__(f'awaiting {pending.side.value} {(pending.roll or pending.decision).value}')
        self.pending = pending


class ScriptedController(GameController):
    """Answers the engine from the players' recorded actions, and stops the game at the first roll
    that hasn't been made. Non-roll actions are read as the game reaches them and wait in a queue
    per side until they apply."""

    def applies_fatigue(self, team: SimTeam) -> bool:
        # A CLUB ON AUTOPILOT IS THE SIM'S TO MANAGE, SO IT PLAYS BY THE SIM'S RULES.
        return not self.autopilot[self._side(team)]

    def __init__(
        self, actions: list[LiveAction], side_for_team: dict[int, LiveSide], sim_sides: frozenset[LiveSide] = frozenset(),
        every_roll_by_hand: bool = False,
    ) -> None:
        self._actions = actions
        self._every_roll_by_hand = every_roll_by_hand
        self._next = 0
        self._side_for_team = side_for_team
        self.autopilot = {side: side in sim_sides for side in LiveSide}
        self.queued: dict[LiveSide, list[LiveAction]] = {side: [] for side in LiveSide}
        # A RUNNER PINCH RUN FOR -> HIS PINCH RUNNER, SO A STEAL CALLED FOR THE RUNNER GOES WITH HIS SUB.
        self._ran_for: dict[str, str] = {}

    def _side(self, team: SimTeam) -> LiveSide:
        return self._side_for_team[id(team)]

    def _drain(self) -> None:
        """Read every action up to the next roll."""
        while self._next < len(self._actions) and self._actions[self._next].kind not in _TURN_KINDS:
            action = self._actions[self._next]
            self._next += 1
            if action.kind == LiveActionKind.AUTOPILOT:
                self.autopilot[action.side] = bool(action.enabled)
            else:
                self.queued[action.side].append(action)

    def _pop(self, side: LiveSide, kind: LiveActionKind, for_player_id: Optional[str] = None) -> Optional[LiveAction]:
        for action in self.queued[side]:
            if action.kind == kind and (for_player_id is None or action.for_player_id == for_player_id):
                self.queued[side].remove(action)
                return action
        return None

    @property
    def consumed(self) -> int:
        return self._next

    def choose_pitcher(self, team: SimTeam, suggested: Optional[SimPitcher], inning: Inning) -> Optional[SimPitcher]:
        side = self._side(team)
        self._drain()
        change = self._pop(side, LiveActionKind.PITCHING_CHANGE)
        if change is not None:
            pitcher = next((p for p in team.available_relievers() if real_card_id(p.id) == change.player_id), None)
            if pitcher is None:
                raise LiveMatchError('That reliever is no longer available.')
            return pitcher
        return suggested if self.autopilot[side] else None

    def choose_pinch_hitter(self, team: SimTeam, due_up: SimPlayer, inning: Inning) -> Optional[SimPlayer]:
        side = self._side(team)
        self._drain()
        sub = self._pop(side, LiveActionKind.PINCH_HIT, for_player_id=real_card_id(due_up.id))
        if sub is None:
            return None
        return self._bench_player(team, sub.player_id)

    @staticmethod
    def _bench_player(team: SimTeam, player_id: Optional[str]) -> SimPlayer:
        player = next((p for p in team.bench_hitters() if real_card_id(p.id) == player_id), None)
        if player is None:
            raise LiveMatchError('That player is no longer on the bench.')
        return player

    def answer_pitching_change(self, team: SimTeam, due_up: SimPlayer, inning: Inning) -> Optional[SimPlayer]:
        side = self._side(team)
        if self.autopilot[side] or not team.can_be_pinch_hit_for(due_up) or not any(team.can_pinch_hit(p, inning) for p in team.bench_hitters()):
            return None
        action = self._await_decision(side, LiveActionKind.ANSWER_CHANGE, PendingRoll(
            side=side, decision=LiveActionKind.ANSWER_CHANGE, hitter_id=real_card_id(due_up.id),
        ))
        return self._bench_player(team, action.player_id) if action.player_id else None

    def choose_pinch_runners(self, team: SimTeam, inning: Inning) -> list[tuple[SimPlayer, SimPlayer]]:
        side = self._side(team)
        self._drain()
        on_base = {r.id for r in inning.runners.runners}
        subs: list[tuple[SimPlayer, SimPlayer]] = []
        while (action := self._pop(side, LiveActionKind.PINCH_RUN)) is not None:
            runner = next((p for p in team.batting_order if real_card_id(p.id) == action.for_player_id and p.id in on_base), None)
            # A RUNNER NO LONGER ON BASE HAS NO ONE TO RUN FOR.
            if runner is None:
                continue
            subs.append((self._bench_player(team, action.player_id), runner))
            self._ran_for[action.for_player_id] = action.player_id
        return subs

    def choose_defense(self, team: SimTeam, inning: Inning) -> Optional[list[DefenseAssignment]]:
        self._drain()
        change = self._pop(self._side(team), LiveActionKind.DEFENSE)
        return self._sim_ids(team, change.defense) if change is not None else None

    def fix_defense(self, team: SimTeam, inning: Inning, suggested: list[DefenseAssignment], problems: list[str]) -> Optional[list[DefenseAssignment]]:
        side = self._side(team)
        if self.autopilot[side]:
            return None
        action = self._await_decision(side, LiveActionKind.SET_DEFENSE, PendingRoll(
            side=side, decision=LiveActionKind.SET_DEFENSE, problems=problems,
            suggested_defense=[a.model_copy(update={'for_player_id': real_card_id(a.for_player_id), 'player_id': real_card_id(a.player_id)}) for a in suggested],
        ))
        return self._sim_ids(team, action.defense)

    @staticmethod
    def _sim_ids(team: SimTeam, assignments: Optional[list[DefenseAssignment]]) -> list[DefenseAssignment]:
        """A player's assignments, from the bare card ids the client knows to the engine's ids."""
        sim_id = {real_card_id(p.id): p.id for p in team.position_players}
        return [
            a.model_copy(update={'for_player_id': sim_id.get(a.for_player_id, a.for_player_id), 'player_id': sim_id.get(a.player_id, a.player_id)})
            for a in assignments or []
        ]

    def before_roll(self, kind: RollKind, team: SimTeam, inning: Inning) -> None:
        side = self._side(team)
        self._drain()
        if self.autopilot[side] and not self._every_roll_by_hand:
            return
        if self._next < len(self._actions):
            action = self._actions[self._next]
            if action.side != side or action.kind != LiveActionKind.ROLL or action.roll != kind:
                raise LiveMatchError(f"It's not {action.side.value}'s {action.roll.value if action.roll else action.kind.value}.")
            self._next += 1
            return
        raise _AwaitingRoll(PendingRoll(side=side, roll=kind))

    def choose_steals(self, team: SimTeam, options: list[Roll]) -> Optional[list[str]]:
        side = self._side(team)
        self._drain()
        # A STEAL IS FOR THE PITCH IT WAS QUEUED BEFORE, SO IT'S TAKEN OFF THE QUEUE HERE EITHER WAY.
        steal = self._pop(side, LiveActionKind.STEAL)
        if steal is not None:
            ids = {self._ran_for.get(player_id, player_id) for player_id in steal.player_ids or []}
            return [option.runner.id for option in options if real_card_id(option.runner.id) in ids]
        return None if self.autopilot[side] else []

    def choose_sends(self, team: SimTeam, options: list[Roll]) -> Optional[list[str]]:
        side = self._side(team)
        if self.autopilot[side]:
            return None
        action = self._await_decision(side, LiveActionKind.SEND, PendingRoll(side=side, decision=LiveActionKind.SEND, options=RunnerOption.from_rolls(options)))
        ids = set(action.player_ids or [])
        return [option.runner.id for option in options if real_card_id(option.runner.id) in ids]

    def choose_throw_target(self, team: SimTeam, kind: RollKind, options: list[Roll]) -> Optional[str]:
        side = self._side(team)
        if self.autopilot[side]:
            return None
        action = self._await_decision(side, LiveActionKind.THROW_AT, PendingRoll(
            side=side, decision=LiveActionKind.THROW_AT, throw_kind=kind, options=RunnerOption.from_rolls(options),
        ))
        return next((option.runner.id for option in options if real_card_id(option.runner.id) == action.player_id), None)

    def _await_decision(self, side: LiveSide, decision: LiveActionKind, pending: PendingRoll) -> LiveAction:
        """The next action, which has to be `side`'s `decision`, or stop the game to wait on it (`pending`)."""
        self._drain()
        if self._next < len(self._actions):
            action = self._actions[self._next]
            if action.side != side or action.kind != decision:
                raise LiveMatchError(f"It's not {action.side.value}'s {action.kind.value}.")
            self._next += 1
            return action
        raise _AwaitingRoll(pending)


class LiveMatch:
    """One live game between two frozen clubs. Built fresh for every request; holds no game state."""

    def __init__(
        self, clubs: dict[LiveSide, MatchupClub], seed: int,
        cards: dict[LiveSide, dict[str, ShowdownPlayerCard]],
        sim_sides: frozenset[LiveSide] = frozenset(),
        every_roll_by_hand: bool = False,
    ) -> None:
        self.clubs = clubs
        self.seed = seed
        self.cards = cards
        # SEATS THE SIM PLAYS: ON AUTOPILOT FROM THE FIRST PITCH. WAITED ON ONLY FOR ITS ROLLS, AND
        # ONLY WITH `every_roll_by_hand`.
        self.sim_sides = frozenset(sim_sides)
        self.every_roll_by_hand = every_roll_by_hand

    # ------------------------------------------------------------------
    # REPLAY
    # ------------------------------------------------------------------

    def replay(self, actions: list[LiveAction]) -> LiveMatchState:
        """Rebuild the game from its actions, up to the roll it's waiting on or the final out."""
        teams = {side: build_club(self.clubs[side], self.cards[side], schedule_key=side.schedule_key) for side in LiveSide}
        game = setup_game(home=teams[LiveSide.HOME], away=teams[LiveSide.AWAY])
        controller = ScriptedController(actions, side_for_team={id(team): side for side, team in teams.items()}, sim_sides=self.sim_sides,
            every_roll_by_hand=self.every_roll_by_hand,
        )

        pending: Optional[PendingRoll] = None
        try:
            play_game(game, Random(self.seed), controller)
        except _AwaitingRoll as waiting:
            pending = waiting.pending
        if controller.consumed < len(actions) and any(a.kind in _TURN_KINDS for a in actions[controller.consumed:]):
            raise LiveMatchError('The game ended before every roll was used.')

        at_bat = self._locked_matchup(game, pending)
        play_in_progress: Optional[GameLogEntry] = None
        if pending is not None and at_bat is not None:
            pa = game.current_plate_appearance
            update = {'pitcher_id': real_card_id(pa.pitcher.id), 'hitter_id': real_card_id(pa.hitter.id)}
            if not pa.pitch.is_empty():
                update.update(pitch_roll=pa.pitch.roll, pitch_result=pa.pitch.result.value)
            if not pa.swing.is_empty():
                update['swing_roll'] = pa.swing.roll
            if pa.awaiting_throw is not None:
                throw = pa.awaiting_throw
                update.update(runner_id=real_card_id(throw.runner.id), runner=throw.runner.name, base=throw.base, defense=throw.defense, target=throw.target)
            pending = pending.model_copy(update=update)
            play_in_progress = self._play_in_progress(game)

        result = game.as_result().model_copy(update={'date': date.today()})
        if not game.is_game_over:
            # `as_result` only fills the score, box scores and team identities in at the final out.
            result = result.model_copy(update={
                'home_team_identity': game.home_team.identity,
                'away_team_identity': game.away_team.identity,
                'home_score': int(game.home_team.current_game_stats.stat(StatCategory.RUNS_SCORED)),
                'away_score': int(game.away_team.current_game_stats.stat(StatCategory.RUNS_SCORED)),
                'home_box_score': game._build_team_box_score(game.home_team),
                'away_box_score': game._build_team_box_score(game.away_team),
            })

        return LiveMatchState(
            seq=len(actions),
            game=result,
            is_final=game.is_game_over,
            winner_side=(LiveSide.HOME if game.winning_team is teams[LiveSide.HOME] else LiveSide.AWAY) if game.is_game_over else None,
            pending=pending,
            play_in_progress=play_in_progress,
            situation=None if game.is_game_over else LiveSituation(
                inning=game.innings[-1].inning, is_top=game.innings[-1].is_top, outs=game.innings[-1].outs,
            ),
            player_names={real_card_id(p.id): p.name for team in teams.values() for p in (team.position_players + team.rotation.players + team.bullpen.players)},
            sides={
                side: self._side_state(
                    side, teams[side], game, controller, at_bat if side == self._batting_side(game) else None,
                    steal_options=self._steal_options(game, pending) if side == self._batting_side(game) and not game.is_game_over else [],
                    runner_ids=[real_card_id(r.id) for r in game.innings[-1].runners.runners]
                        if side == self._batting_side(game) and not game.is_game_over and pending is not None and pending.roll == RollKind.PITCH else [],
                )
                for side in LiveSide
            },
        )

    @staticmethod
    def _locked_matchup(game: Game, pending: Optional[PendingRoll]) -> Optional[SimPlayer]:
        """The batter at the plate while the game waits on a roll in his plate appearance (anything
        after the pitch roll that opens it), else None."""
        if pending is None or pending.roll == RollKind.PITCH or pending.decision in _BEFORE_PITCH_DECISIONS or game.current_plate_appearance is None:
            return None
        return game.current_plate_appearance.hitter

    @staticmethod
    def _batting_side(game: Game) -> LiveSide:
        return LiveSide.AWAY if game.innings[-1].is_top else LiveSide.HOME

    @classmethod
    def _play_in_progress(cls, game: Game) -> Optional[GameLogEntry]:
        """The plate appearance the game is stopped in, as a log line counting what's happened in it
        so far, or None while nothing has (waiting on a steal throw before anything else)."""
        pa = game.current_plate_appearance
        if pa.bases_snapshot_after_steal is None and pa.swing.is_empty():
            return None
        inning = game.innings[-1]
        runs = {side: int(game.home_team.current_game_stats.stat(StatCategory.RUNS_SCORED) if side == LiveSide.HOME else game.away_team.current_game_stats.stat(StatCategory.RUNS_SCORED)) for side in LiveSide}
        runs[cls._batting_side(game)] += int(pa.runs_scored)
        return game.log_entry(pa, inning=inning, outs=inning.outs + pa.outs, away_score=runs[LiveSide.AWAY], home_score=runs[LiveSide.HOME])

    @staticmethod
    def _steal_options(game: Game, pending: Optional[PendingRoll]) -> list[RunnerOption]:
        """The runners the club at bat can send on the pitch the defense is about to roll: the
        same options the engine reads (`PlateAppearance.steal_options`), none outside that window.
        None after a 1B+, whose batter takes second on this pitch by himself."""
        if pending is None or pending.roll != RollKind.PITCH:
            return []
        inning = game.innings[-1]
        runners = inning.runners
        on_first = runners.runner_for_base(1)
        last = game.current_plate_appearance
        if (last is not None and on_first is not None and last.swing.result == Result.SINGLE_PLUS
                and last.hitter.id == on_first.id and runners.runner_for_base(2) is None):
            return []
        fielding = game.home_team if inning.is_top else game.away_team
        catcher_arm = fielding.catcher.defense_for_position_slot(PositionSlot.CA) if fielding.catcher else 0
        return RunnerOption.from_rolls(PlateAppearance.steal_options(runners, catcher_arm))

    @staticmethod
    def _side_state(side: LiveSide, club: SimTeam, game: Game, controller: ScriptedController, at_bat: Optional[SimPlayer], steal_options: list[RunnerOption], runner_ids: list[str]) -> LiveSideState:
        inning = game.innings[-1]
        pitcher = club.current_pitcher()
        hitter = at_bat if at_bat is not None else club.current_hitter(game=game)
        # THE CLUB'S NEXT TURN AT BAT AND IN THE FIELD: THIS HALF-INNING'S, OR THE NEXT ONE'S.
        is_batting = (side == LiveSide.AWAY) == inning.is_top
        if is_batting:
            bat_inning, bat_is_top = inning.inning, inning.is_top
            field_inning = inning.inning + (0 if inning.is_top else 1)
        else:
            bat_inning, bat_is_top = (inning.inning, False) if inning.is_top else (inning.inning + 1, True)
            field_inning = inning.inning
        bench = club.bench_hitters()
        return LiveSideState(
            side=side,
            autopilot=controller.autopilot[side],
            pitcher_id=real_card_id(pitcher.id),
            pitcher_fatigue=pitcher.fatigue_penalty(inning),
            # NO RNG: THE HINT MUST NOT DRAW FROM THE GAME'S DICE, AND WITHOUT IT THERE'S NO
            # "DOMINANT STARTER STAYS IN" EXTENSION, SO IT SAYS TIRED AS SOON AS HE IS.
            pitcher_is_tired=pitcher.is_tired(inning=inning, ip_adjustment=club.manager.hook_ip_adjustment),
            available_reliever_ids=[real_card_id(p.id) for p in club.available_relievers()],
            bench_ids=[real_card_id(p.id) for p in club.bench_hitters()],
            lineup_ids=[real_card_id(p.id) for p in club.batting_order],
            due_up_id=real_card_id(hitter.id),
            at_bat_id=real_card_id(at_bat.id) if at_bat is not None else None,
            queued=controller.queued[side],
            steal_options=steal_options,
            runner_ids=runner_ids,
            positions={real_card_id(p.id): p.position_slot for p in club.batting_order},
            eligible_positions={real_card_id(p.id): DefenseRules.eligible_slots(p) for p in club.batting_order + bench},
            unbatted_ids=[real_card_id(p.id) for p in club.batting_order if not club.can_be_pinch_hit_for(p)],
            backup_ids=[real_card_id(p.id) for p in club.position_players if club.is_backup(p)],
            backups_can_pinch_hit=DefenseRules.backups_can_pinch_hit(bat_inning, bat_is_top),
            backups_can_field=DefenseRules.backups_can_field(field_inning),
            field_inning=field_inning,
        )

    # ------------------------------------------------------------------
    # MOVES
    # ------------------------------------------------------------------

    def apply(self, actions: list[LiveAction], action: LiveAction) -> LiveMatchState:
        """Check `action` against the game as it stands, then return the game with it applied."""
        state = self.replay(actions)
        self.validate(state, action)
        return self.replay([*actions, action])

    def validate(self, state: LiveMatchState, action: LiveAction) -> None:
        if state.is_final:
            raise LiveMatchError('This game is over.')
        if action.side in self.sim_sides and action.kind != LiveActionKind.ROLL:
            raise LiveMatchError('The sim manages that club.')
        mine = state.sides[action.side]
        # BENCH PLAYERS ALREADY NAMED IN A QUEUED MOVE.
        queued_ids = {a.player_id for a in mine.queued} | {
            d.player_id for a in mine.queued if a.kind == LiveActionKind.DEFENSE for d in a.defense or [] if d.player_id != d.for_player_id
        }
        backups = set(mine.backup_ids)

        if action.kind == LiveActionKind.ROLL:
            if state.pending is None or state.pending.side != action.side or state.pending.roll is None or state.pending.roll != action.roll:
                raise LiveMatchError("It's not your roll.")
        elif action.kind in (LiveActionKind.ANSWER_CHANGE, LiveActionKind.SET_DEFENSE):
            pending = state.pending
            if pending is None or pending.side != action.side or pending.decision != action.kind:
                raise LiveMatchError("It's not your call.")
            if action.kind == LiveActionKind.SET_DEFENSE:
                self._validate_defense(state, mine, action.defense, queued_ids)
            elif action.player_id is not None:
                self._validate_pinch_hitter(mine, action.player_id, queued_ids, backups)
        elif action.kind in (LiveActionKind.SEND, LiveActionKind.THROW_AT):
            pending = state.pending
            if pending is None or pending.side != action.side or pending.decision != action.kind:
                raise LiveMatchError("It's not your call.")
            if action.kind == LiveActionKind.SEND:
                self._validate_runners(pending.options, action.player_ids or [], allow_none=True)
            elif action.player_id not in {option.runner_id for option in pending.options}:
                raise LiveMatchError('That runner is not running.')
        elif action.kind == LiveActionKind.STEAL:
            if not mine.steal_options:
                raise LiveMatchError('No one can steal right now.')
            if any(a.kind == LiveActionKind.STEAL for a in mine.queued):
                raise LiveMatchError('A steal is already on.')
            self._validate_runners(mine.steal_options, action.player_ids or [], allow_none=False)
        elif action.kind == LiveActionKind.PITCHING_CHANGE:
            if action.player_id not in mine.available_reliever_ids or action.player_id in queued_ids:
                raise LiveMatchError('That reliever is not available.')
            if any(a.kind == LiveActionKind.PITCHING_CHANGE for a in mine.queued):
                raise LiveMatchError('A pitching change is already on the way.')
        elif action.kind == LiveActionKind.PINCH_HIT:
            self._validate_pinch_hitter(mine, action.player_id, queued_ids, backups)
            if action.for_player_id not in mine.lineup_ids:
                raise LiveMatchError('That batter is not in the lineup.')
            if action.for_player_id == mine.at_bat_id:
                raise LiveMatchError('He is already at the plate.')
            if action.for_player_id in mine.unbatted_ids:
                raise LiveMatchError(f"{state.player_names.get(action.for_player_id, 'A starter')} has to bat once before anyone hits for him.")
            if any(a.kind == LiveActionKind.PINCH_HIT and a.for_player_id == action.for_player_id for a in mine.queued):
                raise LiveMatchError('A pinch hitter is already set for him.')
        elif action.kind == LiveActionKind.PINCH_RUN:
            if action.player_id not in mine.bench_ids or action.player_id in queued_ids:
                raise LiveMatchError('That player is not available to pinch run.')
            if action.for_player_id not in mine.runner_ids:
                raise LiveMatchError('That runner is not on base, or the next pitch has started.')
            if any(a.kind == LiveActionKind.PINCH_RUN and a.for_player_id == action.for_player_id for a in mine.queued):
                raise LiveMatchError('A pinch runner is already set for him.')
        elif action.kind == LiveActionKind.DEFENSE:
            if any(a.kind == LiveActionKind.DEFENSE for a in mine.queued):
                raise LiveMatchError('A defensive change is already set.')
            self._validate_defense(state, mine, action.defense, queued_ids)
        elif action.kind == LiveActionKind.AUTOPILOT:
            if action.enabled is None or bool(action.enabled) == mine.autopilot:
                raise LiveMatchError('Autopilot is already set that way.')

    @staticmethod
    def _validate_pinch_hitter(mine: LiveSideState, player_id: Optional[str], queued_ids: set[Optional[str]], backups: set[str]) -> None:
        if player_id not in mine.bench_ids or player_id in queued_ids:
            raise LiveMatchError('That player is not available to pinch hit.')
        if player_id in backups and not mine.backups_can_pinch_hit:
            raise LiveMatchError('A backup can only pinch hit from the 7th inning (the bottom of the 6th at home).')

    @staticmethod
    def _validate_defense(state: LiveMatchState, mine: LiveSideState, assignments: Optional[list[DefenseAssignment]], queued_ids: set[Optional[str]]) -> None:
        """A defense names every batting slot once, brings in only free bench players, and is legal
        when the club next takes the field (`DefenseRules.problems`)."""
        assignments = assignments or []
        if sorted(a.for_player_id for a in assignments) != sorted(mine.lineup_ids):
            raise LiveMatchError('Set a spot for everyone in the lineup.')
        player_ids = [a.player_id for a in assignments]
        if len(set(player_ids)) != len(player_ids):
            raise LiveMatchError('A player can only be in the lineup once.')
        entering = {a.player_id for a in assignments if a.player_id != a.for_player_id}
        if any(player_id not in mine.bench_ids or player_id in queued_ids for player_id in entering):
            raise LiveMatchError('That player is not on the bench.')
        problems = DefenseRules.problems(
            [(a.player_id, a.position) for a in assignments], eligible=mine.eligible_positions, names=state.player_names,
            backup_ids=set(mine.backup_ids), entering_ids=entering, field_inning=mine.field_inning,
        )
        if problems:
            raise LiveMatchError(problems[0])

    @staticmethod
    def _validate_runners(options: list[RunnerOption], player_ids: list[str], allow_none: bool) -> None:
        """The runners picked are among `options`, and each one's base ahead is open or its runner
        is going too."""
        by_id = {option.runner_id: option for option in options}
        picked = set(player_ids)
        if not picked and not allow_none:
            raise LiveMatchError('Pick a runner.')
        if any(player_id not in by_id for player_id in picked):
            raise LiveMatchError('That runner can\'t go.')
        for player_id in picked:
            blocker = by_id[player_id].blocked_by
            if blocker is not None and blocker not in picked:
                raise LiveMatchError(f"{by_id[player_id].runner} can't go unless {by_id[blocker].runner} goes too.")

    @staticmethod
    def idle_autopilot_action(state: LiveMatchState, settings: LiveMatchSettings, last_action_at: datetime, now: Optional[datetime] = None) -> Optional[LiveAction]:
        """The autopilot switch the idle timer owes the side being waited on, if its time is up."""
        if settings.idle_autopilot_minutes is None or state.is_final or state.pending is None:
            return None
        # ALREADY ON AUTOPILOT, IT'S WAITING ON A PLAYER TO ROLL FOR IT.
        if state.sides[state.pending.side].autopilot:
            return None
        now = now or datetime.now(timezone.utc)
        if now - last_action_at < timedelta(minutes=settings.idle_autopilot_minutes):
            return None
        return LiveAction(side=state.pending.side, kind=LiveActionKind.AUTOPILOT, enabled=True, by_timeout=True)

