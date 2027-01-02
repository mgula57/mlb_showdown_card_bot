from datetime import date, timedelta
from random import Random
from typing import Optional, Union

from pydantic import BaseModel, Field

from ..card.chart import Chart
from ..card.showdown_player_card import ShowdownPlayerCard
from ..data.season_schedule import team_games_scheduled
from ..shared.hand import Hand
from ..shared.icon import Icon
from ..shared.player_position import PlayerSubType, PlayerType, Position, PositionSlot
from .result import Result
from .rules import SEASON_RULES, GameRules
from .runners import Runner

#-------------------------------------------------------

# FIELDING FOR A PLAYER IN A SPOT HIS CARD DOESN'T LIST: -1, OR -2 FOR A PLAYER WITH NO POSITION IN
# THE FIELD AT ALL (THE TABLETOP RULEBOOK'S FIRST BASE OUT OF POSITION). MIRRORED IN THE FRONTEND'S
# `fieldingAtPosition` (components/shared/DefenseUtils.ts).
OUT_OF_POSITION_FIELDING = -1
NO_POSITION_FIELDING = -2

# OPS A POINT OF FIELDING IS WORTH TO THE SIM'S MANAGER WHEN HE WEIGHS ONE PLAYER AGAINST ANOTHER
OPS_PER_FIELDING = 0.020

# THE EIGHT SPOTS IN THE FIELD.
FIELD_SLOTS = (PositionSlot.CA, PositionSlot._1B, PositionSlot._2B, PositionSlot._3B, PositionSlot.SS, PositionSlot.LF, PositionSlot.CF, PositionSlot.RF)

