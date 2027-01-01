import json
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import NamedTuple, Optional

import typer
from prettytable import PrettyTable

from ...core.database.postgres_db import PostgresDB, Set
from ...core.card.team_builder import (
    Team, TeamSource, RosterToTeamConverter, EraRosterDrafter, RosterEraRegistry,
    LEAGUE_WIDE_TEAM_ID, LEAGUE_WIDE_ABBR, LEAGUE_WIDE_NAME,
    HistoricalRosterAuditor, HistoricalRosterAuditThresholds,
)
from ...core.card.team_builder.team_copier import TeamCopier
from ...core.card.team_builder.autofill import BUCKET_QUERY_FILTERS, autofill_team, fetch_stratified_candidates
from ...core.mlb_stats_api import MLBStatsAPI
from ...core.mlb_stats_api.models.teams.team import TeamWithColors

app = typer.Typer()


@app.command("build-asg-roster")
def build_asg_roster(
    season: int = typer.Option(..., "--season", "-y", help="Season (year) of the All-Star Game to import"),
    sport_id: int = typer.Option(1, "--sport-id", help="MLB Stats API sport id (1 = MLB)"),
    dry_run: bool = typer.Option(False, "--dry-run", "-d", help="Print the roster without writing to DB"),
):
    """Populate internal.asg_roster for a season from the MLB Stats API (gameType=A).

    Fetches the season's All-Star Game participants (with starting positions, batting order, and
    starting pitcher) and writes them to the ASG roster lookup table used by the team builder.
    """
    api = MLBStatsAPI()
    typer.echo(f"Fetching {season} All-Star Game rosters from the MLB Stats API…")
    rows = api.games.get_all_star_rosters(season=season, sport_id=sport_id)
    if not rows:
        typer.echo(f"No All-Star Game found for season {season}.", err=True)
        raise typer.Exit(1)

    by_league: dict[str, int] = {}
    for r in rows:
        by_league[r['league']] = by_league.get(r['league'], 0) + 1
    typer.echo(f"Found {len(rows)} participants: " + ", ".join(f"{lg}={n}" for lg, n in sorted(by_league.items())))

    if dry_run:
        for r in sorted(rows, key=lambda x: (x['league'], not x['is_starter'], x.get('batting_order') or 99)):
            flags = []
            if r['is_starter']:
                flags.append(f"BO{r['batting_order']}")
            if r['is_starting_pitcher']:
                flags.append("SP")
            typer.echo(f"  [{r['league']}] {r['player_name']:<24} {r.get('position') or '?':<3} {' '.join(flags)}")
        typer.echo("Dry run — no changes written.")
        return

    db = PostgresDB()
    db.build_asg_roster_table()
    count = db.upsert_asg_roster_rows(season=season, sport_id=sport_id, rows=rows)
    db.close_connection()
    typer.echo(f"Done. Wrote {count} ASG roster row(s) for {season}.")


def _resolve_team_ids(api: MLBStatsAPI, teams: Optional[str], sport_id: int) -> Optional[set[int]]:
    """Parse a comma-separated --teams option into MLB team ids (None = every team).

    Numeric tokens are taken as team ids; abbreviations are resolved against the *current*
    season's teams, since the id is stable across a franchise's whole history.
    """
    if not teams:
        return None
    requested_team_ids: set[int] = set()
    unresolved: list[str] = []
    abbr_to_id: dict[str, int] = {}
    for token in (t.strip() for t in teams.split(",") if t.strip()):
        if token.isdigit():
            requested_team_ids.add(int(token))
            continue
        if not abbr_to_id:
            # Lazily resolve current-season teams once, only if an abbreviation was given.
            for current_team in api.teams.get_teams(season=None, sport_id=sport_id):
                if current_team.abbreviation:
                    abbr_to_id[current_team.abbreviation.upper()] = current_team.id
        team_id = abbr_to_id.get(token.upper())
        if team_id is None:
            unresolved.append(token)
        else:
            requested_team_ids.add(team_id)
    if unresolved:
        typer.echo(f"Could not resolve team(s): {', '.join(unresolved)}. Use a current abbreviation (e.g. NYY) or numeric MLB team id.", err=True)
        raise typer.Exit(1)
    return requested_team_ids


