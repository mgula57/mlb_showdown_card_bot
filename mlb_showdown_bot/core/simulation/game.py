from dataclasses import dataclass
from datetime import date
from random import Random
from typing import Callable, Optional

from ..card.utils.shared_functions import convert_number_to_ordinal
from ..shared.icon import Icon
from ..shared.player_position import PlayerType
from .controller import AUTO_CONTROLLER, GameController, RollKind
from .icons import GOLD_GLOVE_BONUS, IconBook, IconCall, IconMoment
from .fielding import FieldingTally
from .inning import Inning
from .models import (
    BoxScoreBattingStats,
    BoxScoreBatter,
    BoxScorePitcher,
    BoxScorePitchingStats,
    GameLogEntry,
    GameResult,
    GameStartState,
    GameStuckError,
    InningLineScore,
    LineScoreResult,
    RunnerRef,
    RunnerRollLog,
    SimGameStarter,
    TeamBoxScore,
    TeamLineScoreTotals,
)
from .plate_appearance import PlateAppearance
from .player import SimPitcher
from .result import Result
from .rules import FIRST_EXTRA_INNING, SEASON_RULES, GameRules
from .stats import StatCategory, Stats, real_card_id

_RUNS_SCORED = StatCategory.RUNS_SCORED.value

# STUCK-GAME GUARDS. A NINE-INNING GAME IS ~75 PLATE APPEARANCES; THE LONGEST GAME IN MLB HISTORY
# (26 INNINGS) WAS ~225. THESE CEILINGS SIT AN ORDER OF MAGNITUDE ABOVE ANYTHING PLAUSIBLE, SO
# HITTING ONE MEANS THE PLAY LOOP CAN NO LONGER END THE INNING - A LOGIC BUG, NOT A LONG GAME.
_MAX_PLATE_APPEARANCES_PER_GAME = 2000
_MAX_PLATE_APPEARANCES_PER_HALF_INNING = 150


@dataclass(frozen=True)
class _GoAheadRun:
    """The run that put `team` in front - the moment the official scorer's pitchers of record are
    read off. `winning_pitcher_id` is `team`'s pitcher of record (on the mound for them when their
    offense went ahead); `losing_pitcher_id` is the opponent pitcher charged with that run."""
    team: object
    winning_pitcher_id: str
    losing_pitcher_id: str


def _ip_string(outs: int) -> str:
    return f"{outs // 3}.{outs % 3}"


def _batting_summary(stats) -> str:
    hits = int(stats.stat(StatCategory.HITS))
    at_bats = int(stats.stat(StatCategory.AB))
    doubles = int(stats.stat(StatCategory.DOUBLES))
    triples = int(stats.stat(StatCategory.TRIPLES))
    home_runs = int(stats.stat(StatCategory.HOMERUNS))
    rbi = int(stats.stat(StatCategory.RBI))
    bb = int(stats.stat(StatCategory.BB))
    extras = []
    if doubles: extras.append(f"{doubles} 2B" if doubles > 1 else "2B")
    if triples: extras.append(f"{triples} 3B" if triples > 1 else "3B")
    if home_runs: extras.append(f"{home_runs} HR" if home_runs > 1 else "HR")
    if rbi: extras.append(f"{rbi} RBI")
    if bb: extras.append(f"{bb} BB" if bb > 1 else "BB")
    extra_str = f", {', '.join(extras)}" if extras else ""
    return f"{hits}-{at_bats}{extra_str}"


def _pitching_summary(stats, outs: int) -> str:
    earned_runs = int(stats.stat(StatCategory.EARNED_RUNS))
    strike_outs = int(stats.stat(StatCategory.SO))
    return f"{_ip_string(outs)} IP, {earned_runs} ER, {strike_outs} K"


def _pitching_decision_note(stats) -> str:
    """The pitcher-of-record tag in the MLB feed's `note` shape (e.g. "(W)"), read off the
    W / L / SV that `Game._award_pitcher_decisions` merged into the per-game stats. A blown
    save rides along ("(BS, W)") the way the real box score lists both."""
    tags = [label for category, label in (
        (StatCategory.BLOWN_SAVES, "BS"),
        (StatCategory.WINS, "W"),
        (StatCategory.LOSSES, "L"),
        (StatCategory.SAVES, "SV"),
    ) if stats.stat(category)]
    return f"({', '.join(tags)})" if tags else ""


def _sum_batting_stats(rows: list) -> BoxScoreBattingStats:
    totals = BoxScoreBattingStats()
    for row in rows:
        totals.at_bats += row.stats.at_bats
        totals.runs += row.stats.runs
        totals.hits += row.stats.hits
        totals.doubles += row.stats.doubles
        totals.triples += row.stats.triples
        totals.home_runs += row.stats.home_runs
        totals.rbi += row.stats.rbi
        totals.base_on_balls += row.stats.base_on_balls
        totals.strike_outs += row.stats.strike_outs
        totals.stolen_bases += row.stats.stolen_bases
        totals.caught_stealing += row.stats.caught_stealing
        totals.ground_into_double_play += row.stats.ground_into_double_play
        totals.plate_appearances += row.stats.plate_appearances
    return totals


def _sum_pitching_stats(rows: list) -> BoxScorePitchingStats:
    outs = sum(row.stats.outs for row in rows)
    earned_runs = sum(row.stats.earned_runs for row in rows)
    return BoxScorePitchingStats(
        innings_pitched=_ip_string(outs),
        outs=outs,
        hits=sum(row.stats.hits for row in rows),
        runs=earned_runs,
        earned_runs=earned_runs,
        base_on_balls=sum(row.stats.base_on_balls for row in rows),
        strike_outs=sum(row.stats.strike_outs for row in rows),
        home_runs=sum(row.stats.home_runs for row in rows),
        batters_faced=sum(row.stats.batters_faced for row in rows),
        era=round(9 * earned_runs / (outs / 3.0), 2) if outs > 0 else 0.0,
    )