class SimPlayer(BaseModel):
    """A ShowdownPlayerCard wrapped with simulation state.

    The card itself is treated as immutable; all mutable per-game/per-season state
    (position slot, pitching usage) lives on the wrapper.
    """

    card: ShowdownPlayerCard
    id: str = None
    position_slot: PositionSlot = PositionSlot.NONE
    preset_lineup_spot: Optional[int] = None                 # BATTING ORDER (1-9) FROM A BUILDER TEAM LINEUP
    preset_position_slot: Optional[PositionSlot] = None      # FIELD POSITION FROM A BUILDER TEAM LINEUP
    # THE TEAM THE PLAYER SUITS UP FOR IN THIS SIM, WHEN IT ISN'T THE CARD'S OWN CLUB. A BUILDER
    # ROSTER IS DRAFTED FROM ANY ERA, SO WITHOUT THIS EVERY STATLINE WOULD REPORT THE CLUB THE
    # PLAYER REALLY PLAYED FOR RATHER THAN THE TEAM THEY PLAYED FOR HERE.
    team_override: Optional[str] = None
    # BEFORE OPENING DAY (A SEASON SIMMED ON LAST YEAR'S CARDS), LAST SEASON'S GAMES PLAYED DON'T
    # DECIDE HOW OFTEN HE STARTS - SEE `games_weight`. SET BY `Roster.select`.
    ignore_real_playing_time: bool = False
    results_list: list[Result] = Field(default_factory=list) # PRECOMPUTED ROLL (1-N) -> RESULT LOOKUP

    def model_post_init(self, __context) -> None:
        if self.id is None:
            self.id = self.card.id
        if len(self.results_list) == 0:
            self.results_list = [Result(category.value.lower()) for category in self.card.chart.results_as_list]

    # ------------------------------------------------------------------
    # CARD PASS-THROUGHS
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        return self.card.name

    @property
    def team(self) -> Optional[str]:
        if self.team_override:
            return self.team_override
        return self.card.team.value if self.card.team else None

    @property
    def points(self) -> int:
        return self.card.points

    @property
    def speed(self) -> int:
        return self.card.speed.speed

    @property
    def chart(self) -> Chart:
        return self.card.chart

    @property
    def hand(self) -> Hand:
        """Batting hand for a hitter, throwing hand for a pitcher."""
        return self.card.hand

    @property
    def stats(self) -> dict:
        return self.card.stats

    @property
    def projected(self) -> dict:
        return self.card.projected

    @property
    def real_ops(self) -> Optional[float]:
        value = self.card.stats.get('onbase_plus_slugging', None)
        return float(value) if value is not None else None

    @property
    def projected_ops(self) -> float:
        """What his card hits like, as the lineup and the sim's manager rate him. 0 when it has no projection."""
        return float(self.card.projected.get('onbase_plus_slugging', 0) or 0)

    @property
    def player_type(self) -> PlayerType:
        return self.card.player_type

    @property
    def player_sub_type(self) -> PlayerSubType:
        return self.card.player_sub_type

    @property
    def positions_list(self) -> list[Position]:
        return self.card.positions_list

    @property
    def positions_and_defense(self) -> dict[Position, int]:
        return self.card.positions_and_defense

    @property
    def primary_position(self) -> Position:
        return self.card.primary_position

    def has_position(self, position: Position) -> bool:
        return self.card.has_position(position)

    def has_icon(self, icon: Icon) -> bool:
        """His card carries `icon`. Only sets with icons give them out (2003 on)."""
        return icon in (self.card.icons or [])

    def qualifies_at(self, position_slot: PositionSlot) -> bool:
        """His card lists a position that covers `position_slot`."""
        return any(self.card.has_position(position) for position in position_slot.valid_positions)

    @property
    def has_field_position(self) -> bool:
        """His card lists at least one spot in the field (not just DH)."""
        return any(self.qualifies_at(slot) for slot in FIELD_SLOTS)

    def defense_for_position_slot(self, position_slot: PositionSlot) -> int:
        """His Fielding (Arm at catcher) in `position_slot`. Out of position he fields at -1, or -2
        with no position on his card at all, as the tabletop rulebook plays first base out of
        position. 0 for a slot with no defense (DH, the mound)."""
        if not position_slot.has_defense:
            return 0
        if self.qualifies_at(position_slot):
            return self.card.defense_for_position_slot(position_slot)
        return OUT_OF_POSITION_FIELDING if self.has_field_position else NO_POSITION_FIELDING

    # ------------------------------------------------------------------
    # SIMULATION
    # ------------------------------------------------------------------

    def result_for_roll(self, roll: int) -> Result:
        """Chart result for a swing roll. Rolls above the chart's range use the last (best) result."""
        index = min(roll, len(self.results_list)) - 1
        return self.results_list[index]

    @property
    def _points_percentile(self) -> float:
        """Points on a 0-1 scale, clamped to 100-500 PTS (rest and projected-games scale)."""
        return min(max(self.points, 100), 500) / 500

    @property
    def expected_games_between_rest(self) -> int:
        """ Expected number of games between rest days.

        Player's with more value (PTS) will have longer periods between rest. Catchers will be lower than other positions.
        """

        # VARIABLES
        rest_multiplier = min([pos.rest_multiplier for pos in self.positions_list])
        max_rest = 15
        min_rest = 2

        rest_games = (max_rest - min_rest) * self._points_percentile
        rest_games_adjusted_for_ca = max(int(rest_multiplier * rest_games), 1)
        return rest_games_adjusted_for_ca

    @property
    def games_weight(self) -> float:
        """How strongly the lineup favors starting him: real games played (floored at 70), or before
        Opening Day a points-based projection on the same 70-155 game scale, so a player coming
        off an injury-shortened season isn't treated as a part-timer."""
        min_games = 70
        if self.ignore_real_playing_time:
            max_games = 155
            return min_games + (max_games - min_games) * (self._points_percentile - 0.2) / 0.8
        return max(self.stats.get("G", min_games), min_games)

    @property
    def real_games_share(self) -> Optional[float]:
        """The share of his team's games he really played, 0 to 1, over every season his card covers. None when the
        card doesn't say."""
        games = self.stats.get('G')
        years = self.card.stats_period.year_list
        if not games or not years:
            return None
        teams = {self.stats.get('team_ID'), *(self.stats.get('team_games_played_dict') or {})}
        return min(float(games) / sum(team_games_scheduled(year, teams) for year in years), 1.0)

    def player_rest_rating(self, games_since_rest: int, add_pts_multiplier: bool = True) -> float:
        return (1.0 - (float(games_since_rest) / float(self.expected_games_between_rest))) * (self.games_weight if add_pts_multiplier else 1.0)

    def convert_to_runner(self, base: int, pitcher_id: str) -> Runner:
        """ Converts player to runner object """
        return Runner(id=self.id, name=self.name, base=base, speed=self.speed, pitcher_id=pitcher_id)


