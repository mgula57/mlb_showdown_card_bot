from datetime import date, timedelta
from typing import Callable, ClassVar, Optional

from pydantic import BaseModel, Field

from ..shared.player_position import Position, PositionSlot, PositionSlotParent
from .inning import Inning
from .player import SimPitcher, SimPlayer
from .rules import SEASON_RULES, GameRules
from .stats import PitchingLog


class PositionEligibility:
    """Position-slot eligibility checks shared by roster construction (`roster.py`) and lineup
    filling (`SimTeam.fill_starting_position_players`). `PositionSlot.BE` is always excluded -
    the sim tracks bench status via roster membership, not a lineup slot.
    """

    @staticmethod
    def players_for_slot(players: list[SimPlayer], position_slot: PositionSlot, excluded_player_ids: Optional[list[str]] = None) -> list[SimPlayer]:
        """Players who can start at `position_slot`: anyone whose card covers it, plus anyone a set
        lineup puts at first base, which any hitter may play (out of position, at -1 or -2 - see
        `SimPlayer.defense_for_position_slot`)."""
        excluded_player_ids = excluded_player_ids or []
        valid_positions = position_slot.valid_positions
        return [
            player for player in players
            if player.id not in excluded_player_ids and (
                any(pos in valid_positions for pos in player.positions_and_defense.keys())
                or (position_slot == PositionSlot._1B and player.preset_position_slot == PositionSlot._1B)
            )
        ]

    @staticmethod
    def counts_by_slot(players: list[SimPlayer], current_lineup_dict: Optional[dict[str, PositionSlot]] = None) -> dict[PositionSlot, float]:
        current_lineup_dict = current_lineup_dict or {}
        positions_and_count = {}
        position_slots = [
            slot for slot in PositionSlot
            if slot.is_position_player and slot != PositionSlot.BE and slot not in current_lineup_dict.values()
        ]
        outfielders_filled = len([filled_pos for filled_pos in current_lineup_dict.values() if filled_pos.is_outfield])

        for slot in position_slots:
            players_w_eligibility_list = PositionEligibility.players_for_slot(players=players, position_slot=slot, excluded_player_ids=list(current_lineup_dict.keys()))
            players_w_eligibility = len(players_w_eligibility_list)
            if slot.is_outfield:
                players_w_eligibility = 1.1 if (3 - outfielders_filled) == players_w_eligibility else players_w_eligibility
            positions_and_count[slot] = players_w_eligibility
        return positions_and_count

    @staticmethod
    def uncovered_slots(players: list[SimPlayer]) -> list[PositionSlot]:
        """Position slots (of the 8 defensive spots) with zero eligible players in the given pool."""
        defensive_slots = [PositionSlot.CA, PositionSlot._1B, PositionSlot._2B, PositionSlot._3B, PositionSlot.SS, PositionSlot.LF, PositionSlot.CF, PositionSlot.RF]
        return [slot for slot in defensive_slots if len(PositionEligibility.players_for_slot(players=players, position_slot=slot)) == 0]


class PlayerGroup(BaseModel):

    players: list[SimPlayer]
    category: PositionSlotParent = PositionSlotParent.NONE

    def player_by_id(self, player_id: str) -> Optional[SimPlayer]:
        return next((p for p in self.players if p.id == player_id), None)

    def players_for_team(self, team: str) -> list[SimPlayer]:
        return [p for p in self.players if p.team == team]