@app.command("build-historical")
def build_historical_teams(
    season: Optional[int] = typer.Option(None, "--season", "-y", help="Single season to process (overrides the range)"),
    start_season: int = typer.Option(1901, "--start-season", help="First season of the range to process"),
    end_season: int = typer.Option(datetime.now().year, "--end-season", help="Last season of the range to process"),
    teams: Optional[str] = typer.Option(None, "--teams", "-t", help="Comma-separated list of teams to restrict processing to: a current abbreviation (e.g. NYY,ATL) or a numeric MLB team id. Omit to process every team."),
    sport_id: int = typer.Option(1, "--sport-id", help="MLB Stats API sport id (1 = MLB)"),
    showdown_set: str = typer.Option("EXPANDED", "--set", "-s", help="Reference set whose cards drive the playing-time sort"),
    dry_run: bool = typer.Option(False, "--dry-run", "-d", help="Print each composed roster without writing to DB"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Print build diagnostics (dropped/left-off cards) for every team, not just flagged ones"),
    env: str = typer.Option("dev", "--env", "-e", help="Database environment: dev | prod"),
):
    """Pre-process historical team rosters into internal.dim_historical_team / dim_historical_roster.

    For each team in each season, composes the roster once via RosterToTeamConverter and stores
    the resulting slots keyed by mlb_id. Slots are set-agnostic — the underlying playing time is
    the same across sets — so --set only picks which set's cards are read to do the sorting.
    Storing the result turns the request-time path into a lookup instead of a recomposition.

    --teams filters by the MLB API's numeric team id (stable across a franchise's whole history,
    unlike its abbreviation - e.g. id 144 covers both the 1955 Milwaukee Braves and the current
    Atlanta Braves). A plain abbreviation is resolved against the *current* season's teams first,
    so `--teams ATL` still pulls every Braves season back to 1901.

    Each composed roster is checked with the same rules as `teams audit-historical` (for the
    --set it was built from); flagged or skipped teams print the reasons cards were dropped, and
    a summary of every flagged team is printed at the end.
    """
    try:
        showdown_set_enum = Set(showdown_set)
    except ValueError:
        typer.echo(f"Invalid set '{showdown_set}'. Valid options: {[s.value for s in Set]}", err=True)
        raise typer.Exit(1)

    seasons = [season] if season is not None else list(range(start_season, end_season + 1))
    seasons.sort(reverse=True)

    api = MLBStatsAPI()
    requested_team_ids = _resolve_team_ids(api, teams, sport_id)

    db = PostgresDB(is_archive=(env.lower() == "prod"))
    if not dry_run:
        db.build_historical_team_tables()

    auditor = HistoricalRosterAuditor()
    flagged: list[tuple[int, str, list[str]]] = []

    def _report(season_year: int, team_abbr: str, issues: list[str], reasons: list[str]) -> None:
        if issues:
            flagged.append((season_year, team_abbr, issues))
            typer.secho(f"  ⚠ [{season_year}] {team_abbr}: {'; '.join(issues)}", fg=typer.colors.YELLOW, err=True)
        elif verbose and reasons:
            typer.echo(f"  [{season_year}] {team_abbr}: ok")
        if issues or verbose:
            for reason in reasons:
                typer.echo(f"      - {reason}", err=bool(issues))

    total_teams = 0
    total_slots = 0
    for season_year in seasons:
        try:
            api_teams = api.teams.get_teams(season=season_year, sport_id=sport_id)
        except Exception as exc:
            typer.echo(f"  {season_year}: skipped — could not fetch teams ({exc})", err=True)
            continue

        if requested_team_ids is not None:
            api_teams = [t for t in api_teams if t.id in requested_team_ids]
            if not api_teams:
                continue

        season_teams = 0
        season_slots = 0
        for api_team in api_teams:
            team_with_colors = TeamWithColors(**api_team.model_dump())
            team_with_colors.load_colors_from_showdown_team()
            team_abbr = api_team.abbreviation or str(api_team.id)

            cards = db.fetch_team_season_card_pool(
                season=season_year,
                showdown_set=showdown_set_enum.value,
                team_id=api_team.id,
                team_abbr=team_abbr,
                sport_id=sport_id,
            )
            # Active-roster players with no card never reach the pool, so they're reported separately.
            no_card_reasons = []
            uncarded = db.fetch_active_roster_players_without_cards(
                season=season_year, showdown_set=showdown_set_enum.value, team_id=api_team.id,
            )
            if uncarded:
                no_card_reasons.append(
                    f"{len(uncarded)} active-roster player(s) have no {showdown_set_enum.value} card: {', '.join(uncarded)}"
                )
            if not cards:
                _report(season_year, team_abbr, [f"skipped — no {showdown_set_enum.value} cards in the team's card pool"], no_card_reasons)
                continue

            converter = RosterToTeamConverter(
                cards=cards,
                team_id=f"mlb-{sport_id}-{api_team.id}-{season_year}-{showdown_set_enum.value}",
                name=api_team.name or team_abbr,
                abbreviation=team_abbr,
                season=season_year,
            )
            composed = converter.build()

            # Slots are stored by (mlb_id, player_type) so any set's cards can be resolved against
            # them later — player_type keeps a two-way player's pitching and hitting slots distinct.
            mlb_id_by_card_id = {c.card_id: c.mlb_id for c in cards if c.card_id and c.mlb_id is not None}
            name_by_card_id = {c.card_id: c.name for c in cards if c.card_id}
            player_type_by_card_id = {c.card_id: c.player_type for c in cards if c.card_id}
            batting_order_by_card_id = {
                slot.card_id: slot.batting_order
                for lineup in composed.lineups for slot in lineup.slots
            }
            rows = [
                {
                    'mlb_id': mlb_id_by_card_id[slot.card_id],
                    'player_type': player_type_by_card_id.get(slot.card_id) or 'HITTER',
                    'player_name': name_by_card_id.get(slot.card_id),
                    'roster_position': slot.roster_position,
                    'batting_order': batting_order_by_card_id.get(slot.card_id),
                    'slot_order': i,
                }
                for i, slot in enumerate(composed.roster)
                if slot.card_id in mlb_id_by_card_id
            ]

            reasons = no_card_reasons + converter.diagnose(composed).reasons()
            no_mlb_id = [
                f"{name_by_card_id.get(slot.card_id)} ({slot.roster_position})"
                for slot in composed.roster if slot.card_id not in mlb_id_by_card_id
            ]
            if no_mlb_id:
                reasons.append(f"{len(no_mlb_id)} rostered card(s) dropped for missing mlb_id: {', '.join(no_mlb_id)}")

            # Slots are keyed by mlb_id, so a card without one can't be stored. Surface it rather
            # than silently writing a short roster.
            dropped = [name_by_card_id.get(slot.card_id) or slot.card_id for slot in composed.roster if slot.card_id not in mlb_id_by_card_id]
            if dropped:
                typer.echo(f"  [{season_year}] {team_abbr}: dropped {len(dropped)}/{len(composed.roster)} slot(s) with no mlb_id: {', '.join(dropped)}", err=True)
            if not rows:
                _report(season_year, team_abbr, ["skipped — no composed slots have an mlb_id"], reasons)
                continue
            audit = auditor.audit_slots(
                season=season_year, team_id=api_team.id, abbreviation=team_abbr, name=api_team.name or '', slots=rows,
            )

            if dry_run:
                typer.echo(f"\n  [{season_year}] {api_team.name} ({team_abbr}) — {len(rows)} slots")
                for row in rows:
                    order = f" #{row['batting_order']}" if row['batting_order'] else ""
                    typer.echo(f"    {row['roster_position']:<4}{order:<4} {row['player_name']}")
            else:
                db.upsert_historical_team({
                    'season': season_year,
                    'sport_id': sport_id,
                    'team_id': api_team.id,
                    'abbreviation': team_abbr,
                    'name': api_team.name,
                    'bref_team_id': api_team.bref_team(year=season_year),
                    'league_id': api_team.league.id if api_team.league else None,
                    'league_name': api_team.league.name if api_team.league else None,
                    'division_name': api_team.division.name if api_team.division else None,
                    'primary_color': team_with_colors.primary_color,
                    'secondary_color': team_with_colors.secondary_color,
                    'roster_count': len(rows),
                })
                db.upsert_historical_roster_rows(season=season_year, sport_id=sport_id, team_id=api_team.id, rows=rows)
            _report(season_year, team_abbr, audit.issues, reasons)

            season_teams += 1
            season_slots += len(rows)

        typer.echo(f"{season_year}: {season_teams} team(s), {season_slots} slot(s)")
        total_teams += season_teams
        total_slots += season_slots

    db.close_connection()
    suffix = " (dry run — nothing written)" if dry_run else ""
    typer.echo(f"\nDone. {total_teams} team(s), {total_slots} roster slot(s) across {len(seasons)} season(s).{suffix}")
    if flagged:
        table = PrettyTable(["season", "team", "issues"])
        table.align = "l"
        for season_year, team_abbr, issues in flagged:
            table.add_row([season_year, team_abbr, "; ".join(issues)])
        typer.secho(f"\n{len(flagged)} team(s) flagged (see reasons above):", fg=typer.colors.YELLOW, err=True)
        typer.echo(table, err=True)


@app.command("audit-historical")
def audit_historical_teams(
    season: Optional[int] = typer.Option(None, "--season", "-y", help="Single season to audit (overrides the range)"),
    start_season: int = typer.Option(1901, "--start-season", help="First season of the range to audit"),
    end_season: int = typer.Option(datetime.now().year, "--end-season", help="Last season of the range to audit"),
    teams: Optional[str] = typer.Option(None, "--teams", "-t", help="Comma-separated current abbreviations or numeric MLB team ids. Omit to audit every team."),
    sport_id: int = typer.Option(1, "--sport-id", help="MLB Stats API sport id (1 = MLB)"),
    showdown_sets: str = typer.Option("EXPANDED", "--set", "-s", help="Comma-separated sets to resolve cards against, or ALL"),
    min_roster: Optional[int] = typer.Option(None, "--min-roster", help="Minimum roster size (default: the season's real limit — 21/25/26)"),
    max_roster: Optional[int] = typer.Option(None, "--max-roster", help="Maximum roster size (default: the season's real limit — 21/25/26)"),
    min_starters: int = typer.Option(HistoricalRosterAuditThresholds.min_starters, "--min-starters", help="Minimum SP slots"),
    min_bullpen: int = typer.Option(HistoricalRosterAuditThresholds.min_bullpen, "--min-bullpen", help="Minimum RP/CL slots"),
    min_bench: int = typer.Option(HistoricalRosterAuditThresholds.min_bench, "--min-bench", help="Minimum BE slots"),
    show_ok: bool = typer.Option(False, "--show-ok", help="Also list teams that pass every check"),
    compare_api: bool = typer.Option(True, "--compare-api/--no-compare-api", help="Check each season's stored teams against the MLB API's team list"),
    env: str = typer.Option("dev", "--env", "-e", help="Database environment: dev | prod"),
):
    """Audit pre-processed historical rosters for teams that won't render as a full team.

    Flags teams whose roster (counting only slots that resolve to a card in the given set, i.e.
    what the Historical tab shows) is outside the expected size, is missing a field position,
    or is short on starters / bullpen / bench. Also flags stored slots with no card in the set,
    a stale roster_count column, seasons in the range with no teams at all, and (with
    --compare-api) teams the MLB API lists for a season that were never stored.
    Exits 1 if anything is flagged.
    """
    if showdown_sets.strip().upper() == "ALL":
        sets = list(Set)
    else:
        try:
            sets = [Set(s.strip()) for s in showdown_sets.split(",") if s.strip()]
        except ValueError as exc:
            typer.echo(f"{exc}. Valid options: {[s.value for s in Set]} or ALL", err=True)
            raise typer.Exit(1)

    if season is not None:
        start_season = end_season = season
    api = MLBStatsAPI()
    team_ids = _resolve_team_ids(api, teams, sport_id)
    auditor = HistoricalRosterAuditor(HistoricalRosterAuditThresholds(
        min_roster=min_roster, max_roster=max_roster,
        min_starters=min_starters, min_bullpen=min_bullpen, min_bench=min_bench,
    ))

    db = PostgresDB(is_archive=(env.lower() == "prod"))
    any_flagged = False

    rows_by_set = {
        showdown_set: db.fetch_historical_roster_audit_rows(
            showdown_set=showdown_set.value, start_season=start_season, end_season=end_season,
            sport_id=sport_id, team_ids=sorted(team_ids) if team_ids else None,
        )
        for showdown_set in sets
    }
    db.close_connection()

    # Stored team coverage is set-agnostic, so it's checked once rather than per set.
    if compare_api:
        expected_by_season: dict[int, dict[int, str]] = {}
        for season_year in range(start_season, end_season + 1):
            try:
                api_teams = api.teams.get_teams(season=season_year, sport_id=sport_id)
            except Exception as exc:
                typer.echo(f"  {season_year}: could not fetch teams from the MLB API ({exc})", err=True)
                continue
            expected_by_season[season_year] = {
                t.id: t.abbreviation or str(t.id) for t in api_teams if team_ids is None or t.id in team_ids
            }
        missing_teams = auditor.missing_teams(rows_by_set[sets[0]], expected_by_season)
        if missing_teams:
            any_flagged = True
            typer.echo(f"\nSeasons missing teams the MLB API lists ({len(missing_teams)}):")
            for season_year, missing in missing_teams.items():
                typer.echo(f"  {season_year}: {', '.join(missing)}")

    for showdown_set, rows in rows_by_set.items():
        results = auditor.audit(rows)
        flagged = [r for r in results if not r.is_ok]
        any_flagged = any_flagged or bool(flagged)

        typer.echo(f"\n=== {showdown_set.value}: {len(flagged)} of {len(results)} team(s) flagged ===")
        listed = results if show_ok else flagged
        if listed:
            table = PrettyTable(["season", "team", "id", "stored", "roster", "SP", "RP", "BE", "issues"])
            table.align = "l"
            for r in listed:
                table.add_row([
                    r.season, r.abbreviation, r.team_id, r.stored_total, r.resolved_total,
                    r.resolved_starters, r.resolved_bullpen, r.resolved_bench,
                    "; ".join(r.issues) or "ok",
                ])
            typer.echo(table)

        # Per-season rollup makes "some years are broken" patterns obvious at a glance.
        by_season: dict[int, list] = {}
        for r in results:
            by_season.setdefault(r.season, []).append(r)
        flagged_seasons = {s: rs for s, rs in by_season.items() if any(not r.is_ok for r in rs)}
        if flagged_seasons:
            summary = PrettyTable(["season", "teams", "flagged", "min roster", "max roster"])
            summary.align = "l"
            for s in sorted(flagged_seasons, reverse=True):
                rs = flagged_seasons[s]
                sizes = [r.resolved_total for r in rs]
                summary.add_row([s, len(rs), sum(not r.is_ok for r in rs), min(sizes), max(sizes)])
            typer.echo("\nSeasons with flagged teams:")
            typer.echo(summary)

        if team_ids is None:
            missing = auditor.missing_seasons(rows, start_season, end_season)
            if missing:
                any_flagged = True
                typer.echo(f"\nSeasons with no pre-processed teams ({len(missing)}): {', '.join(map(str, missing))}")

    if any_flagged:
        raise typer.Exit(1)
    typer.echo("\nAll audited historical rosters pass.")


class _EraTeamSpec(NamedTuple):
    """One roster to build for a given era/set: either a real current MLB team, or the
    LEAGUE_WIDE_TEAM_ID sentinel (`team_abbr=None` skips fetch_era_candidate_pool's team
    crosswalk entirely, pooling every team's cards for the era instead of one franchise's)."""
    id: int
    name: str
    abbreviation: str
    team_abbr: Optional[str]  # None => league-wide, no team filter
    bref_team_id: Optional[str]
    league_id: Optional[int]
    league_name: Optional[str]
    division_name: Optional[str]
    primary_color: Optional[str]
    secondary_color: Optional[str]


@app.command("build-era-rosters")
def build_era_rosters(
    sport_id: int = typer.Option(1, "--sport-id", help="MLB Stats API sport id (1 = MLB)"),
    showdown_sets: Optional[str] = typer.Option(None, "--set", "-s", help="Comma-separated Showdown set(s) to build. Omit to build every set."),
    eras: str = typer.Option(RosterEraRegistry.ALL_TIME_KEY, "--era", help="Comma-separated era(s) to build (e.g. 'ALL_TIME,1990s,2000s'), or 'all' for every known era."),
    team_id: Optional[int] = typer.Option(None, "--team-id", help=f"Single current MLB team id to (re)build, or {LEAGUE_WIDE_TEAM_ID} for the cross-team 'All-MLB' roster; omit to process every current team"),
    dry_run: bool = typer.Option(False, "--dry-run", "-d", help="Print each composed roster without writing to DB"),
    env: str = typer.Option("dev", "--env", "-e", help="Database environment: dev | prod"),
):
    """Pre-process Era Rosters (all-time and/or all-decade) into internal.dim_era_team / dim_era_roster.

    For each requested era, team, and requested Showdown set, pools every qualified card_bot
    season (EraRosterDrafter's own real batting-title/ERA-title standard, computed live rather
    than stored) that the team's players recorded within the era's year range -- resolved via
    Team.map_from_mlb_api_team(...).for_year(...) the same way the historical-team card pool's
    own fallback path does -- and drafts a full roster with EraRosterDrafter, ranked purely by
    points. `--era ALL_TIME` (the default) covers a franchise's full history; `--era 1990s`
    (etc.) restricts to that decade -- see RosterEraRegistry for the fixed list of supported
    eras. `--team-id 0` builds a single cross-team "All-MLB" roster instead of one per current
    franchise -- the best qualifying players at any team during the era.
    """
    sets_to_build = [s.strip() for s in showdown_sets.split(",") if s.strip()] if showdown_sets else [s.value for s in Set]
    for sv in sets_to_build:
        try:
            Set(sv)
        except ValueError:
            typer.echo(f"Invalid set '{sv}'. Valid options: {[s.value for s in Set]}", err=True)
            raise typer.Exit(1)

    if eras.strip().lower() == "all":
        eras_to_build = RosterEraRegistry.all()
    else:
        era_keys = [e.strip() for e in eras.split(",") if e.strip()]
        eras_to_build = [RosterEraRegistry.from_key(k) for k in era_keys]
        for k, resolved in zip(era_keys, eras_to_build):
            if resolved is None:
                valid = [e.key for e in RosterEraRegistry.all()]
                typer.echo(f"Invalid era '{k}'. Valid options: {valid}", err=True)
                raise typer.Exit(1)

    db = PostgresDB(is_archive=(env.lower() == "prod"))
    if not dry_run:
        db.build_era_team_tables()

    api = MLBStatsAPI()
    current_year = datetime.now().year
    if team_id == LEAGUE_WIDE_TEAM_ID:
        team_specs = [_EraTeamSpec(
            id=LEAGUE_WIDE_TEAM_ID, name=LEAGUE_WIDE_NAME, abbreviation=LEAGUE_WIDE_ABBR, team_abbr=None,
            bref_team_id=None, league_id=None, league_name=None, division_name=None,
            primary_color=None, secondary_color=None,
        )]
    else:
        api_teams = api.teams.get_teams(season=current_year, sport_id=sport_id)
        if team_id is not None:
            api_teams = [t for t in api_teams if t.id == team_id]
        team_specs = []
        for api_team in api_teams:
            team_with_colors = TeamWithColors(**api_team.model_dump())
            team_with_colors.load_colors_from_showdown_team()
            abbr = api_team.abbreviation or str(api_team.id)
            team_specs.append(_EraTeamSpec(
                # `team_abbr` stays the *current* franchise abbreviation -- it's the crosswalk key
                # fetch_era_candidate_pool resolves per-player-year against (base.for_year(year)),
                # so it must never be swapped for a historical display abbreviation.
                id=api_team.id, name=api_team.name or abbr, abbreviation=abbr, team_abbr=abbr,
                bref_team_id=api_team.bref_team(year=current_year),
                league_id=api_team.league.id if api_team.league else None,
                league_name=api_team.league.name if api_team.league else None,
                division_name=api_team.division.name if api_team.division else None,
                primary_color=team_with_colors.primary_color,
                secondary_color=team_with_colors.secondary_color,
            ))

    _DisplayIdentity = tuple[str, str, Optional[str], Optional[str], Optional[str]]

    def _era_display_identity(rep_year: int) -> dict[int, _DisplayIdentity]:
        """(name, abbreviation, bref_team_id, primary_color, secondary_color) per numeric team id,
        as the franchise actually was in `rep_year` -- e.g. the 1920s New York Giants rather than
        today's San Francisco Giants. The MLB Stats API itself returns a team's era-correct name
        and abbreviation for a historical `season` param, the same way `build-historical` resolves
        it per season, so no separate historical-name lookup table is needed here."""
        identity: dict[int, _DisplayIdentity] = {}
        try:
            era_api_teams = api.teams.get_teams(season=rep_year, sport_id=sport_id)
        except Exception:
            return identity
        for et in era_api_teams:
            twc = TeamWithColors(**et.model_dump())
            twc.load_colors_from_showdown_team()
            et_abbr = et.abbreviation or str(et.id)
            identity[et.id] = (et.name or et_abbr, et_abbr, et.bref_team(year=rep_year), twc.primary_color, twc.secondary_color)
        return identity

    total_rosters = 0
    for era in eras_to_build:
        # ALL_TIME keeps each franchise's modern identity (unchanged); a single decade era instead
        # displays as the franchise actually was at that decade's midpoint (capped at the present),
        # which also splits a decade a relocation happened in toward whichever side had more of it.
        if era.key == RosterEraRegistry.ALL_TIME_KEY:
            display_identity_by_id: dict[int, _DisplayIdentity] = {}
        else:
            capped_end_year = min(era.end_year, current_year)
            rep_year = era.start_year + (capped_end_year - era.start_year) // 2
            display_identity_by_id = _era_display_identity(rep_year)

        for showdown_set_value in sets_to_build:
            set_teams = 0
            for spec in team_specs:
                display_name, display_abbr, display_bref_team_id, display_primary, display_secondary = display_identity_by_id.get(
                    spec.id, (spec.name, spec.abbreviation, spec.bref_team_id, spec.primary_color, spec.secondary_color)
                )

                candidates = db.fetch_era_candidate_pool(
                    team_abbr=spec.team_abbr, showdown_set=showdown_set_value,
                    start_year=era.start_year, end_year=min(era.end_year, current_year),
                )
                if not candidates:
                    continue

                composed = EraRosterDrafter(
                    cards=candidates,
                    team_id=f"era-{era.key}-{sport_id}-{spec.id}-{showdown_set_value}",
                    name=display_name,
                    abbreviation=display_abbr,
                ).build()

                mlb_id_by_card_id = {c.card_id: c.mlb_id for c in candidates if c.card_id and c.mlb_id is not None}
                name_by_card_id = {c.card_id: c.name for c in candidates if c.card_id}
                player_type_by_card_id = {c.card_id: c.player_type for c in candidates if c.card_id}
                year_by_card_id = {c.card_id: c.year for c in candidates if c.card_id}
                batting_order_by_card_id = {
                    slot.card_id: slot.batting_order
                    for lineup in composed.lineups for slot in lineup.slots
                }
                rows = [
                    {
                        'mlb_id': mlb_id_by_card_id[slot.card_id],
                        'player_type': player_type_by_card_id.get(slot.card_id) or 'HITTER',
                        'year': year_by_card_id[slot.card_id],
                        'player_name': name_by_card_id.get(slot.card_id),
                        'roster_position': slot.roster_position,
                        'batting_order': batting_order_by_card_id.get(slot.card_id),
                        'slot_order': i,
                    }
                    for i, slot in enumerate(composed.roster)
                    if slot.card_id in mlb_id_by_card_id
                ]
                if not rows:
                    continue

                if dry_run:
                    typer.echo(f"\n  [{era.key}/{showdown_set_value}] {display_name} ({display_abbr}) — {len(rows)} slots")
                    for row in rows:
                        order = f" #{row['batting_order']}" if row['batting_order'] else ""
                        typer.echo(f"    {row['roster_position']:<4}{order:<4} {row['year']}  {row['player_name']}")
                else:
                    db.upsert_era_team({
                        'era': era.key,
                        'showdown_set': showdown_set_value,
                        'sport_id': sport_id,
                        'team_id': spec.id,
                        'abbreviation': display_abbr,
                        'name': display_name,
                        'bref_team_id': display_bref_team_id,
                        'league_id': spec.league_id,
                        'league_name': spec.league_name,
                        'division_name': spec.division_name,
                        'primary_color': display_primary,
                        'secondary_color': display_secondary,
                        'roster_count': len(rows),
                    })
                    db.upsert_era_roster_rows(era=era.key, showdown_set=showdown_set_value, sport_id=sport_id, team_id=spec.id, rows=rows)

                set_teams += 1
                total_rosters += 1

            typer.echo(f"{era.key}/{showdown_set_value}: {set_teams} team(s)")

    db.close_connection()
    suffix = " (dry run — nothing written)" if dry_run else ""
    typer.echo(f"\nDone. {total_rosters} era roster(s) across {len(eras_to_build)} era(s) x {len(sets_to_build)} set(s).{suffix}")


@app.command("upload")
def upload_teams(
    file: Path = typer.Option(..., "--file", "-f", help="Path to JSON file containing a list of team objects"),
    dry_run: bool = typer.Option(False, "--dry-run", "-d", help="Validate and print teams without writing to DB"),
):
    """Bulk import official or ASG teams from a JSON file."""
    if not file.exists():
        typer.echo(f"Error: file not found: {file}", err=True)
        raise typer.Exit(1)

    try:
        raw = json.loads(file.read_text())
    except json.JSONDecodeError as exc:
        typer.echo(f"Error parsing JSON: {exc}", err=True)
        raise typer.Exit(1)

    if not isinstance(raw, list):
        typer.echo("Error: JSON file must contain a list of team objects", err=True)
        raise typer.Exit(1)

    teams: list[Team] = []
    for i, entry in enumerate(raw):
        try:
            teams.append(Team(**entry))
        except Exception as exc:
            typer.echo(f"Error parsing team at index {i}: {exc}", err=True)
            raise typer.Exit(1)

    typer.echo(f"Parsed {len(teams)} team(s).")

    if dry_run:
        for t in teams:
            typer.echo(f"  [{t.source.value}] {t.name} ({t.abbreviation})  roster={len(t.roster)}")
        typer.echo("Dry run — no changes written.")
        return

    db = PostgresDB()
    db.build_user_teams_table()
    uploaded = 0
    for t in teams:
        payload = t.to_db_dict()
        if t.team_id:
            payload['team_id'] = t.team_id
        team_id = db.admin_upsert_team(payload)
        typer.echo(f"  Upserted: {t.name} ({t.abbreviation}) → {team_id}")
        uploaded += 1
    db.close_connection()
    typer.echo(f"Done. {uploaded} team(s) uploaded.")


@app.command("build-tables")
def build_tables(
    env: str = typer.Option("dev", "--env", "-e", help="Database environment: dev | prod"),
):
    """Create/upgrade internal.user_teams and internal.team_collection."""
    db = PostgresDB(is_archive=env.lower() == "prod")
    db.build_user_teams_table()
    db.build_team_collection_table()
    db.close_connection()
    typer.echo("Done. user_teams + team_collection are ready.")


@app.command("collections")
def collections(
    action: str = typer.Argument("list", help="list | set | delete"),
    slug: Optional[str] = typer.Option(None, "--slug", help="Collection slug (required for set/delete)"),
    title: Optional[str] = typer.Option(None, "--title", help="Display title (set)"),
    description: Optional[str] = typer.Option(None, "--description", help="Blurb (set)"),
    emoji: Optional[str] = typer.Option(None, "--emoji", help="Cover emoji (set)"),
    sort_index: Optional[int] = typer.Option(None, "--sort-index", help="Ordering (set)"),
    hidden: bool = typer.Option(False, "--hidden", help="Mark not visible (set)"),
    tag: Optional[str] = typer.Option(None, "--tag", help="Make it a Community section of teams with this tag (set)"),
    env: str = typer.Option("dev", "--env", "-e", help="Database environment: dev | prod"),
):
    """Manage the curated team collections."""
    db = PostgresDB(is_archive=env.lower() == "prod")
    try:
        if action == "list":
            rows = db.get_team_collections(include_hidden=True)
            table = PrettyTable(["slug", "title", "tag", "sort", "visible", "teams"])
            table.align = "l"
            for r in rows:
                table.add_row([r["slug"], r["title"][:40], r["tag"] or "", r["sort_index"],
                               "yes" if r["is_visible"] else "no", r["team_count"]])
            typer.echo(table)
        elif action == "set":
            if not slug or not title:
                typer.echo("--slug and --title are required for 'set'.", err=True)
                raise typer.Exit(1)
            row = db.upsert_team_collection(
                slug.lower(), title=title, description=description, cover_emoji=emoji,
                sort_index=sort_index, is_visible=not hidden, tag=tag,
            )
            typer.echo(f"Upserted collection '{row['slug']}'.")
        elif action == "delete":
            if not slug:
                typer.echo("--slug is required for 'delete'.", err=True)
                raise typer.Exit(1)
            result = db.delete_team_collection(slug.lower())
            typer.echo({"in_use": "Refused — collection still has teams.",
                        "deleted": f"Deleted '{slug}'.", None: "No such collection."}[result])
        else:
            typer.echo(f"Unknown action '{action}'. Use list | set | delete.", err=True)
            raise typer.Exit(1)
    finally:
        db.close_connection()


@app.command("tag")
def tag_teams(
    tag: str = typer.Argument(..., help="Tag to apply, e.g. '30 for 30' (stored uppercase, max 24 characters)"),
    prefix: Optional[list[str]] = typer.Option(None, "--prefix", "-p", help="Match names starting with this, ignoring case, spaces and punctuation (repeatable)"),
    team_id: Optional[list[str]] = typer.Option(None, "--team-id", help="Match one team id (repeatable)"),
    exclude: Optional[list[str]] = typer.Option(None, "--exclude", "-x", help="Skip names containing this (repeatable)"),
    remove: bool = typer.Option(False, "--remove", help="Remove the tag from the matches instead of adding it"),
    apply: bool = typer.Option(False, "--apply", help="Write the change (without it, only previews)"),
    env: str = typer.Option("dev", "--env", "-e", help="Database environment: dev | prod"),
):
    """Tag users' teams. With no --prefix or --team-id, matches the teams already carrying the tag."""
    db = PostgresDB(is_archive=env.lower() == "prod")
    typer.echo(f"Using --env {env} ({db.env_var_name})")
    try:
        matches = db.find_teams_for_tagging(
            prefixes=prefix, team_ids=team_id, exclude=exclude,
            tag=None if prefix or team_id else tag,
        )
        table = PrettyTable(["team_id", "name", "owner", "listed", "tags"])
        table.align = "l"
        for t in matches:
            listed = t["is_public"] and not t["is_archived"] and t["creation_source"] != "challenge"
            table.add_row([t["team_id"], t["name"], t["creator_username"] or "", "yes" if listed else "no", ", ".join(t["tags"])])
        typer.echo(table)
        typer.echo(f"{len(matches)} team(s) matched.")
        if not apply:
            typer.echo("Preview only. Add --apply to write.")
            return
        changed = db.set_team_tag([t["team_id"] for t in matches], tag, remove=remove)
        typer.echo(f"{'Untagged' if remove else 'Tagged'} {changed} team(s).")
    finally:
        db.close_connection()


@app.command("copy")
def copy_teams(
    tag: str = typer.Argument(..., help="Copy the listed teams carrying this tag, e.g. '30 for 30'"),
    exclude: Optional[list[str]] = typer.Option(None, "--exclude", "-x", help="Skip names containing this (repeatable)"),
    apply: bool = typer.Option(False, "--apply", help="Write the copies (without it, only previews)"),
):
    """Copy tagged users' teams from PROD to DEV. Run it again to bring earlier copies up to date."""
    source_db, target_db = PostgresDB(is_archive=True), PostgresDB(is_archive=False)
    try:
        copier = TeamCopier(source_db, target_db)
        teams = copier.plan(tag, exclude)
        table = PrettyTable(["team_id", "name", "players", "lineups", "missing cards", "in dev"])
        table.align = "l"
        for t in teams:
            table.add_row([t.team_id, t.name, len(t.roster), len(t.lineups), len(t.missing_card_ids), "update" if t.is_update else "new"])
        typer.echo(table)
        typer.echo(f"{len(teams)} team(s) to copy from {source_db.env_var_name} to {target_db.env_var_name}.")
        if not apply:
            typer.echo("Preview only. Add --apply to write.")
            return
        copier.apply(teams)
        typer.echo(f"Copied {len(teams)} team(s).")
    finally:
        source_db.close_connection()
        target_db.close_connection()


@app.command("import")
def import_curated(
    file: Path = typer.Option(..., "--file", "-f", help="JSON file: { collection, teams: [...] }"),
    dry_run: bool = typer.Option(False, "--dry-run", "-d", help="Resolve + report, write nothing"),
    env: str = typer.Option("dev", "--env", "-e", help="Database environment: dev | prod"),
):
    """Bulk-import curated ('official') teams from a JSON file, resolving player names to WOTC cards.

    File shape:
      {
        "collection": {"slug": "showdown-league-s1", "title": "...", "cover_emoji": "🏆"},
        "teams": [
          {
            "name": "Gary Quinn", "abbreviation": "GQ",
            "primary_color": "rgb(...)", "secondary_color": "rgb(...)",
            "subtitle": "1996 Champion", "credit": "Built by Gary Quinn",
            "strategy_deck": {"Great Throw": 3, "Insult To Injury": 2},
            "players": {
              "lineup":   [{"name": "Derek Jeter", "position": "SS", "order": 2, "set": "2002"}],
              "rotation": [{"name": "Barry Zito", "set": "2003"}],
              "bullpen":  [{"name": "John Franco"}],
              "bench":    [{"name": "Mike Bordick"}]
            }
          }
        ]
      }
    Each player may carry "set" / "year" / "team" hints or an explicit "card_id" override.
    """
    if not file.exists():
        typer.echo(f"Error: file not found: {file}", err=True)
        raise typer.Exit(1)
    try:
        doc = json.loads(file.read_text())
    except json.JSONDecodeError as exc:
        typer.echo(f"Error parsing JSON: {exc}", err=True)
        raise typer.Exit(1)

    coll = doc.get("collection") or {}
    coll_slug = (coll.get("slug") or "").strip().lower()
    if not coll_slug:
        typer.echo("Error: collection.slug is required.", err=True)
        raise typer.Exit(1)

    db = PostgresDB(is_archive=env.lower() == "prod")

    def _resolve(entry: dict) -> tuple[Optional[str], str]:
        """(card_id, status) — status in OK / OVERRIDE / AMBIGUOUS / MISSING."""
        if entry.get("card_id"):
            return entry["card_id"], "OVERRIDE"
        cands = db.resolve_wotc_card(
            entry["name"], showdown_set=entry.get("set"),
            year=entry.get("year"), team=entry.get("team"),
        )
        if not cands:
            return None, "MISSING"
        if len(cands) > 1 and cands[0]["match_rank"] == cands[1]["match_rank"] \
                and cands[0]["points"] == cands[1]["points"]:
            return cands[0]["card_id"], "AMBIGUOUS"
        return cands[0]["card_id"], "OK"

    report = PrettyTable(["team", "bucket", "player", "status", "card_id"])
    report.align = "l"
    teams_payload: list[dict] = []
    problems = 0

    for t in doc.get("teams", []):
        team_slug = (t.get("abbreviation") or t.get("name") or "team").strip().lower().replace(" ", "-")
        roster: list[dict] = []
        ln_slots: list[dict] = []
        sp_i = 0
        for bucket in ("lineup", "rotation", "bullpen", "bench"):
            for entry in (t.get("players", {}).get(bucket) or []):
                card_id, status = _resolve(entry)
                if status in ("MISSING", "AMBIGUOUS"):
                    problems += 1
                report.add_row([t.get("name"), bucket, entry.get("name"), status, card_id or "—"])
                if not card_id:
                    continue
                if bucket == "rotation":
                    sp_i += 1
                    pos = f"SP{sp_i}"
                elif bucket == "lineup":
                    pos = entry.get("position") or "DH"
                    if entry.get("order"):
                        ln_slots.append({"card_id": card_id, "card_source": "WOTC",
                                         "batting_order": entry["order"]})
                else:
                    pos = "BE" if bucket == "bench" else "RP"
                roster.append({
                    "card_id": card_id, "card_source": "WOTC",
                    "roster_position": pos, "draft_order": None, "pick_source": "IMPORTED",
                })
        num_bench = sum(1 for r in roster if r["roster_position"] == "BE")
        num_bull = sum(1 for r in roster if r["roster_position"] in ("RP", "CL"))
        num_sp = sum(1 for r in roster if r["roster_position"].startswith("SP"))
        # Deterministic id so re-running the import upserts rather than duplicating.
        team_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"showdown-team:{coll_slug}:{team_slug}"))
        teams_payload.append({
            "team_id": team_uuid,
            "name": t["name"],
            "abbreviation": t.get("abbreviation") or t["name"][:5],
            "primary_color": t.get("primary_color") or "rgb(0,0,0)",
            "secondary_color": t.get("secondary_color") or "rgb(255,255,255)",
            "source": TeamSource.OFFICIAL.value,
            "is_public": True,
            "roster_size": len(roster),
            "min_bench": num_bench,
            "min_bullpen": num_bull,
            "num_starters": max(num_sp, 1),
            "bench_pts_multiplier": PostgresDB._HISTORICAL_BENCH_PTS_MULTIPLIER,
            "collection_slug": coll_slug,
            "subtitle": t.get("subtitle"),
            "credit": t.get("credit"),
            "collection_sort_index": t.get("sort_index"),
            "strategy_deck": t.get("strategy_deck") or {},
            "roster": roster,
            "lineups": [{"name": "Imported", "slots": ln_slots}] if ln_slots else [],
        })

    typer.echo(report)
    typer.echo(f"\n{len(teams_payload)} team(s), {problems} unresolved/ambiguous player(s).")

    if dry_run:
        typer.echo("Dry run — nothing written.")
        db.close_connection()
        return
    if problems:
        typer.confirm(f"{problems} player(s) could not be resolved cleanly. Import anyway?", abort=True)

    db.build_user_teams_table()
    db.build_team_collection_table()
    db.upsert_team_collection(
        coll_slug, title=coll.get("title") or coll_slug, description=coll.get("description"),
        cover_emoji=coll.get("cover_emoji"), sort_index=coll.get("sort_index"),
        is_visible=coll.get("is_visible", True),
    )
    for payload in teams_payload:
        tid = db.admin_upsert_team(payload)
        typer.echo(f"  Upserted {payload['name']} → {tid}")
    db.close_connection()
    typer.echo("Done.")


