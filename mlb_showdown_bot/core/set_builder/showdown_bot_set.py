from pprint import pprint
from typing import ClassVar, List, Dict, Optional, Tuple
import statistics
import os
import traceback
import csv
import json

from pydantic import BaseModel, Field, PrivateAttr, field_validator, model_validator
from datetime import datetime
from math import ceil
from psycopg2 import sql

# Table
from prettytable import PrettyTable

# SHOWDOWN BOT
from ..database.postgres_db import PostgresDB, ExploreDataRecord, ExploreDataRecord, ImageMatchType
from ..shared.player_position import Position
from ..card.showdown_player_card import ShowdownPlayerCard, Expansion, Edition, ImageParallel, StatHighlightsType, SpecialEdition
from ..card.card_generation import generate_card
from ..card.sets import Set
from ..card.images import DEFAULT_RENDER_FILE_FORMAT
from ..card.stats.stats_period import SeasonHalf, TeamSelection
from ..card.utils.shared_functions import convert_year_string_to_list
from .release_card_period import ReleaseCardPeriod, ReleaseCardPeriodError
from .selection import (
    PLAYER_SUBTYPES, OtherEditionsRule, PositionTarget, SelectionReason, SelectionWeights, ShowdownBotSetPlayer, SlotGroup, SlotPosition,
    TeamMinimums, TeamWeighting, TwoWayPlayers, WeightedPlayerSelector
)

# ANSI color codes
class Colors:
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    RED = '\033[91m'
    END = '\033[0m'

def color_image_match(image_match_type: ImageMatchType) -> str:
    """Color code the image match type for terminal output"""
    if image_match_type == ImageMatchType.EXACT:
        return f"{Colors.GREEN}{image_match_type.value}{Colors.END}"
    elif image_match_type == ImageMatchType.TEAM_MATCH:
        return f"{Colors.YELLOW}{image_match_type.value}{Colors.END}"
    else:  # NO_MATCH or YEAR_MATCH
        return f"{Colors.RED}{image_match_type.value}{Colors.END}"

class PlayerTypeDistribution(BaseModel):
    """Distribution of player types in the set"""
    hitters_percentage: float = Field(0.65, ge=0, le=1, description="Percentage of hitters in set")
    starters_percentage: float = Field(0.20, ge=0, le=1, description="Percentage of starting pitchers in set") 
    relievers_percentage: float = Field(0.15, ge=0, le=1, description="Percentage of relief pitchers in set")
    
    def validate_total(self):
        """Ensure percentages add up to 1.0"""
        total = self.hitters_percentage + self.starters_percentage + self.relievers_percentage
        if abs(total - 1.0) > 0.01:
            raise ValueError(f"Player type percentages must sum to 1.0, got {total}")
        return self
    
class PointBucket(BaseModel):
    """A point range (inclusive) and the share of each player type's cards that should fall in it"""
    min_points: int = Field(10, ge=0, description="Lowest point value in the bucket (inclusive)")
    max_points: int = Field(..., ge=0, description="Highest point value in the bucket (inclusive)")
    percentage: float = Field(..., ge=0, le=1, description="Ideal share of each player type's cards in this bucket")

    @model_validator(mode='after')
    def validate_range(self) -> 'PointBucket':
        if self.min_points > self.max_points:
            raise ValueError(f"Point bucket min ({self.min_points}) must be <= max ({self.max_points})")
        return self

    @property
    def label(self) -> str:
        return f"{self.min_points}-{self.max_points} pts"

    def contains(self, player: ExploreDataRecord) -> bool:
        """Whether a player's card points fall within this bucket"""
        return player.points is not None and self.min_points <= player.points <= self.max_points

    @classmethod
    def validate_list(cls, buckets: List['PointBucket']) -> List['PointBucket']:
        """Buckets can't overlap (a card could satisfy two targets) and can't ask for more than 100% of a type"""
        ordered = sorted(buckets, key=lambda b: b.min_points)
        for previous, current in zip(ordered, ordered[1:]):
            if current.min_points <= previous.max_points:
                raise ValueError(f"Point buckets {previous.label} and {current.label} overlap")
        total = sum(b.percentage for b in buckets)
        if total > 1.0 + 1e-9:
            raise ValueError(f"Point bucket percentages must total 100% or less, got {total:.0%}")
        return buckets

    @classmethod
    def parse_cli(cls, value: str) -> List['PointBucket']:
        """Parse a CLI string like '10-50:0.15,60-100:0.10' into buckets"""
        buckets = []
        for chunk in value.split(','):
            point_range, percentage = chunk.strip().split(':')
            min_points, max_points = point_range.split('-')
            buckets.append(cls(min_points=int(min_points), max_points=int(max_points), percentage=float(percentage)))
        return buckets