class Bullpen(PlayerGroup):

    players: list[SimPitcher]
    pitching_log: PitchingLog = Field(default_factory=PitchingLog)
    closer_id: Optional[str] = None            # EXPLICIT CLOSER FROM BUILDER TEAM "CP" ROLE
    role_order: dict[str, int] = {}            # OPTIONAL BULLPEN RANKING CHOSEN BY THE BUILDER TEAM'S OWNER (LOWER RANKS HIGHER)
    # ARMS ONLY USED ONCE EVERY OTHER AVAILABLE RELIEVER IS GONE - E.G. A REAL MLB GAME'S OFF-DAY
    # STARTERS, WHO SIT ON THE ACTIVE ROSTER BUT AREN'T REALLY PART OF TONIGHT'S BULLPEN.
    last_resort_ids: set[str] = set()
    _closer: Optional[SimPitcher] = None       # RESOLVED ONCE, SEE `closer`

    def __init__(self, **data) -> None:
        data['category'] = PositionSlotParent.BULLPEN
        super().__init__(**data)

    @property
    def closer(self) -> SimPitcher:
        """The bullpen's closer. Fixed once the roster is built, so it's resolved lazily and cached."""
        if self._closer is None:
            explicit_closer = self.player_by_id(self.closer_id) if self.closer_id else None
            if explicit_closer:
                self._closer = explicit_closer
            else:
                relievers = [p for p in self.players if p.id not in self.last_resort_ids] or self.players
                closers = [p for p in relievers if p.has_position(Position.CL)]
                self._closer = sorted(closers if len(closers) > 0 else relievers, key=lambda x: x.points, reverse=True)[0]
        return self._closer

    @property
    def setup_man(self) -> SimPitcher:
        return self.reliever(0)

    def reliever(self, index: int) -> Optional[SimPitcher]:
        if index > ( len(self.players) - 1 ):
            return None

        return sorted([p for p in self.players if p != self.closer], key=lambda x: (x.points, x.chart.command), reverse=True)[index]

    def recent_ip_per_arm(self, game_date: date, days_back: int) -> float:
        """Innings each reliever has thrown over the last `days_back` days, on average. Starters' innings, and arms
        who aren't really in the bullpen (`last_resort_ids`), don't count."""
        arms = [p.id for p in self.players if p.id not in self.last_resort_ids]
        recent_ip = self.pitching_log.recent_ip_by_pitcher(game_date=game_date, days_back=days_back)
        return sum(recent_ip.get(pitcher_id, 0) for pitcher_id in arms) / len(arms) if arms else 0.0

    def rested_ids(self, game_date: date, rules: GameRules = SEASON_RULES) -> set[str]:
        """The relievers rested enough to pitch on `game_date`: under the innings limit over the last few days
        (today's first game of a doubleheader counts), and not coming off too many days in a row or a day past his IP."""
        tired: set[str] = set()
        if rules.reliever_innings_limit:
            tired |= set(self.pitching_log.pitcher_ids_with_recent_workload(
                game_date=game_date, days_back=rules.reliever_innings_days, ip_cutoff=rules.reliever_innings_limit,
            ))
        if rules.reliever_days_in_a_row:
            tired |= self.pitching_log.pitcher_ids_used_daily(game_date=game_date, days=rules.reliever_days_in_a_row)
        if rules.reliever_over_ip_rest:
            tired |= self.pitching_log.pitcher_ids_past_ip(
                game_date=game_date, days_back=rules.reliever_over_ip_rest, ip_by_pitcher={p.id: p.ip for p in self.players},
            )
        return {p.id for p in self.players if p.id not in tired}

    def pitchers_available(self, game_date: date, reverse_sort = False, available_ids: Optional[set[str]] = None) -> list[SimPitcher]:
        """Ordered list of pitchers not used in game yet. Best pitchers first (lowest opponent OPS).

        Args:
          available_ids: Pre-computed rest-eligible pitcher ids. Bullpen availability only changes
            between games, so callers compute this once per game rather than per plate appearance.
        """

        if available_ids is None:
            available_ids = self.rested_ids(game_date)

        available = [pitcher for pitcher in self.players if (pitcher.start_inning is None and pitcher.id in available_ids)]
        # ONE SHORT OF REST ONLY PITCHES WHEN NOBODY RESTED IS LEFT
        available = [pitcher for pitcher in available if not pitcher.is_short_of_rest] or available
        # LAST-RESORT ARMS ONLY COME INTO PLAY ONCE THE REAL BULLPEN IS EXHAUSTED.
        if self.last_resort_ids:
            available = [pitcher for pitcher in available if pitcher.id not in self.last_resort_ids] or available

        def sort_key(pitcher: SimPitcher):
            if self.role_order:
                return (self.role_order.get(pitcher.id, 99), pitcher.projected.get('onbase_plus_slugging', 0))
            return (pitcher.projected.get('onbase_plus_slugging', 0), -1 * pitcher.chart.command)

        return sorted(available, key=sort_key, reverse=reverse_sort)

    def suggested_reliever(self, game_date: date, inning: Inning, runs_scored: int, runs_allowed: int, available_ids: Optional[set[str]] = None, closer_nonsave_fit_multiplier: float = 0.5, closer_save_inning: int = 9, workload_scale: float = 1.0, matchup_fit: Optional[Callable[[SimPitcher], float]] = None) -> Optional[SimPitcher]:
        """ Uses context of the game situation to suggest which reliever is the best fit.

        Args:
          closer_nonsave_fit_multiplier / closer_save_inning: The pitching team's manager closer
            usage. Both default to the engine's original constants (0.5 and inning 9).
          workload_scale: How much each arm's recent innings count against him (`FreshArmsRule`).
          matchup_fit: Multiplies each arm's fit for the hitters due up (`SimTeam.platoon_fit`).
        """

        # CHECK IF THERE ARE AVAILABLE RELIEVERS
        available_pitchers = self.pitchers_available(game_date=game_date, available_ids=available_ids)
        num_available_pitchers = len(available_pitchers)
        if num_available_pitchers == 0:
            return None

        # DEFINE VARIABLES USED IN ALGORITHM
        is_closer_available = self.closer in available_pitchers
        run_diff = runs_scored - runs_allowed
        is_save_situation = inning.inning >= closer_save_inning and runs_scored >= runs_allowed and run_diff >= 0

        # --- CLOSER ---
        # PLAY THE CLOSER WHEN IT'S THE 9TH INNING AND IT'S A SAVE SITUATION OR HOLD SITUATION
        if is_save_situation and is_closer_available:
            return self.closer

        # SCORE EACH CANDIDATE ONCE RATHER THAN RE-DERIVING INSIDE THE SORT COMPARATOR
        recent_ip = self.pitching_log.recent_ip_by_pitcher(game_date=game_date, days_back=3)
        season_games = self.pitching_log.season_appearances_by_pitcher([p.id for p in self.players])
        season_games_avg = (sum(season_games.values()) / len(season_games)) if season_games else 0.0
        closer = self.closer
        scored = [
            (
                pitcher.situational_fit(
                    ops_index=index, total_pitchers=num_available_pitchers, run_diff=run_diff,
                    inning=inning.inning, recent_ip=recent_ip.get(pitcher.id, 0.0),
                    is_save_situation=is_save_situation, is_closer=closer is pitcher,
                    closer_nonsave_fit_multiplier=closer_nonsave_fit_multiplier,
                    season_games=season_games.get(pitcher.id, 0), season_games_avg=season_games_avg,
                    workload_scale=workload_scale,
                ) * (matchup_fit(pitcher) if matchup_fit is not None else 1.0),
                index,
                pitcher,
            )
            for index, pitcher in enumerate(available_pitchers)
        ]
        # HIGHEST FIT WINS; INDEX BREAKS TIES SO ORDERING STAYS DETERMINISTIC
        return max(scored, key=lambda t: (t[0], -t[1]))[2]

    def remove_player(self, player_id: str) -> Optional[SimPitcher]:
        """Remove a pitcher from the bullpen (e.g. for an IL move). Invalidates the cached closer."""
        removed = self.player_by_id(player_id)
        if removed is None:
            return None
        self.players = [p for p in self.players if p.id != player_id]
        if self.closer_id == player_id:
            self.closer_id = None
        self._closer = None
        return removed

    def add_player(self, pitcher: SimPitcher) -> None:
        """Add a pitcher to the bullpen (e.g. a callup). Invalidates the cached closer."""
        self.players.append(pitcher)
        self._closer = None


