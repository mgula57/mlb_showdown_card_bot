from enum import Enum
from datetime import datetime
from pydantic import BaseModel
import numpy as np

# INTERNAL
from ..shared.speed import SpeedMetric
from ..shared.player_position import PlayerType, PlayerSubType, Position
from .points import PointsMetric, ValueRange
from .images import PlayerImageComponent, TemplateImageComponent, ImageParallel, Expansion, SpecialEdition
from .chart import Chart, ChartCategory


class Era(Enum):
    """ Class that stores metadata about each Showdown Bot "Era".

    Each era represents a statistical period in baseball history. The purpose of eras is to adjust cards to the way the game was played in that period. Similar to how metrics like WAR, OPS+, ERA+ change based on the season.
    """

    PRE_1900 = "PRE 1900 ERA"
    DEAD_BALL = "DEAD BALL ERA"
    LIVE_BALL = "LIVE BALL ERA"
    INTEGRATION = "INTEGRATION ERA"
    EXPANSION = "EXPANSION ERA"
    FREE_AGENCY = "FREE AGENCY ERA"
    STEROID = "STEROID ERA"
    POST_STEROID = "POST STEROID ERA"
    STATCAST = "STATCAST ERA"
    PITCH_CLOCK = "PITCH CLOCK ERA"

    @property
    def year_range(self) -> list[int]:
        match self.name:
            case 'PRE_1900': return list(range(1884, 1900))
            case 'DEAD_BALL': return list(range(1900, 1920))
            case 'LIVE_BALL': return list(range(1920, 1942))
            case 'INTEGRATION': return list(range(1942, 1961))
            case 'EXPANSION': return list(range(1961, 1977))
            case 'FREE_AGENCY': return list(range(1977, 1994))
            case 'STEROID': return list(range(1994, 2010))
            case 'POST_STEROID': return list(range(2010, 2015))
            case 'STATCAST': return list(range(2015, 2023))
            case 'PITCH_CLOCK': 
                current_year = datetime.now().year
                return list(range(2023, current_year + 1))

    @property
    def speed_multiplier(self) -> float:
        match self.name:
            case 'PRE_1900': return 0.80
            case 'DEAD_BALL': return 0.80
            case 'PITCH_CLOCK': return 0.99
            case _: return 1.0

    @property
    def value_no_era_suffix(self) -> str:
        return self.value.replace(' ERA', '')




# ------------------------------------------------------------------------------
# BREAKOUT FRAME
# ------------------------------------------------------------------------------

class BreakoutFrameBounds(BaseModel):
    """Breakout parallel frame placement, as fractions of the card's width and height.
    The top follows the player's head, clamped between min_top and max_top."""

    left: float
    right: float
    bottom: float
    min_top: float
    max_top: float

    def box(self, size: tuple[int, int], top: float) -> tuple[int, int, int, int]:
        """Pixel (left, top, right, bottom) for a card size and a top fraction, clamped to the allowed range."""
        width, height = size
        top = min(max(top, self.min_top), self.max_top)
        return (int(width * self.left), int(height * top), int(width * self.right), int(height * self.bottom))

# ------------------------------------------------------------------------------
# SET
# ------------------------------------------------------------------------------