class ShowdownBotSet(BaseModel):
    """Builds optimal MLB Showdown card sets based on real player stats"""
    
    set_size: int = Field(ge=1, le=1000, description="Total number of cards in the set")
    years: List[int] = Field(..., description="List of years to consider for player stats")
    showdown_sets: List[str] = Field(..., description="Showdown sets to consider for player selection (hitters only when `pitcher_showdown_sets` is set)")
    pitcher_showdown_sets: Optional[List[str]] = Field(None, description="Showdown sets for pitchers, e.g. 2000 hitters with 2001 pitchers (None to use `showdown_sets` for everyone)")

    # Minimum requirements
    min_pa_hitters: int = Field(200, description="Minimum plate appearances for hitters")
    min_ip_starters: int = Field(75, description="Minimum IP for starting pitchers") 
    min_ip_relievers: int = Field(30, description="Minimum IP for relief pitchers")

    # Player type distribution
    player_type_distribution: PlayerTypeDistribution = Field(default_factory=PlayerTypeDistribution)

    # War thresholds
    elite_war_threshold: float = Field(4.0, description="Minimum WAR for elite players")
    good_war_threshold: float = Field(2.0, description="Minimum WAR for good players")
    
    # Special inclusions
    include_all_stars: bool = Field(True, description="Include All-Star players")
    include_award_winners: bool = Field(True, description="Include Award-winning players")
    all_stars_only: bool = Field(False, description="Restrict the qualified player pool to players who received an All-Star selection that year")
    legend_min_career_war: Optional[float] = Field(
        None, ge=0,
        description="Career WAR (through the latest year) at which a player skips the PA/IP minimums and is guaranteed a card, e.g. a veteran's injury-shortened final season (None to disable)"
    )

    # Construction results
    final_players: Optional[List[ShowdownBotSetPlayer]] = Field(None, description="Final list of players selected for the set")
    cut_lines: List[dict] = Field(default_factory=list, description="Per slot group, the best score left out when it filled (see `_cut_lines`)")
    _pick_cut_lines: Dict[str, Optional[float]] = PrivateAttr(default_factory=dict)
    warnings: List[str] = Field(default_factory=list, description="Non-fatal warnings surfaced during set construction (e.g. undersized player pool)")
    
    # Selection weights and position composition
    selection_weights: SelectionWeights = Field(default_factory=SelectionWeights)
    position_targets: List[PositionTarget] = Field(
        default_factory=list,
        description="Share of the set (and average points) per position, e.g. from a WOTC base set. Replaces player_type_distribution when set."
    )

    # Players and teams
    unique_players: bool = Field(True, description="At most one card per player, even across multiple years or showdown sets")
    team_weighting: TeamWeighting = Field(TeamWeighting.EVEN, description="Even share per team, or more cards for stronger teams")
    team_minimums: TeamMinimums = Field(default_factory=TeamMinimums, description="Cards every team gets of each player type")
    other_editions_rule: OtherEditionsRule = Field(OtherEditionsRule.ALLOW, description="How to treat players already in another edition of the release")
    two_way_players: TwoWayPlayers = Field(
        TwoWayPlayers.SPLIT,
        description="COMBINED puts a two-way player's season in as one two-way card (both sides, priced at the total); SPLIT as his separate hitter and pitcher cards",
    )
    teams: List[str] = Field(default_factory=list, description="Only players whose card is on one of these teams (ex: ['NYY', 'BOS']). Empty means every team")
    other_edition_players: Dict[str, List[str]] = Field(
        default_factory=dict,
        description="Players already in another edition of the release: bref_id (w/ type override) -> their team ids there"
    )

    # Point bucket allocation (e.g. 15% of 10-50 pt cards, 10% of 60-100 pt cards)
    point_buckets: List[PointBucket] = Field(
        default_factory=list,
        description="Point ranges with an ideal share of each player type's cards (empty to skip)"
    )

    # Specific player IDs to include
    manually_included_ids: Optional[List[str]] = Field(
        None,
        description="Specific players to always include in the set: a player ID (every year) or a player-year record ID (ex: '2023-judgeaa01')"
    )
    manually_excluded_ids: Optional[List[str]] = Field(
        None,
        description="Specific players to always exclude from the set: a player ID (every year) or a player-year record ID (ex: '2023-judgeaa01')"
    )
    year_overrides: Optional[Dict[str, str]] = Field(
        None,
        description="Per-player year overrides keyed by bref_id (w/ type override). Cards for these players are generated live instead of pulled from dim_card. Ex: {'verlaju01': '2025-2026'}"
    )
    team_selection: TeamSelection = Field(
        TeamSelection.GAMES_PLAYED,
        description="For year-override cards, how to choose the card's team (GAMES_PLAYED, LAST_TEAM, FIRST_TEAM)"
    )
    csv_file_path: Optional[str] = Field(
        None,
        description="Path to CSV file with bref_id and year columns to load players from"
    )
    expansion_cards: Optional[List[ShowdownPlayerCard]] = Field(
        None,
        description="List of expansion cards loaded from CSV and database"
    )

    # Career WAR by bref_id, loaded with the player pool when legends or the career weight need it
    _career_wars: Dict[str, float] = PrivateAttr(default_factory=dict)
    # COMBINED two-way cards (by the hitting row's id) -> the season's pitcher card, for the IP minimum
    _two_way_pitching_sides: Dict[str, ExploreDataRecord] = PrivateAttr(default_factory=dict)

    def _load_expansion_players_from_csv(self) -> List[Dict]:
        """Load expansion players from CSV file in core/set_builder folder.
        
        CSV MUST have columns: bref_id, year
        Additional columns (edition, etc.) are preserved and applied to cards.
        
        These are players from OTHER years to add as expansions.
        Returns list of dicts with all CSV columns.
        """
        if not self.csv_file_path:
            return []
        
        # Get the core/set_builder folder path
        this_folder = os.path.dirname(os.path.abspath(__file__))
        csv_full_path = os.path.join(this_folder, self.csv_file_path)
        
        if not os.path.exists(csv_full_path):
            print(f"Warning: CSV file not found at {csv_full_path}")
            return []
        
        expansion_players = []
        try:
            with open(csv_full_path, 'r') as csvfile:
                reader = csv.DictReader(csvfile)
                if reader.fieldnames is None or 'bref_id' not in reader.fieldnames or 'year' not in reader.fieldnames:
                    print(f"Warning: CSV must have 'bref_id' and 'year' columns. Found columns: {reader.fieldnames}")
                    return []
                
                for row in reader:
                    bref_id = row.get('bref_id', '').strip()
                    year_str = row.get('year', '').strip()
                    
                    if bref_id and year_str:
                        try:
                            year = int(year_str)
                            # Store all row data for later use
                            player_data = {
                                'bref_id': bref_id,
                                'year': str(year),
                                'player_id': f"{year}-{bref_id}",  # Create a player_id for DB lookup
                                # Include all other columns from CSV
                                **{k: v.strip() if isinstance(v, str) else v for k, v in row.items() if k not in ['bref_id', 'year']}
                            }
                            expansion_players.append(player_data)
                        except ValueError:
                            print(f"Warning: Could not parse year '{year_str}' for player {bref_id}")
            
            print(f"Loaded {len(expansion_players)} expansion player(s) from {self.csv_file_path}")
            if expansion_players and len(expansion_players[0]) > 3:
                extra_cols = [k for k in expansion_players[0].keys() if k not in ['bref_id', 'year', 'player_id']]
                print(f"  Additional columns found: {', '.join(extra_cols)}")
        except Exception as e:
            print(f"Error reading CSV file {csv_full_path}: {e}")
        
        return expansion_players

    def _load_expansion_cards_from_db(self, expansion_players: List[Dict], source_env: str = 'dev') -> List[ShowdownPlayerCard]:
        """Query database for expansion player cards and apply CSV attributes.
        
        Args:
            expansion_players: List of dicts with 'bref_id' and 'year' keys, plus optional attributes
            
        Returns:
            List of ShowdownPlayerCard objects with CSV attributes applied
        """
        if not expansion_players:
            return []
        
        db = PostgresDB(is_archive=(source_env == 'prod'))
        expansion_cards: List[ShowdownPlayerCard] = []
        
        player_ids = [player['player_id'] for player in expansion_players]
        filter_values = tuple(player_ids)
        try:
            query = sql.SQL("""
                SELECT
                    player_id,
                    showdown_set,
                    card_data
                FROM internal.dim_card
                WHERE player_id IN %s and showdown_set IN %s
            """)
            raw_cards = db.execute_query(query=query, filter_values=(filter_values, tuple(self.all_showdown_sets)))
            
            # Create a lookup map from player_id to CSV row data
            csv_data_lookup = {player['player_id']: player for player in expansion_players}
            
            for row in raw_cards:
                card_data = row.get('card_data') or {}
                player_id = row.get('player_id')
                
                # Merge CSV attributes into card_data, giving precedence to CSV values
                card = ShowdownPlayerCard(**card_data)
                csv_attributes = csv_data_lookup.get(player_id, {})
                for attr, value in csv_attributes.items():
                    match attr:
                        case "edition":
                            try:
                                value = Edition(value)
                            except ValueError:
                                print(f"Warning: Invalid edition '{value}' for player_id {player_id}")
                        case "parallel":
                            try:
                                value = ImageParallel(value)
                            except ValueError:
                                print(f"Warning: Invalid parallel '{value}' for player_id {player_id}")
                        case _:
                            pass  # Keep as string or original type
                    if hasattr(card, attr):
                        setattr(card, attr, value)
                    elif hasattr(card.image, attr):
                        setattr(card.image, attr, value)
                expansion_cards.append(card)
        except Exception as e:
            print(f"Error querying database for expansion players: {e}")

        # SORT BY EDITION (IF IT EXISTS), THEN BY YEAR THEN BY BREF ID
        expansion_cards.sort(key=lambda c: (
            c.image.edition.value if c.image and c.image.edition else 'ZZZ',  # Sort by edition if it exists, otherwise put at end
            c.image.set_year if c.image and c.image.set_year else 9999,  # Then sort by year if it exists
            c.bref_id or ''  # Finally sort by bref_id
        ))

        return expansion_cards

    @field_validator('point_buckets')
    @classmethod
    def validate_point_buckets(cls, buckets: List[PointBucket]) -> List[PointBucket]:
        return PointBucket.validate_list(buckets)

    @field_validator('position_targets')
    @classmethod
    def validate_position_targets(cls, targets: List[PositionTarget]) -> List[PositionTarget]:
        return PositionTarget.validate_list(targets)

    def build_set_player_list(self, show_team_breakdown: Optional[str] = None, source_env: str = "dev") -> None:
        """Build a complete set (base + expansions) based on configuration"""
        
        print(f"Building {self.set_size} card base set for {', '.join(map(str, self.years))}...")
        
        # 1. Get player pool
        player_pool = self._get_qualified_player_pool(source_env=source_env)
        print(f"Found {len(player_pool)} qualified players")
        
        if len(player_pool) < self.set_size:
            self._warn(f"Only {len(player_pool)} qualified players available for {self.set_size} card set")
        
        # 2. Calculate quality thresholds
        self._calculate_quality_thresholds(player_pool)
        
        # 3. Score players and fill the set by weighted selection
        player_pool = WeightedPlayerSelector.score_player_pool(player_pool, self.selection_weights, self._calculate_quality_score, self._career_war)
        selector = WeightedPlayerSelector(player_pool, self.set_size, self.selection_weights, self.team_weighting, self.unique_players)
        final_players = self._select_players(selector)
        
        # 4. Swap cards to hit point bucket targets across the whole set
        final_players = self._enforce_point_buckets(final_players, player_pool, selector)
        self.cut_lines = self._cut_lines(final_players, selector)
        self._pick_cut_lines = {p.id: selector.cut_line(p) for p in final_players}

        self._print_set_summary(final_players, selector.team_targets, show_team_breakdown, player_pool)

        final_players = self._sort_and_number_players(final_players)
        
        # 5. Load and add expansion players from CSV (if provided)
        expansion_player_tuples = self._load_expansion_players_from_csv()
        if expansion_player_tuples:
            expansion_cards = self._load_expansion_cards_from_db(expansion_player_tuples, source_env=source_env)
            self.expansion_cards = expansion_cards
        
        self.final_players = final_players

        return

    def build_preview_rows(self, db: PostgresDB, rerun_cards: bool = False, variable_speed: bool = False, season_half: Optional[SeasonHalf] = None) -> List[dict]:
        """Build the set and return its `card_bot` rows in set-number order, as the Edition
        Builder's Algorithm preview shows them. With `rerun_cards`, each row's card is rebuilt
        through the current `ShowdownPlayerCard` algorithm instead of the archived version.
        With `variable_speed`, 2000/2001 cards get uncapped speed and recalculated points.
        With `season_half`, each card is rebuilt from that half of its season's games."""
        self.build_set_player_list()

        # `id` is the player-season, shared by its card in every set, so a pick is its id plus its set
        players_by_key = {(p.id, p.showdown_set): p for p in self.final_players or []}
        if not players_by_key:
            return []

        ids = list(dict.fromkeys(p.id for p in players_by_key.values()))
        sets = list(dict.fromkeys(p.showdown_set for p in players_by_key.values()))
        rows = db.fetch_card_list({'id': ids, 'showdown_set': sets, 'limit': len(ids) * len(sets)})
        # The query returns each picked season in every queried set - keep only the picked set's card
        rows = [row for row in rows if (row.get('id'), row.get('showdown_set')) in players_by_key]
        for row in rows:
            player = players_by_key[(row.get('id'), row.get('showdown_set'))]
            row['algorithm_set_number'] = player.set_number
            row['algorithm_match_score'] = round(player.match_score, 1) if player else None
            row['algorithm_selection_reason'] = player.selection_reason.value if player and player.selection_reason else None
            row['algorithm_pick_score'] = round(player.pick_score, 1) if player and player.pick_score is not None else None
            # Saved with the card (the run's summary isn't), so the margin over the cut still shows after saving
            cut_line = self._pick_cut_lines.get(player.id) if player else None
            row['algorithm_cut_line'] = round(cut_line, 1) if cut_line is not None else None
        rows.sort(key=lambda r: r.get('algorithm_set_number') or 0)

        if (rerun_cards or variable_speed or season_half) and rows:
            self.warnings.extend(self._recompute_preview_rows(db, rows, rerun_cards=rerun_cards, variable_speed=variable_speed, season_half=season_half))
        return rows

    @staticmethod
    def _recompute_preview_rows(db: PostgresDB, rows: List[dict], rerun_cards: bool, variable_speed: bool, season_half: Optional[SeasonHalf] = None) -> List[str]:
        """Recompute preview rows' archived cards, overwriting each row's card-derived columns in place.
        `rerun_cards` rebuilds every card through the current algorithm; `variable_speed` applies
        variable speed (and recalculated points) to 2000/2001 cards; `season_half` rebuilds every
        card from that half of its season. Rows that fail keep their archived card. Returns warnings."""
        # Variable speed alone only affects 2000/2001 cards
        target_rows = rows if (rerun_cards or season_half) else [row for row in rows if Set(row.get('showdown_set')).is_00_01]
        if not target_rows:
            return []
        archived_cards = db.fetch_cards_for_roster_slots(
            [{'card_id': row['card_id'], 'card_source': 'BOT'} for row in target_rows if row.get('card_id')],
            split_two_way_sides=False,
        )
        failed_names: List[str] = []
        changed_count = 0
        for row in target_rows:
            card = archived_cards.get(str(row.get('card_id')))
            if card is None:
                failed_names.append(row.get('name') or row.get('id'))
                continue
            points_before = row.get('points') or 0
            try:
                if season_half:
                    # Embeds the half-season card (`card_data`), which also carries variable speed
                    card = ReleaseCardPeriod(db).apply_to_row(row, card, season_half, variable_speed)
                else:
                    if rerun_cards:
                        card = ShowdownPlayerCard.rebuilt_from_card_data(card.as_json())
                    if variable_speed:
                        card.apply_variable_speed_00_01(True)
            except ReleaseCardPeriodError as exc:
                failed_names.append(f"{row.get('name') or row.get('id')} ({exc})")
                continue
            except Exception:
                traceback.print_exc()
                failed_names.append(row.get('name') or row.get('id'))
                continue

            points_diff = (card.points or 0) - points_before
            if points_diff:
                changed_count += 1
            if row.get('points_change_yoy') is not None:
                row['points_change_yoy'] += points_diff
            if not season_half:
                row.update(card.card_bot_columns())
                # Like a variable speed search row, so saving it embeds the variable speed card
                # (`_embed_variable_speed_card_data`) instead of renders loading the standard archived one
                if card.is_variable_speed_00_01:
                    row['is_variable_speed_00_01'] = True

        recomputed_count = len(target_rows) - len(failed_names)
        half_label = f'built the {season_half.card_text.lower()} of' if season_half else ''
        actions = [label for label, enabled in [('Re-ran', rerun_cards and not season_half), (half_label, season_half), ('applied variable speed to', variable_speed)] if enabled]
        warnings = [f"{' and '.join(actions).capitalize()} {recomputed_count} cards ({changed_count} changed points)."]
        if failed_names:
            warnings.append(ShowdownBotSet._failed_recompute_warning(failed_names, season_half))
        return warnings

    @staticmethod
    def _failed_recompute_warning(failed_names: list[str], season_half=None) -> str:
        """Short warning for cards that could not be recomputed. Lists a few names, not every reason."""
        count = len(failed_names)
        plural = '' if count == 1 else 's'
        if count <= 3:
            return f"Could not recompute {count} card{plural}, kept archived version{plural}: {', '.join(failed_names)}"
        # Many failures usually share one cause (ex: no game logs archived for the season)
        shown = ', '.join(name.split(' (')[0] for name in failed_names[:3])
        cause = ' Game logs are not archived for this season.' if season_half and all('game logs' in n.lower() for n in failed_names) else ''
        return f"Could not recompute {count} cards, kept archived versions (ex: {shown}, and {count - 3} more).{cause}"

    def _generate_card_with_year_override(self, player: ShowdownBotSetPlayer, year_override: str) -> Optional[ShowdownPlayerCard]:
        """Generate a card live for a player whose stats should come from a different year combo (ex: '2025-2026').

        Multi-year cards don't exist in dim_card, so these are built through the full card
        generation pipeline. Returns None on failure so the caller can fall back to the
        single-year dim_card card.
        """
        print(f"Generating {player.name} live with year override '{year_override}'...")
        payload = generate_card(
            name=player.name,
            player_id=str(player.mlb_id),
            year=year_override,
            set=player.showdown_set,
            player_type_override=player.player_type_override,
            team_selection=self.team_selection,
            datasource = 'MLB_API'
        )
        error = payload.get('error')
        card_data = payload.get('card')
        if error or not card_data:
            print(f"Warning: year override failed for {player.name} ({error}). Falling back to {player.year} card.")
            return None
        return ShowdownPlayerCard(**card_data)

    def generate_showdown_cards_for_final_players(
        self,
        output_folder_path: str = None,
        set_name: Optional[str] = None,
        img_name_suffix: str = '',
        show: bool = False,
        skip_images: bool = False,
        export_data: bool = False,
        dark_mode: bool = False,
        variable_speed: bool = False,
        source_env: str = 'dev'
    ) -> None:
        """Generate card images for each item in final_players.

        Args:
            output_folder_path: Folder to export card images to.
            set_name: Optional set name to trigger set-numbered filenames.
            img_name_suffix: Optional suffix appended to image file names.
            show: Whether to open images after creation.
            skip_images: Whether to skip image generation.
            export_data: Whether to export player data to JSON file in output folder.
            dark_mode: Whether to render card images in dark mode.
            variable_speed: Whether to enable variable speed for 2000/2001 set cards. Recalculates speed and points.
            source_env: Environment to use for database access, e.g., 'dev' or 'prod'.

        Returns:
            None
        """

        if not self.final_players or len(self.final_players) == 0:
            return

        if not output_folder_path:
            # Set a default output path based on set name or timestamp
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            default_set_name = f"{set_name or 'showdown_set'}_{timestamp}"
            this_folder = os.path.dirname(os.path.abspath(__file__))
            output_folder_path = os.path.join(this_folder, "output", default_set_name)

        os.makedirs(output_folder_path, exist_ok=True)
        if not skip_images:
            os.makedirs(os.path.join(output_folder_path, "images"), exist_ok=True)

        player_pairs: List[Tuple[str, str]] = []
        for player in self.final_players:
            player_id = player.id
            showdown_set = player.showdown_set
            if not player_id or not showdown_set:
                continue
            player_pairs.append((player_id, showdown_set))

        if len(player_pairs) == 0:
            return

        # Keep unique pairs while preserving order
        unique_pairs = list(dict.fromkeys(player_pairs))

        placeholders = ", ".join(["(%s, %s)"] * len(unique_pairs))
        query_str = f"""
            SELECT DISTINCT ON (d.player_id, d.showdown_set)
                d.player_id,
                d.showdown_set,
                d.card_data
            FROM internal.dim_card d
            JOIN (VALUES {placeholders}) AS v(player_id, showdown_set)
              ON d.player_id = v.player_id
             AND d.showdown_set = v.showdown_set
            ORDER BY d.player_id, d.showdown_set, d.modified_date DESC
        """
        filter_values = tuple([value for pair in unique_pairs for value in pair])

        db = PostgresDB(is_archive=(source_env == 'prod'))
        raw_cards = db.execute_query(query=sql.SQL(query_str), filter_values=filter_values)

        card_lookup: Dict[Tuple[str, str], ShowdownPlayerCard] = {}
        for row in raw_cards:
            card_data = row.get('card_data') or {}
            try:
                card_lookup[(row.get('player_id'), row.get('showdown_set'))] = ShowdownPlayerCard(**card_data)
            except Exception:
                continue

        all_cards: list[ShowdownPlayerCard] = []
        total_cards = len(self.final_players)
        digits = max(3 if self.all_stars_only else 1, len(str(total_cards)))

        for player in self.final_players:
            player_id = player.id
            showdown_set = player.showdown_set
            year_override = (self.year_overrides or {}).get(player.bref_id_w_type_override)
            card = self._generate_card_with_year_override(player, year_override) if year_override else None
            if not card:
                card = card_lookup.get((player_id, showdown_set))
            if not card:
                continue
            set_number = player.set_number or 0
            card.image.set_number = str(set_number).zfill(digits)
            card.image.set_name = set_name or player.showdown_set
            card.image.show_year_text = False
            card.image.stat_highlights_type = StatHighlightsType.ALL if showdown_set in ['EXPANDED', 'CLASSIC'] else StatHighlightsType.NONE
            card.image.output_folder_path = os.path.join(output_folder_path, "images")
            card.image.file_format = DEFAULT_RENDER_FILE_FORMAT
            card.image.is_bordered = True
            card.image.set_year = 2026
            card.image.is_dark_mode = dark_mode
            card.apply_variable_speed_00_01(variable_speed)
            card.stats_period.disable_display_text_on_card = True
            card.stats_period.team_selection = self.team_selection
            if self.all_stars_only:
                card.image.edition = Edition.ALL_STAR_GAME
                if year_override:
                    # Multi-year year strings don't match the exact-year checks in update_special_edition
                    try:
                        card.image.special_edition = SpecialEdition[f"ASG_{max(self.years)}"]
                    except KeyError:
                        pass
            if not skip_images:
                card.generate_card_image(show=show, img_name_suffix=img_name_suffix)
            
            all_cards.append(card)

        # Expansion cards (if any)
        if self.expansion_cards:
            prior_edition = None
            current_set_number = 1
            for card in self.expansion_cards:
                if not card.image:
                    continue
                if card.image.edition != prior_edition:
                    current_set_number = 1  # Reset set number for new edition
                card.image.set_number = f"{card.image.edition.value}{str(current_set_number).zfill(2)}"
                card.image.output_folder_path = os.path.join(output_folder_path, "images")
                card.image.file_format = DEFAULT_RENDER_FILE_FORMAT
                card.image.is_bordered = True
                card.image.set_year = 2026
                card.image.is_dark_mode = dark_mode
                card.apply_variable_speed_00_01(variable_speed)
                card.image.set_name = f"{card.image.edition.value} Expansion"
                if not skip_images:
                    card.generate_card_image(show=show, img_name_suffix=img_name_suffix)
                all_cards.append(card)
                prior_edition = card.image.edition
                current_set_number += 1

        # EXPORT TO JSON WHERE THE PLAYER ID IS THE KEY AND SHOWDOWN CARD IS THE VALUE
        if export_data:
            export_path = os.path.join(output_folder_path, "data", "card_data.json")
            os.makedirs(os.path.dirname(export_path), exist_ok=True)
            export_dict = {}
            for card in all_cards:
                if card.bref_id and card.set:
                    key = card.id
                    export_dict[key] = card.as_json()
            with open(export_path, 'w') as f:
                json.dump(export_dict, f, indent=4)
            print(f"Exported card data to {export_path}")

        return
    
    def _get_qualified_player_pool(self, source_env: str = "dev") -> List[ExploreDataRecord]:
        """Get all qualified players for the season"""

        db = PostgresDB(is_archive=(source_env == "prod"))

        # Get all players from the season
        filters = {'year': [str(y) for y in self.years], 'showdown_set': self.all_showdown_sets, 'limit': 2000}
        if self.teams:
            filters['team'] = self.teams
        if self.all_stars_only:
            filters['awards'] = ['AS']
        if self.two_way_players == TwoWayPlayers.COMBINED:
            filters['two_way_cards'] = True
        all_players = [p for p in db.fetch_cards_bot(filters) if p.showdown_set in self._showdown_sets_for(p)]
        all_players = self._with_two_way_players_combined(all_players) if self.two_way_players == TwoWayPlayers.COMBINED else all_players

        print(f"Total players found in DB for years {self.years}: {len(all_players)}")

        if self.legend_min_career_war is not None or self.selection_weights.career > 0:
            self._career_wars = db.fetch_career_wars({p.bref_id for p in all_players if p.bref_id}, through_year=max(self.years), showdown_set=self.showdown_sets[0])

        # All-Star Game mode includes the entire roster, regardless of games/IP thresholds
        if self.all_stars_only:
            return [
                p for p in all_players
                if not self._is_manually_excluded(p) and not self._is_in_other_edition(p)
            ]

        qualified_players = []
        
        for player in all_players:
            
            player_type = player.player_subtype  # Uses the property from ExploreDataRecord

            if self._is_manually_included(player):
                qualified_players.append(player)
                continue
            
            if self._is_manually_excluded(player) or self._is_in_other_edition(player):
                continue

            if self._is_legend(player):
                qualified_players.append(player)
                continue

            if self.all_stars_only and not player.has_award('AS'):
                continue

            # A two-way card qualifies on either side's minimum (e.g. a season he barely hit but pitched in full)
            pitching_side = self._two_way_pitching_sides.get(player.id)
            if self._meets_minimums(player) or (pitching_side is not None and self._meets_minimums(pitching_side)):
                qualified_players.append(player)

        return qualified_players

    def _meets_minimums(self, player: ExploreDataRecord) -> bool:
        """Whether the player's season clears the PA (hitters) or IP (starters, relievers) minimum for its type"""
        match player.player_subtype:
            case 'POSITION_PLAYER':
                # Rows without PA fall back to games at a part-timer's pace
                pa = player.pa if player.pa is not None else player.g * 3.5
                return pa >= self.min_pa_hitters
            case 'STARTING_PITCHER':
                return bool(player.real_ip) and player.real_ip >= self.min_ip_starters
            case 'RELIEF_PITCHER':
                return bool(player.real_ip) and player.real_ip >= self.min_ip_relievers
        return False

    def _with_two_way_players_combined(self, players: List[ExploreDataRecord]) -> List[ExploreDataRecord]:
        """The pool with each two-way player's season as one two-way card. Keeps the card's hitting row (it
        stands for the whole card, so it's picked as a hitter at the total points) and drops the pitching
        row plus the player's own hitter and pitcher cards for that season, in every set. The card's WAR
        becomes both sides' WAR, and its pitching side (the season's pitcher card, which has the same
        stats) is kept for the IP minimum in `_two_way_pitching_sides`."""
        def season_key(player: ExploreDataRecord) -> tuple:
            return (player.year, player.bref_id)

        two_way_seasons = {season_key(p) for p in players if p.is_two_way_card and p.two_way_side == 'HITTER'}
        if not two_way_seasons:
            return players
        pitching_sides = {
            season_key(p): p for p in players
            if season_key(p) in two_way_seasons and not p.is_two_way_card and p.player_type != 'HITTER'
        }

        combined: List[ExploreDataRecord] = []
        for player in players:
            key = season_key(player)
            if key not in two_way_seasons:
                combined.append(player)
                continue
            if not player.is_two_way_card or player.two_way_side != 'HITTER':
                continue
            pitching_side = pitching_sides.get(key)
            if pitching_side is not None:
                player = player.model_copy(update={'war': (player.war or 0.0) + (pitching_side.war or 0.0)})
                self._two_way_pitching_sides[player.id] = pitching_side
            combined.append(player)
        return combined

    @staticmethod
    def _is_named_in(player: ExploreDataRecord, ids: Optional[List[str]]) -> bool:
        """Whether `ids` names this player (every year) or this player-year record"""
        return bool(ids) and (player.bref_id_w_type_override in ids or player.id in ids)

    @property
    def all_showdown_sets(self) -> List[str]:
        """Every set a card can come from, hitters and pitchers combined"""
        return list(dict.fromkeys(self.showdown_sets + (self.pitcher_showdown_sets or [])))

    def _showdown_sets_for(self, player: ExploreDataRecord) -> List[str]:
        """The sets this player's type can come from"""
        if self.pitcher_showdown_sets and player.player_type != 'HITTER':
            return self.pitcher_showdown_sets
        return self.showdown_sets

    def _is_manually_included(self, player: ExploreDataRecord) -> bool:
        return self._is_named_in(player, self.manually_included_ids)

    def _is_manually_excluded(self, player: ExploreDataRecord) -> bool:
        return self._is_named_in(player, self.manually_excluded_ids)

    def _career_war(self, player: ExploreDataRecord) -> float:
        return self._career_wars.get(player.bref_id, 0.0)

    def _is_legend(self, player: ExploreDataRecord) -> bool:
        """Whether the player's career WAR earns them a guaranteed card (see `legend_min_career_war`)"""
        return self.legend_min_career_war is not None and not self.all_stars_only \
            and self._career_war(player) >= self.legend_min_career_war

    def _is_guaranteed(self, player: ExploreDataRecord) -> bool:
        """Manually included players and legends are seated first and never swapped out"""
        return self._is_manually_included(player) or self._is_legend(player)

    def _is_in_other_edition(self, player: ExploreDataRecord) -> bool:
        """Whether `other_editions_rule` keeps this player out because of their card in another edition"""
        return self.other_editions_rule.blocks(player.team_id, self.other_edition_players.get(player.bref_id_w_type_override))

    def _calculate_quality_thresholds(self, player_pool: List[ExploreDataRecord]):
        """Calculate WAR thresholds for quality tiers"""
        wars = [p.war for p in player_pool if p.war is not None and p.war > 0]
        
        if not wars:
            return
        
        wars.sort(reverse=True)
        
        # Elite = top 15% by WAR
        elite_cutoff_index = int(len(wars) * 0.15)
        self.elite_war_threshold = wars[elite_cutoff_index] if elite_cutoff_index < len(wars) else wars[-1]
        
        # Good = top 50% by WAR  
        good_cutoff_index = int(len(wars) * 0.50)
        self.good_war_threshold = wars[good_cutoff_index] if good_cutoff_index < len(wars) else wars[-1]
        
        print(f"Quality thresholds - Elite: {self.elite_war_threshold:.1f} WAR, Good: {self.good_war_threshold:.1f} WAR")
    
    def _select_players(self, selector: WeightedPlayerSelector) -> List[ShowdownBotSetPlayer]:
        """Fill the set in passes, each relaxing what a slot accepts:
        
        1. Position targets (card's primary position) or player type distribution
        2. Position targets only: any position on the card, so thin positions borrow multi-position players
        3. Leftover slots by player type
        4. Anything still open, from any player type
        """
        if self.position_targets:
            counts = PositionTarget.allocate_counts({t.position: t.percentage for t in self.position_targets}, self.set_size)
            groups = [
                SlotGroup(t.position, counts[t.position], accepts=lambda p, slot=t.position: SlotPosition.primary_slot(p) == slot, avg_points=t.avg_points)
                for t in self.position_targets
            ]
        else:
            distribution = self.player_type_distribution
            counts = PositionTarget.allocate_counts({
                'POSITION_PLAYER': distribution.hitters_percentage,
                'STARTING_PITCHER': distribution.starters_percentage,
                'RELIEF_PITCHER': distribution.relievers_percentage,
            }, self.set_size)
            groups = [self._player_type_group(subtype, counts[subtype]) for subtype in PLAYER_SUBTYPES]
        
        for player in selector.player_pool:
            if self._is_manually_included(player):
                selector.add(player, next((g for g in groups if g.remaining and g.accepts(player)), None), SelectionReason.MANUAL)
        
        self._seat_legends(selector, groups)
        
        self._fill_team_minimums(selector, groups)
        selector.fill(groups)
        
        if self.position_targets:
            for group in groups:
                group.accepts = lambda p, slot=group.key: slot in SlotPosition.eligible_slots(p)
            selector.fill(groups)
            for group in groups:
                if group.remaining:
                    self._warn(f"Only found {len(group.members)} of {group.target} {group.key} cards, filled the rest with other {SlotPosition.player_subtype(group.key).replace('_', ' ').lower()}s")
                print(f"{group.key}: {len(group.members)}/{group.target} cards, avg {group.actual_avg_points or 0:.0f} pts (target {group.avg_points or 0:.0f})")
            leftover = {subtype: sum(g.remaining for g in groups if SlotPosition.player_subtype(g.key) == subtype) for subtype in PLAYER_SUBTYPES}
            selector.fill([self._player_type_group(subtype, count) for subtype, count in leftover.items()])
        
        selector.fill([SlotGroup('ANY', self.set_size - len(selector.selected), accepts=lambda p: True)])
        return selector.selected
    
    # Lowest scoring picks reported per group, the ones that sit just above its cut line
    CUT_LINE_PICK_COUNT: ClassVar[int] = 5

    @classmethod
    def _cut_lines(cls, selected_players: List[ShowdownBotSetPlayer], selector: WeightedPlayerSelector) -> List[dict]:
        """Each slot group's cut line: the best score left out when its last slot filled, on the match score's
        scale. A pick's margin is its pick score minus its group's line. Groups that never filled have none.

        Each line also carries what sits around it, so the cutoff can be drawn: the group's lowest scoring
        picks, its closest calls left out, and picks a point bucket swap pushed out."""
        groups: List[SlotGroup] = []
        group_picks: Dict[int, List[ShowdownBotSetPlayer]] = {}
        for player in selected_players:
            group = selector.player_groups.get(player.id)
            if group is None or group.cut_player is None:
                continue
            if all(group is not g for g in groups):
                groups.append(group)
            group_picks.setdefault(id(group), []).append(player)

        def player_fields(player: ExploreDataRecord) -> dict:
            return {'id': player.id, 'name': player.name, 'year': player.year, 'team': player.team_id, 'points': player.points}

        lines: List[dict] = []
        for group in groups:
            picks = group_picks[id(group)]
            lowest_picks = sorted(picks, key=lambda p: p.pick_score if p.pick_score is not None else 0.0)[:cls.CUT_LINE_PICK_COUNT]
            lines.append({
                'group': group.key,
                'player_subtype': group.player_subtype if group.key != 'ANY' else None,
                'pick_score': round(group.cut_score * selector.score_scale, 1),
                'name': group.cut_player.name,
                'year': group.cut_player.year,
                'team': group.cut_player.team_id,
                'slot_count': len(picks),
                'picks': [
                    {**player_fields(p), 'breakdown': p.pick_breakdown, 'selection_reason': p.selection_reason.value if p.selection_reason else None}
                    for p in lowest_picks
                ],
                'near_misses': [
                    {**player_fields(p), 'breakdown': breakdown.scaled(selector.score_scale)}
                    for breakdown, p in group.near_misses
                ],
                'swapped_out': [
                    {**player_fields(p), 'breakdown': breakdown, 'replaced_by': replaced_by.name}
                    for p, breakdown, replaced_by in group.swapped_out
                ],
            })
        return lines

    def _seat_legends(self, selector: WeightedPlayerSelector, groups: List[SlotGroup]) -> None:
        """Give each legend their highest priority card, biggest careers first, until the set is full"""
        legends = [p for p in selector.player_pool if self._is_legend(p) and not self._is_manually_included(p)]
        if not legends:
            return
        legends.sort(key=lambda p: (self._career_war(p), p.priority_score), reverse=True)
        seated_bref_ids: set = set()
        skipped: List[str] = []
        for player in legends:
            # One card per legend even when repeats are allowed, so a long career doesn't take over the set
            if player.bref_id in seated_bref_ids or not selector.is_available(player):
                continue
            if len(selector.selected) >= self.set_size:
                skipped.append(player.name)
                continue
            selector.add(player, next((g for g in groups if g.remaining and g.accepts(player)), None), SelectionReason.LEGEND)
            seated_bref_ids.add(player.bref_id)
        if skipped:
            self._warn(f"Set is full before every legend fit, left out {len(set(skipped))} with {self.legend_min_career_war:g}+ career WAR. Raise the career WAR minimum or the set size")

    def _fill_team_minimums(self, selector: WeightedPlayerSelector, groups: List[SlotGroup]) -> None:
        """Seat each team's minimum cards first. A minimum that needs more cards of a type than the set has
        slots for is lowered to what fits (e.g. 1 SP per team in a set with 20 SP slots and 30 teams -> 0)."""
        if self.team_minimums.total == 0:
            return
        team_count = len(selector.team_targets)
        minimums = self.team_minimums.model_copy()
        fields = {'POSITION_PLAYER': 'hitters', 'STARTING_PITCHER': 'starters', 'RELIEF_PITCHER': 'relievers'}
        for player_subtype, minimum in self.team_minimums.by_subtype().items():
            slots = sum(g.target for g in groups if g.player_subtype == player_subtype)
            if minimum * team_count > slots:
                lowered = slots // max(1, team_count)
                setattr(minimums, fields[player_subtype], lowered)
                type_label = player_subtype.replace('_', ' ').lower()
                self._warn(f"Team minimum of {minimum} {type_label}s needs {minimum * team_count} cards but the set has {slots} {type_label} slots, so it was lowered to {lowered}")
        self.team_minimums = minimums  # Point bucket swaps protect the minimums that were actually applied
        shortfalls = selector.fill_team_minimums(groups, minimums)
        if shortfalls:
            listed = ', '.join(shortfalls[:5]) + (f" and {len(shortfalls) - 5} more" if len(shortfalls) > 5 else '')
            self._warn(f"{len(shortfalls)} team minimum{'s' if len(shortfalls) != 1 else ''} not met (not enough eligible players): {listed}")

    @staticmethod
    def _player_type_group(player_subtype: str, target: int) -> SlotGroup:
        return SlotGroup(player_subtype, target, accepts=lambda p: p.player_subtype == player_subtype)
    
    def _warn(self, warning: str) -> None:
        print(f"Warning: {warning}")
        self.warnings.append(warning)
    
    def _calculate_quality_score(self, player: ExploreDataRecord) -> float:
        """Raw quality: WAR plus All-Star/award bonuses. Playing time is weighted separately (see `WeightedPlayerSelector.volume`)."""
        
        score = max(player.war or 0.0, 0.0)
        
        if player.player_subtype == 'RELIEF_PITCHER' and player.primary_position == Position.CL:
            score += 1.0  # Small bonus for closers
        
        # Bonuses for special achievements
        if player.awards_list:
            award_summary = ','.join(player.awards_list)
            
            # All-Star bonus
            if 'AS' in award_summary and self.include_all_stars:
                score += 5.0
            
            # Award winner bonuses
            if self.include_award_winners:
                if 'MVP' in award_summary:
                    score += 15.0
                if 'CY' in award_summary:
                    score += 12.0
                if 'ROY' in award_summary:
                    score += 8.0
                if 'GG' in award_summary:
                    score += 5.0
                if 'SS' in award_summary:
                    score += 5.0
        
        return score
    
    def _enforce_point_buckets(self, selected_players: List[ShowdownBotSetPlayer], player_pool: List[ShowdownBotSetPlayer],
                               selector: WeightedPlayerSelector) -> List[ShowdownBotSetPlayer]:
        """Swap cards so each player type hits every point bucket's target share of that type.
        
        Weighted selection doesn't look at point ranges, so buckets are enforced here against the
        whole set. For each type and each bucket below target, the highest priority unselected card in the
        bucket replaces the lowest priority card of the same type that is either outside every bucket or in a
        bucket already above its target. Swaps prefer removing a card from the incoming player's team to keep
        team balance, never drop a team below its minimum, never remove manually included players or legends and never add a
        second card of a selected player. Set size and type counts are unchanged.
        """
        if not self.point_buckets:
            return selected_players
        
        selected_ids = set(p.id for p in selected_players)
        unselected_players = [p for p in player_pool if p.id not in selected_ids]
        selected_keys = set(selector.player_key(p) for p in selected_players)
        team_minimums = self.team_minimums.by_subtype()
        
        for player_subtype in ('POSITION_PLAYER', 'STARTING_PITCHER', 'RELIEF_PITCHER'):
            type_players = [p for p in selected_players if p.player_subtype == player_subtype]
            if not type_players:
                continue
            targets = [ceil(len(type_players) * bucket.percentage) for bucket in self.point_buckets]
            
            def bucket_index(player: ExploreDataRecord) -> Optional[int]:
                return next((i for i, bucket in enumerate(self.point_buckets) if bucket.contains(player)), None)
            
            def bucket_count(index: int) -> int:
                return len([p for p in type_players if bucket_index(p) == index])
            
            def is_removable(player: ShowdownBotSetPlayer, incoming: ShowdownBotSetPlayer) -> bool:
                if self._is_guaranteed(player):
                    return False
                if player.team_id != incoming.team_id and len([p for p in type_players if p.team_id == player.team_id]) <= team_minimums[player_subtype]:
                    return False
                index = bucket_index(player)
                return index is None or bucket_count(index) > targets[index]
            
            candidates = sorted(
                (p for p in unselected_players if p.player_subtype == player_subtype),
                key=lambda x: x.priority_score, reverse=True
            )
            
            for index, bucket in enumerate(self.point_buckets):
                starting_count = bucket_count(index)
                for incoming in (c for c in candidates if bucket.contains(c)):
                    if bucket_count(index) >= targets[index]:
                        break
                    if selector.player_key(incoming) in selected_keys:
                        continue
                    removable = [p for p in type_players if is_removable(p, incoming)]
                    if not removable:
                        continue
                    outgoing = min(removable, key=lambda p: (p.team_id != incoming.team_id, p.priority_score))
                    type_players.remove(outgoing)
                    type_players.append(incoming)
                    # The incoming card takes the outgoing card's slot (and so its cut line), judged in the final state
                    incoming.selection_reason = SelectionReason.POINTS_SWAP
                    selector.record_pick_score(incoming)
                    outgoing_group = selector.player_groups.pop(outgoing.id, None)
                    if outgoing_group is not None:
                        selector.player_groups[incoming.id] = outgoing_group
                        outgoing_group.swapped_out.append((outgoing, outgoing.pick_breakdown, incoming))
                    outgoing.selection_reason = None
                    outgoing.pick_score = None
                    outgoing.pick_breakdown = None
                    selected_keys.discard(selector.player_key(outgoing))
                    selected_keys.add(selector.player_key(incoming))
                
                final_count = bucket_count(index)
                print(f"{player_subtype} {bucket.label}: {starting_count} -> {final_count} (target {targets[index]}, {bucket.percentage:.0%})")
                if final_count < targets[index]:
                    self._warn(f"Only reached {final_count} of {targets[index]} {player_subtype.replace('_', ' ').lower()} cards in the {bucket.label} bucket")
            
            selected_players = [p for p in selected_players if p.player_subtype != player_subtype] + type_players
        
        return selected_players
    
    def _print_set_summary(
        self,
        selected_players: List[ShowdownBotSetPlayer],
        team_targets: Dict[str, float],
        show_team_breakdown: Optional[str] = None,
        player_pool: Optional[List[ShowdownBotSetPlayer]] = None
    ):
        """Print summary of the generated set"""
        
        print("\n" + "="*60)
        print("SET SUMMARY")
        print("="*60)
        
        # Player type breakdown
        hitters = [p for p in selected_players if p.player_subtype == 'POSITION_PLAYER']
        starters = [p for p in selected_players if p.player_subtype == 'STARTING_PITCHER']
        relievers = [p for p in selected_players if p.player_subtype == 'RELIEF_PITCHER']
        
        player_type_table = PrettyTable(field_names=["Type", "Count", "Percentage"])
        player_type_table.add_row(["Hitters", len(hitters), f"{(len(hitters)/len(selected_players))*100:.1f}%"])
        player_type_table.add_row(["Starters", len(starters), f"{(len(starters)/len(selected_players))*100:.1f}%"])
        player_type_table.add_row(["Relievers", len(relievers), f"{(len(relievers)/len(selected_players))*100:.1f}%"])
        print(f"Player Types:")
        print(player_type_table)
        
        # Team breakdown
        team_counts = {}
        for player in selected_players:
            team = player.team_id
            team_counts[team] = team_counts.get(team, 0) + 1
        
        team_dist_table = PrettyTable(field_names=["Team", "Count", "Target"])
        for team in sorted(team_counts.keys()):
            team_dist_table.add_row([team, team_counts[team], f"{team_targets.get(team, 0.0):.1f}"])
        print(f"\nTeam Distribution:")
        print(team_dist_table)

        # Position breakdown
        position_counts: Dict[Position, int] = {}
        position_10_20_pt_counts = {}
        positions_10_50_pt_counts = {}
        for player in selected_players:
            position = player.primary_position
            position_counts[position] = position_counts.get(position, 0) + 1
            if player.points <= 20:
                print(f"Counting 10-20-pt card for position {position.name}: {player.name}")
                position_10_20_pt_counts[position] = position_10_20_pt_counts.get(position, 0) + 1
            if player.points <= 50:
                positions_10_50_pt_counts[position] = positions_10_50_pt_counts.get(position, 0) + 1

        print(f"\nPosition Distribution:")
        position_dist_table = PrettyTable(field_names=["Position", "Count", "Pct", "10-20-pt Cards", "10-50-pt Cards"])
        for pos in sorted(position_counts.keys(), key=lambda x: x.ordering_index or 0, reverse=True):
            count = position_counts[pos]
            count_10_20 = position_10_20_pt_counts.get(pos, 0)
            count_10_50 = positions_10_50_pt_counts.get(pos, 0)
            position_dist_table.add_row([pos.name, count, f"{(count/len(selected_players))*100:.1f}%", count_10_20, count_10_50])
        print(position_dist_table)

        # RP/CL POINTS DISTRIBUTION (50-POINT BUCKETS)
        sp_point_buckets: Dict[int, int] = {}
        for player in selected_players:
            if player.primary_position not in (Position.RP, Position.CL):
                continue
            if player.points is None:
                continue
            bucket_start = int(player.points) // 50 * 50
            sp_point_buckets[bucket_start] = sp_point_buckets.get(bucket_start, 0) + 1

        if len(sp_point_buckets) > 0:
            print("\nRP/CL Points Distribution (50-pt buckets):")
            sp_points_table = PrettyTable(field_names=["Points", "Count"])
            for bucket_start in sorted(sp_point_buckets.keys()):
                bucket_end = bucket_start + 49
                sp_points_table.add_row([f"{bucket_start}-{bucket_end}", sp_point_buckets[bucket_start]])
            print(sp_points_table)

        print(f"Total Players Selected: {len(selected_players)} / {self.set_size}")

        # MISSING IMAGES
        top_players_missing_images = [p for p in selected_players if not p.image_match_type in (ImageMatchType.EXACT)]
        print(f"\nPlayers Missing Exact Images: {len(top_players_missing_images)}")
        top_players_missing_images.sort(key=lambda p: getattr(p, "priority_score", 0) or 0, reverse=True)
        tbl_missing = PrettyTable()
        tbl_missing.field_names = ["Name", "Score", "WAR", "Pos", "G", "GS", "ERA", "OPS", "Team", "Img", "PTS"]
        for player in top_players_missing_images[:20]:
            tbl_missing.add_row([
                player.name, f"{player.priority_score:.2f}" if player.priority_score is not None else "-", f"{player.war:.2f}" if player.war is not None else "N/A", 
                player.primary_position.name.replace('_', ''), player.g, player.gs or '-', player.real_earned_run_avg or "-", 
                player.real_onbase_plus_slugging or "-", player.team_id, color_image_match(player.image_match_type), player.points or "-"
            ])
        print(tbl_missing)

        # HIGHEST WAR PLAYERS NOT SELECTED
        if player_pool:
            selected_ids = {p.id for p in selected_players if p.id}
            unselected_players = [p for p in player_pool if p.id not in selected_ids]
            unselected_players.sort(
                key=lambda p: p.war if p.war is not None else -9999,
                reverse=True
            )

            top_unselected = unselected_players[:20]
            print(f"\nHighest WAR Players Not Selected: {len(unselected_players)} total")
            unselected_table = PrettyTable()
            unselected_table.field_names = ["Name", "WAR", "Pos", "G", "GS", "ERA", "OPS", "Team", "PTS"]
            for player in top_unselected:
                unselected_table.add_row([
                    player.name,
                    f"{player.war:.2f}" if player.war is not None else "N/A",
                    player.primary_position.name.replace('_', ''),
                    player.g,
                    player.gs or '-',
                    player.real_earned_run_avg or "-",
                    player.real_onbase_plus_slugging or "-",
                    player.team_id,
                    player.points or "-"
                ])
            print(unselected_table)

        if show_team_breakdown:
            print(f"\nDetailed Team Breakdown for {show_team_breakdown}:")
            team_players = [p for p in selected_players if p.team_id == show_team_breakdown]
            team_table = PrettyTable()
            team_table.field_names = ["Name", "Score", "WAR", "Pos", "G", "GS", "ERA", "OPS", "Img", "PTS"]
            for player in team_players:
                team_table.add_row([
                    player.name, f"{player.priority_score:.2f}" if getattr(player, "priority_score", None) is not None else "-", 
                    f"{player.war:.2f}" if player.war is not None else "N/A", player.primary_position.name.replace('_', ''), 
                    player.g, player.gs or '-', player.real_earned_run_avg or "-", 
                    player.real_onbase_plus_slugging or "-", color_image_match(player.image_match_type), player.points or "-"
                ])
            print(team_table)

        print("="*60 + "\n")

    def _sort_and_number_players(self, players: List[ShowdownBotSetPlayer]) -> List[ShowdownBotSetPlayer]:
        """Sort players by team then last name, and assign set numbers."""

        def last_name_key(full_name: str) -> str:
            if not full_name:
                return ""
            parts = full_name.strip().replace(',', '').split()
            # Skip generational suffixes so "Bobby Witt Jr." sorts under "Witt"
            suffixes = {'jr', 'sr', 'ii', 'iii', 'iv', 'v'}
            while len(parts) > 1 and parts[-1].lower().rstrip('.') in suffixes:
                parts.pop()
            if len(parts) == 0:
                return ""
            return parts[-1].lower()

        if self.all_stars_only:
            # AL players first, then NL, each sorted by last name
            league_order = {'AL': 0, 'NL': 1}
            for player in players:
                if (player.lg_id or '').upper() not in league_order:
                    print(f"Warning: {player.name} has league '{player.lg_id}', sorting after AL/NL")
            sorted_players = sorted(
                players,
                key=lambda p: (
                    league_order.get((p.lg_id or '').upper(), 2),
                    last_name_key(p.name),
                    (p.name or "").lower()
                )
            )
        else:
            sorted_players = sorted(
                players,
                key=lambda p: (
                    (p.team_id or "").lower(),
                    (p.bref_id_w_type_override or "").lower(),
                    last_name_key(p.name),
                    (p.name or "").lower()
                )
            )

        for index, player in enumerate(sorted_players, start=1):
            player.set_number = index

        return sorted_players


