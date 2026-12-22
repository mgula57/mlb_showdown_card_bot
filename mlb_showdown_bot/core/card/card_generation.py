from pprint import pprint
from typing import Any, ClassVar, Optional
from prettytable import PrettyTable
from datetime import date, datetime, timedelta
import time
import traceback
import json
import ast
import re

# INTERNAL
from .showdown_player_card import ShowdownPlayerCard, ImageLibrary, ImageSource, ShowdownImage, PlayerType, Team, Edition, Set
from .images import DEFAULT_RENDER_FILE_FORMAT, ImageParallel
from .fictional import FictionalPlayerRegistry
from ..data.replacement_season_averages import get_replacement_hitting_avgs, get_replacement_pitching_avgs
from ..data.stat_normalizer import StatNormalizer, StatNormalizerType
from .stats.baseball_ref_scraper import BaseballReferenceScraper
from .stats.stats_period import StatsPeriod, StatsPeriodType, StatsPeriodDateAggregation, StatsPeriodLeague
from .utils.shared_functions import convert_to_date, convert_year_string_to_list
from .trends.trends import CareerTrends, InSeasonTrends, TrendDatapoint
from ..database.postgres_db import PostgresDB, PlayerArchive
from ..utils.client_context import ClientContext

# STATS
from .stats.mlb_stats_api import MLBStatsAPI
from ..mlb_stats_api import MLBStatsAPI as MLBStatsAPI_V2
from ..shared.nationality import Nationality
from ..fangraphs.client import FangraphsAPIClient, FieldingStats
from ..statcast.client import StatcastAPIClient
from .stats.normalized_player_stats import PlayerStatsNormalizer, NormalizedPlayerStats, Datasource, PositionStats
from .stats.datasource import MLB_API_FIRST_SEASON

def clean_kwargs(kwargs: dict) -> dict:
    """Clean the kwargs dictionary by removing 'image_' and 'image_source_' prefixes from keys."""
    for replacement in ['image_source_', 'image_',]:
        kwargs = {k.replace(replacement, ''): v for k, v in kwargs.items()}
    return kwargs

def build_mlb_api(kwargs: dict) -> MLBStatsAPI_V2:
    """MLB Stats API client, backed by the on-disk HTTP cache when `cache_mlb_api` is set (CLI flag)."""
    return MLBStatsAPI_V2(use_persistent_cache=bool(kwargs.get('cache_mlb_api', False)))

def has_newer_mlb_season_than_card(card: ShowdownPlayerCard, stats_period: StatsPeriod) -> bool:
    """True if the player recorded MLB stats in the requested year and the stored card was built from an earlier one (ex: a prospect who debuted after their WBC card was generated)."""
    year = stats_period.year_int
    if not stats_period.is_mlb or not year or not card.mlb_id or not card.player_type or not str(card.year).isdigit() or int(card.year) >= year:
        return False
    try:
        return year in MLBStatsAPI_V2().people.get_player_seasons(player_id=card.mlb_id, player_type=card.player_type)
    except Exception as e:
        print(f"Failed to check MLB API seasons for stored card: {e}")
        return False

def check_for_preprocessed_card(stats_period: StatsPeriod, **kwargs) -> ShowdownPlayerCard:
    """Check if a card with the given parameters has already been generated and stored in the database. If so, return that card instead of generating a new one."""
    
    showdown_set = kwargs.get('set', None)
    name = kwargs.get('name', None)
    year = kwargs.get('year', None)
    if not name or not showdown_set or not year:
        return None

    edition_raw = kwargs.get('edition', None)
    is_wbc = Edition(edition_raw) == Edition.WBC if edition_raw else False

    if is_wbc and str(year) in ['2025', '2026']:
        with PostgresDB() as db:
            card = db.wbc_card_search(name, showdown_set, wbc_season=2026, exclude_mlb_players=True) # HARD CODE 2026 FOR NOW SINCE 2025 WBC NON-MLB CARDS ARE NOT AVAILABLE
        return None if card and has_newer_mlb_season_than_card(card, stats_period) else card

    return None

def resolve_mlb_id(mlb_api, name: str = None, name_original: str = None) -> int | None:
    """Find a player's MLB ID from whatever the user's name field holds: an MLB ID, a BREF ID (from the player search), or a plain name."""
    name = str(name or '').strip()
    mlb_id: int | None = int(name) if name.isdigit() else None

    # BREF ID (EX: 'judgeaa01')
    if mlb_id is None and name and ' ' not in name and name[-2:].isdigit():
        with PostgresDB(is_archive=True) as db:
            mlb_id = (db.fetch_mlb_ids_from_bref_ids([name]) or {}).get(name)

    # PLAIN NAME
    if mlb_id is None:
        search_name = str(name_original or name).split('(')[0].strip()
        search_results = mlb_api.people.search_players(name=search_name, active_status='both') if search_name else []
        mlb_id = search_results[0].id if search_results else None

    return mlb_id

def fetch_mlb_api_nationality(mlb_id: int, **kwargs) -> str | None:
    """Two-letter Nationality code for an MLB ID from its MLB API birth country, or None if unsupported/unavailable."""
    try:
        nationality = Nationality.from_country_name(build_mlb_api(kwargs).people.get_birth_country(player_id=mlb_id))
        return nationality.value if nationality.is_populated else None
    except Exception as e:
        print(f"Failed to fetch MLB API nationality: {e}")
        return None

def find_mlb_id_for_mlb_api_career(stats_period: StatsPeriod, name: str = None, name_original: str = None, **kwargs) -> int | None:
    """For a full career request, return the player's MLB ID if their career reaches MLB API seasons (MLB_API_FIRST_SEASON+). Otherwise None.
    
    Name can be a BREF ID (from the player search), an MLB ID, or a plain name.
    """
    try:
        mlb_api = build_mlb_api(kwargs)
        mlb_id = resolve_mlb_id(mlb_api, name=name, name_original=name_original)

        if mlb_id is None:
            return None

        player = mlb_api.people.get_player(player_id=mlb_id, include_stats=False)
        seasons = mlb_api.people.get_player_seasons(
            player_id=mlb_id,
            player_type=stats_period.player_type_for_mlb_api(player.primary_position.abbreviation if player.primary_position else None),
        )
        return mlb_id if seasons and max(seasons) >= MLB_API_FIRST_SEASON else None
    except Exception as e:
        print(f"Failed to check MLB API seasons for career: {e}")
        return None

def fetch_completed_mlb_api_season_from_archive(stats_period: StatsPeriod, **kwargs) -> PlayerArchive | None:
    """For a completed MLB API season (MLB_API_FIRST_SEASON+), return the player's archived season row stored by the roster snapshot.
    Only full regular seasons qualify; in-progress seasons, date ranges, postseason, splits, and team overrides stay on the live MLB API.

    Archive rows are keyed by MLB ID ("2026-660271"), with a "(pitcher)" suffix for the pitching side of two-way players.
    """
    is_archivable = stats_period.is_mlb \
                    and stats_period.type == StatsPeriodType.REGULAR_SEASON \
                    and stats_period.year_int is not None \
                    and stats_period.year_int >= MLB_API_FIRST_SEASON \
                    and not stats_period.is_during_current_season \
                    and not stats_period.is_date_range \
                    and stats_period.team_override is None \
                    and not kwargs.get('ignore_archive', False)
    if not is_archivable:
        return None

    try:
        # STRIP OVERRIDES (EX: "ohtansh01 (Pitching)") SO BREF IDS RESOLVE THROUGH THE ID MAP
        name = str(kwargs.get('name') or '').split('(')[0].strip()
        name_original = str(kwargs.get('name_original') or '').split('(')[0].strip()
        mlb_id = resolve_mlb_id(build_mlb_api(kwargs), name=name, name_original=name_original)
        if mlb_id is None:
            return None

        with PostgresDB(is_archive=True) as db:
            player_archive, _ = db.fetch_player_stats_from_archive(
                year=str(stats_period.year_int),
                bref_id=str(mlb_id),
                type_override=stats_period.player_type_override,
            )
        return player_archive
    except Exception as e:
        print(f"Failed to fetch archived MLB API season: {e}")
        return None