class Set(str, Enum):
    """ Card logic and style metadata. Includes Showdown Bot produced sets and the original WOTC sets. 
    
        WOTC:
          - 2000
          - 2001
          - 2002
          - 2003
          - 2004
          - 2005

        Showdown Bot
          - CLASSIC
          - EXPANDED
    """

    _2000 = "2000"
    _2001 = "2001"
    _2002 = "2002"
    _2003 = "2003"
    _2004 = "2004"
    _2005 = "2005"
    CLASSIC = "CLASSIC"
    EXPANDED = "EXPANDED"

    def __repr__(self) -> str:
        return self.value

    # ---------------------------------------
    # SET ORIGINATION
    # ---------------------------------------

    @property
    def is_wotc(self) -> bool:
        return self.value not in ['CLASSIC', 'EXPANDED']
    
    @property
    def is_showdown_bot(self) -> bool:
        return not self.is_wotc
    
    @property
    def year(self) -> str:
        return self.value if self.is_wotc else '2022'
    
    @property
    def is_00_01(self) -> bool:
        return self.value in ['2000','2001']
    
    @property
    def is_04_05(self) -> bool:
        return self.value in ['2004','2005']
    
    @property
    def is_after_03(self) -> bool:
        return self.value in ['2004','2005','CLASSIC','EXPANDED',]
    
    
    # ---------------------------------------
    # ELIGIBILITY
    # ---------------------------------------

    @property
    def is_eligibile_for_year_container(self) -> bool:
        return self.value in ['2000', '2001', '2002', '2003', '2004', '2005', 'CLASSIC', 'EXPANDED', ] # NOW ENABLED FOR ALL SETS
    
    @property
    def is_year_container_text(self) -> bool:
        """ Applies to 04+ sets, uses text next to logo instead of container for displaying the year"""
        return self.value in ['2004','2005','CLASSIC','EXPANDED',]

    @property
    def is_eligibile_for_year_plus_one(self) -> bool:
        return self.is_04_05 or self.value == '2003'
    
    # ---------------------------------------
    # DEFAULTS
    # ---------------------------------------
    
    def default_set_number(self, year_str: str) -> str:
        return '—' if self.value in ['2003', '2004', '2005', 'CLASSIC', 'EXPANDED'] else year_str

    # ---------------------------------------
    # METRICS
    # ---------------------------------------

    @property
    def shOPS_command_adjustment_factor_weight(self) -> float:
        return 0.15

    # ---------------------------------------
    # SPEED
    # ---------------------------------------

    @property
    def max_in_game_spd(self) -> int:
        return 28
    
    @property
    def min_in_game_spd(self) -> int:
        return 8
    
    @property
    def speed_c_cutoff(self) -> int:
        match self.value:
            case '2002': return 13
            case _: return 12

    @property
    def speed_cutoff_for_sub_percentile_sb(self) -> int:
        match self:
            case Set._2002: return 22
            case Set._2004 | Set._2005 | Set.EXPANDED: return 21
            case _: return 20

    def speed_metric_multiplier(self, metric: SpeedMetric, use_variable_speed_multiplier:bool, max_year: int) -> float:
        year_multiplier = 1.0
        match max_year:
            case year if year >= 2026: # ACCOUNT FOR INCREASE IN SB
                if use_variable_speed_multiplier:
                    year_multiplier = 1.03
                else:
                    year_multiplier = 1.05 
            case _: year_multiplier = 1.0
            
        if use_variable_speed_multiplier:
            return self.variable_speed_multiplier * year_multiplier        
        
        if metric == SpeedMetric.STOLEN_BASES:
            match self.value:
                case '2000': return 1.21 * year_multiplier
                case '2001': return 1.22 * year_multiplier
                case '2002': return 1.12 * year_multiplier
                case '2003': return 0.962 * year_multiplier
                case '2004': return 1.00 * year_multiplier
                case '2005': return 1.00 * year_multiplier
                case _: return 1.0 * year_multiplier
        
        return year_multiplier
    
    @property
    def variable_speed_multiplier(self) -> float:
        return 1.10 if self.is_00_01 else 1.00

    # ---------------------------------------
    # POSITIONS/DEFENSE
    # ---------------------------------------

    @property
    def catcher_position_name(self) -> str:
        return 'C' if self.is_00_01 else 'CA'

    def position_defense_min(self, position:Position) -> float:
        match position:
            case Position.CA:
                match self:
                    case Set._2004 | Set._2005 | Set.EXPANDED: return 2
        
        return 0

    def position_defense_max(self, position:Position) -> float:
        match position:
            case Position.CA:
                match self:
                    case Set._2001: return 10.5
                    case _: return 11
            case Position._1B: return 1
            case Position._2B: 
                match self:
                    case Set._2004 | Set._2005: return 4.5
                    case _: return 5
            case Position._3B: 
                match self:
                    case Set.EXPANDED | Set.CLASSIC: return 4.0
                    case _: return 3.50
            case Position.SS:
                match self:
                    case Set._2000: return 5.5
                    case Set.CLASSIC | Set.EXPANDED: return 6
                    case _: return 5
            case Position.CF: return 3.5 if self.is_showdown_bot else 3
            case Position.LFRF | Position.OF | Position.RF | Position.LF: return 2
            case Position.IF: return 1
            case _: return 0

    @property
    def min_number_of_games_defense(self) -> int:
        return 7 

    def min_pct_of_games_defense(self, is_multi_year:bool) -> float:
        return 0.25 if is_multi_year else 0.15

    @property
    def starting_pitcher_pct_games_started(self) -> float:
        return 0.40

    @property
    def closer_min_saves_required(self) -> int:
        return 10
    
    @property
    def num_position_slots(self) -> int:
        return 3 if self.is_showdown_bot else 2
    
    @property
    def defense_floor(self) -> int:
        return -2 if self.is_showdown_bot else 0
    
    @property
    def infield_plus_one_requirement(self) -> int:
        return 6
    
    @property
    def infield_plus_two_requirement(self) -> int:
        return 10

    @property
    def is_outfield_split(self) -> bool:
        return self.value in ['2000','2001','2002']

    @property
    def dh_string(self) -> str:
        return 'DH' if self.value == '2000' else '–'
    
    @property
    def is_cf_eligible_for_lfrf(self) -> bool:
        return self in [Set._2000, Set._2001, Set.CLASSIC, Set.EXPANDED,]

    # ---------------------------------------
    # ICONS
    # ---------------------------------------

    @property
    def has_icons(self) -> bool:
        return self.value in ['2003','2004','2005','CLASSIC','EXPANDED',]
    
    @property
    def has_icon_pts(self) -> bool:
        return self.has_icons and self.value != 'CLASSIC'
    
    def icon_paste_coordinates(self, index:int) -> tuple[int,int]:
        match self.value:
            case '2003':
                y_position = 1905 if (index % 2) == 1 else 1830
                starting_x = 1005
                x_offset = int(-75 * (round(index * 1.001 / 2.0) - 1))
                return (starting_x + x_offset, y_position)

            case '2004' | '2005' | 'CLASSIC' | 'EXPANDED':
                is_04_05 = self.value in ['2004','2005']
                starting_x = 1050 if is_04_05 else 0
                starting_y = 1695 if is_04_05 else -4
                distance_between_icons = 75 if is_04_05 else 69
                return (int(starting_x + ( (index - 1) * distance_between_icons )), starting_y)


    # ---------------------------------------
    # CHART
    # ---------------------------------------    

    def command_options(self, player_type:PlayerType) -> list[int]:
        """List of commands for the given player subtype
        
        Args:
          player_type: Player type attribute (PITCHER, HITTER)

        Returns:
          List of commands for the given player subtype.
        """

        match player_type:
            case PlayerType.HITTER:
                return list(range(7, 17)) if self.has_expanded_chart else list(range(4, 14))
            case PlayerType.PITCHER:
                return list(range(1, 7)) if self.has_expanded_chart else list(range(0, 7))

    def command_accuracy_weighting(self, command:int, outs:int, player_sub_type:PlayerSubType, year:int | None = None, whip:float | None = None) -> float:
        """List of commands are corresponding accuracy weighting

        Args:
          command: Control/Onbase rating for player.
          outs: Number of outs for the current play.
          player_sub_type: Player subtype attribute (POSITION_PLAYER, STARTING_PITCHER, RELIEF_PITCHER)
          year: Last year of the card's stats period. Used for 2026+ adjustments.
          whip: Pitcher's real WHIP. Used for 2026+ adjustments.

        Returns:
          Multiplier for the accuracy of the chart for the given command + set.
        """

        match self:
            case Set._2000:
                match command:
                    case 1: return 0.925
                    case 2: return 0.925

                # Dont adjust anything pre-2026
                if year is None or year < 2026:
                    return 1.0

                is_hitter = player_sub_type == PlayerSubType.POSITION_PLAYER
                if not is_hitter:
                    return 1.0

                # Bump down 8 onbase 5 out players slightly to better match WOTC
                if command == 8 and outs == 5 and year >= 2026:
                    return 0.985 # 2026+ HITTERS: SLIGHTLY PENALIZE 8 ONBASE WITH 5 OUTS

                # Bump down 7 onbase 3 out players slightly to better match WOTC
                if command == 7 and outs == 3 and year >= 2026:
                    return 0.985 # 2026+ HITTERS: SLIGHTLY PENALIZE 7 ONBASE WITH 3 OUTS

                # Bump up higher OB and 5 out players to better match WOTC
                if command >= 9 and outs == 5 and year >= 2026:
                    return 1.02 # 2026+ HITTERS: SLIGHTLY FAVOR 9+ ONBASE WITH 5 OUTS

                if command >= 10 and year >= 2026:
                    return 1.02 # 2026+ HITTERS: SLIGHTLY FAVOR 10+ ONBASE IN GENERAL

                if command >= 9 and outs == 4 and year >= 2026:
                    return 1.002 # 2026+ HITTERS: SLIGHTLY FAVOR 9+ ONBASE IN GENERAL
                
            case Set._2001:
                match command:
                    case 0: return 0.995
                    case 1: return 0.990
                    case 2: return 0.990
            case Set._2004 | Set._2005:
                # 2026+ PITCHERS SKEWED TOWARDS 1-2 CONTROL, NUDGE PITCHERS WITH A BETTER WHIP THAN WOTC'S TYPICAL PITCHER AT THAT CONTROL UPWARDS
                is_pitcher = player_sub_type != PlayerSubType.POSITION_PLAYER
                if not is_pitcher or year is None or year < 2026 or whip is None:
                    return 1.0
                weight, whip_cutoff = {
                    1: (0.970, 1.50),
                    2: (0.970, 1.40),
                    3: (0.990, 1.30)
                }.get(command, (1.0, 0))
                return weight if whip < whip_cutoff else 1.0

        return 1.0

    def test_command_out_combinations(self, is_pitcher:bool) -> list[tuple[int,int]]:
        hitter_command_range = np.arange(8, 11, 0.1).tolist() if self.has_expanded_chart else np.arange(6, 9, 0.1).tolist()
        hitter_out_range = np.arange(5, 8, 0.1).tolist() if self.has_expanded_chart else np.arange(2, 5, 0.1).tolist()
        command_range = np.arange(1, 5, 0.1).tolist() if is_pitcher else hitter_command_range
        outs_range = np.arange(15, 18, 0.1).tolist() if is_pitcher else hitter_out_range
        all_combos = [(c, o) for c in command_range for o in outs_range]
        return all_combos

    @property
    def has_expanded_chart(self) -> bool:
        return self.value in ['2002','2003','2004','2005','EXPANDED',]
    
    @property
    def has_classic_chart(self) -> bool:
        return not self.has_expanded_chart
    
    @property
    def is_chart_horizontal(self) -> bool:
        return self.is_after_03
    
    @property
    def pu_normalizer_1988(self) -> float:
        return 0.5
     
    @property
    def is_batting_avg_command_out_multiplier(self) -> bool:
        """Returns True if the set has a batting average multiplier"""
        return self in [Set._2003, Set._2004, Set._2005, Set.EXPANDED]

    # ---------------------------------------
    # POINTS
    # ---------------------------------------    

    def pts_metric_weight(self, player_sub_type:PlayerSubType, metric:PointsMetric) -> int:
        match self.value:
            case '2000':
                match player_sub_type:
                    case PlayerSubType.POSITION_PLAYER: 
                        match metric:
                            case PointsMetric.DEFENSE: return 60
                            case PointsMetric.SPEED: return 80
                            case PointsMetric.ONBASE: return 120
                            case PointsMetric.AVERAGE: return 60
                            case PointsMetric.SLUGGING: return 60
                            case PointsMetric.HOME_RUNS: return 110
                            case PointsMetric.COMMAND: return 150
                    case PlayerSubType.STARTING_PITCHER: 
                        match metric:
                            case PointsMetric.IP: return 105
                            case PointsMetric.ONBASE: return 400
                            case PointsMetric.AVERAGE: return 55
                            case PointsMetric.SLUGGING: return 220
                            case PointsMetric.OUT_DISTRIBUTION: return 30
                            case PointsMetric.COMMAND: return 100
                    case PlayerSubType.RELIEF_PITCHER: 
                        match metric:
                            case PointsMetric.IP: return 0 # IP IS ADJUSTED ELSEWHERE
                            case PointsMetric.ONBASE: return 165
                            case PointsMetric.AVERAGE: return 10
                            case PointsMetric.SLUGGING: return 105
                            case PointsMetric.OUT_DISTRIBUTION: return 10
            case '2001' | 'CLASSIC':
                match player_sub_type:
                    case PlayerSubType.POSITION_PLAYER: 
                        match metric:
                            case PointsMetric.DEFENSE: return 60
                            case PointsMetric.SPEED: return 55
                            case PointsMetric.ONBASE: return 140
                            case PointsMetric.AVERAGE: return 45
                            case PointsMetric.SLUGGING: return 140
                            case PointsMetric.HOME_RUNS: return 45
                            case PointsMetric.COMMAND: return 70
                    case PlayerSubType.STARTING_PITCHER: 
                        match metric:
                            case PointsMetric.IP: return 105
                            case PointsMetric.ONBASE: return 410
                            case PointsMetric.AVERAGE: return 35
                            case PointsMetric.SLUGGING: return 190
                            case PointsMetric.OUT_DISTRIBUTION: return 30
                            case PointsMetric.COMMAND: return 50
                    case PlayerSubType.RELIEF_PITCHER: 
                        match metric:
                            case PointsMetric.IP: return 0 # IP IS ADJUSTED ELSEWHERE
                            case PointsMetric.ONBASE: return 185
                            case PointsMetric.AVERAGE: return 20
                            case PointsMetric.SLUGGING: return 75
                            case PointsMetric.OUT_DISTRIBUTION: return 20
                            case PointsMetric.COMMAND: return 25
            case '2002':
                match player_sub_type:
                    case PlayerSubType.POSITION_PLAYER: 
                        match metric:
                            case PointsMetric.DEFENSE: return 65
                            case PointsMetric.SPEED: return 75
                            case PointsMetric.ONBASE: return 110
                            case PointsMetric.COMMAND: return 40
                            case PointsMetric.AVERAGE: return 30
                            case PointsMetric.SLUGGING: return 130
                            case PointsMetric.HOME_RUNS: return 70
                    case PlayerSubType.STARTING_PITCHER: 
                        match metric:
                            case PointsMetric.IP: return 85
                            case PointsMetric.ONBASE: return 360
                            case PointsMetric.AVERAGE: return 25
                            case PointsMetric.SLUGGING: return 160
                            case PointsMetric.OUT_DISTRIBUTION: return 45
                            case PointsMetric.COMMAND: return 70
                    case PlayerSubType.RELIEF_PITCHER: 
                        match metric:
                            case PointsMetric.IP: return 0 # IP IS ADJUSTED ELSEWHER
                            case PointsMetric.ONBASE: return 150
                            case PointsMetric.AVERAGE: return 20
                            case PointsMetric.SLUGGING: return 60
                            case PointsMetric.OUT_DISTRIBUTION: return 10
                            case PointsMetric.COMMAND: return 35
            case '2003': 
                match player_sub_type:
                    case PlayerSubType.POSITION_PLAYER: 
                        match metric:
                            case PointsMetric.DEFENSE: return 65
                            case PointsMetric.SPEED: return 65
                            case PointsMetric.ONBASE: return 170
                            case PointsMetric.AVERAGE: return 70
                            case PointsMetric.SLUGGING: return 170
                            case PointsMetric.HOME_RUNS: return 50
                    case PlayerSubType.STARTING_PITCHER: 
                        match metric:
                            case PointsMetric.IP: return 70
                            case PointsMetric.ONBASE: return 350
                            case PointsMetric.AVERAGE: return 60
                            case PointsMetric.SLUGGING: return 190
                            case PointsMetric.OUT_DISTRIBUTION: return 40
                            case PointsMetric.COMMAND: return 150
                    case PlayerSubType.RELIEF_PITCHER: 
                        match metric:
                            case PointsMetric.IP: return 0 # IP IS ADJUSTED ELSEWHERE
                            case PointsMetric.ONBASE: return 190
                            case PointsMetric.AVERAGE: return 25
                            case PointsMetric.SLUGGING: return 80
                            case PointsMetric.OUT_DISTRIBUTION: return 25
                            case PointsMetric.COMMAND: return 70
            case '2004':
                match player_sub_type:
                    case PlayerSubType.POSITION_PLAYER: 
                        match metric:
                            case PointsMetric.DEFENSE: return 70
                            case PointsMetric.SPEED: return 60
                            case PointsMetric.ONBASE: return 170
                            case PointsMetric.AVERAGE: return 60
                            case PointsMetric.SLUGGING: return 200
                            case PointsMetric.HOME_RUNS: return 45
                    case PlayerSubType.STARTING_PITCHER: 
                        match metric:
                            case PointsMetric.IP: return 85
                            case PointsMetric.ONBASE: return 310
                            case PointsMetric.AVERAGE: return 50
                            case PointsMetric.SLUGGING: return 170
                            case PointsMetric.OUT_DISTRIBUTION: return 30
                            case PointsMetric.COMMAND: return 230
                    case PlayerSubType.RELIEF_PITCHER: 
                        match metric:
                            case PointsMetric.IP: return 0 # IP IS ADJUSTED ELSEWHERE
                            case PointsMetric.ONBASE: return 170
                            case PointsMetric.AVERAGE: return 20
                            case PointsMetric.SLUGGING: return 50
                            case PointsMetric.OUT_DISTRIBUTION: return 20
                            case PointsMetric.COMMAND: return 120
            case '2005' | 'EXPANDED':
                match player_sub_type:
                    case PlayerSubType.POSITION_PLAYER: 
                        match metric:
                            case PointsMetric.DEFENSE: return 65
                            case PointsMetric.SPEED: return 45
                            case PointsMetric.ONBASE: return 175
                            case PointsMetric.AVERAGE: return 60
                            case PointsMetric.SLUGGING: return 225
                            case PointsMetric.HOME_RUNS: return 45
                    case PlayerSubType.STARTING_PITCHER: 
                        match metric:
                            case PointsMetric.IP: return 75
                            case PointsMetric.ONBASE: return 370
                            case PointsMetric.AVERAGE: return 50
                            case PointsMetric.SLUGGING: return 150
                            case PointsMetric.OUT_DISTRIBUTION: return 30
                            case PointsMetric.COMMAND: return 220
                    case PlayerSubType.RELIEF_PITCHER: 
                        match metric:
                            case PointsMetric.IP: return 0 # IP IS ADJUSTED ELSEWHERE
                            case PointsMetric.ONBASE: return 220
                            case PointsMetric.AVERAGE: return 20
                            case PointsMetric.SLUGGING: return 80
                            case PointsMetric.OUT_DISTRIBUTION: return 20
                            case PointsMetric.COMMAND: return 135

        return 0
    
    def pts_positional_defense_weight(self, position:Position) -> float:
        
        if position.is_pitcher or position == Position.DH:
            return 0
        
        match self.value:
            case '2000':
                match position:
                    case Position.CA: return 1.25
                    case Position._1B: return 0.25
                    case Position._2B: return 1.0
                    case Position._3B: return 1.0
                    case Position.SS: return 0.80 # SURPRISING, BUT ACCORDING TO WOTC TESTS ITS RIGHT
                    case Position.CF: return 1.0
                    case Position.OF: return 0.89
                    case Position.LFRF: return 0.75
                    case Position.IF: return 1.0
            case '2001':
                match position:
                    case Position.CA: return 1.3
                    case Position._1B: return 0.5
                    case Position._2B: return 1.3
                    case Position._3B: return 1.0
                    case Position.SS: return 1.3
                    case Position.CF: return 1.1
                    case Position.OF: return 1.0
                    case Position.LFRF: return 0.65
                    case Position.IF: return 1.0
            case '2002':
                match position:
                    case Position.CA: return 1.25
                    case Position._1B: return 0.5
                    case Position._2B: return 1.0
                    case Position._3B: return 1.0
                    case Position.SS: return 1.1
                    case Position.CF: return 1.0
                    case Position.OF: return 1.0
                    case Position.LFRF: return 0.75
                    case Position.IF: return 1.0
            case '2003':
                match position:
                    case Position.CA: return 1.25
                    case Position._1B: return 0.5
                    case Position._2B: return 1.15
                    case Position._3B: return 1.10
                    case Position.SS: return 1.20
                    case Position.CF: return 1.0
                    case Position.OF: return 0.95
                    case Position.LFRF: return 0.75
                    case Position.IF: return 1.0
            case '2004' | '2005':
                match position:
                    case Position.CA: return 1.25
                    case Position._1B: return 0.5
                    case Position._2B: return 1.0
                    case Position._3B: return 1.0
                    case Position.SS: return 1.0
                    case Position.CF: return 1.0
                    case Position.OF: return 1.0
                    case Position.LFRF: return 1.0
                    case Position.IF: return 1.0
            case 'CLASSIC' | 'EXPANDED':
                match position:
                    case Position.CA: return 1.4
                    case Position._1B: return 0.5
                    case Position._2B: return 1.0
                    case Position._3B: return 1.0
                    case Position.SS: return 1.0
                    case Position.CF: return 1.0
                    case Position.OF: return 1.0
                    case Position.LFRF: return 0.75
                    case Position.IF: return 1.0
        return 1.0

    def pts_position_defense_value_range(self, position:Position) -> ValueRange:
        """Returns the min and max values for the defensive points for a given position and set."""

        # DEFINE MINIMUM/MAXIMUM
        min = 0
        max = self.position_defense_max(position=position)

        # MAKE ANY ADJUSTMENTS PER SET
        match self:
            case Set._2002:
                match position:
                    case Position.CA: 
                        min = 3
                        max = 9
        return ValueRange(min = min, max = max)

    def pts_allow_negatives(self, player_sub_type:PlayerSubType) -> bool:
        match self.value:
            case '2000':
                match player_sub_type:
                    case PlayerSubType.POSITION_PLAYER: return False
                    case PlayerSubType.STARTING_PITCHER: return False
                    case PlayerSubType.RELIEF_PITCHER: return False
            case '2001' | 'CLASSIC':
                match player_sub_type:
                    case PlayerSubType.POSITION_PLAYER: return True
                    case PlayerSubType.STARTING_PITCHER: return True
                    case PlayerSubType.RELIEF_PITCHER: return True
            case '2002':
                match player_sub_type:
                    case PlayerSubType.POSITION_PLAYER: return True
                    case PlayerSubType.STARTING_PITCHER: return True
                    case PlayerSubType.RELIEF_PITCHER: return True
            case '2003':
                match player_sub_type:
                    case PlayerSubType.POSITION_PLAYER: return False
                    case PlayerSubType.STARTING_PITCHER: return True
                    case PlayerSubType.RELIEF_PITCHER: return True
            case '2004' | '2005' | 'EXPANDED':
                match player_sub_type:
                    case PlayerSubType.POSITION_PLAYER: return True
                    case PlayerSubType.STARTING_PITCHER: return True
                    case PlayerSubType.RELIEF_PITCHER: return True

    def pts_decay_rate_and_start(self, player_sub_type:PlayerSubType) -> tuple[float, int]:
        """Returns the decay rate and starting point value for the normalization process.
        Depends on player subtype

        Args:
            player_sub_type (PlayerSubType): The player subtype (position player, starting pitcher, relief pitcher)

        Returns:
            float: The decay rate
            float: The starting point value
        """

        match self.value:
            case '2000':
                match player_sub_type:
                    case PlayerSubType.POSITION_PLAYER: return 0.75, 500
                    case PlayerSubType.STARTING_PITCHER: return 0.525, 400
                    case PlayerSubType.RELIEF_PITCHER: return 0.55, 100
            case '2001' | 'CLASSIC':
                match player_sub_type:
                    case PlayerSubType.POSITION_PLAYER: return 0.90, 550
                    case PlayerSubType.STARTING_PITCHER: return 0.55, 425
                    case PlayerSubType.RELIEF_PITCHER: return 0.65, 270
            case '2002':
                match player_sub_type:
                    case PlayerSubType.POSITION_PLAYER: return 0.99, 500
                    case PlayerSubType.STARTING_PITCHER: return 0.85, 300
                    case PlayerSubType.RELIEF_PITCHER: return 0.90, 100
            case '2003':
                match player_sub_type:
                    case PlayerSubType.POSITION_PLAYER: return 0.70, 500
                    case PlayerSubType.STARTING_PITCHER: return 0.70, 300
                    case PlayerSubType.RELIEF_PITCHER: return 0.55, 150
            case '2004':
                match player_sub_type:
                    case PlayerSubType.POSITION_PLAYER: return 0.60, 500
                    case PlayerSubType.STARTING_PITCHER: return 0.55, 400
                    case PlayerSubType.RELIEF_PITCHER: return 0.57, 150
            case '2005' | 'EXPANDED':
                match player_sub_type:
                    case PlayerSubType.POSITION_PLAYER: return 0.60, 400
                    case PlayerSubType.STARTING_PITCHER: return 0.55, 350
                    case PlayerSubType.RELIEF_PITCHER: return 0.52, 140
        
        # DEFAULT IS NONE
        return None

    @property
    def pts_gb_min_max_dict(self) -> ValueRange:
        return ValueRange(min = 0.3, max = 0.5)
    
    def pts_ip_multiplier(self, player_sub_type:PlayerSubType, ip:int) -> float:
        """Apply a multiplier to the negative IP points for a player subtype and IP value."""

        match player_sub_type:
            case PlayerSubType.RELIEF_PITCHER:
                match self.value:
                    case '2000':
                        match ip:
                            case 2: return 2.10
                            case 3: return 2.40
                    case '2001' | 'CLASSIC':
                        match ip:
                            case 2: return 1.40
                            case 3: return 2.00
                    case '2002':
                        match ip:
                            case 2: return 1.15
                            case 3: return 1.65
                    case '2003':
                        match ip:
                            case 2: return 1.10
                            case 3: return 1.60
                    case '2004':
                        match ip:
                            case 2: return 1.35
                            case 3: return 1.85
                    case '2005' | 'EXPANDED':
                        match ip:
                            case 2: return 1.20
                            case 3: return 1.70
            case PlayerSubType.STARTING_PITCHER:
                match self.value:
                    case '2000':
                        match ip:
                            case 4: return 0.70
                            case 5: return 0.85
                            case 9: return 1.02
                    case '2001' | 'CLASSIC':
                        match ip:
                            case 4: return 0.75
                            case 5: return 0.925
                            case 9: return 1.04
                    case '2002' | '2003':
                        match ip:
                            case 4: return 0.80
                            case 5: return 0.97
                            case 7: return 1.01
                            case 8: return 1.03
                            case 9: return 1.04
                    case '2004':
                        match ip:
                            case 4: return 0.80
                            case 5: return 0.97
                            case 8: return 1.00
                            case 9: return 1.04
                    case '2005' | 'EXPANDED':
                        match ip:
                            case 4: return 0.80
                            case 5: return 0.97
                            case 8: return 1.00
                            case 9: return 1.04

        return 1.0

    @property
    def pts_use_max_for_defense(self) -> bool:
        """Some sets use a max defensive PT value for multi-position players, others do not."""
        return self.value in ['2000', '2001']

    def pts_position_adjustment(self, positions: list[Position]) -> int:
        """Apply adjustment to the positional points for a given position and set.
        
        For multi-position players, the adjustment is taken as an avg.
        """

        pts_adjustments: list[int] = []
        for position in positions:
            match self:
                case Set._2000:
                    match position:
                        case Position.CL: pts_adjustments.append(25)
                case Set._2001: 
                    match position:
                        case Position.DH: pts_adjustments.append(-25)
                case Set._2002: 
                    match position:
                        case Position.DH: pts_adjustments.append(-35)
                        case Position.CL: pts_adjustments.append(15)
        
        return sum(pts_adjustments) if len(pts_adjustments) > 0 else 0

    # ---------------------------------------
    # POINTS RANGES FOR PERCENTILES
    # ---------------------------------------

    def pts_range_for_metric(self, metric:PointsMetric, player_sub_type:PlayerSubType) -> ValueRange:
        match metric:
            case PointsMetric.ONBASE:
                return self.pts_obp_percentile_range(player_sub_type=player_sub_type)
            case PointsMetric.AVERAGE:
                return self.pts_ba_percentile_range(player_sub_type=player_sub_type)
            case PointsMetric.SLUGGING:
                return self.pts_slg_percentile_range(player_sub_type=player_sub_type)
            case PointsMetric.SPEED | PointsMetric.IP:
                return self.pts_speed_or_ip_percentile_range(player_sub_type=player_sub_type)
            case PointsMetric.HOME_RUNS:
                return self.pts_hr_percentile_range
            case PointsMetric.COMMAND:
                return self.pts_command_percentile_range(player_sub_type=player_sub_type)

    def pts_obp_percentile_range(self, player_sub_type:PlayerSubType) -> ValueRange:
        match self.value:
            case '2000':
                match player_sub_type:
                    case PlayerSubType.STARTING_PITCHER: return ValueRange(min = 0.245, max = 0.385)
                    case PlayerSubType.RELIEF_PITCHER: return ValueRange(min = 0.190, max = 0.43)
                    case PlayerSubType.POSITION_PLAYER: return ValueRange(min = 0.285, max = 0.450)
            case '2001' | 'CLASSIC':
                match player_sub_type:
                    case PlayerSubType.STARTING_PITCHER: return ValueRange(min = 0.240, max = 0.400)
                    case PlayerSubType.RELIEF_PITCHER: return ValueRange(min = 0.240, max = 0.385)
                    case PlayerSubType.POSITION_PLAYER: return ValueRange(min = 0.295, max = 0.450)
            case '2002':
                match player_sub_type:
                    case PlayerSubType.STARTING_PITCHER: return ValueRange(min = 0.250, max = 0.380)
                    case PlayerSubType.RELIEF_PITCHER: return ValueRange(min = 0.250, max = 0.355)
                    case PlayerSubType.POSITION_PLAYER: return ValueRange(min = 0.295, max = 0.440)
            case '2003':
                match player_sub_type:
                    case PlayerSubType.STARTING_PITCHER: return ValueRange(min = 0.230, max = 0.400)
                    case PlayerSubType.RELIEF_PITCHER: return ValueRange(min = 0.230, max = 0.410)
                    case PlayerSubType.POSITION_PLAYER: return ValueRange(min = 0.285, max = 0.430)
            case '2004':
                match player_sub_type:
                    case PlayerSubType.STARTING_PITCHER: return ValueRange(min = 0.210, max = 0.410)
                    case PlayerSubType.RELIEF_PITCHER: return ValueRange(min = 0.210, max = 0.410)
                    case PlayerSubType.POSITION_PLAYER: return ValueRange(min = 0.300, max = 0.415)
            case '2005' | 'EXPANDED':
                match player_sub_type:
                    case PlayerSubType.STARTING_PITCHER: return ValueRange(min = 0.210, max = 0.410)
                    case PlayerSubType.RELIEF_PITCHER: return ValueRange(min = 0.200, max = 0.410)
                    case PlayerSubType.POSITION_PLAYER: return ValueRange(min = 0.300, max = 0.415)

    def pts_ba_percentile_range(self, player_sub_type:PlayerSubType) -> ValueRange:
        match self.value:
            case '2000':
                match player_sub_type:
                    case PlayerSubType.STARTING_PITCHER: return ValueRange(min = 0.210, max = 0.300)
                    case PlayerSubType.RELIEF_PITCHER: return ValueRange(min = 0.210, max = 0.300)
                    case PlayerSubType.POSITION_PLAYER: return ValueRange(min = 0.230, max = 0.330)
            case '2001' | 'CLASSIC':
                match player_sub_type:
                    case PlayerSubType.STARTING_PITCHER: return ValueRange(min = 0.210, max = 0.300)
                    case PlayerSubType.RELIEF_PITCHER: return ValueRange(min = 0.210, max = 0.300)
                    case PlayerSubType.POSITION_PLAYER: return ValueRange(min = 0.225, max = 0.330)
            case '2002':
                match player_sub_type:
                    case PlayerSubType.STARTING_PITCHER: return ValueRange(min = 0.210, max = 0.300)
                    case PlayerSubType.RELIEF_PITCHER: return ValueRange(min = 0.210, max = 0.290)
                    case PlayerSubType.POSITION_PLAYER: return ValueRange(min = 0.225, max = 0.330)
            case '2003':
                match player_sub_type:
                    case PlayerSubType.STARTING_PITCHER: return ValueRange(min = 0.210, max = 0.290)
                    case PlayerSubType.RELIEF_PITCHER: return ValueRange(min = 0.210, max = 0.290)
                    case PlayerSubType.POSITION_PLAYER: return ValueRange(min = 0.245, max = 0.320)
            case '2004':
                match player_sub_type:
                    case PlayerSubType.STARTING_PITCHER: return ValueRange(min = 0.210, max = 0.280)
                    case PlayerSubType.RELIEF_PITCHER: return ValueRange(min = 0.210, max = 0.280)
                    case PlayerSubType.POSITION_PLAYER: return ValueRange(min = 0.245, max = 0.315)
            case '2005' | 'EXPANDED':
                match player_sub_type:
                    case PlayerSubType.STARTING_PITCHER: return ValueRange(min = 0.210, max = 0.280)
                    case PlayerSubType.RELIEF_PITCHER: return ValueRange(min = 0.210, max = 0.280)
                    case PlayerSubType.POSITION_PLAYER: return ValueRange(min = 0.245, max = 0.330)

    def pts_slg_percentile_range(self, player_sub_type:PlayerSubType) -> ValueRange:
        match self.value:
            case '2000':
                match player_sub_type:
                    case PlayerSubType.STARTING_PITCHER: return ValueRange(min = 0.350, max = 0.500)
                    case PlayerSubType.RELIEF_PITCHER: return ValueRange(min = 0.300, max = 0.600)
                    case PlayerSubType.POSITION_PLAYER: return ValueRange(min = 0.350, max = 0.550)
            case '2001' | 'CLASSIC':
                match player_sub_type:
                    case PlayerSubType.STARTING_PITCHER: return ValueRange(min = 0.340, max = 0.500)
                    case PlayerSubType.RELIEF_PITCHER: return ValueRange(min = 0.345, max = 0.500)
                    case PlayerSubType.POSITION_PLAYER: return ValueRange(min = 0.370, max = 0.545)
            case '2002':
                match player_sub_type:
                    case PlayerSubType.STARTING_PITCHER: return ValueRange(min = 0.350, max = 0.480)
                    case PlayerSubType.RELIEF_PITCHER: return ValueRange(min = 0.330, max = 0.445)
                    case PlayerSubType.POSITION_PLAYER: return ValueRange(min = 0.370, max = 0.550)
            case '2003':
                match player_sub_type:
                    case PlayerSubType.STARTING_PITCHER: return ValueRange(min = 0.330, max = 0.480)
                    case PlayerSubType.RELIEF_PITCHER: return ValueRange(min = 0.310, max = 0.500)
                    case PlayerSubType.POSITION_PLAYER: return ValueRange(min = 0.360, max = 0.550)
            case '2004':
                match player_sub_type:
                    case PlayerSubType.STARTING_PITCHER: return ValueRange(min = 0.320, max = 0.450)
                    case PlayerSubType.RELIEF_PITCHER: return ValueRange(min = 0.320, max = 0.470)
                    case PlayerSubType.POSITION_PLAYER: return ValueRange(min = 0.370, max = 0.550)
            case '2005' | 'EXPANDED':
                match player_sub_type:
                    case PlayerSubType.STARTING_PITCHER: return ValueRange(min = 0.320, max = 0.470)
                    case PlayerSubType.RELIEF_PITCHER: return ValueRange(min = 0.300, max = 0.470)
                    case PlayerSubType.POSITION_PLAYER: return ValueRange(min = 0.370, max = 0.550)

    def pts_speed_or_ip_percentile_range(self, player_sub_type:PlayerSubType) -> ValueRange:
        match player_sub_type:
            case PlayerSubType.POSITION_PLAYER:
                match self:
                    case Set._2000: return ValueRange(min = 12, max = 20)
                    case Set._2002: return ValueRange(min = 12, max = 19)
                    case _: return ValueRange(min = 10, max = 20)
            case PlayerSubType.RELIEF_PITCHER:
                return ValueRange(min = 1, max = 2) # IP
            case PlayerSubType.STARTING_PITCHER:
                return ValueRange(min = 5, max = 8) # IP

    def pts_command_percentile_range(self, player_sub_type:PlayerSubType) -> ValueRange:
        match player_sub_type:
            case PlayerSubType.POSITION_PLAYER:
                onbase_min = 9 if self.has_expanded_chart else 6
                onbase_max = 13 if self.has_expanded_chart else 11
                return ValueRange(min = onbase_min, max = onbase_max)
            case PlayerSubType.RELIEF_PITCHER | PlayerSubType.STARTING_PITCHER:
                match self:
                    case Set._2004 | Set._2005 | Set.EXPANDED:
                        return ValueRange(min = 1, max = 6)
                return ValueRange(min = 2, max = 6)
            
    @property
    def pts_hr_percentile_range(self) -> ValueRange:
        return ValueRange(min = 10, max = 35)

    # ---------------------------------------
    # CARD SIZING
    # ---------------------------------------

    @property
    def card_size(self) -> tuple[int,int]:
        return (1500,2100)

    @property
    def card_size_final(self) -> tuple[int,int]:
        return (1488,2079)

    @property
    def card_border_padding(self) -> tuple[int,int]:
        return 72

    @property
    def card_size_bordered(self) -> tuple[int,int]:
        default_width, default_height = self.card_size
        return (default_width + int(self.card_border_padding*2), default_height + int(self.card_border_padding*2))

    @property
    def card_size_bordered_final(self) -> tuple[int,int]:
        default_width, default_height = self.card_size_final
        return (default_width + int(self.card_border_padding*2), default_height + int(self.card_border_padding*2))

    # ---------------------------------------
    # IMAGES
    # ---------------------------------------

    @property
    def template_year(self) -> str:
        match self.value:
            case '2005': return '2004'
            case _: return self.year

    def template_custom_extension(self, parallel: ImageParallel) -> str:
        """Add extension to the template image path for a custom parallel. """

        match parallel:
            case ImageParallel.GOLD_FRAME:
                match self.value:
                    case '2002': return '-NO-NAME'
    
        return ''

    @property
    def has_dark_mode_template(self) -> bool:
        return self.value not in ['2004','2005',]

    @property
    def use_alternate_team_logo(self) -> bool:
        return self.is_after_03

    @property
    def super_season_year_text_color(self) -> str:
        return "#ffffff" if self.is_showdown_bot else "#982319"

    def super_season_year_paste_coordinates(self, is_multi_year:bool) -> tuple[int,int]:
        if is_multi_year:
            match self.value:
                case 'CLASSIC' | 'EXPANDED': return (122,265)
                case '2004' | '2005': return (126,110)
                case _: return (26,290)
        else:
            match self.value:
                case '2000' | '2001' | '2002' | '2003': return (24,282)
                case '2004' | '2005': return (135,90)
                case 'CLASSIC' | 'EXPANDED': return (133,252)

    @property
    def show_super_season_accolades(self) -> bool:
        return self.is_wotc
    
    @property
    def super_season_image_index(self) -> str:
        match self.value:
            case '2004' | '2005': return '2'
            case 'CLASSIC' | 'EXPANDED': return '3'
            case _: return '1'

    def super_season_text_length_cutoff(self, index:int = 1) -> int:
        if self.is_showdown_bot:
            return 14
        
        match index:
            case 1: return 16 if self.is_after_03 else 19
            case 2: return 15 if self.is_after_03 else 19
            case 3: return 11 if self.is_after_03 else 19

    @property
    def convert_final_image_to_rgb(self) -> bool:
        return self.value in ['2002','2004','2005','CLASSIC','EXPANDED',]
    
    @property
    def is_metadata_text_uppercased(self) -> bool:
        return self.value in ['2002','2004','2005']
    
    @property
    def name_text_x_buffer_pct(self) -> float:
        match self:
            case Set._2000: return 0.15
            case Set.CLASSIC | Set.EXPANDED: return 0.02
            case _: return 0.05
    
    @property
    def has_unified_set_and_year_strings(self) -> bool:
        return self.value in ['2000', '2001', '2002']
    
    @property
    def enable_cooperstown_special_edition(self) -> bool:
        return self.value in ['2002','2003','2004','2005',]

    @property
    def has_split_first_and_last_names(self) -> bool:
        return self.value == '2001'
    
    @property
    def is_team_logo_drop_shadow(self) -> bool:
        return self.value in ['CLASSIC','EXPANDED']
    
    @property
    def is_space_between_position_and_defense(self) -> bool:
        return self not in [Set.CLASSIC, Set.EXPANDED]

    def is_special_edition_name_styling(self, special_edition:SpecialEdition) -> bool:
        # SPECIAL EDITIONS
        match special_edition:
            case SpecialEdition.ASG_2024 | SpecialEdition.ASG_2025 | SpecialEdition.ASG_2026:
                return self.value in ['2000','2001']
            case SpecialEdition.WBC:
                return self.value in ['2000', '2001']
        
        return False

    # ---------------------------------------
    # PLAYER IMAGE
    # ---------------------------------------

    @property
    def player_image_gdrive_folder_id(self) -> str:
        return '1htwN6r-9QNHJzg6Jq56dGXuJxD2QNaGv' # UNIVERSAL
    
    @property
    def player_image_bleed_size(self) -> tuple[int,int]:
        """Size of Showdown Bot library auto images: the card size plus the bleed that player image crops rely on. User library images at this size get the same crops."""
        return (1950,2730)

    def player_image_crop_size(self, special_edition:SpecialEdition = SpecialEdition.NONE) -> tuple[int,int]:

        # SPECIAL CASES
        match special_edition:
            case SpecialEdition.ASG_2024 | SpecialEdition.ASG_2026:
                match self:
                    case Set._2000: return (1200,1680) # MATCH 01 IF ASG
                    case Set._2004 | Set._2005: return (1350,1890) # MAKE SLIGHTLY LARGER        
            case SpecialEdition.ASG_2025:
                match self:
                    case Set._2000 | Set._2001: return (1350,1890)
                    case Set.CLASSIC | Set.EXPANDED: return (1305,1827)

        match self.value:
            case '2000': return (1500,2100)
            case '2001': return (1200,1680)
            case '2002' | '2003': return (1305,1827)
            case '2004' | '2005': return (1500,2100)
            case 'CLASSIC' | 'EXPANDED': return (1200,1680)

    def player_image_crop_adjustment(self, special_edition:SpecialEdition = SpecialEdition.NONE) -> tuple[int,int]:

        # SPECIAL CASES
        match special_edition:
            case SpecialEdition.WBC:
                match self:
                    case Set._2000: return (45,-300) # MOVE TO LEFT A BIT
                    case Set._2001: return (35,-460) # MOVE TO LEFT A BIT
            case SpecialEdition.ASG_2024:
                match self:
                    case Set._2000: return (-35,-460) # MATCH 01 IF ASG
                    case Set._2004 | Set._2005: return (0, int((self.player_image_crop_size(special_edition)[1] - 2100) / 2))
            case SpecialEdition.ASG_2025:
                match self:
                    case Set._2000 | Set._2001: return (25,-400) # 2025 ASG HAS LOTS OF SPACE TO THE LEFT SIDE
            case SpecialEdition.ASG_2026:
                match self:
                    case Set._2000: return (45,-480) # MOVE TO LEFT A BIT
                    case Set._2001: return (35,-460) # MOVE TO LEFT A BIT
                    case Set._2002: return (100,-200) # MOVE LEFT
                    case Set._2003: return (125,-100)
                    case Set._2004 | Set._2005: return (0, int((self.player_image_crop_size(special_edition)[1] - 2100) / 2))

        match self.value:
            case '2000': return (-25,-300)
            case '2001': return (-35,-460)
            case '2002': return (75,-250)
            case '2003': return (75,-150)
            case '2004' | '2005': return (0,0)
            case 'CLASSIC' | 'EXPANDED': return (0,int((self.player_image_crop_size(special_edition)[1] - 2100) / 2))

    @property
    def breakout_frame_bounds(self) -> 'BreakoutFrameBounds':
        """Where the Breakout parallel's frame sits, fit around the set's chart, name, and player placement."""
        match self.value:
            case '2000' | '2001': return BreakoutFrameBounds(left=0.06, right=0.94, bottom=0.86, min_top=0.12, max_top=0.30)
            case '2002': return BreakoutFrameBounds(left=0.05, right=0.80, bottom=0.66, min_top=0.10, max_top=0.28)
            case '2003': return BreakoutFrameBounds(left=0.05, right=0.84, bottom=0.80, min_top=0.10, max_top=0.28)
            case '2004' | '2005': return BreakoutFrameBounds(left=0.05, right=0.95, bottom=0.73, min_top=0.06, max_top=0.22)
            case 'CLASSIC' | 'EXPANDED': return BreakoutFrameBounds(left=0.06, right=0.94, bottom=0.70, min_top=0.08, max_top=0.25)

    @property
    def booster_content_width(self) -> float:
        """Fraction of the card's width, from the left, the Booster parallel's lines are centered in. 02/03 templates take up the right side."""
        match self.value:
            case '2002': return 0.82
            case '2003': return 0.86
            case _: return 1.0

    def player_image_components_list(self, is_special:bool=False) -> list[PlayerImageComponent]:
        if is_special:
            match self.value:
                case '2000': return [PlayerImageComponent.NAME_CONTAINER_2000, PlayerImageComponent.GLOW]
                case '2001': return [PlayerImageComponent.GLOW]
                case '2002' | '2003' | '2004' | '2005': return [PlayerImageComponent.BACKGROUND, PlayerImageComponent.GLOW]
                case 'CLASSIC' | 'EXPANDED': return [PlayerImageComponent.BACKGROUND, PlayerImageComponent.SHADOW]
        else:
            match self.value:
                case '2000': return [PlayerImageComponent.NAME_CONTAINER_2000, PlayerImageComponent.GLOW]
                case '2001': return [PlayerImageComponent.GLOW]
                case '2002' | '2003' | '2004' | '2005': return [PlayerImageComponent.BACKGROUND]
                case 'CLASSIC' | 'EXPANDED': return [PlayerImageComponent.BACKGROUND, PlayerImageComponent.SHADOW]

    def player_image_component_crop_adjustment(self, component: PlayerImageComponent, special_edition: SpecialEdition) -> tuple[int,int]:
        """Return crop adjustment for player image component and special edition.
        
        Args:
            component: PlayerImageComponent
            special_edition: SpecialEdition

        Returns:
            tuple[int,int]: (x,y) crop adjustment coordinates
        """

        # COMPONENTS
        match component:
            case PlayerImageComponent.GOLD_FRAME:
                match self.value:
                    case '2000': return (-20, 0)
        
        return None

    def player_image_component_paste_offset(self, component: PlayerImageComponent, special_edition: SpecialEdition) -> tuple[int, int] | None:
        """Return (x, y) offset to apply to the paste location of a player image component for a given special edition.

        Args:
            component: PlayerImageComponent
            special_edition: SpecialEdition

        Returns:
            tuple[int, int] offset, or None for no adjustment
        """
        match special_edition:
            case SpecialEdition.ASG_2026:
                # IGNORE THE WHITE DOTS BG
                if 'CUSTOM_FOREGROUND' in component.name:
                    match self:
                        case Set._2004 | Set._2005: return (0, 105)
                        case Set.CLASSIC | Set.EXPANDED: return (0, 65)
                        case _: return None

        return None

    def player_image_component_size_adjustment(self, component: PlayerImageComponent) -> float:
        match component:
            case PlayerImageComponent.GOLD_FRAME:
                match self.value:
                    case '2001': return 1.025
                    case '2002': return 1.01
                    case 'EXPANDED' | 'CLASSIC': return 1.025
        
        return None
        
    def player_image_component_sort_index_adjustment(self, component: PlayerImageComponent, special_edition: SpecialEdition) -> int:
        """Returns customized sort order for certain image components for this special edition image.
        
        Args:
            component: PlayerImageComponent
            special_edition: SpecialEdition

        Returns:
            int: sort index adjustment
        """
        
        match special_edition:
            case SpecialEdition.ASG_2024:
                match self:
                    case _:
                        if 'CUSTOM_FOREGROUND' in component.name:
                            return PlayerImageComponent.CUSTOM_BACKGROUND.layering_index
            case SpecialEdition.ASG_2026:
                match self:
                    case self._2000 | self._2001 | self._2002 | self._2003:
                        if 'CUSTOM_FOREGROUND' in component.name:
                            return PlayerImageComponent.CUSTOM_BACKGROUND.layering_index
        
        return None

    @property
    def player_image_glow_radius(self) -> int:
        match self.value:
            case '2000': return 12
            case '2001': return 8
            case _: return 8
    
    @property
    def player_image_shadow_radius(self) -> int:
        return 15

    # ---------------------------------------
    # STAT HIGHLIGHTS
    # ---------------------------------------

    def stat_highlight_container_size(self, is_year_and_stats_period_boxes:bool=False, is_expansion:bool=False, is_set_number:bool=False, is_period_box:bool=False, is_multi_year:bool=False, is_full_career:bool=False) -> str:
        """ Return size class for stat highlight container (ex: LARGE, MEDIUM, SMALL) """
        match self.value:
            case '2000' | '2001':
                if is_year_and_stats_period_boxes and is_expansion:
                    return 'SMALL'
                elif (is_period_box and is_expansion) or is_year_and_stats_period_boxes:
                    return 'MEDIUM'
                else:
                    return 'LARGE'
            case 'CLASSIC' | 'EXPANDED':
                # NOTE: PERIOD BOX IS COUNTED TWICE
                num_extra_spaces = len([b for b in [is_set_number, is_expansion, is_period_box, is_period_box, is_multi_year or is_full_career] if b])
                match num_extra_spaces:
                    case 4: return 'SMALL'
                    case 3: return 'SMALL+'
                    case 2: return 'MEDIUM'
                    case 0 | 1: return 'LARGE'
                    case _: return 'SMALL'
            case _: return 'LARGE'

    @property
    def stat_highlight_text_size(self) -> int:
        match self:
            case Set._2002: return 120
            case Set._2003: return 130
            case Set._2004 | Set._2005: return 140
            case _: return 140

    # ---------------------------------------
    # TEMPLATE IMAGE
    # ---------------------------------------

    def template_component_paste_coordinates(self, component:TemplateImageComponent, player_type:PlayerType=None, is_multi_year:bool=False, is_full_career:bool=False, expansion:Expansion = Expansion.BS, is_regular_season:bool = True, special_edition:SpecialEdition = SpecialEdition.NONE, disable_display_text_on_card:bool=False) -> tuple[int,int]:
        match component:
            case TemplateImageComponent.TEAM_LOGO:
                match self.value:
                    case '2000': return (1200,1086)
                    case '2001': return (78,1584)
                    case '2002': return (80,1380)
                    case '2003': return (1179,1074)
                    case '2004' | '2005': return (1190,1480)
                    case 'CLASSIC' | 'EXPANDED': return (1160,1345)
            case TemplateImageComponent.COOPERSTOWN:
                match self.value:
                    case '2004' | '2005': return (981,1335)
            case TemplateImageComponent.PLAYER_NAME:
                if special_edition.hide_2000_player_name and self in [Set._2000, Set._2001]:
                    match special_edition:
                        case SpecialEdition.ASG_2024: return (360, 1565)
                        case SpecialEdition.ASG_2025: return (360, 1600)
                        case SpecialEdition.ASG_2026: return (360, 1575)
                        case SpecialEdition.WBC: return (80, 1600)
                match self.value:
                    case '2000': return (137,0)
                    case '2001': return (105,0)
                    case '2002': return (1255,0)
                    case '2003': return (1310,0)
                    case '2004' | '2005': return (276,1587)
                    case 'CLASSIC' | 'EXPANDED': return (290,1568)
            case TemplateImageComponent.CHART:
                match self.value:
                    case '2000' | '2001': return (981,1335) if player_type.is_pitcher else (981,1317)
                    case '2002': return (948,1593)
                    case '2003': return (981,1518)
                    case '2004' | '2005': return (0,1779)
                    case 'CLASSIC' | 'EXPANDED': return (40,1903)
            case TemplateImageComponent.METADATA:
                match self.value:
                    case '2000' | '2001': return (0,0)
                    case '2002': return (810,1605)
                    case '2003': return (825,1530)
                    case '2004' | '2005': return (282,1710)
                    case 'CLASSIC' | 'EXPANDED': return (320,1680)
            case TemplateImageComponent.SET:
                match self.value:
                    case '2000' | '2001': return (129,2016)
                    case '2002': return (60,1860)
                    case '2003': return (93,1785)
                    case '2004' | '2005': return (1344,1911)
                    case 'CLASSIC' | 'EXPANDED': return (1070,1995)
            case TemplateImageComponent.YEAR_CONTAINER:
                match self.value:
                    case '2000' | '2001': return (1250,1865)
                    case '2002': return (60,2038)
                    case '2003': return (482,1770)
                    case '2004' | '2005': return (1100,1450)
            case TemplateImageComponent.NUMBER:
                match self.value:
                    case '2002': return (120,1785)
                    case '2003': return (116,1785)
                    case '2004' | '2005': return (1191,1911)
                    case 'CLASSIC' | 'EXPANDED':
                        xadjust, yadjust = (-12, 0) if expansion == Expansion.TD else (0,0)
                        return ( (465 if expansion.has_image else 355) + xadjust, 2000 + yadjust )
            case TemplateImageComponent.SUPER_SEASON:
                match self.value:
                    case '2000': return (1200,900)
                    case '2001': return (78,1584)
                    case '2002': return (45,1113)
                    case '2003': return (1041,786)
                    case '2004': return (1071,1164)
                    case '2005': return (1071,1164)
                    case 'CLASSIC' | 'EXPANDED': return (1071,1150)
            case TemplateImageComponent.ROOKIE_SEASON:
                match self.value:
                    case '2000': return (1200,1086)
                    case '2001': return (1108,1040)
                    case '2002': return (80,1360)
                    case '2003': return (1085,1025)
                    case '2004' | '2005': return (1100,1400)
                    case 'CLASSIC' | 'EXPANDED': return (1075,1340)
            case TemplateImageComponent.ROOKIE_SEASON_YEAR_TEXT:
                return (40, 145)
            case TemplateImageComponent.POSTSEASON:
                match self.value:
                    case '2000': return (1200,1045)
                    case '2001': return (1108,1015)
                    case '2002': return (80,1275)
                    case '2003': return (1085,1010)
                    case '2004' | '2005': return (1100,1370)
                    case 'CLASSIC' | 'EXPANDED': return (1075,1305)
            case TemplateImageComponent.POSTSEASON_YEAR_TEXT_BOX:
                return (288, 745)
            case TemplateImageComponent.POSTSEASON_YEAR_TEXT:
                return (288, 755)
            case TemplateImageComponent.WBC:
                match self.value:
                    case '2000': return (1185,1030)
                    case '2001': return (1080,1000)
                    case '2002': return (550,1520)
                    case '2003': return (10,1275)
                    case '2004' | '2005': return (10,1275)
                    case 'CLASSIC' | 'EXPANDED': return (10,1265)
            case TemplateImageComponent.EXPANSION:
                match self.value:
                    case '2000' | '2001': return (1287,1855)
                    case '2002': 
                        xadjust, yadjust = (20, -17) if expansion == Expansion.TD else (0,0)
                        return (652 + xadjust, 1770 + yadjust) 
                    case '2003': return (275,1780)
                    case '2004' | '2005': return (1060,1910)
                    case 'CLASSIC' | 'EXPANDED': 
                        xadjust, yadjust = (0, -12) if expansion == Expansion.TD else (0,0)
                        return (350 + xadjust, 1990 + yadjust)
            case TemplateImageComponent.COMMAND:
                match self.value:
                    case 'CLASSIC' | 'EXPANDED': return (75,1565)
                    case _: return (0,0)
            case TemplateImageComponent.STYLE:
                match self.value:
                    case 'CLASSIC' | 'EXPANDED': return (72,1980)
            case TemplateImageComponent.STYLE_LOGO_BG:
                match self.value:
                    case 'CLASSIC' | 'EXPANDED': return (180,4)
            case TemplateImageComponent.STYLE_LOGO:
                match self.value:
                    case 'CLASSIC': return (203,13)
                    case 'EXPANDED': return (210,14)
            case TemplateImageComponent.STYLE_TEXT:
                match self.value:
                    case 'CLASSIC': return (35,20)
                    case 'EXPANDED': return (15,20)
            case TemplateImageComponent.BOT_LOGO:
                match self.value:
                    case '2000' | '2001': return (1270,1945)
                    case '2002': return (86,1900)
                    case '2003': return (672,1740)
                    case '2004' | '2005': return (1285,1965)
                    case 'CLASSIC' | 'EXPANDED': return (1337,1975)
            case TemplateImageComponent.SPLIT:
                match self.value:
                    case '2000': return (330, 1860)
                    case '2001': return (330, 1860)
                    case '2002': return (290, 1850)
                    case '2003': return (236, 1779)
                    case '2004' | '2005': return (80, 1912)
                    case 'CLASSIC' | 'EXPANDED': 
                        if is_full_career: return (865,1990)
                        if is_multi_year: return (800,1990)
                        return (925,1990)
            case TemplateImageComponent.STAT_HIGHLIGHTS:
                does_not_have_display_text_on_card = is_regular_season or disable_display_text_on_card
                match self.value:
                    case '2000' | '2001': return (330 if does_not_have_display_text_on_card else 612, 1862)
                    case '2002': return (290 if does_not_have_display_text_on_card else 546, 1850)
                    case '2003': return (78, 1823)
                    case '2004' | '2005': return (55, 1900) if does_not_have_display_text_on_card else (360, 1900)
                    case 'CLASSIC' | 'EXPANDED': return (349, 1990)

    def template_component_size(self, component:TemplateImageComponent) -> tuple[int,int]:
        match component:
            case TemplateImageComponent.TEAM_LOGO: 
                match self.value:
                    case '2000': return (225,225)
                    case '2001': return (255,255)
                    case '2002': return (450,450)
                    case '2003': return (270,270)
                    case '2004' | '2005': return (200,200)
                    case 'CLASSIC' | 'EXPANDED': return (275,275)
            case TemplateImageComponent.PLAYER_NAME: 
                match self.value:
                    case '2000': return (2100,135)
                    case '2001': return (1545,300)
                    case '2002': return (1395,158)
                    case '2003': return (1065,188)
                    case '2004' | '2005': return (890, 105)
                    case 'CLASSIC' | 'EXPANDED': return (1150, 77)
            case TemplateImageComponent.SUPER_SEASON: 
                match self.value:
                    case '2000' | '2001': return (312,480)
                    case '2002': return (468,720)
                    case '2003': return (390,600)
                    case '2004' | '2005': return (339,522)
                    case 'CLASSIC' | 'EXPANDED': return (400,480)
            case TemplateImageComponent.ROOKIE_SEASON: 
                match self.value:
                    case '2000': return (273,273)
                    case '2001': return (300,300)
                    case '2002': return (575,575)
                    case '2003': return (375,375)
                    case '2004' | '2005': return (339,339)
                    case 'CLASSIC' | 'EXPANDED': return (380,380)
            case TemplateImageComponent.POSTSEASON: 
                match self.value:
                    case '2000': return (273,273)
                    case '2001': return (300,300)
                    case '2002': return (575,575)
                    case '2003': return (375,375)
                    case '2004' | '2005': return (339,339)
                    case 'CLASSIC' | 'EXPANDED': return (380,380)
            case TemplateImageComponent.WBC: 
                match self.value:
                    case '2000': return (273,273)
                    case '2001': return (300,300)
                    case '2002': return (225,225)
                    case '2003': return (250,250)
                    case '2004' | '2005': return (250,250)
                    case 'CLASSIC' | 'EXPANDED': return (225,225)
            case TemplateImageComponent.POSTSEASON_YEAR_TEXT_BOX: 
                return (415, 140)
            case TemplateImageComponent.BOT_LOGO: 
                match self.value:
                    case '2000' | '2001': return (150,150)
                    case '2002': return (115,115)
                    case '2003': return (150,150)
                    case '2004' | '2005': return (130,130)
                    case 'CLASSIC' | 'EXPANDED': return (100,100)

    def template_component_font_size(self, component: TemplateImageComponent) -> int:
        match component:
            case TemplateImageComponent.CHART:
                match self.value:
                    case '2000' | '2001': return 148
                    case '2002': return 117
                    case '2003': return 145
                    case '2004' | '2005': return 144
                    case 'CLASSIC' | 'EXPANDED': return 158

    def chart_highlight_span(self) -> tuple[int, int]:
        """Where a chart result's highlight runs across the template, in unbordered card pixels,
        measured off each template: (left x, right x) of a vertical chart's rows, label through
        range (the labels sit right of the ranges), or (top y, bottom y) of a horizontal chart's columns,
        label and range. Same for hitters and pitchers. See `chart_cell_boxes`."""
        match self.value:
            case '2000' | '2001': return (1085, 1410)
            case '2002': return (1078, 1420)
            case '2003': return (1098, 1460)
            case '2004' | '2005': return (1752, 1890)
            case 'CLASSIC' | 'EXPANDED': return (1786, 1948)

    def template_component_font_spacing(self, component: TemplateImageComponent) -> int:
        match component:
            case TemplateImageComponent.CHART:
                match self.value:
                    case '2000' | '2001': return 31
                    case '2002': return 25
                    case '2003': return 26
                    case '2004' | '2005' | 'CLASSIC' | 'EXPANDED': return 75

    def template_component_font_color(self, component: TemplateImageComponent, is_dark_mode:bool=False) -> str:

        # REUSED COLORS
        black = "#000000"
        white = "#FFFFFF"
        off_white = "#D8D8D8"
        dark_gray = "#767676"
        mid_gray = "#888686"
        mid_light_gray = "#929191"
        light_gray = "#B5B4B5"

        match component:
            case TemplateImageComponent.STYLE_TEXT:
                match self:
                    case Set.CLASSIC | Set.EXPANDED: return light_gray if is_dark_mode else dark_gray
                    case _: return white
            case TemplateImageComponent.SET: # YEAR
                match self:
                    case Set.CLASSIC | Set.EXPANDED: return mid_light_gray if is_dark_mode else mid_gray
                    case _: return white
            case TemplateImageComponent.NUMBER:
                match self:
                    case Set._2003: return black
                    case Set.CLASSIC | Set.EXPANDED: return mid_light_gray if is_dark_mode else mid_gray
                    case _: return white
            case TemplateImageComponent.SPLIT | TemplateImageComponent.STAT_HIGHLIGHTS:
                match self:
                    case Set._2003: return black
                    case Set._2004 | Set._2005: return off_white
                    case Set.CLASSIC | Set.EXPANDED: return mid_light_gray if is_dark_mode else dark_gray
                    case _: return white

    def template_component_color(self, component: TemplateImageComponent, parallel: ImageParallel) -> str:
        """Return color string for a template image component """

        match component:
            case TemplateImageComponent.PLAYER_NAME:
                match self.value:
                    case '2000' | '2001': return "#D2D2D2"
                    case '2002': return "#b5b4b5"
                    case _: return "#FFFFFF"
            case TemplateImageComponent.YEAR_CONTAINER:
                # MATCHES EACH SET'S OWN SET/NUMBER BOX
                match self.value:
                    case '2000' | '2001': return "#01010180" # THE 2001 SET NUMBER CHIP: BLACK AT 50% OPACITY
                    case '2003': return "#E2E2E2" # LIGHT HALF OF THE 2003 SET BOX (SITS OVER THE PHOTO)
                    case _: return "#000000"

        return None

    @property
    def year_container_corner_radius(self) -> int:
        """Corner radius of the optional year box. 00/01 match the 2001 set number chip; the other sets use square boxes."""
        return 20 if self.is_00_01 else 0

    # ---------------------------------------
    # BASELINE PLAYERS
    # ---------------------------------------

    def opponent_chart(self, player_sub_type:PlayerSubType, era:Era, year_list: list[int], adjust_for_simulation_accuracy:bool = True, year:int | None = None) -> Chart:
        chart = self.wotc_baseline_chart(
            player_type=player_sub_type.parent_type.opponent_type, 
            my_type=player_sub_type, 
            adjust_for_simulation_accuracy=adjust_for_simulation_accuracy
        )
        chart.year = year # USED FOR 2026+ ERA ADJUSTMENTS
        chart.adjust_for_era(era.value, year_list=year_list)
        return chart

    def wotc_baseline_chart(self, player_type: PlayerType, my_type: PlayerSubType, adjust_for_simulation_accuracy:bool = True) -> Chart:
        is_rp = my_type == PlayerSubType.RELIEF_PITCHER
        match player_type:
            case PlayerType.PITCHER:
                match self:
                    case Set._2000:
                        return Chart(
                            is_baseline = True,
                            is_pitcher=player_type.is_pitcher,
                            set=self.value,
                            era=Era.STEROID,
                            is_expanded=self.has_expanded_chart,
                            command=2.75,
                            values={
                                'PU': 1.00,
                                'SO': 4.27,
                                'GB': 6.00,
                                'FB': 4.73,
                                'BB': 1.35,
                                '1B': 1.88,
                                '2B': 0.68,
                                '3B': 0.00,
                                'HR': 0.09,
                            }
                        )
                    case Set._2001 | Set.CLASSIC:
                        return Chart(
                            is_baseline = True,
                            is_pitcher=player_type.is_pitcher,
                            set=self.value,
                            era=Era.STEROID,
                            is_expanded=self.has_expanded_chart,
                            command=3.00,
                            values={
                                'PU': 1.00,
                                'SO': 3.75,
                                'GB': 5.74,
                                'FB': 5.51,
                                'BB': 1.30,
                                '1B': 1.83,
                                '2B': 0.69,
                                '3B': 0.01,
                                'HR': 0.17,
                            }
                        )
                    case Set._2002:
                        return Chart(
                            is_baseline = True,
                            is_pitcher=player_type.is_pitcher,
                            set=self.value,
                            era=Era.STEROID,
                            is_expanded=self.has_expanded_chart,
                            command=3.25,
                            values={
                                'PU': 1.30,
                                'SO': 4.10,
                                'GB': 5.70,
                                'FB': 5.75,
                                'BB': 1.08,
                                '1B': 1.24,
                                '2B': 0.58,
                                '3B': 0.01,
                                'HR': 0.24,
                            }
                        )
                    case Set._2003:
                        return Chart(
                            is_baseline = True,
                            is_pitcher=player_type.is_pitcher,
                            set=self.value,
                            era=Era.STEROID,
                            is_expanded=self.has_expanded_chart,
                            command=3.67,
                            values={
                                'PU': 0.66,
                                'SO': 4.05,
                                'GB': 6.45,
                                'FB': 5.40,
                                'BB': 1.30,
                                '1B': 1.48,
                                '2B': 0.54,
                                '3B': 0.05,
                                'HR': 0.07,
                            }
                        )
                    case Set._2004 | Set._2005 | Set.EXPANDED:
                        return Chart(
                            is_baseline = True,
                            is_pitcher=player_type.is_pitcher,
                            set=self.value,
                            era=Era.STEROID,
                            is_expanded=self.has_expanded_chart,
                            command=3.80 + (0.00 if self == Set._2004 else -0.03),
                            values={
                                'PU': 0.65,
                                'SO': 4.00,
                                'GB': 6.45,
                                'FB': 5.45,
                                'BB': 1.25,
                                '1B': 1.53,
                                '2B': 0.53,
                                '3B': 0.04,
                                'HR': 0.10,
                            }
                        )
            case PlayerType.HITTER:
                match self:
                    case Set._2000:
                        return Chart(
                            is_baseline = True,
                            is_pitcher=player_type.is_pitcher,
                            set=self.value,
                            era=Era.STEROID,
                            is_expanded=self.has_expanded_chart,
                            command=7.40 + (0.2 if is_rp else 0),
                            values={
                                'PU': 0.00,
                                'SO': 0.75,
                                'GB': 1.52,
                                'FB': 1.05,
                                'BB': 4.92,
                                '1B': 8.01,
                                '2B': 1.60 + (-0.25 if is_rp else 0),
                                '3B': 0.30,
                                'HR': 1.85 + (0.25 if is_rp else 0),
                            }
                        )
                    case Set._2001 | Set.CLASSIC:
                        return Chart(
                            is_baseline = True,
                            is_pitcher=player_type.is_pitcher,
                            set=self.value,
                            era=Era.STEROID,
                            is_expanded=self.has_expanded_chart,
                            command=7.10 + (0.42 if is_rp else 0),
                            values={
                                'PU': 0.00,
                                'SO': 0.85,
                                'GB': 1.12 + (0.10 if is_rp else 0),
                                'FB': 1.15,
                                'BB': 5.10 + (0.65 if is_rp else 0),
                                '1B': 7.83 + (-0.90 if is_rp else 0),
                                '2B': 1.60 + (-0.15 if is_rp else 0),
                                '3B': 0.25,
                                'HR': 2.10 + (0.30 if is_rp else 0),
                            }
                        )
                    case Set._2002:
                        return Chart(
                            is_baseline = True,
                            is_pitcher=player_type.is_pitcher,
                            set=self.value,
                            era=Era.STEROID,
                            is_expanded=self.has_expanded_chart,
                            command=9.00 + (0.35 if is_rp else 0),
                            values={                                
                                'PU': 0.00,
                                'SO': 2.05 - (0.15 if is_rp else 0),
                                'GB': 3.25 - (0.10 if is_rp else 0),
                                'FB': 1.00,
                                'BB': 3.80 - (0.00 if is_rp else 0),
                                '1B': 6.80 - (0.00 if is_rp else 0),
                                '2B': 1.65 + (0.20 if is_rp else 0),
                                '3B': 0.15,
                                'HR': 1.30 + (0.05 if is_rp else 0),
                            }
                        )
                    case Set._2003:
                        return Chart(
                            is_baseline = True,
                            is_pitcher=player_type.is_pitcher,
                            set=self.value,
                            era=Era.STEROID,
                            is_expanded=self.has_expanded_chart,
                            command=8.35 + (0.90 if adjust_for_simulation_accuracy else 0),
                            values={
                                'PU': 0.00,
                                'SO': 2.25,
                                'GB': 1.46 + (-0.70 if is_rp else 0),
                                'FB': 4.00 + (0.70 if is_rp else 0),
                                'BB': 3.69 + (-0.80 if is_rp else 0),
                                '1B': 6.00 + (1.30 if is_rp else 0),
                                '2B': 1.00 + (-0.50 if is_rp else 0),
                                '3B': 0.30,
                                'HR': 1.30,
                            }
                        )
                    case Set._2004 | Set._2005 | Set.EXPANDED:
                        is_04 = self == Set._2004
                        return Chart(
                            is_baseline = True,
                            is_pitcher=player_type.is_pitcher,
                            set=self.value,
                            era=Era.STEROID,
                            is_expanded=self.has_expanded_chart,
                            command=8.20 + (0.70 if adjust_for_simulation_accuracy else 0),
                            values={                                
                                'PU': 0.00,
                                'SO': 2.30 + (-0.20 if is_04 else 0),
                                'GB': 0.70 + (0.10 if is_04 else 0),
                                'FB': 4.00 + (0.10 if is_04 else 0),
                                'BB': 4.20 + (-0.05 if is_04 else 0),
                                '1B': 7.00 + (0.05 if is_04 else 0),
                                '2B': 0.15,
                                '3B': 0.15,
                                'HR': 1.50,
                            }
                        )