class AlgorithmPreviewRequest(BaseModel):
    """Validated web-request payload for the Edition Builder's Algorithm tab.

    A strict subset of `ShowdownBotSet`'s constructor fields — this is the API contract exposed
    to the browser, so fields like `final_players`, `expansion_cards`, and `csv_file_path` are
    intentionally excluded (they must never be attacker-settable from the web).
    """

    set_size: int = Field(..., ge=1, le=800)
    years: str = Field(..., description="Flexible year string, e.g. '2023', '2000-2004', '2006+2014'")
    showdown_sets: List[str] = Field(..., min_length=1)
    pitcher_showdown_sets: Optional[List[str]] = None

    min_pa_hitters: int = 200
    min_ip_starters: int = 75
    min_ip_relievers: int = 30

    player_type_distribution: PlayerTypeDistribution = Field(default_factory=PlayerTypeDistribution)

    include_all_stars: bool = True
    include_award_winners: bool = True
    all_stars_only: bool = False
    legend_min_career_war: Optional[float] = Field(None, ge=0)

    point_buckets: List[PointBucket] = Field(default_factory=list)

    selection_weights: SelectionWeights = Field(default_factory=SelectionWeights)
    position_targets: List[PositionTarget] = Field(default_factory=list)

    manually_included_ids: Optional[List[str]] = None
    manually_excluded_ids: Optional[List[str]] = None

    variable_speed: bool = Field(False, description="Uncap speed on 2000/2001 cards (instead of 10/15/20) and recalculate points")
    season_half: Optional[SeasonHalf] = Field(None, description="Build every card from this half of its season (split at the All-Star break) instead of the full season")

    unique_players: bool = True
    team_weighting: TeamWeighting = TeamWeighting.EVEN
    team_minimums: TeamMinimums = Field(default_factory=TeamMinimums)
    other_editions_rule: OtherEditionsRule = OtherEditionsRule.ALLOW
    # Requests without it (older editions, the CLI) keep the original split behavior
    two_way_players: TwoWayPlayers = TwoWayPlayers.SPLIT
    teams: List[str] = Field(default_factory=list, description="Only players whose card is on one of these teams. Empty means every team")

    def to_showdown_bot_set(self, other_edition_players: Optional[Dict[str, List[str]]] = None) -> ShowdownBotSet:
        """Validate and construct the `ShowdownBotSet` this request describes. `other_edition_players` comes
        from the release's other editions (looked up server side, never from the request)."""
        if not self.position_targets:
            self.player_type_distribution.validate_total()
        return ShowdownBotSet(
            set_size=self.set_size,
            years=convert_year_string_to_list(self.years),
            showdown_sets=self.showdown_sets,
            # An empty list means the toggle is on with nothing picked yet - same as off
            pitcher_showdown_sets=self.pitcher_showdown_sets or None,
            min_pa_hitters=self.min_pa_hitters,
            min_ip_starters=self.min_ip_starters,
            min_ip_relievers=self.min_ip_relievers,
            player_type_distribution=self.player_type_distribution,
            include_all_stars=self.include_all_stars,
            include_award_winners=self.include_award_winners,
            all_stars_only=self.all_stars_only,
            legend_min_career_war=self.legend_min_career_war,
            point_buckets=self.point_buckets,
            selection_weights=self.selection_weights,
            position_targets=self.position_targets,
            manually_included_ids=self.manually_included_ids,
            manually_excluded_ids=self.manually_excluded_ids,
            unique_players=self.unique_players,
            team_weighting=self.team_weighting,
            team_minimums=self.team_minimums,
            other_editions_rule=self.other_editions_rule,
            two_way_players=self.two_way_players,
            teams=self.teams,
            other_edition_players=other_edition_players or {},
        )