class TwoWayCardGenerator:
    """Builds a two-way card: the player's hitting card carrying his pitching card in `two_way`.

    Each side runs through `generate_card` with the usual "(Hitter)"/"(Pitcher)" name override, with
    image output, logging and trends switched off. The combined image is rendered once at the end.
    """

    SIDE_NAME_SUFFIXES: ClassVar[dict[PlayerType, str]] = {PlayerType.HITTER: '(Hitter)', PlayerType.PITCHER: '(Pitcher)'}
    CUSTOM_PHOTO_ERROR: ClassVar[str] = (
        "Two-way cards can't use an uploaded photo or image link, since each half needs its own photo. "
        "Connect a Google Drive image library from your account to use your own photos."
    )
    TYPE_SUFFIX_PATTERN: ClassVar[re.Pattern] = re.compile(r'\((hitter|hitting|pitcher|pitching)\)', flags=re.IGNORECASE)
    # INPUTS THAT ONLY APPLY TO THE FINAL COMBINED CARD (OR NOT AT ALL TO TWO-WAY CARDS)
    SIDE_EXCLUDED_INPUTS: ClassVar[frozenset[str]] = frozenset([
        'two_way', 'name', 'name_original', 'player_id', 'randomize', 'player_type_override',
        'store_in_logs', 'db_connection', 'show_image', 'print_to_cli', 'output_folder_path', 'upload_to_supabase',
        'show_historical_points', 'season_trend_date_aggregation',
    ])

    def __init__(self, image_libraries: Optional[list[ImageLibrary]] = None, client: Optional[ClientContext] = None) -> None:
        self.image_libraries = image_libraries
        self.client = client

    @staticmethod
    def is_requested(kwargs: dict[str, Any]) -> bool:
        """True when the request asks for a two-way card (accepts form-style string booleans)."""
        value = kwargs.get('two_way', False)
        return value is True or str(value).strip().lower() in ('true', '1', 'yes')

    @classmethod
    def base_name(cls, name: str) -> str:
        """Player name or id without any hitter/pitcher override suffix."""
        return cls.TYPE_SUFFIX_PATTERN.sub('', str(name or '')).strip()

    def build(self, **kwargs) -> ShowdownPlayerCard:
        """Build both sides, attach the pitching side to the hitting card and render the image.

        Raises:
          Exception: A side failed to build or the player has no stats for that role.
        """
        from .two_way_image import TwoWayCardImage
        showdown_set = Set(str(kwargs.get('set', Set._2000.value)))
        if not TwoWayCardImage.supports(showdown_set):
            supported = ', '.join(sorted(s.value for s in TwoWayCardImage.SUPPORTED_SETS))
            raise Exception(f"Two-way cards are available for the {supported} sets.")
        parallel = ImageParallel(str(kwargs.get('parallel', ImageParallel.NONE.value)))
        if not TwoWayCardImage.supports_parallel(showdown_set, parallel):
            raise Exception(f"The {parallel.name_cleaned.title()} parallel isn't available for {showdown_set.value} two-way cards.")
        # ONE UPLOADED/LINKED PHOTO CAN'T FILL BOTH HALVES. CLEANED KWARGS: UPLOAD -> 'path', LINK -> 'url'
        if kwargs.get('path') or kwargs.get('url'):
            raise Exception(self.CUSTOM_PHOTO_ERROR)

        base_name = self.base_name(kwargs.get('name'))
        side_inputs = {k: v for k, v in kwargs.items() if k not in self.SIDE_EXCLUDED_INPUTS}
        hitter = self._build_side(PlayerType.HITTER, base_name, side_inputs)
        pitcher = self._build_side(PlayerType.PITCHER, base_name, side_inputs)
        hitter.attach_two_way_side(pitcher)

        # IMAGE OUTPUT APPLIES TO THE COMBINED CARD ONLY
        hitter.image.output_folder_path = kwargs.get('output_folder_path', None)
        hitter.image.upload_to_supabase = kwargs.get('upload_to_supabase', None)
        show_image = kwargs.get('show_image', False)
        if show_image or hitter.image.output_folder_path or hitter.image.upload_to_supabase:
            hitter.generate_card_image(show=show_image)
            if hitter.image.upload_to_supabase:
                hitter.upload_image_to_supabase()

        if kwargs.get('print_to_cli', False):
            hitter.print_player()
            pitcher.print_player()
        return hitter

    def _build_side(self, player_type: PlayerType, base_name: str, side_inputs: dict[str, Any]) -> ShowdownPlayerCard:
        role = 'hitting' if player_type == PlayerType.HITTER else 'pitching'
        payload = generate_card(
            image_libraries=self.image_libraries,
            client=self.client,
            name=f"{base_name} {self.SIDE_NAME_SUFFIXES[player_type]}",
            # A SIDE THE ARCHIVE DOESN'T HAVE (EX: COLON'S HITTING) COMES FROM THE MLB API, NOT A BREF SCRAPE.
            # THE SIDE'S TYPE OVERRIDE ALREADY ASKS FOR THIS; IT'S EXPLICIT SO THE TWO-WAY BUILD NEVER DEPENDS ON IT
            avoid_bref_scrape=True,
            **side_inputs,
        )
        # GENERATE_CARD CHECKS THE SIDE'S TYPE OVERRIDE (SEE ShowdownPlayerCard.role_stats_error)
        if payload.get('error'):
            raise Exception(f"Can't make a two-way card ({role} side): {payload.get('error_for_user') or payload['error']}")
        return ShowdownPlayerCard(**payload['card'])