# A START THAT'S FALLEN APART GETS A HOOK REGARDLESS OF HOW FAR UNDER HIS IP ALLOWANCE THE
# STARTER STILL IS. EITHER HE'S ALREADY BLOWN UP EARLY (`_SHELLED_MIN_RUNS`) OR HE'S BEEN BLED
# DRY AT A SUSTAINED RATE OVER AT LEAST AN INNING (`_SHELLED_RUNS_PER_IP`).
_SHELLED_MIN_RUNS = 5
_SHELLED_RUNS_PER_IP = 1.5
_SHELLED_MIN_IP_FOR_RATE = 1.0
_SHELLED_MIN_RUNS_FOR_RATE = 2      # SO A SHORT LEASH NEVER CALLS A RUN OR NONE A SHELLING

# UNDER `StarterHookRule.SITUATION`, WHERE EVERY RUN OF SLACK (`SimTeam.starter_slack`) ALSO STRETCHES A START'S INNINGS:
# 3 RUNS TO AN INNING, THE RATE RUNS SHORTEN ONE AT.
_RUNS_PER_INNING = 3

# A STARTER WHO'S REACHED HIS IP ALLOWANCE WITH A CLEAN-ISH LINE GETS A CHANCE EACH PA TO STAY
# IN RATHER THAN COMING OUT RIGHT ON SCHEDULE, SIMULATING A MANAGER LETTING A GUY WHO'S DEALING
# KEEP GOING (`ManagerPreference.dominant_start_chance`).
_DOMINANT_RUNS_ALLOWED_MAX = 1

# WITHOUT A LONG-HORIZON THROTTLE, A RELIEVER WHOSE PROJECTION EDGES OUT THE REST OF THE STAFF
# (INCLUDING PURE SMALL-SAMPLE NOISE FROM A FEW-GAME CALLUP - SEE `Roster.select` IN roster.py)
# WINS THE ARGMAX IN `Bullpen.suggested_reliever` NEAR EVERY TIME HE'S AVAILABLE, SNOWBALLING INTO
# A SEASON TOTAL NO REAL BULLPEN ARM WOULD SEE. ONCE HIS SEASON APPEARANCES PASS THE PEN'S
# AVERAGE BY THIS MUCH, `situational_fit` STARTS DISCOUNTING HIM SO OTHER ARMS GET A FAIR SHARE.
# THE MIN-SAMPLE GATE KEEPS THIS FROM FIRING OFF NOISE IN THE FIRST FEW WEEKS, WHEN ONE OR TWO
# EXTRA APPEARANCES IS A HUGE RELATIVE OVERAGE BUT MEANS NOTHING YET.
_WORKLOAD_MIN_AVG_GAMES_SAMPLE = 8.0
_WORKLOAD_DAMPING_RATE = 0.4
_WORKLOAD_MULTIPLIER_FLOOR = 0.35