@app.command("list")
def list_teams(
    source: Optional[str] = typer.Option(None, "--source", "-s", help="Filter by source: user | official | asg"),
    limit: int = typer.Option(50, "--limit", "-l", help="Max teams to display"),
):
    """List public teams in the database."""
    db = PostgresDB()
    teams = db.get_public_teams(source=source, limit=limit)
    db.close_connection()

    if not teams:
        typer.echo("No teams found.")
        return

    table = PrettyTable(["team_id", "name", "abbrev", "source", "sets", "roster"])
    table.align = "l"
    for t in teams:
        table.add_row([
            t['team_id'][:8] + "...",
            t['name'][:40],
            t['abbreviation'],
            t['source'],
            ','.join(t.get('allowed_sets') or []) or '—',
            len(t.get('roster') or []),
        ])
    typer.echo(table)


_AUTOFILL_PRESETS = {
    'balanced':       {'offense': 0.52, 'rotation': 0.28, 'bullpen': 0.19, 'bench': 0.01},
    'ace-heavy':      {'offense': 0.42, 'rotation': 0.38, 'bullpen': 0.18, 'bench': 0.02},
    'power-lineup':   {'offense': 0.57, 'rotation': 0.25, 'bullpen': 0.17, 'bench': 0.01},
    'lights-out-pen': {'offense': 0.47, 'rotation': 0.25, 'bullpen': 0.27, 'bench': 0.01},
}