def generate_card(image_libraries: list[ImageLibrary] = None, client: Optional[ClientContext] = None, generation_source: Optional[str] = None, **kwargs) -> dict[str, Any]:
    """
    Responsible for processing Showdown Bot Player Cards across API, CLI, and Web App.
    
    Output is a JSON object containing the following objects:
    - `card`: ShowdownPlayerCard object with all stats
    - `historical_season_trends`: List of historical yearly cards for the player, if `show_historical_points` is True
    - `in_season_trends`: Dictionary of in-season trends for the player, if `season_trend_date_aggregation` is provided
    - `latest_game_box_score`: Box score data for the player's latest game, if available
    - `error`: Error message if an error occurs during card generation, otherwise None

    Args:
        image_libraries: Auto image libraries to search, in order (resolved from the user's account). Kept out
            of kwargs so folder ids are never logged.
        **kwargs: Keyword arguments that can include:
            - name: Name of the player (required)
            - year: Year of the player (required)
            - ... (other parameters as needed for card generation)
    
    Returns:
        A dictionary containing the card data and any additional information.
        If an error occurs, it will contain an 'error' key with the error message.
    """

    # SETUP KNOWN PARAMETERS
    started_at = time.monotonic()
    # WHICH STEP IS RUNNING, LOGGED WITH A FAILURE: inputs -> stats -> card (stats, chart, image) -> trends.
    # A card already in the archive skips straight to `cached_card`.
    stage = 'inputs'
    stats: dict[str, Any] = kwargs.get('stats', None)
    card: ShowdownPlayerCard = None
    additional_logs: dict[str, Any] = {}
    final_card_payload: dict[str, Any] = {}

    # SETUP LOGGING
    log_to_db = kwargs.get('store_in_logs', False)
    caller_db_for_logs = kwargs.get('db_connection', None)
    user_id = kwargs.get('user_id', None)

    def log_submission(card: ShowdownPlayerCard, additional_attributes: dict[str, Any]) -> Optional[str]:
        """Log the submission, borrowing a connection only for the duration of the write (unless the caller supplied one).
        Returns the logged custom card's id, which is how it's referenced later (e.g. added to a release)."""
        if not log_to_db:
            return None
        log_kwargs = dict(
            card=card,
            user_inputs=kwargs,
            additional_attributes={**additional_attributes, 'request_duration': round(time.monotonic() - started_at, 2)},
            client=client,
            generation_source=generation_source,
        )
        try:
            if caller_db_for_logs is not None:
                return caller_db_for_logs.log_custom_card_submission(**log_kwargs)
            with PostgresDB() as db:
                return db.log_custom_card_submission(**log_kwargs)
        except Exception as e:
            print(f"Failed to log card submission: {e}")
            return None

    try:

        # LOG ORIGINAL NAME
        # WE LOG THIS BEFORE ANY PROCESSING BECAUSE WE WANT TO CAPTURE EXACTLY WHAT THE USER INPUT, EVEN IF IT CAUSED AN ERROR LATER ON
        kwargs['name_original'] = kwargs.get('name', None)

        # ADD RANDOM PLAYER ID AND YEAR IF NEEDED
        if kwargs.get('randomize', False):
            # GET RANDOM PLAYER ID AND YEAR
            random_player = generate_random_player(**kwargs)
            if random_player is None:
                raise Exception("Random Player Generation Failed")
            kwargs['name'] = random_player.bref_id
            kwargs['year'] = str(random_player.year)

        # REPLACE NAME WITH PLAYER ID IF PROVIDED
        if kwargs.get('player_id', None):
            kwargs['name'] = kwargs['player_id']

        # REMOVE IMAGE PREFIXES FROM KEYS
        kwargs = clean_kwargs(kwargs)
        if not kwargs.get('file_format'):
            kwargs['file_format'] = DEFAULT_RENDER_FILE_FORMAT

        # FICTIONAL PLAYER: STATS COME FROM THE REGISTRY, SO NOTHING IS SCRAPED OR LOOKED UP. RESOLVED BEFORE ANY
        # OTHER SOURCE (OR THE TWO-WAY BUILD) CAN SEE AN ID THAT ISN'T A REAL PLAYER'S
        kwargs.pop('fictional', None) # SERVER-RESOLVED ONLY
        fictional_players = FictionalPlayerRegistry.load()
        fictional_player = fictional_players.find_requested(kwargs)
        if fictional_player:
            stats = fictional_players.stats_for_request(fictional_player, kwargs)
            if stats is not None: # NONE FOR A TWO-WAY CARD: EACH SIDE COMES BACK THROUGH HERE
                kwargs['datasource'] = Datasource.MANUAL.value

        # TWO-WAY CARD: BUILD EACH SIDE THROUGH THIS SAME PIPELINE, THEN RENDER ONE IMAGE WITH BOTH
        if TwoWayCardGenerator.is_requested(kwargs):
            stage = 'two_way'
            card = TwoWayCardGenerator(image_libraries=image_libraries, client=client).build(**kwargs)
            additional_logs.update({'error': None, 'error_for_user': None})
            custom_card_id = log_submission(card=card, additional_attributes=additional_logs)
            return additional_logs | {
                'card': card.as_json(),
                'custom_card_id': custom_card_id,
                'historical_season_trends': None,
                'in_season_trends': None,
                'latest_game_box_score': None,
            }

        # THE TWO-WAY REQUEST FLAG ISN'T A CARD INPUT: THE CARD'S OWN `two_way` FIELD HOLDS THE PITCHING SIDE
        kwargs.pop('two_way', None)
        # A SEASON BREF WOULD HAVE TO SCRAPE COMES FROM THE MLB API INSTEAD (SET BY TwoWayCardGenerator; TYPE OVERRIDES TOO, BELOW)
        avoid_bref_scrape = bool(kwargs.pop('avoid_bref_scrape', False))

        # RAISE ERROR IF YEAR IS NOT PROVIDED BY USER OR SHUFFLE
        if kwargs.get('year', None) is None:
            raise Exception("Year is a required input.")
        
        # PREPARE STATS
        stage = 'stats'
        expected_source = Datasource(kwargs.get('datasource', 'BREF'))
        if fictional_player:
            kwargs.pop('stats', None)
        elif expected_source == Datasource.MANUAL:
            if not stats:
                raise Exception("Stats must be provided when datasource is MANUAL.")
            
            try:
                try:
                    stats = json.loads(stats)
                except json.JSONDecodeError:
                    # Fall back to ast.literal_eval to support Python dict syntax (single quotes)
                    stats = ast.literal_eval(stats)
                kwargs.pop('stats') # Remove stats from kwargs since it's not needed beyond this point and can cause issues with ShowdownPlayerCard initialization
            except Exception as e:
                stats = {}
                raise Exception(f"Failed to parse stats JSON: {str(e)}")
        else:
            if stats is None and 'stats' in kwargs:
                kwargs.pop('stats')
        
        stats_period_type = kwargs.get('stats_period_type', 'REGULAR')
        stats_period = StatsPeriod(type=stats_period_type, **kwargs)
        if fictional_player:
            stats_period.source = 'Fictional'

        # ALL NON-MLB CARDS ARE THROUGH MLB'S API
        if not stats_period.is_mlb:
            expected_source = Datasource.MLB_API
            # IF THE PLAYER ID LOOKS LIKE A BREF ID, RESET IT TO THE NAME FIELD AND LET MLB API FIGURE IT OUT. THIS ALLOWS USERS TO INPUT BREF IDS FOR NON-MLB PLAYERS WITHOUT CAUSING ISSUES WITH THE BASEBALL REFERENCE SCRAPER.
            if str(kwargs.get('name', '')).endswith(('1', '2', '3', '4', '5', '6', '7', '8', '9', '0')):
                kwargs['name'] = kwargs.get('name_original', '')
        
        # CHANGE EXPECTED DATASOURCE TO MLB API IF MULTI-YEAR DATE RANGE
        if stats_period.has_game_logs and stats_period.is_multi_year:
            expected_source = Datasource.MLB_API

        # ISOLATING A POSTSEASON ROUND REQUIRES LIVE GAME LOGS (ARCHIVED ONES CAN BE MISSING THE ROUND)
        if stats_period.requires_live_mlb_api:
            expected_source = Datasource.MLB_API

        # FULL CAREERS THAT REACH MLB API SEASONS CAN'T BE BUILT FROM BREF
        resolved_mlb_id = None
        if stats_period.is_full_career and expected_source == Datasource.BREF:
            resolved_mlb_id = find_mlb_id_for_mlb_api_career(stats_period=stats_period, **kwargs)
            if resolved_mlb_id:
                expected_source = Datasource.MLB_API

        # SKIP A LIVE BREF SCRAPE (BREF RATE LIMITS) FOR TWO-WAY SIDES AND HITTER/PITCHER OVERRIDES: SEASONS THE
        # CACHE OR ARCHIVE HAS STAY ON BREF, ANYTHING ELSE IS PULLED FROM THE MLB API. SPLITS ONLY WORK ON BREF.
        avoid_bref_scrape = avoid_bref_scrape or stats_period.player_type_override is not None
        baseball_reference_stats: Optional[BaseballReferenceScraper] = None
        bref_stored_stats: Optional[dict] = None
        bref_archive_list: Optional[list[PlayerArchive]] = None
        if avoid_bref_scrape and expected_source == Datasource.BREF and stats_period.type != StatsPeriodType.SPLIT:
            baseball_reference_stats = BaseballReferenceScraper(stats_period=stats_period, **kwargs)
            if stats_period.is_multi_year:
                # EVERY SEASON IN THE PERIOD HAS TO BE ARCHIVED (A CAREER: ANY), OR THE MISSING ONES WOULD BE SCRAPED
                bref_archive_list = [] if baseball_reference_stats.ignore_archive else baseball_reference_stats.fetch_archived_seasons()
                archived_years = {archive.year for archive in bref_archive_list}
                has_stored_stats = len(archived_years) > 0 if stats_period.is_full_career \
                                    else set(stats_period.year_list or []).issubset(archived_years)
            else:
                bref_stored_stats = baseball_reference_stats.fetch_stored_player_stats()
                has_stored_stats = bool(bref_stored_stats)
            if not has_stored_stats:
                expected_source = Datasource.MLB_API
                # BREF ID -> MLB ID, FALLING BACK TO A NAME SEARCH FOR A PLAYER THE ID MAP DOESN'T HAVE
                resolved_mlb_id = resolve_mlb_id(build_mlb_api(kwargs), name=baseball_reference_stats.baseball_ref_id, name_original=kwargs.get('name_original'))
                baseball_reference_stats = None
                bref_archive_list = None

        # CHECK FOR YEAR IN THE FUTURE AND WBC
        edition_raw = kwargs.get('edition', None)
        edition = Edition(edition_raw) if edition_raw else None
        if edition == Edition.WBC and stats_period.year_int and stats_period.year_int == 2026 and datetime.now().month < 4:
            kwargs['year'] = '2025' # TEMPORARY FIX TO ALLOW WBC 2025 NON-MLB CARDS TO BE GENERATED BEFORE THE 2025 SEASON STARTS. WILL BE REMOVED ONCE 2025 WBC CARDS ARE AVAILABLE.
            stats_period = StatsPeriod(type=stats_period_type, **kwargs)

        # CHECK FOR PRE-PROCESSED CARD IN DB
        preprocessed_card = check_for_preprocessed_card(stats_period=stats_period, **kwargs)
        if preprocessed_card:
            stage = 'cached_card'

            # RESET IMAGE SETTINGS TO WHAT USER INPUTTED
            image_source = ImageSource(**kwargs)
            image_source.set_libraries(image_libraries)
            image = ShowdownImage(source=image_source, **kwargs)
            preprocessed_card.image = image
            preprocessed_card.generate_card_image(show=kwargs.get('show_image', False))

            if kwargs.get('print_to_cli', False): preprocessed_card.print_player()

            additional_logs['error'] = None
            additional_logs['error_for_user'] = None
            custom_card_id = log_submission(card=preprocessed_card, additional_attributes=additional_logs)

            final_card_payload = additional_logs
            final_card_payload['card'] = preprocessed_card.as_json()
            final_card_payload['custom_card_id'] = custom_card_id

            return final_card_payload # STOP PROCESSING

        
        scraper_load_time = None
        wbc_lookup_mlb_id: int | None = None # SET BY THE DATASOURCE THAT FOUND THE PLAYER
        wbc_lookup_bref_id: str | None = None

        # COMPLETED MLB API SEASONS ARE ARCHIVED BY THE ROSTER SNAPSHOT, SO SKIP THE LIVE PULL
        archived_mlb_api_season = fetch_completed_mlb_api_season_from_archive(stats_period=stats_period, **kwargs) \
                                    if expected_source == Datasource.MLB_API and resolved_mlb_id is None else None

        match expected_source:
            case Datasource.MLB_API if archived_mlb_api_season:
                start_time = datetime.now()
                wbc_lookup_mlb_id = archived_mlb_api_season.mlb_id
                stats = NormalizedPlayerStats(**archived_mlb_api_season.stats).as_dict()
                # ROWS SNAPSHOTTED BEFORE NATIONALITY WAS MAPPED FROM THE MLB API HAVE NONE, SO LOOK IT UP
                if not stats.get('nationality') and archived_mlb_api_season.mlb_id:
                    stats['nationality'] = fetch_mlb_api_nationality(archived_mlb_api_season.mlb_id, **kwargs)
                stats_period.source = 'Archive'
                scraper_load_time = (datetime.now() - start_time).total_seconds()

            case Datasource.MLB_API:
                start_time = datetime.now()

                # PULL FROM MLB API
                # NORMALIZE FORMAT
                mlb_stats_api = build_mlb_api(kwargs)
                league = kwargs.get('league', 'MLB')
                # THE NAME FIELD CAN HOLD A BREF ID (FROM THE PLAYER SEARCH), SO RESOLVE THE REAL PLAYER ID WHEN ISOLATING A POSTSEASON ROUND
                if resolved_mlb_id is None and stats_period.requires_live_mlb_api:
                    resolved_mlb_id = resolve_mlb_id(mlb_stats_api, name=kwargs.get('name'), name_original=kwargs.get('name_original'))
                # Strip all extra overrides from the search name (ex: "Shohei Ohtani (Pitching)" -> "Shohei Ohtani") to improve MLB API search results. MLB API is very bad at handling extra characters in the search query.
                search_name = str(resolved_mlb_id) if resolved_mlb_id else (kwargs.get('name_original', '') if stats_period.is_multi_year else kwargs.get('name', ''))
                if search_name:
                    search_name = search_name.split('(')[0].strip()
                player_data = mlb_stats_api.build_full_player_from_search(search_name=search_name, stats_period=stats_period, league=league)
                if player_data is None:
                    raise Exception(f"Player not found in MLB API with name: {search_name} and year: {kwargs.get('year', '')} in the {league}. Check spelling or try using the player's MLB ID from the URL on MLB.com as the name instead. Ex: https://www.mlb.com/player/aaron-judge-592450 would have a player ID of 592450.")
                wbc_lookup_mlb_id = player_data.id
                normalized_player_stats = PlayerStatsNormalizer.from_mlb_api(player=player_data, stats_period=stats_period)

                if normalized_player_stats is None or normalized_player_stats.PA is None or normalized_player_stats.PA == 0:
                    # A HITTER/PITCHER OVERRIDE FOR A ROLE HE NEVER PLAYED (EX: MIKE TROUT (PITCHER)) GETS THE SAME MESSAGE AS ON BREF
                    if stats_period.player_type_override:
                        role = 'pitching' if stats_period.player_type_override == PlayerType.PITCHER else 'hitting'
                        raise Exception(f"{player_data.full_name} has no {role} stats for {kwargs.get('year', '')}. Set Type back to Auto, or pick the other type.")
                    raise Exception(f"No stats found for player and year combination.")

                # MLB API DOES NOT HAVE REQUIRED DEFENSIVE METRICS
                # GRAB FROM FANGRAPHS IF AVAILABLE
                has_pulled_fangraphs_defense = False
                defense_empty_warning = "Failed to fetch defensive stats. Using league avg for defense instead."
                if player_data.fangraphs_id and normalized_player_stats.type == PlayerType.HITTER and stats_period.is_mlb:
                    try:
                        # CHECK FOR A CACHED SNAPSHOT FIRST (Fangraphs blocks some hosts, e.g. GitHub Actions, with a Cloudflare challenge)
                        fielding_stats_list = []
                        if not stats_period.is_multi_year:
                            try:
                                with PostgresDB(is_archive=True) as snapshot_db:
                                    fielding_stats_list = snapshot_db.fetch_fangraphs_fielding_stats(
                                        player_ids=[player_data.fangraphs_id],
                                        season=stats_period.last_year,
                                        as_of_date=stats_period.end_date if stats_period.is_date_range else None,
                                    )
                            except Exception:
                                fielding_stats_list = []

                        if not fielding_stats_list:
                            fangraphs_api = FangraphsAPIClient()
                            fielding_stats_list = fangraphs_api.fetch_leaderboard_stats(
                                stat_type="fld",
                                season_start=stats_period.first_year,
                                season_end=stats_period.last_year,
                                position="all",
                                fangraphs_player_ids=[str(player_data.fangraphs_id)],
                            )
                        # INJECT INTO NORMALIZED STATS
                        position_stats = [PositionStats.from_fangraphs_fielding_stats(FieldingStats(**pos_stats)) for pos_stats in fielding_stats_list]
                        # TEAM OVERRIDE: FANGRAPHS IS SEASON-WIDE, SO KEEP ONLY THE CLUB'S POSITIONS AND SHARE OF IT
                        if stats_period.team_override:
                            position_stats = normalized_player_stats.club_scoped_defense(position_stats)
                        normalized_player_stats.inject_defensive_stats_list(position_stats_list=position_stats, source=Datasource.FANGRAPHS)
                        has_pulled_fangraphs_defense = len(position_stats) > 0
                    except Exception as e:
                        if normalized_player_stats.warnings is None:
                            normalized_player_stats.warnings = []
                        if player_data.positions and len(player_data.positions) > 0 \
                            and list(player_data.positions.keys()) != ['DH']: # IF THE PLAYER HAS NO POSITIONS OR IS A DH, WE DON'T NEED TO WARN ABOUT MISSING DEFENSE
                            
                            normalized_player_stats.warnings.append(defense_empty_warning)

                # IF FANGRAPHS FAILS, USE STATCAST DEFENSE IF AVAILABLE
                # (NOT FOR A TEAM OVERRIDE: STATCAST'S OAA IS SEASON-WIDE WITH NO GAMES PER POSITION TO SCALE IT BY)
                if not has_pulled_fangraphs_defense and normalized_player_stats.type == PlayerType.HITTER and stats_period.is_mlb and stats_period.is_during_statcast_era \
                        and not stats_period.team_override:
                    statcast_api_client = StatcastAPIClient()
                    oaa_dict = statcast_api_client.fetch_defense_for_player(stats_period=stats_period, mlb_player_id=player_data.id)
                    normalized_player_stats.inject_statcast_oaa(oaa_stats=oaa_dict)
                    if len(oaa_dict) > 0 and normalized_player_stats.warnings and defense_empty_warning in normalized_player_stats.warnings:
                        normalized_player_stats.warnings.remove(defense_empty_warning)
                        
                if not normalized_player_stats.bref_id and player_data.id:
                    with PostgresDB(is_archive=True) as db:
                        bref_id = db.fetch_bref_id_for_mlb_id(player_data.id)
                    normalized_player_stats.add_bref_id(bref_id)

                # MLB API ONLY HAS AWARD WINNERS, NOT VOTING PLACEMENTS (EX: 2ND IN MVP)
                # GRAB FROM THE CACHED BREF SNAPSHOT IF AVAILABLE
                if stats_period.is_mlb:
                    try:
                        with PostgresDB(is_archive=True) as db:
                            award_voting_results = db.fetch_bref_award_voting(seasons=stats_period.year_list, mlb_ids=[player_data.id])
                        normalized_player_stats.inject_award_voting(award_voting_results)
                    except Exception as e:
                        print(f"Failed to inject award voting: {e}")

                if stats_period.is_mlb and stats_period.is_during_statcast_era and normalized_player_stats.type == PlayerType.HITTER:
                    statcast_api_client = StatcastAPIClient()
                    sprint_speed_data = statcast_api_client.fetch_sprint_speed_for_player(stats_period=stats_period, player_id=player_data.id)
                    normalized_player_stats.sprint_speed = sprint_speed_data.sprint_speed if sprint_speed_data else None

                # TODO: EVENTUALLY PASS INTO SHOWDOWN PLAYER CARD AS CLASS
                stats = normalized_player_stats.as_dict()
                stats_period.source = 'MLB Stats API'
                scraper_load_time = (datetime.now() - start_time).total_seconds()

            case Datasource.BREF:

                # SETUP BASEBALL REFERENCE SCRAPER (UNLESS THE SCRAPE CHECK ABOVE ALREADY DID)
                baseball_reference_stats = baseball_reference_stats or BaseballReferenceScraper(stats_period=stats_period, **kwargs)
                wbc_lookup_bref_id = baseball_reference_stats.baseball_ref_id

                # FOR MULTI-YEAR CARDS, FIRST CHECK ARCHIVE DB
                if baseball_reference_stats.stats_period.is_multi_year and not baseball_reference_stats.ignore_archive:
                    player_archive_list: list[PlayerArchive] = bref_archive_list if bref_archive_list is not None \
                                                                else baseball_reference_stats.fetch_archived_seasons()

                    # FILTER TO YEARS IN STATS PERIOD
                    # STATS JSON ONLY HOLDS THE FINAL TEAM + SEASON TOTAL G, SO CARRY OVER THE ROW'S PER-TEAM GAMES FOR TEAM SELECTION
                    stats_yearly_list = [
                        NormalizedPlayerStats(primary_datasource=Datasource.BREF, year_id=str(d.year), **(
                            {'team_games_played_dict': d.chronological_team_games_played_dict or None}
                            | d.stats
                            | ({'year_ID': str(d.year)} if d.stats.get('year_ID', None) is None else {})
                        )) \
                            for d in player_archive_list \
                            if (d.year in baseball_reference_stats.stats_period.year_list or baseball_reference_stats.stats_period.is_full_career) \
                                and d.stats is not None and len(d.stats) > 0
                    ]
                    if len(stats_yearly_list) > 0:
                        # COMBINE STATS FROM EACH YEAR
                        combined_stats = PlayerStatsNormalizer.combine_multi_year_stats(stats_yearly_list, stats_period=baseball_reference_stats.stats_period)
                        stats = combined_stats.as_dict()
                        stats_period = baseball_reference_stats.stats_period
                        stats_period.year_list = [int(y.year_id) for y in stats_yearly_list]
                        stats_period.source = 'Archive'
                    
                # FETCH STATS THE OLD WAY
                if not stats:
                    stats = bref_stored_stats or baseball_reference_stats.fetch_player_stats()

                    # UPDATE STATS PERIOD BASED ON BREF STATS
                    stats_period = baseball_reference_stats.stats_period
                    stats['warnings'] = baseball_reference_stats.warnings
                    scraper_load_time = baseball_reference_stats.load_time

                # ALWAYS APPLY THESE
                kwargs['player_type_override'] = baseball_reference_stats.player_type_override
                kwargs['team_override'] = baseball_reference_stats.team_override

            case Datasource.MANUAL:
                """"""

        # -----------------------------------
        # HIT MLB API FOR REALTIME STATS
        # ONLY APPLIES WHEN
        # 1. YEAR IS CURRENT YEAR
        # 2. REALTIME STATS ARE ENABLED
        # 3. STATS PERIOD IS REGULAR SEASON
        # -----------------------------------
        game_boxscore: dict = None
        existing_game_logs = stats.get('game_logs', None) or []
        pull_latest_game_data = expected_source in [Datasource.MLB_API] \
                                and stats_period.is_this_year \
                                and not kwargs.get('disable_realtime', False) \
                                and stats_period.check_for_realtime_stats \
                                and len(existing_game_logs) > 0
        if pull_latest_game_data:
            try:
                latest_game = existing_game_logs[-1]
                game_date_str = latest_game.get('date', None)
                game_pk = latest_game.get('game_pk', None)
                if game_pk and game_date_str and datetime.strptime(game_date_str, "%Y-%m-%d").date() >= (datetime.now().date() - timedelta(days=1)):
                    mlb_stats_api = MLBStatsAPI_V2()
                    game_boxscore = mlb_stats_api.games.get_game_boxscore(game_pk)
            except Exception as e:
                print("Error loading game: ", e)

        # IF WBC CARD, WE HAVE TO CHECK THE DB FOR WHAT TEAM THEY WERE ON:
        edition_str = kwargs.get('edition', None)
        edition = Edition(edition_str) if edition_str else None
        if edition and edition == Edition.WBC:
            with PostgresDB() as db:
                wbc_team_info = db.fetch_wbc_team_for_player(year=stats_period.year_int, mlb_id=wbc_lookup_mlb_id, bref_id=wbc_lookup_bref_id)
            if wbc_team_info:
                wbc_team_abbreviation, wbc_team_year = wbc_team_info
                kwargs['wbc_team'] = wbc_team_abbreviation
                kwargs['wbc_year'] = wbc_team_year
            else:
                # Remove edition and warn user
                kwargs.pop('edition', None)
                stats['warnings'] = stats.get('warnings', []) + ["Could not find WBC team for this player in the database. Double check the player was a part of a WBC roster in the year provided or following year. Note that non-MLB WBC players are only available for 2025/2026."]

        # PLAYER-BASED NORMALIZERS NEED THE PLAYER'S OTHER ARCHIVED SEASONS
        # KWARGS KEEP THE RAW INPUT FOR LOGGING; THE CARD GETS THE BUILT NORMALIZER
        stat_normalizer = StatNormalizer.from_input(kwargs.get('stat_normalizer', None))
        if stat_normalizer and stat_normalizer.type.is_player_based and not fictional_player:
            stat_normalizer.baseline = fetch_stat_normalizer_baseline(
                normalizer_type=stat_normalizer.type,
                bref_id=stats.get('bref_id', None) or kwargs.get('bref_id', None),
                player_type=kwargs.get('player_type_override', None) or stats.get('type', None),
                card_years=stats_period.year_list or convert_year_string_to_list(str(kwargs['year'])) or [],
            )

        # PROCESS CARD
        stage = 'card'
        image_source = ImageSource(**kwargs)
        image_source.set_libraries(image_libraries)
        image = ShowdownImage(source=image_source, **kwargs)
        card = ShowdownPlayerCard(
            stats_period=stats_period, 
            stats=stats, 
            realtime_game_logs=[game_boxscore] if game_boxscore else None, 
            image=image,
            warnings=stats.get('warnings', []),
            fictional=fictional_players.card_info(fictional_player, year=str(kwargs['year']).strip()) if fictional_player else None,
            **(kwargs | {'stat_normalizer': stat_normalizer})
        )

        # A HITTER/PITCHER OVERRIDE THE PLAYER'S SEASON CAN'T BACK (EX: MIKE TROUT (PITCHER)) ERRORS INSTEAD OF
        # QUIETLY BUILDING HIS USUAL CARD
        if stats_period.player_type_override:
            role_stats_error = card.role_stats_error(stats_period.player_type_override)
            if role_stats_error:
                raise Exception(f"{role_stats_error}. Set Type back to Auto, or pick the other type.")

        # EXTRA OPTIONS
        stage = 'trends'
        show_historical_points = kwargs.get("show_historical_points", False)
        in_season_trend_aggregation = kwargs.get("season_trend_date_aggregation", None)

        if show_historical_points and not fictional_player:
            historical_season_trends_data = generate_all_historical_yearly_cards_for_player(actual_card=card, **kwargs)
            additional_logs["historical_season_trends"] = historical_season_trends_data.as_json() if historical_season_trends_data else None

        if in_season_trend_aggregation:
            in_season_trends_data = generate_in_season_trends_for_player(
                actual_card=card, 
                date_aggregation=in_season_trend_aggregation, 
                **kwargs
            )
            if in_season_trends_data:
                additional_logs["in_season_trends"] = in_season_trends_data.as_json() 
                # NEED DAY OVER DAY POINTS IN GAME BOXSCORE FOR DISPLAY PURPOSES
                game_pts_change = in_season_trends_data.pts_change.get('day', None)
                if game_boxscore and game_pts_change:
                    game_boxscore['game_player_pts_change'] = game_pts_change

        # ADD LATEST GAME BOX SCORE
        additional_logs["latest_game_box_score"] = game_boxscore

        # THERE WERE NO ERRORS IF WE GOT HERE
        additional_logs['error'] = None
        additional_logs['error_for_user'] = None

        # ADD ANY OTHER CONTEXTUAL LOGGING
        additional_logs['scraper_load_time'] = scraper_load_time

        # ADD CODE TO LOG CARD TO DB
        custom_card_id = log_submission(card=card, additional_attributes=additional_logs)

        # CONVERT CARD TO DICT AND RETURN IT
        final_card_payload = additional_logs
        final_card_payload['card'] = card.as_json()
        final_card_payload['custom_card_id'] = custom_card_id

        return final_card_payload

    except Exception as e:

        error_full = str(e)[:250]

        # INPUTS
        name = kwargs.get('name', 'Unknown Player')
        year = kwargs.get('year', 'Unknown Year')
        stats = stats or {}

        # HELPFUL CONTEXT FOR ERRORS
        try: input_year_int = int(year)
        except: input_year_int = None
        player_years_as_strings = stats.get('years_played', [])
        player_years_as_ints = [int(y) for y in player_years_as_strings]
        first_year = min(player_years_as_ints) if len(player_years_as_ints) > 0 else 0
        last_year = max(player_years_as_ints) if len(player_years_as_ints) > 0 else 9999

        # CHANGE LAST YEAR TO CURRENT YEAR IF ARCHIVE IS AS OF LAST YEAR
        # ONLY APPLIES IF MLB SEASON HAS STARTED AND ITS BEFORE NOVEMBER
        current_year = datetime.now().year
        current_month = datetime.now().month
        if last_year == (current_year - 1) and current_month >= 3 and current_month < 11:
            last_year = current_year

        # FINAL BOOLS
        is_user_year_before_player_career_start = input_year_int < first_year if input_year_int else False
        is_error_cannot_find_bref_page = "cannot find bref page" in (error_full.lower() or '')
        is_error_too_many_requests_to_bref = "429 - TOO MANY REQUESTS TO " in error_full.upper() and "baseball-ref" in error_full.lower()
        is_error_missing_mlb_api_data = "no stats found for player and year combination" in error_full.lower()

        # ERROR SENT TO USER
        error_for_user = error_full
        year_range_error_message = f"The year you selected ({year}) falls outside of {name}'s career span, which is from {first_year} to {last_year}."
        if is_error_too_many_requests_to_bref:
            # ALERT USER THAT BREF IS LOCKING OUT THE BOT
            error_for_user = "There have been too many Bot requests to bref in the last hour. Try again in 30-60 mins."
        elif is_error_cannot_find_bref_page:
            # TRY TO GIVE CONTEXT INTO WHY A BASEBALL REFERENCE PAGE WAS NOT FOUND FOR THE NAME/YEAR
            error_for_user = "Player/year not found on Baseball Reference. "
            edition_raw = kwargs.get('edition', None)
            edition = edition_raw if edition_raw and type(edition_raw) == Edition else Edition(edition_raw)
            if is_user_year_before_player_career_start:
                error_for_user += year_range_error_message
            elif edition == Edition.WBC:
                error_for_user += "For non-MLB WBC players, customs are only available for 2025/2026. For MLB WBC players, double check the player was a part of a WBC roster in the year provided or following year."
            else:
                error_for_user += "If looking for a rookie try using their bref id as the name (ex: 'ramirjo01')"
        elif is_user_year_before_player_career_start:
            error_for_user = year_range_error_message
        elif is_error_missing_mlb_api_data:
            error_for_user = "Failed to retrieve valid stats from MLB API for the player. Check the year and name spelling. If needed, grab the player's ID from MLB.com via the url and enter it as the name. Ex: https://www.mlb.com/player/ramon-laureano-656555 would have a player ID of 656555."
        print("--------- ERROR MESSAGE ---------")
        traceback.print_exc()
        print("---------------------------------")

        # LOG THE ERROR
        log_submission(
            card=card,  # NO FULL CARD WAS GENERATED DUE TO THE ERROR
            additional_attributes={
                'error': error_full,
                'error_for_user': error_for_user,
                'error_type': type(e).__name__,
                'error_stage': stage,
                'error_detail': traceback.format_exc()[-4000:],
                'historical_season_trends': None,
                'in_season_trends': None,
                'latest_game_box_score': None,
                'scraper_load_time': None,
                'version': '',
                'user_id': user_id,
            }
        )

        final_card_payload = {
            'card': card.as_json() if card else None,  # NO FULL CARD WAS GENERATED DUE TO THE ERROR
            'error': error_full,
            'error_for_user': error_for_user,
            'historical_season_trends': None,
            'in_season_trends': None,
            'latest_game_box_score': None,
        }
    
        return final_card_payload