class SimPitcher(SimPlayer):

    start_inning: Union[int, float, None] = None
    end_inning: Union[int, float, None] = None
    runs_allowed: int = 0
    # BATTERS WALKED THIS GAME, INTENTIONAL WALKS ASIDE. ONLY `GameRules.reliever_walks_per_ip` READS IT
    walks_allowed: int = 0
    # A RELIEVER WHO NEEDED REST BUT CAN PITCH ANYWAY, AT IP 0 (`TiredRelieverRule.PITCH`). SET BEFORE EACH GAME
    is_short_of_rest: bool = False

    # THIS PITCHER'S TEAM'S / THE OPPONENT'S RUN TOTAL THE MOMENT HE ENTERED (SNAPSHOTTED IN
    # `SimTeam.mark_pitcher_entered`). THE ONLY LEAD-STATE HISTORY THE ENGINE KEEPS - `Game`
    # DERIVES W / L / SV / BS FROM THESE PLUS THE FINAL SCORE.
    team_runs_at_entry: int = 0
    opp_runs_at_entry: int = 0
    # INNINGS EARNED BACK THIS GAME WITH HIS CY ICON (A 1-2-3 INNING EACH). ONLY A GAME PLAYED WITH
    # ICONS (`icons.IconBook`) EVER SETS IT.
    icon_bonus_ip: int = 0
    # INNINGS THIS START COSTS HIM FOR COMING BACK EARLY. ONLY A MANAGER WHO CHOOSES SHORT REST PAYS IT
    # (`SimTeam._start_by_rest`): A STAFF WITH NOBODY RESTED NEVER HAS.
    short_rest_ip: int = 0

    # SEASON-LONG ROTATION STATE, NOT CLEARED BY `reset()` BELOW - `Rotation.starter_for_date`
    # READS THESE ACROSS GAMES TO PICK POSTSEASON STARTERS BY REST, AND EVERY STARTER UNDER
    # `RotationRule.REST`. A STRICT-TURN REGULAR SEASON LEAVES THEM ALONE.
    last_start_date: Optional[date] = None
    postseason_starts: int = 0

    @property
    def ip(self) -> int:
        return self.card.ip

    def innings_pitched(self, inning) -> float:
        return (self.end_inning or inning.inning_num_full) - (self.start_inning or 0)

    def fatigue_penalty(self, inning, rules: GameRules = SEASON_RULES) -> int:
        """Taken off the pitch total for fatigue: 1 for each inning he has pitched in past his IP,
        as the tabletop rulebook plays it. The inning he's pitching now counts, and so does the
        inning he entered, however many outs it already had (an IP 6 starter is at -3 in the 9th;
        an IP 1 reliever who got the last out of the 7th is at -1 in the 8th). A reliever can lose
        more an inning (`GameRules.reliever_control_loss`). Who pays it is the
        game's rules (`GameRules.fatigue`, `Game.pitcher_fatigue`): by default only a club a person
        manages, since the sim's own manager pulls a tired pitcher before it matters."""
        # THE EPSILON KEEPS A TAKEOVER'S DERIVED START (`inning_num_full - real IP`, SEE models.py)
        # LIKE 2.9999999 FROM FLOORING INTO THE INNING BEFORE.
        entry_inning = int(self.start_inning + 1e-6) if self.start_inning else 1
        innings_pitched_in = inning.inning - entry_inning + 1
        innings_over = max(0, innings_pitched_in - self.effective_ip(rules))
        return innings_over if self.is_starter else rules.reliever_control_loss.control_lost(innings_over)

    def effective_ip(self, rules: GameRules = SEASON_RULES) -> int:
        """His IP less 1 for every 3 runs charged to him (the rulebook's expert innings pitched),
        from the pitch after the third run. Can go below 0. An IP 7 pitcher who has given up 12
        runs pitches as an IP 3, so he's at -2 in the 5th. Plus any innings his CY icon has earned. For a reliever, the rules
        set what runs and walks cost, and one short of rest starts at 0."""
        ip = 0 if self.is_short_of_rest and not self.is_starter else self.ip - self.short_rest_ip
        return ip - self._ip_lost(rules) + self.icon_bonus_ip

    def _ip_lost(self, rules: GameRules, run_leash: int = 0) -> int:
        """Innings of IP his runs (past any `run_leash`) and walks have cost him this game."""
        runs, runs_per_ip, walks_per_ip = max(0, self.runs_allowed - run_leash), _RUNS_PER_INNING, 0
        if not self.is_starter:
            runs_per_ip, walks_per_ip = rules.reliever_runs_per_ip, rules.reliever_walks_per_ip
        return (runs // runs_per_ip if runs_per_ip else 0) + (self.walks_allowed // walks_per_ip if walks_per_ip else 0)

    @property
    def is_starter(self) -> bool:
        """Whether he started this game. The tolerance is for a takeover's derived start (see `fatigue_penalty`)."""
        return self.start_inning is not None and abs(self.start_inning - 1) < 1e-6

    def is_tired(self, inning, ip_adjustment: float = 0.0, rng: Optional[Random] = None, run_leash: int = 0, slack: Optional[float] = None, dominant_start_chance: float = 0.35, rules: GameRules = SEASON_RULES) -> bool:
        """Args:
          ip_adjustment: Innings added to the fatigue threshold by the manager's bullpen hook.
            Negative pulls a starter sooner; 0.0 (a neutral manager) is the original behavior.
          rng: Used to occasionally stretch a dominant start past its IP allowance. Omitted (as in
            tests probing the base formula) just skips that chance - no automatic extension, but
            no automatic pull either.
          run_leash: Extra runs the manager lets a starter give up. Negative pulls him sooner.
          slack: Extra runs the situation earns a starter (`SimTeam.starter_slack`). None judges him
            by his runs alone. Neither this nor `run_leash` means anything for a reliever.
          dominant_start_chance: The chance each batter that a starter who's dealing stays in past his IP.
          rules: What runs and walks cost a reliever. One short of rest still pitches to his card's IP,
            or he'd be pulled as soon as he came in.
        """
        ip_pitched = self.innings_pitched(inning)
        if not self.is_starter:
            run_leash, slack = 0, None

        # SHELLED: a start that's fallen apart ends now, regardless of how far under his IP
        # allowance he still is.
        is_early_disaster = self.runs_allowed >= _SHELLED_MIN_RUNS + run_leash + (slack or 0)
        # BY THE SITUATION THERE'S NO RATE: A COUPLE OF RUNS IN THE 1ST DON'T END A START
        is_sustained_shelling = slack is None and ip_pitched >= _SHELLED_MIN_IP_FOR_RATE and self.runs_allowed >= max(ip_pitched * _SHELLED_RUNS_PER_IP + run_leash, _SHELLED_MIN_RUNS_FOR_RATE)
        if is_early_disaster or is_sustained_shelling:
            return True

        threshold = self.ip - self.short_rest_ip + ip_adjustment + (slack or 0) / _RUNS_PER_INNING
        if ip_pitched < threshold:
            return (ip_pitched + self._ip_lost(rules, run_leash)) >= threshold

        # DEALING: a starter who's reached his allowance with a clean-ish line earns a per-PA
        # chance to stay in rather than coming out right on schedule.
        is_dominant_starter = self.is_starter and self.runs_allowed <= _DOMINANT_RUNS_ALLOWED_MAX
        if is_dominant_starter and rng is not None and rng.random() < dominant_start_chance:
            return False

        return True

    def situational_fit(self, ops_index: int, total_pitchers: int, run_diff: int, inning: int, recent_ip: float, is_save_situation: bool = False, is_closer: bool = False, closer_nonsave_fit_multiplier: float = 0.5, season_games: int = 0, season_games_avg: float = 0.0, workload_scale: float = 1.0) -> float:
        """ Creates a situational fit rating, 1.0 being the best and 0.0 the worst fit

        Factors:
          1. Situation: Does the reliever fit the situation well?
          2. Rest: Has the pitcher pitched recently?
          3. Season workload: Has he already pitched far more than the rest of the pen?

        Args:
          recent_ip: Innings this pitcher has thrown in the last few days.
          season_games: This pitcher's appearances so far this season.
          season_games_avg: The bullpen's average appearances so far this season.
          workload_scale: How heavily `recent_ip` weighs (`FreshArmsRule`). 0 ignores it.
        """

        staff_pct_rank = 1 - ( (ops_index + 1) / total_pitchers )

        score_tightness_pct_rank = 1 - ( abs(run_diff) / 6.0 )
        score_tightness_score_min = 0.5
        score_tightness_score = ( (1.0 - score_tightness_score_min) * (1 - abs(score_tightness_pct_rank - staff_pct_rank)) ) + score_tightness_score_min

        game_rp_completion_pct = min(max(inning - 5.0, 0.0) / 4.0, 1.0)
        game_completion_score_min = 0.4
        game_completion_score = ( (1.0 - game_completion_score_min) * (1 - abs(game_rp_completion_pct - staff_pct_rank)) ) + game_completion_score_min

        rest_multiplier = 1 - min(recent_ip / 3.1 * workload_scale, 0.9)

        # REDUCE LIKELIHOOD OF PITCHING THE CLOSER IN A NON-SAVE SITUATION. THE MANAGER'S CLOSER
        # USAGE SETS HOW MUCH (`closer_nonsave_fit_multiplier` DEFAULTS TO 0.5, THE OLD CONSTANT).
        closer_fit_multiplier = closer_nonsave_fit_multiplier if is_closer and not is_save_situation else 1.0

        workload_multiplier = 1.0
        if season_games_avg >= _WORKLOAD_MIN_AVG_GAMES_SAMPLE and season_games > season_games_avg:
            overage_pct = (season_games - season_games_avg) / season_games_avg
            workload_multiplier = max(_WORKLOAD_MULTIPLIER_FLOOR, 1 - overage_pct * _WORKLOAD_DAMPING_RATE)

        final_score = (score_tightness_score + game_completion_score) / 2.0 * rest_multiplier * closer_fit_multiplier * workload_multiplier

        return final_score

    def reset(self) -> None:
        self.start_inning = None
        self.end_inning = None
        self.runs_allowed = 0
        self.walks_allowed = 0
        self.icon_bonus_ip = 0
        self.short_rest_ip = 0
        self.team_runs_at_entry = 0
        self.opp_runs_at_entry = 0