@app.command("autofill")
def test_autofill(
    pts_limit: int = typer.Option(5000,       "--pts-limit",  "-p", help="Team points limit"),
    showdown_set: str = typer.Option("EXPANDED", "--set",    "-s", help="Showdown set (e.g. EXPANDED, CLASSIC)"),
    starters: int  = typer.Option(4,          "--starters",        help="Number of rotation starters"),
    bench: int     = typer.Option(2,          "--bench",           help="Minimum bench slots"),
    bullpen: int   = typer.Option(5,          "--bullpen",         help="Minimum bullpen slots"),
    preset: str    = typer.Option("balanced", "--preset",    "-r",
                                  help=f"Points preset: {', '.join(_AUTOFILL_PRESETS)}"),
    pitching: Optional[str] = typer.Option(None, "--pitching",
                                           help="high_control | groundball | no_doubles | strikeout"),
    hitting: Optional[str]  = typer.Option(None, "--hitting",
                                           help="high_ob | speed | slug | contact"),
    defense: Optional[str]  = typer.Option(None, "--defense",
                                           help="low_defense | high_defense | elite_defense"),
    catcher_defense: Optional[str] = typer.Option(None, "--catcher-defense",
                                           help="low_catcher_defense | high_catcher_defense | elite_catcher_defense"),
    runs: int = typer.Option(1, "--runs", help="Number of independent autofill runs to compare"),
):
    """Test the autofill algorithm locally — no DB writes, results printed as tables."""
    if preset not in _AUTOFILL_PRESETS:
        typer.echo(f"Unknown preset '{preset}'. Choose from: {', '.join(_AUTOFILL_PRESETS)}", err=True)
        raise typer.Exit(1)

    pts_distribution = _AUTOFILL_PRESETS[preset]
    active_filters   = {'showdown_set': [showdown_set]}

    typer.echo(f"\nAutofill test — pts_limit={pts_limit}  set={showdown_set}  preset={preset}")
    typer.echo(f"  pitching={pitching or 'balanced'}  hitting={hitting or 'balanced'}  "
               f"defense={defense or 'balanced'}  catcher_defense={catcher_defense or 'balanced'}")
    typer.echo(f"  starters={starters}  bench={bench}  bullpen={bullpen}  runs={runs}\n")

    team = Team(
        name='Test Team', abbreviation='TEST',
        pts_limit=pts_limit,
        roster_size=9 + starters + bench + bullpen,
        num_starters=starters,
        min_bench=bench,
        min_bullpen=bullpen,
        allowed_sets=[showdown_set],
        source=TeamSource.USER,
    )

    typer.echo("Fetching candidate pools…", nl=False)
    db = PostgresDB()
    candidates_by_bucket: dict[str, list[dict]] = {
        bucket: fetch_stratified_candidates(db, bucket_filters, active_filters, card_sources=['BOT'])
        for bucket, bucket_filters in BUCKET_QUERY_FILTERS.items()
    }

    cardmap: dict[str, dict] = {c['card_id']: c for cards in candidates_by_bucket.values() for c in cards}
    db.close_connection()
    counts = {b: len(v) for b, v in candidates_by_bucket.items()}
    typer.echo(f" done.  {counts}\n")

    def _card(cid: str) -> dict:
        return cardmap.get(cid, {})

    def _pts(cid: str) -> int:
        return _card(cid).get('points') or 0

    def _name(cid: str) -> str:
        c = _card(cid)
        year = c.get('year', '')
        n = (c.get('name') or cid)[:22]
        return f"{n} ({year})" if year else n

    def _pos(cid: str) -> str:
        return (_card(cid).get('positions_and_defense_string') or _card(cid).get('player_type') or '')[:18]

    def _defense(cid: str) -> str:
        pd = _card(cid).get('positions_and_defense') or {}
        ratings = [v for pos, v in pd.items() if pos != 'DH']
        return str(max(ratings)) if ratings else ''

    for run in range(1, runs + 1):
        if runs > 1:
            typer.echo(f"── Run {run} of {runs} {'─' * 40}")

        result = autofill_team(
            team=team,
            candidates_by_bucket=candidates_by_bucket,
            pts_distribution=pts_distribution,
            pitching_strategy=pitching,
            hitting_strategy=hitting,
            defense_strategy=defense,
            catcher_defense_strategy=catcher_defense,
        )

        if isinstance(result, tuple):
            typer.echo(f"✗  Autofill failed: {result[1]}")
            continue

        roster   = result['roster']
        lineups  = result['lineups']
        rotation = result['rotation']
        # Exclude the no-DH lineup's synthetic pitcher-batting slot (field_position 'SP') —
        # that pitcher is already counted under ROTATION, so including him here would
        # double-count his points in both the LINEUP table and grand_total below.
        lineup_slots   = [s for s in (lineups[0]['slots'] if lineups else []) if s['field_position'] != 'SP']
        rotation_slots = [r for r in rotation if r['role'].startswith('SP')]
        bullpen_slots  = [r for r in rotation if not r['role'].startswith('SP')]
        bench_slots    = [s for s in roster if s['roster_position'] == 'BE']

        def _section_table(title: str, rows: list[tuple], target: int) -> None:
            total = sum(r[1] for r in rows)
            t = PrettyTable(['Slot', 'Name', 'Pts', 'Position', 'Def', 'Detail'])
            t.align = 'l'
            t.align['Pts'] = 'r'
            for slot, pts_val, name_val, pos_val, def_val, detail_val in rows:
                t.add_row([slot, name_val, pts_val, pos_val, def_val, detail_val])
            t.add_row(['', '', '', '', '', ''])
            t.add_row(['TOTAL', '', total, '', '', f"target {target}  Δ {total - target:+d}"])
            typer.echo(f"\n{title}")
            typer.echo(t)

        def _pitcher_detail(cid: str) -> str:
            c = _card(cid)
            return f"IP:{c.get('ip','?')}  CMD:{c.get('command','?')}/{c.get('outs','?')}"

        _section_table(
            'LINEUP',
            [(s['field_position'], _pts(s['card_id']), _name(s['card_id']), _pos(s['card_id']), _defense(s['card_id']), '') for s in lineup_slots],
            round(pts_limit * pts_distribution['offense']),
        )
        _section_table(
            'ROTATION',
            [(r['role'], _pts(r['card_id']), _name(r['card_id']), _pos(r['card_id']), _defense(r['card_id']), _pitcher_detail(r['card_id'])) for r in rotation_slots],
            round(pts_limit * pts_distribution['rotation']),
        )
        _section_table(
            'BULLPEN',
            [(r['role'], _pts(r['card_id']), _name(r['card_id']), _pos(r['card_id']), _defense(r['card_id']), _pitcher_detail(r['card_id'])) for r in bullpen_slots],
            round(pts_limit * pts_distribution['bullpen']),
        )
        _section_table(
            'BENCH',
            [('BE', _pts(s['card_id']), _name(s['card_id']), _pos(s['card_id']), _defense(s['card_id']), '') for s in bench_slots],
            round(pts_limit * pts_distribution['bench']),
        )

        grand_total = sum(_pts(s['card_id']) for s in lineup_slots + bench_slots) + \
                      sum(_pts(r['card_id']) for r in rotation)
        typer.echo(f"\n  Grand total: {grand_total} / {pts_limit} pts  (Δ {grand_total - pts_limit:+d})\n")


@app.command("delete")
def delete_team(
    team_id: str = typer.Option(..., "--team-id", help="UUID of the team to delete"),
    confirm: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation prompt"),
):
    """Delete a team by ID (admin use — no ownership check)."""
    if not confirm:
        typer.confirm(f"Delete team {team_id}?", abort=True)
    db = PostgresDB()
    with db.connection.cursor() as cur:
        cur.execute("DELETE FROM internal.user_teams WHERE team_id = %s", (team_id,))
        deleted = cur.rowcount
    db.close_connection()
    if deleted:
        typer.echo(f"Deleted team {team_id}.")
    else:
        typer.echo(f"No team found with ID {team_id}.", err=True)
        raise typer.Exit(1)