def fetch_stat_normalizer_baseline(normalizer_type: StatNormalizerType, bref_id: Optional[str], player_type: PlayerType | str | None, card_years: list[int]) -> Optional[dict[str, Any]]:
    """Build a player-based normalizer's baseline from the player's other seasons in the archive.

    Returns:
      Baseline stat line, or None when the player has no usable other seasons (card falls back to replacement level).
    """
    if not bref_id or not player_type:
        return None
    player_type_str = (player_type.value if isinstance(player_type, PlayerType) else str(player_type)).upper()

    try:
        with PostgresDB(is_archive=True) as db:
            archive_rows = db.fetch_all_player_year_stats_from_archive(bref_id=bref_id)
    except Exception as e:
        print(f"Failed to fetch stat normalizer seasons: {e}")
        return None

    # FULL-SEASON ROWS ONLY (NO SNAPSHOTS OR TEAM SPLITS), ONE PER YEAR
    seasons: dict[int, dict[str, Any]] = {}
    for row in archive_rows:
        if row.player_type.upper() != player_type_str or row.historical_date or row.team_override or not row.stats:
            continue
        seasons.setdefault(int(row.year), row.stats)

    return normalizer_type.player_baseline(seasons=seasons, card_years=[int(y) for y in card_years])

def generate_all_historical_yearly_cards_for_player(actual_card:ShowdownPlayerCard, **kwargs) -> CareerTrends:
    """Generate all historical yearly cards for a player."""

    if actual_card.bref_id is None:
        return None
    
    # QUERY ARCHIVE FOR PLAYER
    with PostgresDB(is_archive=True) as db:
        yearly_archive_data = db.fetch_all_player_year_stats_from_archive(bref_id=actual_card.bref_id, type_override=actual_card.player_type_override)
    if len(yearly_archive_data) == 0:
        return None

    # ITERATE THROUGH EACH YEAR
    yearly_trends_data: dict[str, TrendDatapoint] = {}
    kwargs.pop('name', None) # Remove name from kwargs to avoid confusion
    kwargs.pop('print_to_cli', None) # Remove print_to_cli from kwargs to avoid confusion
    kwargs.pop('show_image', None) # Remove show_image from kwargs to avoid confusion
    kwargs.pop('chart_version', None) # Remove year from kwargs to avoid confusion
    
    for year_archive in yearly_archive_data:

        # BUILD SHOWDOWN CARD
        try:
            filtered_kwargs = {k: v for k, v in kwargs.items() if k not in [
                "name", "year", "stats", "stats_period", "player_type_override",
            ]}
            yearly_card = ShowdownPlayerCard(
                name=year_archive.name, 
                year=str(year_archive.year), 
                stats=year_archive.stats,
                stats_period=StatsPeriod(type=StatsPeriodType.REGULAR_SEASON, year=str(year_archive.year)),
                player_type_override=year_archive.player_type_override,
                print_to_cli=False,
                show_image=False,
                chart_version=1,
                **filtered_kwargs
            )
            if yearly_card.player_type != actual_card.player_type:
                continue
            yearly_trends_data[int(year_archive.year)] = yearly_card.trend_line_data()
        except Exception as e:
            print(e)
            continue # SKIP YEAR
    
    # ADD CURRENT YEAR
    if len(yearly_trends_data) > 0 and actual_card.stats_period.year_int is not None:
        latest_historical_year = max(yearly_trends_data.keys())
        if actual_card.stats_period.year_int > latest_historical_year:
            yearly_trends_data[str(actual_card.stats_period.year_int)] = actual_card.trend_line_data()

    if actual_card.print_to_cli and len(yearly_trends_data) > 0:
        # PRINT HISTORICAL POINTS
        print("\nHISTORICAL POINTS")
        avg_points = int(round(sum([c.points for c in yearly_trends_data.values()]) / len(yearly_trends_data)))
        table = PrettyTable(field_names=['AVG'] + list(yearly_trends_data.keys()))
        table.add_row([str(avg_points)] + [f"{c.points}" for c in yearly_trends_data.values()])
        print(table)
    
    # GET ALL HISTORICAL CARDS
    return CareerTrends(yearly_trends=yearly_trends_data)