class Game:

    def __init__(self, index: int, date: date, home_team_name: str, away_team_name: str, home_team_game_number: int, away_team_game_number: int) -> None:
        self.index = index
        self.date = date
        self.home_team_name = home_team_name
        self.away_team_name = away_team_name
        self.home_team_game_number = int(home_team_game_number)
        self.away_team_game_number = int(away_team_game_number)
        self.is_game_over = False
        self.home_team_final_score = 0
        self.away_team_final_score = 0
        self.logs: list[GameLogEntry] = []
        # THE PLATE APPEARANCE IN PROGRESS, FOR A PLAYED GAME THAT STOPS MID-AT-BAT TO WAIT ON A SWING.
        self.current_plate_appearance: Optional[PlateAppearance] = None
        # WHAT THE GAME ALLOWS (`rules.py`), SET IN `simulate`.
        self.rules: GameRules = SEASON_RULES
        # CARD ICONS IN PLAY: ONLY IN A GAME WHOSE RULES PLAY THEM (`GameRules.icons`).
        self.icons: Optional[IconBook] = None
        # THE HALF-INNING IN WHICH THE PREVIOUS PLATE APPEARANCE WAS A 1B+, OR None. COMPARED BY
        # IDENTITY SO THE BATTER'S AUTOMATIC STEAL OF SECOND NEVER CARRIES ACROSS A HALF-INNING.
        self._single_plus_inning: Optional[Inning] = None

        # A REAL POSTSEASON GAME, WHICH HAS NO EXTRA-INNINGS RUNNER. SET IN `setup`.
        self.is_postseason = False

        # SET IN `setup`. NON-None ONLY WHEN RESUMING A GAME ALREADY IN PROGRESS.
        self.start_state: Optional[GameStartState] = None

        # POPULATED IN `finalize_game` - THE LINESCORE IS ALWAYS BUILT, THE BOX SCORE ONLY WHEN
        # `_collect_box_score` IS SET (SEE `simulate`).
        self.linescore: Optional[LineScoreResult] = None
        self.home_box_score: Optional[TeamBoxScore] = None
        self.away_box_score: Optional[TeamBoxScore] = None
        self._collect_box_score = False
        self._keep_innings = True
        # EACH CLUB'S PLAYS IN THE FIELD (`fielding.py`), KEPT ONLY WHEN `simulate` IS ASKED TO.
        self.home_fielding: Optional[FieldingTally] = None
        self.away_fielding: Optional[FieldingTally] = None
        self.innings_played: Optional[int] = None

        # POPULATED IN `finalize_game` FROM `_pitchers_used[0]` - CAPTURED THERE RATHER THAN READ
        # LAZILY IN `as_result` BECAUSE `SimTeam._pitchers_used` IS REBUILT EVERY GAME.
        self.home_starting_pitcher: Optional[SimGameStarter] = None
        self.away_starting_pitcher: Optional[SimGameStarter] = None

    def setup(self, home_team, away_team, start_state: Optional[GameStartState] = None, postseason: bool = False, rules: Optional[GameRules] = None, is_exhibition: bool = False) -> None:
        """Prepare both teams and the inning stack.

        Args:
          start_state: Mid-game state to resume from, for taking over a real game already in
            progress. Omitted (the season/tournament path) starts from the first pitch.
          postseason: Picks the starter by rest (`SimTeam.assign_postseason_starting_pitcher`)
            instead of the regular season's rotation (`RotationRule`), and gives no one the day off.
          rules: The rules `simulate` will play under, for the ones that decide who's in the lineup.
          is_exhibition: A game outside any season, set up like a `postseason` one but not one.
        """

        self.plate_appearances = []
        self.is_postseason = postseason and not is_exhibition
        for team in (home_team, away_team):
            team.is_postseason = postseason
            if rules is not None:
                team.rules = rules
        home_team.add_new_game(game=self, opposing_team=away_team)
        away_team.add_new_game(game=self, opposing_team=home_team)
        self.home_team = home_team
        self.away_team = away_team
        self.start_state = start_state

        self.logs = []
        # EVERY LEAD TAKEN DURING THE SIMULATED PORTION, IN ORDER, AND THE PITCHERS CHARGED WITH A
        # BLOWN SAVE - BOTH RECORDED PLAY BY PLAY IN `_track_lead_changes`, SINCE A LEAD CAN CHANGE
        # HANDS MID-STINT WHERE ENTRY/EXIT SCORE SNAPSHOTS NEVER SEE IT.
        self._go_ahead_runs: list[_GoAheadRun] = []
        self._blown_save_ids: set[str] = set()

        if start_state is None:
            self.innings = [Inning(inning=1, is_top=True)]
            if postseason:
                home_team.assign_postseason_starting_pitcher(game_date=self.date)
                away_team.assign_postseason_starting_pitcher(game_date=self.date)
            else:
                home_team.assign_starting_pitcher(game_date=self.date)
                away_team.assign_starting_pitcher(game_date=self.date)
            return

        # RESUME. THE COMPLETED HALF-INNINGS ARE REBUILT AS PLAYED FRAMES (`outs=3` IS WHAT MAKES
        # `Inning.is_played` TRUE FOR A SCORELESS ONE) SO `_build_linescore` RENDERS ONE CONTINUOUS
        # GAME RATHER THAN RESTARTING AT THE TAKEOVER INNING. THEIR BASERUNNERS ARE GONE, SO THE
        # LEFT-ON-BASE TOTAL COUNTS THE SIMULATED PORTION ONLY.
        self.innings = [
            Inning(inning=half.inning, is_top=half.is_top, outs=3, runs=half.runs)
            for half in start_state.completed_innings
        ]
        self.innings.append(Inning(
            inning=start_state.inning,
            is_top=start_state.is_top,
            outs=start_state.outs,
            runs=start_state.runs,
            runners=start_state.runners.model_copy(deep=True),
        ))
        home_team.resume_from(start_state.home)
        away_team.resume_from(start_state.away)

        # RUNS ALLOWED IS EACH SIDE'S VIEW OF THE OTHER'S SCORE. IT IS SEEDED HERE RATHER THAN IN
        # `resume_from` BECAUSE ONLY THE GAME KNOWS BOTH SIDES - AND `update_wins_and_losses`
        # DECIDES THE WINNER BY COMPARING THE TWO.
        home_team.current_game_stats.add_stat(StatCategory.RUNS_ALLOWED, start_state.away.runs_scored)
        away_team.current_game_stats.add_stat(StatCategory.RUNS_ALLOWED, start_state.home.runs_scored)

    def simulate(self, rng: Random, rules: GameRules = SEASON_RULES, controller: Optional[GameController] = None, collect_log: bool = False, log_callback: Optional[Callable[[str], None]] = None, collect_box_score: bool = False, keep_innings: bool = True, collect_fielding: bool = False):
        """Play the game to the end under `rules` (`rules.py`). `controller` makes each manager
        decision and gates each roll (see `controller.py`); left out, the sim's own manager runs
        both clubs. The rest only say what to keep from the game."""

        controller = controller or AUTO_CONTROLLER
        self.rules = rules
        self.home_team.rules = self.away_team.rules = rules
        self.icons = IconBook(pitcher_v=rules.pitcher_v) if rules.icons else None
        self._collect_box_score = collect_box_score
        self._keep_innings = keep_innings
        if collect_fielding:
            self.home_fielding, self.away_fielding = FieldingTally(), FieldingTally()

        total_pa = 0
        half_inning_pa = 0
        guarded_inning = None
        opening_inning = self.innings[-1]
        self._single_plus_inning = None

        while not self.is_game_over:

            # DEFINE CURRENT PLATE APPEARANCE OBJECTS
            inning = self.innings[-1]

            # STUCK-GAME GUARD. `half_inning_pa` RESETS EACH TIME THE LOOP MOVES TO A NEW `Inning`
            # OBJECT (A NEW ONE IS APPENDED ON THE THIRD OUT), SO A HALF-INNING THAT NEVER RECORDS
            # ITS THIRD OUT TRIPS THE PER-INNING CEILING WHILE A GAME THAT KEEPS OPENING NEW INNINGS
            # WITHOUT A WINNER TRIPS THE PER-GAME ONE. EITHER WAY THE LOOP CANNOT TERMINATE ON ITS
            # OWN - RAISE WITH ENOUGH STATE FOR THE SIM LOG TO EXPLAIN WHAT HAPPENED.
            total_pa += 1
            half_inning_pa = half_inning_pa + 1 if inning is guarded_inning else 1
            guarded_inning = inning
            if total_pa > _MAX_PLATE_APPEARANCES_PER_GAME or half_inning_pa > _MAX_PLATE_APPEARANCES_PER_HALF_INNING:
                raise self._stuck_error(inning=inning, total_pa=total_pa, half_inning_pa=half_inning_pa)

            team_pitching, team_hitting = self.fielding_team, self.batting_team
            # A GAME TAKEN OVER IN PROGRESS HAS ITS RUNNERS ALREADY. PLACED HERE RATHER THAN WHEN THE INNING IS
            # ADDED, SO THE HALF-INNING LEFT UNPLAYED AFTER A WALK-OFF STAYS EMPTY (`Inning.is_played`).
            has_placed_runner = half_inning_pa == 1 and inning is not opening_inning and self._has_extra_inning_runner(inning)
            if has_placed_runner:
                team_hitting.place_extra_inning_runner(inning)
            # A CLUB TAKING THE FIELD MAKES ITS DEFENSIVE CHANGES, AND HAS TO FIELD A LEGAL DEFENSE.
            if half_inning_pa == 1:
                self._set_defense(team_pitching, inning, controller, is_taking_field=True)
            # THE DEFENSE'S PITCH ROLL OPENS THE PLATE APPEARANCE. IN A PLAYED GAME THAT'S WHERE PLAY
            # WAITS, SO BOTH CLUBS' MOVES FOR THIS BATTER ARE IN BY THE TIME THE MATCHUP IS SET BELOW,
            # AND A STEAL PLAYS OUT AFTER THE ROLL. THE MOVES GO IN THE RULEBOOK'S ORDER: THE CLUB AT
            # BAT PINCH RUNS AND PINCH HITS, THE DEFENSE CHANGES PITCHERS (WITH ANY DEFENSIVE CHANGE),
            # AND IF IT DID, THE CLUB AT BAT MAY PINCH HIT AGAIN.
            controller.before_roll(RollKind.PITCH, team_pitching, inning)
            hitter = team_hitting.current_hitter(game=self)
            for pinch_runner, runner in controller.choose_pinch_runners(team_hitting, inning):
                team_hitting.pinch_run(sub=pinch_runner, for_player=runner, runners=inning.runners)
            pinch_hitter = controller.choose_pinch_hitter(team_hitting, hitter, inning)
            if pinch_hitter is not None:
                team_hitting.pinch_hit(sub=pinch_hitter, for_player=hitter)
                hitter = pinch_hitter
            suggested = team_pitching.suggested_pitcher_change(game_date=self.date, inning=inning, runs_allowed=self.score(team_hitting), rng=rng)
            new_pitcher = controller.choose_pitcher(team_pitching, suggested, inning)
            if new_pitcher is not None:
                team_pitching.change_pitcher(new_pitcher, inning)
                self._set_defense(team_pitching, inning, controller, is_taking_field=False)
                pinch_hitter = controller.answer_pitching_change(team_hitting, hitter, inning)
                if pinch_hitter is not None:
                    team_hitting.pinch_hit(sub=pinch_hitter, for_player=hitter)
                    hitter = pinch_hitter
            pitcher = team_pitching.current_pitcher()
            # A MANAGER'S CALLS IN PLACE OF THE PITCH, DEFENSE FIRST: AN INTENTIONAL WALK, THEN A
            # SACRIFICE BUNT (NEVER AFTER A WALK, NOR WITH A RUNNER ON 3RD).
            is_walk = controller.choose_intentional_walk(team_pitching, hitter, inning)
            is_bunt = controller.choose_bunt(team_hitting, inning) and not is_walk and PlateAppearance.can_bunt(inning.runners)
            pitch_icons, pitch_control = self._pitch_icons(team_pitching, pitcher, inning, controller) if not (is_walk or is_bunt) else ([], 0)
            plate_appearance = PlateAppearance(hitter=hitter, pitcher=pitcher, inning=inning, rng=rng, pitcher_fatigue=self.pitcher_fatigue(team_pitching, controller), was_last_result_single_plus=(self._single_plus_inning is inning), manager=team_hitting.manager, year=self.date.year, rules=rules,
                # THE FIELDING CLUB THROWS ON EVERY STEAL AND EXTRA-BASE SEND, SO A PLAYED GAME WAITS ON IT THERE.
                throw_gate=lambda kind, team=team_pitching, half=inning: controller.before_roll(kind, team, half),
                # A MANAGER'S BASERUNNING CALLS: THE OFFENSE SENDS RUNNERS, THE DEFENSE PICKS WHO IT THROWS AT.
                choose_steals=lambda options, team=team_hitting: controller.choose_steals(team, options),
                choose_sends=lambda options, team=team_hitting: controller.choose_sends(team, options),
                choose_throw_target=lambda kind, options, team=team_pitching: controller.choose_throw_target(team, kind, options),
                pitch_control_bonus=pitch_control, run_margin=self.score(team_hitting) - self.score(team_pitching))
            if has_placed_runner:
                # THE FIRST ONE ON, SO A PINCH RUNNER IF HE WAS RUN FOR
                plate_appearance.placed_runner = plate_appearance.runners_at_start[0]
            plate_appearance.icons_used.extend((pitcher.id, pitcher.name, icon) for icon in pitch_icons)
            if self.icons is not None:
                self._attach_icon_hooks(plate_appearance, team_hitting, team_pitching, inning, controller)

            self.current_plate_appearance = plate_appearance

            # ROLL THE DICE
            if is_walk or is_bunt:
                # NO PITCH TO RUN ON: A STEAL CALLED FOR IT IS OFF.
                controller.choose_steals(team_hitting, [])
            if is_walk:
                plate_appearance.execute_intentional_walk()
            elif is_bunt:
                plate_appearance.call = 'bunt'
                controller.before_roll(RollKind.SWING, team_hitting, inning)
                plate_appearance.execute_bunt()
            else:
                plate_appearance.check_and_execute_steal(catcher=team_pitching.catcher)
                plate_appearance.execute_pitch()
                # A CAUGHT STEALING CAN END THE INNING BEFORE THE PITCH, LEAVING NO SWING TO ROLL.
                if plate_appearance.total_outs < 3:
                    controller.before_roll(RollKind.SWING, team_hitting, inning)
                plate_appearance.execute_swing()
                plate_appearance.check_and_execute_double_play(infield_defense=team_pitching.infield_defense)
                plate_appearance.check_and_execute_advance(outfield_defense=team_pitching.outfield_defense)

            fielding = self.home_fielding if team_pitching is self.home_team else self.away_fielding
            if fielding is not None:
                fielding.record(plate_appearance)

            # UPDATE OBJECTS BASED ON RESULT
            inning.runners = plate_appearance.runners
            inning.outs += plate_appearance.outs

            if plate_appearance.runs_scored:
                self._track_lead_changes(team_hitting=team_hitting, team_pitching=team_pitching, plate_appearance=plate_appearance)
                inning.runs += plate_appearance.runs_scored
                team_hitting.current_game_stats.add_stat(StatCategory.RUNS_SCORED, plate_appearance.runs_scored)
                team_pitching.current_game_stats.add_stat(StatCategory.RUNS_ALLOWED, plate_appearance.runs_scored)

            # UPDATE STATS
            team_hitting.log_player_appearance(game=self,player_id=hitter.id)
            team_pitching.log_player_appearance(game=self,player_id=pitcher.id)
            team_hitting.stats.update_stats_for_player(player=hitter, additional_stats=plate_appearance.hitter_stats)
            team_hitting.stats.merge_stats_dict(stats_dict=plate_appearance.runner_steals_stats_dict)
            team_hitting.stats.merge_stats_dict(stats_dict=plate_appearance.runner_advances_stats_dict)
            team_hitting.stats.merge_stats_dict(stats_dict=plate_appearance.runner_extra_base_stats_dict)
            team_hitting.stats.merge_stats_dict(stats_dict=plate_appearance.double_play_stats_dict(is_pitcher=False))
            team_pitching.stats.update_stats_for_player(player=pitcher, additional_stats=plate_appearance.pitcher_stats)
            team_pitching.stats.merge_stats_dict(stats_dict=plate_appearance.prior_pitcher_stats_dict())
            team_pitching.update_pitcher_runs_allowed(plate_appearance.pitcher_runs_allowed)
            if plate_appearance.swing.result == Result.BB and not is_walk:
                pitcher.walks_allowed += 1
            team_pitching.stats.merge_stats_dict(stats_dict=plate_appearance.double_play_stats_dict(is_pitcher=True))
            home_score, away_score = self.score(self.home_team), self.score(self.away_team)

            if not plate_appearance.swing.is_empty():
                team_hitting.update_lineup_index()
            self._single_plus_inning = inning if plate_appearance.swing.result == Result.SINGLE_PLUS else None

            if collect_log or log_callback:
                log_entry = self.log_entry(plate_appearance, inning=inning, outs=inning.outs, away_score=away_score, home_score=home_score)
                if collect_log:
                    self.logs.append(log_entry)
                if log_callback:
                    log_callback(log_entry.summary)

            is_3_outs = inning.outs >= 3
            if self.icons is not None and not plate_appearance.swing.is_empty():
                double_play = plate_appearance.double_play_roll is not None and plate_appearance.double_play_roll.result == Result.OUT
                self.icons.record_plate_appearance(inning, pitcher, reached=not plate_appearance.swing.result.is_out, double_play=double_play)
            if self.icons is not None and is_3_outs:
                self.icons.end_half_inning(inning, pitcher)

            if is_3_outs:
                if (inning.inning >= 9 and inning.is_top and home_score > away_score) or ((not inning.is_top) and inning.inning >= 9 and away_score > home_score):
                    self.finalize_game()
                else:
                    if log_callback:
                        log_callback('---------------')
                    inning_num = inning.inning + (0 if inning.is_top else 1)
                    self.innings.append(Inning(inning=inning_num, is_top=(not inning.is_top)))

            if inning.inning >= 9 and (not inning.is_top) and home_score > away_score:
                self.finalize_game()

    # ------------------------------------------------------------------
    # ICONS (ONLY IN A GAME PLAYED WITH THEM)
    # ------------------------------------------------------------------

    def _pitch_icons(self, team, pitcher: SimPitcher, inning: Inning, controller: GameController) -> tuple[list[Icon], int]:
        """The icons the defense calls for this pitch (20, RP), and the Control they add with any RP
        still on from earlier in the half-inning."""
        if self.icons is None:
            return [], 0
        options = self.icons.pitch_options(pitcher, inning)
        called = [icon for icon in controller.choose_icons(team, IconCall(IconMoment.PITCH, options, inning, pitcher, runners_on=inning.runners.count())) if icon in options] if options else []
        return called, self.icons.pitch_control(pitcher, inning, called)

    def _attach_icon_hooks(self, pa: PlateAppearance, team_hitting, team_pitching, inning: Inning, controller: GameController) -> None:
        """Hand a plate appearance the icons each club can call in it: G on a throw, SB on a steal,
        and V / HR / S / K on the swing's result."""
        book = self.icons

        def gold_glove(kind: RollKind, attempt) -> int:
            fielder = book.gold_glove_for(team_pitching, is_steal=kind == RollKind.STEAL)
            if fielder is None:
                return 0
            call = IconCall(IconMoment.THROW, [Icon.G], inning, fielder, runners_on=pa.runners.count(), throw_odds=(attempt.defense, attempt.target))
            if Icon.G not in controller.choose_icons(team_pitching, call):
                return 0
            book.use(fielder, Icon.G)
            pa.icons_used.append((fielder.id, fielder.name, Icon.G))
            return GOLD_GLOVE_BONUS

        def stolen_base(runner) -> bool:
            player = next((p for p in team_hitting.batting_order if p.id == runner.id), None)
            if player is None or book.left(player, Icon.SB) < 1 or not controller.called_steal_icon(team_hitting):
                return False
            book.use(player, Icon.SB)
            return True

        def result_icons(pa: PlateAppearance) -> None:
            def call_icon(team, player, options: list[Icon]) -> Optional[Icon]:
                """Plays the one `team` calls of `player`'s `options`, if any."""
                if not options:
                    return None
                call = IconCall(IconMoment.RESULT, options, inning, player, runners_on=pa.runners.count(), result=pa.swing.result)
                icon = next((i for i in controller.choose_icons(team, call) if i in options), None)
                if icon is not None:
                    book.use(player, icon)
                    pa.play_result_icon(player, icon)
                return icon

            # THE OFFENSE FIRST (A V CAN BE CALLED AGAIN ON ITS OWN REROLL), THEN THE DEFENSE. A PITCHER'S V
            # IS A NEW SWING, SO BOTH MAY ANSWER IT. V'S RUN OUT, SO THIS ENDS.
            while True:
                while call_icon(team_hitting, pa.hitter, book.offense_result_options(pa.hitter, pa.swing.result)) == Icon.V:
                    pass
                if call_icon(team_pitching, pa.pitcher, book.defense_result_options(pa.pitcher, pa.swing.result)) != Icon.V:
                    break

        pa.throw_bonus = gold_glove
        pa.steal_icon = stolen_base
        pa.result_icons = result_icons

    @staticmethod
    def _set_defense(team, inning: Inning, controller: GameController, is_taking_field: bool) -> None:
        """A club's defensive change, as it takes the field or changes pitchers (`choose_defense`).
        Taking the field after a sub, it has to field a legal defense: its manager's
        (`fix_defense`), else the sim's. Where none can be made the rulebook forfeits the game; the
        sim plays on with someone out of position instead."""
        change = controller.choose_defense(team, inning)
        if change is not None and not team.defense_problems(inning.inning, change):
            team.set_defense(change)
        if not is_taking_field or not team.has_substituted:
            return
        problems = team.defense_problems(inning.inning)
        if not problems:
            return
        suggested = team.best_defense(inning.inning)
        if suggested is None:
            fallback = team.best_defense(inning.inning, allow_out_of_position=True)
            if fallback is not None:
                team.set_defense(fallback)
            return
        chosen = controller.fix_defense(team, inning, suggested, problems)
        team.set_defense(chosen if chosen is not None and not team.defense_problems(inning.inning, chosen) else suggested)

    # ------------------------------------------------------------------
    # WHERE THE GAME STANDS
    # ------------------------------------------------------------------

    @staticmethod
    def score(team) -> int:
        """`team`'s runs so far this game."""
        return int(team.current_game_stats.totals.get(_RUNS_SCORED, 0))

    def _has_extra_inning_runner(self, inning: Inning) -> bool:
        """Whether this half-inning starts with a runner on 2nd (`GameRules.extra_inning_runner`)."""
        return inning.inning >= FIRST_EXTRA_INNING and not self.is_postseason and self.rules.has_extra_inning_runner(self.date.year)

    @property
    def batting_team(self):
        """The club at bat in the current half-inning."""
        return self.away_team if self.innings[-1].is_top else self.home_team

    @property
    def fielding_team(self):
        """The club in the field in the current half-inning."""
        return self.home_team if self.innings[-1].is_top else self.away_team

    def pitcher_fatigue(self, team, controller: GameController) -> int:
        """Control `team`'s pitcher loses to fatigue on his next pitch (`SimPitcher.fatigue_penalty`),
        when the rules make this club pay it (`GameRules.applies_fatigue`)."""
        if not self.rules.applies_fatigue(controller.is_managed_by_person(team)):
            return 0
        return team.current_pitcher().fatigue_penalty(self.innings[-1], self.rules)

    def next_pitch_steal_options(self) -> list:
        """The runners who can steal on the next pitch (`PlateAppearance.steal_options`), as the
        play loop will offer them. None while a 1B+ batter is about to take 2nd by himself."""
        inning = self.innings[-1]
        if PlateAppearance.single_plus_steal_due(self._single_plus_inning is inning, inning.runners):
            return []
        return PlateAppearance.steal_options(inning.runners, PlateAppearance.catcher_arm(self.fielding_team.catcher))

    def log_entry(self, plate_appearance: PlateAppearance, inning: Inning, outs: int, away_score: int, home_score: int) -> GameLogEntry:
        """One plate appearance's line in the game log, as it stands: `outs` and the scores are the
        half-inning's and game's with this plate appearance counted. A played game also builds one for
        a plate appearance still waiting on a die, to show what's happened in it so far."""
        narration = plate_appearance.narration
        return GameLogEntry(
            inning=inning.inning,
            is_top=inning.is_top,
            outs=outs,
            bases=plate_appearance.runners.base_squares_str(),
            away_score=away_score,
            home_score=home_score,
            pitcher=plate_appearance.pitcher.name,
            pitcher_id=plate_appearance.pitcher.id,
            hitter=plate_appearance.hitter.name,
            hitter_id=plate_appearance.hitter.id,
            runs_scored=int(plate_appearance.runs_scored),
            pitch_roll=plate_appearance.pitch.roll,
            pitch_result=plate_appearance.pitch.result.value,
            swing_roll=plate_appearance.swing.roll,
            swing_result=plate_appearance.swing.result.value,
            event=narration.event,
            description=narration.description,
            detail=plate_appearance.detail_str.strip(),
            summary=f"{inning.summary_str}  {self.away_team.name}:{away_score}|{self.home_team.name}:{home_score}  {plate_appearance.summary_str()}",
            bases_detail=[RunnerRef(id=r.id, name=r.name, base=r.base) for r in plate_appearance.runners.runners],
            scored=[
                RunnerRef(id=r.id, name=r.name, base=4, reason=("advance" if r in plate_appearance.scored_on_advance else "swing"), pitcher_id=r.pitcher_id)
                for r in plate_appearance.runners_scored
            ],
            retired=[RunnerRef(id=i, name=n, base=b, reason=reason) for i, n, b, reason in plate_appearance.retired_runners],
            placed_runner=(
                RunnerRef(id=plate_appearance.placed_runner[0], name=plate_appearance.placed_runner[1], base=plate_appearance.placed_runner[2])
                if plate_appearance.placed_runner is not None else None
            ),
            bases_after_steal=(
                [RunnerRef(id=i, name=n, base=b) for i, n, b in plate_appearance.bases_snapshot_after_steal]
                if plate_appearance.bases_snapshot_after_steal is not None else None
            ),
            bases_after_swing=(
                [RunnerRef(id=i, name=n, base=b) for i, n, b in plate_appearance.bases_snapshot_after_swing]
                if plate_appearance.advance_attempts else None
            ),
            steal_rolls=[self._runner_roll_log(r) for r in plate_appearance.steal_attempts if r.roll],
            # A RUNNER WHO WENT WITHOUT A THROW AT HIM (ANOTHER RUNNER DREW IT) HAS NO ROLL TO SHOW.
            advance_rolls=[self._runner_roll_log(r) for r in plate_appearance.advance_attempts if r.roll],
            double_play_roll=self._runner_roll_log(plate_appearance.double_play_roll) if plate_appearance.double_play_roll and plate_appearance.double_play_roll.runner else None,
        )

    def _stuck_error(self, inning: Inning, total_pa: int, half_inning_pa: int) -> GameStuckError:
        """Build the exception raised when `simulate`'s play loop can no longer end the game. The
        `context` dict is what the sim log persists - it has to stand on its own, since the full
        game log is usually not collected for the runs where this matters (season sims)."""

        away_score, home_score = self.score(self.away_team), self.score(self.home_team)
        last_play = self.logs[-1].summary if self.logs else None
        reason = (
            "a half-inning never recorded its third out"
            if half_inning_pa > _MAX_PLATE_APPEARANCES_PER_HALF_INNING
            else "the game ran past every plausible extra-inning length without a winner"
        )
        context = {
            "reason": reason,
            "game_index": self.index,
            "date": self.date.isoformat(),
            "away_team": self.away_team_name,
            "home_team": self.home_team_name,
            "inning": inning.inning,
            "half": "top" if inning.is_top else "bottom",
            "outs": inning.outs,
            "bases": inning.runners.base_squares_str(),
            "away_score": away_score,
            "home_score": home_score,
            "plate_appearances": total_pa,
            "half_inning_plate_appearances": half_inning_pa,
            "last_play": last_play,
        }
        message = (
            f"Simulated game got stuck: {reason}. "
            f"{self.away_team_name} @ {self.home_team_name} on {self.date.isoformat()}, "
            f"{context['half']} {convert_number_to_ordinal(inning.inning)}, {inning.outs} out, bases {context['bases']}, "
            f"score {away_score}-{home_score} after {total_pa} plate appearances "
            f"({half_inning_pa} this half-inning)."
        )
        return GameStuckError(message, context=context)

    def finalize_game(self):

        if self.is_game_over:
            return

        self.away_team.finalize_stats_post_game(game=self)
        self.home_team.finalize_stats_post_game(game=self)
        self.home_team_final_score = self.score(self.home_team)
        self.away_team_final_score = self.score(self.away_team)
        self._award_pitcher_decisions()
        self.home_starting_pitcher = self._starting_pitcher(self.home_team)
        self.away_starting_pitcher = self._starting_pitcher(self.away_team)
        self.linescore = self._build_linescore()
        self.innings_played = self._count_innings_played()
        if not self._keep_innings:
            self.innings = []
        if self._collect_box_score:
            self.home_box_score = self._build_team_box_score(self.home_team)
            self.away_box_score = self._build_team_box_score(self.away_team)
        self.is_game_over = True

    @staticmethod
    def _runner_roll_log(roll) -> RunnerRollLog:
        """A steal/extra-base/double-play `Roll` as its log row. `roll.base` is where the runner went FROM."""
        return RunnerRollLog(runner_id=roll.runner.id, runner=roll.runner.name, base=roll.base, roll=roll.roll, result=roll.result.value, defense=roll.defense, target=roll.target)

    @staticmethod
    def _starting_pitcher(team) -> Optional[SimGameStarter]:
        """The arm that opened the game for `team` (`_pitchers_used[0]`), trimmed for a card chip."""
        if not team._pitchers_used:
            return None
        p = team._pitchers_used[0]
        return SimGameStarter(
            id=real_card_id(p.id), name=p.name, team=p.team or "",
            points=p.points, command=p.chart.command,
        )

    @property
    def winning_team(self):
        if not self.is_game_over:
            return None

        return self.away_team if self.away_team_final_score > self.home_team_final_score else self.home_team

    # ------------------------------------------------------------------
    # PITCHER DECISIONS
    # ------------------------------------------------------------------

    def _track_lead_changes(self, team_hitting, team_pitching, plate_appearance: PlateAppearance) -> None:
        """Walk this plate appearance's runs one at a time (called BEFORE they're added to the
        score) and record the go-ahead run if the hitting team took the lead, plus a blown save if
        the pitcher on the mound let a save-situation lead slip to a tie or worse."""
        margin = self.score(team_hitting) - self.score(team_pitching)
        pitcher = team_pitching.current_pitcher()
        for run_index in range(int(plate_appearance.runs_scored)):
            margin += 1
            if margin == 0 and self._entered_in_save_situation(team_pitching, pitcher):
                self._blown_save_ids.add(pitcher.id)
            if margin == 1:
                # A runner's `pitcher_id` is who put him on - an inherited runner's run is charged
                # to the previous pitcher, not the one on the mound.
                runners = plate_appearance.runners_scored
                charged_id = runners[run_index].pitcher_id if run_index < len(runners) else pitcher.id
                self._go_ahead_runs.append(_GoAheadRun(
                    team=team_hitting,
                    winning_pitcher_id=team_hitting.current_pitcher().id,
                    losing_pitcher_id=charged_id or pitcher.id,
                ))

    @staticmethod
    def _entered_in_save_situation(team, pitcher: SimPitcher) -> bool:
        """A reliever (not the starter) who took the mound protecting a one-to-three-run lead."""
        entry_margin = pitcher.team_runs_at_entry - pitcher.opp_runs_at_entry
        return bool(team._pitchers_used) and pitcher is not team._pitchers_used[0] and 1 <= entry_margin <= 3

    @staticmethod
    def _pitcher_game_outs(team, pitcher: SimPitcher) -> int:
        """Outs this pitcher recorded in this game, from his per-game statline."""
        return int(round(team.stats.stats_for_id(pitcher.id).stat(StatCategory.IP) * 3))

    def _award_pitcher_decisions(self) -> None:
        """Assign W / L / SV / BS to the pitchers of record and merge them into each team's
        per-game stats, so they roll up into the season totals exactly like every other pitching
        stat (`Season` merges `team.stats` after each game).

        Follows the official-scorer rules off the lead changes `_track_lead_changes` recorded:
          - Winning pitcher: the winning team's pitcher of record when it took the lead it never
            gave back. If that is the starter but he failed to complete five innings, the win goes
            to the winning team's most effective reliever (most outs, then fewest runs).
          - Losing pitcher: the pitcher charged with that go-ahead run.
          - Save: the winning team's finisher, when he is not the winning pitcher, entered with
            the lead, never blew it, and either protected a margin of three or fewer or recorded
            9+ outs.
          - Blown save: a reliever who entered protecting a one-to-three-run lead and allowed the
            tying run. Independent of the win - a pitcher can blow a save and still be credited it.

        A takeover whose final lead was already in place at the handoff has no go-ahead run in
        the simulated portion; that case falls back to reading the pitchers' entry scores.
        """
        home_score, away_score = int(self.home_team_final_score), int(self.away_team_final_score)
        if home_score == away_score:
            return

        winning_team = self.home_team if home_score > away_score else self.away_team
        go_ahead = next((run for run in reversed(self._go_ahead_runs) if run.team is winning_team), None)

        for team in (self.home_team, self.away_team):
            if not team._pitchers_used:
                continue
            decisions = self._decisions_for_side(team, is_winner=team is winning_team, go_ahead=go_ahead)
            for pitcher_id, totals in decisions.items():
                team.stats.update_individual_stats(id=pitcher_id, stats=Stats(id=pitcher_id, totals=totals))

    def _decisions_for_side(self, team, is_winner: bool, go_ahead: Optional[_GoAheadRun]) -> dict[str, dict[str, float]]:
        """{pitcher_id: {stat: 1, ...}} of the W / L / SV / BS charged to one team's staff."""
        pitchers: list[SimPitcher] = team._pitchers_used
        by_id = {pitcher.id: pitcher for pitcher in pitchers}
        entry_margin = lambda p: p.team_runs_at_entry - p.opp_runs_at_entry

        decisions: dict[str, dict[str, float]] = {}

        def award(pitcher_id: str, category: StatCategory) -> None:
            bucket = decisions.setdefault(pitcher_id, {})
            bucket[category.value] = bucket.get(category.value, 0) + 1

        for pitcher in pitchers:
            if pitcher.id in self._blown_save_ids:
                award(pitcher.id, StatCategory.BLOWN_SAVES)

        if is_winner:
            if go_ahead is not None and go_ahead.winning_pitcher_id in by_id:
                winner = by_id[go_ahead.winning_pitcher_id]
            else:
                # FALLBACK: THE LAST ARM THAT ENTERED WHILE NOT AHEAD (THE STARTER ALWAYS QUALIFIES).
                winner = next((p for p in reversed(pitchers) if entry_margin(p) <= 0), pitchers[0])
            if winner is pitchers[0] and len(pitchers) > 1 and self._pitcher_game_outs(team, winner) < 15:
                winner = max(pitchers[1:], key=lambda p: (self._pitcher_game_outs(team, p), -p.runs_allowed))
            award(winner.id, StatCategory.WINS)

            finisher = pitchers[-1]
            finisher_entry = entry_margin(finisher)
            if (len(pitchers) > 1 and finisher.id != winner.id and finisher.id not in self._blown_save_ids
                    and finisher_entry > 0
                    and (finisher_entry <= 3 or self._pitcher_game_outs(team, finisher) >= 9)):
                award(finisher.id, StatCategory.SAVES)
        else:
            if go_ahead is not None and go_ahead.losing_pitcher_id in by_id:
                loser = by_id[go_ahead.losing_pitcher_id]
            else:
                # FALLBACK: THE LAST ARM THAT ENTERED WHILE NOT BEHIND.
                loser = next((p for p in reversed(pitchers) if entry_margin(p) >= 0), pitchers[0])
            award(loser.id, StatCategory.LOSSES)

        return decisions

    # ------------------------------------------------------------------
    # RESULT BUILDING
    # ------------------------------------------------------------------

    def _build_linescore(self) -> LineScoreResult:
        """Called from `finalize_game`, after final scores are set. Walks inning *numbers* rather
        than `self.innings` directly so a side that never batted an inning (home team ahead after
        the top of the 9th) reports `None` runs for it, matching the real MLB API - and so the
        phantom half-inning `simulate` can append right before a walk-off finalize (see
        `Inning.is_played`) is silently dropped rather than rendered as a real frame."""

        played = [i for i in self.innings if i.is_played]
        max_inning = max((i.inning for i in played), default=1)

        innings: list[InningLineScore] = []
        for num in range(1, max_inning + 1):
            top = next((i for i in played if i.inning == num and i.is_top), None)
            bottom = next((i for i in played if i.inning == num and not i.is_top), None)
            innings.append(InningLineScore(
                num=num,
                ordinal_num=convert_number_to_ordinal(num),
                away_runs=top.runs if top is not None else None,
                home_runs=bottom.runs if bottom is not None else None,
            ))

        # `team.stats` ONLY HOLDS WHAT THE SIMULATION ITSELF PRODUCED, SO A TAKEOVER ADDS BACK THE
        # HITS THE REAL GAME ALREADY RECORDED. RUNS NEED NO SUCH FIXUP - THE FINAL SCORES COME FROM
        # `current_game_stats`, WHICH `resume_from` SEEDS.
        away_carryover_hits = self.start_state.away.hits if self.start_state else 0
        home_carryover_hits = self.start_state.home.hits if self.start_state else 0
        away_hits = int(self.away_team.stats.aggregated_stats(type=PlayerType.HITTER).stat(StatCategory.HITS)) + away_carryover_hits
        home_hits = int(self.home_team.stats.aggregated_stats(type=PlayerType.HITTER).stat(StatCategory.HITS)) + home_carryover_hits
        away_lob = sum(i.runners.count() for i in played if i.is_top)
        home_lob = sum(i.runners.count() for i in played if not i.is_top)

        return LineScoreResult(
            innings=innings,
            scheduled_innings=max(9, max_inning),
            away=TeamLineScoreTotals(runs=int(self.away_team_final_score), hits=away_hits, errors=0, left_on_base=away_lob),
            home=TeamLineScoreTotals(runs=int(self.home_team_final_score), hits=home_hits, errors=0, left_on_base=home_lob),
        )

    def _build_team_box_score(self, team) -> TeamBoxScore:
        """Called from `finalize_game`, gated by `_collect_box_score`. `team.stats` is a per-game
        `StatsGroup` (rebuilt in `SimTeam.add_new_game`), so this is a snapshot into plain Pydantic
        rows rather than new accounting - reading it lazily later would see the *next* game's
        stats, since `add_new_game` rebinds rather than mutates it."""

        batting: list[BoxScoreBatter] = []
        # A SLOT A PINCH HITTER TOOK LISTS THE STARTER, THEN EACH SUB UNDER HIM.
        slot_history = team.batting_slot_history or [[player] for player in team.batting_order]
        for order_index, slot_players in enumerate(slot_history, start=1):
            for sub_index, player in enumerate(slot_players):
                s = team.stats.stats_for_id(player.id)
                batting.append(BoxScoreBatter(
                    id=real_card_id(player.id),
                    name=player.name,
                    position=player.position_slot.value,
                    batting_order=order_index,
                    is_substitute=sub_index > 0,
                    is_in_lineup=sub_index == len(slot_players) - 1,
                    stats=BoxScoreBattingStats(
                        at_bats=int(s.stat(StatCategory.AB)),
                        runs=int(s.stat(StatCategory.RUNS)),
                        hits=int(s.stat(StatCategory.HITS)),
                        doubles=int(s.stat(StatCategory.DOUBLES)),
                        triples=int(s.stat(StatCategory.TRIPLES)),
                        home_runs=int(s.stat(StatCategory.HOMERUNS)),
                        rbi=int(s.stat(StatCategory.RBI)),
                        base_on_balls=int(s.stat(StatCategory.BB)),
                        strike_outs=int(s.stat(StatCategory.SO)),
                        stolen_bases=int(s.stat(StatCategory.SB)),
                        caught_stealing=int(s.stat(StatCategory.CS)),
                        ground_into_double_play=int(s.stat(StatCategory.GDP)),
                        plate_appearances=int(s.stat(StatCategory.PA)),
                        summary=_batting_summary(s),
                    ),
                ))

        pitching: list[BoxScorePitcher] = []
        for order_index, pitcher in enumerate(team._pitchers_used):
            s = team.stats.stats_for_id(pitcher.id)
            outs = self._pitcher_game_outs(team, pitcher)
            pitching.append(BoxScorePitcher(
                id=real_card_id(pitcher.id),
                name=pitcher.name,
                position="SP" if order_index == 0 else "RP",
                order=order_index,
                is_substitute=order_index > 0,
                entered_in_inning=pitcher.start_inning,
                team_runs_at_entry=pitcher.team_runs_at_entry,
                opp_runs_at_entry=pitcher.opp_runs_at_entry,
                stats=BoxScorePitchingStats(
                    innings_pitched=_ip_string(outs),
                    outs=outs,
                    hits=int(s.stat(StatCategory.HITS)),
                    runs=int(s.stat(StatCategory.EARNED_RUNS)),   # THE SIM DOESN'T DISTINGUISH UNEARNED RUNS
                    earned_runs=int(s.stat(StatCategory.EARNED_RUNS)),
                    base_on_balls=int(s.stat(StatCategory.BB)),
                    strike_outs=int(s.stat(StatCategory.SO)),
                    home_runs=int(s.stat(StatCategory.HOMERUNS)),
                    batters_faced=int(s.stat(StatCategory.PA)),
                    era=s.era,
                    summary=_pitching_summary(s, outs),
                    note=_pitching_decision_note(s),
                ),
            ))

        return TeamBoxScore(
            team=team.identity,
            batting=batting,
            pitching=pitching,
            batting_totals=_sum_batting_stats(batting),
            pitching_totals=_sum_pitching_stats(pitching),
        )

    def _count_innings_played(self) -> int:
        return max((i.inning for i in self.innings if i.is_played), default=1)

    def as_result(self) -> GameResult:
        """The game as a result: final once it's over. A played game stopped mid-way (waiting on a
        die) gets the score so far, both clubs and, when it collects them, box scores so far."""
        innings_played = self.innings_played if self.innings_played is not None else self._count_innings_played()
        in_progress = not self.is_game_over
        box_scores_so_far = in_progress and self._collect_box_score
        return GameResult(
            index=self.index,
            date=self.date,
            home_team=self.home_team_name,
            away_team=self.away_team_name,
            home_score=self.score(self.home_team) if in_progress else int(self.home_team_final_score),
            away_score=self.score(self.away_team) if in_progress else int(self.away_team_final_score),
            winner=self.winning_team.name if self.is_game_over else None,
            log=self.logs,
            home_team_identity=self.home_team.identity,
            away_team_identity=self.away_team.identity,
            linescore=self.linescore,
            home_box_score=self._build_team_box_score(self.home_team) if box_scores_so_far else self.home_box_score,
            away_box_score=self._build_team_box_score(self.away_team) if box_scores_so_far else self.away_box_score,
            home_starting_pitcher=self.home_starting_pitcher,
            away_starting_pitcher=self.away_starting_pitcher,
            innings_played=innings_played,
            is_extra_innings=innings_played > 9,
        )
