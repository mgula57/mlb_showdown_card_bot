from firebase_admin import db
import typer
from typing import Optional
from datetime import datetime, timedelta, timezone
import unidecode
import time
from prettytable import PrettyTable

from ...core.mlb_stats_api import MLBStatsAPI
from ...core.mlb_stats_api.models.leagues.league import LeagueListEnum, LeagueEnum

# Scripts
from ...scripts.season.rosters import snapshot_rosters as _snapshot_rosters

# Import business logic
from ...core.archive.player_stats_archive import PlayerStatsArchive, PostgresDB
from ...core.database.classes import WbcShowdownCardRecord, FangraphsLeaderboardRecord
from ...core.card.utils.shared_functions import convert_year_string_to_list
from ...core.card.command_out_selections import CommandOutSelections
from ...core.card.showdown_player_card import Edition, SpecialEdition, StatsPeriod, WBCTeam, Position, ShowdownPlayerCard, PlayerType, StatsPeriodType, Hand, StatHighlightsType
from ...core.data.replacement_season_averages import get_replacement_hitting_avgs, get_replacement_pitching_avgs, build_replacement_level_stats_for_card
from ...core.card.stats.normalized_player_stats import NormalizedPlayerStats, PlayerStatsNormalizer
from ...core.card.minor_league_cards import MinorLeagueCardBuilder

app = typer.Typer()

_mlb_api = MLBStatsAPI(use_persistent_cache=True)