def generate_in_season_trends_for_player(actual_card: ShowdownPlayerCard, date_aggregation:str, team_override:Team | str = None, include_day_over_day: bool = False, points_change_cutoff_date: date = None, **kwargs) -> InSeasonTrends:
    """Generate in-season trends for a player. Done on a weekly or monthly basis, showing points per week.

    Args:
        points_change_cutoff_date: If provided, the weekly `points_change` value is only populated when the
            player's most recent game log date is on or after this date. Used to avoid showing a stale weekly
            trend for players who haven't played recently (e.g. injured, traded, offseason).
    """

    # REMOVE PRINT TO CLI
    kwargs.pop('print_to_cli', None)
    kwargs.pop('show_image', None)
    kwargs.pop('chart_version', None)
    
    # CHECK FOR GAME LOGS
    game_logs = actual_card.stats.get(StatsPeriodType.DATE_RANGE.stats_dict_key, [])
    if len(game_logs) == 0 or actual_card.stats_period.is_multi_year:
        return None
    
    # FILTER TO SINGLE TEAM IF OVERRIDE IS PROVIDED
    if team_override:
        team_filter_value = team_override.value if isinstance(team_override, Team) else team_override
        game_logs = [gl for gl in game_logs if gl.get('team_ID', 'n/a') == team_filter_value]

    # DEFINE THE OBJECT
    in_season_trends = InSeasonTrends(cumulative_trends_date_aggregation=date_aggregation.upper())

    # GET IN SEASON TRENDS
    year = actual_card.stats_period.year_list[0]
    first_game_date_str = game_logs[0].get('date', game_logs[0].get('date_game', None))
    last_game_date_str = kwargs.get('in_season_trends_end_date', game_logs[-1].get('date', game_logs[-1].get('date_game', None)))
    player_first_date = convert_to_date(game_log_date_str=first_game_date_str, year=year)
    player_last_date = convert_to_date(game_log_date_str=last_game_date_str, year=year)

    # RANGE
    in_season_trends_range_start_date = kwargs.get('in_season_trends_range_start_date', None)
    if in_season_trends_range_start_date:
        in_season_trends_range_start_date = convert_to_date(game_log_date_str=in_season_trends_range_start_date, year=year)
    
    # DEFINE DATE RANGES
    date_ranges = StatsPeriodDateAggregation(date_aggregation.upper()).date_ranges(year=year, start_date=player_first_date, stop_date=player_last_date, range_start_date=in_season_trends_range_start_date)
    if include_day_over_day:
        # ADD A TREND POINT FOR THE LATEST GAME'S DATE -1
        yesterday = player_last_date - timedelta(days=1)
        if yesterday not in [dr[1] for dr in date_ranges]: # CHECK TO MAKE SURE WE DON'T DUPLICATE A DATE RANGE IF THE LAST DATE RANGE ALREADY ENDS ON THE LATEST GAME DATE
            # APPEND AT SECOND TO LAST POSITION
            date_ranges.insert(-1, (player_first_date, yesterday))

    in_season_trends_data: dict[str, TrendDatapoint] = {}
    for dr in date_ranges:
        start_date, end_date = dr
        end_date_str = end_date.strftime('%Y-%m-%d')
        end_date_minimum = min(datetime(year=int(year), month=3, day=28), datetime.now()).date()
        if end_date < end_date_minimum: continue # SKIP EARLY SEASON
        try:
            weekly_card = ShowdownPlayerCard(
                stats_period=StatsPeriod(type=StatsPeriodType.DATE_RANGE, year=str(year), start_date=start_date, end_date=end_date),
                stats=actual_card.stats,
                chart_version=1,
                **kwargs,
            )
            in_season_trends_data[end_date_str] = weekly_card.trend_line_data()
        except Exception as e:
            continue

    # RETURN NONE IF NO TRENDS FOUND
    trends_data_count = len(in_season_trends_data)
    if trends_data_count == 0:
        return None
    
    # STORE INSIDE OBJECT
    in_season_trends.cumulative_trends = in_season_trends_data

    # ADD COMPARISONS
    if trends_data_count > 1:

        # CARDS USED FOR COMPARISON
        current_card = in_season_trends.cumulative_trends[list(in_season_trends.cumulative_trends.keys())[-1]]
        last_card = in_season_trends.cumulative_trends[list(in_season_trends.cumulative_trends.keys())[-2]]

        # DAY
        if include_day_over_day:
            # GET THE LAST TWO DAYS
            in_season_trends.pts_change['day'] = int(current_card.points - last_card.points)

        # WEEK
        # ONLY INCLUDE IF THE PLAYER HAS PLAYED A GAME ON OR AFTER THE CUTOFF DATE (IF PROVIDED)
        has_recent_game = points_change_cutoff_date is None or player_last_date >= points_change_cutoff_date
        if has_recent_game:
            last_weeks_card = in_season_trends.cumulative_trends[list(in_season_trends.cumulative_trends.keys())[-3]] if include_day_over_day and trends_data_count > 2 else last_card
            in_season_trends.pts_change['week'] = int(current_card.points - last_weeks_card.points)

    # PRINT HISTORICAL POINTS
    if actual_card.print_to_cli and len(in_season_trends.cumulative_trends) > 0:
        print(f"\n{year} TRENDS POINTS")

        if len(in_season_trends.cumulative_trends.items()) > 8:
            # LIMIT TO LAST 8 WEEKS
            in_season_trends.cumulative_trends = {k: in_season_trends.cumulative_trends[k] for k in list(in_season_trends.cumulative_trends.keys())[-8:]}

        table = PrettyTable(field_names=list(in_season_trends.cumulative_trends.keys()))
        table.add_row([f"{c.points}" for c in in_season_trends.cumulative_trends.values()])

        print(table)

        pts_change = in_season_trends.pts_change.get('day', None)
        if pts_change is not None:
            print(f"Day over Day: {'+' if pts_change > 0 else ''}{int(pts_change)}")

    return in_season_trends

