# EXTERNAL
import numpy as np
import math
import random
import requests
import operator
import os
import re
import json
import statistics
import pandas as pd
import ast
import unidecode
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from io import BytesIO
from datetime import datetime
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance, ImageChops, ImageOps
from prettytable import PrettyTable
from pprint import pprint
from pydantic import BaseModel, ValidationInfo, field_validator, model_validator
from typing import Any, ClassVar, Optional, Union

# INTERNAL
from ..shared.team import Team
from ..shared.color import TEAM_TEMPLATE_COLORS_04_05, TEMPLATE_COLOR_FALLBACKS_04_05, color_name
from ..shared.icon import Icon
from ..shared.player_position import PositionSlot, PositionSlotParent
from ..shared.nationality import Nationality, WBCTeam
from ..shared.speed import Speed, SpeedLetter
from ..shared.hand import Hand
from ..shared.google_drive import GoogleDriveClient, UserDriveClient

from .utils import showdown_constants as sc, colors
from .utils.shared_functions import convert_to_date, convert_number_to_ordinal, convert_year_string_to_list, total_ip_for_calculations, traditional_round

from .stats.accolade import Accolade
from .stats.special_accolade import SpecialAccolades
from .stats.metrics import DefenseMetric
from .stats.stats_period import PostseasonRound, StatsPeriod, StatsPeriodLeague, StatsPeriodType, TeamSelection
from .stats.real_vs_projected_stat import RealVsProjectedStat
from .stats.datasource import Datasource

from .sets import Set, Era, SpeedMetric, PlayerType, PlayerSubType, Position, PlayerImageComponent, TemplateImageComponent, ValueRange, Chart, ImageParallel
from .chart import ChartCategory, Stat, ChartAccuracyBreakdown
from .images import AutoImageFile, ImageLibrary, ImageMatchScore, PlayerImageLayer, ImageSource, ImageSourceType, SpecialEdition, Edition, Expansion, ShowdownImage, StatHighlightsType, StatHighlightsCategory
from .points import Points, PointsMetric, PointsBreakdown
from .variable_speed import VariableSpeedVariant
from .command_out_selections import CommandOutSelection, CommandOutSelections
from .fictional import FictionalCardInfo

from .trends.trends import TrendDatapoint

from ..supabase import upload_to_supabase

from ..data.stat_reduction import nerf_stats_by_run_value
from ..data.stat_normalizer import StatNormalizer

from ..version import __version__


class ShowdownPlayerCard(BaseModel):

    # REQUIRED
    year: str
    set: Set
    stats: dict
    stats_period: StatsPeriod
    era: Era
    name: str
    
    # REALTIME
    realtime_game_logs: Optional[list[dict]] = None

    # DERIVED
    bref_id: str = ''
    bref_url: str = ''
    mlb_id: Optional[int] = None
    league: str | None = 'MLB'
    team: Team | None = Team.MLB
    nationality: Nationality | None = Nationality.NONE
    player_type: PlayerType | None = None
    player_sub_type: Optional[PlayerSubType] = None
    nicknames: list[str] = []
    fictional: Optional[FictionalCardInfo] = None # ONLY SET FOR MADE-UP PLAYERS (EX: PABLO SANCHEZ). SUPPLIES THE CLUB'S COLORS AND LOGO

    # OVERRIDES
    player_type_override: Optional[PlayerType] = None
    team_override: Optional[Team] = None
    wbc_team: Optional[WBCTeam] = None
    wbc_year: Optional[int] = None

    # OPTIONALS
    version: str = __version__
    is_stats_estimate: bool = False
    chart_version:int = 1
    ignore_cache: bool = False
    disable_cache_cleaning: bool = False
    date_override: Optional[str] = None
    command_out_override: Optional[tuple[int,int]] = None
    commands_excluded: Optional[list[int]] = []
    is_variable_speed_00_01: bool = False
    is_wotc: bool = False
    nerf_by_run_value: Optional[float] = None
    stat_normalizer: Optional[StatNormalizer] = None # REGRESSES A SMALL REAL SAMPLE TOWARD A BASELINE
    tags: Optional[list[str]] = None # USER LABELS FOR TRACKING (EX: 'FOIL' FOR CARDS THAT WILL BE PRINTED AS FOILS)
    
    # ENVIRONMENT
    build_on_init: bool = True
    is_running_on_website: bool = False
    load_time: float = 0.0
    warnings: list[str] = []

    # RANKS
    rank: dict = {}
    pct_rank: dict = {}

    # PROCESSED BY CLASS
    image: ShowdownImage = ShowdownImage()
    _has_breakout_frame: bool = False # SET WHILE RENDERING THE BREAKOUT PARALLEL
    _is_rendering_two_way: bool = False # SET WHILE RENDERING A TWO-WAY CARD, PREFERS (TWOWAY) TAGGED AUTO IMAGES
    _includes_cutout: bool = False # SET WHILE RENDERING A TWO-WAY 04/05 CARD, LOADS THE PLAIN CUTOUT ALONGSIDE THE BACKGROUND
    _photo_framing_set: Optional[Set] = None # SET WHILE RENDERING SOME TWO-WAY LAYOUTS, CROPS THE PLAYER PHOTO LIKE THIS SET'S CARDS
    _shows_photo_background: bool = True # FALSE WHILE RENDERING A TWO-WAY 00/01 CARD, WHICH DROPS THE PHOTO'S BACKGROUND FOR THE TEAM BACKGROUND
    _player_photo_files: tuple[str, ...] = () # LIBRARY FILES THE LAST PLAYER IMAGE LOAD MATCHED (TWO-WAY LAYOUTS DRAW A PHOTO SHARED BY BOTH SIDES ONCE)
    _player_photo_names: tuple[str, ...] = () # THOSE FILES' NAMES (A DRIVE FILE IS MATCHED BY ID, WHICH SAYS NOTHING ABOUT A "(PITCHER)" TAG)
    _library_file_names: dict[str, str] = {} # FILE ID -> FILE NAME FOR EVERY LIBRARY FILE THE LAST PLAYER IMAGE LOAD CONSIDERED
    chart: Chart = None
    positions_list: list[Position] = []
    positions_and_defense: dict[Position, int] = {}
    positions_and_defense_for_visuals: dict[str, int] = {}
    positions_and_defense_string: str = ''
    positions_and_real_life_ratings: dict[Position, dict[DefenseMetric, Union[float, int]]] = {}
    positions_and_games_played: dict[Position, int] = {}
    command_out_accuracies: dict[str, float] = {}
    command_out_selection: Optional[CommandOutSelection] = None # CURATED COMBO APPLIED TO THIS CARD (SEE `data/command_out_selections.yaml`)
    command_out_selection_fingerprint: Optional[str] = None # FINGERPRINT OF THE SELECTION WHEN THE CARD WAS BUILT, USED TO DETECT STALE CARDS
    selected_command_outs: Optional[str] = None # COMMAND/OUTS OF THE CHART ON THE CARD (EX: '13-8')
    ip: int = None
    hand: Hand = None
    speed: Speed = None
    accolades: list[str] = None
    icons: list[Icon] = None
    projected: dict = {}
    points_breakdown: Points = Points()
    points: int = 0
    # TWO-WAY CARD (BOTH ROLES ON ONE IMAGE). THIS CARD IS THE HITTING SIDE AND `two_way` HOLDS THE PITCHING SIDE.
    two_way: Optional['ShowdownPlayerCard'] = None
    total_points: Optional[int] = None # HITTING + PITCHING POINTS, ONLY SET ON TWO-WAY CARDS
    variable_speed_variant: Optional[VariableSpeedVariant] = None # SPEED/POINTS IF VARIABLE SPEED WERE ON (STANDARD SPEED 2000/2001 HITTERS ONLY)

    # FRONTEND
    real_vs_projected_stats: list[RealVsProjectedStat] = []
    command_out_accuracy_breakdowns: dict[str, dict[Stat, ChartAccuracyBreakdown]] = {}
    notes: Optional[str] = None

    # TRENDS
    points_change: Optional[dict[str, int]] = None

    # STATS FOR WOTC CONVERTED CARDS
    points_estimated_breakdown: Optional[Points] = None
    points_estimated: Optional[int] = None
    points_diff_estimated_vs_actual: Optional[int] = None
    is_errata: Optional[bool] = None

    # SHOWING OUTPUT
    show_image: bool = False
    print_to_cli: bool = False

    # ONLINE STORAGE
    user_id: Optional[str] = None

# ------------------------------------------------------------------------
# POST INIT
# ------------------------------------------------------------------------

    def model_post_init(self, __context):
        """Post init to build the card if not already populated."""
        # IF CARD IS NOT ALREADY POPULATED BY DATA INPUT, BUILD THE CARD
        # TO DISABLE THIS AND BUILD VIA THE `build_card()` FUNCTION, SET `build_on_init` TO FALSE
        if not self.is_populated and self.build_on_init:
            self.build_card(show_image=self.show_image, print_to_cli=self.print_to_cli)

# ------------------------------------------------------------------------
# RUN THE ACTUAL CARD STATS
# ------------------------------------------------------------------------

    def build_card(self, show_image:bool=False, print_to_cli:bool=False) -> None:
        """Build the card's attributes given provided metadata and stats.
        Results in either an image outputted to the file system or a CLI printout.

        Args:
            show_image (bool): Whether to show the card image after building it.
            print_to_cli (bool): Whether to print the card information to the CLI.

        Returns:
            None
        """

        # CLEAN UP AND CALCULATE MISSING/ALTERED STATS
        self.stats = self.clean_stats(stats=self.stats)

        # ADD NICKNAMES
        # ONLY RUN ON WEBSITE FOR OPTIMIZATION PURPOSES
        if self.is_running_on_website:
            self.nicknames = self.extract_player_nicknames_list()

        # CLEAN TEAM OVERRIDE
        if self.team_override is None or self.team_override == Team.MLB:
            self.team_override = None

        # HANDLE GAME LOGS IF APPLICABLE
        game_logs: list[dict] = self.stats.get(self.stats_period.type.stats_dict_key or 'n/a', [])
        if self.realtime_game_logs:

            # CLEAN DATASOURCE INPUT
            datasource_raw = self.stats.get('primary_datasource', 'bref')
            datasource = datasource_raw if type(datasource_raw) == Datasource else Datasource(datasource_raw)
            match datasource:
                case Datasource.BREF:
                    # FILTER BASED ON TRACKING DATES
                    added_game_logs = self.realtime_game_logs
                    # FILTER FILTER REALTIME GAME LOGS TO NOT HAVE DUPLICATES
                    latest_bref_date_str = game_logs[-1].get('date', None) if len(game_logs) > 0 else None
                    latest_bref_date = convert_to_date(game_log_date_str=latest_bref_date_str, year=datetime.now().year) if latest_bref_date_str else None
                    if latest_bref_date:
                        # FILTER OUT THE LATEST GAME LOGS FROM REALTIME LOGS
                        # TO AVOID DUPLICATES
                        added_game_logs = [gl for gl in self.realtime_game_logs if convert_to_date(gl.get('date', '1970-01-01')) > latest_bref_date]
                    game_logs += added_game_logs
        
        # ADD LOGS AS STATS IN PERIOD
        self.stats_period.add_stats_from_game_logs(game_logs=game_logs, is_pitcher=self.is_pitcher, team_override=self.team_override)

        # WHEN EMPTY, CHECK FOR WARNINGS
        if not self.stats_period.stats and self.stats_period.type.uses_game_logs:
            # RAISE A WARNING THAT THE STATS PERIOD TYPE IS NOT COMPATIBLE WITH GAME LOGS
            self.warnings.append(self.stats_period.empty_message)
            self.stats_period.reset()

            # TRY AGAIN
            game_logs: list[dict] = self.stats.get(self.stats_period.type.stats_dict_key or 'n/a', [])
            self.stats_period.add_stats_from_game_logs(game_logs=game_logs, is_pitcher=self.is_pitcher, team_override=self.team_override)

        # CHECK IF PERIOD COVERS THE FULL SEASON BEFORE MERGING WITH FULL SEASON STATS
        is_full_season_period = self.stats_period.covers_full_season(full_season_stats=self.stats) and not self.team_override

        if self.stats_period.stats:
            full_season_stats_used_for_stats_period = {k: v for k, v in self.stats.items() if k in ['IF/FB', 'GO/AO',]}
            # ADD FULL AMOUNT OF NGAMES PLAYED FOR REGULAR SEASON GAMES FOR HITTERS
            # USED FOR DEFENSE CALCS
            if self.stats_period.type.is_regular_season_games_stat_needed and self.player_type == PlayerType.HITTER:
                full_season_stats_used_for_stats_period['G_RS'] = self.stats.get('G', 0)

            # FILL IN MISSING STATS FROM FULL SEASON
            if self.stats_period.type != StatsPeriodType.POSTSEASON:
                self.stats_period.stats.update(full_season_stats_used_for_stats_period)

            self.stats_period.stats = self.clean_stats(stats=self.stats_period.stats)

            # USE OVERWRITTEN FULL SEASON STATS AS PARTIALS
            full_stats_copy = self.stats.copy()
            full_stats_copy.update(self.stats_period.stats)
            self.stats_period.stats = full_stats_copy
            stats_period_team = self.stats_period.stats.get('team_ID', None)
            if stats_period_team:
                self.team = Team(stats_period_team)
        
        # IF STATS ARE NERFED
        if self.nerf_by_run_value:
            self.stats_period.stats = nerf_stats_by_run_value(
                stats=self.stats,
                runs_below_avg=self.nerf_by_run_value,
                is_pitcher=self.is_pitcher,
            )
            self.is_stats_estimate = True
            self.warnings.append(f"Stats have been nerfed by a run value of {self.nerf_by_run_value}. The purpose is to normalize stats for players coming from different leagues (e.g. KBO, NPB, MINORS) to create a more accurate card against MLB pitching/hitting.")

        # IF STATS SHOULD BE REGRESSED TOWARD A BASELINE FOR A SMALL REAL SAMPLE
        if self.stat_normalizer:
            try:
                self.stats_period.stats, normalizer_warnings = self.stat_normalizer.normalize(
                    stats=self.stats_for_card,
                    year=max(convert_year_string_to_list(self.year)),
                    is_pitcher=self.is_pitcher,
                    real_ip=total_ip_for_calculations(float(self.stats_for_card.get('IP') or 0)) if self.is_pitcher else None,
                )
                self.is_stats_estimate = True
                self.warnings.extend(normalizer_warnings)
            except (KeyError, ValueError):
                self.warnings.append(f"Could not find a {self.stat_normalizer.type.label} baseline for this season. Stats were not normalized.")

        # UPDATE IMAGE COLORS
        self.image.color_primary = self._team_color_rgb_str()
        self.image.color_secondary = self._team_color_rgb_str(is_secondary_color=True)

        # POSITIONS_AND_DEFENSE, HAND, IP, SPEED, SPEED_LETTER
        self.positions_and_defense, self.positions_and_real_life_ratings, self.positions_and_games_played = self._positions_and_defense(stats_dict=self.stats_for_card)
        self._add_gold_glove_defense_note()
        self.positions_list = list(self.positions_and_defense.keys())
        self.positions_and_defense_for_visuals: dict[str, int] = self.calc_positions_and_defense_for_visuals()
        self.positions_and_defense_string: str = self.positions_and_defense_as_string(is_horizontal=True)
        self.player_sub_type = self.calculate_player_sub_type()
        self.ip: int = self._innings_pitched(innings_pitched=float(self.stats_for_card.get('IP', 0)), games=self.stats_for_card.get('G', 0), games_started=self.stats_for_card.get('GS', 0), ip_per_start=self.stats_for_card.get('IP/GS', None))
        hand_raw = self.stats_for_card.get('hand', None) if self.player_type == PlayerType.HITTER else ( self.stats_for_card.get('hand_throw', None) or self.stats_for_card.get('hand', None) )
        self.hand: Hand = self._handedness(hand_raw=hand_raw)
        self.speed: Speed = self.calculate_speed()
        self.accolades: list[str] = self.parse_accolades()
        self.icons: list[Icon] = self._icons(awards=self.stats_for_card.get('award_summary',''))

        # CONVERT STATS TO PER 400 PA
        # MAKES MATH EASIER (20 SIDED DICE)
        stats_for_400_pa = self.stats_per_n_pa(plate_appearances=400, stats=self.stats_for_card)

        # CURATED COMMAND/OUT SELECTION
        self.command_out_selection = self._curated_command_out_selection(is_full_season_period=is_full_season_period)
        self.command_out_selection_fingerprint = self.command_out_selection.fingerprint if self.command_out_selection else None

        self.chart: Chart = self._most_accurate_chart(stats_per_400_pa=stats_for_400_pa, offset=int(self.chart_version) - 1)
        self.selected_command_outs = self.chart.command_outs_concat
        self.projected: dict = self.projected_statline(stats_per_400_pa=self.chart.projected_stats_per_400_pa, command=self.chart.command, pa=self.stats_for_card.get('PA', 650))

        self.recalculate_points()
        self.variable_speed_variant = self.calculate_variable_speed_variant()

        # STATS DISPLAYED ON FRONTEND
        self.real_vs_projected_stats = self._calculate_real_vs_projected_stats()
        self.image.stat_highlights_list = self._generate_stat_highlights_list(stats=self._stat_highlights_stats)
        self.image.award_summary_list = self._generate_award_summary_list(award_summary=self.stats_for_card.get('award_summary', None))

        if show_image or self.image.output_folder_path or self.image.upload_to_supabase:
            self.generate_card_image(show=show_image)

            if self.image.upload_to_supabase:
                self.upload_image_to_supabase()
        
        if print_to_cli:
            self.print_player()

    def rebuilt(self, **overrides) -> 'ShowdownPlayerCard':
        """A fresh card re-processed through the *current* formulas from this card's own stored
        inputs (stats, stats period, overrides) - no datasource re-fetch. Lets an archived card
        (e.g. a sim's pre-built season pool) reflect a formula change without re-archiving it.

        Identity inputs (`year`, `bref_id`, `image.expansion`, ...) are carried over unchanged so
        the rebuilt card keeps the same `id`. Any field can be overridden via kwargs.

        Args:
          overrides: Card fields to change on the rebuilt card (ex: `stat_normalizer='REPLACEMENT_LEVEL'`).

        Returns:
          New, fully built ShowdownPlayerCard.
        """
        inputs = dict(
            year=self.year, set=self.set, era=self.era, name=self.name,
            stats=self.stats.copy(),
            # STALE PERIOD STATS (NERFED/REGRESSED/GAME-LOG AGGREGATES) ARE RE-DERIVED IN `build_card`
            stats_period=self.stats_period.model_copy(deep=True, update={'stats': None}),
            bref_id=self.bref_id, bref_url=self.bref_url, mlb_id=self.mlb_id,
            league=self.league, team=self.team, nationality=self.nationality, fictional=self.fictional,
            player_type=self.player_type, player_type_override=self.player_type_override,
            team_override=self.team_override, wbc_team=self.wbc_team, wbc_year=self.wbc_year,
            is_stats_estimate=self.is_stats_estimate, chart_version=self.chart_version,
            date_override=self.date_override, command_out_override=self.command_out_override,
            commands_excluded=self.commands_excluded, is_variable_speed_00_01=self.is_variable_speed_00_01,
            nerf_by_run_value=self.nerf_by_run_value, stat_normalizer=self.stat_normalizer.model_copy(deep=True, update={'summary': None}) if self.stat_normalizer else None,
            image=self.image.model_copy(deep=True),
            two_way=self.two_way.rebuilt(**overrides) if self.two_way else None,
        )
        inputs.update(overrides)
        return ShowdownPlayerCard(**inputs)

# ------------------------------------------------------------------------
# VALIDATORS
# ------------------------------------------------------------------------

    @model_validator(mode="before")
    def ensure_required_inputs(cls, values: dict) -> dict:
                
        # LEGACY BOOLEAN (OLD CLIENTS, STORED CARD DATA) MAPS TO THE REPLACEMENT LEVEL NORMALIZER
        if values.pop('regress_small_sample_to_replacement', False) and not values.get('stat_normalizer', None):
            values['stat_normalizer'] = 'REPLACEMENT_LEVEL'

        # HANDLE EMPTY ERA INPUT AS DYNAMIC
        if values.get('era', None) is None:
            values['era'] = "DYNAMIC"

        # FORCE THESE ATTRIBUTES TO RUN
        required_attributes = [
            'name_input', 'player_type', 
            'bref_id', 'bref_url', 'league', 'team', 'nationality',
            'is_stats_estimate', 'player_type_override', 'mlb_id',
        ]
        for attr in required_attributes:
            if attr not in values.keys():
                values[attr] = None

        return values

    @field_validator('year', mode='before')
    def parse_year(cls, year:str | int, info:ValidationInfo) -> str:
        if isinstance(year, int):
            return str(year)
        return year

    @field_validator('era', mode='before')
    def handle_dynamic_era(cls, era:str, info:ValidationInfo) -> Era:
        if isinstance(era, Era):
            return era
        
        if era.upper() != 'DYNAMIC':
            return Era(era)
        
        year = info.data.get('year', '')
        stats_period = info.data.get('stats_period', None) or StatsPeriod(year=year)
        year_list = stats_period.year_list if stats_period.year_list else Era.STEROID.year_range
        eras = []
        for year in year_list:
            for era in Era:
                if year in era.year_range:
                    eras.append(era)
        
        # FILTER TO MOST COMMON
        most_common_era_tuples_list = Counter(eras).most_common(1)

        if len(most_common_era_tuples_list) == 0:
            return Era.STEROID
        
        return most_common_era_tuples_list[0][0]

    @field_validator('name', mode='before')
    def parse_name(cls, name:str, info:ValidationInfo) -> str:
        """Use the bref name first, user input as a backup"""
        stats:dict = info.data.get('stats', {})
        return stats.get('name', name)
    
    @field_validator('player_type', mode='before')
    def parse_player_type(cls, player_type:str, info:ValidationInfo) -> PlayerType:
        stats:dict = info.data.get('stats', {})
        player_type_from_stats = stats.get('type', None) or player_type
        if player_type_from_stats:
            return player_type_from_stats if type(player_type_from_stats) is PlayerType else PlayerType(player_type_from_stats)
        
        return player_type if type(player_type) is PlayerType else PlayerType(player_type)
    
    @field_validator('bref_id', mode='before')
    def parse_bref_id(cls, bref_id:str, info:ValidationInfo) -> str:
        if bref_id:
            if len(bref_id) > 1:
                return bref_id
        stats: dict = info.data.get('stats', {})
        return stats.get('bref_id', '')
    
    @field_validator('bref_url', mode='before')
    def parse_bref_url(cls, bref_url:str, info:ValidationInfo) -> str:
        if bref_url:
            if len(bref_url) > 0:
                return bref_url
        stats: dict = info.data.get('stats', {})
        return stats.get('bref_url', '')
    
    @field_validator('mlb_id', mode='before')
    def parse_mlb_id(cls, mlb_id:str, info:ValidationInfo) -> str:
        if mlb_id:
            return mlb_id
        stats: dict = info.data.get('stats', {})
        return stats.get('mlb_id', None)
    
    @field_validator('is_stats_estimate', mode='before')
    def parse_is_stats_estimate(cls, is_stats_estimate:str, info:ValidationInfo) -> bool:
        if is_stats_estimate:
            return is_stats_estimate
        stats: dict = info.data.get('stats', {})
        return stats.get('is_stats_estimate', False)

    @field_validator('league', mode='before')
    def parse_league(cls, league:str, info:ValidationInfo) -> str:
        if (league or 'MLB') != 'MLB':
            return league
        stats: dict = info.data.get('stats', {})
        return stats.get('lg_ID', 'MLB')
    
    @field_validator('team', mode='before')
    def parse_team(cls, team:Team, info:ValidationInfo) -> Team:
        if (team or Team.MLB) != Team.MLB:
            return team
        # MILB CARDS USE THE GENERIC MILB TEAM (AFFILIATE ABBREVIATIONS AREN'T TEAM MEMBERS)
        stats_period: StatsPeriod | None = info.data.get('stats_period')
        if stats_period and stats_period.league == StatsPeriodLeague.MILB:
            return Team.MILB
        stats:dict = info.data.get('stats', {})
        return Team(stats.get('team_ID', None))
    
    @field_validator('nationality', mode='before')
    def parse_nationality(cls, nationality:Nationality, info:ValidationInfo) -> Nationality:
        if (nationality or Nationality.NONE) != Nationality.NONE:
            return nationality
        stats:dict = info.data.get('stats', {})
        return Nationality(stats.get('nationality', Nationality.NONE))

    @field_validator('stat_normalizer', mode='before')
    def parse_stat_normalizer(cls, stat_normalizer: Any) -> Optional[StatNormalizer]:
        return StatNormalizer.from_input(stat_normalizer)

    @field_validator('player_type_override', mode='before')
    def parse_player_type_override(cls, player_type_override:str, info:ValidationInfo) -> PlayerType:
        """Check for player type override as an input and within the user inputted name."""

        if player_type_override:
            # CHECK IF PLAYER TYPE OVERRIDE IS A PLAYER TYPE ENUM
            if type(player_type_override) is PlayerType:
                return player_type_override
            
            # TRANSFORM STRING TO PLAYER TYPE ENUM
            # EX: "(HITTER)" -> "Hitter" -> PlayerType.HITTER
            player_type_override = player_type_override.replace('(','').replace(')','').title()
            return PlayerType(player_type_override)

        # CHECK STATS PERIOD FOR OVERRIDE
        stats_period: StatsPeriod = info.data.get('stats_period', None)
        if stats_period and stats_period.player_type_override and type(stats_period.player_type_override) is PlayerType:
            return stats_period.player_type_override
        
        return None

    @field_validator('command_out_override', mode='before')
    def parse_command_out_override(cls, command_out_override: str | tuple | list | None) -> tuple[int, int] | None:
        """Translate string inputs into a (command, outs) tuple.
        EX: "12-6", "(12,6)", "12,6" -> (12, 6)
        """
        if command_out_override is None or not isinstance(command_out_override, str):
            return command_out_override

        if len(command_out_override.strip()) == 0:
            return None

        values = re.findall(r'\d+', command_out_override)
        if len(values) != 2:
            raise ValueError(f"command_out_override '{command_out_override}' must contain exactly 2 numbers (ex: '12-6', '(12,6)', '12,6')")
        return (int(values[0]), int(values[1]))

    def extract_player_nicknames_list(self) -> list[str]:
        """Use nicknames csv file to check if the player has nicknames available."""
        
        nicknames_file_path = os.path.join(Path(os.path.dirname(__file__)),'data','nicknames.csv')
        nicknames_df = pd.read_csv(nicknames_file_path)
        nicknames_filtered = nicknames_df.loc[nicknames_df['bref_id'] == self.bref_id]

        if len(nicknames_filtered) == 0:
            return []
        
        nicknames_str = nicknames_filtered['nicknames'].max()

        try:
            nicknames_list = ast.literal_eval(nicknames_str)
            return nicknames_list
        except:
            return []

# ------------------------------------------------------------------------
# STATIC PROPERTIES
# ------------------------------------------------------------------------

    @property
    def id(self) -> str:
        """Generate a unique ID to classify the player's card. Does not include image styling.
        Falls back to `mlb_id` when `bref_id` is blank (e.g. a very recent call-up not yet synced
        to Baseball-Reference) - otherwise every blank-`bref_id` player in the same year/set would
        collide on this id, silently clobbering each other in any dict keyed by it (see
        `PostgresDB.fetch_season_card_pool`'s `archive_card_ids`).
        """
        player_id = self.bref_id or (f"mlb{self.mlb_id}" if self.mlb_id else '')
        fields = [self.year, player_id, self.set.value, self.image.expansion.value,]
        if self.player_type_override:
            fields.append(self.player_type_override.value)
        if self.is_wotc:
            fields.append("WOTC")
        return "-".join(fields)

    @property
    def is_populated(self) -> bool:
        if self.chart is None:
            return False
        return self.points > 0

    @property
    def is_pitcher(self) -> bool:
        return self.player_type.is_pitcher
    
    @property
    def is_hitter(self) -> bool:
        return not self.is_pitcher

    @property
    def player_classification(self) -> str:
        """Gives the player a classification based on their stats, hand, and position. 
          Used to inform which silhouette is given to a player.

        Args:
          None

        Returns:
          String with player's classification (ex: "LHH", "LHH-OF", "RHP-CL")
        """

        positions = self.positions_and_defense.keys()
        is_catcher = Position.CA in positions
        is_1b = Position._1B in positions
        is_middle_infield = any(pos.is_middle_infield for pos in positions)
        is_outfield = any(pos.is_outfield for pos in positions)
        
        is_multi_position = len(positions) > 1
        hand_prefix = self.hand.silhouette_name(self.is_pitcher)
        hand_throwing = self.stats_for_card.get('hand_throw', None)
        throwing_hand_prefix = f"{hand_throwing[0].upper()}H" if hand_throwing else None

        # CATCHERS
        if is_catcher:
            return "CA"

        # MIDDLE INFIELDERS
        if is_middle_infield and not is_outfield:
            return "MIF"

        # OLD TIMERS
        if min(self.stats_period.year_list) < 1950:
            # IF YEAR IS LESS THAN 1950, ASSIGN OLD TIMER SILHOUETTES
            return f"{hand_prefix}-OT"

        # PITCHERS
        if self.is_pitcher:
            # PITCHERS ARE CLASSIFIED AS SP, RP, CL
            if Position.RP in positions:
                return f"{hand_prefix}-RP"
            elif Position.CL in positions:
                return f"{hand_prefix}-CL"
            
            return f"{hand_prefix}-SP"
        # HITTERS
        else:
            is_slg_above_threshold = self.stats_for_card.get('slugging_perc', 0.0) >= 0.475
            # FOR HITTERS CHECK FOR POSITIONS
            # 1. LHH OUTFIELDER
            if is_outfield and hand_throwing == "Left" and not is_slg_above_threshold:
                return f"LH-OF"

            # 2. CHECK FOR 1B
            if is_1b and not is_multi_position and throwing_hand_prefix:
                return f"{throwing_hand_prefix}-1B"

            # 3. CHECK FOR POWER HITTER
            if is_slg_above_threshold:
                return f"{hand_prefix}-POW"

        # RETURN STANDARD CUTOUT
        return hand_prefix
        
    @property
    def num_positions_playable(self) -> int:
        """Count how many positions the player is eligible to play. 
           Pitchers (not named Ohtani) default to 1 position.
        
        Args:
          None

        Returns:
          Integer with number of unique playable positions for the player.
        """

        num_positions = 0
        for position in self.positions_and_defense.keys():
            match position:
                case Position.LFRF: num_positions += 2
                case Position.IF: num_positions += 4
                case Position.OF: num_positions += 3
                case _: num_positions += 1 # DEFAULT
        return num_positions
    
    @property
    def primary_position(self) -> Position:
        """Get the player's primary position."""

        def games_played_for_position(position:Position) -> int:
            if position == Position.IF:
                positions = [pos for pos in Position if pos.is_infield]
                return sum([self.positions_and_games_played.get(pos, 0) for pos in positions])
            
            return self.positions_and_games_played.get(position, 0)

        # PITCHERS - CHECK FIRST VALUE IN DICT
        all_positions = list(self.positions_and_defense.keys())
        if self.is_pitcher and len(all_positions) == 1:
            return all_positions[0]
        
        # RETURN PRIMARY POSITION BASED ON GAMES PLAYED FOR POSITION PLAYERS
        sorted_positions = sorted(self.positions_and_defense.items(), key=lambda p: games_played_for_position(p[0]), reverse=True)
        primary_position = sorted_positions[0][0]
        return primary_position

    @property
    def positions_and_defense_img_order(self) -> list:
        """ Sort the positions and defense by how they will appear on the card image.

        Args:
          None
        
        Returns:
          List of positions and defense ordered by how they will appear on the card image.
        """
        position_enum_values = [pos.value for pos in Position]
        return sorted(self.positions_and_defense_for_visuals.items(), key=lambda pos_and_def: (Position(pos_and_def[0]).ordering_index if pos_and_def[0] in position_enum_values else 0) )
    
    @property
    def positions_list(self) -> list[Position]:
        """ List of player's in-game positions"""
        return list(self.positions_and_defense.keys())

    @property 
    def median_year(self) -> int:
        """ Median of all player seasons used. """
        # CHECK IF PLAYER FITS IN ANY ALTERNATE RANGE
        if self.stats_period.is_multi_year:
            if self.stats_period.is_full_career:
                # USE MEDIAN YEAR OF YEARS PLAYED
                # STATS PERIOD STATS (EX: POSTSEASON) MAY NOT BE MERGED WITH FULL STATS YET, FALL BACK TO FULL STATS
                years_played = self.stats_for_card.get('years_played') or self.stats.get('years_played', [])
                years_played_ints = [int(year) for year in years_played]
            elif '-' in self.year:
                # RANGE OF YEARS
                years = self.year.split('-')
                year_start = int(years[0].strip())
                year_end = int(years[1].strip())
                years_played_ints = list(range(year_start,year_end+1))
            elif '+' in self.year:
                years = self.year.split('+')
                years_played_ints = [int(x.strip()) for x in years]
            return int(round(statistics.median(years_played_ints)))
        else:
            return int(self.year)

    @property
    def is_single_year(self) -> bool:
        """ Check if the player only has one year. """
        return not self.stats_period.is_multi_year

    @property
    def year_range_str(self) -> str:
        """ Year range string for the player. """
        if self.stats_period.is_multi_year:
            return f"'{str(min(self.stats_period.year_list))[2:4]}-'{str(max(self.stats_period.year_list))[2:4]}"
        else:
            return self.year

    @property
    def use_alternate_logo(self) -> bool:
        """ Alternate logos are used in 2004+ sets """
        return self.set.use_alternate_team_logo and not (self.image.edition.use_edition_logo_as_team_logo and not self.image.special_edition.ignore_edition_based_team_logo)

    @property
    def image_component_ordered_list(self) -> list[PlayerImageComponent]:
        all_image_components = [c for c in PlayerImageComponent if c.layering_index is not None]

        sorted_list = list(sorted(all_image_components, key=lambda comp: comp.layering_index))

        # SPECIAL EDITION CHANGES
        if self.image.special_edition != SpecialEdition.NONE:
            sorted_list = list( sorted( all_image_components, key=lambda comp: (self.set.player_image_component_sort_index_adjustment(comp, self.image.special_edition) or comp.layering_index, comp.layering_index) ) )

        return sorted_list

    @property
    def team_override_for_images(self) -> Team:
        """ Team override to use for background images and colors (ex: CC)"""
        
        # COOPERSTOWN COLLECTION LOGO. GOLD FRAME'S IS ONLY A FALLBACK UNDER ITS PHOTO BACKGROUND, SO IT KEEPS THE TEAM WITHOUT ONE
        is_gold_frame_over_photo_background = self.image.parallel == ImageParallel.GOLD_FRAME and self._shows_photo_background
        if self.image.edition == Edition.COOPERSTOWN_COLLECTION or is_gold_frame_over_photo_background:
            return Team.CCC
        
        # HIDE TEAM LOGO, USE MLB
        if self.image.hide_team_logo:
            return Team.MLB
        
        return None
    
    @property
    def command_type(self) -> str:
        """ Type of Command, either 'Onbase' or 'Control'"""
        return "Control" if self.is_pitcher else "Onbase"
    
    @property
    def is_using_nickname(self) -> bool:
        """Check to see availability of nickname for the player."""
        
        # NO NICKNAME CHOOSEN OR AVAILABLE
        num_nicknames = len(self.nicknames)
        if self.image.nickname_index is None or num_nicknames == 0:
            return False
        
        # NICKNAME INDEX NOT AVAILABLE
        is_index_to_high = self.image.nickname_index > num_nicknames
        if is_index_to_high:
            return False
        
        try:
            _ = self.nicknames[self.image.nickname_index - 1]
            return True
        except:
            return False

    @property
    def name_for_visuals(self) -> str:
        """Returns name that is used for visuals, accounting for custom nicknames.
        
        Remove accents to make sure name can be displayed in any font.
        """

        if self.is_using_nickname:
            return unidecode.unidecode(self.nicknames[self.image.nickname_index - 1])
        
        return unidecode.unidecode(self.name)

    @property
    def name_on_card_image(self) -> str:
        """Uppercased name printed on the card image. The Mystery parallel hides it."""
        return "????? ?????" if self.image.parallel == ImageParallel.MYSTERY else self.name_for_visuals.upper()

    @property
    def last_name(self) -> str:
        """Last name of the player"""
        
        # RETURN FULL LAST NAME IF SUFFIX IS FOUND
        last_name_suffixes = [' Jr.', ' Sr.', ' II', ' III', ' IV', ' V']
        if any(suffix.lower() in self.name.lower() for suffix in last_name_suffixes):
            return self.name.split(' ', 1)[-1]
        
        return self.name.split()[-1]

    @property
    def first_initial(self) -> str:
        """First initial of the player"""
        return self.name[0]
    
    @property
    def icons_str(self) -> str:
        """Icons as a string"""
        return ' '.join([icon.value for icon in self.icons])
    
    @property
    def is_alternate_era(self) -> bool:
        eras = []
        for year in self.stats_period.year_list:
            for era in Era:
                if year in era.year_range:
                    eras.append(era)
        
        # FILTER TO MOST
        most_common_era_tuples_list = Counter(eras).most_common(1)

        if len(most_common_era_tuples_list) == 0:
            return False
        
        return most_common_era_tuples_list[0][0] != self.era

    @property
    def stats_for_card(self) -> dict:
        """Points to correct stats dictionary to use for card calculations.
        Checks for available stats period (ex: Date Range, playoffs, etc.)
        If not available, defaults to full season stats.        
        """
        return self.stats_period.stats or self.stats

    @property
    def is_2002_asg_tan_template(self) -> bool:
        """Check if the player card is using the 2002 ASG Tan Template."""
        return self.set == Set._2002 and self.image.edition == Edition.ALL_STAR_GAME and self.league is not None and self.league == 'AL'

# ------------------------------------------------------------------------
# DEFENSE
# ------------------------------------------------------------------------

    def _positions_and_defense(self, stats_dict:dict) -> tuple[ dict[Position, int], dict[str, dict[DefenseMetric, Union[float, int]]], dict[Position, int] ]:
        """Get in-game defensive positions and ratings

        Args:
          stats_dict: All stats from the player's real life season.

        Returns:
          Tuple with multiple defensive dicts
            - Dict with in game positions and defensive ratings
            - Dict with in game positions and real life defensive metrics
            - Dict with in game positions and games played at those positions in real life.
        """

        total_games_played = stats_dict.get('G_RS', None) or stats_dict.get('G', 0)
        total_games_started = stats_dict.get('GS', 0)
        total_saves = stats_dict.get('SV', 0)

        positions_and_defense: dict[Position, int] = {}
        positions_and_games_played: dict[Position, int] = {}
        positions_and_real_life_ratings: dict[Position, dict[DefenseMetric, Union[float, int]]] = {}

        # FLAG IF OF IS AVAILABLE BUT NOT CF (SHOHEI OHTANI 2021 CASE)
        defense_stats_dict:dict = stats_dict.get('positions', {})
        positions_list: list[str] = list(defense_stats_dict.keys())
        num_positions = len(positions_list)
        is_of_but_hasnt_played_cf = Position.OF in positions_list and Position.CF not in positions_list

        # MARK IF PLAYER PLAYED ALL IF POSITIONS
        has_played_all_if_positions = len([pos for pos in positions_list if pos in ['1B','2B','3B','SS']]) == 4
        
        for position_name, defensive_stats in defense_stats_dict.items():

            # SKIP IF VALID
            is_valid_position = self.is_pitcher == ('P' == position_name)
            if not is_valid_position:
                continue
            games_at_position = defensive_stats.get('g', 0)
            position: Position = self._position_in_game(
                position=position_name,
                num_positions=num_positions,
                position_appearances=games_at_position,
                games_played=total_games_played,
                games_started=total_games_started,
                saves=total_saves,
                has_played_all_if_positions=has_played_all_if_positions
            )

            # SKIP IF NO POSITION IN GAME WAS MATCHED
            if position is None:
                continue
            positions_and_games_played[position] = games_at_position

            # PITCHERS ALL HAVE POSITION OF 0
            if self.is_pitcher:
                positions_and_defense[position] = 0
                continue

            # CALCULATE POSITION PLAYER DEFENSE
            try:
                # CHECK WHAT YEARS THE CARD SPANS OVER
                start_year = min(self.stats_period.year_list)
                end_year = max(self.stats_period.year_list)

                # OAA STARTED IN 2016
                # USE DRS OVER OAA FOR YEARS 2014 AND EARLIER
                # PLAYERS THAT STARTED IN 2015 USE OAA BECAUSE MOST OF THEIR CAREER IS AFTER 2016
                use_drs_over_oaa = start_year <= 2014 and end_year >= 2016
                
                # CHECK WHICH DEFENSIVE METRIC TO USE
                is_drs_available = 'drs' in defensive_stats.keys()
                is_oaa_available = 'oaa' in defensive_stats.keys() and not use_drs_over_oaa
                oaa = defensive_stats['oaa'] if is_oaa_available else None
                # DRS
                try:
                    if is_drs_available:
                        drs = int(defensive_stats['drs']) if defensive_stats['drs'] != None else None
                    else:
                        drs = None
                except:
                    drs = None
                # TZR
                try:
                    tzr = int(defensive_stats['tzr']) if defensive_stats['tzr'] != None else None
                except:
                    tzr = None
                # FLD_PCT
                try:
                    fld_pct = float(defensive_stats.get('fld_pct', None)) if defensive_stats.get('fld_pct', None) is not None else None
                except:
                    fld_pct = None
                # DWAR
                dWar = float(0 if len(str(stats_dict.get('dWAR', 0))) == 0 else stats_dict.get('dWAR', 0))
                
                if is_oaa_available:
                    metric = DefenseMetric.OAA
                    defensive_rating = oaa
                elif drs != None:
                    metric = DefenseMetric.DRS
                    defensive_rating = drs
                elif tzr != None: 
                    metric = DefenseMetric.TZR
                    defensive_rating = tzr
                elif fld_pct != None and not self.stats_period.is_mlb: # MINOR LEAGUES ONLY
                    metric = DefenseMetric.FLD_PCT
                    defensive_rating = fld_pct
                else:
                    metric = DefenseMetric.DWAR
                    defensive_rating = dWar
                positions_and_real_life_ratings[position] = { metric: round(defensive_rating,3) }
                in_game_defense = self._convert_to_in_game_defense(position=position,rating=defensive_rating,metric=metric,games=games_at_position)

                # GOLD GLOVE WINNERS GET THE HIGHER OF OAA AND DRS AT THEIR WINNING POSITION
                # COMPARE IN-GAME DEFENSE BECAUSE THE RAW METRICS ARE ON DIFFERENT SCALES
                if metric == DefenseMetric.OAA and drs is not None and self._is_gold_glove_position(position_name):
                    drs_in_game_defense = self._convert_to_in_game_defense(position=position,rating=drs,metric=DefenseMetric.DRS,games=games_at_position)
                    if drs_in_game_defense > in_game_defense:
                        in_game_defense = drs_in_game_defense
                        positions_and_real_life_ratings[position] = { DefenseMetric.DRS: drs }
            except Exception as e:
                print(e)
                in_game_defense = 0
            positions_and_defense[position] = in_game_defense
            

        # COMBINE ALIKE IN-GAME POSITIONS (LF/RF, OF, IF, ...)
        initial_position_name_and_rating, final_position_games_played = self._combine_like_positions(positions_and_defense, positions_and_games_played,is_of_but_hasnt_played_cf=is_of_but_hasnt_played_cf)

        # FILTER TO TOP POSITIONS BY GAMES PLAYED
        final_positions_in_game = self._finalize_in_game_positions(positions_and_defense=initial_position_name_and_rating, positions_and_games_played=final_position_games_played, total_games_played=total_games_played)

        # ASSIGN DH IF POSITIONS DICT IS EMPTY
        if final_positions_in_game == {}:
            final_positions_in_game = {Position.DH: 0}

        # RE-SORT POSITIONS
        final_positions_in_game = dict(sorted(final_positions_in_game.items(), key=lambda item: item[0].extract_games_played_used_for_sort(final_position_games_played), reverse=True))

        return final_positions_in_game, positions_and_real_life_ratings, final_position_games_played

    def calc_positions_and_defense_for_visuals(self) -> dict[str, int]:
        """ Transform the player's positions_and_defense dictionary for visuals (printing, card image)
        
        Args:
          None

        Returns:
          Dictionary where key is the position, value is the defense at that position
        """

        positions_and_defense_dict_visual = { p.value_visual(ca_position_name=self.set.catcher_position_name) : v for p,v in self.positions_and_defense.items() }
        
        # COMBINE POSITIONS IF OPPORTUNITY EXISTS
        positions_to_combine = self._find_position_combination_opportunity(positions_and_defense=self.positions_and_defense, difference_threshold=0)
        
        # RETURN IF NO POSITIONS TO COMBINE
        if positions_to_combine is None:
            return positions_and_defense_dict_visual
        
        positions_to_combine_list_as_str = [pos.value for pos in positions_to_combine] if positions_to_combine else None
        positions_to_combine_str =  "/".join(positions_to_combine_list_as_str)
        defense_for_position_combo = self.positions_and_defense.get(positions_to_combine[0], None)
        if defense_for_position_combo is None:
            return positions_and_defense_dict_visual
        combined_positions_and_defense = {pos: df for pos, df in positions_and_defense_dict_visual.items() if pos not in positions_to_combine_list_as_str}
        combined_positions_and_defense[positions_to_combine_str] = defense_for_position_combo

        return combined_positions_and_defense

    def _combine_like_positions(self, positions_and_defense:dict[Position,int], positions_and_games_played:dict, is_of_but_hasnt_played_cf=False) -> tuple[dict,dict]:
        """Limit and combine positions (ex: combine LF and RF -> LF/RF)

        Args:
          positions_and_defense: Dict of positions and in game defensive ratings.
          positions_and_games_played: Dict of positions and number of appearance at each position.

        Returns:
          Tuple
            - Dict with relevant in game positions and defensive ratings
            - Dict with relevant in game positions and games played in those positions
        """

        positions_set = set(positions_and_defense.keys())
        # IF HAS EITHER CORNER OUTFIELD POSITION
        if Position.LF in positions_set or Position.RF in positions_set:
            # IF BOTH LF AND RF
            if set([Position.LF,Position.RF]).issubset(positions_set):
                lf_games = positions_and_games_played[Position.LF]
                rf_games = positions_and_games_played[Position.RF]
                lf_rf_games = lf_games + rf_games
                # WEIGHTED AVG
                lf_rf_rating = round(( (positions_and_defense[Position.LF]*lf_games) + (positions_and_defense[Position.RF]*rf_games) ) / lf_rf_games)
                del positions_and_defense[Position.LF]
                del positions_and_defense[Position.RF]
                del positions_and_games_played[Position.LF]
                del positions_and_games_played[Position.RF]
            # IF JUST LF
            elif Position.LF in positions_set:
                lf_rf_rating = positions_and_defense[Position.LF]
                lf_rf_games = positions_and_games_played[Position.LF]
                del positions_and_defense[Position.LF]
                del positions_and_games_played[Position.LF]
            # IF JUST RF
            else:
                lf_rf_rating = positions_and_defense[Position.RF]
                lf_rf_games = positions_and_games_played[Position.RF]
                del positions_and_defense[Position.RF]
                del positions_and_games_played[Position.RF]
            positions_and_defense[Position.LFRF] = lf_rf_rating
            positions_and_games_played[Position.LFRF] = lf_rf_games
            positions_set = set(positions_and_defense.keys())
        
        # IF PLAYER HAS ALL OUTFIELD POSITIONS
        non_outfield_positions = [pos for pos in positions_and_defense.keys() if not pos.is_outfield and pos != Position.DH]
        if set([Position.LFRF,Position.CF,Position.OF]).issubset(positions_set):
            if self.set.is_outfield_split and positions_and_defense[Position.LFRF] != positions_and_defense[Position.CF] and len(non_outfield_positions) < 2:
                del positions_and_defense[Position.OF]
                del positions_and_games_played[Position.OF]
            else:
                del positions_and_defense[Position.LFRF]
                del positions_and_defense[Position.CF]
                del positions_and_games_played[Position.LFRF]
                del positions_and_games_played[Position.CF]
        # IF JUST OF
        elif Position.OF in positions_set and (Position.LFRF in positions_set or Position.CF in positions_set):
            del positions_and_defense[Position.OF]
            del positions_and_games_played[Position.OF]
        
        # IS CF AND 2000/2001
        # 2000/2001 SETS ALWAYS INCLUDED LF/RF FOR CF PLAYERS
        if Position.CF in positions_set and len(positions_and_defense) == 1 and self.set.is_cf_eligible_for_lfrf:
            if Position.CF in positions_and_defense.keys():
                cf_defense = positions_and_defense[Position.CF]
                lf_rf_defense = round(positions_and_defense[Position.CF] / 2)
                if lf_rf_defense == cf_defense:
                    positions_and_games_played[Position.OF] = positions_and_games_played[Position.CF]
                    positions_and_defense[Position.OF] = cf_defense
                    del positions_and_defense[Position.CF]
                    del positions_and_games_played[Position.CF]
                else:
                    positions_and_defense[Position.LFRF] = lf_rf_defense
                    positions_and_games_played[Position.LFRF] = 0
        
        # CHANGE OF TO LF/RF IF PLAYER HASNT PLAYED CF
        # EXCEPTION IS PRE-1900, WHERE OF POSITIONAL BREAKOUTS ARE NOT AVAILABLE
        start_year = min(self.stats_period.year_list)
        if Position.OF in positions_set and is_of_but_hasnt_played_cf and Position.OF in positions_and_defense.keys() and start_year > 1900:
            positions_and_games_played[Position.LFRF] = positions_and_games_played[Position.OF]
            positions_and_defense[Position.LFRF] = positions_and_defense[Position.OF]
            del positions_and_defense[Position.OF]
            del positions_and_games_played[Position.OF]

        return positions_and_defense, positions_and_games_played

    def _finalize_in_game_positions(self, positions_and_defense:dict[str,int], positions_and_games_played:dict[str,int], total_games_played:int) -> dict[Position,int]:
        """ Filter number of positions, find opportunities to combine positions. Convert position strings to classes.
        
        Args:
          positions_and_defense: Dict of positions and in-game defensive ratings.
          positions_and_games_played: Dict of positions and number of appearance at each position.
          total_games_played: Total games played by the player.

        Returns:
          Dict of positions and defense filtered to max positions.
        """

        # CONVERT POSITION STRINGS TO POSITION CLASS
        positions_and_defense: dict[Position, int] = { Position(p): v for p, v in positions_and_defense.items() }
        positions_and_games_played: dict[Position, int] = { Position(p): v for p, v in positions_and_games_played.items() }

        # CHECK FOR IF ELIGIBILITY
        infield_positions_and_defense = { p:v for p, v in positions_and_defense.items() if p.is_infield }
        infield_positions_and_games_played = { p:v for p, v in positions_and_games_played.items() if p.is_infield }
        is_infield_eligible = len(infield_positions_and_defense) == 4
        if is_infield_eligible:
            # SEE IF TOTAL DEFENSE IS ABOVE REQUIREMENT FOR +1
            infield_positions = list(infield_positions_and_defense.keys())
            total_defense_infield = sum(list(infield_positions_and_defense.values()))
            total_games_played_infield = sum(list(infield_positions_and_games_played.values()))
            in_game_rating_infield = 0
            if total_defense_infield >= self.set.infield_plus_two_requirement:
                in_game_rating_infield = 2
            elif total_defense_infield >= self.set.infield_plus_one_requirement:
                in_game_rating_infield = 1

            # REMOVE OLD POSITIONS
            for position in infield_positions:
                positions_and_defense.pop(position, None)
                positions_and_games_played.pop(position, None)

            # ADD IF DEFENSE
            positions_and_defense[Position.IF] = in_game_rating_infield
            positions_and_games_played[Position.IF] = total_games_played_infield

        # LIMIT TO ONLY 2 POSITIONS. CHOOSE BASED ON # OF GAMES PLAYED.
        position_slots = self.set.num_position_slots

        if len(positions_and_defense) <= position_slots:
            # NO NEED TO FILTER, RETURN CURRENT DICT
            return positions_and_defense
        
        sorted_positions = sorted(positions_and_games_played.items(), key=operator.itemgetter(1), reverse=True)[0:3]
        included_positions_list = [pos[0] for pos in sorted_positions]
        final_positions_and_defense = {position: value for position, value in positions_and_defense.items() if position in included_positions_list}

        if self.set.is_wotc and len(final_positions_and_defense) > 2:
            positions_to_merge = self._find_position_combination_opportunity(positions_and_defense=final_positions_and_defense)
            if positions_to_merge is None:
                # NOTHING CAN BE COMBINED, REMOVE LAST POSITION
                final_positions_and_defense.pop(included_positions_list[-1], None)
            else:
                # AVERAGE DEFENSE FOR POSITIONS THAT WILL BE COMBINED
                avg_defense = int(round(statistics.mean([defense for pos, defense in final_positions_and_defense.items() if pos in positions_to_merge])))
                for pos in positions_to_merge:
                    final_positions_and_defense[pos] = avg_defense

        return final_positions_and_defense

    def _find_position_combination_opportunity(self, positions_and_defense:dict[Position, int], difference_threshold:int = 2) -> list[Position]:
        """
        See if there is an opportunity to combine positions together.
        If no combination opportunies exist, return None.

        Args:
          positions_and_defense: Dict of positions and in-game defensive ratings.
          difference_threshold: Maximum difference in defense allowed between positions.

        Returns:
          List of positions that will be combined into one.
        """

        # CREATE DICTIONARY OF POSITIONS ABLE TO BE COMBINED + DIFFERENCE IN DEFENSE
        positions_able_to_be_combined: dict[Position, tuple[Position, int]] = {}
        position_list = list(positions_and_defense.keys())
        for position, defense in positions_and_defense.items():
            combinations_list_for_pos = [Position(pos_str) for pos_str in position.allowed_combinations]
            combinations_available_for_player = {p: abs(defense - positions_and_defense.get(p, 0)) for p in position_list if p != position and p in combinations_list_for_pos}
            if len(combinations_available_for_player) > 0:
                sorted_combinations = sorted(combinations_available_for_player.items(), key=lambda x: x[1])
                positions_able_to_be_combined[position] = sorted_combinations[0]

        # SELECT ONE POSITION TO CHANGE
        # FIRST SORT BASED ON DIFFERENCE IN DEFENSE, THEN BY POSITION'S ORDERING
        sorted_positions = sorted(positions_able_to_be_combined.items(), key=lambda x: (x[1][1], -x[0].ordering_index))
        
        if len(sorted_positions) == 0:
            return None
        
        top_combo = sorted_positions[0]
        position1 = top_combo[0]
        position2 = top_combo[1][0]
        difference = top_combo[1][1]

        # ONLY RETURN COMBINATION IF DIFFERENCE IS < 3
        if difference > difference_threshold:
            return None
        
        return [position1, position2]

    def _position_in_game(self, position:str, num_positions:int, position_appearances:int, games_played:int, games_started:int, saves:int, has_played_all_if_positions:bool) -> Position:
        """Cleans position name to conform to game standards. Converts to position object

        Args:
          position: Baseball Reference name for position.
          num_positions: Number of positions listed for the player.
          position_appearances: Total games played for the position.
          games_played: Total games played for all positions.
          games_started: Total starts for a Pitcher.
          saves: Saves recorded for a Pitcher.
          has_played_all_if_positions: Boolean marking if player has appeared at all infield positions in a season.

        Returns:
          In game position name.
        """

        pct_of_games_played = position_appearances / games_played

        # IF PLAYER HAS PLAYED ALL INFIELD POSITIONS, REDUCE REQUIREMENT FOR EACH POSITION
        pos_min_multiplier = 0.20 if ( not self.stats_period.is_multi_year and has_played_all_if_positions and position in ['1B','2B','3B','SS'] ) else 1.0
        
        if position == 'P' and self.is_pitcher:
            # PITCHER IS EITHER STARTER, RELIEVER, OR CLOSER
            gsRatio = games_started / games_played
            if gsRatio > self.set.starting_pitcher_pct_games_started:
                # ASSIGN MINIMUM IP FOR STARTERS
                return Position.SP
            if saves > self.set.closer_min_saves_required:
                return Position.CL
            else:
                return Position.RP
        elif ( position_appearances < self.set.min_number_of_games_defense and pct_of_games_played < (self.set.min_pct_of_games_defense(is_multi_year=False) * pos_min_multiplier) ) \
              or (self.stats_period.is_multi_year and pct_of_games_played < (self.set.min_pct_of_games_defense(is_multi_year=True) * pos_min_multiplier ) ):
            # IF POSIITION DOES NOT MEET REQUIREMENT, RETURN NONE
            return None
        elif position == 'DH' and num_positions > 1:
            # PLAYER MAY HAVE PLAYED AT DH, BUT HAS OTHER POSITIONS, SO DH WONT BE LISTED
            return None
        elif not self.set.is_00_01 and position == 'C':
            # CHANGE CATCHER POSITION NAME DEPENDING ON CONTEXT YEAR
            return Position.CA
        
        return Position(position)

    @property
    def gold_glove_position(self) -> Optional[str]:
        """Position the player won a Gold Glove at. Only applies to full, single 2026+ regular seasons."""
        last_year = self.stats_period.last_year
        if self.stats_period.type != StatsPeriodType.REGULAR_SEASON or self.stats_period.is_multi_year or last_year is None or last_year < 2026:
            return None
        return self.stats_for_card.get('gold_glove_position', None)

    def _is_gold_glove_position(self, position_name:str) -> bool:
        """True if the position is where the player won their Gold Glove. Outfield winners include the combined OF position.
        Utility winners ('UT') match every position, since the award isn't tied to one position.

        Args:
          position_name: Position name from the player's stats (ex: 'SS', 'LF', 'OF')

        Returns:
          True if the position is the Gold Glove winning position.
        """
        gold_glove_position = self.gold_glove_position
        if gold_glove_position is None:
            return False
        if gold_glove_position == 'UT':
            return True
        return position_name == gold_glove_position or (position_name == 'OF' and gold_glove_position in ['LF', 'CF', 'RF'])

    def _add_gold_glove_defense_note(self) -> None:
        """Adds a note explaining defense ratings that use DRS over OAA because of a Gold Glove. Skips positions that didn't make the final card."""
        position_details: list[str] = []
        for position, metric_and_value_dict in self.positions_and_real_life_ratings.items():
            is_on_card = position in self.positions_and_defense or (position in [Position.LF, Position.RF] and Position.LFRF in self.positions_and_defense)
            drs = metric_and_value_dict.get(DefenseMetric.DRS, None)
            oaa = self.stats_for_card.get('positions', {}).get(position.value, {}).get('oaa', None)
            if not is_on_card or drs is None or oaa is None or not self._is_gold_glove_position(position.value):
                continue

            position_details.append(f"{position.value} defense is based on {drs:+g} DRS instead of {oaa:+g} OAA")

        if len(position_details) == 0:
            return

        rule = 'Utility winners use whichever rates higher at each position.' if self.gold_glove_position == 'UT' else 'Winners use whichever rates higher at their winning position.'
        note = f"Gold Glove: {', '.join(position_details)}. {rule}"
        if note not in (self.notes or ''): # NOTES SURVIVE WHEN A STORED CARD IS REBUILT
            self.notes = f"{self.notes} {note}" if self.notes else note

    @property
    def is_defense_regressed_to_median(self) -> bool:
        """True if small-medium defensive samples should be regressed towards the position's median.
        Applies to 2026+ seasons, except while the season is still in progress (players haven't had time to build a full sample)."""
        last_year = self.stats_period.last_year
        if last_year is None or last_year < 2026:
            return False
        return not self.stats_period.includes_season_in_progress

    def _convert_to_in_game_defense(self, position:Position, rating:float, metric:DefenseMetric, games:int) -> int:
        """Converts the best available fielding metric to in game defense at a position.
           Uses DRS for 2003+, TZR for 1953-2002, dWAR for <1953.
           More modern defensive metrics (like DRS) are not available for historical
           seasons.

        Args:
          position: In game position.
          rating: Total Zone Rating or dWAR. 0 is average for a position.
          metric: Metric used for calculations (ex: drs, tzr, dWAR, oaa)
          games: Games played at position.

        Returns:
          In game defensive rating.
        """
        
        is_1b = position == Position._1B

        # CUTS DOWN SMALL SAMPLE SIZES, WHERE PLAYERS HAVE PLAYED < 30 GAMES
        # FOR COMPLETED 2026+ SEASONS, REGRESS SMALL-MEDIUM SAMPLES (< 100 GAMES) TOWARDS AVERAGE (0),
        # KEEPING THEIR IN-GAME DEFENSE NEAR THE POSITION'S MEDIAN
        if not metric.is_rate_stat:

            # CALCULATE RATING PER 150 GAMES
            rating = rating / games * 150

            full_sample_games = 100 if self.is_defense_regressed_to_median else 30
            small_sample_reduction = min((games / full_sample_games), 1.0)
            rating *= small_sample_reduction

        # FOR DEFENSIVE OUTLIERS, SLIGHTLY DISCOUNT DEFENSE OVER THE MAX
        # EX: NICK AHMED 2018 - 38.45 OAA per 150
        #   - OAA FOR +5 = 16
        #   - OAA OVER MAX = 38.45 - 16 = 22.45
        #   - REDUCED OVER MAX = 22.45 * 0.5 = 11.23
        #   - NEW RATING = 16 + 11.23 = 26.23
        # APPLIES AN ADDITIONAL REDUCTION FOR PLAYERS THAT HAVE PLAYED < 120 GAMES
        #  EX: 60 GAMES PLAYED WOULD REDUCE EXCESS AMOUNT BY 50%. 
        #      DOES NOT EFFECT VALUES UP UNTIL EXCESS (EX: 1-5 FOR SS)
        
        metric_max = metric.range_max(position_str=position.value, set_str=self.set.value, max_year=self.stats_period.last_year)
        if rating > metric_max and not metric.is_rate_stat:
            amount_over_max = rating - metric_max
            over_max_small_sample_reduction = min((games / 120), 1.0)
            reduced_amount_over_max = amount_over_max * metric.over_max_multiplier * over_max_small_sample_reduction
            rating = reduced_amount_over_max + metric_max

        min_defense_for_position = self.set.position_defense_min(position=position)
        max_defense_for_position = self.set.position_defense_max(position=position)
        percentile = (rating - metric.range_min(position_str=position.value, set_str=self.set.value, max_year=self.stats_period.last_year)) \
                        / metric.range_total_values(position_str=position.value, set_str=self.set.value, max_year=self.stats_period.last_year)
                   
        defense_raw = min_defense_for_position + ( percentile * (max_defense_for_position - min_defense_for_position) )
        defense = round(defense_raw) if defense_raw > 0 or self.set.is_showdown_bot else 0
        # FOR NEGATIVES, CAP DEFENSE AT -2
        defense = max(self.set.defense_floor, defense)

        # ADD IN STATIC METRICS FOR 1B
        if is_1b:
            first_base_plus_one_cutoff = metric.first_base_plus_1_cutoff(set_str=self.set.value, max_year=self.stats_period.last_year)
            first_base_minus_1_cutoff = metric.first_base_minus_1_cutoff(max_year=self.stats_period.last_year)
            games_required_for_non_zero = DefenseMetric.first_base_positive_defense_min_games(max_year=self.stats_period.last_year)
            games_required_for_plus_2 = DefenseMetric.first_base_plus_2_min_games(
                max_year=self.stats_period.last_year,
                is_shortened_season=not self.stats_period.is_multi_year and self.set.year == '2020'
            )
            if rating > metric.first_base_plus_2_cutoff and games >= games_required_for_plus_2:
                defense = 2
            elif rating > first_base_plus_one_cutoff and games >= games_required_for_non_zero:
                defense = 1
            elif rating < first_base_minus_1_cutoff and self.set.is_showdown_bot and games >= games_required_for_non_zero:
                defense = -1
            else:
                defense = 0

        # CAP DEFENSE AT +0 IF IN NEGATIVES AND GAMES PLAYED IS UNDER 0 (CLASSIC/EXPANDED SETS)
        defense = 0 if defense < 0 and games < 50 else defense

        return defense

    def has_position(self, position: Position) -> bool:
        """Checks for position in positions list"""
        return position in self.positions_list
    
    def calculate_player_sub_type(self) -> PlayerSubType:
        """Gets full player type (position_player, starting_pitcher, relief_pitcher).
           Used for applying weights

        Args:
          None

        Returns:
          String for full player type ('position_player', 'starting_pitcher', 'relief_pitcher').
        """
        # PARSE PLAYER TYPE
        if self.player_type.is_pitcher:
            is_starting_pitcher = self.has_position(Position.SP)
            return PlayerSubType.STARTING_PITCHER if is_starting_pitcher else PlayerSubType.RELIEF_PITCHER
        else:
            return PlayerSubType.POSITION_PLAYER
        
# ------------------------------------------------------------------------
# SPEED, IP, HANDEDNESS
# ------------------------------------------------------------------------

    def _handedness(self, hand_raw:str) -> Hand:
        """Get hand of player. Format to how card will display hand.

        Args:
          hand_raw: Hand string from Baseball Reference. Will be "Left", "Right", or "Both".

        Returns:
          Formatted hand string (ex: "Bats R" or "RHP").
        """

        hand_first_letter = hand_raw[0:1].upper() if hand_raw != 'Both' else 'S'

        return Hand(hand_first_letter)

    def _innings_pitched(self, innings_pitched:float, games:int, games_started:int, ip_per_start:float) -> int:
        """In game stamina for a pitcher. Position Player defaults to 0.

        Args:
          innings_pitched: The total innings pitched during the season.
          games: The total games played during the season.
          games_started: The total games started during the season.
          ip_per_start: IP per game started.

        Returns:
          In game innings pitched ability.
        """

        # RETURN 0 IF HITTER
        if not self.player_type.is_pitcher:
            return 0
        
        # ACCOUNT FOR HYBRID STARTER/RELIEVERS
        match self.player_sub_type:
            case PlayerSubType.RELIEF_PITCHER:
                # REMOVE STARTER INNINGS AND GAMES STARTED
                # ONLY WHEN THERE ARE RELIEF APPEARANCES LEFT. A RELIEVER WITH NO RELIEF
                # APPEARANCES (EX: STARTER WITH RP POSITION OVERRIDE) USES FULL TOTALS
                if games > games_started:
                    ip_per_start = ip_per_start or (5.0 if self.stats_period.last_year >= 2026 else 0)
                    ip_as_starter = games_started * ip_per_start
                    innings_pitched -= ip_as_starter
                    games -= games_started

                # IF SMALL SAMPLE (EX: < 45 IP) CAP AT 2 IP
                # OTHERWISE USE 3 IP AS CAP
                cap = 2 if innings_pitched < 45 else 3
                if games == 0:
                    ip = 1
                elif self.stats_period.last_year >= 2026:
                    ip = min(traditional_round(innings_pitched / games), cap)
                else:
                    ip = min(round(innings_pitched / games), cap)

            case PlayerSubType.STARTING_PITCHER:
                if (ip_per_start or 0) > 0:
                    # USE IP/GS
                    if self.stats_period.last_year >= 2026:
                        ip = traditional_round(ip_per_start) # START USING TRADITIONAL ROUNDING FOR 2026 AND BEYOND
                    else:
                        ip = round(ip_per_start) # MINIMUM FOR SP IS 4 IP
                elif games_started > 0:
                    # HAVE GAMES STARTED DATA, ESTIMATE RP INNINGS AND NORMALIZE
                    # (EX: MILB, WHICH HAS NO IP/GS SPLIT)
                    games_as_rp = games - games_started
                    rp_multiplier = 2.0 if self.median_year < 1950 else 1.0
                    est_ip_as_rp = rp_multiplier * games_as_rp
                    if self.stats_period.last_year >= 2026:
                        ip = traditional_round((innings_pitched - est_ip_as_rp) / games_started)
                    else:
                        ip = round((innings_pitched - est_ip_as_rp) / games_started)
                else:
                    if self.stats_period.last_year >= 2026:
                        ip = traditional_round(innings_pitched / games)
                    else:
                        ip = round(innings_pitched / games)

                # MIN OF 4 IP FOR STARTERS
                ip = max(ip, 4)
            
            case _:
                ip = 1

        ip = max(ip, 1)
        
        return ip

    def calculate_speed(self, is_variable_speed: Optional[bool] = None) -> Speed:
        """Calculate in-game speed from the card's current stats.

        Args:
          is_variable_speed: Use variable speed (2000/2001 only). Defaults to the card's own setting.

        Returns:
          Speed object with in-game speed and letter.
        """
        sb_safe = self.stats_for_card.get('SB', 0) if len(str(self.stats_for_card.get('SB',''))) > 0 else 0
        pa_safe = self.stats_for_card.get('PA', 0) if len(str(self.stats_for_card.get('PA',''))) > 0 else 0
        sb_per_650_pa = sb_safe / (pa_safe / 650.0) if pa_safe > 0 else 0
        is_variable_speed = self.is_variable_speed_00_01 if is_variable_speed is None else is_variable_speed
        return self._speed(sprint_speed=self.stats_for_card.get('sprint_speed', None), stolen_bases=sb_per_650_pa, is_sb_empty=len(str(self.stats_for_card.get('SB',''))) == 0, games=self.stats_for_card.get('G', 0), is_variable_speed=is_variable_speed)

    def apply_variable_speed_00_01(self, enabled: bool) -> None:
        """Toggle variable speed on an already-built card, recomputing speed and the speed points.
        Only applies to 2000/2001 sets, where speed is otherwise bucketed to 10/15/20.
        Every other points category keeps its stored value (see `_points_with_speed`), so this matches
        the card's stored `variable_speed_variant`.

        Args:
          enabled: Whether variable speed should be enabled.

        Returns:
          None
        """
        if not self.set.is_00_01 or enabled == self.is_variable_speed_00_01:
            return
        self.is_variable_speed_00_01 = enabled
        self.speed = self.calculate_speed()
        if self.is_hitter:
            self.points_breakdown = self._points_with_speed(speed=self.speed.speed)
            self.points = self.points_breakdown.total_points
        self.variable_speed_variant = self.calculate_variable_speed_variant()

    def calculate_variable_speed_variant(self) -> Optional[VariableSpeedVariant]:
        """Speed and points this card would have with variable speed on.

        Returns:
          Variant for standard speed 2000/2001 hitters, None otherwise.
        """
        # NEEDS THE STORED BREAKDOWN TO SWAP SPEED INTO (SEE `_points_with_speed`)
        if not self.set.is_00_01 or not self.is_hitter or self.is_variable_speed_00_01 or not self.points_breakdown.breakdowns:
            return None
        speed = self.calculate_speed(is_variable_speed=True)
        return VariableSpeedVariant(speed=speed, points=self._points_with_speed(speed=speed.speed).total_points)

    def _speed(self, sprint_speed:float, stolen_bases:int, is_sb_empty:bool, games:int = 0, is_variable_speed:bool = False) -> Speed:
        """In game speed for a position player. Will use pure sprint speed
           if year is >= 2015, otherwise uses stolen bases. Pitcher defaults to 10.

        Args:
          sprint_speed: Average sprint speed according to baseballsavant.com.
                        IMPORTANT: Data is available for 2015+.
          stolen_bases: Number of steals during the season.
          is_sb_empty: Bool for whether SB are unavailable for the player.
          games: Number of games played in the season(s).
          is_variable_speed: Leave 2000/2001 speed uncapped instead of bucketing to 10/15/20.

        Returns:
          Speed class with speed and letter.
        """

        if self.is_pitcher:
            # PITCHER DEFAULTS TO 10
            return Speed(speed=10, letter=SpeedLetter.C)
    
        if is_sb_empty and sprint_speed is None:
            # DEFAULT PLAYERS WITHOUT SB/SS AVAILABLE TO 12
            return Speed(speed=10, letter=SpeedLetter.C if self.set == Set._2002 else SpeedLetter.B)

        # IF FULL CAREER CARD, ONLY USE SPRINT SPEED IF PLAYER HAS OVER 35% of CAREER POST 2015
        pct_career_post_2015 = sum([1 if year >= 2015 else 0 for year in self.stats_period.year_list]) / len(self.stats_period.year_list)
        is_disqualied_career_speed = self.stats_period.is_multi_year and pct_career_post_2015 < 0.35

        # DEFINE METRICS USED TO DETERMINE IN-GAME SPEED
        disable_sprint_speed = sprint_speed is None or math.isnan(sprint_speed) or sprint_speed == '' or sprint_speed == 0 or is_disqualied_career_speed
        speed_elements = {SpeedMetric.STOLEN_BASES: stolen_bases} 
        if not disable_sprint_speed:
            speed_elements.update( {SpeedMetric.SPRINT_SPEED: sprint_speed} )

        in_game_speed_for_metric: dict[SpeedMetric, float] = {}
        for metric, value in speed_elements.items():
            use_variable_speed_multiplier = self.set.is_00_01 and is_variable_speed
            metric_multiplier = self.set.speed_metric_multiplier(metric=metric, use_variable_speed_multiplier=use_variable_speed_multiplier, max_year=self.stats_period.last_year)
            era_multiplier = self.era.speed_multiplier

            metric_min = metric.minimum_range_value(set=self.set.value)
            metric_max = metric.maximum_range_value(set=self.set.value)
            speed_percentile = era_multiplier * metric_multiplier * (value-metric_min) / (metric_max - metric_min)
            speed = int(round(speed_percentile * metric.top_percentile_range_value))

            # CHANGE OUTLIERS
            min_in_game = self.set.min_in_game_spd
            max_in_game = (self.set.max_in_game_spd if games > 85 else (self.set.max_in_game_spd - 3))

            cutoff_for_sub_percentile_sb = self.set.speed_cutoff_for_sub_percentile_sb
            if metric == SpeedMetric.STOLEN_BASES and speed > cutoff_for_sub_percentile_sb:
                sb_cap = SpeedMetric.STOLEN_BASES.threshold_max_650_pa * metric_multiplier
                sub_percentile = (value - metric_max) / (sb_cap - metric_max)
                remaining_slots_over_cutoff = max_in_game - cutoff_for_sub_percentile_sb
                additional_speed_over_cutoff = sub_percentile * remaining_slots_over_cutoff
                speed = int(additional_speed_over_cutoff + cutoff_for_sub_percentile_sb)
            
            final_speed_for_metric = min( max(speed, min_in_game), max_in_game )

            in_game_speed_for_metric[metric] = final_speed_for_metric
        # AVERAGE SPRINT SPEED WITH SB SPEED
        num_metrics = len(in_game_speed_for_metric)
        sb_speed = in_game_speed_for_metric.get(SpeedMetric.STOLEN_BASES, 0)
        ss_speed = in_game_speed_for_metric.get(SpeedMetric.SPRINT_SPEED, 0)
        
        # CHANGE WEIGHTS TO EMPHASIZE STOLEN BASES OVER SPRINT SPEED
        use_sb_outliers_weights = num_metrics > 1 and sb_speed >= SpeedMetric.STOLEN_BASES.outlier_cutoff and sb_speed > ss_speed
        
        # FINALIZE SPEED, ASSIGN LETTER
        final_speed = int(round( sum([( (metric.weight_sb_outliers if use_sb_outliers_weights else metric.weight) if num_metrics > 1 else 1.0) * in_game_spd for metric, in_game_spd in in_game_speed_for_metric.items() ]) ))
        if final_speed < self.set.speed_c_cutoff:
            letter = SpeedLetter.C
        elif final_speed < 18:
            letter = SpeedLetter.B
        else:
            letter = SpeedLetter.A

        # IF 2000 OR 2001, SPEED VALUES CAN ONLY BE 10,15,20
        if self.set.is_00_01 and not is_variable_speed:
            final_speed = letter.speed_00_01

        return Speed(speed=final_speed, letter=letter)

# ------------------------------------------------------------------------
# ICONS AND ACCOLADES
# ------------------------------------------------------------------------

    def _icons(self, awards:str) -> list[Icon]:
        """Converts awards_summary and other metadata fields into in game icons.

        Args:
          awards: String containing list of seasonal accolades.

        Returns:
          List of in game icons as strings.
        """

        # ICONS ONLY APPLY TO 2003+
        if not self.set.has_icons:
            return []
        
        # PARSE PLAYER'S AWARDS
        awards_string = '' if awards is None else str(awards).upper()
        awards_list = awards_string.split(',')
        
        icons = []
        available_icons = [icon for icon in Icon if icon.is_available(is_pitcher=self.is_pitcher)]
        for icon in available_icons:

            # ROOKIE
            if icon == Icon.R and self.stats_for_card.get('is_rookie', False):
                icons.append(icon)
                continue

            # ATTRIBUTES
            stat_category = icon.stat_category
            stat_value_requirement = icon.stat_value_requirement

            # AWARDS
            if icon.is_award_based:
                if icon.award_str in awards_list:
                    icons.append(icon)
                    continue
            
            # THRESHOLDS
            if stat_value_requirement and stat_category:
                if self.stats_for_card.get(f"is_above_{stat_category.lower()}_threshold", False):
                    icons.append(icon)
                    continue
            
            # LEADER
            if stat_category:
                is_top_2 = len([
                    a for a in self.accolades 
                    if (a.startswith("2ND") or a.startswith("1ST") or "LEADER" in a) 
                        and (( f" {icon.accolade_search_term}" in a or a.startswith(f"{icon.accolade_search_term} ") ) and 'SO/9' not in a)
                ]) > 0
                is_leader = self.stats_for_card.get(f"is_{stat_category.lower()}_leader", False)
                is_leader_via_triple_crown = stat_category == 'HR' and len([a for a in self.accolades if 'TRIPLE CROWN' in a.upper()]) > 0
                if is_top_2 or is_leader or is_leader_via_triple_crown:
                    icons.append(icon)
                    continue


        # IF REMOVE R ICON IF THERE'S NO ROOM FOR IT (EX: ICHIRO 2001)
        if len(icons) >= 5 and self.is_hitter and Icon.R in icons and Icon.RY in icons:
            icons.remove(Icon.R)

        # HALF-SEASON CARDS ONLY KEEP ROOKIE: AWARDS, LEADERS AND THRESHOLDS ARE FULL-SEASON
        if self.stats_period.season_half:
            icons = [icon for icon in icons if icon == Icon.R]

        return icons

    def parse_accolades(self, maximum:int = None) -> list[str]:
        """Generates array of player highlights for season.

        Args:
          maximum: Maximum accolades to include.

        Returns:
          Array with 3 string elements showing accolades for season
        """

        # FICTIONAL PLAYERS HAVE NO REAL AWARDS OR LEAGUE RANKS, SO THEIR OWN STAND IN
        if self.fictional and self.fictional.accolades:
            return self.fictional.accolades[0:maximum] if maximum else list(self.fictional.accolades)

        # HELPER ATTRIBUTES 
        num_seasons = len(self.stats_period.year_list)
        is_pre_2004 = not self.set.is_after_03
        is_icons = self.set.has_icons
        ba_champ_text = 'BATTING TITLE'
        is_starting_pitcher = self.has_position(Position.SP)

        # -- PART 1: AWARDS AND RANKINGS --
        accolades_dict = self.stats_for_card.get('accolades', {})
        accolades_rank_and_priority_tuples = []
        for accolade_type, accolade_list in accolades_dict.items():

            try:
                accolade_class = Accolade(accolade_type)
            except ValueError:
                continue
            
            # CONTINUE IF THERE ARE NO 
            if len(accolade_list) == 0:
                continue

            # DOES NOT MATCH PLAYER TYPE
            if (accolade_class.is_hitter_exclusive and self.is_pitcher) or (accolade_class.is_pitcher_exclusive and self.is_hitter):
                continue

            league_and_stat = (f"{self.league} " if self.league != 'MLB' else "") + accolade_class.title
            match accolade_class.value_type:
                case "AWARD (PLACEMENT, PCT)":
                    # MVP, CY YOUNG PLACEMENTS
                    # EX: "2004 NL (1, 91%)""
                    accolade_list_cleaned = [a for a in accolade_list if '(1,' not in a and ', ' in a] # REMOVE ANY TOP FINISHES, THOSE WILL SHOW UP IN AWARDS
                    awards_tuple = []
                    award_name_and_abbr = {
                        "CY YOUNG": ("CY YOUNG" if is_pre_2004 else "CYA"),
                        "MVP": "MVP",
                    }
                    for accolade in accolade_list_cleaned:
                        try:
                            rank_int = int(accolade.split('(',1)[1].split(',')[0])
                        except:
                            continue
                        ordinal_rank = convert_number_to_ordinal(rank_int).upper()
                        year_parsed = accolade.split(' ', 1)[0]
                        year_str = f"{year_parsed} " if num_seasons > 1 else ''
                        final_string = f"{ordinal_rank} IN {year_str}{league_and_stat}"
                        priority = 1 if rank_int <= 3 else rank_int * accolade_class.priority_multiplier
                        # SHORTEN NAMES IF NECESSARY
                        for type, abbr in award_name_and_abbr.items():
                            final_string = final_string.replace(type, abbr)
                        awards_tuple.append( (final_string, accolade_class.rank, priority) )
                    accolades_rank_and_priority_tuples += awards_tuple
                case "AWARD (NO VOTING)":
                    # GOLD GLOVE, SILVER SLUGGER, ALL STAR
                    # EX: "2001 AL (OF)"
                    accolade_list_cleaned = [a for a in accolade_list if a not in ['ALL MULTIPLE WINNERS']]
                    num_awards = len(accolade_list_cleaned)
                    year_parsed = accolade_list_cleaned[0].split(' ', 1)[0]
                    award_title = accolade_class.title if is_pre_2004 else accolade_class.title.replace('SLUGGER', 'SLG')
                    final_string = f"{num_awards}X {award_title}" if num_awards > 1 and num_seasons > 1 else award_title
                    if num_awards == 1 and num_seasons > 1 and is_pre_2004:
                        final_string = f"{year_parsed} {final_string}"
                    priority = (1 if accolade_class == Accolade.ALL_STAR else 0) if not is_icons or num_awards > 1 else 10 
                    accolades_rank_and_priority_tuples.append( (final_string, accolade_class.rank, priority) )
                case "AWARDS (LIST)":
                    # EX: "2014 NL ROOKIE OF THE YEAR"
                    award_name_and_abbr = {
                        "CY YOUNG": "CY YOUNG",
                        "MVP": "MVP",
                        "ROOKIE OF THE YEAR": "ROY",
                    }
                    # KEEP ONLY CYA, MVP, ROY
                    accolade_list_cleaned = [a for a in accolade_list if len([aw for aw in accolade_class.awards_to_keep if aw in a]) > 0]
                    awards_accolades = []
                    for accolade in accolade_list_cleaned:
                        accolade_split_first_space = accolade.split(' ',1)
                        accolade = accolade.split(' ',1)[1] if num_seasons == 1 and len(accolade_split_first_space) > 1 else accolade
                        # SHORTEN NAMES IF NECESSARY
                        for type, abbr in award_name_and_abbr.items():
                            accolade = accolade.replace(type, abbr)
                        priority = 0 if not is_icons or num_seasons > 1 else 0.75
                        awards_accolades.append( (accolade, accolade_class.rank, priority) )

                    if num_seasons > 1:
                        # SORT INTO LIST FOR EACH AWARD TYPE
                        awards_dict = {}
                        awards_list = list(award_name_and_abbr.values())
                        for award_type in awards_list:
                            awards_dict[award_type] = [(a if is_pre_2004 else award_name_and_abbr.get(a,a)) for a in awards_accolades if award_type in a[0]]
                        
                        new_awards_accolades = []
                        for award_type, awards_list in awards_dict.items():
                            num_awards = len(awards_list)
                            if num_awards > 1:
                                new_awards_accolades += [(f"{num_awards}X {award_type}", accolade_class.rank, 0)]
                            else:
                                new_awards_accolades += awards_list
                        awards_accolades = new_awards_accolades

                    accolades_rank_and_priority_tuples += awards_accolades
                case "ORDINAL":

                    # SKIP IF SAVES AND STARTING PITCHER
                    if is_starting_pitcher and accolade_class == Accolade.SAVES:
                        continue

                    def parse_ordinal(value:str, keep_year:bool=False) -> tuple[str, int, int]:
                        year_parsed = value.split(' ', 1)[0]
                        year_str = f"{year_parsed} " if keep_year else ''
                        rank_split_1 = value.split('(',1)[1]
                        rank_str = rank_split_1.split(')')[0]
                        ordinal_rank_int = int(re.sub('[^0-9]','', rank_str))
                        is_leader = ordinal_rank_int == 1
                        final_string = f"{year_str}{league_and_stat} LEADER" if is_leader else f"{rank_str} IN {year_str}{league_and_stat}"
                        if accolade_class == Accolade.BA and is_leader:
                            final_string = final_string.replace('BA LEADER', ba_champ_text)
                        priority = ordinal_rank_int
                        return (final_string, accolade_class.rank, priority * accolade_class.priority_multiplier)
                    
                    # EX: "2001 NL 73 (1ST)"
                    accolade_list_cleaned = [a for a in accolade_list if '(' in a and ')' in a and 'CAREER' not in a]
                    ordinal_accolades = []
                    for accolade in accolade_list_cleaned:
                        ordinal_parsed = parse_ordinal(accolade, keep_year=num_seasons > 1)
                        ordinal_accolades.append( ordinal_parsed )
                    
                    if num_seasons > 1:
                        # REPLACE INDIVIDUAL PLACEMENTS WITH COUNTS ACROSS SEASONS
                        # EX: ['07 NL OPS LEADER, '08 NL OPS LEADER, '11 AL OPS LEADER] -> [3X OPS LEADER]
                        leader_list = []
                        leader_text = ba_champ_text if accolade_class == Accolade.BA else f'{accolade_class.title} LEADER'
                        for accolade_tuple in ordinal_accolades:
                            accolade = accolade_tuple[0]
                            if leader_text in accolade:
                                leader_list.append(accolade)
                        if len(leader_list) > 1:
                            ordinal_accolades = [(f"{len(leader_list)}X {leader_text}" ,accolade_class.rank, 0)]                            

                    accolades_rank_and_priority_tuples += ordinal_accolades
        
        # ADD ROOKIE OF THE YEAR VOTING, NOT INCLUDED IN BREF ACCOLADES SECTION
        awards_summary_list = self.stats_for_card.get('award_summary', '').upper().split(',')
        for award in awards_summary_list:
            if 'ROY-' not in award:
                continue
            award_split = award.split('-')
            if len(award_split) > 1:
                award_placement_str = award_split[-1]
                try:
                    award_placement_int = int(award_placement_str)
                except:
                    continue
                # IGNORE 1ST PLACE, ALREADY REPRESENTED ELSEWHERE
                if award_placement_int == 1:
                    continue
                ordinal_rank = convert_number_to_ordinal(award_placement_int).upper()
                league = f"{self.league} " if self.league != 'MLB' else ''
                accolade_str = f"{ordinal_rank} IN {league}ROY"
                accolades_rank_and_priority_tuples.append( (accolade_str, Accolade.AWARDS.rank, award_placement_int) )
                    
        # CREATE LIST OF CURRENT ACCOLADES
        # USED TO FILTER OUT REDUNDANCIES
        current_accolades = [at[0] for at in accolades_rank_and_priority_tuples]

        # CHECK FOR TRIPLE CROWN
        substrings_triple_crown = [ba_champ_text, 'HR LEADER', 'RBI LEADER'] if self.is_hitter else ['ERA LEADER', 'WINS LEADER', 'SO LEADER']
        num_triple_crown_leading = len([cat for cat in substrings_triple_crown if self.is_substring_in_list(cat, current_accolades)])
        if num_seasons == 1 and num_triple_crown_leading == 3:
            accolades_rank_and_priority_tuples.append( (f'{self.league} TRIPLE CROWN', 0, 0) )
            accolades_to_remove = []
            for accolade_tuple in accolades_rank_and_priority_tuples:
                for substring in substrings_triple_crown:
                    if substring in accolade_tuple[0]:
                        accolades_to_remove.append(accolade_tuple)
            accolades_rank_and_priority_tuples = [a for a in accolades_rank_and_priority_tuples if a not in accolades_to_remove]

        # -- PART 2: STAT NUMBERS --

        default_stat_priority = 20
        # PITCHERS ----
        if self.is_pitcher:
            if is_starting_pitcher:
                # WINS
                wins = self.stats_for_card.get('W', 0)
                if ( (wins / num_seasons) > 14 and not self.is_substring_in_list('WINS',current_accolades) ) or wins >= 300:
                    accolades_rank_and_priority_tuples.append( (f"{wins} WINS", 50, default_stat_priority) )
            else:
                # SAVES
                saves = self.stats_for_card.get('SV', 0)
                if (saves / num_seasons) > 20 and not self.is_substring_in_list('SAVES',current_accolades):
                    accolades_rank_and_priority_tuples.append( (f"{saves} SAVES", 51, default_stat_priority) )
            
            # ERA
            era_2_decimals = '%.2f' % self.stats_for_card.get('earned_run_avg', 0.0)
            if not self.is_substring_in_list('ERA',current_accolades):
                accolades_rank_and_priority_tuples.append( (f"{era_2_decimals} ERA", 52, default_stat_priority) )

            # WHIP
            whip = self.stats_for_card.get('whip', 0.000)
            if not self.is_substring_in_list('WHIP',current_accolades):
                accolades_rank_and_priority_tuples.append( (f"{whip} WHIP", 53, default_stat_priority) )
        
        else:
        # HITTERS ----
            # HOME RUNS
            hr = self.stats_for_card.get('HR', 0)
            hr_per_year = hr / num_seasons
            is_hr_all_time = (hr >= 500 or hr_per_year >= 60)
            if ( hr_per_year >= (15 if self.year == 2020 else 30) and not self.is_substring_in_list('HR',current_accolades) ) or is_hr_all_time:
                hr_suffix = "HOME RUNS"
                if is_hr_all_time:
                    # MOVE DOWN PRIORITY OF LEADERS
                    accolades_rank_and_priority_tuples = [( (at[0], at[1], default_stat_priority) if 'HR' in at[0] else at) for at in accolades_rank_and_priority_tuples]
                hr_priority = 0 if is_hr_all_time else default_stat_priority
                accolades_rank_and_priority_tuples.append( (f"{hr} {hr_suffix}", 50, hr_priority) )
                
            # RBI
            rbi = self.stats_for_card.get('RBI', 0) if len(str(self.stats_for_card.get('RBI', 0))) > 0 else 0
            if (rbi / num_seasons) >= 100 and not self.is_substring_in_list('RBI',current_accolades):
                accolades_rank_and_priority_tuples.append( (f"{rbi} RBI", 51, default_stat_priority) )
            # HITS
            hits = self.stats_for_card.get('H', 0)
            hits_per_year = hits / num_seasons
            is_hits_all_time = (hits >= 3000 or hits_per_year >= 240)
            if ( hits_per_year >= 175 and not self.is_substring_in_list('HITS',current_accolades) ) or is_hits_all_time:
                if is_hits_all_time:
                    # MOVE DOWN PRIORITY OF LEADERS
                    accolades_rank_and_priority_tuples = [( (at[0], at[1], default_stat_priority) if 'HITS' in at[0] else at) for at in accolades_rank_and_priority_tuples]
                hits_priority = 0 if is_hits_all_time else default_stat_priority
                accolades_rank_and_priority_tuples.append( (f"{hits} HITS", 52, hits_priority) )
            # BATTING AVG
            ba = self.stats_for_card.get('batting_avg', 0.00)
            is_ba_all_time = ba >= 0.390
            if ( ba >= 0.300 and not self.is_substring_in_list('BA',current_accolades) ) or is_ba_all_time:
                ba_3_decimals = ('%.3f' % ba).replace('0.','.')
                ba_suffix = 'BATTING AVG' if is_pre_2004 else "BA"
                ba_priority = 0 if is_ba_all_time else default_stat_priority
                accolades_rank_and_priority_tuples.append( (f"{ba_3_decimals} {ba_suffix}", 53, ba_priority) )
            # OBP
            obp = self.stats_for_card.get('onbase_perc', 0.00)
            if obp >= 0.400 and not self.is_substring_in_list('OBP',current_accolades):
                obp_3_decimals = ('%.3f' % obp).replace('0.','.')
                accolades_rank_and_priority_tuples.append( (f"{obp_3_decimals} OBP", 54, default_stat_priority) )
            # SLG
            slg = self.stats_for_card.get('slugging_perc', 0.00)
            if slg >= 0.550 and not self.is_substring_in_list('SLG',current_accolades):
                slg_3_decimals = ('%.3f' % slg).replace('0.','.')
                accolades_rank_and_priority_tuples.append( (f"{slg_3_decimals} SLG%", 55, default_stat_priority) )
            # dWAR
            dWAR = self.stats_for_card.get('dWAR', 0.00)
            dWAR = 0 if len(str(dWAR)) == 0 else dWAR
            if float(dWAR) >= (2.5 * num_seasons) and not self.is_substring_in_list('DWAR',current_accolades):
                accolades_rank_and_priority_tuples.append( (f"{dWAR} dWAR", 56, 10) )
        
        # GENERIC, ONLY IF EMPTY ----
        length_req = self.set.super_season_text_length_cutoff(index=3)
        usable_accolades = [a for a in accolades_rank_and_priority_tuples if len(a[0]) <= length_req]
        if len(usable_accolades) < 2:
            # OPS+
            ops_plus = self.stats_for_card.get('onbase_plus_slugging_plus', None)
            if ops_plus and self.is_hitter and not self.is_substring_in_list('OPS+',current_accolades):
                accolades_rank_and_priority_tuples.append( (f"{int(ops_plus)} OPS+", 57, default_stat_priority) )
            # bWAR
            bWAR = self.stats_for_card.get('bWAR', None)
            if bWAR:
                accolades_rank_and_priority_tuples.append( (f"{bWAR} WAR", 58, default_stat_priority) )
            # fWAR
            fWAR = self.stats_for_card.get('fWAR', None)
            if fWAR:
                accolades_rank_and_priority_tuples.append( (f"{fWAR} fWAR", 59, default_stat_priority) )

        # -- PART 3: SPECIAL ACCOLADES --
        # PINNED AHEAD OF EVERYTHING ELSE (EX: 40 HR / 40 SB, 56 GAME STREAK)
        special_accolades = SpecialAccolades(
            bref_id=self.bref_id,
            years=self.stats_period.year_list,
            stats=self.stats_for_card,
            is_pitcher=self.is_pitcher,
        )
        superseded = special_accolades.superseded_accolades
        accolades_rank_and_priority_tuples = [at for at in accolades_rank_and_priority_tuples if at[0] not in superseded]
        accolades_rank_and_priority_tuples += [(feat.label, index, feat.priority) for index, feat in enumerate(special_accolades.feats)]

        sorted_tuples = sorted(accolades_rank_and_priority_tuples, key=lambda t: (t[2],t[1]))
        sorted_accolades = [tup[0] for tup in sorted_tuples]

        return sorted_accolades[0:maximum] if maximum else sorted_accolades

    def has_position(self, position: Position) -> bool:
        """Checks for position in positions list"""
        return position in self.positions_list

    def defense_for_position_slot(self, position_slot: PositionSlot) -> int:
        """Returns in game defense for a position slot"""

        # RETURN 0 IF POSITION DOESN'T HAVE DEFENSE (EX: BENCH, PITCHER)
        if not position_slot.has_defense:
            return 0

        for position in position_slot.valid_positions:
            if self.has_position(position):
                return self.positions_and_defense.get(position, 0)

        return 0

    def split_name(self, name:str, is_nickname:bool=False) -> tuple[str, str]:
        """ Splits name into first and last. Handles even split for nicknames 
        
        Args:
          name: Name string to use for split.
          is_nickname: Optional flag for whether it's a nickname.
        """

        # EVENLY SPLIT LONG NICKNAMES
        name_split_full = name.split(" ")
        num_words = len(name_split_full)
        if num_words > 3 and is_nickname:
            middle_index = int(num_words / 2.0)
            first = " ".join(name_split_full[0:middle_index])
            last = " ".join(name_split_full[middle_index:num_words])
            return first, last
            
        # SPLIT NORMALLY
        name_split = name.split(" ", 1)
        first, last = name_split if len(name_split) > 1 else tuple(['', name_split[0]])

        return first, last


# ------------------------------------------------------------------------
# CHART METHODS
# ------------------------------------------------------------------------

    def _most_accurate_chart(self, stats_per_400_pa:dict, offset:int) -> Chart:
        """Compare accuracy of all the command/outs combinations.

        Args:
          command_out_combos: List of command/out tuples to test.
          stats_per_400_pa: Dict with number of results for a given
                            category per 400 PA (ex: {'hr_per_400_pa': 23.65})
          offset: Index of chart accuracy selected.

        Returns:
          The dictionary containing stats for the most accurate command/out
          combination.
          A dictionary containing real life metrics (obp, slg, ...) per 400 PA.
        """

        charts: list[Chart] = []

        # DEFINE YEAR LIST FOR CHART
        year_list = self.stats_period.year_list if not self.is_alternate_era else self.era.year_range
        # STOP AT LAST YEAR OF STATS PERIOD IF ERA WAS UPDATED DURING SHOWDOWN BOT'S EXISTANCE (2023+)
        if self.stats_period.last_year >= Era.PITCH_CLOCK.year_range[0] and self.stats_period.last_year >= 2026 and self.era.year_range[-1] > self.stats_period.last_year:
            year_list = [y for y in year_list if y <= self.stats_period.last_year]

        # SET CONSTANTS
        opponent = self.set.opponent_chart(player_sub_type=self.player_sub_type, era=self.era, year_list=year_list, adjust_for_simulation_accuracy=True, year=self.stats_period.last_year)
        pa = self.stats_for_card.get('pa', 400)
        
        def build_chart(command:int, outs:float, is_outlier_reduction_disabled:bool=False) -> Chart:
            return Chart(
                is_outlier_reduction_disabled=is_outlier_reduction_disabled,
                command=command,
                outs=outs,
                opponent=opponent,
                set=self.set.value,
                era_year_list=year_list,
                year=self.stats_period.last_year, # USED FOR 2026+ COMMAND ESTIMATE ADJUSTMENT
                era=self.era.value,
                is_expanded=self.set.has_expanded_chart,
                pa=pa,
                stats_per_400_pa=stats_per_400_pa,
                is_pitcher=self.is_pitcher,
                player_subtype=self.player_sub_type.value,
                command_accuracy_weight_fn=lambda outs_full: self.set.command_accuracy_weighting(command=command, outs=outs_full, player_sub_type=self.player_sub_type, year=self.stats_period.last_year, whip=self.stats_for_card.get('whip', None)),
            )

        command_options = list(set([ c for c in self.set.command_options(player_type=self.player_type) if c not in self.commands_excluded]))
        for command in command_options:
            
            # CREATE CHART WITH COMMAND/OUT COMBO
            # SEE ACCURACY WHEN OVERESTIMATING OBP VS UNDERESTIMATING OBP WHEN ROUNDING # OF OUTS
            for use_alternate_outs in [False, True]:
                
                outs = 0
                if use_alternate_outs:
                    # CHECK FOR LAST CHART'S OUT VALUE AND PROJECTED VS ACTUAL
                    outs = max( chart.outs + ( chart.sub_21_per_slot_worth * (-1 if chart.is_overestimating_obp else 1) ), 0 )

                    # IF OUTS DIDN'T CHANGE OR ARE 21+, NO NEED TO RECALCULATE
                    if outs == chart.outs or outs > 20:
                        continue

                chart = build_chart(command=command, outs=outs)

                # IF COMMAND OUT COMBO HAS ALREADY BEEN CALC'D PREVIOUSLY, SKIP
                if chart.command_outs_concat in [c.command_outs_concat for c in charts]:
                    continue

                charts.append(chart)

        # SORT BY ACCURACY
        charts.sort(key=lambda x: x.accuracy, reverse=True)

        # IF A COMBO IS FORCED (MANUAL OVERRIDE OR CURATED SELECTION), PROMOTE IT TO VERSION 1
        # KEEPS ITS TRUE ACCURACY SO THE BREAKDOWN REFLECTS THE COST OF THE CHOICE
        # CURATED SELECTIONS ARE INTENTIONAL, SO THEY SKIP OUTLIER ACCURACY REDUCTIONS
        forced_command_outs = self.forced_command_outs
        if forced_command_outs:
            forced_command, forced_outs = forced_command_outs
            forced_concat = f"{forced_command}-{forced_outs}"
            is_curated = self.command_out_selection is not None
            forced_chart = next((c for c in charts if c.command_outs_concat == forced_concat), None)
            if forced_chart is not None:
                charts.remove(forced_chart)
            if forced_chart is None or is_curated:
                if forced_chart is not None:
                    forced_outs_value = forced_chart.outs
                else:
                    slot_worth = next((c.sub_21_per_slot_worth for c in charts if c.command == forced_command), charts[0].sub_21_per_slot_worth)
                    forced_outs_value = forced_outs * slot_worth
                forced_chart = build_chart(command=forced_command, outs=forced_outs_value, is_outlier_reduction_disabled=is_curated)
            charts.insert(0, forced_chart)

        best_chart = charts[offset]
        self.command_out_accuracies = { f"{ca.command_outs_concat}": round(ca.accuracy,4) for ca in charts }
        self.command_out_accuracy_breakdowns = { f"{ca.command_outs_concat}": ca.accuracy_breakdown for ca in charts }

        return best_chart

    @property
    def forced_command_outs(self) -> Optional[tuple[int, int]]:
        """Command/outs combo promoted to chart version 1. A manual override takes priority over a curated selection."""
        if self.command_out_override:
            return tuple(self.command_out_override)
        if self.command_out_selection:
            return (self.command_out_selection.command, self.command_out_selection.outs)
        return None

    def _curated_command_out_selection(self, is_full_season_period: bool) -> Optional[CommandOutSelection]:
        """Look up a curated command/out selection for this card.

        Only applies to cards built from the player's full season, so partial periods
        (ex: in-season trend datapoints) keep the most accurate chart.

        Args:
          is_full_season_period: True if the card's stats cover the player's entire season.

        Returns:
          The matching selection, or None.
        """
        # MANUAL OVERRIDE TAKES PRIORITY
        if not is_full_season_period or self.is_wotc or self.command_out_override:
            return None
        return CommandOutSelections.load().lookup(
            player_ids=[self.bref_id, f"mlb{self.mlb_id}" if self.mlb_id else None],
            year=self.year,
            set=self.set,
            player_type=self.player_type,
        )

# ------------------------------------------------------------------------
# REAL LIFE STATS METHODS
# ------------------------------------------------------------------------

    def clean_stats(self, stats:dict) -> dict:
        """Add estimated stats to the player's season stats.

        Args:
          stats: Dictionary containing the player's season stats.

        Returns:
          Dictionary with estimated stats added.
        """

        def replacement_ratio(metric: str, slg: float) -> float:
            """If IF/FB or GO/AO is not available for the player, make assumptions based on SLG
            
            Args:
                metric: The metric to be replaced.
                slg: The player's slugging percentage.

            Returns:
                The replacement value for the metric.
            """
            slg_range = ValueRange(min = 0.250, max = 0.500)
            slg_percentile = slg_range.percentile(value=slg)
            multiplier = max(1.0 if slg_percentile < 0 else 1.0 - slg_percentile, 0.5) # MIN OF 0.5
            base = 0.16 if metric == 'IF/FB' else 1.5
            ratio = round(base * multiplier, 3)
            return ratio
        
        # DO NOTHING IF STATS HAVE ALREADY BEEN CLEANED/ESTIMATED
        # CAN TELL BY CHECKING FOR GB, FB, PU
        if 'GB' in stats and 'FB' in stats and 'PU' in stats:
            return stats
    
        # REDUCE IF/FB FOR 1988
        if 'IF/FB' in stats.keys() and self.year == '1988':
            stats['IF/FB'] = stats.get('IF/FB', 0.0) * self.set.pu_normalizer_1988

        # ADD FIP FOR PITCHERS
        if self.is_pitcher and 'fip' not in stats.keys():
            
            fip_constant = sc.FIP_CONSTANT.get(self.median_year, 3.2)
            if sc.FIP_CONSTANT.get(self.median_year, None) is None:
                print("WARNING: FIP CONSTANT NOT FOUND FOR YEAR {}, USING 3.2".format(self.median_year)) if fip_constant is None else None
            hr_weighted = 13 * stats.get('HR', 0)
            bb_weighted = 3 * (stats.get('BB', 0) + stats.get('HBP', 0))
            so_weighted = 2 * stats.get('SO', 0)
            ip = stats.get('IP', 1)
            stats['fip'] = round(( (hr_weighted + bb_weighted - so_weighted) / ip) + fip_constant, 2)
            
        # ADD K/9 FOR PITCHERS
        if self.is_pitcher and 'strikeouts_per_nine' not in stats.keys():
            k_per_9 = stats.get('SO', 0) * 9 / total_ip_for_calculations(stats.get('IP', 1))
            stats['strikeouts_per_nine'] = round(k_per_9, 2)

        # CLEAN SLASHLINE
        ba = float(stats.get('batting_avg', 1.0)) if len(str(stats.get('batting_avg', ''))) > 0 else 1.0
        obp = float(stats.get('onbase_perc', 1.0)) if len(str(stats.get('onbase_perc', ''))) > 0 else 1.0
        slg = float(stats.get('slugging_perc', 1.0)) if len(str(stats.get('slugging_perc', ''))) > 0 else 1.0
        ops = round(obp + slg, 4)
        if_fb = stats.get('IF/FB', replacement_ratio('IF/FB', slg)) or replacement_ratio('IF/FB', slg)
        go_ao = stats.get('GO/AO', replacement_ratio('GO/AO', slg)) or replacement_ratio('GO/AO', slg)

        stats.update({
            'batting_avg': ba,
            'onbase_perc': obp,
            'slugging_perc': slg,
            'onbase_plus_slugging': ops,
            'IF/FB': if_fb,
            'GO/AO': go_ao,
        })

        # ADD ESTIMATED STATS FOR PU, GB, FB
        current_pa_accounted_for = sum([stats.get(k, 0) for k in ['SO','BB','1B','2B','3B','HR','SF','HBP','IBB','SH']])
        remaining_pa = max(stats.get('PA', 0) - current_pa_accounted_for, 0)
        
        # GB EST RESULTS
        gb_pct = go_ao / (go_ao + 1.0) # CONVERT GO/AO -> GB PCT
        gb_results = round(remaining_pa * gb_pct, 2)

        # FB/PU EST RESULTS
        remaining_pa -= gb_results
        pu_results = round(remaining_pa * if_fb, 2)
        fb_results = round(remaining_pa - pu_results, 2)

        # ADD TO DICT
        stats['GB'] = gb_results
        stats['FB'] = fb_results
        stats['PU'] = pu_results

        # ADD HBP TO BB NUMBER
        stats['BB'] = stats.get('BB', 0) + stats.get('HBP', 0)

        # FILL IN CATEGORIES FOR HITTERS IF MISSING
        categories = ['SO','BB','1B','2B','3B','HR']
        for category in categories:
            if self.is_hitter and category not in stats.keys():
                stats[category] = 0

        return stats

    def stats_per_n_pa(self, plate_appearances:int, stats:dict) -> dict:
        """Season stats per every n Plate Appearances.

        Args:
          plate_appearances: Number of Plate Appearances to be converted to.
          stats: Dict of stats for season.

        Returns:
          Dict of stats weighted for n PA.
        """
        if len(stats) == 0:
            return {}

        pct_of_n_pa = (float(stats.get('PA', 0))) / plate_appearances

        # POPULATE DICT WITH VALUES UNCHANGED BY SHIFT IN PA
        stats_for_n_pa = { k:v for k,v in stats.items() if k in ['batting_avg', 'onbase_perc', 'slugging_perc', 'onbase_plus_slugging', 'IF/FB', 'GO/AO'] }
        stats_for_n_pa.update({
            'PA': plate_appearances,
            'G': stats.get('G', 0),
            'pct_of_{}_pa'.format(plate_appearances): pct_of_n_pa,
        })

        # ADD RESULT OCCURANCES PER N PA
        chart_result_categories = ['SO','PU','GB','FB','BB','1B','2B','3B','HR','SB','H','SF','SH','IBB']
        for category in chart_result_categories:
            if category not in stats.keys(): continue
            key = f'{category.lower()}_per_{plate_appearances}_pa'
            stat_value = int(stats[category]) if len(str(stats[category])) > 0 else 0
            stat_for_n_pa = round(stat_value / pct_of_n_pa, 4)
            stats_for_n_pa[key] = stat_for_n_pa
        
        return stats_for_n_pa

    def projected_statline(self, stats_per_400_pa:dict[str, int | float], command:int, pa: int = 650) -> dict:
        """Predicted season stats. Convert values to player's real PA.

        Args:
          stats_per_400_pa: Stats and Ratios weighted for every 400 plate appearances.
          command: Player Onbase or Control
          pa: Number of Plate Appearances to be converted to.

        Returns:
          Dict with stats for player's real PA.
        """
        stats_for_real_pa: dict[str, int | float] = {'PA': pa, 'G': stats_per_400_pa.get('g', 0)}

        for category, value in stats_per_400_pa.items():
            if 'per_400_pa' in category:
                # CONVERT TO REAL PA
                pa_multiplier = pa / 400.0
                stats_for_real_pa[category.replace('_per_400_pa', '').upper()] = round(value * pa_multiplier, 4)
            else:
                # PCT VALUE (OBP, SLG, BA, ...)
                stats_for_real_pa[category] = round(value,4)

        # ADD OPS
        keys = stats_for_real_pa.keys()
        has_slg_and_obp = 'onbase_perc' in keys and 'slugging_perc' in keys
        if has_slg_and_obp:
            stats_for_real_pa['onbase_plus_slugging'] = round(stats_for_real_pa['onbase_perc'] + stats_for_real_pa['slugging_perc'], 4)

        # ADD shOPS+ (SHOWDOWN OPS+/wRC+ EQUIVALENT)
        # wRC+ IS USED FOR 2026+
        try:
            shops_plus = self.calculate_shOPS_plus(command=command, proj_obp=stats_for_real_pa['onbase_perc'], proj_slg=stats_for_real_pa['slugging_perc'])
            stats_for_real_pa['onbase_plus_slugging_plus'] = shops_plus
            if self.stats_period.first_year >= 2026:
                stats_for_real_pa['wRcPlus'] = shops_plus
        except:
            stats_for_real_pa['onbase_plus_slugging_plus'] = None
        
        return stats_for_real_pa

    @property
    def _stat_highlights_stats(self) -> dict:
        """Stats the highlights are drawn from: real stats, unless the card's stats were adjusted (run value nerf/normalizer)."""
        stats_are_adjusted = self.nerf_by_run_value or self.stat_normalizer
        return self.stats_for_card if not stats_are_adjusted else self.stats

    def stat_highlights_with_ops(self) -> list[str]:
        """Stat highlights with the slashline swapped for OPS, for bars with less room (ex: a two-way card's hitting half)."""
        ops = self._stat_highlights_stats.get('onbase_plus_slugging', None)
        is_slashline = lambda stat: stat.count('/') == 2
        if ops is None or len(str(ops)) == 0:
            return self.image.stat_highlights_list or []
        ops_text = f"{self._stat_formatted('onbase_plus_slugging', float(ops))} OPS"
        return [ops_text if is_slashline(stat) else stat for stat in (self.image.stat_highlights_list or [])]

    def _generate_stat_highlights_list(self, stats:dict[str: any]) -> list[str]:
        """Get the most relevant stats for a player. Ranks automatically based on relevance.

        Games Played and Slashline are prioritized.

        Args:
          stats: Stats dictionary to use for ranking categories.

        Returns:
          List of stats.
        """

        if stats is None or len(stats) == 0:
            return None

        categories = self.player_sub_type.stat_highlight_categories(type=self.image.stat_highlights_type)
        
        # STILL PROCESS STAT HIGHLIGHTS IF `NONE` IS SELECTED, JUST WONT BE SHOWN ON THE IMAGE
        # USE CLASSIC STAT HIGHLIGHTS IN THAT CASE
        if len(categories) == 0:
            categories = self.player_sub_type.stat_highlight_categories(type=StatHighlightsType.ALL)
        
        stat_and_sort_rank: dict[str, float] = {}
        ignore_dwar = False
        for category in categories:
            stat_keys = category.stat_key_list
            category_multiplier = category.sort_rating_multiplier
            num_keys = len(stat_keys)
            stat_name = category.value
            stat_suffix = f' {stat_name}' if num_keys == 1 else ''

            # ADD RELEVANT STATS
            multi_stat_values: list[str] = []
            for key in stat_keys:

                # STATS DISABLED FOR MULTI YEAR
                if self.stats_period.is_multi_year and key in ['onbase_plus_slugging_plus']:
                    continue

                # STATS DISABLED FOR SPLIT/DATE/POSTSEASON
                is_reg_season = self.stats_period.type == StatsPeriodType.REGULAR_SEASON
                if not is_reg_season and key in ['onbase_plus_slugging_plus', 'bWAR', 'dWAR', 'fWAR']:
                    continue

                # IGNORE dWAR IF OTHER DEFENSIVE METRIC WAS SHOWN
                if key == 'dWAR' and ignore_dwar:
                    continue

                # IF DEFENSE, CHECK IN POSITIONS AND DEFENSE
                if key in ['oaa', 'drs', 'tzr',] and len(self.positions_and_defense) == 1:
                    if ( self.stats_period.is_multi_year and key != 'oaa' ) or ( not is_reg_season ):
                        continue
                    position = list(self.positions_and_defense.keys())[0].value
                    # GOLD GLOVE CARDS RATED BY DRS SHOULD SHOW DRS, NOT THE OAA THEY REPLACED
                    position_ratings = self.positions_and_real_life_ratings.get(list(self.positions_and_defense.keys())[0], {})
                    if key == 'oaa' and DefenseMetric.DRS in position_ratings and self._is_gold_glove_position(position):
                        continue
                    if position == Position.LFRF.value:
                        position = 'OF'
                    position_defense = stats.get('positions', {}).get(position, {}).get(key, None)
                    if position_defense is None:
                        continue

                    # CHECK POINTS OBJECT FOR PERCENTILE
                    points_breakdown_for_position = self.points_breakdown.breakdowns.get(f'DEFENSE-{position}', None)
                    if not points_breakdown_for_position:
                        continue

                    percentile = points_breakdown_for_position.percentile
                    stat_suffix = f' {key.upper()}'
                    num_keys = 1
                    stat_and_sort_rank[self._stat_formatted(key, position_defense) + stat_suffix] = 1.5 * percentile
                    ignore_dwar = True
                    break

                # KEY CHANGES
                if key == 'dWAR' and self.stats_period.is_multi_year:
                    key = 'dWAR_total'
                    stat_name = 'dWAR'
                    stat_suffix = f' {stat_name}'

                # CHECK FOR VALUE
                stat = stats.get(key, None)
                if stat is None or len(str(stat)) == 0:
                    continue
                stat_formatted = self._stat_formatted(key, stat)

                # CHECK FOR VISIBILITY THRESHOLD
                cutoff_for_positive_sort_rating = category.cutoff_for_positive_sort_rating
                if not cutoff_for_positive_sort_rating:
                    if num_keys > 1:
                        multi_stat_values.append(stat_formatted)
                    else:
                        stat_and_sort_rank[stat_formatted + stat_suffix] = category_multiplier
                    continue
                
                # APPLY PERCENTILE IN ORDER TO RANK
                # EX: PLAYER WITH 30 HR / 650 PA (PERCENTILE 100% IS 20)
                #     30 / 20 = 1.5x RATING
                denominator = (stats.get('PA', 650) / 650) if category.is_pa_metric else 1.0
                is_reversed = category.is_lower_better
                stat_per_650 = float(stat) / denominator
                rating = round((cutoff_for_positive_sort_rating / stat_per_650) if is_reversed else (stat_per_650 / cutoff_for_positive_sort_rating), 3)
                if rating == 0: continue
                stat_and_sort_rank[stat_formatted + stat_suffix] = rating * category_multiplier

            # COMBINE IF MULTIPLE STATS IN ONE
            # EX: .300/.415/.500
            if len(multi_stat_values) == 0: continue
            category_str = '/'.join(multi_stat_values)
            
            stat_and_sort_rank[category_str] = category_multiplier

        # SORT STATS
        stat_and_sort_rank = dict(sorted(stat_and_sort_rank.items(), key=lambda item: item[1], reverse=True))
        stats_list_final = list(stat_and_sort_rank.keys())

        return stats_list_final

    def _generate_award_summary_list(self, award_summary:str) -> Optional[list[str]]:
        """Generate award summary list from stats_for_card. 
        
        If single year, keep award_summary as is.
        For multi year, aggregate awards into counts. Only include 1st place or non-ordinal awards.

        Args:
            award_summary: Comma separated award summary string.

        Returns:
          Optional list of award summary strings.
        """
        if not award_summary or len(award_summary.strip()) == 0:
            return None

        awards_list = award_summary.upper().split(',')
        if not self.stats_period.is_multi_year:
            return [award.strip() for award in awards_list if len(award.strip()) > 0]

        # AGGREGATE AWARDS FOR MULTI YEAR
        award_counts: dict[str, int] = {}
        for award in awards_list:
            award = award.strip()
            if len(award) == 0:
                continue
            award_parts = award.split('-')
            if len(award_parts) < 2:
                award_name = award
                placement = None
            else:
                award_name = '-'.join(award_parts[0:-1])
                placement_str = award_parts[-1]
                try:
                    placement = int(placement_str)
                except:
                    placement = None

            # ONLY COUNT 1ST PLACE OR NON-ORDINAL AWARDS
            if placement is None or placement == 1:
                award_counts[award_name] = award_counts.get(award_name, 0) + 1

        # FORMAT AWARD SUMMARY LIST
        award_summary_list: list[str] = []
        for award_name, count in award_counts.items():
            if count == 1:
                award_summary_list.append(award_name)
            else:
                award_summary_list.append(f"{count}X {award_name}")

        return award_summary_list

    def _stat_formatted(self, category:str, value:float | int) -> str:
        """Format a stat for display.

        Args:
          category: Stat category.
          value: Stat value.

        Returns:
          Formatted stat string.
        """
        if len(str(value)) == 0 or value is None:
            return '0'

        try:
            match category:
                case 'batting_avg' | 'onbase_perc' | 'slugging_perc' | 'onbase_plus_slugging':
                    return f"{value:.3f}".replace('0.', '.')
                case 'earned_run_avg' | 'whip' | 'fip':
                    return f"{value:.2f}"
                case 'onbase_plus_slugging_plus':
                    return f"{value:.0f}"
                case 'dWAR' | 'bWAR' | 'fWAR' | 'strikeouts_per_nine':
                    return f"{float(value):.1f}"
                case _: return str(round(value)) if value is not None else 0
        except:
            return str(value)

# ------------------------------------------------------------------------
# PLAYER VALUE METHODS
# ------------------------------------------------------------------------

    def recalculate_points(self) -> None:
        """Calculate and store points breakdown and total from the card's current chart, defense, and speed/IP.

        Returns:
          None
        """

        # FOR PTS, USE STEROID ERA OPPONENT
        chart_for_pts = self.chart.model_copy()
        chart_for_pts.opponent = self.set.wotc_baseline_chart(self.player_type.opponent_type, my_type=self.player_sub_type, adjust_for_simulation_accuracy=True)
        projections_for_pts_per_400_pa = chart_for_pts.projected_stats_per_400_pa
        projections_for_pts = self.projected_statline(stats_per_400_pa=projections_for_pts_per_400_pa, command=chart_for_pts.command, pa=650)

        self.points_breakdown: Points = self.calculate_points(projected=projections_for_pts,
                                        positions_and_defense=self.positions_and_defense,
                                        speed_or_ip=self.ip if self.is_pitcher else self.speed.speed)
        self.points: int = self.points_breakdown.total_points
        self.total_points = self.points + self.two_way.points if self.two_way else None

    def role_stats_error(self, player_type: PlayerType) -> Optional[str]:
        """Why this card can't be the player's `player_type` card (it came out as the other type, or he has no
        plate appearances / innings for that role), or None when it can. Checks a hitter/pitcher override,
        which any player can ask for (ex: Bartolo Colon (Hitter)).
        """
        stats = self.stats or {}
        is_pitcher = player_type == PlayerType.PITCHER
        has_role_stats = float(stats.get('IP', 0) or 0) > 0 if is_pitcher else float(stats.get('PA', 0) or 0) > 0
        if self.player_type == player_type and has_role_stats:
            return None
        return f"{self.name} has no {'pitching' if is_pitcher else 'hitting'} stats for {self.year}"

    def attach_two_way_side(self, pitching_side: 'ShowdownPlayerCard') -> None:
        """Make this (hitting) card a two-way card that also carries the player's pitching side.

        Args:
          pitching_side: Fully built pitcher card for the same player and stats period.
        """
        self.two_way = pitching_side
        self.total_points = self.points + pitching_side.points
        # TRENDS (EX: WEEKLY POINTS CHANGE) TRACK THE TOTAL, SINCE THAT'S WHAT THE CARD COSTS
        if self.points_change or pitching_side.points_change:
            hitting_change, pitching_change = self.points_change or {}, pitching_side.points_change or {}
            self.points_change = {
                period: hitting_change.get(period, 0) + pitching_change.get(period, 0)
                for period in hitting_change.keys() | pitching_change.keys()
            }

    def as_two_way_card(self, pitching_side: 'ShowdownPlayerCard') -> 'ShowdownPlayerCard':
        """A copy of this (hitting) card carrying a copy of `pitching_side`. Both inputs are left as-is,
        so bulk jobs can store each side's own card alongside the two-way card.

        Args:
          pitching_side: Fully built pitcher card for the same player and stats period.
        """
        two_way_card = self.model_copy(deep=True)
        two_way_card.attach_two_way_side(pitching_side.model_copy(deep=True))
        return two_way_card

    @property
    def _two_way_pairing_key(self) -> tuple:
        """Cards for the same player, season and set share this key (same player id as the archive's)."""
        return (str(self.year), self.set, str(self.mlb_id) if self.mlb_id else self.bref_id)

    @classmethod
    def two_way_cards_from_sides(cls, cards: list['ShowdownPlayerCard'], two_way_player_ids: set[str]) -> list['ShowdownPlayerCard']:
        """Two-way cards for every two-way player in `cards` that has both a hitter and a pitcher card
        for the same season and set (sets without a two-way layout are skipped).

        Args:
          cards: Built single-role cards, ex: a bulk archive run.
          two_way_player_ids: Bref ids and/or MLB ids (as strings) of the players to pair.

        Returns:
          New two-way cards. `cards` is unchanged.
        """
        from .two_way_image import TwoWayCardImage
        sides: dict[tuple, dict[PlayerType, ShowdownPlayerCard]] = {}
        for card in cards:
            if card.is_two_way or not TwoWayCardImage.supports(card.set):
                continue
            if card.bref_id not in two_way_player_ids and str(card.mlb_id) not in two_way_player_ids:
                continue
            sides.setdefault(card._two_way_pairing_key, {})[card.player_type] = card

        return [
            player_sides[PlayerType.HITTER].as_two_way_card(player_sides[PlayerType.PITCHER])
            for player_sides in sides.values()
            if PlayerType.HITTER in player_sides and PlayerType.PITCHER in player_sides
        ]

    @property
    def is_two_way(self) -> bool:
        """True when this card carries both the hitting and pitching sides."""
        return self.two_way is not None

    @property
    def has_two_way_layout(self) -> bool:
        """True when the two-way card has a dedicated image layout for its set."""
        from .two_way_image import TwoWayCardImage
        return self.is_two_way and TwoWayCardImage.supports(self.set)

    def calculate_points(self, projected:dict, positions_and_defense:dict[Position, int], speed_or_ip:int) -> Points:
        """Derive player's value. Uses constants to compare against other cards in set.

        Args:
          projected: Dict with projected metrics (obp, ba, ...) for 650 PA (~ full season)
          positions_and_defense: Dict with all valid positions and their corresponding defensive rating.
          speed_or_ip: In game speed ability or innings pitched.

        Returns:
          Breakdown of points categories
        """

        points = Points()

        # SLASH LINE VALUE
        allow_negatives = self.set.pts_allow_negatives(self.player_sub_type)

        # PERCENTILE BASED METRICS
        metrics = [PointsMetric.ONBASE, PointsMetric.AVERAGE, PointsMetric.SLUGGING, PointsMetric.HOME_RUNS, PointsMetric.COMMAND]
        projected_pa_multiplier = 650 / projected.get('PA', 650)
        for metric in metrics:

            # SKIP IF WEIGHT IS 0
            pts_weight = self.set.pts_metric_weight(player_sub_type=self.player_sub_type, metric=metric)            
            if pts_weight == 0:
                continue

            # DEFINE INPUTS
            range = self.set.pts_range_for_metric(metric=metric, player_sub_type=self.player_sub_type)
            value_original = self.chart.command if metric == PointsMetric.COMMAND else projected.get(metric.metric_name_bref)
            value = value_original * (projected_pa_multiplier if metric == PointsMetric.HOME_RUNS else 1)
            is_desc = self.is_pitcher and metric != PointsMetric.COMMAND
            percentile = range.percentile(value=value, is_desc=is_desc, allow_negative=allow_negatives)
            total_points = round(pts_weight * percentile, 3)

            points_breakdown = PointsBreakdown(
                metric=metric,
                points=total_points,
                possible_points=pts_weight,
                value=value,
                value_range=range,
                percentile=percentile,
                is_desc=is_desc
            )
            points.add_breakdown(breakdown=points_breakdown)

        # USE EITHER SPEED OR IP DEPENDING ON PLAYER TYPE
        spd_ip_breakdown = self._speed_or_ip_points_breakdown(speed_or_ip=speed_or_ip)
        if spd_ip_breakdown:
            points.add_breakdown(breakdown=spd_ip_breakdown)

        # ---- DEFENSE ----

        # ASSIGN POINTS PER POSITION
        for position, fielding in positions_and_defense.items():
            value_range = self.set.pts_position_defense_value_range(position=position)
            percentile = value_range.percentile(value=fielding, allow_negative=True)
            position_pts_weight = self.set.pts_metric_weight(player_sub_type=self.player_sub_type, metric=PointsMetric.DEFENSE) \
                                    * self.set.pts_positional_defense_weight(position=Position(position))
            position_pts = percentile * position_pts_weight
            adjustment = self.set.pts_position_adjustment(positions=self.positions_list)
            position_pts = round( adjustment + position_pts , 3)
            if position_pts == 0 and position_pts_weight == 0:
                continue
            position_breakdown = PointsBreakdown(
                metric=PointsMetric.DEFENSE,
                metric_category=position.value,
                points=position_pts,
                possible_points=position_pts_weight,
                value=fielding,
                value_range=value_range,
                percentile=percentile,
                adjustment=adjustment
            )
            points.add_breakdown(breakdown=position_breakdown, id_suffix=position.value)
        
        # HANDLE MULTI-POSITIONS
        points.apply_multi_position_adjustment(is_pitcher=self.is_pitcher, use_max_for_defense=self.set.pts_use_max_for_defense)

        # ICONS (03+)
        if self.set.has_icon_pts and len(self.icons) > 0:
            for icon in self.icons:
                icon_pts_breakdown = PointsBreakdown(
                    metric=PointsMetric.ICON,
                    metric_category=icon.value,
                    points=icon.points,
                    possible_points=icon.points,
                    value=1,
                    value_range=ValueRange(min=0, max=1),
                    percentile=1
                )
                points.add_breakdown(breakdown=icon_pts_breakdown, id_suffix=icon.value)

        # --- APPLY ANY ADDITIONAL PT ADJUSTMENTS FOR DIFFERENT SETS ---
        self._apply_points_decay(points)
        
        if self.is_pitcher:

            # ADJUST POINTS FOR RELIEVERS WITH 2X IP OR STARTERS WITH < 6 IP
            multi_inning_points_multiplier = self.set.pts_ip_multiplier(player_sub_type=self.player_sub_type, ip=self.ip)
            points.apply_ip_multiplier(multiplier=multi_inning_points_multiplier)

            # PITCHERS GET PTS FOR OUT DISTRIBUTION IN SOME SETS
            out_dist_pts_weight = self.set.pts_metric_weight(player_sub_type=self.player_sub_type, metric=PointsMetric.OUT_DISTRIBUTION)
            if out_dist_pts_weight:
                percentile_gb = self.set.pts_gb_min_max_dict.percentile(value=self.chart.gb_pct, allow_negative=True)
                out_dist_breakdown = PointsBreakdown(
                    metric=PointsMetric.OUT_DISTRIBUTION,
                    points=round(out_dist_pts_weight * percentile_gb, 3),
                    possible_points=out_dist_pts_weight,
                    value=self.chart.gb_pct,
                    value_range=self.set.pts_gb_min_max_dict,
                    percentile=percentile_gb
                )
                points.add_breakdown(breakdown=out_dist_breakdown)

        return points

    def _speed_or_ip_points_breakdown(self, speed_or_ip:int) -> Optional[PointsBreakdown]:
        """Points for speed (hitters) or IP (pitchers).

        Args:
          speed_or_ip: In game speed ability or innings pitched.

        Returns:
          Breakdown for the category, None when the set doesn't weight it.
        """
        spd_ip_metric = PointsMetric.IP if self.is_pitcher else PointsMetric.SPEED
        spd_ip_weight = self.set.pts_metric_weight(player_sub_type=self.player_sub_type, metric=spd_ip_metric)
        if spd_ip_weight <= 0:
            return None
        allow_negatives_speed_ip = True if self.is_pitcher else self.set.pts_allow_negatives(self.player_sub_type)
        spd_ip_range = self.set.pts_speed_or_ip_percentile_range(self.player_sub_type)
        spd_ip_percentile = spd_ip_range.percentile(value=speed_or_ip, is_desc=False, allow_negative=allow_negatives_speed_ip)
        return PointsBreakdown(
            metric=spd_ip_metric,
            points=round(spd_ip_weight * spd_ip_percentile, 3),
            possible_points=spd_ip_weight,
            value=speed_or_ip,
            value_range=spd_ip_range,
            percentile=spd_ip_percentile,
            is_desc=False
        )

    def _apply_points_decay(self, points:Points) -> None:
        """Apply the set's points decay, plus the extra decay over 1000 points. Only affects slashline categories.

        Args:
          points: Points to decay in place.

        Returns:
          None
        """
        # SOME SETS HAVE PTS DECAY AFTER A CERTAIN MARKER
        points.apply_decay(decay_rate_and_start=self.set.pts_decay_rate_and_start(self.player_sub_type))

        # APPLY ANOTHER DECAY IF POINTS > 1000
        if points.total_points > 1000:
            points.apply_decay(decay_rate_and_start=(0.70, 1000))

    def _points_with_speed(self, speed:int) -> Points:
        """This hitter's stored points breakdown with only the speed category recomputed.
        Every other category keeps its stored value, so the change reflects speed alone, even for a
        card archived under older points formulas. Decay is re-run since it depends on the total.

        Args:
          speed: In game speed to price.

        Returns:
          Updated copy of the points breakdown.
        """
        points = self.points_breakdown.model_copy(deep=True)
        points.remove_decay()
        speed_breakdown = self._speed_or_ip_points_breakdown(speed_or_ip=speed)
        if speed_breakdown:
            points.add_breakdown(breakdown=speed_breakdown)
        self._apply_points_decay(points)
        return points

    def calculate_shOPS_plus(self, command:int, proj_obp:float, proj_slg:float) -> float:
        """Calculates shoOPS+ metric.

        shOPS+ provides context around projected OPS numbers accounting for Command adjustments.

        Args:
          - command: Player's command (Onbase or Control).
          - proj_obp: Player's in-game projected OBP against baseline opponent.
          - proj_slg: Player's in-game projected SLG against baseline opponent.

        Returns:
          shOPS+ number (100 is avg). Rounded to one decimal place.
        """

        # -- CHECK FOR CONSTANTS --
        key_command = 'command'
        key_obp = 'obp'
        key_slg = 'slg'
        type = 'Pitcher' if self.is_pitcher else 'Hitter'
        years_list_str = [str(yr) for yr in self.stats_period.year_list]
        set_key = 'EXPANDED' if self.set.has_expanded_chart else 'CLASSIC'
        sources_dict = {
            key_command: sc.LEAGUE_AVG_COMMAND[set_key], 
            key_obp: sc.LEAGUE_AVG_PROJ_OBP[set_key],
            key_slg: sc.LEAGUE_AVG_PROJ_SLG[set_key],
        }
        metric_values_list_dict = {}
        for metric, source in sources_dict.items():
            values_list = []
            for year in years_list_str:
                # SKIP IF AVG DOESN'T EXIST
                if year not in source.keys():
                    continue
                if type not in source[year].keys():
                    continue
                    
                # ADD VALUE TO LIST
                values_list.append(source[year][type])
            
            if len(values_list) == 0:
                # NO RESULTS, RETURN NONE
                return None
            
            # TAKE AVG OF EACH YEAR IF MULTI YEAR CARD
            metric_values_list_dict[metric] = round(statistics.mean(values_list),3)

        # -- CALCULATE ADJUSTMENT FACTOR --
        # ADJUSTMENT FACTOR USED TO ACCOUNT FOR TYPICAL SHOWDOWN ROSTER BUILDS THAT FEATURE HIGHER COMMAND PLAYERS.
        # WILL SLIGHTLY ADJUST EXPECTED OPS UP FOR HIGHER COMMAND AND DOWN FOR LOWER COMMAND.
        # WORKS BY COMPARING TO THE AVG COMMAND IN THAT GIVEN YEAR.
        lg_avg_command = metric_values_list_dict[key_command]
        is_below_avg = command < lg_avg_command
        negative_multiplier = -1 if is_below_avg else 1
        abs_pct_above_or_below_avg = abs(command - lg_avg_command) / lg_avg_command
        command_adjustment_factor = 1.0 + ( abs_pct_above_or_below_avg * self.set.shOPS_command_adjustment_factor_weight * negative_multiplier)

        # -- CALCULATE FINAL shOPS+ --
        lg_avg_obp = metric_values_list_dict[key_obp]
        lg_avg_slg = metric_values_list_dict[key_slg]
        obp_numerator = lg_avg_obp if self.is_pitcher else proj_obp
        obp_denominator = proj_obp if self.is_pitcher else lg_avg_obp
        slg_numerator = lg_avg_slg if self.is_pitcher else (proj_slg * command_adjustment_factor)
        slg_denominator = (proj_slg / command_adjustment_factor) if self.is_pitcher else lg_avg_slg

        shOPS_plus = round(100 * ( (obp_numerator / obp_denominator) + (slg_numerator / slg_denominator) - 1), 0)
        
        return shOPS_plus


# ------------------------------------------------------------------------
# GENERIC METHODS
# ------------------------------------------------------------------------
 
    def _rbgs_to_hex(self, rgbs:tuple[int, int, int, int]) -> str:
        """Convert RGB tuples to hex string (Ex: (255, 255, 255, 0) -> "#fffffff")

        Args:
          rgbs: Tuple of RGB values

        Returns:
          String representation of hex color code
        """
        return '#' + ''.join(f'{i:02X}' for i in rgbs[0:3])

    def is_substring_in_list(self, substring:str, str_list: list[str]) -> bool:
        """Check to see if the substring is in ANY of the list of strings"""

        for string in str_list:
            if substring in string:
                return True
        return False


# ------------------------------------------------------------------------
# OUTPUT PLAYER METHODS
# ------------------------------------------------------------------------

    def print_player(self) -> None:
        """Prints out self in readable format.
           Prints out the following:
            - Player Metadata
            - Player Chart
            - Projected Real Life Stats

        Args:
          None

        Returns:
          String of output text for player info + stats
        """

        # ----- NAME AND SET  ----- #
        print("----------------------------------------")
        print(f"{self.name_for_visuals} ({self.year}) - {self.stats_period.string}")
        print("----------------------------------------")
        print(f"Team: {self.team.value}")
        print(f"Set: {self.set.value} {self.image.expansion.value} (v{self.version})")
        print(f"Era: {self.era.value.title()}")
        print(f"Data Source: {self.stats_period.source}")
        if not self.image.source.type.is_empty:
            print(f"Img Source: {self.image.source.type.value}")

        # ----- POSITION AND ICONS  ----- #

        # POSITION
        positions_string = self.positions_and_defense_string + ' '
        # IP / SPEED
        ip_or_speed = self.speed.full_string if self.is_hitter else '{} IP'.format(self.ip)
        # ICON(S)
        icon_string = ''
        for index, icon in enumerate(self.icons):
            icon_string += f"{'|' if index == 0 else ''} {icon.value} "

        print(f"\n{self.points} PTS | {positions_string}| {ip_or_speed} {icon_string}")
        print(self.points_breakdown.breakdown_str)
        print(" | ".join([f"{co}:{round(pct * 100, 2)}%" for index, (co, pct) in enumerate(self.command_out_accuracies.items()) if index < 7]) )
        print(self.chart.accuracy_breakdown_str)

        # COMMAND AND OUTS
        accuracy_suffix = f'**{round(self.chart.command_out_accuracy_weight * 100,2)}%' if self.chart.command_out_accuracy_weight != 1.0 else ''
        is_curated_chart = self.command_out_selection and self.selected_command_outs == self.command_out_selection.command_outs_concat
        selection_suffix = f'(CURATED: {self.command_out_selection.key})' if is_curated_chart else ''
        print(f"\n{self.chart.command} {self.command_type.upper()} {self.chart.outs_full} OUTS {accuracy_suffix} {selection_suffix}")

        chart_tbl = PrettyTable(field_names=[col.value + ('*' if col in self.chart.chart_categories_adjusted else '') for col in self.chart.categories_list])
        chart_tbl.add_row(self.chart.ranges_list)

        print("\nCHART")
        print(chart_tbl)

        stat_categories_dict = {
            'G': 'G',
            'BA': 'batting_avg',
            'OBP': 'onbase_perc',
            'SLG': 'slugging_perc',
            'OPS': 'onbase_plus_slugging',
            'OPS+': 'onbase_plus_slugging_plus',
            'wRC+': 'wRcPlus',
            'PA': 'PA',
            'AB': 'AB',
            'H': 'H',
            '1B': '1B',
            '2B': '2B',
            '3B': '3B',
            'HR': 'HR',
            'BB': 'BB',
            'SO': 'SO',
            'FB': 'FB',
            'GB': 'GB',
            'PU': 'PU',
            'SF': 'SF',
            'SH': 'SH',
            'IBB': 'IBB',
        }
        if self.is_pitcher:
            stat_categories_dict['IP'] = 'IP'
            stat_categories_dict['ERA'] = 'earned_run_avg'
            stat_categories_dict.pop('OPS+', None)
        else:
            stat_categories_dict['SB'] = 'SB'
            if self.stats_period.first_year >= 2026:
                stat_categories_dict.pop('OPS+', None)
        statline_tbl = PrettyTable(field_names=[' '] + list(stat_categories_dict.keys()))
        final_dict = {
            'projected': [],
            'stats_for_card': [],
        }
        all_numeric_value_lists = []
        for source in final_dict.keys():
            source_dict = getattr(self, source)
            src_value_name = source.replace('stats_for_card', 'real').replace('projected', 'proj').upper()
            values = [src_value_name]
            numeric_values = []
            for key in stat_categories_dict.values():
                
                stat_raw = source_dict.get(key, None) 
                if stat_raw is None:
                    stat_str = '-'
                else:
                    stat_str = self._stat_formatted(category=key, value=stat_raw)
                values.append(stat_str)
                numeric_values.append(stat_raw)
            final_dict[source] = values
            all_numeric_value_lists.append(numeric_values)
        
        # ADD ROWS
        for source, values in final_dict.items():
            statline_tbl.add_row(values, divider=source == 'stats_for_card')
        
        # ADD DIFFS ROW
        cleaned_diffs: list[str] = ['DIFF']
        projections_showdown = all_numeric_value_lists[0]
        real_life = all_numeric_value_lists[1]
        for index, key in enumerate(stat_categories_dict.values()):
            if key in ['SB', 'IP', 'ERA'] or (key in ['onbase_plus_slugging_plus'] and self.is_pitcher):
                cleaned_diffs.append('-')
                continue
            try:
                diff_value = projections_showdown[index] - real_life[index]
                diff_value_str = self._stat_formatted(category=key, value=diff_value)
                cleaned_diffs.append(diff_value_str)
            except Exception as e:
                cleaned_diffs.append('-')

        statline_tbl.add_row(cleaned_diffs)

        print('\nPROJECTED STATS')
        print(statline_tbl)

        for warning in self.warnings:
            print(f"** {warning}")

    def _calculate_real_vs_projected_stats(self) -> list[RealVsProjectedStat]:
        """Compares projected stats to real stats for each category.

        Args:
          None

        Returns:
          List of RealVsProjectedStats
        """

        if self.projected is None or len(self.projected) == 0 or self.stats_for_card is None or len(self.stats_for_card) == 0:
            return None

        final_player_data: list[RealVsProjectedStat] = []

        # ERA / WHIP (pitchers only) — added first so they appear at the top
        projected_by_alias: dict[str, float | None] = {}
        if self.is_pitcher and self.projected:
            _pa   = float(self.projected.get('PA') or 650.0)
            _so   = float(self.projected.get('SO') or 0)
            _pu   = float(self.projected.get('PU') or 0)
            _gb   = float(self.projected.get('GB') or 0)
            _fb   = float(self.projected.get('FB') or 0)
            _bb   = float(self.projected.get('BB') or 0)
            _h1b  = float(self.projected.get('1B') or 0)  # includes 1B+
            _h2b  = float(self.projected.get('2B') or 0)
            _h3b  = float(self.projected.get('3B') or 0)
            _hr   = float(self.projected.get('HR') or 0)
            _h    = _h1b + _h2b + _h3b + _hr
            _outs = _so + _pu + _gb + _fb

            # The chart's walks include HBP (see `_clean_stats`), which WHIP leaves out, so take the
            # pitcher's real HBP rate back out of the projected walks for WHIP.
            _real_pa  = float(self.stats_for_card.get('PA') or 0)
            _hbp_rate = float(self.stats_for_card.get('HBP') or 0) / _real_pa if _real_pa > 0 else 0.0

            # Innings count every out, not just the one ending each plate appearance (double plays,
            # caught stealing, pickoffs, outs on the bases): ~5% more outs per PA-ending out. Use the
            # pitcher's real ratio, falling back to that average when IP isn't known.
            _outs_per_pa_out = 1.05
            _real_ip = self.stats_for_card.get('IP', None)
            _real_pa_outs = _real_pa - float(self.stats_for_card.get('H') or 0) - float(self.stats_for_card.get('BB') or 0)
            if _real_ip not in (None, '') and _real_pa_outs > 0:
                _real_outs = total_ip_for_calculations(float(_real_ip)) * 3
                if _real_outs > 0:
                    _outs_per_pa_out = min(max(_real_outs / _real_pa_outs, 1.0), 1.15)

            if _outs > 0 and _pa > 0:
                _bf_per_9    = 27.0 * _pa / (_outs * _outs_per_pa_out)
                _runs_per_pa = (_bb * 0.30 + _h1b * 0.46 + _h2b * 0.76 + _h3b * 1.04 + _hr * 1.42 - _outs * 0.09) / _pa
                projected_by_alias['ERA']  = round(max(0.0, _runs_per_pa * _bf_per_9), 2)
                projected_by_alias['WHIP'] = round((_h + max(_bb - _hbp_rate * _pa, 0.0)) / _pa * _bf_per_9 / 9, 2)
                projected_by_alias['K/9']  = round(_so / _pa * _bf_per_9, 2)

            for alias, stat_key in [('ERA', 'earned_run_avg'), ('WHIP', 'whip'), ('K/9', 'strikeouts_per_nine')]:
                stat_raw = self.stats_for_card.get(stat_key, None)
                if stat_raw is None or str(stat_raw) == '':
                    continue
                proj = projected_by_alias.get(alias)
                diff = round(proj - float(stat_raw), 2) if proj is not None else None
                final_player_data.append(RealVsProjectedStat(stat=alias, real=stat_raw, projected=proj, diff=diff, precision=2 if proj is not None else None))

        # SLASH LINE
        slash_categories = [('batting_avg', 'BA'),('onbase_perc', 'OBP'),('slugging_perc', 'SLG'),('onbase_plus_slugging', 'OPS'), ('onbase_plus_slugging_plus', 'OPS+'), ('wRcPlus', 'wRC+')]
        for key, cleaned_category in slash_categories:
            if self.is_pitcher and cleaned_category in ['OPS+', 'wRC+']:
                continue
            if self.is_hitter and cleaned_category in ['wRC+'] and self.stats_period.first_year < 2026:
                continue
            if self.is_hitter and cleaned_category in ['OPS+'] and self.stats_period.first_year >= 2026:
                continue
            precision = None if cleaned_category == 'OPS+' else 3
            actual_raw = self.stats_for_card.get(key, None)
            actual = round(float(actual_raw), precision) if actual_raw is not None and precision else int(actual_raw) if actual_raw is not None else None
            in_game = None if self.projected.get(key, None) is None else ( round(float(self.projected.get(key, 0)), precision) if precision else int(self.projected.get(key, 0)) )
            if actual is None and in_game is None:
                continue
            table_row = RealVsProjectedStat(
                stat=cleaned_category,
                real=actual,
                projected=in_game,
                diff=round(in_game - actual, precision) if in_game is not None and actual is not None else None,
                precision=precision,
                is_real_estimated=self.is_stats_estimate
            )
            final_player_data.append(table_row)

        # GAMES/IP
        final_player_data.append(RealVsProjectedStat(stat='G', real=self.stats_for_card.get('G', 0)))
        games_started_raw = self.stats_for_card.get('GS', None)
        games_started = int(float(games_started_raw)) if games_started_raw not in (None, '') else 0
        if self.is_pitcher and games_started > 0:
            final_player_data.append(RealVsProjectedStat(stat='GS', real=games_started))
        ip_real = self.stats_for_card.get('IP', None)
        if ip_real:
            final_player_data.append(RealVsProjectedStat(stat='IP', real=self.stats_for_card.get('IP', 0)))

        # PLATE APPEARANCES / AB
        real_life_pa = int(self.stats_for_card['PA'])
        real_life_pa_ratio = real_life_pa / self.projected.get('PA', 650.0)
        final_player_data.append(RealVsProjectedStat(stat='PA', real=real_life_pa, projected=real_life_pa, diff=0, is_real_estimated=self.is_stats_estimate or None))
        actual_ab = self.stats_for_card.get('AB', 0)
        bot_ab = round(self.projected.get('AB', 0))
        diff_ab = bot_ab - actual_ab
        final_player_data.append(RealVsProjectedStat(stat='AB', real=actual_ab, projected=bot_ab, diff=diff_ab, is_real_estimated=self.is_stats_estimate or None))

        # ADD EACH RESULT CATEGORY, REAL LIFE # RESULTS, AND PROJECTED IN-GAME # RESULTS
        # EX: [['1B','75','80'],['2B','30','29']]
        result_categories = ['1B','2B','3B','HR','BB','SO','GB','FB','PU','SF']
        chart_categories_adjusted = [c.value for c in self.chart.chart_categories_adjusted]
        for key in result_categories:
            in_game = int(round(self.projected.get(key, 0)) * real_life_pa_ratio)
            actual = int(self.stats_for_card.get(key, 0))
            is_real_estimated = True if ( (self.is_stats_estimate if key in ['2B','3B'] else False) or key in ['GB', 'FB', 'PU'] ) else None
            is_projected_correction=True if key in chart_categories_adjusted else None
            final_player_data.append( 
                RealVsProjectedStat(stat=key, real=actual, projected=in_game, diff=in_game - actual, is_real_estimated=is_real_estimated, is_projected_correction=is_projected_correction)
            )
        
        # NON COMPARABLE STATS
        category_dict = {'bWAR': 'bWAR', 'fWAR': 'fWAR'} if self.is_pitcher else {'SB': 'SB', 'SPRINT SPEED': 'sprint_speed', 'dWAR': 'dWAR', 'bWAR': 'bWAR', 'fWAR': 'fWAR'}
        rounded_metrics_list = ['SB']
        for alias, key in category_dict.items():
            if alias in projected_by_alias:  # ERA/WHIP already added at top
                continue
            if key not in self.stats_for_card.keys():
                continue

            stat_raw = self.stats_for_card.get(key, None)
            if stat_raw is None:
                continue

            stat_raw = 0 if str(stat_raw) == '' else stat_raw
            stat_cleaned = int(stat_raw) if key in rounded_metrics_list else stat_raw
            final_player_data.append( RealVsProjectedStat(stat=alias, real=stat_cleaned) )

        # DEFENSE (IF APPLICABLE)
        for position, metric_and_value_dict in self.positions_and_real_life_ratings.items():
            for metric, value in metric_and_value_dict.items():
                final_player_data.append( RealVsProjectedStat(stat=f'{metric.value.upper()}-{position.value}', real=value) )

        return final_player_data

    def _player_metadata_summary_text(self, is_horizontal:bool=False, return_as_list:bool=False, remove_space_defense:bool=False) -> str | list:
        """Creates a multi line string with all player metadata for card output.

        Args:
          is_horizontal: Optional boolean for horizontally formatted text (04/05)
          return_as_list: Boolean for return type

        Returns:
          String/list of output text for player info + stats
        """
        positions_string = self.positions_and_defense_as_string(is_horizontal=is_horizontal, remove_space=remove_space_defense, is_extra_padding=remove_space_defense)

        ip = f'IP {self.ip}' if self.set.is_after_03 else f'{self.ip} IP'
        speed = f'SPD {self.speed.speed}' if self.set.is_showdown_bot else self.speed.full_string
        ip_or_speed = speed if self.is_hitter else ip
        if is_horizontal:
            if return_as_list:
                final_text = [
                    f'{self.points} PT.',
                    positions_string if self.is_pitcher else speed,
                    self.hand.visual(self.is_pitcher),
                    (ip if self.is_pitcher else positions_string),
                ]
            else:
                spacing_between_hand_and_final_item = '  ' if self.set.is_04_05 and self.is_hitter and len(positions_string) > 13 and len(self.icons) > 0 else '   '
                final_text = '{points} PT.   {item2}   {hand}{spacing_between_hand_and_final_item}{item4}'.format(
                    points=self.points,
                    item2=positions_string if self.is_pitcher else speed,
                    hand=self.hand.visual(self.is_pitcher),
                    spacing_between_hand_and_final_item=spacing_between_hand_and_final_item,
                    item4=ip if self.is_pitcher else positions_string
                )
        else:

            final_text = """\
            {line1}
            {hand}
            {line3}
            {points} PT.
            """.format(
                line1=positions_string if self.is_pitcher else ip_or_speed,
                hand=self.hand.visual(self.is_pitcher),
                line3=ip_or_speed if self.is_pitcher else positions_string,
                points=self.points
            )
        final_text = final_text.upper() if self.set.is_metadata_text_uppercased else final_text
        return final_text

    def positions_and_defense_as_string(self, is_horizontal:bool=False, remove_space:bool=False, is_extra_padding:bool=False) -> str:
        """Creates a single line string with positions and defense.

        Args:
          is_horizontal: Optional boolean for horizontally formatted text (04/05)
          remove_space: Optional boolean for removing space between positions and defense
          is_extra_padding: Optional boolean for adding extra padding between positions

        Returns:
          String of output text for player's defensive stats
        """
        positions_string = ''
        position_num = 1
        dh_string = self.set.dh_string

        if self.positions_and_defense_for_visuals == {}:
            # THE PLAYER IS A DH
            positions_string = dh_string
        else:
            for position,fielding in self.positions_and_defense_for_visuals.items():
                if self.is_pitcher:
                    positions_string += position
                elif position == 'DH':
                    positions_string += dh_string
                else:
                    is_last_element = position_num == len(self.positions_and_defense_for_visuals.keys())
                    positions_separator = f' {" " if is_extra_padding else ""}' if is_horizontal else '\n'
                    fielding_plus = "" if fielding < 0 else "+"
                    space = "" if remove_space else " "
                    positions_string += f'{position}{space}{fielding_plus}{fielding}{"" if is_last_element else positions_separator}'
                position_num += 1
        
        return positions_string

    def trend_line_data(self) -> TrendDatapoint:
        """Provides data needed to populate the trend line shown on the showdownbot.com webpage.
        Includes additional metadata that's shown in the tooltip.

        Args:
          None

        Returns:
          Dictionary with keys for each category and values for the trend line.
        """
        start_date = self.stats_period.start_date.strftime('%Y-%m-%d') if self.stats_period.start_date else self.year
        end_date = self.stats_period.end_date.strftime('%Y-%m-%d') if self.stats_period.end_date else self.year

        trend_datapoint = TrendDatapoint(
            start_date=start_date,
            end_date=end_date,
            team=self.team.value,
            points=self.points,
            command_type=self.command_type.lower(),
            command=self.chart.command,
            outs=self.chart.outs_full,
            year=self.year,
            color=self.radar_chart_color(),
            shOPS_plus=self.projected.get('onbase_plus_slugging_plus', 'N/A'),
            doubles=self.chart.ranges.get('2B', '-'),
        )

        match self.player_sub_type:
            case PlayerSubType.STARTING_PITCHER | PlayerSubType.RELIEF_PITCHER:
                trend_datapoint.ip = self.ip
                trend_datapoint.so = self.chart.ranges.get('SO', '-')
            case PlayerSubType.POSITION_PLAYER:
                trend_datapoint.hr = self.chart.ranges.get('HR', '-')
                trend_datapoint.speed = f"{self.speed.letter.value} ({self.speed.speed})"
                trend_datapoint.defense = self.positions_and_defense_string

        return trend_datapoint

    def radar_chart_labels_as_values(self) -> tuple[list[str], list[float]]:
        """Defines the labels and values used in the radar chart shown on the front end.

        Args:
          None

        Returns:
          Tuples of lists, one label and one value
        """
        # RETURN NONE FOR EMPTY OBJECT
        if self.pct_rank == {}:
            return None, None

        # DEFINE LABEL CATEGORIES
        all_labels_pitcher = {
            'batting_avg': 'BAa', 
            'onbase_perc': 'OBPa',
            'slugging_perc': 'SLGa',  
            'onbase_plus_slugging': 'OPSa', 
            'ip': 'IP',
        }
        all_labels_hitter = {
            'batting_avg': 'BA', 
            'onbase_perc': 'OBP', 
            'slugging_perc': 'SLG',
            'onbase_plus_slugging': 'OPS', 
            'speed': 'SPD',
            'C': 'DEF-C',
            'CA': 'DEF-CA',
            '1B': 'DEF-1B',
            '2B': 'DEF-2B',
            '3B': 'DEF-3B',
            'SS': 'DEF-SS',
            'LF/RF': 'DEF-LF/RF',
            'CF': 'DEF-CF',
            'OF': 'DEF-OF',
        }
        all_labels = all_labels_pitcher if self.is_pitcher else all_labels_hitter

        labels: list[str] = []
        values: list[float] = []
        for category, label in all_labels.items():
            if category in self.pct_rank.keys():
                percentile_value = self.pct_rank[category]
                labels.append(label)
                values.append(round(percentile_value * 100, 1))

        return labels, values

    def radar_chart_color(self) -> str:
        """RGB color scheme for the player's team, used for the inside of the radar chart.

        Args:
          None

        Returns:
          String with RGB codes (ex: "rgba(255, 50, 25, 1.0)")
        """

        tm_colors = self._team_color_rgbs(is_secondary_color=self.team.use_secondary_color_for_graphs, ignore_team_overrides=True)

        return f'rgb({tm_colors[0]}, {tm_colors[1]}, {tm_colors[2]})'

    def _format_slash_pct(self, value:float) -> str:
        """Converts a float value into a rounded decimal string without the leading 0.

        Args:
          value: Float value to be converted.

        Returns:
          Formatted string version of slashline percentage.
        
        """
        return str(round(value,3)).replace('0.','.')


# ------------------------------------------------------------------------
# CARD IMAGE COMPONENTS
# ------------------------------------------------------------------------

    def generate_card_image(self, show:bool=False, img_name_prefix:str='', img_name_suffix:str='') -> None:
        """Generates a 1500/2100 (larger if bordered) card image mocking what a real MLB Showdown card
        would look like for the player output. Final image is dumped to mlb_showdown_bot/output folder.

        Args:
            show: Boolean flag for whether to open the final image after creation.
            img_name_prefix: Optional prefix added to the image name.
            img_name_suffix: Optional suffix added to the image name.

        Returns:
          None
        """

        start_time = datetime.now()

        # CHECK IF IMAGE EXISTS ALREADY IN CACHE
        cached_img_link = self.cached_img_link()
        if cached_img_link:
            # LOAD DIRECTLY FROM GOOGLE DRIVE
            response = requests.get(cached_img_link)
            card_image = Image.open(BytesIO(response.content))
            self.save_image(image=card_image, start_time=start_time, show=show, img_name_prefix=img_name_prefix, img_name_suffix=img_name_suffix)
            return

        # TWO-WAY CARDS: THE HITTING SIDE OWNS THE IMAGE, SO THE PITCHING SIDE TAKES ITS STYLE (EX: A CLIENT
        # RESTYLING ONLY THE TOP-LEVEL CARD WOULD OTHERWISE LEAVE THE PITCHER'S HALF IN ITS OLD PARALLEL)
        if self.has_two_way_layout:
            self.two_way.image.copy_style_from(self.image)
            self.two_way.stats_period.disable_display_text_on_card = self.stats_period.disable_display_text_on_card

        # CHECK FOR SPECIAL EDITION
        self._update_special_edition()

        # TWO-WAY CARDS (BOTH ROLES ON ONE IMAGE) HAVE THEIR OWN LAYOUT PER SET
        if self.has_two_way_layout:
            from .two_way_image import TwoWayCardImage
            self.two_way._update_special_edition()
            card_image = TwoWayCardImage(hitter=self, pitcher=self.two_way).render()
            self._finalize_and_save_card_image(card_image=card_image, start_time=start_time, show=show, img_name_prefix=img_name_prefix, img_name_suffix=img_name_suffix)
            return
        
        # BACKGROUND IMAGE
        card_image = self._background_image()
        
        # PLAYER IMAGE
        # RELEASED ONLY AFTER THE LOOP: THE SAME LAYER OBJECT CAN APPEAR MORE THAN ONCE (EX: ELLIPSES)
        player_image_layers = self._player_image_layers()
        for layer in player_image_layers:
            card_image.paste(layer.image, layer.xy, layer.image)
        self._release_images(*[layer.image for layer in player_image_layers])
        del player_image_layers

        # ADD HOLIDAY THEME
        holiday_image = self._holiday_image()
        if holiday_image:
            card_image.paste(holiday_image,self._coordinates_adjusted_for_bordering(coordinates=(0,0)),holiday_image)
            self._release_images(holiday_image)

        # LOAD SHOWDOWN TEMPLATE
        showdown_template_frame_image = self._template_image()
        card_image.paste(showdown_template_frame_image,(0,0),showdown_template_frame_image)
        self._release_images(showdown_template_frame_image)

        # CREATE NAME TEXT. BREAKOUT 00/01 SKIPS IT, THE NAME IN THE BACKDROP TAKES ITS PLACE
        if not self.has_breakout_backdrop_name_and_logo:
            name_text, color = self._player_name_text_image()
            name_image_component = TemplateImageComponent.PLAYER_NAME
            name_paste_location = self.set.template_component_paste_coordinates(component=name_image_component, special_edition=self.image.special_edition)
            if self.set == Set._2000 and not self.set.is_special_edition_name_styling(self.image.special_edition):
                name_paste_location = (name_paste_location[0] + self.image.parallel.name_x_shift_2000, name_paste_location[1])
            is_special_style = self.set.is_special_edition_name_styling(self.image.special_edition)
            if self.set.is_00_01 and not is_special_style and self.image.parallel != ImageParallel.BOOSTER: # BOOSTER'S NAME IS SEE-THROUGH, A SHADOW WOULD SHOW THROUGH IT
                # ADD BACKGROUND BLUR EFFECT FOR 2001 CARDS
                name_text_blurred = name_text.filter(ImageFilter.BLUR)
                shadow_paste_coordinates = (name_paste_location[0] + 6, name_paste_location[1] + 6)
                card_image.paste(colors.BLACK, self._coordinates_adjusted_for_bordering(shadow_paste_coordinates), name_text_blurred)
                self._release_images(name_text_blurred)
            card_image.paste(color, self._coordinates_adjusted_for_bordering(name_paste_location),  name_text)
            self._release_images(name_text)

        # ADD TEAM LOGO
        is_2000_logo_override = self.image.edition.has_additional_logo_00_01 \
                                    and self.set == Set._2000 \
                                    and self.image.special_edition not in [SpecialEdition.ASG_2024, SpecialEdition.ASG_2025, SpecialEdition.ASG_2026]
        is_logo_handled_by_different_component = self.image.special_edition == SpecialEdition.WBC and self.set.is_00_01
        disable_team_logo = self.image.hide_team_logo or is_2000_logo_override or is_logo_handled_by_different_component or self.has_breakout_backdrop_name_and_logo
        if not disable_team_logo:
            team_logo, team_logo_coords = self._team_logo_image()
            card_image.paste(team_logo, self._coordinates_adjusted_for_bordering(team_logo_coords), team_logo)
            self._release_images(team_logo)

        # ADDITIONAL LOGO
        card_image = self._add_additional_logo(image=card_image)

        # METADATA
        metadata_image, color = self._metadata_image()
        metadata_image_x, metadata_image_y = self.set.template_component_paste_coordinates(TemplateImageComponent.METADATA)
        if len(self.icons) > 4 and self.set in [Set._2004, Set._2005] and self.is_hitter:
            metadata_image_x += -10
        metadata_paste_coordinates = self._coordinates_adjusted_for_bordering((metadata_image_x, metadata_image_y))
        card_image.paste(color, metadata_paste_coordinates, metadata_image)
        self._release_images(metadata_image)

        # CHART
        chart_image, color = self._chart_image()
        chart_cords = self.set.template_component_paste_coordinates(TemplateImageComponent.CHART, player_type=self.player_type)
        card_image.paste(color, self._coordinates_adjusted_for_bordering(chart_cords), chart_image)
        self._release_images(chart_image)

        # STYLE (IF APPLICABLE)
        if self.set.is_showdown_bot:
            style_img = self._style_image()
            style_coordinates = self._coordinates_adjusted_for_bordering(self.set.template_component_paste_coordinates(TemplateImageComponent.STYLE))
            card_image.paste(style_img, style_coordinates, style_img)
            self._release_images(style_img)
        
        # ICONS
        card_image = self._add_icons_to_image(card_image)

        # SET
        set_image = self._set_and_year_image()
        card_image.paste(set_image, self._coordinates_adjusted_for_bordering((0,0)), set_image)
        self._release_images(set_image)

        # YEAR CONTAINER
        year_container = self._year_container_layer()
        if year_container:
            year_container_img, paste_location = year_container
            card_image.paste(year_container_img, self._coordinates_adjusted_for_bordering(paste_location), year_container_img)
            self._release_images(year_container_img)

        # SPLIT/DATE RANGE
        if self.stats_period.show_text_on_card_image:
            split_image = self._stats_period_type_text_img()
            paste_coordinates = self.set.template_component_paste_coordinates(component=TemplateImageComponent.SPLIT, is_multi_year=self.stats_period.is_multi_year, is_full_career=self.stats_period.is_full_career)
            card_image.paste(split_image, self._coordinates_adjusted_for_bordering(paste_coordinates), split_image)
            self._release_images(split_image)

        # STAT HIGHLIGHTS
        if self.image.shows_stat_highlights:
            stat_highlights_img, paste_coordinates = self._stat_highlights_image()
            card_image.paste(stat_highlights_img, self._coordinates_adjusted_for_bordering(paste_coordinates), stat_highlights_img)
            self._release_images(stat_highlights_img)

        # EXPANSION
        expansion = self._expansion_layer()
        if expansion:
            expansion_image, expansion_location = expansion
            card_image.paste(expansion_image, self._coordinates_adjusted_for_bordering(expansion_location), expansion_image)
            self._release_images(expansion_image)

        self._finalize_and_save_card_image(card_image=card_image, start_time=start_time, show=show, img_name_prefix=img_name_prefix, img_name_suffix=img_name_suffix)

    def _update_special_edition(self) -> None:
        """Resolve the image's special edition (ex: ASG year art, 04/05 Super Season) from the card's context."""
        self.image.update_special_edition(
            has_nationality=self.nationality.is_populated, 
            has_wbc_info=self.wbc_team and self.wbc_team != WBCTeam.NONE and self.wbc_year and self.image.edition == Edition.WBC,
            enable_cooperstown_special_edition=self.set.enable_cooperstown_special_edition, 
            year=str(self.stats_period.last_year or self.year), 
            is_04_05=self.set.is_04_05
        )

    def _finalize_and_save_card_image(self, card_image:Image.Image, start_time:datetime, show:bool=False, img_name_prefix:str='', img_name_suffix:str='') -> None:
        """Crop a fully composed card image to its final size, apply image-wide parallels, and save it.

        Args:
          card_image: Composed card at the card's canvas size (bordered or not).
          start_time: When image generation started, used for load time.
          show: Boolean flag for whether to open the final image after creation.
          img_name_prefix: Optional prefix added to the image name.
          img_name_suffix: Optional suffix added to the image name.
        """

        # CROP TO 63mmx88mm or bordered
        final_size = self.set.card_size_bordered_final if self.image.is_bordered else self.set.card_size_final
        card_image = self._center_and_crop(card_image,final_size)

        # MAKE IMAGE BLACK AND WHITE IF PARALLEL IS SELECTED
        if self.image.parallel == ImageParallel.BLACK_AND_WHITE:
            card_image = self._change_image_saturation(image=card_image, saturation=0.05)

        if self.image.error:
            print(self.name, self.year, self.image.error)

        self.save_image(image=card_image, start_time=start_time, show=show, img_name_prefix=img_name_prefix, img_name_suffix=img_name_suffix)

    def _background_image(self, include_2000_name_container:bool=True) -> Image.Image:
        """Loads background image for card. Either loads from upload, url, or default
           background.

        Args:
          include_2000_name_container: Add the 2000 set's name container (two-way cards put the name elsewhere).

        Returns:
          PIL image object for the player background.
        """

        is_00_01_set = self.set.is_00_01        
        dark_mode_suffix = '-DARK' if self.image.is_dark_mode and self.set.is_showdown_bot else ''
        def_bg_template = 'OG' if self.set.is_00_01 else f"BALLPARK"
        default_image_path = self._template_img_path(f'Default Background - {def_bg_template}{dark_mode_suffix}')
        
        # CHECK FOR CUSTOM LOCAL IMAGE ASSET (EX: NATIONALITY, ASG)
        custom_image_path: str = None
        background_image: Image.Image = None
        match self.image.special_edition:
            case SpecialEdition.NATIONALITY:
                custom_image_path = os.path.join(os.path.dirname(__file__), 'countries', 'backgrounds', f"{self.nationality.value}.png")
            case SpecialEdition.WBC:
                wbc_specific_nationality = os.path.join(os.path.dirname(__file__), 'countries', 'wbc', 'backgrounds', f"{self.wbc_team.nationality.value}.png")
                if os.path.exists(wbc_specific_nationality):
                    custom_image_path = wbc_specific_nationality
                else:
                    custom_image_path = os.path.join(os.path.dirname(__file__), 'countries', 'backgrounds', f"{self.wbc_team.nationality.value}.png")
            case SpecialEdition.ASG_2023 | SpecialEdition.ASG_2025:
                custom_image_path = self._card_art_path(f"ASG-{str(self.year)}-BG-{self.league}")
            case SpecialEdition.ASG_2024 | SpecialEdition.ASG_2026: # MULTI-LAYER BACKGROUNDS

                match self.image.special_edition:
                    case SpecialEdition.ASG_2024:
                        asg_img_asset_paths_dict = {
                            PlayerImageComponent.CUSTOM_BACKGROUND: self._card_art_path(f'ASG-2024-BG-{self.league}'),
                            PlayerImageComponent.CUSTOM_FOREGROUND: self._card_art_path(f'ASG-2024-BOTTOM-COLOR'),
                            PlayerImageComponent.CUSTOM_FOREGROUND_1: self._card_art_path(f'ASG-2024-TEXAS-TEXT'),
                            PlayerImageComponent.CUSTOM_FOREGROUND_2: self._card_art_path(f'ASG-2024-BAR-1'),
                            PlayerImageComponent.CUSTOM_FOREGROUND_3: self._card_art_path(f'ASG-2024-BAR-2'),
                            PlayerImageComponent.CUSTOM_FOREGROUND_4: self._card_art_path(f'ASG-2024-STAR'),
                        }
                    case SpecialEdition.ASG_2026:
                        asg_img_asset_paths_dict = {
                            PlayerImageComponent.CUSTOM_BACKGROUND: self._card_art_path(f'ASG-2026-BG'),
                            PlayerImageComponent.CUSTOM_FOREGROUND: self._card_art_path(f'ASG-2026-BG-1-BRICK'),
                            PlayerImageComponent.CUSTOM_FOREGROUND_1: self._card_art_path(f'ASG-2026-BG-2-TEAM-DOTS'),
                            PlayerImageComponent.CUSTOM_FOREGROUND_2: self._card_art_path(f'ASG-2026-BG-3-BOLT'),
                        }
                    case _:
                        asg_img_asset_paths_dict = {}
                # ONLY LOAD IF THE USER UPLOADED AN IMAGE
                if self.image.source.type.is_user_generated:
                    for component, path in asg_img_asset_paths_dict.items():
                        
                        # ASSIGN FIRST IMAGE AS BACKGROUND
                        if component == PlayerImageComponent.CUSTOM_BACKGROUND:
                            background_image = Image.open(path)
                            continue

                        # ADD TO EXISTING BG
                        image = Image.open(path)
                        image = self._apply_image_component_style_adjustments(image=image, component=component)
                        background_image.paste(image, (0,0), image)

        # CUSTOM BACKGROUND 
        if custom_image_path:
            try:
                background_image = Image.open(custom_image_path)
            except:
                background_image = None

        # CROP IMAGE
        if background_image:
            crop_size = self.set.card_size_bordered if self.image.special_edition.has_full_bleed_background and self.image.is_bordered else self.set.card_size
            if background_image.size != crop_size:
                background_image = self._img_crop(background_image, crop_size)
        
        # 2000/2001: CREATE TEAM LOGO BACKGROUND IMAGE
        if background_image is None and is_00_01_set:
            background_image = self.team_background_image()

        # DEFAULT IMAGE
        if background_image is None:
            background_image = Image.open(default_image_path)

        has_border_already = background_image.size == self.set.card_size_bordered

        # IF 2000, ADD NAME CONTAINER
        if include_2000_name_container and self.set == Set._2000 and not self.image.special_edition.hide_2000_player_name and not self.image.parallel.hides_name_container_2000:
            name_container = self._2000_player_name_container_image()
            background_image.paste(name_container, (0,0), name_container)

        if self.image.parallel.is_team_background_black_and_white:
            background_image = self._change_image_saturation(image=background_image, saturation=0.10)
        
        if self.image.is_bordered and not has_border_already:
            # USE WHITE OR BLACK
            border_color = colors.BLACK if self.image.is_dark_mode else colors.WHITE
            if self.image.special_edition == SpecialEdition.NATIONALITY and self.nationality and self.nationality != Nationality.NONE:
                border_color = self.nationality.primary_color
            if self.image.special_edition == SpecialEdition.WBC and self.wbc_team:
                border_color = self.wbc_team.nationality.primary_color
            image_border = Image.new('RGBA', self.set.card_size_bordered, color=border_color)
            image_border.paste(background_image.convert("RGBA"),(self.set.card_border_padding,self.set.card_border_padding),background_image.convert("RGBA"))
            background_image = image_border

        return background_image

    def team_background_image(self) -> Image.Image:
        """Create team background image dynamically for 2000/2001 sets
        
        Args:
          None
        
        Returns:
          PIL Image for team background art.
        """
        
        is_2001_set = self.set == Set._2001
        is_wbc_special_edition = (self.set.is_00_01 and self.image.special_edition == SpecialEdition.WBC)

        image_size = self.set.card_size_bordered if self.image.is_bordered else self.set.card_size
        team_override = self.team_override_for_images
        background_color = (60,60,60,255) if self.image.is_dark_mode else self._team_color_rgbs(is_secondary_color=self.image.use_secondary_color, team_override=team_override)
        team_colors = [self._team_color_rgbs(is_secondary_color=is_secondary, team_override=team_override) for is_secondary in [False, True]]
        team_background_image = self._gradient_img(size=image_size, colors=team_colors) if self.image.is_multi_colored or is_wbc_special_edition else Image.new('RGB', image_size, color=background_color)
        
        # ADD 2001 SET ADDITIONS
        if is_2001_set or is_wbc_special_edition:

            if not is_wbc_special_edition:
                # BLACK OVERLAY
                color_overlay_image = Image.new('RGBA', image_size, color=colors.BLACK)
                opacity_rgb = int(255 * 0.25)
                color_overlay_image.putalpha(opacity_rgb)
                team_background_image.paste(color_overlay_image, (0,0), color_overlay_image)

            # ADD LINES
            line_colors = ['BLACK','WHITE']
            for color in line_colors:
                image_path = self._card_art_path(f"2001-{color}-LINES")
                color_image = Image.open(image_path)
                if color_image.size != image_size:
                    color_image = self._img_crop(color_image, image_size)
                team_background_image.paste(color_image, (0,0), color_image)

        # ADD TEAM LOGO
        team_logo_image, paste_location = self.team_logo_for_background(team_override=team_override)
        team_background_image.paste(team_logo_image, paste_location, team_logo_image)

        return team_background_image
        
    def _team_logo_image(self, ignore_dynamic_elements:bool=False, size:tuple[int,int]=None, rotation:int=0, force_use_alternate:bool=False) -> tuple[Image.Image, tuple[int,int]]:
        """Generates a new PIL image object with logo of player team.

        Args:
          ignore_dynamic_elements: Ignore Super Season, Cooperstown Year, Rookie Season overrides.
          size: Tuple of ints used for sizing the team logo. If no size is provided, method will use set defaults.
          rotation: Degrees of rotation. If no rotation is provided, method will use set defaults.
          force_use_alternate: Use alternate logo, for cases where there are 2 different logos in the image (ex: 00 ATL)

        Returns:
          Tuple:
            - PIL image object with team logo.
            - Coordinates for pasting team logo.
        """

        def adjusted_paste_coords(coords: tuple[int,int]) -> tuple[int,int]:

            # MOVE LOGO UP IF CLASSIC/EXPANDED AND NAME TEXT + ICONS WOULD OVERLAP IT
            if self.set.is_showdown_bot and self._name_and_icons_end_x() >= coords[0]:
                
                match self.image.edition:
                    case Edition.ROOKIE_SEASON: adjustment = (0, -70)
                    case Edition.NATIONALITY: adjustment = (10, -30)
                    case Edition.COOPERSTOWN_COLLECTION: adjustment = (0, -55)
                    case Edition.POSTSEASON: adjustment = (10, -90)
                    case _: adjustment = (0, -60)
                
                return (coords[0] + adjustment[0], coords[1] + adjustment[1])
            
            return coords

        # SETUP IMAGE METADATA
        is_alternate = self.use_alternate_logo or force_use_alternate
        logo_name = self.team.logo_name(year=self.median_year, is_alternate=is_alternate, set=self.set.value, is_dark=self.image.is_dark_mode)
        logo_size = self.set.template_component_size(TemplateImageComponent.TEAM_LOGO)
        logo_rotation = rotation if rotation else (10 if self.set == Set._2002 and self.image.edition.rotate_team_logo_2002 and not ignore_dynamic_elements else 0 )
        logo_paste_coordinates = self.set.template_component_paste_coordinates(TemplateImageComponent.TEAM_LOGO)
        is_04_05 = self.set.is_04_05
        is_00_01 = self.set.is_00_01
        is_cooperstown = self.image.edition == Edition.COOPERSTOWN_COLLECTION
        is_all_star_game = self.image.edition == Edition.ALL_STAR_GAME
        is_edition_static_logo = self.image.edition in [Edition.ROOKIE_SEASON, Edition.POSTSEASON]
        logo_size_multiplier = 1.0

        # OVERRIDE SIZE/PASTE LOCATION FOR SPECIAL EDITIONS
        if is_00_01 and self.image.special_edition in [SpecialEdition.ASG_2024, SpecialEdition.ASG_2025, SpecialEdition.ASG_2026]:
            # USE 2001 SETTINGS FOR 2000 ASG 2024/2025
            logo_size = Set._2001.template_component_size(TemplateImageComponent.TEAM_LOGO)
            logo_paste_coordinates = Set._2001.template_component_paste_coordinates(TemplateImageComponent.TEAM_LOGO)

        # USE INPUT SIZE IF IT EXISTS
        if size:
            logo_size = size
    
        try:
            if self.image.edition.use_edition_logo_as_team_logo and not is_00_01 and not self.image.special_edition.ignore_edition_based_team_logo:
                # OVERRIDE TEAM LOGO WITH EITHER CC OR ASG
                logo_name = 'CCC' if is_cooperstown else f'ASG-{self.stats_period.last_year or self.year}'
                team_logo_path = self._team_logo_path(name=logo_name)
                is_wide_logo = logo_name in ['ASG-2022', 'ASG-2025', ]
                if is_04_05 and is_cooperstown:
                    logo_size = (330,330)
                    logo_paste_coordinates = self.set.template_component_paste_coordinates(TemplateImageComponent.COOPERSTOWN)
                elif is_wide_logo and is_all_star_game:
                    logo_size = (logo_size[0] + 85, logo_size[1] + 85)
                    match logo_name:
                        case 'ASG-2022':
                            x_movement = -85
                        case 'ASG-2025':
                            x_movement = -65 if self.set in [Set._2003, Set._2004, Set._2005, Set.EXPANDED, Set.CLASSIC] else -45
                    logo_paste_coordinates = (logo_paste_coordinates[0] + x_movement,logo_paste_coordinates[1] - 40)
                elif logo_name == 'ASG-2002' and self.set == Set._2002:
                    logo_paste_coordinates = (logo_paste_coordinates[0] + 50,logo_paste_coordinates[1]-10)
                    logo_size = (logo_size[0] + 110, logo_size[1] + 110)
                elif logo_name == 'ASG-2026' and self.set in [Set._2003, Set._2004, Set._2005, Set.EXPANDED, Set.CLASSIC]:
                    logo_size = (logo_size[0] + 100, logo_size[1] + 100)
                    logo_paste_coordinates = (logo_paste_coordinates[0] - 60, logo_paste_coordinates[1] - 75)
            else:
                # TRY TO LOAD TEAM LOGO FROM FOLDER. LOAD ALTERNATE LOGOS FOR 2004/2005
                logo_name = self.team.logo_name(year=self.median_year, is_alternate=is_alternate, set=self.set.value, is_dark=self.image.is_dark_mode)
                team_logo_path = self._team_logo_path(name=logo_name)
                is_custom_logo = team_logo_path == self._fictional_logo_path(name=logo_name)
                logo_size_multiplier = 1.0 if is_custom_logo else self.team.logo_size_multiplier(year=self.median_year, is_alternate=is_alternate)
                if self.image.special_edition == SpecialEdition.NATIONALITY:
                    team_logo_path = os.path.join(os.path.dirname(__file__), 'countries', 'flags', f'{self.nationality.value}.png')
                    logo_size_multiplier = self.nationality.logo_size_multiplier
                    if self.set.is_showdown_bot:
                        logo_paste_coordinates = (logo_paste_coordinates[0] - 35, logo_paste_coordinates[1] + 10)
                if self.image.special_edition == SpecialEdition.WBC:
                    logo_name = f'{self.wbc_team.value}{self.wbc_team.logo_extension(self.wbc_year)}.png'
                    team_logo_path = os.path.join(os.path.dirname(__file__), 'countries', 'wbc', 'team_logos', logo_name)
                    logo_size_multiplier = self.wbc_team.logo_size_multiplier

            team_logo = Image.open(team_logo_path).convert("RGBA")
            size_adjusted = tuple(int(v * logo_size_multiplier) for v in logo_size)
            if size_adjusted != logo_size:
                pixel_difference = size_adjusted[0] - logo_size[0]
                logo_paste_coordinates = tuple(int(v - (pixel_difference / 2)) for v in logo_paste_coordinates)
                logo_size = size_adjusted
            team_logo = team_logo.resize(size_adjusted, Image.Resampling.LANCZOS)
        except:
            # IF NO IMAGE IS FOUND, DEFAULT TO MLB LOGO
            team_logo = Image.open(self._team_logo_path(name=Team.MLB.logo_name(year=2023))).convert("RGBA")
            team_logo = team_logo.resize(logo_size, Image.Resampling.LANCZOS)

        if self.set.is_team_logo_drop_shadow:
            team_logo = self._add_drop_shadow(image=team_logo)

        # ROTATE LOGO IF APPLICABLE
        if logo_rotation != 0:
            size_original = team_logo.size
            team_logo = team_logo.rotate(logo_rotation, expand=True, resample=Image.BICUBIC)
            size_new = team_logo.size
            if size_original != size_new:
                movement = size_new[0] - size_original[0]
                logo_paste_coordinates = (logo_paste_coordinates[0] - int(movement / 2.0), logo_paste_coordinates[1] - int(movement / 2.0))

        # RETURN STATIC LOGO IF IGNORE_DYNAMIC_ELEMENTS IS ENABLED
        # IGNORES ROOKIE SEASON, SUPER SEASON
        if ignore_dynamic_elements:
            # IF 2004/2005, ADD LIGHT OUTER GLOW
            return team_logo, adjusted_paste_coords(logo_paste_coordinates)
        
        # ADD GLOW FOR 04/05
        if is_04_05:
            team_logo = self._add_outer_glow(image=team_logo, color='white', radius=5, enhancement_factor=0.75)

        # OVERRIDE IF SUPER SEASON
        if self.image.edition == Edition.SUPER_SEASON and not is_00_01:
            team_logo, _ = self._super_season_image()
            logo_paste_coordinates = self.set.template_component_paste_coordinates(TemplateImageComponent.SUPER_SEASON)

        # ADD YEAR TEXT IF COOPERSTOWN OR YEAR TEXT OPTION IF SELECTED
        text_enabled_for_set = ( is_04_05 and (is_cooperstown or self.image.show_year_text) ) or ( self.set.is_showdown_bot and self.image.show_year_text and self.image.edition != Edition.COOPERSTOWN_COLLECTION)
        if text_enabled_for_set and self.image.edition not in [Edition.ROOKIE_SEASON, Edition.SUPER_SEASON]:
            logo_size = team_logo.size
            new_logo = Image.new('RGBA', (logo_size[0] + 300, logo_size[1]))
            new_logo_coords = (150, 0)
            new_logo.paste(team_logo, new_logo_coords)
            font_name = 'BaskervilleBoldItalicBT' if is_cooperstown else 'Helvetica-Neue-LT-Std-97-Black-Condensed-Oblique'
            year_font_path = self._font_path(font_name)
            year_font = ImageFont.truetype(year_font_path, size=87)
            year_font_blurred = ImageFont.truetype(year_font_path, size=90)
            year_abbrev = f"’{self.year[2:4]}" if not self.stats_period.is_multi_year else " "
            year_text_color = "#E6DABD" if is_cooperstown else "#E5E4E2"
            year_text_border_color = colors.BLACK
            
            # CREATE TEXT IMAGES
            year_text = self._text_image(
                text = year_abbrev,
                size = (180,180),
                font = year_font,
                alignment = "center",
                fill = year_text_color,
                has_border = True,
                border_color = year_text_border_color
            )
            year_coords = (0,195) if is_cooperstown else (-10, int(120 * logo_size_multiplier))
            coords_adjusted = adjusted_paste_coords(logo_paste_coordinates)
            adjustment_for_movement = (coords_adjusted[0] - logo_paste_coordinates[0], coords_adjusted[1] - logo_paste_coordinates[1])
            year_coords = (year_coords[0], year_coords[1] - adjustment_for_movement[1])
            if is_cooperstown:
                year_text_blurred = self._text_image(
                    text = year_abbrev,
                    size = (180,180),
                    font = year_font_blurred,
                    alignment = "center",
                    fill = colors.WHITE
                )
                new_logo.paste(colors.BLACK,year_coords,year_text_blurred.filter(ImageFilter.BLUR))
            new_logo.paste(year_text, year_coords, year_text)
            team_logo = new_logo
            logo_paste_coordinates = logo_paste_coordinates if is_cooperstown else (logo_paste_coordinates[0] - 150, logo_paste_coordinates[1])

        # OVERRIDE IF ROOKIE SEASON/POSTSEASON
        if is_edition_static_logo and not is_00_01:
            component = None
            team_logo = None
            match self.image.edition:
                case Edition.ROOKIE_SEASON:
                    component = TemplateImageComponent.ROOKIE_SEASON
                    team_logo = self._rookie_season_image()
                case Edition.POSTSEASON:
                    component = TemplateImageComponent.POSTSEASON
                    team_logo = self._postseason_image()
                case Edition.WBC:
                    component = TemplateImageComponent.WBC
            if component:
                team_logo = self._rookie_season_image() if self.image.edition == Edition.ROOKIE_SEASON else self._postseason_image()
                team_logo = team_logo.rotate(10, resample=Image.BICUBIC) if self.set == Set._2002 else team_logo
                logo_paste_coordinates = self.set.template_component_paste_coordinates(component)

        return team_logo, adjusted_paste_coords(logo_paste_coordinates)

    def team_logo_for_background(self, team_override:Team = None, set_override:Set = None, is_rotation_mirrored:bool = False) -> tuple[Image.Image, tuple[int,int]]:
        """Open and manipulate the team logo used for 2000/2001 team backgrounds.
        
        Args:
          team_override: Optionally use a different team. Used for some special editions like CC.
          set_override: Optionally use a different set's logo style. Used for the Breakout parallel, which uses 2001's on 2000.
          is_rotation_mirrored: Tilt the logo the opposite way (ex: the pitcher half of a two-way card mirrors the hitter half's logo).

        Returns:
          Tuple with:
            PIL Image object with edited team logo.
            Coordinates to paste logo.
        """

        if self.image.special_edition == SpecialEdition.WBC and self.wbc_team and self.wbc_year:
            wbc_logo_image, _ = self._team_logo_image(
                ignore_dynamic_elements=True, 
                force_use_alternate=True, 
                rotation=18,
                size=(600, 600)
            )
            # Apply opacity
            opacity = 0.30
            wbc_logo_image_copy = wbc_logo_image.copy()
            wbc_logo_image_copy.putalpha(int(255 * opacity))
            wbc_logo_image.paste(wbc_logo_image_copy, wbc_logo_image)

            default_image_size = self.set.card_size
            paste_location = self._coordinates_adjusted_for_bordering((-40, -70))
            return wbc_logo_image, paste_location
            

        # DEFINE TEAM AND SET TO USE
        team = team_override if team_override else self.team
        card_set = set_override if set_override else self.set

        # ATTRIBUTES FOR THE LOGO
        force_alternate = team.use_alternate_for_background(set=card_set.value)
        use_alternate = self.use_alternate_logo or force_alternate
        logo_name = team.logo_name(year=self.median_year, is_alternate=use_alternate, set=card_set.value, is_dark=self.image.is_dark_mode)

        # OPACITY
        team_logo_path = self._card_art_path('COOPERSTOWN') if team == Team.CCC and card_set == Set._2000 else self._team_logo_path(logo_name)
        opacity = team.background_logo_opacity(set=card_set.value)
        # CUSTOM LOGOS ARE PLACED LIKE A STANDARD CLUB'S RATHER THAN THE WIDE MLB LOGO THEY REPLACE, UNLESS THE CLUB TUNES IT
        is_custom_logo = team_logo_path == self._fictional_logo_path(name=logo_name)
        placement_team = Team.SEA if is_custom_logo else team
        custom_placement = self.fictional.team.background_logo.get(card_set.value) if is_custom_logo else None
        team_logo = Image.open(team_logo_path)
        team_logo_copy = team_logo.copy()
        team_logo_copy.putalpha(int(255 * opacity))
        team_logo.paste(team_logo_copy, team_logo)

        # SATURATION
        if card_set == Set._2000:
            team_logo = self._change_image_saturation(image=team_logo, saturation=0.2)

        # SIZE
        size = placement_team.background_logo_size(year=self.median_year, set=card_set.value, is_alternate=use_alternate)
        if custom_placement and custom_placement.size:
            size = (custom_placement.size, custom_placement.size)
        team_logo = team_logo.resize(size=size, resample=Image.Resampling.LANCZOS)

        # ROTATION
        rotation = team.background_logo_rotation(set=card_set.value) * (-1 if is_rotation_mirrored else 1)
        if rotation != 0:
            team_logo = team_logo.rotate(rotation, resample=Image.BICUBIC, expand=True)

        default_image_size = card_set.card_size
        if custom_placement:
            x, y = Team.standard_background_logo_paste_location(set=card_set.value, logo_size=size, image_size=default_image_size)
            paste_location = (x + custom_placement.offset[0], y + custom_placement.offset[1])
        else:
            paste_location = placement_team.background_logo_paste_location(year=self.median_year, is_alternate=use_alternate, set=card_set.value, image_size=default_image_size)
        paste_location = self._coordinates_adjusted_for_bordering(paste_location)
        return team_logo, paste_location

    def _template_image(self) -> Image.Image:
        """Loads showdown frame template depending on player context.

        Args:
          None

        Returns:
          PIL image object for Player's template background.
        """

        year = self.set.template_year

        # GET TEMPLATE FOR PLAYER TYPE (HITTER OR PITCHER)
        type = 'Pitcher' if self.is_pitcher else 'Hitter'
        is_04_05 = self.set.is_04_05
        edition_extension = ''
        dark_mode_extension = '-DARK' if self.image.is_dark_mode and self.set.has_dark_mode_template else ''
        if is_04_05:
            # 04/05 HAS MORE TEMPLATE OPTIONS
            edition_extension = ''
            default_template_color = self.player_type.template_color_04_05
            parallel_team_color = self._team_template_color_04_05(is_secondary=self.image.parallel_uses_secondary_color)
            chart_team_color = None
            if self.image.is_team_colored_chart and not self.image.hide_team_logo:
                chart_team_color = self._team_template_color_04_05(is_secondary=self.image.use_secondary_color)

            if self.image.edition.template_color_0405:
                edition_extension = f'-{self.image.edition.template_color_0405}'
            elif self.image.special_edition == SpecialEdition.NATIONALITY or self.image.special_edition == SpecialEdition.WBC:
                nationality = self.wbc_team.nationality if self.image.special_edition == SpecialEdition.WBC else self.nationality
                edition_extension = f'-{nationality.template_color}'
            elif self.image.special_edition == SpecialEdition.ASG_2024:
                edition_extension = f'-GRAY-DARK'
            elif self.image.special_edition == SpecialEdition.ASG_2025:
                match self.league:
                    case 'AL':
                        edition_extension = '-BLUE'
                    case 'NL':
                        edition_extension = '-RED'
            elif self.image.special_edition == SpecialEdition.ASG_2026:
                match self.league:
                    case 'AL':
                        edition_extension = '-RED'
                    case 'NL':
                        edition_extension = '-DARK_BLUE'
                    case _:
                        edition_extension = f'-{default_template_color}'
            elif self.image.parallel.has_team_color_template_04_05 and parallel_team_color:
                edition_extension = f'-{parallel_team_color}'
            elif self.image.parallel.template_color_04_05:
                edition_extension = f'-{self.image.parallel.template_color_04_05}'
            elif chart_team_color:
                edition_extension = f'-{chart_team_color}'
            elif self.image.is_dark_mode:
                edition_extension = '-BLACK'
            else:
                edition_extension = f'-{default_template_color}'

            if self.image.parallel.color_override_04_05_chart:
                edition_extension = f"-{self.image.parallel.color_override_04_05_chart}"
            type_template = f'{year}-{type}{edition_extension}'
            template_image = Image.open(self._template_img_path(type_template))
            if self.image.shows_stat_highlights:
                bg_image = Image.open(self._template_img_path(f'2004-STAT-HIGHLIGHTS{edition_extension}'))
                template_image.paste(bg_image, (0, 1975), bg_image)
            elif self.stats_period.show_text_on_card_image:
                bg_image = Image.open(self._template_img_path(f'2004-STAT-PERIOD-HOLDER{edition_extension}'))
                template_image.paste(bg_image, (0, 1975), bg_image)
        elif self.is_2002_asg_tan_template:
            template_image = Image.open(self._template_img_path(f'{year}-{type}-ASG-AL'))
        else:
            custom_extension = self.set.template_custom_extension(self.image.parallel)
            type_template = f'{year}-{type}{edition_extension}{dark_mode_extension}{custom_extension}'
            template_image = Image.open(self._template_img_path(type_template))

        # GET IMAGE WITH PLAYER COMMAND
        command_image, command_paste_location = self._command_image_and_paste_location()
        top_left_paste_location = self._coordinates_adjusted_for_bordering(coordinates=(0,0), is_forced=True)
        
        if self.set.is_showdown_bot:

            # LOAD CHART CONTAINER IMAGE
            container_img_path = self._template_img_path(f'{year}-ChartOutsContainer-{type}')
            container_img_black = Image.open(container_img_path)

            # DEFINE COLOR(S) FOR CHART CONTAINER
            team_override = self.team_override_for_images
            fill_color = self._team_color_rgbs(is_secondary_color=self.image.use_secondary_color, team_override=team_override)
            chart_color_override = self._chart_color_override(is_secondary=self.image.use_secondary_color)
            if chart_color_override:
                fill_color = chart_color_override[0]
            is_multi_colored = self.image.is_multi_colored \
                or ( self.image.special_edition == SpecialEdition.NATIONALITY and len(self.nationality.colors) > 1 ) \
                or ( self.image.special_edition == SpecialEdition.WBC and len(self.wbc_team.nationality.colors) > 1 )

            if is_multi_colored:
                # GRADIENT
                team_colors = [self._team_color_rgbs(is_secondary_color=is_secondary, team_override=team_override) for is_secondary in [True, False]]
                team_colors = self.nationality.colors if self.image.special_edition == SpecialEdition.NATIONALITY else team_colors
                team_colors = self.wbc_team.nationality.colors if self.image.special_edition == SpecialEdition.WBC else team_colors
                gradient_img_width = self.player_sub_type.nationality_chart_gradient_img_width
                gradient_img_rect = self._gradient_img(size=(gradient_img_width, 190), colors=team_colors)
                container_img_black.paste(gradient_img_rect, self._coordinates_adjusted_for_bordering(coordinates=(70, 1780), is_forced=True), gradient_img_rect)
                container_img = self._add_alpha_mask(img=container_img_black, mask_img=Image.open(container_img_path))
            else:
                container_img = self._add_color_overlay_to_img(img=container_img_black,color=fill_color)

            # ADD TEXT TO CONTAINER
            use_dark_text = self._use_dark_text(is_secondary=self.image.use_secondary_color) and not is_multi_colored
            dark_mode_suffix = '-DARK' if use_dark_text else ''
            text_img = Image.open(self._template_img_path(f'{year}-ChartOutsText-{type}{dark_mode_suffix}'))
            if chart_color_override:
                text_img = self._add_color_overlay_to_img(img=text_img, color=chart_color_override[1])
            template_image.paste(container_img, (0,0), container_img)
            template_image.paste(text_img, (0,0), text_img)

            # ADD PTS BOX
            secondary_color = self._team_color_rgbs(is_secondary_color=not self.image.use_secondary_color, team_override=team_override)
            pts_box_color_override = self._chart_color_override(is_secondary=not self.image.use_secondary_color)
            if pts_box_color_override:
                secondary_color = pts_box_color_override[0]
            pts_box_img_black = Image.open(self._template_img_path(f'{year}-PTS-Box'))
            pts_box_img_team_color = self._add_color_overlay_to_img(img=pts_box_img_black, color=secondary_color)
            template_image.paste(pts_box_img_team_color, (0,0), pts_box_img_team_color)

        template_image.paste(command_image, command_paste_location, command_image)

        # HANDLE MULTI POSITION TEMPLATES FOR 00/01 POSITION PLAYERS
        if self.set.is_00_01 and self.is_hitter:
            positions_list = [pos for pos, _ in self.positions_and_defense_img_order]
            sizing = "-".join(['LARGE' if len(pos) > 4 else 'SMALL' for pos in positions_list])
            positions_points_template = f"0001-{type}-{sizing}"
            positions_points_image = Image.open(self._template_img_path(positions_points_template))
            template_image.paste(positions_points_image, top_left_paste_location, positions_points_image)
        
        # ADD SHOWDOWN BOT LOGO AND ERA
        logo_img = self._bot_logo_img()
        logo_paste_location = self.set.template_component_paste_coordinates(TemplateImageComponent.BOT_LOGO)
        template_image.paste(logo_img, self._coordinates_adjusted_for_bordering(coordinates=logo_paste_location, is_forced=True), logo_img)

        # CROP (IF NECESSARY)
        template_image = self._crop_template_image(template_image)

        return template_image

    def _team_template_color_04_05(self, is_secondary:bool) -> Optional[str]:
        """Name of the 04/05 template color matching one of the team's colors.

        Args:
          is_secondary: Match the team's secondary color instead of the primary.

        Returns:
          Template color name, or its stand-in if that color's art is missing. None if nothing matches.
        """

        if self.fictional:
            rgb = self.fictional.team.color(is_secondary=is_secondary)[:3]
            color = TEAM_TEMPLATE_COLORS_04_05.get(rgb) or color_name(rgb)
        else:
            color = self.team.color_name(year=self.median_year, is_secondary=is_secondary, is_showdown_bot_set=self.set.is_showdown_bot)
        has_art = all(
            os.path.exists(self._template_img_path(f'2004-{component}-{color}'))
            for component in ['Hitter', 'Pitcher', 'STAT-HIGHLIGHTS', 'STAT-PERIOD-HOLDER']
        )
        return color if has_art else TEMPLATE_COLOR_FALLBACKS_04_05.get(color)

    def _bot_logo_img(self) -> Image.Image:
        """ Load bot's logo to display on the bottom of the card. 
        Add the version in the bottom right corner of the logo, as well as the Era underneath.
        Fictional players say so in place of the Era, so their cards can't pass for a real player's.

        Returns:
          PIL Image with Bot logo.
        """

        # CREATE NEW IMAGE FOR LOGO AND ERA TEXT
        img_size = (500,500)
        img_width = img_size[0]
        padding = 35
        background_color = colors.BLACK if self.image.is_dark_mode else colors.WHITE
        logo_img_with_text = Image.new('RGBA',img_size, color=background_color)

        # LOAD LOGO IMAGE
        is_dark_mode = self.image.is_dark_mode
        dark_mode_extension = '-DARK' if is_dark_mode else ''
        logo_img_name = f"BOT-LOGO{dark_mode_extension}"
        logo_img = Image.open(self._template_img_path(logo_img_name))

        # VERSION NUMBER
        helvetica_neue_cond_bold_path = self._font_path('HelveticaNeueCondensedBold')
        version_text_font = ImageFont.truetype(helvetica_neue_cond_bold_path, size=65)
        version_text = self._text_image(text=f"v{self.version}", size=(img_width, 125), font=version_text_font, alignment="right")

        # ERA TEXT
        helvetica_neue_lt_path = self._font_path('Helvetica-Neue-LT-Std-97-Black-Condensed-Oblique')
        era_background_size = (img_width, 100)
        era_background_color = "#373737" if is_dark_mode else "#dedede"
        era_padding = 15
        era_text_paste_location = (0, 435)
        era_font = ImageFont.truetype(helvetica_neue_lt_path, size=70)
        era_txt_color = "#b5b5b5" if is_dark_mode else "#585858"
        era_text = self._text_image(text='FICTIONAL' if self.fictional else self.era.value_no_era_suffix, size=era_background_size, font=era_font, alignment="center")
        era_text_background = Image.new('RGBA', (era_background_size[0], era_background_size[1] + era_padding), color=era_background_color)
        
        # PASTE TO BLANK 500x500 IMAGE
        x_centered = int((img_width - logo_img.size[0]) / 2)
        logo_img_with_text.paste(logo_img, (x_centered, padding), logo_img)
        logo_img_with_text.paste(era_text_background, (era_text_paste_location[0], era_text_paste_location[1] - era_padding), era_text_background)
        logo_img_with_text.paste(era_txt_color, era_text_paste_location, era_text)
        logo_img_with_text.paste(era_txt_color, (-5, 330), version_text)

        # CHART VERSION (EX: CV2), OPPOSITE THE BOT VERSION. ONLY SHOWN FOR NON-V1 CHARTS
        if self.chart_version != 1:
            chart_version_text = self._text_image(text=f"CV{self.chart_version}", size=(img_width, 125), font=version_text_font, alignment="left")
            logo_img_with_text.paste(era_txt_color, (5, 330), chart_version_text)

        # RESIZE FINAL TIME AND ADD BORDER RADIUS
        logo_size = self.set.template_component_size(TemplateImageComponent.BOT_LOGO)
        logo_size = int(logo_size[0] * 0.80), int(logo_size[1] * 0.80)
        logo_img_with_text = logo_img_with_text.resize(logo_size, Image.Resampling.LANCZOS)
        logo_img_with_text = self._round_corners(logo_img_with_text, 15)

        return logo_img_with_text

    def _2000_player_name_container_image(self) -> Image.Image:
        """Gets template asset image for 2000 name container.

        Args:
          None

        Returns:
          PIL image object for 2000 name background/container
        """
        image_suffix = self.image.parallel.name_container_suffix_2000
        name_container_image = Image.open(self._template_img_path(f"2000-Name{image_suffix}"))

        return self._crop_template_image(name_container_image)

    def _2000_player_set_container_image(self) -> Image.Image:
        """Gets template asset image for 2000 set box.

        Args:
          None

        Returns:
          PIL image object for 2000 set background/container
        """
        return Image.open(self._template_img_path("2000-Set-Box"))

    def _fitted_name_font_and_width(self, name:str, font_path:str, base_size:int, padding:int=0) -> tuple[ImageFont.ImageFont, int]:
        """Loads the player name font, reducing its size until the name (plus icons for CLASSIC/EXPANDED) fits the name container.

        Args:
          name: Name text to render.
          font_path: Path to the font file.
          base_size: Starting font size.
          padding: Horizontal padding applied when rendering the name.

        Returns:
          Tuple
            - Fitted PIL font object.
            - Rendered pixel width of the name text with the fitted font.
        """

        name_font = ImageFont.truetype(font_path, size=base_size)
        name_font_x, _ = self._font_getsize(name_font, name)

        name_container_x = self.set.template_component_size(TemplateImageComponent.PLAYER_NAME)[0]
        x_buffer = 1.0 - (self.set.name_text_x_buffer_pct)
        if self.set.is_04_05 and not self.stats_period.is_multi_year and (self.image.edition == Edition.COOPERSTOWN_COLLECTION or self.image.show_year_text):
            x_buffer *= 0.85
        size_reduction = 0
        increments = 5
        icon_addition = ( len(self.icons) * 65 ) if self.set.is_showdown_bot else 0
        while (name_font_x + padding + icon_addition) > (name_container_x * x_buffer) and size_reduction < 75:
            size_reduction += increments
            name_font = ImageFont.truetype(font_path, size=base_size - size_reduction)
            name_font_x, _ = self._font_getsize(name_font, name)

        return name_font, name_font_x

    def _name_and_icons_end_x(self) -> int:
        """Absolute x coordinate on the card where the rendered name text and icons end.

        Mirrors the CLASSIC/EXPANDED name styling in _player_name_text_image().
        Used to detect whether the name would overlap the team logo.

        Returns:
          X coordinate of the right edge of the name text + icons.
        """

        name = self.name_on_card_image
        font_path = self._font_path('HelveticaNeueLtStd107ExtraBlack', extension='otf')
        _, name_width = self._fitted_name_font_and_width(name=name, font_path=font_path, base_size=96, padding=3)

        # ICONS ARE PASTED 15px AFTER THE NAME TEXT AND ARE 75px WIDE
        icons_width = ( self.set.icon_paste_coordinates(len(self.icons))[0] + 15 + 75 ) if len(self.icons) > 0 else 0

        name_paste_x = self.set.template_component_paste_coordinates(component=TemplateImageComponent.PLAYER_NAME, special_edition=self.image.special_edition)[0]
        return name_paste_x + name_width + icons_width

    @property
    def has_breakout_backdrop_name_and_logo(self) -> bool:
        """On 00/01 the name and logo sit over the photo, so the Breakout backdrop draws them instead"""
        return self.set.is_00_01 and self._has_breakout_frame

    def _player_name_text_image(self) -> tuple[Image.Image, str]:
        """Creates Player name to match showdown context.

        Args:
          None

        Returns:
          Tuple
            - PIL image object for Player's name.
            - Hex Color of text as a String
        """

        # PARSE NAME STRING
        name_upper = self.name_on_card_image
        first, last = self.split_name(name=name_upper, is_nickname=self.is_using_nickname)
        name = first if self.set.has_split_first_and_last_names else name_upper
        futura_black_path = self._font_path('Futura Black')
        helvetica_neue_lt_path = self._font_path('Helvetica-Neue-LT-Std-97-Black-Condensed-Oblique')
        helvetica_neue_cond_black_path = self._font_path('HelveticaNeueLtStd107ExtraBlack', extension='otf')
        helvetica_neue_lt_93_path = self._font_path('Helvetica-Neue-LT-Std-93-Black-Extended-Oblique')

        # DEFAULT NAME ATTRIBUTES
        name_font_path = helvetica_neue_lt_path
        name_color = self.set.template_component_color(TemplateImageComponent.PLAYER_NAME, parallel=self.image.parallel)
        has_border = False
        border_color = None
        overlay_image_path = None
        is_y_centered = False

        # SPECIAL EDITION NAMING
        if self.set.is_special_edition_name_styling(self.image.special_edition):
            return self._player_name_special_edition_text_image(first=first, last=last)

        # DEFINE ATTRIBUTES BASED ON CONTEXT
        match self.set:
            case Set._2000:
                name_rotation = 90
                name_alignment = "center"
                name_size = 127
                name_font_path = helvetica_neue_lt_93_path
                padding = 0
                is_y_centered = True
                overlay_image_path = self._template_img_path('2000-Name-Text-Background')
                if self.image.parallel == ImageParallel.BOOSTER:
                    # GHOSTED ITALIC LETTERS: A SEE-THROUGH WHITE FILL WITH A THIN LIGHT OUTLINE, SO THE NAME SITS QUIETLY IN THE BACKDROP
                    red, green, blue, _ = self._parallel_team_color_rgbs(is_accent=True)
                    name_font_path = helvetica_neue_lt_path
                    name_size = 150
                    name_color = (255, 255, 255, 60)
                    has_border = True
                    border_color = tuple(int(c + (255 - c) * 0.75) for c in (red, green, blue)) + (200,)
                    overlay_image_path = None
            case Set._2001:
                name_rotation = 90
                name_alignment = "left"
                name_size = 96
                padding = 0
                name_font_path = futura_black_path
                overlay_image_path = self._template_img_path('2001-Name-Text-Background')
            case Set._2002:
                name_rotation = 90
                name_alignment = "left"
                name_size = 144
                padding = 15
                is_y_centered = True
            case Set._2003:
                name_rotation = 90
                name_alignment = "right"
                name_size = 96
                padding = 60
                is_y_centered = True
            case Set._2004 | Set._2005:
                name_rotation = 0
                name_alignment = "left"
                name_size = 96
                padding = 3
                has_border = True
                border_color = colors.RED
                is_y_centered = True
            case Set.CLASSIC | Set.EXPANDED:
                name_rotation = 0
                name_alignment = "left"
                name_size = 96
                name_font_path = helvetica_neue_cond_black_path
                padding = 3
                has_border = False
                is_y_centered = True

        # LOAD FONT, REDUCING SIZE UNTIL THE NAME FITS THE CONTAINER
        name_font, name_font_x = self._fitted_name_font_and_width(name=name, font_path=name_font_path, base_size=name_size, padding=padding)
        name_container_size = self.set.template_component_size(TemplateImageComponent.PLAYER_NAME)

        # CENTER TEXT VERTICALLY
        padding_y = 0
        if is_y_centered:
            _, name_text_height = self._estimate_text_size(name, name_font)
            empty_y_pixels = max( name_container_size[1] - name_text_height, 0 )
            padding_y = int(empty_y_pixels / 2.0) # DIVIDING BY 2 CENTERS TEXT VERTICALLLY

        # CREATE TEXT IMAGE
        final_text = self._text_image(
            text = name,
            size = name_container_size,
            font = name_font,
            fill = name_color,
            rotation = name_rotation,
            alignment = name_alignment,
            padding = padding,
            padding_y = padding_y,
            has_border = has_border,
            border_color = border_color,
            overlay_image_path = overlay_image_path
        )
        # ADJUSTMENTS
        match self.set:
            case Set._2000:
                # SETUP COLOR FOR LATER STEP OF IMAGE OVERLAY
                name_color = final_text
            case Set._2001:
                # ADD LAST NAME
                last_name = self._text_image(
                    text = last,
                    size = self.set.template_component_size(TemplateImageComponent.PLAYER_NAME),
                    font = ImageFont.truetype(name_font_path, size=115 if len(last) >= 15 else 135),
                    rotation = name_rotation,
                    alignment = name_alignment,
                    padding = padding,
                    fill = name_color,
                    overlay_image_path = overlay_image_path
                )
                x_coord = 45 if first == '' else 90
                final_text.paste(last_name, (x_coord,0), last_name)
                name_color = final_text
            case Set._2002:
                if self.image.parallel == ImageParallel.GOLD_FRAME:
                    name_color = "#616161"
                elif self.is_2002_asg_tan_template:
                    name_color = "#FFFFFF"
            case Set._2004 | Set._2005:
                # DONT ASSIGN A COLOR TO TEXT AS 04/05 HAS MULTIPLE COLORS.
                # ASSIGN THE TEXT ITSELF AS THE COLOR OBJECT
                name_color = final_text
            case Set.CLASSIC | Set.EXPANDED:
                
                # CREATE NEW BACKGROUND TO ADD ICONS
                name_color = colors.WHITE if self.image.is_dark_mode else colors.BLACK
                name_w_icons_image = Image.new('RGBA', final_text.size)
                name_w_icons_image.paste(name_color, (0,0), final_text)
                
                # ADD ICONS
                starting_x = self._font_getsize(name_font, name)[0] + 15
                for index, icon in enumerate(self.icons):
                    position = self.set.icon_paste_coordinates(index+1)
                    position = (position[0] + starting_x, position[1])
                    icon_img = self._icon_image_circle(icon.value)
                    name_w_icons_image.paste(icon_img, position, icon_img)
                
                final_text = name_w_icons_image
                name_color = final_text

        return final_text, name_color

    def _player_name_special_edition_text_image(self, first:str, last:str) -> tuple[Image.Image, str]:
        """Updates player name image and color for 

        Args:
            first: First name of player.
            last: Last name of player.

        Returns:
          Tuple
            - PIL image object for Player's name.
            - Hex Color of text as a String or Image object.
        """

        # RETURN NONE IF NOT APPLICABLE TO SET/EDITION
        if not self.set.is_special_edition_name_styling(self.image.special_edition):
            return None, None
        
        match self.image.special_edition:

            case SpecialEdition.WBC:
                # FOR WBC, USE CUSTOM FONT AND ADD THE COUNTRY FLAG NEXT TO THE NAME
                name_font_path = self._font_path('WBC-Font', extension='otf')
                flag_and_name_img = Image.new('RGBA', (1000, 250))

                # LOAD AND PASTE TEAM LOGO
                team_logo = self._team_logo_image(ignore_dynamic_elements=True)[0]
                team_logo = team_logo.resize((225,225), Image.Resampling.LANCZOS)
                flag_and_name_img.paste(team_logo, (0, 0), team_logo)

                for name_part in tuple([first, last]):
                    
                    # NAME LENGTH HANDLING                    
                    font_size = int( (185 if name_part == last else 100) )
                    new_name_font, name_length_multiplier = self._fit_font_to_width(
                        text=name_part,
                        font_path=name_font_path,
                        base_size=font_size,
                        max_width=700,
                        min_scale=0.4,
                    )
                    # REMOVE '-' FROM NAME (ISSUE WITH FONT BEING DEMO)
                    name_no_dashes = name_part.replace('-', ' ')
                    text = self._text_image(text=name_no_dashes, size=(700, 250), font=new_name_font, fill="#ffffff")
                    paste_location = (255, 0) if name_part == first else (255, int( 55 + (75 * (1-name_length_multiplier)) ))
                    flag_and_name_img.paste(text, paste_location, text)

                # ADD DROP SHADOW
                name_text_img = self._add_drop_shadow(image=flag_and_name_img)
                name_color = name_text_img

                # Return 
                return name_text_img, name_color
            
            
            # USE DIFFERENT FONTS FOR ASG
            case SpecialEdition.ASG_2024 | SpecialEdition.ASG_2025 | SpecialEdition.ASG_2026:
                match self.image.special_edition:
                    case SpecialEdition.ASG_2024:
                        name_font_path = self._font_path('Texas')
                        font_frame_width = 705
                    case SpecialEdition.ASG_2025:
                        name_font_path = self._font_path('Futura Black')
                        font_frame_width = 725
                    case SpecialEdition.ASG_2026:
                        name_font_path = self._font_path('Ultra-Regular')
                        font_frame_width = 705
                
                name_text_img = Image.new('RGBA', (font_frame_width, 300))
                for name_part in tuple([first, last]):

                    # IF 2025, USE TITLE CASE AND MOVE DOWN TEXT
                    name_part_formatted = name_part
                    if self.image.special_edition == SpecialEdition.ASG_2025:
                        name_part_formatted = name_part_formatted.title()

                    # NAME LENGTH HANDLING                    
                    font_size = int( (145 if name_part == last else 80) )
                    new_name_font, name_length_multiplier = self._fit_font_to_width(
                        text=name_part,
                        font_path=name_font_path,
                        base_size=font_size,
                        max_width=font_frame_width,
                        min_scale=0.4,
                    )
                    
                    text = self._text_image(text=name_part, size=(font_frame_width, 200), font=new_name_font, fill="#ffffff")
                    paste_location = (5, 0) if name_part == first else (5, int( 75 + (30 * (1-name_length_multiplier)) ))
                    name_text_img.paste(text, paste_location, text)
                
                # ADD DROP SHADOW
                name_text_img = self._add_drop_shadow(image=name_text_img)
                name_color = name_text_img

                return name_text_img, name_color
            
        return None, None

    def _metadata_image(self, include_speed_and_hand:bool=True) -> tuple[Image.Image, str]:
        """Creates PIL image for player metadata. Different across sets.
           TODO: Should probably split this function up.

        Args:
          include_speed_and_hand: 2000/2001 hitters only. False leaves out the speed/hand line (two-way cards draw it elsewhere).

        Returns:
          Tuple
            - PIL image object for Player metadata.
            - Hex Color of text as a String.
        """

        # COLOR WILL BE RETURNED
        color = colors.WHITE

        match self.set:
            case Set._2000 | Set._2001:
                # 2000 & 2001

                metadata_image = Image.new('RGBA', (1500, 2100), 255)
                helvetica_neue_lt_path = self._font_path('Helvetica-Neue-LT-Std-97-Black-Condensed-Oblique')

                # PITCHER AND HITTER SPECIFIC METADATA
                if self.is_pitcher:
                    # POSITION
                    font_position = ImageFont.truetype(helvetica_neue_lt_path, size=72)
                    position = self.positions_list[0]
                    position_text = self._text_image(text=position.value, size=(900, 300), font=font_position, alignment='center')
                    metadata_image.paste(colors.WHITE, (660,342), position_text)
                    # HAND | IP
                    font_hand_ip = ImageFont.truetype(helvetica_neue_lt_path, size=63)
                    hand_text = self._text_image(text=self.hand.visual(self.is_pitcher), size=(900, 300), font=font_hand_ip)
                    metadata_image.paste(colors.WHITE, (1092,420), hand_text)
                    ip_text = self._text_image(text='IP {}'.format(str(self.ip)), size=(900, 300), font=font_hand_ip)
                    metadata_image.paste(colors.WHITE, (1260,420), ip_text)
                else:
                    # SPEED | HAND
                    is_variable_spd_2000 = self.set == Set._2000 and self.is_variable_speed_00_01
                    font_size_speed = 40 if is_variable_spd_2000 else 54
                    font_speed = ImageFont.truetype(helvetica_neue_lt_path, size=font_size_speed)
                    font_hand = ImageFont.truetype(helvetica_neue_lt_path, size=54)
                    speed_text = self._text_image(text=f'SPEED {self.speed.letter.value}', size=(900, 300), font=font_speed)
                    hand_text = self._text_image(text=self.hand.value, size=(300, 300), font=font_hand)
                    if include_speed_and_hand:
                        metadata_image.paste(color, (969 if self.set == Set._2000 else 915, 345 if is_variable_spd_2000 else 342), speed_text)
                        metadata_image.paste(color, (1212,342), hand_text)
                    if include_speed_and_hand and (self.set == Set._2001 or is_variable_spd_2000):
                        # ADD # TO SPEED
                        font_speed_number = ImageFont.truetype(helvetica_neue_lt_path, size=40)
                        font_parenthesis = ImageFont.truetype(helvetica_neue_lt_path, size=45)
                        speed_num_text = self._text_image(
                            text=str(self.speed.speed),
                            size=(300, 300),
                            font=font_speed_number
                        )
                        parenthesis_left = self._text_image(text='(   )', size=(300, 300), font=font_parenthesis)
                        metadata_image.paste(color, (1116,342), parenthesis_left)
                        spd_number_x_position = 1138 if len(str(self.speed.speed)) < 2 else 1128
                        metadata_image.paste(color, (spd_number_x_position,345), speed_num_text)
                    # POSITION(S)
                    font_position = ImageFont.truetype(helvetica_neue_lt_path, size=78)
                    y_position = 407
                    for index, (position, rating) in enumerate(self.positions_and_defense_img_order):
                        dh_string = '   —' if self.set != Set._2000 else '   DH'
                        position_rating_text = dh_string if position == 'DH' else '{} +{}'.format(position,str(rating))
                        position_rating_image = self._text_image(text=position_rating_text, size=(600, 300), font=font_position)
                        x_adjust = 10 if index == 0 and len(position) < 5 and len(self.positions_and_defense_img_order) > 1 else 0
                        x_position = (1083 if len(position) > 4 else 1161) + x_adjust
                        x_position += 18 if position in ['C','CA'] and rating < 10 else 0 # CATCHER POSITIONING ADJUSTMENT
                        metadata_image.paste(color, (x_position,y_position), position_rating_image)
                        y_position += 84
                # POINTS
                text_size = 48 if self.points >= 1000 else 57
                font_pts = ImageFont.truetype(helvetica_neue_lt_path, size=text_size)
                pts_text = self._text_image(text=str(self.points), size=(300, 300), font=font_pts, alignment = "right")
                pts_y_pos = 576 if len(self.positions_and_defense_for_visuals) > 1 else 492
                pts_x_pos = 969 if self.is_pitcher else 999
                metadata_image.paste(color, (pts_x_pos,pts_y_pos), pts_text)

            case Set._2002 | Set._2003:
                # 2002 & 2003
                is_02 = self.set == Set._2002
                color = colors.WHITE if not is_02 or self.image.is_dark_mode else colors.BLACK
                if is_02:
                    helvetica_neue_lt_path = self._font_path('Helvetica-Neue-LT-Std-97-Black-Condensed-Oblique')
                    metadata_font = ImageFont.truetype(helvetica_neue_lt_path, size=120)
                else:
                    helvetica_neue_cond_bold_path = self._font_path('Helvetica Neue 77 Bold Condensed')
                    metadata_font = ImageFont.truetype(helvetica_neue_cond_bold_path, size=135)

                metadata_text = self._text_image(
                    text = self._player_metadata_summary_text(),
                    size = (765, 2700),
                    font = metadata_font,
                    rotation = 0,
                    alignment = "right",
                    padding=0,
                    spacing= 57 if is_02 else 66
                )
                metadata_image = metadata_text.resize((255,900), Image.Resampling.LANCZOS)

            case Set._2004 | Set._2005:
                # 2004 & 2005
                metadata_font_path = self._font_path('Helvetica Neue 77 Bold Condensed')
                metadata_font = ImageFont.truetype(metadata_font_path, size=144)
                metadata_text_string = self._player_metadata_summary_text(is_horizontal=True)
                metadata_text = self._text_image(
                    text = metadata_text_string,
                    size = (3600, 900),
                    font = metadata_font,
                    fill = colors.WHITE,
                    rotation = 0,
                    alignment = "left",
                    padding = 0,
                    has_border = True,
                    border_color = colors.BLACK,
                    border_size = 9
                )
                metadata_image = metadata_text.resize((1200,300), Image.Resampling.LANCZOS)
                # DONT WANT TO RETURN A COLOR (BECAUSE IT'S MULTI-COLORED)
                # PASS THE IMAGE ITSELF AS THE COLOR
                color = metadata_image
            case Set.CLASSIC | Set.EXPANDED:
                metadata_image = Image.new('RGBA', (1400, 200), 255)
                metadata_font_path = self._font_path('HelveticaNeueCondensedBold')
                metadata_font = ImageFont.truetype(metadata_font_path, size=170)
                metadata_font_small = ImageFont.truetype(metadata_font_path, size=150)
                metadata_text_list = self._player_metadata_summary_text(is_horizontal=True, return_as_list=True, remove_space_defense=not self.set.is_space_between_position_and_defense)
                current_x_position = 0
                
                for index, category in enumerate(metadata_text_list):

                    is_pts = 'PT.' in category
                    text_color = colors.GRAY if self.image.is_dark_mode else colors.BLACK
                    if is_pts:
                        # ADJUST BASED ON PTS TEXT
                        if len(category) < 7:
                            # EX: "70 PT."
                            current_x_position += 30
                        elif len(category) == 7:
                            # EX: "470 PT."
                            current_x_position += 15
                        use_dark_text = self.set.is_showdown_bot and self._use_dark_text(is_secondary=not self.image.use_secondary_color)
                        text_color = colors.BLACK if use_dark_text else colors.WHITE
                        pts_box_color_override = self._chart_color_override(is_secondary=not self.image.use_secondary_color)
                        if pts_box_color_override:
                            text_color = pts_box_color_override[1]

                    category_length = len(metadata_text_list)
                    is_last = (index + 1) == category_length
                    is_small_text = is_last and len(category) > 17
                    category_font = metadata_font_small if is_small_text else metadata_font

                    metadata_text = self._text_image(
                        text = category,
                        size = (1500, 900),
                        font = category_font,
                        rotation = 0,
                        alignment = "left",
                        padding = 0,
                    )
                    metadata_text = metadata_text.resize((500,300), Image.Resampling.LANCZOS)
                    y_position = 5 if is_small_text else 0

                    metadata_image.paste(text_color, (int(current_x_position),y_position), metadata_text)
                    
                    # CALCULATE X POSITION
                    font_width, _ = self._font_getsize(category_font, category)
                    font_width = font_width / 3.0
                    current_x_position += font_width
                    
                    if not is_last and not is_pts:
                        # DIVIDER
                        divider_text = self._text_image(
                            text = '|',
                            size = (900, 900),
                            font = category_font,
                            fill = colors.WHITE,
                            rotation = 0,
                            alignment = "left",
                            padding = 0,
                        )
                        divider_text = divider_text.resize((300,300), Image.Resampling.LANCZOS)
                        divider_color = (105,105,105,255) if self.image.is_dark_mode else (194,194,194,255)
                        metadata_image.paste(divider_color, (int(current_x_position) + 30, 0), divider_text)
                    current_x_position += 65
                    
                color = metadata_image

        return metadata_image, color

    def _chart_image(self) -> tuple[Image.Image, str]:
        """Creates PIL image for player chart. Different across sets.
           Vertical for 2000-2004.
           Horizontal for 2004/2005

        Args:
          None

        Returns:
          Tuple
            - PIL image object for Player metadata.
            - Hex Color of text as a String.
        """

        is_horizontal = self.set.is_chart_horizontal
        chart_font = self._chart_font()
        canvas_size = self._chart_canvas_size()

        # CREATE CHART RANGES TEXT
        chart_string = ''
        # NEED IF 04/05
        chart_text = Image.new('RGBA', canvas_size)
        column_x_positions = self._chart_horizontal_column_x_positions()
        for index, category in enumerate(self.chart.categories_list):
            is_out_category = category.is_out
            range = self.chart.ranges[category]
            # 2004/2005 CHART IS HORIZONTAL. PASTE TEXT ONTO IMAGE INSTEAD OF STRING OBJECT.
            if is_horizontal:
                is_wotc = self.set.is_04_05
                range_text = self._text_image(
                    text = range,
                    size = (self.CHART_HORIZONTAL_CELL_SIZE, self.CHART_HORIZONTAL_CELL_SIZE),
                    font = chart_font,
                    fill = colors.WHITE,
                    alignment = "center",
                    has_border = is_wotc,
                    border_color = colors.BLACK,
                    border_size = 9
                )
                use_dark_text = self.set.is_showdown_bot and is_out_category and not self.image.is_multi_colored and self._use_dark_text(is_secondary=self.image.use_secondary_color)
                color_range = range_text if (is_wotc or is_out_category or self.image.is_dark_mode) and not use_dark_text else colors.BLACK
                chart_color_override = self._chart_color_override(is_secondary=self.image.use_secondary_color)
                if is_out_category and chart_color_override:
                    color_range = chart_color_override[1]
                chart_text.paste(color_range, (column_x_positions[index], 0), range_text)
            else:
                chart_string += '{}\n'.format(range)

        # CREATE FINAL CHART IMAGE
        if not is_horizontal:
            chart_text = self._text_image(
                text = chart_string,
                size = canvas_size,
                font = chart_font,
                rotation = 0,
                alignment = "right",
                padding=0,
                spacing=self.set.template_component_font_spacing(TemplateImageComponent.CHART)
            )
        chart_text = chart_text.resize(self._chart_pasted_size(), Image.Resampling.LANCZOS)
        # A horizontal chart's text carries its own colors
        color = chart_text if is_horizontal else (colors.WHITE if self.image.is_dark_mode else colors.BLACK)

        return chart_text, color

    # The chart is drawn this many times larger than it's pasted, then scaled down for crisp text
    CHART_RENDER_SCALE: ClassVar[int] = 3
    # Each horizontal (2004+) range is centered in a square cell this wide, before scaling
    CHART_HORIZONTAL_CELL_SIZE: ClassVar[int] = 450

    def _chart_font(self) -> ImageFont.FreeTypeFont:
        font_file_name = 'Helvetica Neue 77 Bold Condensed' if self.set.is_chart_horizontal else 'HelveticaNeueCondensedMedium'
        return ImageFont.truetype(self._font_path(font_file_name), size=self.set.template_component_font_size(TemplateImageComponent.CHART))

    def _chart_canvas_size(self) -> tuple[int, int]:
        """Size the chart text is drawn at, before scaling down to `_chart_pasted_size`."""
        return (6300, 720) if self.set.is_chart_horizontal else (765, 3600)

    def _chart_pasted_size(self) -> tuple[int, int]:
        width, height = self._chart_canvas_size()
        return (width // self.CHART_RENDER_SCALE, height // self.CHART_RENDER_SCALE)

    def _chart_horizontal_column_x_positions(self) -> list[int]:
        """Left edge of each category's cell on a horizontal chart's canvas, in `categories_list` order."""
        is_wotc = self.set.is_04_05
        if self.is_pitcher:
            start = 150 + (-20 if self.set.is_showdown_bot else 0)
            spacing = 531 if is_wotc else 510
        else:
            start = 141
            spacing = 468 if is_wotc else 445
        return [start + index * spacing for index in range(len(self.chart.categories_list))]

    def chart_cell_boxes(self) -> dict[str, list[float]]:
        """Where each chart result sits on the rendered card image, keyed by category ("1B+").
        Each box is [x, y, width, height] as fractions of the final image, so a highlight can be laid
        over the image at any display size. A vertical (2000-2003) chart's box is the whole row,
        label included; a horizontal one's is the whole column."""
        categories = self.chart.categories_list
        scale = self.CHART_RENDER_SCALE
        chart_x, chart_y = self._coordinates_adjusted_for_bordering(
            self.set.template_component_paste_coordinates(TemplateImageComponent.CHART, player_type=self.player_type)
        )
        border = self.set.card_border_padding if self.image.is_bordered else 0
        start, end = self.set.chart_highlight_span()

        boxes: dict[ChartCategory, tuple[float, float, float, float]] = {}
        if self.set.is_chart_horizontal:
            # Each column is as wide as the gap between cells, centered on its range
            x_positions = self._chart_horizontal_column_x_positions()
            pitch = (x_positions[1] - x_positions[0]) if len(x_positions) > 1 else self.CHART_HORIZONTAL_CELL_SIZE
            for category, x in zip(categories, x_positions):
                center = chart_x + (x + self.CHART_HORIZONTAL_CELL_SIZE / 2) / scale
                boxes[category] = (center - pitch / scale / 2, start + border, pitch / scale, end - start)
        else:
            # Rows are spaced like Pillow spaces multiline text: line height + the set's spacing
            font = self._chart_font()
            spacing = self.set.template_component_font_spacing(TemplateImageComponent.CHART)
            draw = ImageDraw.Draw(Image.new('L', (1, 1)))
            pitch = draw.multiline_textbbox((0, 0), "0\n0", font=font, spacing=spacing)[3] - draw.textbbox((0, 0), "0", font=font)[3]
            for index, category in enumerate(categories):
                boxes[category] = (start + border, chart_y + (index * pitch) / scale, end - start, pitch / scale)

        return {category.value: self._fraction_of_final_image(box) for category, box in boxes.items()}

    def command_box(self) -> list[float]:
        """Where the Onbase/Control badge sits on the rendered card image, as [x, y, width, height]
        fractions like `chart_cell_boxes`. Read off the badge's visible pixels, since most sets
        draw it as a full-card overlay."""
        command_image, (paste_x, paste_y) = self._command_image_and_paste_location()
        left, top, right, bottom = command_image.getchannel('A').getbbox() if 'A' in command_image.getbands() else command_image.getbbox()
        # The template is drawn bordered, then cropped to the card when it isn't (`_crop_template_image`)
        inset = 0 if self.image.is_bordered else self.set.card_border_padding
        return self._fraction_of_final_image((paste_x + left - inset, paste_y + top - inset, right - left, bottom - top))

    def _fraction_of_final_image(self, box: tuple[float, float, float, float]) -> list[float]:
        """A box on the full card canvas as fractions of the saved image, which is center-cropped
        from it (see `generate_card_image`)."""
        x, y, w, h = box
        full_width, full_height = self.set.card_size_bordered if self.image.is_bordered else self.set.card_size
        final_width, final_height = self.set.card_size_bordered_final if self.image.is_bordered else self.set.card_size_final
        crop_x, crop_y = (full_width - final_width) / 2, (full_height - final_height) / 2
        return [round((x - crop_x) / final_width, 4), round((y - crop_y) / final_height, 4), round(w / final_width, 4), round(h / final_height, 4)]

    def _set_and_year_image(self) -> Image.Image:
        """Creates image with card number and year text. Always defaults to card No 1.
           Uses YEAR and not CONTEXT as the set year.
        Args:
          None

        Returns:
          PIL image object for set text.
        """

        # FONT FOR SET
        helvetica_neue_cond_bold_path = self._font_path('Helvetica Neue 77 Bold Condensed')
        helvetica_neue_extra_black_path = self._font_path('HelveticaNeueLtStd107ExtraBlack', extension='otf')
        font_size = 150 if self.set.is_showdown_bot else 135
        set_font = ImageFont.truetype(helvetica_neue_cond_bold_path, size=font_size)

        set_image = Image.new('RGBA', (1500, 2100), 255)
        set_image_location = self.set.template_component_paste_coordinates(TemplateImageComponent.SET)
        set_text_color = self.set.template_component_font_color(TemplateImageComponent.SET, is_dark_mode=self.image.is_dark_mode)

        # IF USER DID NOT ASSIGN A SET NUMBER VALUE, ASSIGN THE SET'S DEFAULT
        set_number_visual = self.image.set_number or self.set.default_set_number(self.year)

        if self.set.has_unified_set_and_year_strings:
            # SET AND NUMBER IN SAME STRING
            set_text = self._text_image(
                text = set_number_visual,
                size = (600, 300),
                font = set_font,
                alignment = "center"
            )
            set_text = set_text.resize((150,75), Image.Resampling.LANCZOS)
            set_image.paste(set_text_color, set_image_location, set_text)
        else:
            # DIFFERENT STYLES BETWEEN NUMBER AND SET
            # CARD YEAR
            set_font_year = ImageFont.truetype(helvetica_neue_extra_black_path, size=180) if self.set.is_showdown_bot else set_font
            year_as_str = str(self.image.set_year) if self.image.set_year else str(self.year)
            alignment = "right" if self.set.is_showdown_bot else "left"
            set_year_size = (900, 450) if self.set.is_showdown_bot else (525, 450)
            if self.stats_period.is_multi_year and self.set.is_04_05 and self.image.set_year is None:
                # EMPTY YEAR
                year_string = self.year_range_str
            elif (self.stats_period.is_full_career or self.stats_period.is_multi_year) and self.set == Set._2003 and self.image.set_year is None:
                year_string = 'ALL' if self.stats_period.is_full_career else 'MLT'
                set_image_location = (set_image_location[0]-5,set_image_location[1])
            elif self.stats_period.is_multi_year and self.set.is_showdown_bot:
                year_string = "CAREER" if self.stats_period.is_full_career and self.image.set_year is None else year_as_str
            else:
                try:
                    # A chosen set year prints exactly as given
                    year_as_str = str(int(year_as_str) + (1 if self.image.add_one_to_set_year and self.image.set_year is None else 0))
                except:
                    year_as_str = year_as_str
                year_string = year_as_str if self.set.is_showdown_bot else f"'{year_as_str[2:4]}"
            year_text = self._text_image(
                text = year_string,
                size = set_year_size,
                font = set_font_year,
                alignment = alignment
            )
            year_text = year_text.resize((int(set_year_size[0] / 3.75), int(set_year_size[1] / 3.75)), Image.Resampling.LANCZOS)
            set_image.paste(set_text_color, set_image_location, year_text)

            hide_set_number = self.image.set_number is None and self.set.is_showdown_bot
            if not hide_set_number:
                # CARD NUMBER
                alignment = "left" if self.set.is_showdown_bot else "center"
                number_text = self._text_image(
                    text = set_number_visual,
                    size = (600 if self.set.is_wotc else 430, 450),
                    font = set_font,
                    alignment = alignment
                )
                number_text = number_text.resize((int(number_text.size[0] / 3.75), int(number_text.size[1] / 3.75)), Image.Resampling.LANCZOS)
                number_color = self.set.template_component_font_color(TemplateImageComponent.NUMBER, is_dark_mode=self.image.is_dark_mode)
                number_paste_location = self.set.template_component_paste_coordinates(TemplateImageComponent.NUMBER, expansion=self.image.expansion)
                set_image.paste(number_color, number_paste_location, number_text)

        return set_image

    def _holiday_image(self) -> Optional[Image.Image]:
        """Holiday edition's full card frame art (regular card size), or None for other editions."""
        if self.image.edition != Edition.HOLIDAY:
            return None
        return Image.open(self._template_img_path('Holiday'))

    def _year_container_layer(self) -> Optional[tuple[Image.Image, tuple[int,int]]]:
        """The optional year container box and where it goes (regular card space), for sets that use a
        container rather than text next to the logo. None when it isn't shown."""
        if not self.image.show_year_text or self.set.is_year_container_text:
            return None
        paste_location = self.set.template_component_paste_coordinates(TemplateImageComponent.YEAR_CONTAINER)

        # ADJUST IF THERE'S STATS PERIOD TEXT
        if self.stats_period.show_text_on_card_image and self.set == Set._2003:
            paste_location = (paste_location[0], paste_location[1] - 65)
        return self._year_container_add_on(), paste_location

    def _expansion_layer(self) -> Optional[tuple[Image.Image, tuple[int,int]]]:
        """The expansion logo and where it goes (regular card space). None when there isn't one."""
        if not self.image.expansion.has_image:
            return None
        expansion_image = self._expansion_image()
        if not expansion_image:
            return None
        expansion_location = self.set.template_component_paste_coordinates(component=TemplateImageComponent.EXPANSION, expansion=self.image.expansion)
        if self.image.show_year_text and self.set.is_00_01:
            # IF YEAR CONTAINER EXISTS, MOVE OVER EXPANSION LOGO
            expansion_location = (expansion_location[0] - 140, expansion_location[1] + 5)
        return expansion_image, expansion_location

    def _expansion_image(self) -> Image.Image:
        """Creates image for card expansion (ex: Trade Deadline, Pennant Run)
        
        Args:
          None

        Returns:
          PIL image object for card expansion logo.
        """ 
        try:
            # LOAD EXPANSION IMAGE BASED ON SET YEAR + EXPANSION TYPE
            expansion_image = Image.open(self._template_img_path(f'{self.set.template_year}-{self.image.expansion.value}'))
        except FileNotFoundError:
            return None

        # FOR 04/05, ADD YEAR TO TRADING DEADLINE IMAGE
        if self.set.is_04_05 and self.image.expansion in [Expansion.TD]:
            font = ImageFont.truetype(self._font_path('HelveticaNeueLtStd107ExtraBlack', extension='otf'), size=20)
            year_abbr = str(self.image.set_year or self.median_year)[2:]
            year_image_canvas = self._text_image(
                text=year_abbr,
                size=expansion_image.size,
                font=font,
                alignment="center"
            )

            expansion_image.paste("#B02722", (0, 22), year_image_canvas)

        return expansion_image

    def _super_season_image(self) -> tuple[Image.Image, tuple[int,int]]:
        """Creates image for optional super season attributes. Add accolades for
           cards in set > 2001.

        Args:
          None

        Returns:
          Tuple with:
            PIL image object for super season logo + text.
            Y Adjustment for paste coordinates (applies to 00/01)
        """

        if self.set.is_showdown_bot:
            return self._super_season_classic_expanded_image(), 0

        is_after_03 = self.set.is_after_03
        include_accolades = self.set.show_super_season_accolades

        # FONTS
        super_season_year_path = self._font_path('URW Corporate W01 Normal')
        super_season_accolade_path = self._font_path('HelveticaNeueCondensedHeavyOblique', extension='otf')
        super_season_year_font = ImageFont.truetype(super_season_year_path, size=225)
        super_season_accolade_font = ImageFont.truetype(super_season_accolade_path, size=150)

        accolade_text_images = []
        if include_accolades:
            
            # SLOT MAX CHARACTERS
            slot_max_characters_dict = {i: self.set.super_season_text_length_cutoff(i) for i in [1,2,3] }

            # ACCOLADES
            x_position = 13 if is_after_03 else 0
            x_incremental = 9 if is_after_03 else 1
            y_position = 328 if is_after_03 else 316
            accolade_rotation = 13 if is_after_03 else 12
            accolade_spacing = 41 if is_after_03 else 74
            accolades_used = []
            for index, max_characters in slot_max_characters_dict.items():
                accolades_available = [a for a in self.accolades if (a not in accolades_used and len(a) <= max_characters)]                
                num_available = len(accolades_available)

                if num_available == 0:
                    continue
                
                # IF ACCOLADE IS SHORT AND CAN FIT IN SLOT 3 FOR 04/05, POSTPONE IT
                accolade = accolades_available[0]
                if index < 3 and is_after_03 and len(accolade) <= slot_max_characters_dict.get(3, 0) and num_available > 2:
                    accolade = accolades_available[1]

                accolades_used.append(accolade)

                accolade_formatted = accolade if is_after_03 else accolade.replace('AL ', 'A.L. ').replace('NL ', 'N.L. ') 
                accolade_text = self._text_image(
                    text = accolade_formatted,
                    size = (1800,480),
                    font = super_season_accolade_font,
                    alignment = "center",
                )
                accolade_text = accolade_text.resize((375,100), Image.Resampling.LANCZOS)
                accolade_text = accolade_text.rotate(accolade_rotation, expand=1, resample=Image.BICUBIC)
                accolade_text_images.append( (accolade_text, (x_position, y_position), accolade) )
                x_position += x_incremental
                y_position += accolade_spacing

        # BACKGROUND IMAGE LOGO
        num_accolades = max(len(accolade_text_images),1)
        num_accolades_str = "" if is_after_03 else f"-{num_accolades}"
        ss_type_index = self.set.super_season_image_index
        super_season_image = Image.open(self._template_img_path(f'Super Season-{ss_type_index}{num_accolades_str}'))

        # ORDER 04/05 ACCOLADES BY TEXT LENGTH
        if is_after_03:
            coordinates = [tup[1] for tup in accolade_text_images]
            sorted_accolade_img_and_text = sorted([(tup[0], tup[2]) for tup in accolade_text_images], key=lambda a: len(a[1]), reverse=True)
            accolade_text_images = [(sorted_accolade_img_and_text[index][0], coordinates[index], sorted_accolade_img_and_text[index][1]) for index in range(0, len(accolade_text_images))]

        # PASTE ACCOLADES
        for accolade_img, paste_coordinates, _ in accolade_text_images:
            super_season_image.paste(colors.BLACK, paste_coordinates, accolade_img)

        # YEAR
        if self.stats_period.is_multi_year:
            font_scaling = 0 if is_after_03 else 40
            if self.stats_period.is_multi_year:
                year_string = self.year_range_str
                font_size = 130 + font_scaling
            super_season_year_font = ImageFont.truetype(super_season_year_path, size=font_size)
        else:
            year_string = '’{}'.format(str(self.year)[2:4]) if is_after_03 else str(self.year)
        year_text = self._text_image(
            text = year_string,
            size = (750,540) if is_after_03 else (1125,600),
            font = super_season_year_font,
            alignment = "left",
            rotation = 0 if is_after_03 else 7
        )
        year_text = year_text.resize((180,180), Image.Resampling.LANCZOS)
        year_paste_coords = self.set.super_season_year_paste_coordinates(is_multi_year=self.stats_period.is_multi_year)
        year_color = self.set.super_season_year_text_color
        super_season_image.paste(year_color, year_paste_coords, year_text)

        # ADJUSTMENTS TO 00/01 Y COORDINATES
        y_coord_adjustment = ( (3 - num_accolades) * 55 ) if self.set.is_00_01 and num_accolades < 3 else 0

        # RESIZE
        super_season_image = super_season_image.resize(self.set.template_component_size(TemplateImageComponent.SUPER_SEASON), Image.Resampling.LANCZOS)
        return super_season_image, y_coord_adjustment

    def _super_season_classic_expanded_image(self) -> Image.Image:
        """Creates image for optional super season attributes for Classic/Expanded sets.
        
        Args:
          None

        Returns:
            PIL image object for super season logo + text.
        """

        # COLORS
        primary_color = self._team_color_rgbs(is_secondary_color=self.image.use_secondary_color, team_override=self.team_override_for_images)
        secondary_color = self._team_color_rgbs(is_secondary_color=not self.image.use_secondary_color, team_override=self.team_override_for_images)

        # SECONDARY COLOR BACKGROUND
        index = self.set.super_season_image_index
        secondary_color_bg = Image.open(self._template_img_path(f'Super Season-{index}-SECONDARY-BG'))
        ss_image = Image.new('RGBA', secondary_color_bg.size)
        ss_image.paste(secondary_color, (0,0), secondary_color_bg)

        # PRIMARY COLOR BORDER
        primary_color_border = Image.open(self._template_img_path(f'Super Season-{index}-PRIMARY-BG'))
        ss_image.paste(primary_color, (0,0), primary_color_border)

        # BASEBALL
        baseball = Image.open(self._template_img_path(f'Super Season-{index}-BASEBALL'))
        ss_image.paste(baseball, (0,0), baseball)

        # WHITE FRAME
        white_frame = Image.open(self._template_img_path(f'Super Season-{index}-WHITE-FRAME'))
        ss_image.paste(white_frame, (0,0), white_frame)

        # TEXT
        if self.stats_period.is_full_career: ss_text = 'CAREER'
        elif self.stats_period.is_multi_year: ss_text = 'SUPER-SEASONS'
        else: ss_text = 'SUPER-SEASON'
        white_text = Image.open(self._template_img_path(f'Super Season-{index}-TEXT-{ss_text}'))
        ss_image.paste(white_text, (0,0), white_text)

        # ACCOLADES
        accolade_font_path = self._font_path('HelveticaNeueLtStd107ExtraBlack', extension='otf')
        accolade_font = ImageFont.truetype(accolade_font_path, size=150)
        accolade_font_small = ImageFont.truetype(accolade_font_path, size=115)
        use_dark_text = self._use_dark_text(is_secondary=not self.image.use_secondary_color)
        accolade_color = colors.BLACK if use_dark_text else colors.WHITE
        y_position = 302
        x_position = 72
        soft_length_cap = self.set.super_season_text_length_cutoff()
        hard_length_cap = soft_length_cap + 4
        accolades = [a for a in self.accolades if len(a) <= hard_length_cap]
        for accolade in accolades[0:3]:
            is_over_soft_cap = len(accolade) > soft_length_cap
            font = accolade_font_small if is_over_soft_cap else accolade_font
            accolade_text = self._text_image(
                text = accolade,
                size = (1065,150),
                font = font,
                alignment = "center",
            )
            accolade_text = accolade_text.resize((355, 50), Image.Resampling.LANCZOS)
            ss_image.paste(accolade_color, (x_position, y_position + (5 if is_over_soft_cap else 0)), accolade_text)
            y_position += 55

        # SEASON TEXT
        if not self.stats_period.is_full_career:
            year_font_path = self._font_path('HelveticaNeueLtStd107ExtraBlack', extension='otf')
            year_font = ImageFont.truetype(year_font_path, size= 220 if self.stats_period.is_multi_year else 290)
            text = self.year_range_str
            year_text_img = self._text_image(
                text = text,
                size = (735,633),
                font = year_font,
                alignment = "center",
            )
            year_text_img = year_text_img.resize((245, 211), Image.Resampling.LANCZOS)
            is_text_too_light = self._use_dark_text(is_secondary=not self.image.use_secondary_color)
            season_text_color = primary_color if is_text_too_light else secondary_color
            ss_image.paste(season_text_color, (133, 88 if self.stats_period.is_multi_year else 79), year_text_img)

        # TEAM LOGO
        if not self.image.hide_team_logo:
            logo_name = self.team.logo_name(year=self.median_year, is_alternate=False, set=self.set.value, is_dark=self.image.is_dark_mode)
            team_logo_path = self._team_logo_path(name=logo_name)
            team_logo = Image.open(team_logo_path).convert("RGBA")
            team_logo = team_logo.resize((125,125), Image.Resampling.LANCZOS)
            team_logo = self._add_drop_shadow(image=team_logo, blur_radius=10)
            ss_image.paste(team_logo, (185,465), team_logo)

        # RESIZE
        size = self.set.template_component_size(TemplateImageComponent.SUPER_SEASON)
        ss_image = ss_image.resize(size, Image.Resampling.LANCZOS)

        return ss_image

    def _rookie_season_image(self) -> Image.Image:
        """Creates image for optional rookie season logo.

        Args:
          None

        Returns:
          PIL image object for rookie season logo + year.
        """

        # BACKGROUND IMAGE LOGO
        rookie_season_image = Image.open(self._template_img_path(f'{self.set.template_year}-Rookie Season'))

        # ADD YEAR
        first_year = str(min(self.stats_period.year_list))
        year_font_path = self._font_path('SquareSlabSerif')
        year_font = ImageFont.truetype(year_font_path, size=70)
        for index, year_part in enumerate([first_year[0:2],first_year[2:4]]):
            is_suffix = index > 0
            year_text = self._text_image(
                text = year_part,
                size = (150,150),
                font = year_font,
                alignment = "left"
            )
            location_original = self.set.template_component_paste_coordinates(TemplateImageComponent.ROOKIE_SEASON_YEAR_TEXT)
            x_adjustment = 230 if is_suffix else 0
            paste_location = (location_original[0] + x_adjustment, location_original[1])
            rookie_season_image.paste(year_text,paste_location,year_text)

        # RESIZE
        logo_size = self.set.template_component_size(TemplateImageComponent.ROOKIE_SEASON)
        rookie_season_image = rookie_season_image.resize(logo_size, Image.Resampling.LANCZOS)

        return rookie_season_image

    def _postseason_image(self) -> Image.Image:
        """Creates image for optional postseason edition logo.

        Args:
          None

        Returns:
          PIL image object for postseason logo + year(s).
        """

        # LOGO
        # WORLD SERIES HAS A DEDICATED LOGO PER YEAR (EX: team_logos/WS-2026.png) THAT INCLUDES THE YEAR.
        # FALL BACK TO THE GENERIC POSTSEASON LOGO IF THERE IS NONE
        world_series_logo_path = self._world_series_logo_path()
        if world_series_logo_path:
            logo_size = self.set.template_component_size(TemplateImageComponent.POSTSEASON)
            return Image.open(world_series_logo_path).resize(logo_size, Image.Resampling.LANCZOS)
        postseason_logo_image = Image.open(self._template_img_path('Postseason'))

        # ADD YEAR(S)
        if not self.stats_period.is_full_career:

            # BACKGROUND RED RECTANGLE
            box_width, box_height = self.set.template_component_size(TemplateImageComponent.POSTSEASON_YEAR_TEXT_BOX)
            red_rect_image = self._rectangle_image(width=box_width, height=box_height, fill="#c44242")
            red_rect_paste_coords = self.set.template_component_paste_coordinates(TemplateImageComponent.POSTSEASON_YEAR_TEXT_BOX)
            postseason_logo_image.paste(red_rect_image, red_rect_paste_coords)

            # DEFINE YEAR TEXT
            year_range = self.year_range_str
            year_str = year_range if self.stats_period.is_multi_year else self.year

            year_font_path = self._font_path('HelveticaNeueLtStd107ExtraBlack', extension='otf')
            font_size = 120 if self.stats_period.is_multi_year else 140
            year_font = ImageFont.truetype(year_font_path, size=font_size)
            year_text = self._text_image(
                text = year_str,
                size = (box_width, box_height),
                font = year_font,
                alignment='center'
            )
            year_text_x, year_text_y = self.set.template_component_paste_coordinates(TemplateImageComponent.POSTSEASON_YEAR_TEXT)
            if self.stats_period.is_multi_year:
                year_text_y += 10
            postseason_logo_image.paste(year_text, (year_text_x, year_text_y), year_text)

        # RESIZE
        logo_size = self.set.template_component_size(TemplateImageComponent.POSTSEASON)
        postseason_logo_image = postseason_logo_image.resize(logo_size, Image.Resampling.LANCZOS)

        return postseason_logo_image

    def _world_series_logo_path(self) -> Optional[str]:
        """Path to the World Series logo, if the period is isolated to the World Series and the logo exists.
        Multi-year/career cards use the year the player had the most World Series games in."""
        year = self.stats_period.postseason_round_year or self.stats_period.year_int
        if self.stats_period.postseason_round != PostseasonRound.WORLD_SERIES or year is None:
            return None
        path = self._team_logo_path(f'WS-{year}')
        return path if os.path.isfile(path) else None

    def _wbc_image(self) -> Image.Image:
        """Identifies year and creates image for optional WBC edition logo.

        Args:
          None
        
        Returns:
            PIL image object for WBC logo + year.
        """

        if not self.wbc_year:
            return None

        # SEARCH IN WBC FOLDER FOR UNIQUE YEARS
        # CREATE A DICT OF YEAR: WBC YEAR, ALSO ADDING THE PREVIOUS YEAR AS AN OPTION FOR EACH IN CASE OF OFF-BY-ONE YEARS (EX: 2006 LOGO USED FOR 2005 CARD)
        wbc_logo_folder_path = os.path.join(os.path.dirname(__file__), 'countries', 'wbc', 'tournament_logos')
        
        # LOAD LOGO BASED ON WBC YEAR
        wbc_logo_image = Image.open(os.path.join(wbc_logo_folder_path, f'WBC-{self.wbc_year}.png'))
        logo_size = self.set.template_component_size(TemplateImageComponent.WBC)
        wbc_logo_image = wbc_logo_image.resize(logo_size, Image.Resampling.LANCZOS)

        # ADD DROP SHADOW TO MAKE LOGO POP AGAINST BACKGROUND
        wbc_logo_image = self._add_drop_shadow(image=wbc_logo_image, blur_radius=10)

        return wbc_logo_image
         
    def _add_icons_to_image(self, player_image:Image.Image) -> Image.Image:
        """Add icon images (if player has icons) to existing player_image object.
           Only for >= 2003 sets.

        Args:
          player_image: Current PIL image object for Showdown card.

        Returns:
          Updated PIL Image with icons for player.
        """

        # DONT ADD IF NO ICONS OR IS CLASSIC/EXPANDED (ICONS ARE ADDED IN NAME TEXT FUNCTION)
        if not self.set.has_icons or self.set.is_showdown_bot:
            return player_image

        # ITERATE THROUGH AND PASTE ICONS
        for index, icon in enumerate(self.icons):
            position = self.set.icon_paste_coordinates(index+1)
            icon_img_path = self._template_img_path(f'{self.set.template_year}-{icon.value}')
            icon_image = Image.open(icon_img_path)

            # IN 2004/2005, ICON LOCATIONS DEPEND ON PLAYER POSITION LENGTH
            # EX: 'LF/RF' IS LONGER STRING THAN '3B'
            if self.set.is_04_05:
                positions_list = self.positions_and_defense_for_visuals.keys()
                positions_over_4_char = len([pos for pos in positions_list if len(pos) > 4 and self.is_hitter])
                offset = 0
                if len(positions_list) > 1:
                    # SHIFT ICONS TO RIGHT
                    additional_padding = 40 * positions_over_4_char if positions_over_4_char > 0 else 0
                    offset = 135 + additional_padding
                elif positions_over_4_char > 0:
                    offset = 75
                elif 'CA' in positions_list:
                    offset = 30
                position = (position[0] + offset, position[1])

            player_image.paste(icon_image, self._coordinates_adjusted_for_bordering(position), icon_image)

        return player_image

    def _icon_image_circle(self, text:str, size:tuple[int,int] = (75,75)) -> Image.Image:
        """For CLASSIC and EXPANDED sets, generate a circle image with text for the icons.

        Args:
          text: String to show on the icon
          size: Size of the icon image

        Returns:
          PIL Image for with icon text and background circle.
        """
        # CIRCLE
        bg_color = self._team_color_rgbs(is_secondary_color=not self.image.use_secondary_color, team_override=self.team_override_for_images)
        text_color = colors.BLACK if self._use_dark_text(is_secondary=not self.image.use_secondary_color) else colors.WHITE
        icon_color_override = self._chart_color_override(is_secondary=not self.image.use_secondary_color)
        if icon_color_override:
            bg_color, text_color = icon_color_override
        icon_img = Image.new('RGBA',(220,220))
        draw = ImageDraw.Draw(icon_img)
        x1 = 20
        y1 = 20
        x2 = 190
        y2 = 190       
        draw.ellipse((x1, y1, x2, y2), fill=bg_color)

        # ADD TEXT
        font_path = self._font_path('Helvetica-Neue-LT-Std-97-Black-Condensed-Oblique')
        font = ImageFont.truetype(font_path, size=120)
        text_img = self._text_image(text=text,size=(210,220),font=font,alignment='center')
        icon_img.paste(text_color, (0,60), text_img)
        icon_img = icon_img.resize(size, Image.Resampling.LANCZOS)

        return icon_img
        
    def _add_additional_logo(self, image:Image.Image) -> Image.Image:
        """Add CC/RS/SS/PS logo to existing player_image object.
           Only for 2000/2001 sets (and WBC on 02+ sets).

        Args:
          image: Current PIL image object for Showdown card.

        Returns:
          Updated PIL Image with logos added above the chart.
        """
        additional_logo = self._additional_logo_image()
        if additional_logo:
            logo, paste_coordinates = additional_logo
            image.paste(logo, self._coordinates_adjusted_for_bordering(paste_coordinates), logo)
        return image

    def _additional_logo_image(self) -> Optional[tuple[Image.Image, tuple[int,int]]]:
        """The card's edition logo (CC/RS/SS/PS/ASG/WBC) and where it goes on a regular card.
           Only for 2000/2001 sets (and WBC on 02+ sets).

        Returns:
          Tuple of the logo image and its paste coordinates (regular card space), or None.
        """

        # ADD LOGO FOR 02+ SETS FOR WBC
        if not self.set.is_00_01 and self.image.special_edition == SpecialEdition.WBC:
            wbc_logo = self._wbc_image()
            if wbc_logo:
                return wbc_logo, self.set.template_component_paste_coordinates(TemplateImageComponent.WBC)
            return None
        
        # ONLY FOR 00/01 SETS
        if not self.set.is_00_01:
            return None
        
        # DEFINE COORDINATES, START WITH ROOKIE SEASON DESTINATION AND EDIT FOR OTHERS
        match self.image.edition:
            case Edition.ROOKIE_SEASON:
                template_component = TemplateImageComponent.ROOKIE_SEASON
            case Edition.POSTSEASON:
                template_component = TemplateImageComponent.POSTSEASON
            case Edition.WBC:
                template_component = TemplateImageComponent.WBC
            case _:
                # USE ROOKIE SEASON AS DEFAULT FOR OTHER EDITIONS
                template_component = TemplateImageComponent.ROOKIE_SEASON
        
        paste_coordinates = self.set.template_component_paste_coordinates(template_component)
        if self.image.edition != Edition.ROOKIE_SEASON and self.set == Set._2001:
            # MOVE LOGO TO THE RIGHT
            paste_coordinates = (paste_coordinates[0] + 30, paste_coordinates[1])
        if self.set == Set._2000:
            # MOVE LOGO ABOVE TEAM LOGO AND SLIGHTLY TO THE LEFT
            y_movement = -35 if self.image.edition == Edition.SUPER_SEASON else 0
            x_movement = -35 if self.image.edition == Edition.SUPER_SEASON else 0
            paste_coordinates = (paste_coordinates[0] - 25 + x_movement, paste_coordinates[1] + y_movement)

        # LOGO
        match self.image.edition:
            case Edition.ALL_STAR_GAME:
                logo_name = f'ASG-{self.stats_period.last_year}'
                logo_size_x, logo_size_y = self.set.template_component_size(TemplateImageComponent.TEAM_LOGO)
                logo_path = self._team_logo_path(name=logo_name)

                match logo_name:
                    case 'ASG-2022':
                        logo_size_x += 85
                        logo_size_y += 85
                    case 'ASG-2025':
                        logo_size_x += 85
                        logo_size_y += 85
                        paste_coordinates = (paste_coordinates[0] - 50, paste_coordinates[1] - 10)
                    case 'ASG-2026':
                        logo_size_x += 50
                        logo_size_y += 50
                        paste_coordinates = (paste_coordinates[0] - 30, paste_coordinates[1] - 20)
                
                logo_size = (logo_size_x, logo_size_y)
                return Image.open(logo_path).convert("RGBA").resize(logo_size, Image.Resampling.LANCZOS), paste_coordinates
            case Edition.COOPERSTOWN_COLLECTION:
                logo_name = 'CCC'
                logo_size = self.set.template_component_size(TemplateImageComponent.TEAM_LOGO)
                logo_path = self._team_logo_path(name=logo_name)
                return Image.open(logo_path).convert("RGBA").resize(logo_size, Image.Resampling.LANCZOS), paste_coordinates
            case Edition.SUPER_SEASON:
                super_season_img, y_adjustment = self._super_season_image()
                paste_coordinates_x, paste_coordinates_y = paste_coordinates
                return super_season_img, (paste_coordinates_x, paste_coordinates_y - 220 + y_adjustment)
            case Edition.ROOKIE_SEASON:
                return self._rookie_season_image(), paste_coordinates
            case Edition.POSTSEASON:
                return self._postseason_image(), paste_coordinates
            case Edition.WBC:
                wbc_logo = self._wbc_image()
                return (wbc_logo, paste_coordinates) if wbc_logo else None
            case _:
                return None

    def _command_image_and_paste_location(self) -> tuple[Image.Image, tuple[int, int]]:
        """The Onbase/Control badge and where it's pasted on the (template-sized) card. Showdown Bot
        sets draw it; the rest use a full-card overlay for the command, pasted at the corner."""
        paste_location = self.set.template_component_paste_coordinates(TemplateImageComponent.COMMAND)
        if self.set.is_showdown_bot:
            command_image = self._command_image()
            if self.is_hitter:
                paste_location = (paste_location[0] + 15, paste_location[1])
        else:
            type = 'Pitcher' if self.is_pitcher else 'Hitter'
            command_image = Image.open(self._template_img_path(f"{self.set.template_year}-{type}-{str(self.chart.command)}"))
        return command_image, self._coordinates_adjusted_for_bordering(coordinates=paste_location, is_forced=True)

    def _command_image(self) -> Image.Image:
        """For CLASSIC and EXPANDED sets, create onbase/control image asset dynamically

        Args:
          None

        Returns:
          PIL image object for Control/Onbase 
        """

        # BACKGROUND CONTAINER IMAGE
        img_type_suffix = self.command_type
        dark_mode_suffix = '-DARK' if self.image.is_dark_mode else ''
        background_img = Image.open(self._template_img_path(f'{self.set.template_year}-{img_type_suffix}{dark_mode_suffix}'))
        font_path = self._font_path('HelveticaNeueLtStd107ExtraBlack', extension='otf')
        command = str(self.chart.command)
        num_chars_command = len(command)
        size = 170 if self.is_pitcher else 155
        font = ImageFont.truetype(font_path, size=size)

        # ADD TEXT
        fill_color = self._team_color_rgbs(is_secondary_color=self.image.use_secondary_color, team_override=self.team_override_for_images)
        fill_color_hex = self._rbgs_to_hex(rgbs=fill_color)
        
        # SEPARATE 
        for index, char in enumerate(command):
            position_multiplier = 1 if (index + 1) == num_chars_command else -1
            x_position = 0 if num_chars_command == 1 else 35 * position_multiplier
            command_text_img = self._text_image(
                text = char,
                size = (188,210),
                font = font,
                alignment = "center",
            )
            paste_location = (22,43) if self.is_pitcher else (x_position,28)
            background_img.paste(fill_color_hex, paste_location, command_text_img)

        # RESIZE TO 85% OF ORIGINAL SIZE
        img_size = (int(background_img.size[0] * 0.85), int(background_img.size[1] * 0.85))
        background_img = background_img.resize(img_size, Image.Resampling.LANCZOS)

        return background_img

    def _style_image(self) -> Image.Image:
        """ Style image for CLASSIC AND EXPANDED sets. Color scheme matches team colors
        
        Args:
          None

        Returns:
          PIL image with style logo
        """

        color = self._team_color_rgbs(is_secondary_color=self.image.use_secondary_color, team_override=self.team_override_for_images)

        # LOAD BACKGROUND
        theme_suffix = 'DARK' if self.image.is_dark_mode else 'LIGHT'
        bg_image_path = self._template_img_path(f'STYLE-BG-{theme_suffix}')
        bg_image = Image.open(bg_image_path)

        # BACKGROUND
        logo_bg_original = Image.open(self._template_img_path('STYLE-LOGO-BG'))
        logo_bg = self._add_color_overlay_to_img(img=logo_bg_original, color=color)
        logo_bg_paste_coordinates = self.set.template_component_paste_coordinates(TemplateImageComponent.STYLE_LOGO_BG)
        bg_image.paste(logo_bg, logo_bg_paste_coordinates, logo_bg)

        # STYLE LOGO
        style_logo = Image.open(self._template_img_path(f'STYLE-LOGO-{self.set.value}'))
        logo_paste_coordinates = self.set.template_component_paste_coordinates(TemplateImageComponent.STYLE_LOGO)
        bg_image.paste(style_logo, logo_paste_coordinates, style_logo)

        # STYLE TEXT
        style_font_path = self._font_path('HelveticaNeueLtStd107ExtraBlack', extension='otf')
        style_font = ImageFont.truetype(style_font_path, size=155)
        style_text = self._text_image(
            text = self.set.value,
            size = (1800, 300),
            font = style_font,
            alignment = "left"
        )
        style_text = style_text.resize((450,75), Image.Resampling.LANCZOS)
        style_text_color = self.set.template_component_font_color(component=TemplateImageComponent.STYLE_TEXT, is_dark_mode=self.image.is_dark_mode)
        style_text_paste_location = self.set.template_component_paste_coordinates(TemplateImageComponent.STYLE_TEXT)
        bg_image.paste(style_text_color, style_text_paste_location, style_text)
                
        return bg_image

    def _year_container_add_on(self) -> Image.Image:
        """User can optionally add a box dedicated to showing years used for the card.

        Applies to only the following contexts:
            - 2000
            - 2001
            - 2002
            - 2003

        Args:
          None

        Returns:
          PIL image with year range.
        """

        # FLAT BOX STYLED LIKE THE SET'S OWN SET/NUMBER BOX (KEEPS THE OLD TEMPLATE'S FOOTPRINT SO PLACEMENT IS UNCHANGED)
        # 00/01 REUSE THE 2001 SET NUMBER CHIP (151x47) AND ITS TEXT STYLE
        is_00_01 = self.set.is_00_01
        size, box = (165, 61), ((4, 5, 155, 52) if is_00_01 else (4, 5, 157, 52))
        year_img = Image.new('RGBA', size, (0, 0, 0, 0))
        box_fill = self.set.template_component_color(TemplateImageComponent.YEAR_CONTAINER, parallel=self.image.parallel)
        year_img.paste(box_fill, (0, 0), self._rounded_rectangle_mask(size=size, box=box, radius=self.set.year_container_corner_radius))

        # ADD TEXT (SAME FONT AS THE SET TEXT)
        helvetica_neue_cond_bold_path = self._font_path('Helvetica Neue 77 Bold Condensed')
        is_multi_year = len(self.stats_period.year_list) > 1
        single_size, multi_size = (135, 110) if is_00_01 else (165, 130)
        set_font = ImageFont.truetype(helvetica_neue_cond_bold_path, size=multi_size if is_multi_year else single_size)
        year_end = max(self.stats_period.year_list)
        year_start = min(self.stats_period.year_list)
        year_str = f'{year_start}-{year_end}' if len(self.stats_period.year_list) > 1 else f'{year_end}'
        year_text = self._text_image(
            text = year_str,
            size = (600, 300),
            font = set_font,
            alignment = "center"
        )
        multi_year_y_adjustment = 3 if is_multi_year else 0
        year_text = year_text.resize((150,75), Image.Resampling.LANCZOS)
        text_color_component = TemplateImageComponent.SET if is_00_01 else TemplateImageComponent.NUMBER
        year_text_color = self.set.template_component_font_color(text_color_component, is_dark_mode=self.image.is_dark_mode)
        text_y = (17 if is_00_01 else 13) + multi_year_y_adjustment
        year_img.paste(year_text_color, (4, text_y), year_text)

        return year_img

    def _stats_period_type_text_img(self) -> Image.Image:
        """ Date Range or Split text image for partial year cards. Rounded rectangle with text.

        Args: 
          None

        Returns:
          PIL Image showing date range / split being shown on card.
        """

        # OPEN BACKGROUND IMAGE
        theme_ext = ''
        if self.set.is_showdown_bot:
            theme_ext = '-DARK' if self.image.is_dark_mode else '-LIGHT'
        image_name = f"DATE-RANGE-BG{theme_ext}"

        text_size = 120
        text_y_offset = 12
        text_x_offset = -5
        text_length_limit = 19
        match self.set:
            case Set._2002:
                split_image = Image.new('RGBA', (255, 38), color=colors.BLACK)
                text_size = 110
                text_y_offset = 10
            case Set._2003:
                split_image = Image.new('RGBA', (407, 42), color="#E2E2E2")
                text_x_offset = 65 + (30 if self.image.expansion.has_image else 0)
                text_y_offset = 10
            case Set._2004 | Set._2005: 
                split_image = Image.new('RGBA', (300, 46))
            case _: 
                split_image = Image.open(self._template_img_path(image_name)).convert('RGBA')

        # SPLIT TEXT
        font_path = self._font_path('HelveticaNeueLtStd107ExtraBlack', extension='otf')
        font = ImageFont.truetype(font_path, size=text_size)
        
        text = self.stats_period.display_text or ""
        text = text if len(text) < text_length_limit else f"{text[:text_length_limit-3]}.."
        text_color = self.set.template_component_font_color(TemplateImageComponent.SPLIT, is_dark_mode=self.image.is_dark_mode)
        text_image_large = self._text_image(
            text = text,
            size = (1050, 900), # WONT MATCH DIMENSIONS OF RESIZE ON PURPOSE TO CREATE THICKER TEXT
            font = font,
            alignment = "left" if self.set in [Set._2004, Set._2005] else "center",
        )
        text_image = text_image_large.resize((280,240), Image.Resampling.LANCZOS)
        
        text_paste_coords = (0,0) if self.set in [Set._2004, Set._2005] else (text_x_offset, text_y_offset)
        split_image.paste(text_color, text_paste_coords, text_image)

        return split_image

    def _stat_highlights_image(self, sections:Optional[list[list[str]]]=None) -> tuple[Image.Image, tuple[int,int]]:
        """Create image for stat highlights section of card. 

        Args:
          sections: Stat lists sharing the container side by side, split by a divider (ex: a two-way
                    card's hitting and pitching stats). Defaults to the card's own stat highlights.

        Returns:
          Tuple with:
            - PIL image object for stat highlights.
            - Coordinates for pasting to card image.
        """

        # CALCULATE METRIC LIMIT
        is_expansion_img = self.image.expansion.has_image
        is_set_num = self.image.set_number is not None
        is_period_box = self.stats_period.show_text_on_card_image
        is_year_and_stats_period_boxes = self.image.show_year_text and is_period_box
        y_text_offset = 3

        # BACKGROUND IMAGE
        match self.set:
            case Set._2002:
                x_size = 528 if self.stats_period.show_text_on_card_image else 784
                bg_image = Image.new('RGBA', (x_size, 38), color=colors.BLACK)
                y_text_offset = 2
            case Set._2003:
                x_size = 565 if len(sections or []) <= 1 else 850 # TWO-WAY CARDS SHARE THE BAR BETWEEN BOTH SIDES
                bg_image = Image.new('RGBA', (x_size, 45), color="#E2E2E2")
                y_text_offset = 0
            case Set._2004 | Set._2005:
                x_size = 680 if self.stats_period.show_text_on_card_image else 1000
                if not self.image.expansion.has_image:
                    x_size += 100
                bg_image = Image.new('RGBA', (x_size, 46))
            case _:
                size = self.set.stat_highlight_container_size(
                    is_year_and_stats_period_boxes=is_year_and_stats_period_boxes,
                    is_expansion=is_expansion_img,
                    is_set_number=is_set_num,
                    is_period_box=is_period_box,
                    is_multi_year=self.stats_period.is_multi_year,
                    is_full_career=self.stats_period.is_full_career
                )
                bg_image = Image.open(self._template_img_path(f'{self.set.template_year}-STAT-HIGHLIGHTS-{size}'))

        # FONTS
        font_path = self._font_path('HelveticaNeueCondensedBold')
        font = ImageFont.truetype(font_path, size=self.set.stat_highlight_text_size)

        # SIZING: EACH SECTION GETS AN EQUAL SHARE OF THE CONTAINER, SPLIT BY A DIVIDER
        sections = sections or [self.image.stat_highlights_list]
        padding, divider_gap = 5, 24
        x_size_w_padding = bg_image.size[0] - (padding * 2)
        section_width = int((x_size_w_padding - divider_gap * (len(sections) - 1)) / len(sections))
        final_size = (section_width, bg_image.size[1])
        final_size_multiplier = 4
        text_color = self.set.template_component_font_color(component=TemplateImageComponent.STAT_HIGHLIGHTS, is_dark_mode=self.image.is_dark_mode)
        max_text_width = section_width * final_size_multiplier

        def fit_items(items:list[str], max_width:float, prefix:str='') -> str:
            """Join as many items as fit. One too wide is skipped rather than ending the pass, so a shorter, lower-ranked item can still fill the gap."""
            text = prefix
            for item in items:
                if self._font_getsize(font=font, text=f'{text}  {item}')[0] > max_width: continue
                text = f'{text}  {item}'
            return text

        # SETS WITHOUT ICONS (2000-2002) SHOW AWARDS AT THE END OF THE BAR INSTEAD, LIKE THE CARD LIST'S AWARD PLATES
        # AT MOST HALF THE BAR IS GIVEN TO AWARDS SO STATS ALWAYS LEAD
        awards_text = ''
        if not self.set.has_icons and len(sections) == 1:
            awards = list(dict.fromkeys(self.image.award_summary_list or [])) # DEDUPE (SOME SEASONS HAD 2 ALL-STAR GAMES)
            awards_text = fit_items(awards, max_width=max_text_width / 2)

        for index, stats in enumerate(sections):

            # CALCULATE HOW MANY STATS CAN FIT AROUND THE AWARDS
            awards_width = self._font_getsize(font=font, text=awards_text)[0] if awards_text else 0
            full_text = fit_items(stats, max_width=max_text_width - awards_width) + awards_text

            stat_text = self._text_image(
                text = full_text,
                size = (final_size[0] * final_size_multiplier, final_size[1] * final_size_multiplier),
                font = font,
                alignment = "left" if self.set in [Set._2004, Set._2005] or len(sections) > 1 else "center"
            )
            stat_text = stat_text.resize(final_size, Image.Resampling.LANCZOS)
            section_x = padding + index * (section_width + divider_gap)
            bg_image.paste(text_color, (section_x, y_text_offset), stat_text)

            # DIVIDER BEFORE EVERY SECTION AFTER THE FIRST
            if index > 0:
                divider_x = section_x - divider_gap // 2
                inset = bg_image.size[1] // 4
                ImageDraw.Draw(bg_image).line([(divider_x, inset), (divider_x, bg_image.size[1] - inset)], fill=text_color, width=3)

        # DEFINE PASTE COORDINATES
        paste_coordinates = self.set.template_component_paste_coordinates(
            component=TemplateImageComponent.STAT_HIGHLIGHTS, 
            is_multi_year=self.stats_period.is_multi_year, 
            is_full_career=self.stats_period.is_full_career, 
            is_regular_season = self.stats_period.type == StatsPeriodType.REGULAR_SEASON,
            disable_display_text_on_card = self.stats_period.disable_display_text_on_card,
        )

        # IF CLASSIC/EXPANDED, MOVE X DEPENDING ON SET AND EXPANSION IMAGES
        if self.set.is_showdown_bot:
            x_adjustment = 0
            if is_expansion_img: x_adjustment += 110
            if is_set_num: x_adjustment += 112
            paste_coordinates = (paste_coordinates[0] + x_adjustment, paste_coordinates[1])

        return bg_image, paste_coordinates

# ------------------------------------------------------------------------
# AUTOMATED PLAYER IMAGE
# ------------------------------------------------------------------------
    
    def _player_image_layers(self, include_2000_containers:bool=True) -> list[PlayerImageLayer]:
        """Attempts to query google drive for a player image, if 
        it does not exist use siloutte background.

        Args:
          include_2000_containers: Add the 2000 set's name and set containers (two-way cards lay out their own).

        Returns:
          Layers (image, paste coordinates, whether it's card art) in paste order.
        """
        
        # DEFINE FINAL IMAGE
        images_to_paste: list[PlayerImageLayer] = []
        default_img_paste_coordinates = self._coordinates_adjusted_for_bordering((0,0))

        # CHECK FOR USER UPLOADED IMAGE
        player_img_user_uploaded = None
        player_img_user_upload_transparency_pct = 0.0
        # ---- LOCAL/UPLOADED IMAGE OR IMAGE FROM URL -----
        if self.image.source.path or self.image.source.url:
            try:
                player_img_raw = self._load_user_uploaded_player_image()
                player_img_user_uploaded, paste_coords = self._user_uploaded_player_image_crop(player_img_raw)
                if player_img_user_uploaded is not player_img_raw:
                    # RAW UPLOADS CAN BE FULL-RES PHOTOS; DON'T HOLD THEM FOR THE REST OF THE BUILD
                    self._release_images(player_img_raw)
                images_to_paste.append(PlayerImageLayer(player_img_user_uploaded, paste_coords))
                player_img_user_upload_transparency_pct = self._img_transparency_pct(player_img_user_uploaded)
            except Exception as err:
                self.image.error = str(err)

        # ---- IMAGE FROM IMAGE LIBRARIES (SHOWDOWN BOT + USER'S GOOGLE DRIVE FOLDERS) -----
        self.image.source.library_name = None # RESET, RE-RENDERS START FROM A PREVIOUS BUILD'S CARD JSON
        self._has_breakout_frame = False
        self._player_photo_files = ()
        self._player_photo_names = ()
        self._library_file_names = {}
        gdrive_file_versions: dict[str, str] = {}
        drive_client: type[GoogleDriveClient] = GoogleDriveClient
        if player_img_user_uploaded is None:
            is_search_for_universal_img = self.image.parallel != ImageParallel.MYSTERY
            img_components_dict = self._player_image_components_dict()
            if not include_2000_containers:
                img_components_dict.pop(PlayerImageComponent.NAME_CONTAINER_2000, None)
            if self._includes_cutout and not any(c in img_components_dict for c in (PlayerImageComponent.GLOW, PlayerImageComponent.SHADOW)):
                img_components_dict[PlayerImageComponent.CUT] = None
            if is_search_for_universal_img:
                img_components_dict, gdrive_file_versions, drive_client = self._query_image_libraries_for_auto_player_image_urls(components_dict=img_components_dict)

            # ADD SILHOUETTE IF NECESSARY
            non_empty_components = self._downloaded_components(img_components_dict)
            self._player_photo_files = tuple(sorted(str(img_components_dict[component]) for component in non_empty_components))
            self._player_photo_names = tuple(self._library_file_names.get(file, file) for file in self._player_photo_files)
            if len(non_empty_components) == 0:
                img_components_dict[PlayerImageComponent.SILHOUETTE] = self._template_img_path(f'SIL-{self.player_classification}')

            player_imgs = self._automated_player_image_layers(component_img_urls_dict=img_components_dict, gdrive_file_versions=gdrive_file_versions, drive_client=drive_client)
            if len(player_imgs) > 0:
                images_to_paste += player_imgs
            if drive_client is UserDriveClient and self.image.source.type in [ImageSourceType.GOOGLE_DRIVE, ImageSourceType.LOCAL_CACHE]:
                self.image.source.type = ImageSourceType.USER_DRIVE

        # IF 2000, ADD SET CONTAINER AND NAME CONTAINER IF USER UPLOADED IMAGE THATS NOT TRANSPARENT
        if self.set == Set._2000 and include_2000_containers:
            if player_img_user_uploaded and player_img_user_upload_transparency_pct < 0.30 and not self.image.special_edition.hide_2000_player_name:
                name_container = self._2000_player_name_container_image()
                images_to_paste.append(PlayerImageLayer(name_container, (0,0), is_card_art=True))
            set_container = self._2000_player_set_container_image()
            images_to_paste.append(PlayerImageLayer(set_container, default_img_paste_coordinates, is_card_art=True))

        return images_to_paste

    def _automated_player_image_layers(self, component_img_urls_dict:dict, gdrive_file_versions:dict[str, str] = None, drive_client:type[GoogleDriveClient] = GoogleDriveClient) -> list[PlayerImageLayer]:
        """ Download and manipulate player image asset(s) to fit the current set's style.

        Args:
          component_img_urls_dict: Dict of image urls per component.
          gdrive_file_versions: Dict of Google Drive file id -> version (md5 checksum or modified time). Used as the local cache key.
          drive_client: Drive client with access to the matched library's files.

        Returns:
          Layers (image, paste coordinates, whether it's card art) in paste order
        """

        gdrive_file_versions = gdrive_file_versions or {}

        # DOWNLOAD UNCACHED DRIVE FILES IN PARALLEL UP FRONT. DECODING AND LAYERING BELOW STAY SEQUENTIAL.
        gdrive_downloads = self._download_google_drive_files(component_img_urls_dict=component_img_urls_dict, gdrive_file_versions=gdrive_file_versions, drive_client=drive_client)

        player_img_components: list[PlayerImageLayer] = []
        is_img_download_error = False
        breakout_background: Optional[Image.Image] = None
        breakout_player: Optional[Image.Image] = None
        booster_background_found = False
        for img_component in self.image_component_ordered_list:
            
            # ADD SILHOUETTE IF NECESSARY
            if img_component == PlayerImageComponent.SILHOUETTE and is_img_download_error:
                component_img_urls_dict[PlayerImageComponent.SILHOUETTE] = self._template_img_path(f'SIL-{self.player_classification}')
            
            # CHECK FOR IMAGE TYPE
            img_url = component_img_urls_dict.get(img_component, None)
            paste_coordinates = self._coordinates_adjusted_for_bordering(coordinates=(0,0),is_disabled=not img_component.adjust_paste_coordinates_for_bordered)
            paste_offset = self.set.player_image_component_paste_offset(component=img_component, special_edition=self.image.special_edition)
            if paste_offset:
                paste_coordinates = (paste_coordinates[0] + paste_offset[0], paste_coordinates[1] + paste_offset[1])
            if img_url is None and not (img_component.load_source == 'COLOR' and img_component in component_img_urls_dict.keys()):
                continue
            is_shown_as_is = False

            # CARD SIZING
            card_size = self.set.card_size_bordered if self.image.is_bordered and not img_component.adjust_paste_coordinates_for_bordered else self.set.card_size
            card_width, card_height = card_size
            default_card_width, default_card_height = self.set.card_size
            size_growth_multiplier = ( card_width / default_card_width, card_height / default_card_height)
            photo_framing_set = self._photo_framing_set or self.set
            original_crop_size = photo_framing_set.player_image_crop_size(special_edition=self.image.special_edition)
            player_crop_size = (int(original_crop_size[0] * size_growth_multiplier[0]), int(original_crop_size[1] * size_growth_multiplier[1])) if self.image.is_bordered else original_crop_size
            special_crop_adjustment = photo_framing_set.player_image_crop_adjustment(special_edition=self.image.special_edition)
            is_size_increase_bot_set = self.set.is_showdown_bot and (self.image.special_edition == SpecialEdition.ASG_2023 or self.image.parallel == ImageParallel.TEAM_COLOR_BLAST)
            if is_size_increase_bot_set:
                player_crop_size = (1275, 1785) #TODO: MAKE THIS DYNAMIC
                special_crop_adjustment = (0,int((1785 - 2100) / 2))
                if self.image.is_bordered:
                    player_crop_size = (int(player_crop_size[0] * size_growth_multiplier[0]), int(player_crop_size[1] * size_growth_multiplier[1]))
            default_crop_size = card_size

            # MOVE CROP WINDOW IF NECESSARY
            default_crop_adjustment = (0,0)
            if self.set in [Set._2002, Set._2003] and img_component.crop_adjustment_02_03 is not None:
                default_crop_adjustment = img_component.crop_adjustment_02_03
            set_crop_adjustment_for_component = self.set.player_image_component_crop_adjustment(component=img_component, special_edition=self.image.special_edition)
            if set_crop_adjustment_for_component:                
                default_crop_adjustment = set_crop_adjustment_for_component

            # DOWNLOAD IMAGE
            image = None
            match img_component.load_source:
                case "DOWNLOAD":
                    # 1. CHECK FOR IMAGE IN LOCAL CACHE. KEYED ON DRIVE FILE ID + VERSION SO REPLACED/UPDATED FILES ARE NEVER STALE.
                    image = None
                    cached_image_path = self._cached_gdrive_image_path(component=img_component, file_id=img_url, gdrive_file_versions=gdrive_file_versions)
                    if cached_image_path and not self.ignore_cache:
                        try:
                            image = Image.open(cached_image_path)
                            self.image.source.type = ImageSourceType.LOCAL_CACHE
                        except:
                            image = None

                    # 2. CHECK FOR IMAGE IN LOCAL DRIVE
                    if image is None:
                        try: image = Image.open(img_url).convert('RGBA')
                        except: image = None
                        if image:
                            self.image.source.type = ImageSourceType.LOCAL_DRIVE

                    # 3. DOWNLOAD FROM GOOGLE DRIVE IF IMAGE IS NOT FOUND FROM CACHE OR LOCAL DRIVE.
                    if image is None and img_url in gdrive_file_versions:
                        image = self._google_drive_image(file_id=img_url, file=gdrive_downloads.pop(img_url, None), drive_client=drive_client)
                        if image:
                            if cached_image_path:
                                self._cache_downloaded_image(image=image, path=cached_image_path)
                            self.image.source.type = ImageSourceType.GOOGLE_DRIVE

                    # USER LIBRARY IMAGES AT THE BLEED SIZE GET THE SET'S CROP LIKE SHOWDOWN BOT LIBRARY IMAGES.
                    # ANY OTHER SIZE IS SHOWN AS IS, LIKE AN UPLOADED IMAGE, SINCE SET CROP WINDOWS ARE OFFSET FROM THE CARD AREA
                    if image is not None and drive_client is UserDriveClient:
                        image = image.convert('RGBA')
                        if image.size != self.set.player_image_bleed_size:
                            image, paste_coordinates = self._user_uploaded_player_image_crop(image)
                            as_is_size = image.size
                            is_shown_as_is = True
                case "COLOR":
                    if self.image.special_edition == SpecialEdition.ASG_LINES:
                        # GET MOST COMMON COLOR FROM ASG LOGO
                        
                        try:
                            # GRAB MOST COMMON COLOR FROM ASG LOGO
                            logo_path = self._team_logo_path(name=f'ASG-{self.stats_period.last_year or self.year}')
                            with Image.open(logo_path) as logo_image:
                                logo_image = logo_image.convert("RGBA")
                                color_counts = logo_image.getcolors(maxcolors=logo_image.width * logo_image.height)
                            opaque_color_counts = [(count, pixel) for count, pixel in color_counts if pixel[3] > 200 and (pixel[0] * 0.299 + pixel[1] * 0.587 + pixel[2] * 0.114) < 200]
                            _, most_common_rgba = max(opaque_color_counts or color_counts, key=lambda count_and_pixel: count_and_pixel[0])
                            most_common_rgba = (most_common_rgba[0], most_common_rgba[1], most_common_rgba[2], 255)
                            
                            # APPLY TO NEW BACKGROUND IMAGE
                            image = Image.new(mode='RGBA', size=card_size, color=most_common_rgba)
                            opacity_255_scale = int(255 * 0.4)
                            image.putalpha(opacity_255_scale)

                        except Exception as e:
                            print(f"Error detecting color: {e}")
                            
                    elif self.image.is_parallel_multi_colored:
                        colors = [self._team_color_rgbs(is_secondary_color=is_secondary, ignore_team_overrides=True, team_override=self.team_override_for_images) for is_secondary in [False, True]]
                        image = self._gradient_img(colors=colors, size=card_size)
                    else:
                        image = Image.new(mode='RGBA',size=card_size,color=self._parallel_team_color_rgbs())
                case "CARD_ART" | "SILHOUETTE":
                    image = Image.open(img_url).convert('RGBA')
                case "TEAM_LOGOS":
                    if self.image.parallel == ImageParallel.MOONLIGHT:
                        image, paste_coordinates = self.team_logo_for_background(team_override=self.team_override_for_images)
                        image = self._change_image_saturation(image=image, saturation=0.05)
                        player_img_components.append(PlayerImageLayer(image, paste_coordinates, is_card_art=True))
                        continue
                    elif self.image.special_edition == SpecialEdition.ASG_LINES:
                        original_img = Image.open(img_url).convert('RGBA')

                        # CHANGE SIZE DYNAMICALLY
                        # DEPENDS ON TRANSPARENCY PCT
                        transparent_pct = self._img_transparency_pct(original_img)
                        img_size = (1300, 1300) if transparent_pct < 0.45 else (1800, 1800)
                        original_img = original_img.resize(img_size, resample=Image.Resampling.LANCZOS)

                        image = original_img.rotate(12, expand=True, resample=Image.BICUBIC)
                        opacity_255_scale = int(255 * 0.35)
                        image.putalpha(opacity_255_scale)
                        paste_coordinates = (paste_coordinates[0], paste_coordinates[1] - 310)
                    else:
                        image = Image.open(img_url).convert('RGBA').resize((1200,1200), resample=Image.Resampling.LANCZOS)
                case "NAME_CONTAINER":
                    image = self._2000_player_name_container_image()
                case _: 
                    break

            if image is None:
                if img_component.load_source == "DOWNLOAD":
                    is_img_download_error = True
                continue

            # APPLY COLOR, SATURATION, OPACITY ADJUSTMENTS
            image = self._apply_image_component_style_adjustments(image=image, component=img_component)

            # ADJUST SIZE
            size_adjustment_for_set = self.set.player_image_component_size_adjustment(img_component)
            if size_adjustment_for_set:
                new_size = (int(image.size[0] * size_adjustment_for_set), int(image.size[1] * size_adjustment_for_set))
                image = image.resize(size=new_size, resample=Image.Resampling.LANCZOS)
            
            # CROP IMAGE
            if is_shown_as_is:
                # GLOW/SHADOW PAD THE IMAGE ON EVERY SIDE. RE-CENTER TO THE AS IS SIZE SO IT STAYS ALIGNED WITH THE OTHER LAYERS
                if image.size != as_is_size:
                    image = self._img_crop(image, crop_size=as_is_size)
            else:
                crop_size = default_crop_size if img_component.ignores_custom_crop else player_crop_size
                crop_adjustment = default_crop_adjustment if img_component.ignores_custom_crop else special_crop_adjustment
                image = self._img_crop(image, crop_size=crop_size, crop_adjustment=crop_adjustment)
                if crop_size != card_size:
                    image = image.resize(size=card_size, resample=Image.Resampling.LANCZOS)

            # BREAKOUT: HOLD THE BACKGROUND UNTIL THE PLAYER IS LOADED, THE FRAME'S TOP DEPENDS ON WHERE THE PLAYER'S HEAD IS
            if self.image.parallel == ImageParallel.BREAKOUT:
                match img_component:
                    case PlayerImageComponent.BACKGROUND:
                        breakout_background = image
                        continue
                    case PlayerImageComponent.SHADOW | PlayerImageComponent.GLOW | PlayerImageComponent.SILHOUETTE:
                        breakout_player = image

            # SUPER SEASON: FIND LOCATIONS FOR ELLIPSES
            is_super_season_glow = img_component in [PlayerImageComponent.GLOW, PlayerImageComponent.SILHOUETTE] and self.image.special_edition == SpecialEdition.SUPER_SEASON
            if is_super_season_glow:

                # CALCULATE COORDINATES OF ELLIPSES

                # RANDOMIZE Y
                first_letter_name_ord = ord(self.name[0])
                year_ord = ord(str(self.median_year)[-1])
                total_index = min(first_letter_name_ord + year_ord, 179)

                random_bool_1 = total_index < 162
                random_bool_2 = year_ord > 54

                y_cords = {
                    PlayerImageComponent.ELLIPSE_EXTRALARGE: 60 if random_bool_2 else 320,
                    PlayerImageComponent.ELLIPSE_LARGE: 950 if random_bool_2 else 40,
                    PlayerImageComponent.ELLIPSE_MEDIUM: 650 if random_bool_2 else 850,
                    PlayerImageComponent.ELLIPSE_SMALL: 1400 if random_bool_2 else 1300,
                }
                is_reversed_map = {
                    PlayerImageComponent.ELLIPSE_EXTRALARGE: False,
                    PlayerImageComponent.ELLIPSE_LARGE: random_bool_1,
                    PlayerImageComponent.ELLIPSE_MEDIUM: not random_bool_1,
                    PlayerImageComponent.ELLIPSE_SMALL: random_bool_1,
                }
                img_width, _ = image.size
                for ellipse_type, ycord in y_cords.items():
                    is_reversed = is_reversed_map.get(ellipse_type, False)
                    ellipse_circle_image = self._circle_image(size=ellipse_type.frame_size, fill=(0,0,0,0), border_size=5, border_fill=(210,210,210,100))
                    ellipse_width, _ = ellipse_circle_image.size
                    match ellipse_type:
                        case PlayerImageComponent.ELLIPSE_EXTRALARGE:
                            # GET THE RANGE OF PIXELS ON X THAT ARE NOT TRANSPARENT
                            # RETURN MIDDLE OF MIN VS MAX
                            populated_x_coords: int = []
                            for x_cord in range(1, img_width):
                                coordinates = (x_cord, ycord)
                                try:
                                    pixel = image.getpixel(coordinates)
                                    pixel_opacity = pixel[3]
                                except:
                                    break
                                if pixel_opacity > 200: # OUT OF 255
                                    populated_x_coords.append(x_cord)
                            
                            if len(populated_x_coords) > 0:
                                x_cord = int(statistics.median(populated_x_coords))
                            else:
                                x_cord = int(img_width / 2)
                            x_cord = x_cord - int(ellipse_width * 0.5)
                            coordinates_adjusted = (x_cord, ycord)
                            player_img_components.append(PlayerImageLayer(ellipse_circle_image, coordinates_adjusted))
                        case _:
                            # FIND EDGE IN PARTICULAR DIRECTION
                            for x_index in range(1, img_width):
                                x_cord = img_width - x_index if is_reversed else x_index
                                coordinates = (x_cord, ycord)
                                try:
                                    pixel = image.getpixel(coordinates)
                                    pixel_opacity = pixel[3]
                                except:
                                    break
                                if pixel_opacity > 200: # OUT OF 255                                    
                                    ellipse_x_movement_mutliplier = 0.60 if is_reversed else 0.30
                                    x_adjustment = -1 * int(ellipse_width * ellipse_x_movement_mutliplier)
                                    coordinates_adjusted = (int(x_cord + x_adjustment), int(ycord))
                                    player_img_components.append(PlayerImageLayer(ellipse_circle_image, coordinates_adjusted))
                                    break

            # STARS
            has_stars = img_component in [PlayerImageComponent.GLOW, PlayerImageComponent.SILHOUETTE] and self.image.special_edition == SpecialEdition.ASG_2025
            if has_stars:
                stars_image = Image.open(self._card_art_path(PlayerImageComponent.STARS.name))
                centered_paste_coordinates = (750-int(stars_image.size[0]/2),175)
                player_image_adjustment = self.set.player_image_crop_adjustment(special_edition=self.image.special_edition)
                star_paste_coordinates = (centered_paste_coordinates[0] - player_image_adjustment[0], centered_paste_coordinates[1] - player_image_adjustment[1])
                player_img_components.append(PlayerImageLayer(stars_image, star_paste_coordinates, is_card_art=True))

            # PASTE IMAGE
            player_img_components.append(PlayerImageLayer(image, paste_coordinates, is_card_art=img_component.is_card_art, component=img_component))

            # BOOSTER: THE BACKGROUND PHOTO SHOWS THROUGH THE MIDDLE, SO THE FOIL AND LINES GO RIGHT OVER IT
            if self.image.parallel == ImageParallel.BOOSTER and img_component == PlayerImageComponent.BACKGROUND:
                booster_background_found = True
                player_img_components.append(PlayerImageLayer(self._booster_frame_image(size=self.set.card_size, background=image), (0,0), is_card_art=True))

        # BOOSTER: NO BACKGROUND PHOTO FOUND, THE MIDDLE FALLS BACK TO A TEAM COLOR TONE
        if self.image.parallel == ImageParallel.BOOSTER and not booster_background_found:
            player_img_components.insert(0, PlayerImageLayer(self._booster_frame_image(size=self.set.card_size, background=None), (0,0), is_card_art=True))

        # BREAKOUT: FRAME GOES UNDER EVERY OTHER LAYER SO THE PLAYER BREAKS OUT OF IT
        if self.image.parallel == ImageParallel.BREAKOUT:
            frame_image = self._breakout_frame_image(size=self.set.card_size, background=breakout_background, player=breakout_player)
            player_img_components.insert(0, PlayerImageLayer(frame_image, (0,0), is_card_art=True))

        return player_img_components

    def _apply_image_component_style_adjustments(self, image:Image.Image, component:PlayerImageComponent) -> Image.Image:
        """
        Apply style adjustments to image component. 
        Separated as a function because this can apply to both the BG image and the player image.
        
        Args:
            image: PIL image object to apply adjustments to.
            component: Image component to apply adjustments to.

        Returns:
            PIL image object with adjustments applied.
        """

        # COLOR OVERLAY
        primary_color = self._team_color_rgbs(is_secondary_color=self.image.use_secondary_color, ignore_team_overrides=True, team_override=self.team_override_for_images)
        secondary_color = self._team_color_rgbs(is_secondary_color=not self.image.use_secondary_color, ignore_team_overrides=True, team_override=self.team_override_for_images)
        image_component_color_overlay_dict = self.image.special_edition.image_component_color_overlay_dict(primary_color=primary_color, secondary_color=secondary_color)
        color_overlay_for_component = image_component_color_overlay_dict.get(component, None)
        if color_overlay_for_component:
            image = self._add_color_overlay_to_img(img=image, color=color_overlay_for_component)

        # ADJUST SATURATION
        saturation_adjustment = self.image.special_edition.image_component_saturation_adjustments_dict
        saturation_adjustment.update(self.image.parallel.image_type_saturations_dict)
        if len(saturation_adjustment) > 0:
            component_adjustment_factor = saturation_adjustment.get(component, None)
            if component_adjustment_factor:
                image = self._change_image_saturation(image=image, saturation=component_adjustment_factor)

        # ADJUST OPACITY
        if component.opacity < 1.0 and not (self.image.special_edition == SpecialEdition.ASG_LINES and component == PlayerImageComponent.TEAM_COLOR):
            opacity_255_scale = int(255 * component.opacity)
            image.putalpha(opacity_255_scale)

        # SPECIAL CASES
        if self.image.special_edition == SpecialEdition.ASG_2025 and component in [PlayerImageComponent.GLOW, PlayerImageComponent.SILHOUETTE]:
            # ADD BOTH SHADOW AND GLOW TO ASG 2025
            glow_radius = 13
            fg_glow_image = self._add_outer_glow(image=image, color='white', radius=glow_radius, enhancement_factor=2.0, is_faded=True)
            
            return fg_glow_image

        # APPLY GLOW OR SHADOW
        match component:
            case PlayerImageComponent.GLOW:
                radius = int(self.set.player_image_glow_radius * self.image.glow_multiplier)
                image = self._add_outer_glow(image=image, color='white', radius=radius, enhancement_factor=1.75)
            case PlayerImageComponent.SHADOW:
                radius = int(self.set.player_image_shadow_radius * max(self.image.glow_multiplier * 0.75, 1.0)) # DECREASE SLOPE OF RADIUS INCREASE FOR SHADOWS
                image = self._add_outer_glow(image=image, color='black', radius=radius, offset = (self.set.player_image_shadow_radius,self.set.player_image_shadow_radius), enhancement_factor=1.0, is_faded=True)

        return image

    def _query_local_drive_for_auto_images(self, folder_path:str, components_dict:dict[PlayerImageComponent, str], bref_id:str, mlb_id:Optional[int] = None, year:int = None) -> tuple[dict[PlayerImageComponent, str], Optional[ImageMatchScore]]:
        """Attempts to query local drive for a player image, if it does not exist use siloutte background.

        Args:
          folder_path: Path to folder where images are stored.
          components_dict: Dict of all the image types to included in the image.
          bref_id: Unique ID for the player.
          mlb_id: Unique MLB ID for the player.
          year: Year(s) of card.

        Returns:
          Tuple with the dict of image paths per component, and how well they match the card (None if no match).
        """

        # CHECK FOR FOLDER
        if not os.path.exists(folder_path):
            return (components_dict, None)
        
        # CHECK FOR FILES
        files = os.listdir(folder_path)
        if not files:
            return (components_dict, None)

        # SEARCH FILES FOR BREF ID MATCHES
        file_matches_bref_id = [{'id': os.path.join(folder_path, f), 'name': f } for f in files if (f'({bref_id})' in f or (mlb_id and str(mlb_id) in f))]
        return self._img_file_matches_dict(files_metadata=file_matches_bref_id, components_dict=components_dict, bref_id=bref_id, year=year)

    def _downloaded_components(self, components_dict:dict[PlayerImageComponent, str]) -> list[PlayerImageComponent]:
        """Components in the dict that have a matched file to download."""
        return [typ for typ in self.image_component_ordered_list if components_dict.get(typ, None) is not None and typ.is_loaded_via_download]

    def _query_image_libraries_for_auto_player_image_urls(self, components_dict:dict[PlayerImageComponent, str]) -> tuple[dict[PlayerImageComponent, str], dict[str, str], type[GoogleDriveClient]]:
        """Search every image library and use the one whose images best fit the card.

        The user's library order only breaks ties, so an earlier library wins over a later one only
        when its images match the card (year, team, edition, etc.) at least as well.

        Args:
          components_dict: Dict of all the image types to included in the image.

        Returns:
          Tuple with the following:
            Dict of image urls per component (unchanged if no library matched).
            Dict of file id -> version for the matched library's files.
            Drive client with access to the matched library's files.
        """
        local_folder_path = os.getenv('AUTO_IMAGE_PATH')
        best: Optional[tuple[ImageMatchScore, ImageLibrary, dict[PlayerImageComponent, str], dict[str, str], type[GoogleDriveClient]]] = None
        for library in self.image.source.libraries or [ImageLibrary.showdown_bot()]:
            file_versions: dict[str, str] = {}
            if library.is_showdown_bot:
                drive_client = GoogleDriveClient
                if local_folder_path:
                    # USE LOCAL FOLDER AS DIRECTORY
                    matches, score = self._query_local_drive_for_auto_images(folder_path=local_folder_path, components_dict=dict(components_dict), bref_id=self.bref_id, mlb_id=self.mlb_id, year=self.year)
                else:
                    matches, file_versions, score = self._query_google_drive_for_auto_player_image_urls(folder_id=self.set.player_image_gdrive_folder_id, components_dict=dict(components_dict), bref_id=self.bref_id, mlb_id=self.mlb_id, year=self.year)
            else:
                drive_client = UserDriveClient
                matches, file_versions, score = self._query_google_drive_for_auto_player_image_urls(folder_id=library.folder_id, components_dict=dict(components_dict), bref_id=self.bref_id, mlb_id=self.mlb_id, year=self.year, drive_client=drive_client)

            # STRICTLY GREATER, SO TIES KEEP THE LIBRARY THAT IS EARLIER IN THE USER'S ORDER
            if len(self._downloaded_components(matches)) > 0 and score is not None and (best is None or score > best[0]):
                best = (score, library, matches, file_versions, drive_client)

        if best is None:
            return (components_dict, {}, GoogleDriveClient)
        _, library, matches, file_versions, drive_client = best
        self.image.source.library_name = library.name
        return (matches, file_versions, drive_client)

    def _query_google_drive_for_auto_player_image_urls(self, folder_id:str, components_dict:dict[PlayerImageComponent, str], bref_id:str, mlb_id:Optional[int] = None, year:int = None, drive_client:type[GoogleDriveClient] = GoogleDriveClient) -> tuple[dict[PlayerImageComponent, str], dict[str, str], Optional[ImageMatchScore]]:
        """Attempts to query google drive for a player image, if 
        it does not exist use siloutte background.

        Args:
          folder_id: Unique ID for folder in drive (found in URL)
          components_dict: Dict of all the image types to included in the image.
          bref_id: Unique ID for the player.
          mlb_id: Unique MLB ID for the player.
          additional_substring_search_list: List of strings to filter down results in case of multiple results.
          year: Year(s) of card.
          drive_client: Drive client with access to the folder.

        Returns:
          Tuple with the following:
            Dict of image urls per component.
            Dict of file id -> version (md5 checksum, falling back to modified time).
            How well the matched images fit the card (None if no match).
        """

        # GAIN ACCESS TO GOOGLE DRIVE
        file_versions: dict[str, str] = {}
        file_service = drive_client.files_service()
        if file_service is None:
            # IF NO CREDS, RETURN NONE
            return (components_dict, file_versions, None)

        # GET LIST OF FILE METADATA FROM CORRECT FOLDER
        files_metadata = []
        page_token = None
        failure_number = 0
        while True and failure_number < 3:
            try:
                bref_id_cleaned = bref_id.replace("'",'')
                query = f"parents = '{folder_id}' and (name contains '({bref_id_cleaned})'"
                if mlb_id:
                    query += f" or name contains '({mlb_id})'"
                query += ")"
                response = file_service.list(q=query,pageSize=1000,pageToken=page_token,fields="nextPageToken, files(id, name, md5Checksum, modifiedTime)",supportsAllDrives=True,includeItemsFromAllDrives=True).execute()
                new_files_list = response.get('files')
                page_token = response.get('nextPageToken', None)
                files_metadata = files_metadata + new_files_list
                if not page_token:
                    break
            except Exception as err:
                # IMAGE MAY FAIL TO LOAD SOMETIMES
                self.image.error = str(err)
                failure_number += 1
                if isinstance(err, HttpError) and err.resp.status in [403, 404]:
                    # FOLDER MISSING OR NO LONGER SHARED (EX: USER UNSHARED THEIR LIBRARY), RETRYING WON'T HELP
                    break
                continue
            
        
        # LOOK FOR SUBSTRING IN FILE NAMES
        file_matches_metadata_dict, match_score = self._img_file_matches_dict(files_metadata=files_metadata, components_dict=components_dict, bref_id=bref_id, year=year)
        file_versions = {f['id']: f.get('md5Checksum') or f.get('modifiedTime') for f in files_metadata if f.get('id') and (f.get('md5Checksum') or f.get('modifiedTime'))}
        
        return (file_matches_metadata_dict, file_versions, match_score)
    
    def _img_file_matches_dict(self, files_metadata:list[dict], components_dict:dict[PlayerImageComponent, str], bref_id:str, year:int) -> tuple[dict[PlayerImageComponent, str], Optional[ImageMatchScore]]:
        """ Iterate through gdrive files and find matches to the player and other settings defined by user.
         
        Args:
          files_metadata: List of file metadata dicts from google or local drive.
          components_dict: Dict of all the image types to included in the image.
          bref_id: Unique ID for the player.
          year: Year(s) of card.

        Returns:
          Tuple with the dict where the key represents the component type and the value is the file id for download,
          and the combined match score of the chosen files (None if a component has no file).
        """

        # FILTER LIST TO ONLY BREF ID MATCHES FOR IMG COMPONENT TYPE
        component_player_file_matches_dict = {component: [] for component in components_dict.keys() if component.is_loaded_via_download}
        for img_file in files_metadata:
            file_name_key = 'name'
            if file_name_key not in img_file.keys():
                continue
            # LOOK FOR SUBSTRING MATCH
            file_name = img_file[file_name_key]
            num_components_in_filename = len([c for c in components_dict.keys() if f'{c.source_name}-' in file_name])
            bref_id = bref_id.replace("'",'')
            mlb_id = str(self.mlb_id) if self.mlb_id else 'N/A'
            if (bref_id in file_name or mlb_id in file_name) and num_components_in_filename > 0:
                component_name = file_name.split('-')[0].upper()
                try:
                    component = PlayerImageComponent(component_name)
                except ValueError:
                    # USER LIBRARY FILES CAN HAVE A COMPONENT NAME MID-NAME BUT NOT AS THE PREFIX
                    continue
                current_files_for_component = component_player_file_matches_dict.get(component, [])
                if component == PlayerImageComponent.CUT and PlayerImageComponent.CUT not in component_player_file_matches_dict:
                    # COMPONENT IS GLOW OR SHADOW, FIND WHICH ONE AND REPLACE CUT
                    # EFFECTS ARE NOW APPLIED WITHIN THE BOT
                    component = PlayerImageComponent.GLOW if PlayerImageComponent.GLOW in component_player_file_matches_dict.keys() else PlayerImageComponent.SHADOW
                    current_files_for_component = component_player_file_matches_dict.get(component, [])
                current_files_for_component.append(img_file)
                component_player_file_matches_dict[component] = current_files_for_component

        # CHECK THAT THERE ARE MATCHES IN EACH COMPONENT
        num_matches_per_component = [len(matches) for _, matches in component_player_file_matches_dict.items()]
        if len(num_matches_per_component) == 0:
            return (components_dict, None)
        if min(num_matches_per_component) < 1:
            return (components_dict, None)

        # ORDER EACH COMPONENT'S FILE LIST BY HOW WELL IT MATCHES PARAMETERS
        component_img_url_dict: dict[PlayerImageComponent, str] = {}
        component_photo_files: dict[PlayerImageComponent, dict[str, tuple[str, ImageMatchScore]]] = {}
        file_scores: dict[str, ImageMatchScore] = {}
        for component, img_file_list in component_player_file_matches_dict.items():
            img_file_list = sorted(img_file_list, key = lambda i: len(i['name']), reverse=False)
            match_scores: dict[str, ImageMatchScore] = {}
            component_photo_files[component] = {}
            for img_metadata in img_file_list:
                img_id: str = img_metadata.get('id', None)
                img_name: str = img_metadata.get('name', None)

                # ADD MATCH RATE SCORE
                match_scores[img_id] = self._image_name_match_score(img_name=img_name, year=year)
                if img_id and img_name:
                    self._library_file_names[str(img_id)] = img_name

                # FILES NAMED THE SAME AFTER THE COMPONENT PREFIX ARE THE SAME PHOTO (EX: BG-1999-Jeter-... AND CUT-1999-Jeter-...)
                photo_key = os.path.basename(img_name).split('-', 1)[-1]
                component_photo_files[component].setdefault(photo_key, (img_id, match_scores[img_id]))

            file_scores.update(match_scores)

            # GET BEST MATCH
            sorted_matches = sorted(match_scores.items(), key=operator.itemgetter(1), reverse=True)
            file_id = sorted_matches[0][0]
            component_img_url_dict[component] = file_id

        # KEEP COMPONENTS ON THE SAME PHOTO. PICKED SEPARATELY, TIED SCORES (EX: 1999 AND 2001 FOR A 1999-2000 CARD) CAN MIX A BACKGROUND AND CUT FROM DIFFERENT PHOTOS
        shared_photo_keys = set.intersection(*(set(photo_files.keys()) for photo_files in component_photo_files.values()))
        if len(component_photo_files) > 1 and shared_photo_keys:
            # SHORTEST NAME FIRST SO TIES GO TO THE SHORTER FILE NAME, LIKE EACH COMPONENT'S OWN PICK (EX: UNTAGGED OVER "(PAR_RF)" ON A BASE CARD)
            best_photo_key = max(sorted(shared_photo_keys, key=lambda key: (len(key), key)), key=lambda key: sum((photo_files[key][1] for photo_files in component_photo_files.values()), ImageMatchScore()))
            component_img_url_dict = {component: photo_files[best_photo_key][0] for component, photo_files in component_photo_files.items()}

        # UPDATE EXISTING DICT
        components_dict.update(component_img_url_dict)

        return (components_dict, sum((file_scores[file_id] for file_id in component_img_url_dict.values()), ImageMatchScore()))

    def _image_name_match_score(self, img_name:str, year:int) -> ImageMatchScore:
        """Calculate the match score for a given image name.

        Args:
          image_name: Name of image to calculate match rating for.
          year: Year of card.

        Returns:
          Match score for the image name. Parallel/expansion/stats period tags only break ties.
        """

        # CASE-INSENSITIVE, USER LIBRARY FILES CAN HAVE LOWERCASE TAGS (EX: "(cle)")
        img_name_upper = img_name.upper()
        additional_substring_search_list = self._img_match_keyword_list()
        match_score = sum(str(val).upper() in img_name_upper for val in additional_substring_search_list)

        # ADD DISTANCE FROM YEAR                
        year_from_img_name = img_name.split(f"-")[1] if len(img_name.split(f"-")) > 1 else 1000
        is_img_multi_year = len(year_from_img_name) > 4
        if year_from_img_name == year:
            # EXACT YEAR MATCH
            match_score += 1
        elif is_img_multi_year == False:
            try:
                year_img = float(year_from_img_name)
            except (TypeError, ValueError):
                # NON-YEAR SEGMENT (EX: USER LIBRARY FILE "CUT-MINE-(bondsba01).png"), NO YEAR CREDIT
                year_img = None
            if year_img is not None:
                match self.stats_period.team_selection:
                    case TeamSelection.LAST_TEAM: year_self = float(self.stats_period.last_year)
                    case TeamSelection.FIRST_TEAM: year_self = float(self.stats_period.first_year)
                    case _: year_self = float(self.median_year)
                pct_diff = 1 - (abs(year_img - year_self) / year_self)
                match_score += pct_diff

        # ADD TYPE OVERRIDE
        if self.player_type_override:
            if self.player_type_override.override_string.upper() in img_name_upper:
                match_score += 1

        # IMAGE TAGGED FOR A DIFFERENT TYPE (EX: OHTANI "(PITCHER)" IMAGE ON A HITTER CARD), REDUCE ACCURACY
        # WITHOUT THIS, AN UNTAGGED AND A MISMATCHED IMAGE TIE AND THE NAME SORT CAN PICK THE WRONG ONE
        # COMPARES TO THE CARD'S ACTUAL TYPE, NOT THE OVERRIDE, SO A TWO-WAY SIDE (NO OVERRIDE) KEEPS ITS OWN "(HITTER)"/"(PITCHER)" IMAGES
        card_player_type = self.player_type_override or self.player_type
        if any(player_type.override_string.upper() in img_name_upper for player_type in PlayerType if player_type != card_player_type):
            match_score -= 2

        # IF POSTSEASON IMAGE BUT NOT POSTSEASON CARD, REDUCE ACCURACY
        if '(POST)' in img_name_upper and self.stats_period.type != StatsPeriodType.POSTSEASON:
            match_score -= 2

        # IF WBC IMAGE BUT NOT WBC CARD, REDUCE ACCURACY
        if '(WBC_' in img_name_upper and self.image.special_edition != SpecialEdition.WBC:
            match_score -= 2

        # TWO-WAY IMAGES (EX: A PLAYER RE-CENTERED FOR HALF THE CARD) WIN ON TWO-WAY CARDS AND LOSE EVERYWHERE ELSE
        if AutoImageFile.TWO_WAY_TAG in img_name_upper:
            match_score += 2 if self._is_rendering_two_way else -2

        # TIE BREAK TAGS ONLY DECIDE BETWEEN IMAGES THAT ARE OTHERWISE EQUAL (EX: SAME YEAR AND TEAM)
        tie_break = sum(tag in img_name_upper for tag in self._img_tie_break_tags())

        return ImageMatchScore(base=match_score, tie_break=tie_break)

    def _img_tie_break_tags(self) -> list[str]:
        """Auto image file name tags for the card's parallel (ex: "(PAR_RF)"), expansion (ex: "(EXP_TD)"),
        and stats period (ex: "(SP_DATES)"). Each match adds a tie break point, never outranking year/team/etc."""
        tags = [self.image.parallel.image_tag, self.image.expansion.image_tag] + self.stats_period.player_image_tags
        return [tag for tag in tags if tag]

    def _img_match_keyword_list(self) -> list[str]:
        """ Generate list of keywords to match again google drive image

        Args:
          None

        Returns:
          List of keywords to match image fit with card.
        """
        # SEARCH FOR PLAYER IMAGE
        additional_substring_filters = [self.year, f'({self.team.value})',f'({self.team.value})'] # ADDS TEAM TWICE TO GIVE IT 2X IMPORTANCE
        
        # EDITION
        if self.image.edition != Edition.NONE:
            for _ in range(0,3): # ADD 3X VALUE
                additional_substring_filters.append(f'({self.image.edition.value})')

        # PLAYER TYPE OVERRIDE
        if self.player_type_override:
            additional_substring_filters.append(self.player_type_override.override_string)
        
        # DARK MODE
        if self.image.is_dark_mode:
            additional_substring_filters.append('(DARK)')

        # NATIONALITY
        if self.image.special_edition == SpecialEdition.NATIONALITY:
            for _ in range(0,4):
                additional_substring_filters.append(f'({self.nationality.value})') # ADDS NATIONALITY THREE TIMES TO GIVE IT 3X IMPORTANCE
        
        if self.image.special_edition == SpecialEdition.WBC and self.wbc_team and self.wbc_year:
            additional_substring_filters.append(f'{self.wbc_year}') 
            for _ in range(0,4):
                additional_substring_filters.append(f'(WBC_{self.wbc_team.value})') # ADDS TEAM FOUR TIMES TO GIVE IT 4X IMPORTANCE FOR WBC CARDS

        # NON-MLB PLAYERS WILL HAVE ({LEAGUE}_{TEAM}) INSTEAD OF (TEAM)
        if self.league and not self.stats_period.is_mlb:
            additional_substring_filters.append(f'({self.league}_')
        
        # PERIOD TYPE
        if self.stats_period.type.player_image_search_term: 
            additional_substring_filters.append(self.stats_period.type.player_image_search_term)

        return additional_substring_filters

    def _player_image_components_dict(self) -> dict[PlayerImageComponent, str]:
        """ Add card art image paths (ex: Cooperstown, Super Season, Gradient, etc). 
        
        Add empty placeholders for image assets that are loaded from google drive.

        Returns:
          Dict with all components
        """

        # COOPERSTOWN
        is_cooperstown = self.image.edition == Edition.COOPERSTOWN_COLLECTION
        default_components_for_context = {c: self._template_img_path("2000-Name") if c == PlayerImageComponent.NAME_CONTAINER_2000 else None for c in self.set.player_image_components_list() }
        special_components_for_context = {c: self._template_img_path("2000-Name") if c == PlayerImageComponent.NAME_CONTAINER_2000 else None for c in self.set.player_image_components_list(is_special=True) }

        if self.image.parallel.has_special_components:
            # ADD ADDITIONAL COMPONENTS
            if len(self.image.parallel.special_component_additions(self.set.value)) > 0:
                team_logo_name = self.team.logo_name(year=self.median_year)
                special_components_for_context.update({img_component: self._team_logo_path(team_logo_name) if img_component == PlayerImageComponent.TEAM_LOGO else self._card_art_path(relative_path) for img_component, relative_path in self.image.parallel.special_component_additions(self.set.value).items()})
            # EDITING EXISTING COMPONENTS
            replacements_dict = self.image.parallel.special_components_replacements
            for old_component, new_component in replacements_dict.items():
                special_components_for_context.pop(old_component, None)
                special_components_for_context[new_component] = None
            if self.image.parallel.hides_name_container_2000:
                special_components_for_context.pop(PlayerImageComponent.NAME_CONTAINER_2000, None)
            is_asg_and_team_color_blast_dark = ( self.image.special_edition == SpecialEdition.ASG_2023 and self.image.is_dark_mode and self.image.parallel == ImageParallel.TEAM_COLOR_BLAST )
            if self.image.special_edition == SpecialEdition.TEAM_COLOR_BLAST_DARK or is_asg_and_team_color_blast_dark:
                special_components_for_context.pop(PlayerImageComponent.WHITE_CIRCLE, None)
                special_components_for_context[PlayerImageComponent.BLACK_CIRCLE] = self._card_art_path(PlayerImageComponent.BLACK_CIRCLE.name)
            default_components_for_context = special_components_for_context

        if is_cooperstown and not self.set.is_00_01:
            components_dict = special_components_for_context
            components_dict[PlayerImageComponent.COOPERSTOWN] = self._card_art_path('RADIAL' if self.set in [Set._2002, Set._2003] else 'COOPERSTOWN')
            components_dict[PlayerImageComponent.CUSTOM_BACKGROUND] = self._card_art_path('COOPERSTOWN-BROWN-BG')
            return components_dict

        # SUPER SEASON
        if self.image.edition == Edition.SUPER_SEASON and self.set.is_04_05:
            components_dict = special_components_for_context
            components_dict[PlayerImageComponent.DARKENER] = self._card_art_path('DARKENER')
            components_dict[PlayerImageComponent.SUPER_SEASON] = self._card_art_path('SUPER SEASON')
            return components_dict
        
        # ALL STAR 2023
        if self.image.special_edition == SpecialEdition.ASG_2023 and not self.set.is_00_01:
            components_dict = { c:v for c, v in special_components_for_context.items() if not c.is_loaded_via_download }
            components_dict.update({
                PlayerImageComponent.GLOW: None,
                PlayerImageComponent.CUSTOM_BACKGROUND: self._card_art_path(f'ASG-2023-BG-{self.league}'),
            })
            if self.set.is_after_03:
                components_dict[PlayerImageComponent.CUSTOM_FOREGROUND] = self._card_art_path(f'ASG-2023-FG')
            return components_dict
        
        # ALL STAR 2024
        if self.image.special_edition == SpecialEdition.ASG_2024:
            components_dict = { c:v for c, v in special_components_for_context.items() if not c.is_loaded_via_download }
            components_dict.update({
                PlayerImageComponent.SHADOW: None,
                PlayerImageComponent.CUSTOM_BACKGROUND: self._card_art_path(f'ASG-2024-BG-{self.league}'),
                PlayerImageComponent.CUSTOM_FOREGROUND: self._card_art_path(f'ASG-2024-BOTTOM-COLOR'),
                PlayerImageComponent.CUSTOM_FOREGROUND_1: self._card_art_path(f'ASG-2024-TEXAS-TEXT'),
                PlayerImageComponent.CUSTOM_FOREGROUND_2: self._card_art_path(f'ASG-2024-BAR-1'),
                PlayerImageComponent.CUSTOM_FOREGROUND_3: self._card_art_path(f'ASG-2024-BAR-2'),
                PlayerImageComponent.CUSTOM_FOREGROUND_4: self._card_art_path(f'ASG-2024-STAR'),
            })

            # REMOVE PLAYER NAME CONTAINER FOR 2000 SET
            if self.set == Set._2000:
                components_dict.pop(PlayerImageComponent.NAME_CONTAINER_2000, None)

            return components_dict

        # ALL STAR 2025
        if self.image.special_edition == SpecialEdition.ASG_2025:
            components_dict = { c:v for c, v in special_components_for_context.items() if not c.is_loaded_via_download }
            components_dict.update({
                PlayerImageComponent.GLOW: None,
                PlayerImageComponent.CUSTOM_BACKGROUND: self._card_art_path(f'ASG-2025-BG-{self.league}'),
            })
        
            # REMOVE PLAYER NAME CONTAINER FOR 2000 SET
            if self.set == Set._2000:
                components_dict.pop(PlayerImageComponent.NAME_CONTAINER_2000, None)

            return components_dict
        
        # ALL STAR 2026
        if self.image.special_edition == SpecialEdition.ASG_2026:
            components_dict = { c:v for c, v in special_components_for_context.items() if not c.is_loaded_via_download }
            components_dict.update({
                PlayerImageComponent.GLOW: None,
                PlayerImageComponent.CUSTOM_BACKGROUND: self._card_art_path(f'ASG-2026-BG'),
                PlayerImageComponent.CUSTOM_FOREGROUND: self._card_art_path(f'ASG-2026-BG-1-BRICK'),
                PlayerImageComponent.CUSTOM_FOREGROUND_1: self._card_art_path(f'ASG-2026-BG-2-TEAM-DOTS'),
                PlayerImageComponent.CUSTOM_FOREGROUND_2: self._card_art_path(f'ASG-2026-BG-3-BOLT'),
                # PlayerImageComponent.CUSTOM_FOREGROUND_3: self._card_art_path(f'ASG-2026-BG-4-WHITE-DOTS'),
            })

            # REMOVE PLAYER NAME CONTAINER FOR 2000 SET
            if self.set == Set._2000:
                components_dict.pop(PlayerImageComponent.NAME_CONTAINER_2000, None)

            return components_dict

        # WBC/NATIONALITY SPECIAL EDITIONS
        is_wbc = self.image.special_edition == SpecialEdition.WBC and self.wbc_team and self.wbc_year
        if is_wbc or self.image.special_edition == SpecialEdition.NATIONALITY:
            components_dict = { c:v for c, v in special_components_for_context.items() if c not in [PlayerImageComponent.NAME_CONTAINER_2000, PlayerImageComponent.BACKGROUND, PlayerImageComponent.SHADOW] }
            components_dict.update({
                PlayerImageComponent.GLOW: None,
            })
            if not self.set.is_00_01:
                if is_wbc:
                    wbc_specific_nationality = os.path.join(os.path.dirname(__file__), 'countries', 'wbc', 'backgrounds', f"{self.wbc_team.nationality.value}.png")
                    if os.path.exists(wbc_specific_nationality): custom_image_path = wbc_specific_nationality
                    else: custom_image_path = os.path.join(os.path.dirname(__file__), 'countries', 'backgrounds', f"{self.wbc_team.nationality.value}.png")
                else:
                    custom_image_path = os.path.join(os.path.dirname(__file__), 'countries', 'backgrounds', f"{self.nationality.value}.png")
                components_dict[PlayerImageComponent.CUSTOM_BACKGROUND] = custom_image_path
            return components_dict

        if self.image.special_edition == SpecialEdition.ASG_LINES:
            components_dict = default_components_for_context
            # SHADOW REPLACES GLOW (BOTH SOURCE FROM THE SAME CUT IMAGE, HAVING BOTH LEAVES ONE UNMATCHED AND DROPS THE PLAYER IMAGE)
            components_dict.pop(PlayerImageComponent.GLOW, None)
            components_dict[PlayerImageComponent.SHADOW] = None
            components_dict[PlayerImageComponent.TEAM_LOGO] = self._team_logo_path(f'ASG-{self.stats_period.last_year}')
            components_dict[PlayerImageComponent.TEAM_COLOR] = None
            components_dict[PlayerImageComponent.CUSTOM_BACKGROUND] = self._card_art_path(f'ASG-2004-LINES')

            return components_dict

        # CLASSIC/EXPANDED
        if self.set.is_showdown_bot and not is_cooperstown and self.image.parallel == ImageParallel.NONE:
            components_dict = default_components_for_context
            components_dict[PlayerImageComponent.GRADIENT] = self._card_art_path(f"{'DARK' if self.image.is_dark_mode else 'LIGHT'}-GRADIENT")
            return components_dict
        
        return default_components_for_context

    def _cached_gdrive_image_path(self, component:PlayerImageComponent, file_id:str, gdrive_file_versions:dict[str, str] = None) -> Optional[str]:
        """Local cache path for a downloaded Google Drive image, keyed on the file id and its version.
        A new upload (new id) or an in-place replacement (new md5/modified time) produces a new path,
        so a stale image is never served.

        Args:
          component: Image component being loaded.
          file_id: Google Drive file id.
          gdrive_file_versions: Dict of Google Drive file id -> version.

        Returns:
          Path to the cached image, or None if the file is not a versioned Drive file (ex: local drive or template image).
        """
        version = (gdrive_file_versions or {}).get(file_id, None)
        if not version:
            return None
        version_cleaned = re.sub(r'[^\w.-]', '', version)
        return os.path.join(os.path.dirname(__file__), 'image_uploads', f"{component.source_name}-{file_id}-{version_cleaned}.png")

    def _cache_downloaded_image(self, image:Image.Image, path:str) -> None:
        """Store downloaded image to the uploads folder in order to cache it
        
        Args:
          image: PIL Image to cache in uploads folder.
          path: Path for storing the image.

        Returns:
          None
        """
        # LOW PNG COMPRESSION: ~3X FASTER TO WRITE THAN THE DEFAULT, AT THE COST OF A LARGER FILE ON DISK
        image.save(path, compress_level=1)

    def _load_user_uploaded_player_image(self) -> Image.Image:
        """Open the user's uploaded image (local path or url) as RGBA.

        JPEGs are decoded at the smallest power-of-two scale that still covers the bordered
        card size, so a full-resolution phone photo never has to be decoded at full size.

        Args:
          None

        Returns:
          RGBA PIL Image of the user's upload.
        """

        source = self.image.source
        with Image.open(source.open_source(), formats=source.ALLOWED_FORMATS) as raw_image:
            raw_image.draft(None, self.set.card_size_bordered)
            return raw_image.convert('RGBA')

    def _user_uploaded_player_image_crop(self, image:Image.Image) -> tuple[Image.Image, tuple[int,int]]:
        """Crop and center user uploaded player image
        
        Args:
          image: PIL Image to crop and center.

        Returns:
          Tuple with PIL Image and coordinates for pasting.
        """

        # SIMPLY CROP IF NON-BORDERED
        if not self.image.is_bordered:
            return self._center_and_crop(image, self.set.card_size), self._coordinates_adjusted_for_bordering((0,0))

        # CHECK IF IMAGE IS ALREADY SIZED CORRECTLY
        original_size = image.size
        if original_size == self.set.card_size_bordered:
            return image, (0,0)
        
        # IF IMAGE IS SMALLER THAN THE BORDER, CROP TO REGULAR SIZE
        if original_size[0] < self.set.card_size_bordered[0] or original_size[1] < self.set.card_size_bordered[1]:
            return self._center_and_crop(image, self.set.card_size), self._coordinates_adjusted_for_bordering((0,0))
        
        # CROP AND CENTER TO BORDERED SIZE
        return self._center_and_crop(image, self.set.card_size_bordered), (0,0)


# ------------------------------------------------------------------------
# IMAGE HELPER METHODS
# ------------------------------------------------------------------------

    def _template_img_path(self, img_name:str) -> str:
        """ Produces full path string for the image.

        Args:
          img_name: Name of the image, excluding extension.

        Returns:
          string with full image path.
        """

        return os.path.join(os.path.dirname(__file__), 'templates', f'{img_name}.png')

    def _font_path(self, name:str, extension:str = 'ttf') -> str:
        """ Produces full path string for the image.

        Args:
          name: Name of the font, excluding extension.
          extension: Font file extension (ex: ttf, otf)

        Returns:
          String with full font path.
        """

        return os.path.join(os.path.dirname(__file__), 'fonts', f'{name}.{extension}')

    def _card_art_path(self, name:str, extension:str = 'png') -> str:
        """ Produces full path string for the image.

        Args:
          name: Name of the image without the extension
          extension: Image file extension (ex: png, jpg)

        Returns:
          String with full image path.
        """

        if name is None:
            return None
        
        return os.path.join(os.path.dirname(__file__), 'card_art', f'{name}.{extension}')

    def _team_logo_path(self, name:str, extension:str = 'png') -> str:
        """ Produces full path string for the logo image.

        Args:
          name: Name of the image without the extension
          extension: Image file extension (ex: png, jpg)

        Returns:
          String with full image path.
        """

        if self.image.special_edition == SpecialEdition.WBC and self.wbc_team and self.wbc_year:
            logo_name = f'{self.wbc_team.value}{self.wbc_team.logo_extension(self.wbc_year)}.png'
            wbc_logo_path = os.path.join(os.path.dirname(__file__), 'countries', 'wbc', 'team_logos', logo_name)
            if os.path.exists(wbc_logo_path):
                return wbc_logo_path

        fictional_logo_path = self._fictional_logo_path(name=name)
        if fictional_logo_path:
            return fictional_logo_path

        alternate_substring = '-A'
        is_alternate = alternate_substring in name
        path = os.path.join(os.path.dirname(__file__), 'team_logos', f'{name}.{extension}')
        if not os.path.isfile(path) and is_alternate:
            path = path.replace(alternate_substring, '')

        return path

    def _fictional_logo_path(self, name:str) -> Optional[str]:
        """Custom logo standing in for a team logo on a fictional player's card.

        Args:
          name: Name of the logo being loaded, without the extension.

        Returns:
          Full image path. None for real players, logos that aren't the team's (ex: ASG), hidden logos, or a club with no logo file.
        """
        is_team_logo = self.team is not None and name.split('-')[0] == self.team.value
        if not self.fictional or not is_team_logo or self.image.hide_team_logo:
            return None
        return self.fictional.team.logo_path(is_alternate='-A' in name)

    def _coordinates_adjusted_for_bordering(self, coordinates:tuple[int,int], is_disabled:bool = False, is_forced:bool=False) -> tuple[int,int]:
        """Add padding to paste coordinates to account for a border on the image.
         
        Args:
          coordinates: Tuple for original coordinates (ex: (0,0))
          is_disabled: Return coordinates without an update
          is_forced: Return coordinates with an update even if the image is not bordered.

        Returns:
          Updated tuple for adjusted coordinates.
        """

        if (not self.image.is_bordered and not is_forced) or is_disabled:
            return coordinates
        
        padding = self.set.card_border_padding
        return (coordinates[0] + padding, coordinates[1] + padding)

    def _parallel_team_color_rgbs(self, is_accent:bool = False) -> tuple[int,int,int,int]:
        """RGB colors for a team colored parallel's art.

        Args:
          is_accent: Art that takes the other team color when the parallel is multi-colored.

        Returns:
            Tuple with RGB team colors
        """

        is_secondary_color = self.image.parallel_uses_secondary_color or (is_accent and self.image.is_parallel_multi_colored)
        return self._team_color_rgbs(is_secondary_color=is_secondary_color, ignore_team_overrides=True, team_override=self.team_override_for_images)

    def _team_color_rgbs(self, is_secondary_color:bool=False, ignore_team_overrides:bool = False, team_override:Team = None) -> tuple[int,int,int,int]:
        """RGB colors for player team

        Args:
          is_secondary_color: Optionally use secondary color instead of primary.
          ignore_team_overrides: Boolean to optionally skip overrides.
          team_override: Optionally use a different team. Used for some special editions like CC.

        Returns:
            Tuple with RGB team colors
        """

        team = team_override if team_override else self.team

        # NATIONALITY COLOR
        if self.image.special_edition == SpecialEdition.NATIONALITY and not ignore_team_overrides:
            return self.nationality.secondary_color if is_secondary_color else self.nationality.primary_color
        
        if self.image.special_edition == SpecialEdition.WBC and self.wbc_team and not ignore_team_overrides:
            return self.wbc_team.secondary_color if is_secondary_color else self.wbc_team.primary_color
        
        # SPECIAL EDITION COLOR
        special_edition_color = self.image.special_edition.color(league=self.league)
        if special_edition_color and not ignore_team_overrides:
            return special_edition_color
        
        # FICTIONAL CLUB COLORS
        if self.fictional and team_override is None:
            return self.fictional.team.color(is_secondary=is_secondary_color)

        # GRAB FROM CURRENT TEAM COLORS
        return team.color(year=self.median_year, is_secondary=is_secondary_color, is_showdown_bot_set=self.set.is_showdown_bot)

    def _chart_color_override(self, is_secondary:bool) -> Optional[tuple[tuple[int,int,int,int], tuple[int,int,int,int]]]:
        """Fill and text colors for chart elements and icons, if the team overrides them on this set.

        Args:
          is_secondary: True if the chart element is using the team's secondary color.

        Returns:
            Tuple of fill color and text color. None if the element uses the standard team colors.
        """

        if self.set != Set.EXPANDED or not is_secondary or self.image.is_multi_colored:
            return None

        # SPECIAL EDITIONS AND TEAM OVERRIDES REPLACE THE TEAM'S COLORS, SO THERE'S NOTHING TO OVERRIDE
        team_color = self.team.color(year=self.median_year, is_secondary=True)
        if self._team_color_rgbs(is_secondary_color=True, team_override=self.team_override_for_images) != team_color:
            return None

        return self.team.chart_secondary_color_override(year=self.median_year)

    def _team_color_rgb_str(self, is_secondary_color:bool=False, ignore_team_overrides:bool=False) -> str:
        """RGB color string for player team

        Args:
          is_secondary_color: Optionally use secondary color instead of primary.
          ignore_team_overrides: Boolean to optionally skip overrides.

        Returns:
            String with RGB team colors
        """
        red, green, blue, _ = self._team_color_rgbs(is_secondary_color=is_secondary_color, ignore_team_overrides=ignore_team_overrides)
        return f"rgb({red}, {green}, {blue})"

    def _use_dark_text(self, is_secondary:bool, ignore_team_overrides:bool=False) -> bool:
        """Determines if text should be dark or light based on team color.

        Args:
          is_secondary_color: Optionally use secondary color instead of primary.
          ignore_team_overrides: Boolean to optionally skip overrides.

        Returns:
          Boolean for if text should be dark.
        """

        red, green, blue, _ = self._team_color_rgbs(is_secondary_color=is_secondary, ignore_team_overrides=ignore_team_overrides, team_override=self.team_override_for_images)
        brightness = (red*0.299 + green*0.587 + blue*0.114)
        return brightness > 170

    def _img_transparency_pct(self, image: Image.Image) -> float:
        """ Calculate what percent of an image is transparent/transclucent 
        
        Args:
          image: PIL Image to conduct transparency test on.

        Returns:
          Float for percentage of image with transparent pixels.
        """

        if 'A' not in image.getbands():
            return 0.0

        # INDEX = OPACITY (0-255), VALUE = NUMBER OF PIXELS AT THAT OPACITY
        alpha_histogram = image.getchannel('A').histogram()
        num_pixels = sum(alpha_histogram)
        if num_pixels == 0:
            return 0.0

        return sum(alpha_histogram[:200]) / num_pixels

    def _crop_template_image(self, image:Image.Image) -> Image.Image:
        """Crops a full sized template image to it's proper size based on bordered vs unbordered output.

        Args:
          image: PIL image object to edit.

        Returns:
          Cropped PIL image object.
        """

        final_size = self.set.card_size_bordered if self.image.is_bordered else self.set.card_size
        if image.size == final_size:
            return image
        
        return self._img_crop(image, final_size)


# ------------------------------------------------------------------------
# GENERIC IMAGE METHODS
# ------------------------------------------------------------------------

    def _text_image(self, text:str, size:tuple[int,int], font:ImageFont.FreeTypeFont, fill=255, rotation:int=0, alignment:str='left', padding:int=0, padding_y:int=0, spacing:int=3, opacity:float=1, has_border:bool=False, border_color=None, border_size:int=3, overlay_image_path:str=None) -> Image.Image:
        """Generates a new PIL image object with text.

        Args:
          text: string of text to display.
          size: Tuple of image size.
          font: PIL font object.
          fill: Hex color of text body.
          rotation: Degrees of rotation for the text (optional)
          alignment: String (left, center, right) for alignment of text within image.
          padding: Number of pixels worth of padding from image edge.
          padding_y: Number of pixels worth of padding applied vertically
          spacing: Pixels of space between lines of text.
          opacity: Transparency of text.
          has_border: Boolean flag to add border.
          border_color: Color of border.
          border_size: Pixel size of border thickness.
          overlay_image_path: Path of overlay image.
        
        Returns:
          PIL image object with desired text and formatting.
        """

        mode = 'RGBA' if has_border else 'L'
        text_layer = Image.new(mode,size)
        draw = ImageDraw.Draw(text_layer)
        
        # GET TEXT WIDTH
        bbox = draw.textbbox(xy=(0,0), text=text, font=font)
        w = bbox[2] - bbox[0]

        if alignment == "center":
            x = (size[0]-w) / 2.0
        elif alignment == "right":
            x = size[0] - padding - w
        else:
            x = 0 + padding
        y = 0 + padding_y
        # OPTIONAL BORDER
        if has_border:
            y += border_size
            draw.text((x-border_size, y), text, font=font, spacing=spacing, fill=border_color, align=alignment)
            draw.text((x+border_size, y), text, font=font, spacing=spacing, fill=border_color, align=alignment)
            draw.text((x, y-border_size), text, font=font, spacing=spacing, fill=border_color, align=alignment)
            draw.text((x, y+border_size), text, font=font, spacing=spacing, fill=border_color, align=alignment)
        draw.text((x, y), text, font=font, spacing=spacing, fill=fill, align=alignment)
        rotated_text_layer = text_layer.rotate(rotation, expand=1, resample=Image.BICUBIC) if rotation else text_layer

        # OPTIONAL IMAGE OVERLAY
        if overlay_image_path is not None:
            # CREATE BACKGROUND/TRANSPARENCY
            texture_background = Image.open(overlay_image_path).convert('RGBA')
            texture_background = texture_background.crop((0, 0, size[0], size[1]))
            transparent_overlay_image = Image.new('RGBA', texture_background.size, color=(0,0,0,0))
            # ADD TEXT MASK
            mask_img = Image.new('L', texture_background.size, color=255)
            mask_img_draw = ImageDraw.Draw(mask_img)
            mask_img_draw.text((x, y), text, fill=0, font=font, spacing=spacing, align=alignment)
            # CREATE FINAL IMAGE
            combined_image = Image.composite(transparent_overlay_image, texture_background, mask_img)
            combined_image_rotated = combined_image.rotate(rotation, expand=1, resample=Image.BICUBIC) if rotation else combined_image
            return combined_image_rotated
        else:
            return rotated_text_layer

    def _estimate_text_size(self, text:str, font:ImageFont.ImageFont) -> tuple[int,int]:
        """Estimate the length of text in pixels.
        
        Args:
            text: Text to estimate length of.
            font: Font object to use for estimation.

        Returns:
            Tuple with width and height of text.
        """

        # Create an Image object to draw text on
        img = Image.new('RGB', (1, 1), color=(255, 255, 255))
        draw = ImageDraw.Draw(img)
        
        # Calculate the size of the text
        bbox = draw.textbbox((0, 0), text, font=font)

        # Calculate the size of the text
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]
        
        return text_width, text_height

    def _fit_font_to_width(self, text:str, font_path:str, base_size:int, max_width:int, min_scale:float=0.4) -> tuple[ImageFont.ImageFont, float]:
        """Find the largest font size that fits inside a max width.

        Args:
            text: Text to size.
            font_path: Path to the font file.
            base_size: Starting/preferred font size.
            max_width: Maximum text width in pixels.
            min_scale: Minimum font scale relative to base_size.

        Returns:
            Tuple containing:
            - Best-fit font object.
            - Applied size multiplier relative to base_size.
        """

        safe_base_size = max(1, int(base_size))
        min_size = max(1, int(safe_base_size * min_scale))

        low = min_size
        high = safe_base_size
        best_size = min_size

        while low <= high:
            mid = (low + high) // 2
            test_font = ImageFont.truetype(font_path, size=mid)
            text_width, _ = self._estimate_text_size(text, test_font)

            if text_width <= max_width:
                best_size = mid
                low = mid + 1
            else:
                high = mid - 1

        best_font = ImageFont.truetype(font_path, size=best_size)
        size_multiplier = best_size / safe_base_size

        return best_font, size_multiplier

    def _release_images(self, *images:Optional[Image.Image]) -> None:
        """Free the pixel buffers of images that are no longer needed.

        Closing drops the buffer immediately rather than whenever the last reference goes away,
        which keeps the peak (and so what the worker process retains afterward) down while a
        card is composited. Safe to call more than once on the same image.

        Args:
          images: PIL images to release. None entries are ignored.

        Returns:
          None
        """
        for image in images:
            if image is not None:
                image.close()

    def _round_corners(self, image:Image.Image, radius:int) -> Image.Image:
        """Round corners of a given image to a certain radius.

        Args:
          image: PIL image object to edit.
          radius: Number of pixels to round corner.

        Returns:
          PIL image object with desired rounded corners.
        """

        circle = Image.new ('L', (radius * 2, radius * 2), 0)
        draw = ImageDraw.Draw (circle)
        draw.ellipse ((0, 0, radius * 2, radius * 2), fill = 255)
        alpha = Image.new ('L', image.size, 255)
        w, h = image.size

        alpha.paste (circle.crop ((0, 0, radius, radius)), (0, 0))
        alpha.paste (circle.crop ((0, radius, radius, radius * 2)), (0, h-radius))
        alpha.paste (circle.crop ((radius, 0, radius * 2, radius)), (w-radius, 0))
        alpha.paste (circle.crop ((radius, radius, radius * 2, radius * 2)), (w-radius, h-radius))
        image.putalpha (alpha)

        return image

    def _center_and_crop(self, image:Image.Image, crop_size:tuple[int,int]) -> Image.Image:
        """Uses image size to crop in the middle for given crop size.
           Used to automatically center player image background.

        Args:
          image: PIL image object to edit.
          crop_size: Tuple representing width and height of desired crop.

        Returns:
          Centered and cropped PIL image object.
        """

        # IMAGE AND CROP WIDTH/HEIGHT
        width, height = image.size
        crop_width, crop_height = crop_size

        # FIND CLOSEST SIDE (X VS Y)
        x_ratio = crop_width / width
        y_ratio = crop_height / height
        x_diff = abs(x_ratio)
        y_diff = abs(y_ratio)
        scale = x_ratio if x_diff > y_diff else y_ratio
        image = image.resize((int(width * scale), int(height * scale)), Image.Resampling.LANCZOS)

        # CROP THE CENTER OF THE IMAGE
        return self._img_crop(image=image, crop_size=crop_size)

    def _font_getsize(self, font:ImageFont.ImageFont, text:str) -> tuple[int,int]:
        """Get size of text with font.

        Args:
          font: PIL font object.
          text: Text to measure.

        Returns:
          Tuple with width and height of text.
        """

        left, top, right, bottom = font.getbbox(text)
        tw, th = right - left, bottom - top

        return tw, th

    def _img_crop(self, image:Image.Image, crop_size:tuple[int,int], crop_adjustment:tuple[int,int] = (0,0)) -> Image.Image:
        """Crop and image in the center to the given size.

        Args:
          image: PIL image object to edit.
          crop_size: Tuple representing width and height of desired crop.
          crop_adjustment:  Tuple representing width and height adjustment (optional)

        Returns:
          Cropped PIL image object.
        """
        crop_width, crop_height = crop_size
        current_width, current_height = image.size
        width_adjustment, height_adjustment = crop_adjustment
        left = ( (current_width - crop_width) / 2 ) + width_adjustment
        top = ( (current_height - crop_height) / 2 ) + height_adjustment
        right = ( (current_width + crop_width) / 2 ) + width_adjustment
        bottom = ( (current_height + crop_height) / 2 ) + height_adjustment

        # CROP THE CENTER OF THE IMAGE
        return image.crop((left, top, right, bottom))

    def _add_alpha_mask(self, img:Image.Image, mask_img:Image.Image) -> Image.Image:
        """Adds mask to image

        Args:
          img: PIL image to apply mask to
          mask_img: PIL image to take alpha values from

        Returns:
            PIL image with mask applied
        """
        
        alpha = mask_img.getchannel('A')
        img.putalpha(alpha)

        return img

    def _add_color_overlay_to_img(self, img:Image.Image, color:str) -> Image.Image:
        """Adds mask to image with input color.

        Args:
          img: PIL image to apply color overlay to
          color: HEX color for overlay

        Returns:
            PIL image with color overlay
        """

        # CREATE COLORED IMAGE THE SAME SIZE AND COPY ALPHA CHANNEL ACROSS
        colored_img = Image.new('RGBA', img.size, color=color)
        colored_img = self._add_alpha_mask(img=colored_img, mask_img=img)

        return colored_img

    def _gradient_img(self, size:tuple[int,int], colors:list[tuple[int,int,int,int]], type:str='DIAGONAL') -> Image.Image:
        """Create PIL Image with a horizontal gradient of 2 colors

        Args:
          size: Tuple of x and y sizing of output
          colors: List of colors to use. Order determines left -> right.
          type: Type of gradient to produce. Options are 'LINEAR' or 'DIAGONAL' (optional, default is 'LINEAR')

        Returns:
            PIL image with color gradient
        """

        # MAKE OUTPUT IMAGE
        final_image = Image.new('RGBA', size, color=0)
        num_iterations = len(colors) - 1
        w, h = (int(size[0] / num_iterations), size[1])

        match type:
            case 'DIAGONAL':
                full_w = size[0]

                x = np.linspace(-1, 1, full_w)
                y = np.linspace(-1, 1, h)
                xx, yy = np.meshgrid(x, y)

                # Diagonal blend: combines x and y so corners are opposite colors
                # Negate y so top-right = +1 (color[-1]), bottom-left = +1 as well
                blend = (xx - yy) / 2  # range roughly -1 to 1 diagonally
                blend = (blend - blend.min()) / (blend.max() - blend.min())  # normalize 0 to 1

                gradient = np.zeros((h, full_w, 3), np.float32)
                for c in range(3):
                    color_values = np.array([col[c] for col in colors], dtype=np.float32)
                    gradient[:, :, c] = np.interp(blend, np.linspace(0, 1, len(colors)), color_values)

                # # Optional subtle vignette to darken edges slightly
                dist = np.sqrt(xx**2 + yy**2)
                dark = np.clip(1 - dist * 0.05, 0.95, 1.0)
                gradient = (gradient * dark[:, :, np.newaxis]).clip(0, 255).astype(np.uint8)

                final_image = Image.fromarray(gradient).convert("RGBA")

            case 'LINEAR':
                # Original linear behavior
                for index in range(num_iterations):
                    color1 = colors[index]
                    color2 = colors[index + 1]
                    gradient = np.zeros((h, w, 3), np.uint8)
                    gradient[:, :, 0] = np.linspace(color1[0], color2[0], w, dtype=np.uint8)
                    gradient[:, :, 1] = np.linspace(color1[1], color2[1], w, dtype=np.uint8)
                    gradient[:, :, 2] = np.linspace(color1[2], color2[2], w, dtype=np.uint8)
                    sub_image = Image.fromarray(gradient).convert("RGBA")
                    final_image.paste(sub_image, (int(index * w), 0))

        return final_image

    def _breakout_frame_image(self, size:tuple[int,int], background:Optional[Image.Image] = None, player:Optional[Image.Image] = None) -> Image.Image:
        """Backdrop for the Breakout parallel: a textured gray card holding a white, round cornered frame
        around a team color toned background. The player is pasted over it, so anything outside the frame breaks out.

        Laid out in card coordinates, so the card area is the same with or without a border: only the backdrop bleeds out.

        Args:
          size: Size of the card, without any border.
          background: Player background image, already cropped to the card. Falls back to a team color gradient.
          player: Player cut image, already cropped to the card. Used to drop the frame's top below the player's head.

        Returns:
          PIL Image of the full card backdrop, including the bleed.
        """

        width, height = size
        bleed = self.card_bleed
        card = self._breakout_backdrop_image(size=size)

        # FRAME BOUNDS
        border = int(width * 0.022)
        radius = int(width * 0.06)
        frame_bounds = self.set.breakout_frame_bounds
        frame_top = self._breakout_frame_top(player=self._card_area_image(player)) or frame_bounds.min_top
        frame_box = tuple(coordinate + bleed for coordinate in frame_bounds.box(size=size, top=frame_top))
        photo_box = (frame_box[0] + border, frame_box[1] + border, frame_box[2] - border, frame_box[3] - border)
        self._has_breakout_frame = True

        # 00/01: BLACK AND WHITE 2001 STYLE TEAM LOGO ON THE CONCRETE, IN PLACE OF THE TEMPLATE LOGO
        if self.has_breakout_backdrop_name_and_logo:
            team_logo, team_logo_coordinates = self.team_logo_for_background(team_override=self.team_override_for_images, set_override=Set._2001)
            team_logo = self._change_image_saturation(image=team_logo, saturation=0.05)
            team_logo_layer = Image.new('RGBA', card.size, (0, 0, 0, 0))
            team_logo_layer.paste(team_logo, team_logo_coordinates) # ALPHA COMPOSITE SO THE BACKDROP STAYS OPAQUE, A MASKED PASTE BLENDS ITS ALPHA
            card.alpha_composite(team_logo_layer)
        frame_mask = self._rounded_rectangle_mask(size=card.size, box=frame_box, radius=radius)
        photo_mask = self._rounded_rectangle_mask(size=card.size, box=photo_box, radius=radius - border)

        # FRAME SHADOW AND WHITE BORDER
        shadow_mask = ImageChops.offset(frame_mask, border // 2, border).filter(ImageFilter.GaussianBlur(border)).point(lambda a: int(a * 0.45))
        card.paste((0, 0, 0, 255), mask=shadow_mask)
        card.paste((255, 255, 255, 255), mask=frame_mask)

        # TEAM COLOR TONED PHOTO, BACKGROUND STAYS ALIGNED WITH THE PLAYER
        if background:
            grayscale = ImageOps.autocontrast(self._card_area_image(background).convert('L'), cutoff=1).filter(ImageFilter.GaussianBlur(4))
        else:
            grayscale = Image.linear_gradient('L').resize(size).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        card.paste(self._with_bleed(self._team_toned_image(grayscale)), mask=photo_mask)

        # NAME DOWN THE INSIDE LEFT OF THE FRAME, BEHIND THE PLAYER
        name_image, name_padding = self._breakout_name_image(length=frame_box[3] - frame_box[1])
        card.alpha_composite(name_image, dest=(photo_box[0] + border - name_padding, frame_box[1] - name_padding))

        return card

    def _booster_frame_image(self, size:tuple[int,int], background:Optional[Image.Image] = None) -> Image.Image:
        """Layer for the Booster parallel, recreating the 2002 booster pack art: faded halftone dots on silver on the outside
        with two gently curved lines in team color framing the middle, which is left see-through for the background photo.

        Laid out in card coordinates, so the card area is the same with or without a border: the lines and dots carry on into the bleed.

        Args:
          size: Size of the card, without any border.
          background: Player background image, already cropped to the card. When missing, the middle is a team color gradient.

        Returns:
          PIL Image ('RGBA') of the full card layer, including the bleed.
        """

        width, height = size
        bleed = self.card_bleed
        canvas_size = (width + bleed * 2, height + bleed * 2)
        if background and background.size != canvas_size:
            background = self._with_bleed(background)

        # SETS WHOSE TEMPLATE TAKES UP THE RIGHT SIDE: DRAW IN THE OPEN WIDTH ON THE LEFT, THEN EXTEND THE EDGE OVER THE REST
        content_width = int(width * self.set.booster_content_width)
        if content_width >= width:
            return self._booster_content_image(size=size, background=background)
        content_background = background.crop((0, 0, content_width + bleed * 2, canvas_size[1])) if background else None
        content_layer = self._booster_content_image(size=(content_width, height), background=content_background)
        content_right = content_width + bleed
        layer = Image.new('RGBA', canvas_size)
        layer.paste(content_layer.crop((0, 0, content_right, canvas_size[1])), (0, 0))
        layer.paste(content_layer.crop((content_right - 1, 0, content_right, canvas_size[1])).resize((canvas_size[0] - content_right, canvas_size[1])), (content_right, 0))
        return layer

    def _booster_content_image(self, size:tuple[int,int], background:Optional[Image.Image] = None) -> Image.Image:
        """Booster parallel's dotted backdrop, lines, and photo, drawn across the full width given.

        Args:
          size: Size of the area to draw, without any border.
          background: Player background image, already cropped to the area plus the bleed. When missing, the middle is a team color gradient.

        Returns:
          PIL Image ('RGBA') of the layer, including the bleed.
        """

        width, height = size
        edge_inset, bulge = 0.12, 0.12 # LINES START AT THE EDGES AND PINCH IN TOWARD THE MIDDLE
        line_width, trim_width = 0.030, 0.006 # TEAM COLOR LINE, WHITE TRIM ON BOTH SIDES

        def band(inner:float, outer:float) -> Image.Image:
            return self._booster_band_mask(size=size, edge_inset=edge_inset, bulge=bulge, inner=inner, outer=outer)

        # DOTTED BACKDROP, THEN THE PHOTO FILLS THE MIDDLE. EVERYTHING OUTSIDE THE LINES IS BACKDROP
        # OFFSETS ARE MEASURED FROM WHERE THE PHOTO STARTS: POSITIVE GOES TOWARD THE MIDDLE OF THE CARD, NEGATIVE TOWARD THE EDGE
        layer = self._booster_dots_image(size=size)
        if background is None:
            gradient = Image.linear_gradient('L').resize(size).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
            background = self._with_bleed(self._team_toned_image(gradient))
        middle_mask = band(inner=0.0, outer=0.5)
        layer.paste(background, mask=ImageChops.multiply(middle_mask, background.getchannel('A')))

        # SHADOW ON THE BACKDROP, THEN WHITE TRIM AROUND THE TEAM COLOR LINE
        total_width = line_width + trim_width * 2
        shadow_mask = ImageChops.offset(band(inner=0.0, outer=-total_width), 0, int(height * 0.004)).filter(ImageFilter.GaussianBlur(width * 0.006)).point(lambda a: int(a * 0.5))
        layer.paste((0, 0, 0, 255), mask=shadow_mask)
        layer.paste((255, 255, 255, 255), mask=band(inner=0.0, outer=-total_width))
        line_color = self._parallel_team_color_rgbs()
        layer.paste(line_color[:3] + (255,), mask=band(inner=-trim_width, outer=-trim_width - line_width))

        return layer

    def _booster_band_mask(self, size:tuple[int,int], edge_inset:float, bulge:float, inner:float, outer:float) -> Image.Image:
        """Anti-aliased mask of the area between the Booster's curved lines, or a strip along them.

        Each line's distance from its card edge follows a sine arch, so it pinches in toward the middle of the card.
        The two offsets set the area's boundaries relative to the line, as a fraction of card width.
        Past the card's top and bottom the arch carries on, so the lines run on into the bleed.

        Args:
          size: Size of the card area, without any border.
          edge_inset: Distance of the lines from the card edges at the top and bottom, as a fraction of card width.
          bulge: How much further in the lines are at the middle of the card, as a fraction of card width.
          inner: One boundary of the area. Positive is toward the middle of the card, negative toward the card edge.
          outer: The other boundary. inner=0.0, outer=0.5 is the whole middle (the sides meet at the center).

        Returns:
          PIL Image ('L') mask, including the bleed.
        """

        width, height = size
        supersample = 2
        steps = 120
        bleed = self.card_bleed
        canvas_size = (width + bleed * 2, height + bleed * 2)

        def edge_x(y_fraction:float, offset:float) -> float:
            return (edge_inset + bulge * math.sin(math.pi * y_fraction) + offset) * width * supersample

        # ONE POLYGON PER SIDE. THE LEFT SIDE ENDS ARE OFFSET TOWARD THE LEFT EDGE, THE RIGHT SIDE MIRRORS IT
        mask = Image.new('L', (canvas_size[0] * supersample, canvas_size[1] * supersample), 0)
        draw = ImageDraw.Draw(mask)
        bleed_steps = math.ceil(bleed / height * steps) # EXTRA STEPS, THE ONES ON THE CARD DON'T MOVE
        ys = [(i / steps) for i in range(-bleed_steps, steps + bleed_steps + 1)]
        for is_right in [False, True]:
            near = [(edge_x(y, inner), y) for y in ys]
            far = [(edge_x(y, outer), y) for y in reversed(ys)]
            points = [(((width * supersample - x) if is_right else x) + bleed * supersample, (y * height + bleed) * supersample) for x, y in near + far]
            draw.polygon(points, fill=255)

        return mask.resize(canvas_size, resample=Image.Resampling.LANCZOS)

    def _booster_dots_image(self, size:tuple[int,int]) -> Image.Image:
        """Outside of the Booster lines: smooth silver blending into the team color toward the bottom and darkening toward the card edges,
        covered in round, faded halftone dots that fade out toward the bottom. Uses the other team color from the lines when multi-colored.

        Args:
          size: Size of the card area, without any border.

        Returns:
          PIL Image ('RGBA') of the dotted backdrop, including the bleed.
        """

        width, height = size
        is_dark = self.image.is_dark_mode
        base_gray = 90 if is_dark else 185

        # SOFT SILVER THAT BLENDS TO THE TEAM COLOR DOWN THE CARD, DARKER TOWARD EITHER SIDE
        red, green, blue, _ = self._parallel_team_color_rgbs(is_accent=True)
        dark_color = (int(red * 0.35), int(green * 0.35), int(blue * 0.35))
        horizontal = Image.linear_gradient('L').rotate(90).resize(size) # 0 LEFT TO 255 RIGHT
        edge_strength = ImageChops.lighter(horizontal, horizontal.transpose(Image.Transpose.FLIP_LEFT_RIGHT)) # 128 MIDDLE, 255 AT EITHER EDGE
        edge_strength = self._with_bleed(edge_strength.point(lambda v: int(max(v - 150, 0) / 105 * 255 * 0.55)))
        backdrop = Image.new('RGBA', edge_strength.size, (base_gray, base_gray, base_gray + 8, 255))

        # VERTICAL BLEND: SILVER AT THE TOP TO THE TEAM COLOR AT THE BOTTOM
        blend_strength = self._with_bleed(Image.linear_gradient('L').resize(size).point(lambda v: int(v * 0.8)))
        backdrop.paste((red, green, blue, 255), mask=blend_strength)
        backdrop.paste(dark_color + (255,), mask=edge_strength)

        # FADED DOTS, A LIGHT TINT OF THE TEAM COLOR SO THEY SHOW ON THE DARKER SIDES
        dots_mask = self._halftone_grid_mask(size=size).point(lambda a: int(a * 0.30))
        backdrop.paste(tuple(int(c + (255 - c) * 0.6) for c in (red, green, blue)) + (255,), mask=dots_mask)
        return backdrop

    def _halftone_grid_mask(self, size:tuple[int,int]) -> Image.Image:
        """Mask of evenly sized, round halftone dots in a staggered grid that fade out from the top of the card to the bottom.

        Args:
          size: Size of the card area, without any border.

        Returns:
          PIL Image ('L') mask, including the bleed.
        """

        width, height = size
        supersample = 3 # DRAW LARGER AND SCALE DOWN SO THE DOTS STAY ROUND AND SMOOTH
        bleed = self.card_bleed
        canvas_size = (width + bleed * 2, height + bleed * 2)
        mask = Image.new('L', (canvas_size[0] * supersample, canvas_size[1] * supersample), 0)
        draw = ImageDraw.Draw(mask)
        spacing = width * 0.026 * supersample
        radius = spacing * 0.24 # SMALL ENOUGH THAT NEIGHBORS NEVER TOUCH, WHICH READS AS HEXAGONS
        bleed_supersampled = bleed * supersample
        bleed_rows, bleed_columns = math.ceil(bleed_supersampled / (spacing * 0.5)), math.ceil(bleed_supersampled / spacing)
        row_count = int(height * supersample / (spacing * 0.5)) + 2
        for row in range(-bleed_rows, row_count + bleed_rows):
            y = row * spacing * 0.5 + bleed_supersampled
            x_start = -spacing + (spacing * 0.5 if row % 2 else 0) + bleed_supersampled # STAGGER EVERY OTHER ROW
            for column in range(-bleed_columns, int(width * supersample / spacing) + 3 + bleed_columns):
                x = x_start + column * spacing
                draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=255)
        mask = mask.resize(canvas_size, resample=Image.Resampling.LANCZOS)

        # FADE FROM FULL STRENGTH AT THE TOP TO FAINT AT THE BOTTOM
        fade = self._with_bleed(Image.linear_gradient('L').resize(size).point(lambda v: int(255 * (1 - 0.8 * v / 255))))
        return ImageChops.multiply(mask, fade)

    def _breakout_name_image(self, length:int) -> tuple[Image.Image, int]:
        """Player's name for the Breakout backdrop: vertical, team toned metallic letters with a white outline
        to match the frame and a drop shadow.

        Args:
          length: Length the name is centered along, the frame's height.

        Returns:
          Tuple
            - PIL Image ('RGBA') of the name, padded on every side for the outline and shadow.
            - Padding in pixels.
        """

        name_text = self._breakout_name_text_image(length=length)
        name_alpha = name_text.getchannel('A')
        padding, shadow_offset = 12, 6
        name_image = Image.new('RGBA', (name_text.width + padding * 2, name_text.height + padding * 2), (0, 0, 0, 0))
        name_image.paste((0, 0, 0, 255), (padding + shadow_offset, padding + shadow_offset), name_alpha.filter(ImageFilter.BLUR))
        name_image.paste((255, 255, 255, 255), (padding, padding), name_alpha.filter(ImageFilter.MaxFilter(11)))
        name_image.alpha_composite(self._team_toned_image(name_text), dest=(padding, padding))

        return name_image, padding

    def _breakout_name_text_image(self, length:int) -> Image.Image:
        """Rotated name text with the 2000 name texture, sized to fit 88% of the length. Long names wrap
        first and last name onto two lines rather than shrinking to an unreadable size.

        Args:
          length: Length the name is centered along.

        Returns:
          PIL Image ('RGBA') of the rotated name.
        """

        name = self.name_for_visuals.upper()
        first, last = self.split_name(name=name, is_nickname=self.is_using_nickname)
        font_path = self._font_path('Helvetica-Neue-LT-Std-93-Black-Extended-Oblique')
        max_length, line_thickness = int(length * 0.88), 135
        draw = ImageDraw.Draw(Image.new('L', (1, 1)))

        def fitted_font(text:str, base_size:int, min_size:int) -> ImageFont.FreeTypeFont:
            """Largest font from base_size down to min_size where every line fits"""
            for size in range(base_size, min_size - 1, -5):
                font = ImageFont.truetype(font_path, size=size)
                bbox = draw.multiline_textbbox((0, 0), text, font=font, align='center')
                if bbox[2] - bbox[0] <= max_length:
                    return font
            return ImageFont.truetype(font_path, size=min_size)

        # ONE LINE UNLESS IT HAS TO SHRINK PAST READABLE, THEN WRAP FIRST AND LAST NAME
        text, thickness = name, line_thickness
        font = fitted_font(text=text, base_size=127, min_size=95)
        is_wrapped = bool(first and last) and draw.textbbox((0, 0), text, font=font)[2] > max_length
        if is_wrapped:
            text, thickness = f"{first}\n{last}", line_thickness * 2
            font = fitted_font(text=text, base_size=115, min_size=60)

        # CENTER THE LINES ACROSS THE NAME'S THICKNESS, WITH ROOM BETWEEN LINES FOR THE OUTLINE
        spacing = int(font.size * 0.35) if is_wrapped else 3
        bbox = draw.multiline_textbbox((0, 0), text, font=font, spacing=spacing, align='center')
        padding_y = int((thickness - (bbox[3] - bbox[1])) / 2 - bbox[1])

        return self._text_image(
            text = text,
            size = (length, thickness),
            font = font,
            rotation = 90,
            alignment = "center",
            padding_y = padding_y,
            spacing = spacing,
            overlay_image_path = self._template_img_path('2000-Name-Text-Background')
        )

    def _team_toned_image(self, image:Image.Image) -> Image.Image:
        """Duotone an image in the team color: shadows go to a dark shade, midtones to the color, highlights to a light tint.
        Transparency is kept.

        Args:
          image: PIL Image to tone.

        Returns:
          PIL Image ('RGBA') toned in the team color.
        """

        red, green, blue, _ = self._parallel_team_color_rgbs()
        dark_color = (int(red * 0.25), int(green * 0.25), int(blue * 0.25))
        light_color = tuple(int(c + (255 - c) * 0.7) for c in (red, green, blue))
        toned_image = ImageOps.colorize(image.convert('L'), black=dark_color, white=light_color, mid=(red, green, blue)).convert('RGBA')
        if image.mode == 'RGBA':
            toned_image.putalpha(image.getchannel('A'))

        return toned_image

    def _breakout_backdrop_image(self, size:tuple[int,int]) -> Image.Image:
        """Card behind the Breakout frame: poured concrete with halftone dots fading in from the corners.
        Dots match the frame and name, unless multi-color is picked, where they use the other team color.

        Args:
          size: Size of the card, without any border.

        Returns:
          PIL Image ('RGBA') of the backdrop, including the bleed.
        """

        # SEEDED PER PLAYER SO RE-RENDERS KEEP THE SAME PITS
        rng = random.Random(f'{self.bref_id}-{self.year}')
        concrete = self._concrete_texture_image(size=size, base_gray=60 if self.image.is_dark_mode else 150, rng=rng)
        backdrop = self._with_bleed(concrete, mode='symmetric').convert('RGBA') # MIRRORED SO THE TEXTURE HAS NO SEAM
        dot_color = self._parallel_team_color_rgbs(is_accent=True)
        backdrop.paste(dot_color[:3] + (255,), mask=self._halftone_corners_mask(size=size).point(lambda a: int(a * 0.40)))

        return backdrop

    def _concrete_texture_image(self, size:tuple[int,int], base_gray:int, rng:random.Random) -> Image.Image:
        """Grayscale poured concrete: layered noise from broad mottling to fine grain, with small air holes and light aggregate specks.

        Args:
          size: Size of the texture.
          base_gray: Average gray value (0-255).
          rng: Random generator placing the holes and specks.

        Returns:
          PIL Image ('L') of the texture.
        """

        width, height = size

        # LAYER NOISE FROM BROAD TO FINE. EACH (SCALE, WEIGHT) IS NOISE DRAWN AT 1/SCALE SIZE AND UPSCALED
        octaves = [(220, 0.15), (60, 0.25), (16, 0.30), (4, 0.15), (1, 0.15)]
        texture, total_weight = None, 0.0
        for scale, weight in octaves:
            noise = Image.effect_noise((max(width // scale, 1), max(height // scale, 1)), 64).resize(size, resample=Image.Resampling.BICUBIC)
            total_weight += weight
            texture = noise if texture is None else Image.blend(texture, noise, weight / total_weight)
        texture = ImageOps.autocontrast(texture, cutoff=0.5).point(lambda v: base_gray + int((v - 128) * 0.24))

        # AIR HOLES WITH A LIGHT LOWER RIM
        holes, rims = Image.new('L', size, 0), Image.new('L', size, 0)
        holes_draw, rims_draw = ImageDraw.Draw(holes), ImageDraw.Draw(rims)
        for _ in range(width * height // 2500):
            x, y, r = rng.randrange(width), rng.randrange(height), rng.choice([1, 1, 2, 2, 3, 4])
            rims_draw.ellipse((x - r + 1, y - r + 1, x + r + 1, y + r + 1), fill=rng.randint(40, 90))
            holes_draw.ellipse((x - r, y - r, x + r, y + r), fill=rng.randint(70, 150))
        texture = ImageChops.add(texture, rims.filter(ImageFilter.GaussianBlur(0.8)))
        texture = ImageChops.subtract(texture, holes.filter(ImageFilter.GaussianBlur(0.6)))

        # DARKEN THE EDGES
        vignette = Image.radial_gradient('L').resize(size).point(lambda v: 255 - int(max(v - 120, 0) * 0.55))
        return ImageChops.multiply(texture, vignette)

    def _halftone_corners_mask(self, size:tuple[int,int]) -> Image.Image:
        """Mask of halftone dots that are largest in the top left and bottom right corners and fade out toward the middle.

        Args:
          size: Size of the card area, without any border.

        Returns:
          PIL Image ('L') mask, including the bleed.
        """

        width, height = size
        bleed = self.card_bleed
        mask = Image.new('L', (width + bleed * 2, height + bleed * 2), 0)
        draw = ImageDraw.Draw(mask)
        spacing = int(width * 0.012)
        bleed_rows = math.ceil(bleed / spacing)
        for y in range(-bleed_rows * spacing, height + spacing + bleed_rows * spacing, spacing):
            for x in range(-spacing - bleed_rows * spacing, width + spacing + bleed_rows * spacing, spacing):
                dot_x = x + (spacing // 2 if (y // spacing) % 2 else 0) # OFFSET ROWS
                bottom_right_strength = 1 - math.hypot((width - dot_x) / width, (height - y) / height) / 1.05
                top_left_strength = 1 - math.hypot(dot_x / width, y / height) / 0.75
                radius = spacing * 0.5 * max(bottom_right_strength, top_left_strength, 0) ** 1.6
                if radius > 0.6:
                    center_x, center_y = dot_x + bleed, y + bleed
                    draw.ellipse((center_x - radius, center_y - radius, center_x + radius, center_y + radius), fill=255)

        return mask

    def _breakout_frame_top(self, player:Optional[Image.Image]) -> Optional[float]:
        """Top of the Breakout frame as a fraction of card height, a little below the top of the player's head so it breaks out.
        Thin objects like bats are skipped by looking for the first row as wide as a head.

        Args:
          player: Player cut image, already cropped to the card.

        Returns:
          Fraction of card height for the top of the frame. None if there's no player to find.
        """

        if player is None:
            return None

        # SHRINK ALPHA SO EACH PIXEL IS THE PLAYER'S COVERAGE OF A 10x10 BLOCK
        scale = 10
        alpha = player.getchannel('A').point(lambda a: 255 if a > 200 else 0)
        small_alpha = alpha.resize((max(alpha.width // scale, 1), max(alpha.height // scale, 1)), resample=Image.Resampling.BOX)
        small_width = small_alpha.width
        coverage = list(small_alpha.getdata())
        min_head_width = small_width * 0.07
        for row in range(small_alpha.height):
            row_coverage = coverage[row * small_width:(row + 1) * small_width]
            if sum(1 for value in row_coverage if value > 127) >= min_head_width:
                return (row / small_alpha.height) + 0.06

        return None

    @property
    def card_bleed(self) -> int:
        """Pixels a bordered card extends past the card area on every side. 0 when not bordered."""
        return self.set.card_border_padding if self.image.is_bordered else 0

    def _card_area_image(self, image:Optional[Image.Image]) -> Optional[Image.Image]:
        """Trims a full-bleed layer down to the card area, so what's measured from it doesn't change with a border.

        Args:
          image: PIL Image the size of the card, with or without the bleed.

        Returns:
          PIL Image the size of the card.
        """

        if image is None or image.size == self.set.card_size:
            return image
        bleed = self.card_bleed
        return image.crop((bleed, bleed, image.width - bleed, image.height - bleed))

    def _with_bleed(self, image:Image.Image, mode:str = 'edge') -> Image.Image:
        """Extends an image past the card area by the bleed, leaving the card area untouched.

        Args:
          image: PIL Image of the card area.
          mode: How to fill the bleed, a numpy pad mode. 'edge' repeats the outer pixels, 'symmetric' mirrors the image.

        Returns:
          PIL Image including the bleed.
        """

        bleed = self.card_bleed
        if bleed == 0:
            return image
        pixels = np.array(image)
        padding = ((bleed, bleed), (bleed, bleed)) + (((0, 0),) if pixels.ndim == 3 else ())
        return Image.fromarray(np.pad(pixels, padding, mode=mode))

    def _rounded_rectangle_mask(self, size:tuple[int,int], box:tuple[int,int,int,int], radius:int) -> Image.Image:
        """Anti-aliased mask of a round cornered rectangle.

        Args:
          size: Size of the mask.
          box: (left, top, right, bottom) of the rectangle.
          radius: Corner radius.

        Returns:
          PIL Image ('L') mask.
        """

        # DRAW AT 2X AND SCALE DOWN TO SMOOTH THE CORNERS
        supersample = 2
        mask = Image.new('L', (size[0] * supersample, size[1] * supersample), 0)
        ImageDraw.Draw(mask).rounded_rectangle([c * supersample for c in box], radius=radius * supersample, fill=255)
        return mask.resize(size, resample=Image.Resampling.LANCZOS)

    def _change_image_saturation(self, image:Image.Image, saturation:float) -> Image.Image:
        """Adjust an image's saturation.

        Args:
          image: PIL Image to update saturation for.
          saturation: Float from 0.0-1.0 where 1.0 is full color, 0.0 is greyscale.

        Returns:
          Updated PIL Image with changed saturation.
        """

        if saturation == 1.0:
            return image
        
        img_enhance = ImageEnhance.Color(image)
        image = img_enhance.enhance(saturation)

        return image

    def _download_google_drive_files(self, component_img_urls_dict:dict, gdrive_file_versions:dict[str, str], drive_client:type[GoogleDriveClient] = GoogleDriveClient) -> dict[str, BytesIO]:
        """ Concurrently download every Drive image component that isn't already in the local cache.
        Only the raw file bytes are fetched here, so a single full-size image is decoded at a time afterwards.

        Args:
          component_img_urls_dict: Dict of image urls per component.
          gdrive_file_versions: Dict of Google Drive file id -> version. Only these ids are Drive files.
          drive_client: Drive client with access to the files.

        Returns:
          Dict of file id -> downloaded file. Failed downloads are omitted.
        """
        file_ids = []
        for component, file_id in component_img_urls_dict.items():
            if component.load_source != "DOWNLOAD" or file_id not in gdrive_file_versions or file_id in file_ids:
                continue
            cached_image_path = self._cached_gdrive_image_path(component=component, file_id=file_id, gdrive_file_versions=gdrive_file_versions)
            if cached_image_path and os.path.exists(cached_image_path) and not self.ignore_cache:
                continue
            file_ids.append(file_id)

        if len(file_ids) == 0:
            return {}

        with ThreadPoolExecutor(max_workers=len(file_ids)) as executor:
            files = executor.map(lambda file_id: self._download_google_drive_file(file_id=file_id, drive_client=drive_client), file_ids)
            return {file_id: file for file_id, file in zip(file_ids, files) if file is not None}

    def _download_google_drive_file(self, file_id:str, drive_client:type[GoogleDriveClient] = GoogleDriveClient) -> Optional[BytesIO]:
        """ Download a Google Drive file's raw bytes. Safe to call from multiple threads.

        Args:
          file_id: Unique file id for the image.
          drive_client: Drive client with access to the file.

        Returns:
          File contents, or None if the download failed.
        """

        # EACH CALL GETS ITS OWN SERVICE, THE UNDERLYING HTTP CLIENT ISN'T THREAD-SAFE
        file_service = drive_client.files_service()
        if file_id is None or file_service is None:
            return None

        try:
            request = file_service.get_media(fileId=file_id, supportsAllDrives=True)
            file = BytesIO()
            downloader = MediaIoBaseDownload(file, request)
            done = False
            while done is False:
                status, done = downloader.next_chunk()
            file.seek(0)
            return file
        except Exception as err:
            # IMAGE MAY FAIL TO LOAD SOMETIMES
            self.image.error = str(err)
            return None

    def _google_drive_image(self, file_id:str, file:Optional[BytesIO] = None, drive_client:type[GoogleDriveClient] = GoogleDriveClient) -> Optional[Image.Image]:
        """ Decode a Google Drive image, downloading it first if it wasn't already.

        Args:
          file_id: Unique file id for the image.
          file: Already downloaded file contents, if available.
          drive_client: Drive client with access to the file.

        Returns:
          PIL Image for the file, or None if it couldn't be loaded.
        """

        file = file or self._download_google_drive_file(file_id=file_id, drive_client=drive_client)
        if file is None:
            return None

        try:
            return Image.open(file).convert("RGBA")
        except Exception as err:
            self.image.error = str(err)
            return None

    def _rectangle_image(self, width:int, height:int, fill:str) -> Image.Image:
        """Create a new rectangle image with a particular color.

        Args:
          width: Width of the rectangle.
          height: Height of the rectangle.
          fill: Fill color of the rectangle.

        Returns:
          PIL Image for colored rectangle.
        """

        rect_image = Image.new("RGB", (width, height), fill)

        return rect_image

    def _circle_image(self, size:int, fill:tuple|str, border_size:int, border_fill:tuple|str) -> Image.Image:
        """Create a new circle image with a particular fill and size.

        Args:
          size: Radius of the circle.
          fill: Fill color of the circle.
          border_size: Size of the border.
          border_fill: Fill color of the border.

        Returns:
          PIL Image for circle.
        """

        image = Image.new('RGBA', (size, size), (0,0,0,0))
        draw = ImageDraw.Draw(image)
        
        # OUTER CIRCLE: DRAW THE FULL CIRCLE WITH BORDER COLOR
        outer_bounds = (0, 0, size - 1, size - 1)
        draw.ellipse(outer_bounds, fill=border_fill)
        
        # INNER CIRCLE: DRAW A SMALLER CIRCLE INSET BY BORDER_WIDTH, FILLED WITH TRANSPARENT (ERASING THE INTERIOR)
        inner_bounds = (border_size, border_size, size - border_size - 1, size - border_size - 1)
        draw.ellipse(inner_bounds, fill=fill)
    
        return image

    def _add_drop_shadow(self, image:Image.Image, blur_radius:int = 15, color: float | tuple[float, ...] | str | None = 0) -> Image.Image:
        """
        Add a drop shadow to an image.

        Args:
            image: PIL image to add shadow to.
            blur_radius: Radius of the shadow.
            color: Color of the shadow.

        Returns:
            PIL Image with drop shadow.
        """

        # ADD OPACITY PADDING TO IMAGE
        image_width, image_height = image.size
        image_w_padding = Image.new("RGBA", ( image_width + (blur_radius * 2), image_height + (blur_radius * 2) ))
        image_w_padding.paste(image, (blur_radius, blur_radius) )
        
        # CREATE A BLANK BACKGROUND IMAGE THAT IS SLIGHTLY LARGER THAN THE ORIGINAL IMAGE
        background = Image.new("RGBA", image_w_padding.size)

        # GET ALPHA FOR THE ORIGINAL IMAGE
        alpha = image_w_padding.split()[-1]
        alpha_blur = alpha.filter(ImageFilter.BoxBlur(blur_radius))
        shadow = Image.new(mode="RGB", size=alpha_blur.size, color=color)
        shadow.putalpha(alpha_blur)

        # PASTE THE SHADOW AND ORIGINAL IMAGE ONTO THE BACKGROUND
        background.paste(shadow, (0,0), shadow)
        background.paste(image_w_padding, (0,0), image_w_padding)

        return background

    def _add_outer_glow(self, image: Image.Image, color: tuple[int, int, int, int] = (255, 255, 255, 255), radius: int = 15, offset:tuple[int,int] = (0,0), enhancement_factor:float = 1.0, is_faded:bool = False) -> Image.Image:
        """
        Apply an outer glow effect to an image.

        Args:
            image: PIL image to add glow to.
            color: Color of the glow (RGBA).
            radius: Radius of the glow.
            offset: Offset of the glow.
            enhancement_factor: Factor to enhance the brightness of the glow.
            is_faded: Boolean flag to fade the glow from top to bottom (useful on shadows)

        Returns:
            PIL Image with outer glow.
        """
        # CREATE A BLANK IMAGE WITH PADDING FOR THE GLOW EFFECT
        image_width, image_height = image.size
        total_width = int(image_width + 2 * radius)
        total_height = int(image_height + 2 * radius)
        padded_image = Image.new("RGBA", (total_width, total_height), (0, 0, 0, 0))
        padded_image.paste(image, (radius, radius))

        # CREATE A MASK FOR THE GLOW EFFECT
        mask = Image.new("L", padded_image.size, 0)
        alpha = image.split()[3]
        mask.paste(alpha, (radius, radius))

        # APPLY A GAUSSIAN BLUR TO THE MASK
        blurred_mask = mask.filter(ImageFilter.GaussianBlur(radius))
        enhanced_blurred_mask = ImageEnhance.Brightness(blurred_mask).enhance(enhancement_factor)

        # USE FADE IF APPLICABLE
        if is_faded:
            gradient = Image.new("L", (1, radius * 2), color=0xFF)
            for y in range(radius * 2):
                gradient.putpixel((0, y), int(255 * (1 - y / (radius * 2))))
            alpha = gradient.resize(padded_image.size)
        else:
            # UNIFORM ALPHA
            alpha = Image.new("L", padded_image.size, 255)
        
        # APPLY THE BLUR TO THE MASK
        faded_mask = ImageChops.multiply(enhanced_blurred_mask, alpha)

        # CREATE A GLOW IMAGE USING THE BLURRED MASK AND THE GLOW COLOR
        glow = Image.new("RGBA", padded_image.size, color)
        glow.putalpha(faded_mask)

        # COMPOSITE THE GLOW WITH THE ORIGINAL IMAGE
        glow.paste(padded_image, (0,0), padded_image)
        
        return glow


# ------------------------------------------------------------------------
# SHOWDOWN IMAGE LIBRARY IMPORT
# ------------------------------------------------------------------------

    def cached_img_link(self) -> str:
        """URL for the cached player image from Showdown Library. 

        Will return None if the image is custom and does not match cache.

        Player can have 4 different types of images:
            - Standard
            - Standard w/ Border
            - Dark Mode (CLASSIC & EXPANDED)
            - Dark Mode w/ Border (CLASSIC & EXPANDED)

        Args:
          None

        Returns:
          URL for image if it exists.
        """
        cached_img_id = self._img_id_for_style()
        if cached_img_id and not self.is_img_processing_required():
            # LOAD DIRECTLY FROM GOOGLE DRIVE
            return f'https://drive.google.com/uc?id={cached_img_id}'
        else:
            return None

    def _img_id_for_style(self) -> str:
        """Unique ID for the google drive image for the player.

        Player can have 4 different types of images:
            - Standard
            - Standard w/ Border
            - Dark Mode (CLASSIC & EXPANDED)
            - Dark Mode w/ Border (CLASSIC & EXPANDED)

        Args:
          None

        Returns:
          Id for image if it exists
        """

        return None  # TODO: ADD IMAGE CACHING FROM FIREBASE STORAGE

    def is_img_processing_required(self) -> bool:
        """Certain attributes about a card dictate when processing a new image is required, 
        even if the card has an image in the Showdown Library.

        List of reasons:
            - Non V1 Card.
            - Custom set number
            - Has special edition (ex: CC, SS, RS)
            - Has variable speed
            - Is a Foil
            - Img Link was provided by user
            - Img Upload was provided by user
            - Set Year Plus 1 Enabled
            - Custom set year
            - Hide Team Logo Enabled
            - Team Colored Chart Enabled (04/05)

        Args:
          None

        Returns:
          Id for image if it exists
        """

        is_not_v1 = self.chart_version != 1
        has_user_uploaded_img = self.image.source.type.is_user_generated
        has_special_edition = self.image.edition.is_not_empty
        has_expansion = self.image.expansion != Expansion.BS
        has_variable_spd_diff = self.is_variable_speed_00_01 and self.set.is_00_01
        set_yr_plus_one_enabled = self.image.add_one_to_set_year and self.set.is_04_05
        has_team_colored_chart = self.image.is_team_colored_chart and self.set.is_04_05
        return has_user_uploaded_img or has_expansion or is_not_v1 or has_special_edition or has_variable_spd_diff or self.image.set_number or self.image.set_year or set_yr_plus_one_enabled or self.image.hide_team_logo or has_team_colored_chart


# ------------------------------------------------------------------------
# EXPORTING
# ------------------------------------------------------------------------

    def save_image(self, image:Image.Image, start_time:datetime, show:bool=False, img_name_prefix:str='', img_name_suffix:str='') -> None:
        """Stores image in proper folder depending on the context of the run.

        Takes ownership of `image`: its pixel buffer is released once it's written, so callers
        must not use it afterward.

        Args:
          image: PIL image object
          start_time: Datetime in which card image processing began.
          show: Boolean flag for whether to open the final image after creation.
          img_name_prefix: Optional prefix added to the image name.
          img_name_suffix: Optional suffix added to the image name.

        Returns:
          None
        """

        name_safe = unidecode.unidecode(self.name).replace(" ", "_").replace("/", "_")
        extension = self.image.file_format.extension
        if self.image.output_file_name is None:
            self.image.output_file_name = f'{name_safe}-{str(datetime.now())}.{extension}'
        if self.image.set_name:
            self.image.output_file_name = f'{img_name_prefix}{self.image.set_number} {name_safe}{img_name_suffix}.{extension}'

        try:
            image = self._opaque_final_image(image)
            image.save(self._output_img_path(self.image.output_file_name), dpi=(300, 300), **self.image.file_format.save_kwargs)

            # BUILD THE THUMBNAIL FROM THE IN-MEMORY IMAGE SO UPLOAD DOESN'T RE-DECODE THE FULL IMAGE
            if self.image.upload_to_supabase:
                self._save_thumbnail(image=image, path=self._output_img_path(self._thumbnail_file_name))

            # OPEN THE IMAGE LOCALLY
            if show:
                image_title = f"{self.name} - {self.year}"
                image.show(title=image_title)
        finally:
            self._release_images(image)

        self._clean_images_directory()

        # CALCULATE LOAD TIME
        end_time = datetime.now()
        self.load_time = round((end_time - start_time).total_seconds(),2)

    def upload_image_to_supabase(self) -> None:
        """Uploads current image and thumbnail to Supabase storage.

        Args:
          None

        Returns:
          None
        """

        if self.image.output_file_name is None:
            print("Image output file name is not set. Skipping upload.")
            return

        img_path = self._output_img_path(self.image.output_file_name)
        card_bucket = 'card_images'
        card_folder_destination = f'users/{self.user_id}' if self.user_id else f'public/{self.set.name}'

        # UPLOAD FULL-SIZE IMAGE
        full_path = f'{card_folder_destination}/{self.image.output_file_name}'
        upload_result_data:dict = upload_to_supabase(
            bucket_name=card_bucket,
            file_path=img_path,
            destination_path=full_path
        )
        self.image.storage_path = upload_result_data.get('path', None)

        # UPLOAD THUMBNAIL
        thumb_filename = self._thumbnail_file_name
        thumb_path = self._output_img_path(thumb_filename)
        try:
            # NORMALLY WRITTEN BY save_image; ONLY FALL BACK TO DECODING THE FULL IMAGE IF IT'S MISSING
            if not os.path.exists(thumb_path):
                with Image.open(img_path) as img:
                    self._save_thumbnail(image=img, path=thumb_path)

            thumb_upload_result = upload_to_supabase(
                bucket_name=card_bucket,
                file_path=thumb_path,
                destination_path=f'{card_folder_destination}/{thumb_filename}'
            )
            self.image.thumbnail_storage_path = thumb_upload_result.get('path', None)
        except Exception as e:
            print(f"Failed to create/upload thumbnail: {e}")
            # Don't fail the whole upload if thumbnail fails
            import traceback
            traceback.print_exc()
        finally:
            if os.path.exists(thumb_path):
                os.remove(thumb_path)

    def _opaque_final_image(self, image:Image.Image) -> Image.Image:
        """Flatten the final card image so it looks the same everywhere it's shown or printed.

        Sets flagged `convert_final_image_to_rgb` drop their alpha as before. Any other transparency
        (2003's player glow, background specks and streaks, parallel backgrounds, and disclaimer
        text) is composited onto white: left transparent, it picked up the page behind it, which
        muddied those cards in dark mode. JPEG can't store alpha at all.

        Takes ownership of `image`: it's released if a new image is returned.

        Args:
          image: Final composited card image.

        Returns:
          RGB image.
        """
        if image.mode == 'RGB':
            return image
        if self.set.convert_final_image_to_rgb or 'A' not in image.getbands():
            flattened = image.convert('RGB')
        else:
            flattened = Image.new('RGB', image.size, colors.WHITE)
            flattened.paste(image, (0, 0), image.getchannel('A'))
        self._release_images(image)
        return flattened

    @property
    def _thumbnail_file_name(self) -> str:
        """File name for the card's thumbnail, derived from the full-size output file name."""
        root, extension = os.path.splitext(self.image.output_file_name)
        return f'{root}-thumb{extension}'

    def _output_img_path(self, file_name:str) -> str:
        """Local path an output file (card image or thumbnail) is written to and uploaded from.

        Args:
          file_name: Name of the file in the output folder.

        Returns:
          Full path in the configured output folder, or the package's image_output folder if none is set.
        """
        output_folder_path = self.image.output_folder_path or os.path.join(os.path.dirname(__file__), 'image_output')
        return os.path.join(output_folder_path, file_name)

    def _save_thumbnail(self, image:Image.Image, path:str) -> None:
        """Save a 200x280-bounded thumbnail of the card image.

        Resizes straight from the source rather than via `copy()` + `thumbnail()`, which would
        hold a second full-size buffer just to shrink it.

        Args:
          image: Full-size card image. Left unmodified.
          path: Where to write the thumbnail.

        Returns:
          None
        """
        thumbnail = ImageOps.contain(image, (200, 280), Image.Resampling.LANCZOS)
        try:
            thumbnail.save(path, dpi=(72, 72), **{'optimize': True, **self.image.file_format.save_kwargs})
        finally:
            self._release_images(thumbnail)

    def _clean_images_directory(self) -> None:
        """Removes all images from output folder that are not the current card. Leaves
           photos that are less than 5 mins old to prevent errors from simultaneous uploads.

        Args:
          None

        Returns:
          None
        """

        # IGNORE CLEANING
        if self.disable_cache_cleaning:
            return

        # FINAL IMAGES
        output_folder_paths = [os.path.join(os.path.dirname(__file__), 'image_output')]
        flask_output_path = os.path.join('static', 'output')
        if os.path.isdir(flask_output_path):
            output_folder_paths.append(flask_output_path)

        for folder_path in output_folder_paths:
            for item in os.listdir(folder_path):
                if item != self.image.output_file_name and item != '.gitkeep':
                    item_path = os.path.join(folder_path, item)
                    is_file_stale = self._is_file_over_mins_threshold(path=item_path, mins=5)
                    if is_file_stale:
                        # DELETE IF UPLOADED/MODIFIED OVER 5 MINS AGO
                        os.remove(item_path)

        # UPLOADED IMAGES (PACKAGE)
        for item in os.listdir(os.path.join(os.path.dirname(__file__), 'image_uploads')):
            if item != '.gitkeep':
                # CHECK TO SEE IF ITEM WAS MODIFIED MORE THAN 2 HOURS AGO.
                item_path = os.path.join(os.path.dirname(__file__), 'image_uploads', item)
                is_file_stale = self._is_file_over_mins_threshold(path=item_path, mins=120)
                if is_file_stale:
                    # DELETE IF UPLOADED/MODIFIED OVER 2 HOURS AGO
                    os.remove(item_path)

    def _is_file_over_mins_threshold(self, path:str, mins:float = 5.0) -> bool:
        """Checks modified date of file to see if it is older than 5 mins.
           Used for cleaning output directory and image uploads.

        Args:
          path: String path to file in os.
          mins: Number of minutes to check for

        Returns:
            True if file in path is older than 5 mins, false if not.
        """

        datetime_current = datetime.now()
        datetime_uploaded = datetime.fromtimestamp(os.path.getmtime(path))
        file_age_mins = (datetime_current - datetime_uploaded).total_seconds() / 60.0

        return file_age_mins >= mins

    def as_json(self, exclude: dict = None) -> dict:
        """Convert current class to a json"""
        
        return self.model_dump(mode="json", exclude=exclude, exclude_none=True)

    # FIELDS PRODUCED BY `build_card()` (OR STAMPED AT BUILD TIME) - DROPPED WHEN RE-RUNNING A STORED CARD
    REBUILT_FIELDS: ClassVar[frozenset[str]] = frozenset([
        'version', 'load_time', 'warnings', 'chart', 'points', 'points_breakdown', 'variable_speed_variant', 'projected',
        'command_out_accuracies', 'command_out_accuracy_breakdowns', 'real_vs_projected_stats',
        'command_out_selection', 'command_out_selection_fingerprint', 'selected_command_outs',
        'positions_list', 'positions_and_defense', 'positions_and_defense_for_visuals',
        'positions_and_defense_string', 'positions_and_real_life_ratings', 'positions_and_games_played',
        'player_sub_type', 'ip', 'hand', 'speed', 'accolades', 'icons', 'total_points',
    ])

    @classmethod
    def replacement_level(cls, name: str, year: int, set: Set, player_type: PlayerType, position: Optional[Position] = None,
                          mlb_id: Optional[int] = None, **card_fields) -> 'ShowdownPlayerCard':
        """A replacement-level card for a real player who has no card for `year`, built from the
        season's replacement-level baseline at his position. `card_fields` pass through to the card
        (e.g. a WBC team and image edition)."""
        from ..data.replacement_season_averages import (
            build_replacement_level_stats_for_card, get_replacement_hitting_avgs, get_replacement_pitching_avgs,
        )
        if isinstance(player_type, str):
            player_type = PlayerType(player_type)
        baseline = get_replacement_pitching_avgs(year=year) if player_type == PlayerType.PITCHER else get_replacement_hitting_avgs(year=year)
        stats = build_replacement_level_stats_for_card(
            year=year, player_type=player_type, positions=[position] if position else None, original_stats=dict(baseline),
        )
        stats['name'] = name
        stats['team'] = 'MLB'
        card = cls(
            name=name,
            year=str(year),
            set=set,
            mlb_id=mlb_id,
            era="DYNAMIC",
            stats_period=StatsPeriod(year=str(year), type=StatsPeriodType.REPLACEMENT),
            stats=stats,
            **card_fields,
        )
        card.warnings.append(f"This player does not have a {year} Showdown card. A replacement level card has been generated based on their position.")
        return card

    @classmethod
    def rebuilt_from_card_data(cls, card_data: dict) -> 'ShowdownPlayerCard':
        """Re-run a stored card payload through the current card algorithm.

        Keeps the card's inputs (stats, stats period, set, overrides, image settings) and drops
        everything `build_card` derives, so the chart, points, speed, defense etc. reflect the
        current code rather than the bot version the card was archived with.
        """
        inputs = {k: v for k, v in card_data.items() if k not in cls.REBUILT_FIELDS}
        if isinstance(inputs.get('two_way'), dict):
            inputs['two_way'] = cls.rebuilt_from_card_data(inputs['two_way'])
        return cls(**inputs)

    @staticmethod
    def _two_way_card_bot_summary(other_side_data: Optional[dict]) -> Optional[dict]:
        """`card_bot.two_way`: a summary of a two-way row's OTHER side (JSON). Mirrors the jsonb_build_object
        in `PostgresDB.build_card_bot_view`; None for single-role cards."""
        if not other_side_data:
            return None
        chart = other_side_data.get('chart') or {}
        summary = {
            'points': other_side_data.get('points'),
            'command': chart.get('command'),
            'outs': chart.get('outs_full'),
            'is_pitcher': chart.get('is_pitcher'),
            'ip': other_side_data.get('ip'),
            'speed': (other_side_data.get('speed') or {}).get('speed'),
            'hand': other_side_data.get('hand'),
            'positions_and_defense_string': other_side_data.get('positions_and_defense_string'),
            'positions_list': other_side_data.get('positions_list'),
            'icons_list': other_side_data.get('icons'),
            'chart_ranges': chart.get('ranges'),
            'stat_highlights_list': (other_side_data.get('image') or {}).get('stat_highlights_list'),
        }
        return {key: value for key, value in summary.items() if value is not None}

    def card_bot_columns(self) -> dict:
        """Card-derived columns of a `card_bot` row, computed from this card.

        Mirrors the `dim_card.card_data` parsing in `PostgresDB.build_card_bot_view` so a rebuilt
        card can be swapped into an archived row without a view refresh.
        """
        data = self.as_json()
        chart = data.get('chart') or {}
        speed = data.get('speed') or {}
        image = data.get('image') or {}
        speed_value, speed_letter = speed.get('speed'), speed.get('letter')
        variant = self.variable_speed_variant
        variant_speed = variant.speed if variant else None
        # The view's team is the player's full-season team (where a traded player finished). A
        # half-season card takes the team from its own stats, e.g. before a deadline trade.
        period_team = {'team': self.team.value} if self.stats_period.season_half and self.team else {}
        # TWO-WAY: THIS IS THE CARD'S HITTING ROW, PRICED AT THE TOTAL, WITH THE PITCHING SIDE SUMMARIZED IN `two_way`
        pitching_points = self.two_way.points if self.two_way else 0
        return {
            **period_team,
            'card_year': (data.get('stats_period') or {}).get('year'),
            'showdown_bot_version': data.get('version'),
            'points': self.total_points if self.is_two_way else data.get('points'),
            'is_two_way_card': self.is_two_way,
            'two_way_side': PlayerType.HITTER.name if self.is_two_way else None,
            'side_points': data.get('points'),
            'two_way': self._two_way_card_bot_summary(data.get('two_way')),
            'points_estimated': data.get('points_estimated'),
            'points_diff_estimated_vs_actual': data.get('points_diff_estimated_vs_actual'),
            'nationality': data.get('nationality'),
            'color_primary': image.get('color_primary'),
            'color_secondary': image.get('color_secondary'),
            'positions_and_defense': data.get('positions_and_defense'),
            'positions_and_defense_string': data.get('positions_and_defense_string'),
            'positions_list': data.get('positions_list') or [],
            'ip': data.get('ip'),
            'speed': speed_value,
            'hand': data.get('hand'),
            'speed_letter': speed_letter,
            'speed_full': f"{speed_letter}({speed_value})" if speed_letter is not None and speed_value is not None else None,
            'speed_or_ip': speed_value if self.player_type == PlayerType.HITTER else data.get('ip'),
            'icons_list': data.get('icons') or [],
            'stat_highlights_list': image.get('stat_highlights_list'),
            'command': chart.get('command'),
            'outs': chart.get('outs_full'),
            'is_pitcher': chart.get('is_pitcher'),
            'is_chart_outlier': chart.get('is_command_out_anomaly'),
            'chart_ranges': chart.get('ranges'),
            'chart_values': chart.get('values'),
            'is_errata': bool(data.get('is_errata')),
            'notes': data.get('notes'),
            'card_data': data,
            # VARIABLE SPEED (`points_change_yoy_vs` NEEDS THE PRIOR YEAR, SO IT'S LEFT TO THE VIEW)
            'points_vs': variant.points + pitching_points if variant else None,
            'speed_vs': variant_speed.speed if variant_speed else None,
            'speed_letter_vs': variant_speed.letter.value if variant_speed else None,
            'speed_full_vs': f"{variant_speed.letter.value}({variant_speed.speed})" if variant_speed else None,
            'speed_or_ip_vs': variant_speed.speed if variant_speed else None,
        }