class Rotation(PlayerGroup):

    players: list[SimPitcher]
    pitcher_index: int = 0
    # STARTERS WHO CAN'T PITCH RIGHT NOW (A BUILT TEAM'S INJURED, `BuiltRoster`), WHOSE TURN GOES TO THE NEXT MAN
    unavailable_ids: set[str] = set()

    def __init__(self, **data) -> None:
        data['category'] = PositionSlotParent.ROTATION
        super().__init__(**data)

    def move_to_next_pitcher_index(self) -> None:
        # FROM WHOEVER TOOK THIS TURN, WHICH ISN'T `pitcher_index`'S MAN WHEN HE'S UNAVAILABLE
        index = self.index_for_id(self.current_pitcher.id) if self.unavailable_ids else self.pitcher_index
        self.pitcher_index = 0 if index == (len(self.players) - 1) else (index + 1)

    @property
    def available_players(self) -> list[SimPitcher]:
        return [p for p in self.players if p.id not in self.unavailable_ids] if self.unavailable_ids else self.players

    @property
    def current_pitcher(self) -> SimPitcher:
        if self.unavailable_ids:
            in_turn = self.players[self.pitcher_index:] + self.players[:self.pitcher_index]
            return next((p for p in in_turn if p.id not in self.unavailable_ids), in_turn[0])
        return self.players[self.pitcher_index]

    def move_to_front(self, player_id: str) -> bool:
        """Puts one pitcher first in the rotation, for a game where his start is chosen. Returns
        False, changing nothing, if he isn't in it."""
        pitcher = self.player_by_id(player_id)
        if pitcher is None:
            return False
        self.players.remove(pitcher)
        self.players.insert(0, pitcher)
        return True

    # "4 DAYS REST" IN BASEBALL PARLANCE = 5 CALENDAR DAYS BETWEEN STARTS. USED FOR
    # POSTSEASON STARTERS, AND EVERY STARTER UNDER `RotationRule.REST` (`starter_for_date`) -
    # OTHERWISE THE REGULAR SEASON USES THE PLAIN ROUND ROBIN ABOVE. THIS IS ALSO EXACTLY THE GAP A 5-MAN ROTATION PRODUCES ON A DAILY
    # SCHEDULE, SO IT REPRODUCES THAT ROUND ROBIN WHENEVER THE SCHEDULE HAS NO OFF DAYS.
    MIN_DAYS_BETWEEN_STARTS: ClassVar[int] = 5

    def days_since_last_start(self, pitcher: SimPitcher, game_date: date) -> Optional[int]:
        if pitcher.last_start_date is None:
            return None  # NEVER STARTED - TREATED AS FULLY RESTED BY `is_rested`
        return (game_date - pitcher.last_start_date).days

    def is_rested(self, pitcher: SimPitcher, game_date: date, min_days: int = MIN_DAYS_BETWEEN_STARTS) -> bool:
        days = self.days_since_last_start(pitcher, game_date)
        return days is None or days >= min_days

    def starter_for_date(self, game_date: date, min_days: int = MIN_DAYS_BETWEEN_STARTS) -> SimPitcher:
        """Starter selection by rest: best-ranked pitcher who is rested, else closest to ready.

        A never-used back-of-rotation arm is trivially "rested" (no prior start to measure
        against), so simply skipping the unrested wouldn't stop him from getting his turn on
        schedule - picking the best-ranked pitcher among those actually rested is what lets a
        team's top starters cover a series without him.
        """
        rested = [p for p in self.available_players if self.is_rested(p, game_date, min_days)]
        if rested:
            return rested[0]  # `players` IS ALREADY RANKED BEST-TO-WORST (SEE `roster.py`)
        return max(
            self.available_players,
            key=lambda p: (self.days_since_last_start(p, game_date) or 0, -p.postseason_starts, -self.players.index(p)),
        )

    def index_for_id(self, player_id: str) -> Optional[int]:
        for index, pitcher in enumerate(self.players):
            if pitcher.id == player_id:
                return index
        return None

    def replace_at_index(self, index: int, pitcher: SimPitcher) -> SimPitcher:
        """Swap the pitcher at a rotation slot in place and return the one replaced.

        `pitcher_index` is a positional round robin advanced once per team-game in
        `SimTeam.finalize_stats_post_game` - removing an element from `players` would silently
        shift every subsequent starter's turn, so rotation moves must always replace in place.
        """
        replaced = self.players[index]
        self.players[index] = pitcher
        return replaced