def generate_random_player(**kwargs) -> PlayerArchive:
    """ Get Random Player Id and Year. Account for user inputs (if any).
    
    Args:
        **kwargs: Keyword arguments that can include:
            - year: Year of the player (optional)
            - era: Era of the player (optional)
            - edition: Edition of the player (optional)

    Return:
      Player Bref Id and Year
    """

    # CONNECT TO DB
    with PostgresDB(is_archive=True) as postgres_db:

        # IF NO CONNECTION, USE FILE
        if not postgres_db.connection:
            return (None, None)

        # QUERY DATABASE FOR RANDOM PLAYER
        random_player:PlayerArchive = postgres_db.fetch_random_player_stats_from_archive(
            year_input=kwargs.get('year', None),
            era=kwargs.get('era', None),
            edition=kwargs.get('edition', None)
        )

    # RETURN RANDOM PLAYER IF MATCH WAS FOUND
    if random_player:
        return random_player

def generate_cards(player_ids: list[str], years: list[int], keep_as_py_objects:bool=False, sets: list[str] = None, inject_bref_ids: bool = False, points_change_cutoff_date: date = None, two_way_ids: list[str] = None, include_two_way_cards: bool = False, **kwargs) -> list[dict[str, Any]]:
    """Generate multiple cards for a list of player ids and a year. Only works with MLB API datasource.

    Args:
        player_ids: List of player ids to generate cards for
        years: List of years to generate cards for
        keep_as_py_objects: Whether to keep the generated cards as Python objects instead of converting to JSON-serializable dicts
        sets: Optional list of sets to generate cards for. If provided, will generate a card for each set specified for each player and year combination. Ex: ["2000", "EXPANDED"]
        inject_bref_ids: When True, does a single batch lookup against dim_player_id_map to enrich each NormalizedPlayerStats with its bref_id before building the stats row.
        points_change_cutoff_date: If provided, passed through to weekly trend generation so `points_change['week']` is only populated for players who have played a game on or after this date.
        two_way_ids: Player ids to treat as two-way (one card per type) on top of the API's own two-way flag.
        include_two_way_cards: When True, also returns a two-way card (both sides on one card) for each two-way player with both sides built.
        **kwargs: Keyword arguments to pass to card generation function

    Returns:
        List of generated ShowdownPlayerCardApi data
        {
            "card": ShowdownPlayerCard,
            "in_season_trends": InSeasonTrends,
            ...
        }
    """

    # Remove stats kwarg since we will be pulling stats from the MLB API
    if 'stats' in kwargs:
        kwargs.pop('stats')

    if sets:
        # If sets are provided, remove set from kwargs to avoid issues with ShowdownPlayerCard initialization, and we'll loop through sets separately
        kwargs.pop('set', None)

    # Pull stats across player ids
    mlb_api = build_mlb_api(kwargs)
    player_stats = mlb_api.build_players_from_id_list(
        player_ids=player_ids,
        seasons=years
    )
    if len(player_stats.players) == 0:
        print("No players found for the provided player ids and years.")
        return []

    # Optionally batch-lookup bref_ids for all players before the per-player loop
    mlb_id_to_bref: dict[int, str] = {}
    if inject_bref_ids:
        try:
            with PostgresDB(is_archive=True) as _id_db:
                all_mlb_ids = [p.id for p in player_stats.players if p.id]
                mlb_id_to_bref = _id_db.fetch_bref_ids_from_mlb_ids(all_mlb_ids)
        except Exception:
            pass

    # Get statcast sprint speed data for all players if applicable
    statcast_api_client = StatcastAPIClient()
    sprint_speed_data = statcast_api_client.fetch_sprint_speed_leaderboard(years[0])

    # Get Fangraphs defensive stats for all players if applicable.
    # Check for a cached snapshot first (Fangraphs blocks some hosts, e.g. GitHub Actions, with a Cloudflare
    # challenge), and only live-fetch the player ids the snapshot didn't cover.
    fielding_stats_list = []
    missing_fangraphs_ids = [fid for fid in player_stats.fangraphs_ids if fid]
    if len(years) == 1 and missing_fangraphs_ids:
        try:
            with PostgresDB(is_archive=True) as snapshot_db:
                fielding_stats_list = snapshot_db.fetch_fangraphs_fielding_stats(
                    player_ids=missing_fangraphs_ids,
                    season=years[0],
                )
            found_ids = {pos_stats.get('playerid') for pos_stats in fielding_stats_list}
            missing_fangraphs_ids = [fid for fid in missing_fangraphs_ids if fid not in found_ids]
            print(f"Found {len(fielding_stats_list)} cached Fangraphs defensive stat rows, {len(missing_fangraphs_ids)} player(s) still missing")
        except Exception as e:
            print("Error fetching cached Fangraphs defensive stats: ", e)

    if missing_fangraphs_ids:
        try:
            fangraphs_api = FangraphsAPIClient()
            live_fielding_stats_list = fangraphs_api.fetch_leaderboard_stats(
                stat_type="fld",
                season_start=years[0],
                season_end=years[-1],
                position="all",
                fangraphs_player_ids=missing_fangraphs_ids,
            )
            fielding_stats_list += live_fielding_stats_list
        except Exception as e:
            print("Error fetching Fangraphs defensive stats: ", e)
    print("Found Fangraphs defensive stats for players: ", len(fielding_stats_list))

    # MLB API only has award winners, not voting placements (ex: 2nd in MVP). Grab from the cached BREF snapshot.
    award_voting_results = []
    try:
        with PostgresDB(is_archive=True) as award_voting_db:
            award_voting_results = award_voting_db.fetch_bref_award_voting(seasons=years, mlb_ids=[p.id for p in player_stats.players if p.id])
    except Exception as e:
        print("Error fetching cached award voting: ", e)

    # Generate cards for each player
    final_cards: list[dict] = []
    built_cards: list[ShowdownPlayerCard] = [] # EVERY CARD BUILT, KEPT AS OBJECTS FOR PAIRING TWO-WAY SIDES
    # Two-way players (e.g. Ohtani) get one card per type; all others get a single card.
    # (A comprehension, since the per-set loop below shadows the `set` builtin in this function.)
    two_way_player_ids = {
        str(player.id) for player in player_stats.players
        if player.is_two_way or (two_way_ids and player.id in two_way_ids)
    }
    errors: list[tuple[str, str]] = []
    for player_data in player_stats.players:
        is_two_way = str(player_data.id) in two_way_player_ids
        player_type_overrides: list[PlayerType | None] = (
            [PlayerType.HITTER, PlayerType.PITCHER]
            if is_two_way
            else [None]
        )
        skip_player = False
        for set in (sets or [None]):
            if skip_player:
                break
            for player_type_override in player_type_overrides:
                card_kwargs = kwargs.copy()
                if not card_kwargs.get('file_format'):
                    card_kwargs['file_format'] = DEFAULT_RENDER_FILE_FORMAT

                # Remove potentially conflicting attributes from kwargs
                card_kwargs.pop('name', None)
                card_kwargs.pop('player_type_override', None)
                
                if set:
                    card_kwargs['set'] = set
                try:
                    stats_period_type = card_kwargs.get('stats_period_type', 'REGULAR')
                    stats_period = StatsPeriod(
                        type=stats_period_type,
                        player_type_override=player_type_override.value if player_type_override else None,
                        **card_kwargs
                    )
                    normalized_player_stats = PlayerStatsNormalizer.from_mlb_api(
                        player=player_data,
                        stats_period=stats_period,
                    )

                    # Inject sprint speed if available
                    if sprint_speed_data and normalized_player_stats.type == PlayerType.HITTER:
                        player_sprint_speed_data = next((s for s in sprint_speed_data if s.player_id == player_data.id), None)
                        if player_sprint_speed_data:
                            normalized_player_stats.sprint_speed = player_sprint_speed_data.sprint_speed

                    # Inject defensive stats if available
                    position_stats = [PositionStats.from_fangraphs_fielding_stats(FieldingStats(**pos_stats)) for pos_stats in fielding_stats_list if pos_stats.get('xMLBAMID', None) == player_data.id]
                    if position_stats and normalized_player_stats.type == PlayerType.HITTER:
                        normalized_player_stats.inject_defensive_stats_list(position_stats_list=position_stats, source=Datasource.FANGRAPHS)

                    # Inject bref_id from pre-fetched lookup if enabled
                    if inject_bref_ids and not normalized_player_stats.bref_id:
                        normalized_player_stats.add_bref_id(mlb_id_to_bref.get(player_data.id))

                    if stats_period.is_mlb:
                        normalized_player_stats.inject_award_voting(award_voting_results)

                    if normalized_player_stats.is_missing_stats:
                        print(f"Skipping card generation for {player_data.full_name} ({normalized_player_stats.type.value}) in {years[0]} due to missing stats.")
                        skip_player = True
                        break

                    card = ShowdownPlayerCard(
                        name=player_data.full_name,
                        stats_period=stats_period,
                        stats=normalized_player_stats.as_dict(),
                        image=ShowdownImage(**card_kwargs),
                        **card_kwargs
                    )

                    # Remove player type override for the hitter side if this is a two-way player
                    # This will allow proper joining to the player_season_stats table via ID
                    if is_two_way and card.player_type == PlayerType.HITTER:
                        card.player_type_override = None

                    final_data: dict[str, Any] = {
                        "card": card if keep_as_py_objects else card.as_json(),
                    }
                    # Add normalized player stats in case we want to see the original stats
                    # Used for workflows like storing cards to the database where we want to be able to query the original stats separately from the card data
                    if keep_as_py_objects:
                        final_data['normalized_player_stats'] = normalized_player_stats

                    in_season_trends_data = generate_in_season_trends_for_player(
                        actual_card=card,
                        date_aggregation="week",
                        include_day_over_day=True,
                        name=player_data.full_name,
                        points_change_cutoff_date=points_change_cutoff_date,
                        **card_kwargs
                    )
                    if in_season_trends_data:
                        final_data["in_season_trends"] = in_season_trends_data if keep_as_py_objects else in_season_trends_data.as_json()
                        if keep_as_py_objects:
                            card.points_change = in_season_trends_data.pts_change
                        else:
                            # If not keeping as py objects, we still want to inject the points_change into the card data for easy access, so we'll add it to the final_data dict
                            final_data["card"]["points_change"] = in_season_trends_data.pts_change
                            card.points_change = in_season_trends_data.pts_change
                    else:
                        print(f"No in-season trends data for {player_data.full_name} in {years[0]}.")

                    final_cards.append(final_data)
                    built_cards.append(card)
                except Exception as e:
                    import traceback
                    traceback.print_exc()
                    errors.append((player_data.full_name, str(e)))
                    continue


    if include_two_way_cards:
        for two_way_card in ShowdownPlayerCard.two_way_cards_from_sides(cards=built_cards, two_way_player_ids=two_way_player_ids):
            final_cards.append({"card": two_way_card if keep_as_py_objects else two_way_card.as_json()})

    for error in errors:
        print(f"Error generating card for {error[0]}: {error[1]}")
        
    return final_cards