@app.command("run")
def database_update(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
    years: str = typer.Option(None, "--years", "-y", help="Which year(s) to archive."),
    showdown_sets: str = typer.Option("CLASSIC,EXPANDED,2000,2001,2002,2003,2004,2005", "--showdown_sets", "-s", help="Showdown Set(s) to use, comma-separated."),
    publish_to_postgres: bool = typer.Option(False, "--publish_to_postgres", "-pg", help="Publish archived data to Postgres"),
    run_player_list: bool = typer.Option(False, "--run_player_list", "-list", help="Scrape player list from baseball reference"),
    run_player_stats: bool = typer.Option(False, "--run_player_stats", "-stats", help="Scrape player stats from baseball reference"),
    run_player_cards: bool = typer.Option(False, "--run_player_cards", "-cards", help="Generate Showdown Player Cards for archived players"),
    run_auto_image_suggestions: bool = typer.Option(False, "--run_auto_image_suggestions", "-auto_im", help="Generate auto image suggestions for archived players"),
    refresh_explore: bool = typer.Option(False, "--refresh_explore", "-exp", help="Refresh Explore materialized views"),
    refresh_trends: bool = typer.Option(False, "--refresh_trends", "-trends", help="Refresh trending cards data"),
    drop_existing: bool = typer.Option(False, "--drop_existing", "-drop", help="Drop existing materialized views before refreshing"),
    is_full_refresh: bool = typer.Option(False, "--is_full_refresh", "-f", help="Is this a full refresh of player cards"),
    exclude_records_with_stats: bool = typer.Option(False, "--exclude_records_with_stats", "-ers", help="Exclude records that already have stats in the database when scraping player stats"),
    daily_mid_season_update: bool = typer.Option(False, "--daily_mid_season_update", "-dmsu", help="Run a daily mid-season update to catch stat changes"),
    modified_start_date: Optional[str] = typer.Option(None, "--modified_start_date", "-mod_s", help="Only include records modified after this date"),
    modified_end_date: Optional[str] = typer.Option(None, "--modified_end_date", "-mod_e", help="Only include records modified before this date"),
    player_id_list: Optional[str] = typer.Option(None, "--player_id_list", "-pil", help="Comma-separated list of player IDs (e.g., 'abreuwi02,bailepa01,crowape01')"),
    limit: Optional[int] = typer.Option(None, "--limit", "-l", help="Limit how many players are processed"),
    ignore_minimums: bool = typer.Option(False, "--ignore_minimums", "-im", help="Ignore minimum PA/IP when archiving stats")
):
    """Archive player stats to Postgres"""

    start_time = time.time()
    is_production = env.lower() == "prod"
    failed = False
    
    try:
        year_list = convert_year_string_to_list(years) if years else []
        
        # Parse player_id_list from comma-separated string
        parsed_player_id_list = None
        if player_id_list:
            parsed_player_id_list = [pid.strip() for pid in player_id_list.split(',') if pid.strip()]

        # Parse showdown sets
        showdown_set_list = [s.strip() for s in showdown_sets.split(',') if s.strip()]

        # RUN DAILY MID-SEASON UPDATE
        if daily_mid_season_update and year_list == [datetime.now().year]:
            # CHANGE MODIFIED END DATE TO 16 HOURS AGO
            modified_end_date:str = (datetime.now(timezone.utc) - timedelta(hours=16)).strftime("%Y-%m-%d %H:%M:%S")
            
        # UPDATE PLAYER LIST
        if run_player_list:
            player_stats_archive = PlayerStatsArchive(years=year_list, is_snapshot=False, player_ids=parsed_player_id_list)
            player_stats_archive.generate_player_list(delay_between_years=0.5, publish_to_postgres=publish_to_postgres)
            print(f"Total players found: {len(player_stats_archive.player_list)}")

        if run_player_stats:
            player_stats_archive = PlayerStatsArchive(years=year_list, is_snapshot=False)
            player_stats_archive.scrape_stats_for_player_list(
                publish_to_postgres=publish_to_postgres, 
                exclude_records_with_stats=exclude_records_with_stats,
                modified_start_date=modified_start_date,
                modified_end_date=modified_end_date,
                limit=limit,
                player_id_list=parsed_player_id_list
            )

        if run_player_cards:
            player_stats_archive = PlayerStatsArchive(years=year_list, is_snapshot=False)
            player_stats_archive.generate_showdown_player_cards(
                publish_to_postgres=publish_to_postgres,
                env=env,
                refresh_explore=refresh_explore,
                sets=showdown_set_list,
                ignore_minimums=ignore_minimums,
                player_id_list=parsed_player_id_list
            )

        if run_auto_image_suggestions:
            db = PostgresDB(is_archive=is_production)
            db.build_auto_image_table(refresh_explore=refresh_explore, drop_existing=drop_existing)

        if not run_player_cards and refresh_explore:
            print("Refreshing Explore materialized views...")
            db = PostgresDB(is_archive=is_production)
            db.refresh_explore_views(drop_existing=drop_existing, is_full_refresh=is_full_refresh)

        if refresh_trends:
            print("Refreshing Trending Cards data...")
            db = PostgresDB(is_archive=is_production)
            db.refresh_all_trends()

    except Exception as e:
        # Full traceback
        import traceback
        traceback.print_exc()
        failed = True

    finally:
        end_time = time.time()
        elapsed_time = end_time - start_time
        
        # Format the elapsed time nicely
        if elapsed_time < 60:
            time_str = f"{elapsed_time:.2f} seconds"
        elif elapsed_time < 3600:
            minutes = int(elapsed_time // 60)
            seconds = elapsed_time % 60
            time_str = f"{minutes}m {seconds:.1f}s"
        else:
            hours = int(elapsed_time // 3600)
            minutes = int((elapsed_time % 3600) // 60)
            seconds = elapsed_time % 60
            time_str = f"{hours}h {minutes}m {seconds:.1f}s"
        
        if failed:
            print(f"\n❌ Database operation failed after {time_str}")
        else:
            print(f"\n✅ Database operation completed in {time_str}")

    # NON-ZERO EXIT SO CI (GITHUB ACTIONS) MARKS THE STEP AS FAILED
    if failed:
        raise typer.Exit(code=1)


@app.command("feature_status")
def database_feature_status(
    feature_name: str = typer.Option(None, "--feature_name", "-f", help="Name of the feature to check status."),
    disable_feature: bool = typer.Option(False, "--disable", "-d", help="Is the feature disabled?"),
    message: str = typer.Option(None, "--message", "-m", help="Optional message for the status update."),
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Check status of database features"""
    print(f"Updating feature '{feature_name}' to disabled={disable_feature} with message='{message}'")
    is_production = env.lower() == "prod"
    db = PostgresDB(is_archive=is_production)
    db.update_feature_status(feature_name=feature_name, is_disabled=disable_feature, message=message)
    print("✅ Feature status updated.")

# -------------------------------
# MARK: - Command/Out Selections
# -------------------------------
@app.command("check_selections")
def check_command_out_selections(
    years: str = typer.Option(None, "--years", "-y", help="Card years to check (ex: 2026 or 2024-2026). Defaults to the years in the selections file."),
    show_ok: bool = typer.Option(False, "--show_ok", "-ok", help="Also list stored cards that are up to date."),
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """List stored cards that need rebuilding because of curated command/out selection changes"""
    selections = CommandOutSelections.load()
    year_list = convert_year_string_to_list(years) if years else sorted(set(int(e.year) for e in selections.entries if e.year.isdigit()))
    player_ids = sorted(set(e.player_id for e in selections.entries))

    is_production = env.lower() == "prod"
    with PostgresDB(is_archive=is_production) as db:
        records = db.fetch_command_out_selection_records(years=year_list, player_ids=player_ids)

    table = PrettyTable(field_names=['Status', 'Card ID', 'Set', 'Chart', 'Selection'])
    needs_rebuild_count = 0
    for record in sorted(records, key=lambda r: (r.year, r.card_id, r.showdown_set.value)):
        status = selections.audit_status(record)
        if status is None or (not status.needs_rebuild and not show_ok):
            continue
        needs_rebuild_count += int(status.needs_rebuild)
        table.add_row([status.value, record.card_id, record.showdown_set.value, record.selected_command_outs or '-', record.selection_key or '-'])

    print(f"Checked {len(records)} stored card(s) for {len(selections.entries)} selection(s) in {year_list}")
    if len(table.rows) > 0:
        print(table)
    print(f"{'✅ All stored cards are up to date.' if needs_rebuild_count == 0 else f'⚠️  {needs_rebuild_count} card(s) need rebuilding.'}")

# -------------------------------
# MARK: - Card Bot
# -------------------------------
@app.command("refresh_card_bot")
def refresh_card_bot(
    years: str = typer.Option(..., "--years", "-y", help="Comma-separated seasons to reprocess in full (e.g. '2020')"),
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Incrementally refresh card_bot, reprocessing every card of the given seasons"""
    with PostgresDB(is_archive=env.lower() == "prod") as db:
        if not db.build_card_bot_view(years=[int(year) for year in years.split(',')]):
            raise typer.Exit(1)

# MARK: - Variable Speed
# -------------------------------
@app.command("backfill_variable_speed")
def backfill_variable_speed(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
    batch_size: int = typer.Option(500, "--batch_size", "-b", help="Cards loaded and updated per batch"),
    limit: Optional[int] = typer.Option(None, "--limit", "-l", help="Limit how many cards are processed"),
    refresh_explore: bool = typer.Option(False, "--refresh_explore", "-exp", help="Run an incremental card_bot refresh afterwards to fill its variable speed columns"),
):
    """Store the variable speed version of archived 2000/2001 hitters that don't have one yet"""
    is_production = env.lower() == "prod"
    with PostgresDB(is_archive=is_production) as db:
        updated_count = db.backfill_variable_speed_variants(batch_size=batch_size, limit=limit)
        print(f"✅ Added variable speed to {updated_count} card(s).")
        if refresh_explore and updated_count > 0:
            db.build_card_bot_view()

@app.command("backfill_two_way")
def backfill_two_way(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
    player_id_list: Optional[str] = typer.Option(None, "--player_id_list", "-pil", help="Comma-separated bref ids (e.g. 'ruthba01,roganbu99')"),
    limit: Optional[int] = typer.Option(None, "--limit", "-l", help="Limit how many seasons are written"),
    delay: float = typer.Option(10.0, "--delay", "-d", help="Seconds to sleep after each Baseball Reference scrape"),
    dry_run: bool = typer.Option(False, "--dry_run", help="Show what each two-way season needs, without scraping or writing"),
    stats_from_env: Optional[str] = typer.Option(None, "--stats_from_env", "-sfe", help="Copy each side's stats from this environment's finished backfill (e.g. 'dev') instead of scraping Baseball Reference"),
    copy_cards: bool = typer.Option(False, "--copy_cards", "-cc", help="With --stats_from_env: also copy that environment's cards for these seasons (and its 2026+ two-way cards) instead of rebuilding them"),
    refresh_explore: bool = typer.Option(False, "--refresh_explore", "-exp", help="With --copy_cards: refresh the Explore views (card_bot) afterwards"),
):
    """Give every season in TwoWaySeasons both archive rows (hitter + pitcher) flagged as two-way.

    Resumable: finished seasons are skipped, so rerun the same command after an interruption.
    Cards aren't rebuilt here: the command to rebuild them is printed at the end, or --copy_cards copies them.
    """
    from contextlib import nullcontext
    from ...core.archive.two_way_backfill import TwoWaySeasonBackfill, TwoWayBackfillAction

    if stats_from_env and stats_from_env.lower() == env.lower():
        raise typer.BadParameter("--stats_from_env must be a different environment than --env")
    if copy_cards and not stats_from_env:
        raise typer.BadParameter("--copy_cards needs --stats_from_env, the environment to copy cards from")
    if refresh_explore and not copy_cards:
        raise typer.BadParameter("--refresh_explore only applies with --copy_cards")

    start_time = time.time()
    parsed_ids = [pid.strip() for pid in player_id_list.split(',') if pid.strip()] if player_id_list else None
    source = PostgresDB(is_archive=stats_from_env.lower() == "prod") if stats_from_env else nullcontext()
    card_copy, cards_copied, card_copy_error = None, 0, None
    with PostgresDB(is_archive=env.lower() == "prod") as db, source as source_db:
        backfill = TwoWaySeasonBackfill(db=db, delay=delay, source_db=source_db)
        result = backfill.run(player_ids=parsed_ids, limit=limit, dry_run=dry_run)
        if copy_cards:
            card_copy = backfill.card_copy_plan(result.rebuild_plans)
            if card_copy.incomplete:
                card_copy_error = f"{stats_from_env} is missing current-version cards for: {', '.join(card_copy.incomplete[:20])}{' ...' if len(card_copy.incomplete) > 20 else ''}"
            elif not dry_run and not result.aborted_reason:
                print(f"\nCopying {len(card_copy.keys)} cards from {stats_from_env}...")
                cards_copied = backfill.copy_cards(card_copy)

    table = PrettyTable()
    table.field_names = ["Action", "Seasons"]
    for action in TwoWayBackfillAction:
        table.add_row([action.value, result.count(action)])
    print(table)

    skipped = [plan for plan in result.plans if plan.action == TwoWayBackfillAction.SKIP]
    if skipped:
        print("Skipped: " + "; ".join(f"{plan.label} ({plan.reason})" for plan in skipped))
    if dry_run:
        for action in (TwoWayBackfillAction.SPLIT, TwoWayBackfillAction.FIX_STATS, TwoWayBackfillAction.FLAG):
            plans = [plan for plan in result.plans if plan.action == action]
            if plans:
                print(f"{action.value}: " + ", ".join(plan.label for plan in plans))
        print(f"Hitter rows holding pitching stats: {sum(plan.rescrape_hitter for plan in result.plans)}")
        print(f"Pitcher rows holding hitting stats: {sum(plan.rescrape_pitcher for plan in result.plans)}")
        if not stats_from_env:
            print(f"Baseball Reference scrapes: {sum(plan.scrape_count for plan in result.plans if plan.action.is_pending)}")
        if card_copy:
            print(f"Cards to copy from {stats_from_env}: {card_copy.season_cards} for two-way seasons + {card_copy.other_two_way_cards} other two-way cards")
        if card_copy and card_copy.skipped:
            print("Not copied: " + "; ".join(card_copy.skipped))
        if card_copy_error:
            print(f"⚠️  No cards would be copied, {card_copy_error}")
        return

    print(f"\npitcher_rows_added={result.pitcher_rows_added} split={result.seasons_split} hitter_rows_fixed={result.hitter_rows_fixed} pitcher_rows_fixed={result.pitcher_rows_fixed} flagged={result.seasons_flagged} failed={result.failed} requests={result.requests} ({round((time.time() - start_time) / 60, 1)} min)")
    if result.failed_ids:
        print(f"Failed ids (rerun to retry): {', '.join(result.failed_ids)}")
    if card_copy and card_copy.skipped:
        print("Cards not copied: " + "; ".join(card_copy.skipped))
    if card_copy_error:
        print(f"⚠️  No cards copied, {card_copy_error}")
    if not copy_cards or card_copy_error or result.aborted_reason:
        rebuild_command = TwoWaySeasonBackfill.card_rebuild_command(result.rebuild_plans, env=env)
        if rebuild_command:
            print(f"\nRebuild these players' cards with:\n  {rebuild_command}")
    if result.aborted_reason:
        print(f"⚠️  Stopped early: {result.aborted_reason}")
        raise typer.Exit(code=1)
    if card_copy_error:
        raise typer.Exit(code=1)
    if copy_cards:
        print(f"✓ Copied {cards_copied} cards from {stats_from_env}")
        if refresh_explore:
            PostgresDB(is_archive=env.lower() == "prod").refresh_explore_views()
        else:
            print(f"Refresh Explore to show them: showdown_bot database run -e {env} -exp")
    print("✅ Done.")

# -------------------------------
# MARK: - Game Logs
# -------------------------------
@app.command("game_log_coverage")
def game_log_coverage(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
    years: Optional[str] = typer.Option(None, "--years", "-y", help="Year(s) to report, e.g. '2006-2019'. Defaults to all years."),
    ignore_minimums: bool = typer.Option(False, "--ignore_minimums", "-im", help="Include players under 35 PA / 15 IP"),
):
    """Report how many archived player seasons have game_logs / postseason_game_logs"""
    from ...core.archive.game_log_backfill import GameLogBackfill

    year_list = convert_year_string_to_list(years) if years else None
    with PostgresDB(is_archive=env.lower() == "prod") as db:
        rows = GameLogBackfill(db=db).coverage(years=year_list, ignore_minimums=ignore_minimums)

    table = PrettyTable()
    table.field_names = ["Year", "Rows", "Game Logs", "Missing", "Postseason Key", "Postseason Non-Empty", "No Stats"]
    for row in rows:
        table.add_row([row['year'], row['total'], row['has_game_logs'], row['total'] - row['has_game_logs'], row['has_postseason'], row['non_empty_postseason'], row['no_stats']])
    print(table)

@app.command("backfill_game_logs")
def backfill_game_logs(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
    years: str = typer.Option(..., "--years", "-y", help="Year(s) to backfill, e.g. '2015'. Run one year at a time."),
    limit: Optional[int] = typer.Option(None, "--limit", "-l", help="Limit how many player seasons are processed"),
    player_id_list: Optional[str] = typer.Option(None, "--player_id_list", "-pil", help="Comma-separated bref ids (e.g. 'abreuwi02,bailepa01')"),
    delay: float = typer.Option(4.0, "--delay", "-d", help="Seconds to sleep after each Baseball Reference request"),
    regular_season_only: bool = typer.Option(False, "--regular_season_only", "-rs", help="Only fill game_logs"),
    postseason_only: bool = typer.Option(False, "--postseason_only", "-ps", help="Only fill postseason_game_logs"),
    force: bool = typer.Option(False, "--force", "-f", help="Refetch even when the key already exists"),
    write_empty: bool = typer.Option(False, "--write_empty", help="Store [] when a player with games has no regular season log rows"),
    ignore_minimums: bool = typer.Option(False, "--ignore_minimums", "-im", help="Include players under 35 PA / 15 IP"),
    dry_run: bool = typer.Option(False, "--dry_run", help="Show how many rows would be fetched, without scraping or writing"),
):
    """Fill game_logs and postseason_game_logs on archived player seasons (Baseball Reference years only).

    Resumable: only rows still missing the keys are picked up, so rerun the same command after an interruption.
    Postseason logs are career-wide on Baseball Reference, so they're fetched once per player per run.
    """
    from ...core.archive.game_log_backfill import GameLogBackfill

    if regular_season_only and postseason_only:
        raise typer.BadParameter("Choose --regular_season_only or --postseason_only, not both.")

    start_time = time.time()
    parsed_ids = [pid.strip() for pid in player_id_list.split(',') if pid.strip()] if player_id_list else None
    with PostgresDB(is_archive=env.lower() == "prod") as db:
        result = GameLogBackfill(db=db, delay=delay).run(
            years=convert_year_string_to_list(years),
            limit=limit,
            player_ids=parsed_ids,
            regular_season=not postseason_only,
            postseason=not regular_season_only,
            force=force,
            write_empty=write_empty,
            ignore_minimums=ignore_minimums,
            dry_run=dry_run,
        )

    print(f"\n{'DRY RUN: ' if dry_run else ''}candidates={result.candidates} updated={result.updated} no_logs={result.no_logs} failed={result.failed} requests={result.requests} ({round((time.time() - start_time) / 60, 1)} min)")
    if result.failed_ids:
        print(f"Failed ids (rerun to retry): {', '.join(result.failed_ids[:25])}{' ...' if len(result.failed_ids) > 25 else ''}")
    if result.aborted_reason:
        print(f"⚠️  Stopped early: {result.aborted_reason}")
        raise typer.Exit(code=1)
    if not dry_run:
        print("✅ Done.")

# -------------------------------
# MARK: - Fangraphs
# -------------------------------
@app.command("snapshot_fangraphs_fielding")
def snapshot_fangraphs_fielding(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
    season: int = typer.Option(..., "--season", "-s", help="Season year to fetch MLB fielding stats for"),
):
    """Fetch the full MLB fielding leaderboard (including DRS) from Fangraphs and store a snapshot in Postgres DB.

    Fangraphs blocks some hosts (e.g. GitHub Actions runners) with a Cloudflare challenge (403). When that
    happens, this command emits a GitHub Actions warning annotation and exits without failing the step —
    the snapshot just doesn't get refreshed that run. Any other error still fails normally.
    """
    from ...core.fangraphs.client import FangraphsAPIClient
    from ...core.fangraphs.exceptions import FanGraphsError
    from ...core.archive.player_stats_archive import PostgresDB

    print(f"Fetching MLB fielding stats from Fangraphs for {season}...")
    fg_api = FangraphsAPIClient()
    try:
        fielding_stats = fg_api.fetch_leaderboard_stats(stat_type="fld", season_start=season, season_end=season, position="all")
    except FanGraphsError as e:
        if "403" in str(e):
            print(
                f"::warning title=Fangraphs snapshot skipped::Fangraphs returned a 403 for this host "
                f"(likely a Cloudflare block) — skipping the fielding stats snapshot for {season}. "
                f"Run 'showdown_bot database snapshot_fangraphs_fielding --season {season} --env prod' "
                f"manually from a host Fangraphs doesn't block to refresh it. Error: {e}"
            )
            return
        raise

    with PostgresDB(is_archive=env.lower() == "prod") as db:
        db.store_fangraphs_fielding_stats(season=season, data=fielding_stats)

# -------------------------------
# MARK: - Baseball Reference
# -------------------------------
@app.command("snapshot_bref_award_voting")
def snapshot_bref_award_voting(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
    seasons: str = typer.Option(..., "--seasons", "-s", help="Season(s) to fetch award voting for. Ex: '2026' or '2020-2025'"),
):
    """Fetch MVP, Cy Young, and Rookie of the Year voting placements from Baseball Reference and store a snapshot in Postgres DB.

    MLB API cards only know award winners, so these placements fill in accolades like "2ND IN AL MVP".
    Seasons without published voting are skipped, and a snapshot is only added when placements change.
    If BREF blocks the request, this emits a GitHub Actions warning annotation instead of failing the step.
    """
    from ...core.card.stats.award_voting import BaseballReferenceAwardVotingScraper

    scraper = BaseballReferenceAwardVotingScraper()
    for i, season in enumerate(convert_year_string_to_list(seasons)):
        # BE POLITE TO BREF WHEN BACKFILLING MULTIPLE SEASONS
        if i > 0:
            time.sleep(6)
        print(f"Fetching award voting from Baseball Reference for {season}...")
        try:
            results = scraper.fetch(season=season)
        except TimeoutError as e:
            print(
                f"::warning title=BREF award voting snapshot skipped::{e}. "
                f"Run 'showdown_bot database snapshot_bref_award_voting --seasons {season} --env prod' manually to refresh it."
            )
            continue

        with PostgresDB(is_archive=env.lower() == "prod") as db:
            db.store_bref_award_voting(season=season, results=results)

@app.command("store_leaderboard_stats_fangraphs")
def store_leaderboard_stats_fangraphs(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
    league: str = typer.Option("NPB", "--league", "-l", help="League to fetch stats for (e.g., MLB, NPB, KBO)"),
    season: int = typer.Option(2025, "--season", "-s", help="Season year to fetch NPB stats for"),
    types: str = typer.Option("bat,pit", "--types", "-t", help="Comma-separated list of stat types to fetch (e.g., 'bat,pit')"),
):
    """Fetch NPB data from Fangraphs and store in Postgres DB"""
    from ...core.fangraphs.client import FangraphsAPIClient
    from ...core.archive.player_stats_archive import PostgresDB
    
    print(f"Fetching {league} stats from Fangraphs...")
    db = PostgresDB(is_archive=env.lower() == "prod")
    fg_api = FangraphsAPIClient()
    for type in types.split(","):
        data = fg_api.fetch_leaderboard_stats(stats_period=StatsPeriod(year=season), stat_type=type, league=league, fangraphs_player_ids=[])  
        db.store_league_fangraphs_leaderboard_stats(league=league, stat_type=type, data=data)

# -------------------------------
# MARK: - WBC
# -------------------------------
@app.command("store_wbc_data")
def store_wbc_data(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
    run_rosters: bool = typer.Option(False, "--run_rosters", "-r", help="Whether to fetch and store WBC roster data"),
    run_cards: bool = typer.Option(False, "--run_cards", "-c", help="Whether to generate showdown cards for WBC players after storing data"),
    seasons: str = typer.Option(None, "--seasons", "-s", help="Which WBC season(s) to include when fetching card data, comma-separated (e.g. '2006,2009,2013'). If not provided, will include all seasons."),
    sets: str = typer.Option("CLASSIC,EXPANDED,2000,2001,2002,2003,2004,2005", "--showdown_sets", "-cs", help="Showdown Set(s) to use when fetching card data, comma-separated."),
    teams: str = typer.Option(None, "--teams", "-t", help="Which WBC teams to include when fetching card data, comma-separated (e.g. 'JPN,USA,DOM'). If not provided, will include all teams. Only applies to card generation, not roster fetching. Rosters will be fetched for all teams in the specified season(s) regardless of this filter.")
):
    """Fetch all WBC players by year and store in database"""
    db = PostgresDB(is_archive=env.lower() == "prod")
    seasons_list = convert_year_string_to_list(seasons) if seasons else None
    showdown_sets_list = [s.strip() for s in sets.split(",")] if sets else None
    
    if run_rosters:
        print("Fetching WBC roster data and storing in database...")
        wbc_players = _mlb_api.fetch_wbc_players_by_year(seasons=seasons_list)
        print(f"Fetched {len(wbc_players)} WBC players across all years.")
        
        # Initialize database connection
        db.store_wbc_roster_history(wbc_players)
        print("WBC roster history stored in database successfully.")

    if run_cards:
        print("Generating showdown cards for WBC players...")
        wbc_rosters = db.fetch_wbc_rosters_and_mlb_card_matches(seasons=seasons_list, showdown_sets=showdown_sets_list)

        # Apply team filter if specified (after fetching roster data to ensure we have all players for the season(s) regardless of team, but before processing cards to limit which players we generate cards for)
        wbc_rosters = [record for record in wbc_rosters if not teams or record.wbc_team.value in teams.split(",")]

        missing_cards = len([record for record in wbc_rosters if record.card_data is None])
        total_records = len(wbc_rosters)
        print(f"Found {total_records} WBC roster records with {missing_cards} missing card matches based on the specified seasons and showdown sets.")

        if total_records == 0:
            print("No WBC roster records found for the specified seasons and showdown sets. Please check your filters and try again.")
            return
        
        # Get MLB API Metadata for all missing players
        # Used to extract handedness
        missing_player_ids = list(set([record.mlb_id for record in wbc_rosters if record.card_data is None]))
        non_mlb_player_metadata = _mlb_api.people.get_players(missing_player_ids) if missing_player_ids else []
        
        # Get stats for other leagues for players missing card matches to try to fill in gaps
        all_fangraph_stats: list[FangraphsLeaderboardRecord] = []
        for league in ["NPB", "KBO"]:
            for stat_type in ["bat", "pit"]:
                stats = db.fetch_league_fangraphs_leaderboard_stats(league=league, stat_type=stat_type, seasons=[season - 1 for season in seasons_list] if seasons_list else None) # Fetch stats for the season before the WBC season(s) to try to fill in gaps for players who may have played in those leagues before or after the WBC
                all_fangraph_stats.extend(stats)
        
        # Replacement stats
        replacement_stat_baselines = {
            'HITTER': get_replacement_hitting_avgs(year=2025), # TODO: Make this dynamic based on the WBC season(s) being processed, but for now just use 2025 as a baseline since it's the most recent season and should be somewhat representative of current player performance levels
            'PITCHER': get_replacement_pitching_avgs(year=2025)
        }

        # Iterate through cards and adjust or fill in card data as needed, then store in database
        roster_progress_rows: list[dict] = [
            {
                "name": record.name,
                "wbc_season": record.wbc_season,
                "showdown_set": record.showdown_set.value,
                "processed": "⬜",
                "stat_source": "PENDING",
            }
            for record in wbc_rosters
        ]

        for record_index, record in enumerate(wbc_rosters):

            year = record.wbc_season - 1

            # Wipe card if games played was < 8 if position player, 3 is pitcher
            cutoff = 3 if record.player_type_for_matching.is_pitcher else 8
            if record.card_data and record.card_data.stats.get('G', 0) < cutoff:
                record.card_data = None

            # Card Exists from MLB Season - Update theming
            if record.card_data:
                # Adjust card settings to add WBC edition and theming
                record.card_data.wbc_team = record.wbc_team
                record.card_data.wbc_year = record.wbc_season
                record.card_data.mlb_id = record.mlb_id
                record.card_data.image.apply_wbc_team_theming(record.wbc_team, record.wbc_season)
                record.stat_source = "MLB"
                roster_progress_rows[record_index]["processed"] = "✅"
                roster_progress_rows[record_index]["stat_source"] = record.stat_source
                continue

            # ----------------------
            # 1. NPB and KBO
            # ----------------------
            player_stats = next((
                stats for stats in all_fangraph_stats 
                if stats.name_safe_for_matching == record.name_safe_for_matching and stats.player_type_for_matching == record.player_type_for_matching \
                    and stats.is_pitcher_stat_type == (record.player_type_for_matching.is_pitcher) and stats.season == year
            ), None)
            if player_stats:
                # Get player's handedness from MLB API metadata
                mlb_metadata = next((metadata for metadata in non_mlb_player_metadata if metadata.id == record.mlb_id), None)
                hand: Optional[Hand] = None
                hand_throw: Optional[Hand] = None
                if mlb_metadata:
                    if mlb_metadata.bat_side:
                        hand = Hand(mlb_metadata.bat_side.description)
                    if mlb_metadata.pitch_hand:
                        hand_throw = Hand(mlb_metadata.pitch_hand.description)

                normalized_player_stats = PlayerStatsNormalizer.from_fangraphs_leaderboard_data(player_stats.stats, mlb_id=record.mlb_id, hand=hand, hand_throw=hand_throw)
                stats = normalized_player_stats.as_dict()
                record.card_data = ShowdownPlayerCard(
                    name=record.name_safe_for_matching.title(), # Use the name from the WBC roster
                    year=str(year),
                    set=record.showdown_set,
                    mlb_id=record.mlb_id,
                    wbc_team=record.wbc_team,
                    wbc_year=record.wbc_season,
                    league=player_stats.league,
                    image={
                        "edition": Edition.WBC if record.wbc_team else Edition.NONE,
                        "special_edition": SpecialEdition.WBC,
                        "stat_highlights_type": StatHighlightsType.ALL
                    },
                    era="DYNAMIC",
                    stats_period=StatsPeriod(year=str(year), type=StatsPeriodType.REGULAR_SEASON),
                    stats=stats,
                    nerf_by_run_value=20 if player_stats.league == "NPB" else 25, # APPLY A NERF
                )
                record.stat_source = player_stats.league
                roster_progress_rows[record_index]["processed"] = "✅"
                roster_progress_rows[record_index]["stat_source"] = record.stat_source
                continue

            # ----------------------
            # 2. Minor Leagues
            # ----------------------
            stats_period = StatsPeriod(year=str(year), type=StatsPeriodType.REGULAR_SEASON)
            mlb_stats_player = _mlb_api.people.get_player(record.mlb_id, stats_period=stats_period, include_stats=True, league_list=LeagueListEnum.MILB_FULL)
            if mlb_stats_player and mlb_stats_player.stats:
                print(f"Found minor league stats for WBC player {record.name} (BREF ID: {record.bref_id}), which may help fill in gaps for card data.")
                record.card_data = MinorLeagueCardBuilder.card_from_player(
                    mlb_stats_player,
                    year=year,
                    set=record.showdown_set,
                    name=record.name_safe_for_matching.title(), # Use the name from the WBC roster
                    wbc_team=record.wbc_team,
                    wbc_year=record.wbc_season,
                    image={
                        "edition": Edition.WBC if record.wbc_team else Edition.NONE,
                        "special_edition": SpecialEdition.WBC,
                        "stat_highlights_type": StatHighlightsType.ALL
                    },
                )
                record.stat_source = "MILB"
                roster_progress_rows[record_index]["processed"] = "✅"
                roster_progress_rows[record_index]["stat_source"] = record.stat_source
                continue

            # ----------------------
            # Last: Fill with replacement card data
            # ----------------------
            
            try: showdown_position = Position(record.position.upper())
            except: showdown_position = None
            replacement_stat_baseline = replacement_stat_baselines.get(record.player_type_for_matching.name, {}).copy()
            replacement_stats = build_replacement_level_stats_for_card(year=year, player_type=record.player_type_for_matching, positions=[showdown_position], original_stats=replacement_stat_baseline)
            replacement_stats['name'] = record.name
            replacement_stats['team'] = 'MLB'
            record.card_data = ShowdownPlayerCard(
                name=record.name_safe_for_matching.title(), # Use the name from the WBC roster, but convert it to title case for better display on the card
                year=str(record.wbc_season - 1),
                set=record.showdown_set,
                mlb_id=record.mlb_id,
                wbc_team=record.wbc_team,
                wbc_year=record.wbc_season,
                image={
                    "edition": Edition.WBC if record.wbc_team else Edition.NONE,
                    "special_edition": SpecialEdition.WBC,
                },
                era="DYNAMIC",
                stats_period=StatsPeriod(year=str(year), type=StatsPeriodType.REPLACEMENT),
                stats=replacement_stats,
            )
            record.card_data.warnings.append(f"This player did not have enough stats in MLB, KBO, NPB, or MILB to generate a full card. A replacement level card has been generated based on their position.")
            record.stat_source = "REPLACEMENT"
            roster_progress_rows[record_index]["processed"] = "✅"
            roster_progress_rows[record_index]["stat_source"] = record.stat_source
            continue

        progress_table = PrettyTable()
        progress_table.field_names = ["Player", "WBC Season", "Set", "Looped", "Stat Source"]
        for row in roster_progress_rows:
            progress_table.add_row([
                row["name"],
                row["wbc_season"],
                row["showdown_set"],
                row["processed"],
                row["stat_source"],
            ])

        print("\nWBC Roster Processing Summary")
        print(progress_table)
                
        # Store updated records in database
        db.build_wbc_card_table(wbc_rosters)
        print("Showdown cards for WBC players stored in database successfully.")

# -------------------------------
# MARK: - HELPERS
# -------------------------------

@app.command("refresh_player_id_table")
def refresh_player_id_table(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in")
):
    """Fetch player ID mapping data and refresh the player_id_master table in Postgres DB"""
    from ...core.ids.fetch_player_id_csv import fetch_player_id_csv
    from ...core.database.postgres_db import PostgresDB
    is_production = env.lower() == "prod"

    print("Fetching player ID mapping data...")
    data = fetch_player_id_csv()
    print(f"Fetched {len(data)} player ID records.")

    print("Updating player_id_master table in Postgres DB...")
    db = PostgresDB(is_archive=is_production)
    db.update_player_id_table(data)
    print("✅ player_id_master table refreshed.")

    print("Backfilling missing mlb_ids from player_id_master...")
    db.backfill_mlb_ids_from_id_map()
    print("✅ mlb_ids backfilled.")


@app.command("snapshot_rosters")
def snapshot_rosters(
    publish_to_database: bool = typer.Option(False, "--publish_to_database", "-db", help="Whether to publish the fetched roster data to the database"),
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
    seasons: str = typer.Option(None, "--seasons", "-s", help="Which season(s) to include when fetching roster data, comma-separated (e.g. '2023,2024')."),
    generate_cards: bool = typer.Option(False, "--generate-cards", "-cards", help="Whether to generate and save cards for the fetched rosters."),
    showdown_sets: str = typer.Option(None, "--showdown-sets", "-sets", help="Comma-separated list of showdown sets to generate cards for."),
    player_ids: str = typer.Option(None, "--player_ids", "-p", help="Comma-separated list of MLB player IDs to limit card generation to, for testing (e.g. '660271,592450'). Roster snapshot still stores all players."),
    all_players: bool = typer.Option(False, "--all-players", "-all", help="Generate cards for every player with stats in the season(s), not just those on a current 40-man roster. Roster snapshot is unchanged."),
    skip_rosters: bool = typer.Option(False, "--skip-rosters", "-skip_rosters", help="Skip fetching and storing the roster snapshot. Requires --all-players when generating cards.")
):
    showdown_sets = [s.strip() for s in showdown_sets.split(",")] if showdown_sets else None
    parsed_player_ids = [int(pid.strip()) for pid in player_ids.split(",") if pid.strip()] if player_ids else None
    _snapshot_rosters(
        seasons=seasons,
        publish_to_database=publish_to_database, 
        env=env, 
        generate_cards=generate_cards, 
        showdown_sets=showdown_sets,
        player_ids=parsed_player_ids,
        all_players=all_players,
        skip_rosters=skip_rosters,
    )

# -------------------------------
# MARK: - HOME PAGE CONTENT
# -------------------------------
@app.command("spotlight")
def publish_spotlight_cards(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
    player_ids: str = typer.Option(..., "--player_ids", "-p", help="Comma-separated list of player IDs to spotlight. Ex: '1980-brettge01,1981-johndoe02'"),
    message: str = typer.Option("Featured by the MLB Showdown Bot team", "--message", "-m", help="Message or reason for spotlighting the cards.")
):
    """Publish spotlight cards to the database"""
    parsed_player_ids = [pid.strip() for pid in player_ids.split(',') if pid.strip()]
    print(f"Publishing spotlight for player IDs: {parsed_player_ids} with message: '{message}'")

    is_production = env.lower() == "prod"
    db = PostgresDB(is_archive=is_production)
    db.publish_new_spotlight(player_ids=parsed_player_ids, message=message)
    print("✅ Spotlight cards published.")

@app.command("refresh_card_of_the_day")
def refresh_card_of_the_day(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Refresh the Card of the Day in the database"""
    from ...core.database.postgres_db import PostgresDB

    print("Refreshing Card of the Day...")
    is_production = env.lower() == "prod"
    db = PostgresDB(is_archive=is_production)
    db.refresh_card_of_the_day()
    print("✅ Card of the Day refreshed.")

@app.command("build_logging_tables")
def build_logging_tables(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in")
):
    """Build logging tables in the archive database"""
    from ...core.database.postgres_db import PostgresDB

    print("Building logging tables in the database...")
    is_production = env.lower() == "prod"
    db = PostgresDB(is_archive=is_production)
    db.build_logging_tables()
    print("✅ Logging tables built.")

@app.command("rollup_admin_metrics")
def rollup_admin_metrics(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
    days: int = typer.Option(3, "--days", "-d", help="Recompute this many days, ending yesterday (UTC). Overlapping runs pick up late rows."),
):
    """Roll up the admin dashboard's daily counts (internal.metrics_daily_*). Run nightly; pass a large --days once to backfill."""
    from datetime import datetime, timedelta, timezone
    from ...core.database.postgres_db import PostgresDB
    from ...core.database.admin_rollup import AdminRollup

    # Finished days only: the dashboard computes today live, and a partial day here would hide its later rows
    to_day = datetime.now(timezone.utc).date() - timedelta(days=1)
    from_day = to_day - timedelta(days=max(days, 1) - 1)
    print(f"Rolling up admin metrics from {from_day} to {to_day} ({env})...")
    with PostgresDB(is_archive=env.lower() == "prod") as db:
        AdminRollup(db).refresh(from_day=from_day, to_day=to_day)
    print("✅ Admin metrics rolled up.")

@app.command("build_yearly_recap")
def build_yearly_recap(
    year: int = typer.Option(..., "--year", "-y", help="Calendar year (UTC) to summarize"),
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Build the yearly recap (internal.recap_user / recap_community) from the custom card logs. Safe to re-run."""
    from ...core.database.postgres_db import PostgresDB
    from ...core.database.recap import YearlyRecap

    print(f"Building the {year} recap ({env})...")
    with PostgresDB(is_archive=env.lower() == "prod") as db:
        community = YearlyRecap(db, year).build()
    print(f"✅ {year} recap built: {community['builders']:,} users, {community['builds']:,} builds through {community['through']}.")

@app.command("build_user_settings_table")
def build_user_settings_table(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in")
):
    """Build the user settings table in the database"""
    from ...core.database.postgres_db import PostgresDB

    print("Building user settings table...")
    is_production = env.lower() == "prod"
    db = PostgresDB(is_archive=is_production)
    db.build_user_settings_table()
    print("✅ User settings table built.")

@app.command("build_user_quick_filters_table")
def build_user_quick_filters_table(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in")
):
    """Build the user quick filters table in the database"""
    from ...core.database.postgres_db import PostgresDB

    print("Building user quick filters table...")
    is_production = env.lower() == "prod"
    db = PostgresDB(is_archive=is_production)
    db.build_user_quick_filters_table()
    print("✅ User quick filters table built.")

@app.command("build_season_stat_range_table")
def build_season_stat_range_table(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
    drop_existing: bool = typer.Option(False, "--drop_existing", "-drop", help="Drop existing table, full reload"),
):
    """Build the season stat range table in the database"""
    from ...core.database.postgres_db import PostgresDB

    print("Building season stat range table...")
    is_production = env.lower() == "prod"
    db = PostgresDB(is_archive=is_production)
    db.build_season_stat_range_table(drop_existing=drop_existing)
    print("✅ Season stat range table built.")

@app.command("build_user_teams_tables")
def build_user_teams_tables(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Build the user teams tables in the database"""
    from ...core.database.postgres_db import PostgresDB

    print("Building user teams tables...")
    db = PostgresDB(is_archive=env.lower() == "prod")
    db.build_user_teams_table()
    db.build_asg_roster_table()
    db.build_team_collection_table()
    db.close_connection()
    typer.echo("Done. internal.user_teams, internal.asg_roster and internal.team_collection tables are ready.")

@app.command("build_sim_job_table")
def build_sim_job_table(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Build the season simulation job + season history tables"""
    from ...core.database.postgres_db import PostgresDB

    print("Building sim tables...")
    db = PostgresDB(is_archive=env.lower() == "prod")
    db.build_sim_job_table()
    db.close_connection()
    typer.echo("Done. internal.sim_job and internal.sim_season tables are ready.")

@app.command("build_sim_lobby_tables")
def build_sim_lobby_tables(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Build the multiplayer sim lobby tables. Run after build_sim_job_table and
    build_user_teams_tables - it references both internal.sim_job and internal.user_teams."""
    from ...core.database.postgres_db import PostgresDB

    print("Building sim lobby tables...")
    db = PostgresDB(is_archive=env.lower() == "prod")
    db.build_sim_lobby_tables()
    db.close_connection()
    typer.echo("Done. internal.sim_lobby and internal.sim_lobby_member tables are ready.")

@app.command("build_challenge_tables")
def build_challenge_tables(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Build the challenge_template/challenge_instance tables. Run after build_user_teams_tables
    and build_sim_job_table - it ALTERs both of those tables."""
    from ...core.database.postgres_db import PostgresDB

    print("Building challenge tables...")
    db = PostgresDB(is_archive=env.lower() == "prod")
    db.build_challenge_tables()
    db.close_connection()
    typer.echo("Done. internal.challenge_template and internal.challenge_instance tables are ready.")

@app.command("build_sim_game_table")
def build_sim_game_table(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Build the simulated-MLB-game history table"""
    from ...core.database.postgres_db import PostgresDB

    print("Building sim game table...")
    db = PostgresDB(is_archive=env.lower() == "prod")
    db.build_sim_game_table()
    db.close_connection()
    typer.echo("Done. internal.sim_game table is ready.")

@app.command("build_app_schema")
def build_app_schema(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Create/upgrade every app table and index in dependency order (idempotent, schema only)"""
    from ...core.database.postgres_db import PostgresDB

    db = PostgresDB(is_archive=env.lower() == "prod")
    db.build_app_schema()
    db.close_connection()

@app.command("build_releases_tables")
def build_releases_tables(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Build the releases tables in the database"""
    from ...core.database.postgres_db import PostgresDB

    print("Building releases tables...")
    db = PostgresDB(is_archive=env.lower() == "prod")
    db.build_releases_table()
    db.close_connection()
    typer.echo("Done. internal.releases table is ready.")

@app.command("build_comments_table")
def build_comments_table(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Build the comments and league chat tables, and the releases' allow_comments column (needs the release, team and league tables)"""
    from ...core.database.postgres_db import PostgresDB

    print("Building comments table...")
    db = PostgresDB(is_archive=env.lower() == "prod")
    db.build_comments_table()
    db.close_connection()
    typer.echo("Done. internal.comments table is ready.")

@app.command("build_notifications_table")
def build_notifications_table(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Build the in-app notifications table (needs the comments table)"""
    from ...core.database.postgres_db import PostgresDB

    print("Building notifications table...")
    db = PostgresDB(is_archive=env.lower() == "prod")
    db.build_notifications_table()
    db.close_connection()
    typer.echo("Done. internal.notifications table is ready.")

@app.command("build_game_rulesets_table")
def build_game_rulesets_table(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Build the saved game rulesets table (the rules a user's live games start from)"""
    from ...core.database.postgres_db import PostgresDB

    print("Building game rulesets table...")
    db = PostgresDB(is_archive=env.lower() == "prod")
    db.build_game_rulesets_table()
    db.close_connection()
    typer.echo("Done. internal.game_rulesets table is ready.")

@app.command("build_feature_flags_table")
def build_feature_flags_table(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Build the feature flags table (who can use each feature that's still being built)"""
    from ...core.database.postgres_db import PostgresDB

    print("Building feature flags table...")
    db = PostgresDB(is_archive=env.lower() == "prod")
    db.build_feature_flags_table()
    db.close_connection()
    typer.echo("Done. internal.feature_flags table is ready.")

@app.command("build_season_status_table")
def build_season_status_table(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Build the season status table in the database"""
    from ...core.database.postgres_db import PostgresDB

    print("Building season status table...")
    db = PostgresDB(is_archive=env.lower() == "prod")
    db.build_dim_season_status_table()
    db.close_connection()
    typer.echo("Done. internal.dim_season_status table is ready.")

@app.command("set_season_status")
def set_season_status(
    year: int = typer.Argument(..., help="Year to update, e.g. 2026"),
    status: str = typer.Argument(..., help="New status: 'live' or 'final'"),
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Mark a season as 'live' or 'final' in internal.dim_season_status"""
    from ...core.database.postgres_db import PostgresDB

    db = PostgresDB(is_archive=env.lower() == "prod")
    if db.set_season_status(year=year, status=status):
        typer.echo(f"✅ Season {year} marked as '{status}'.")
    else:
        typer.echo(f"❌ Failed to update season {year}.")
    db.close_connection()

# Make database the default command
@app.callback(invoke_without_command=True)
def database_main(ctx: typer.Context):
    """Archive operations"""
    if ctx.invoked_subcommand is None:
        ctx.invoke(database_update)