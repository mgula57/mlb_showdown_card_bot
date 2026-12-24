import json
from datetime import date, datetime
from pathlib import Path

import typer
from typer.core import TyperGroup

from ...core.database.postgres_db import PostgresDB
from ...core.database.replay_db import PendingQueries, ReplayPostgresDB
from ...core.simulation.challenge_generator import (
    MAX_YEAR_ATTEMPTS,
    MIN_ROSTER_SIZE,
    PRUNE_AFTER_DAYS,
    ChallengeCategory,
    ChallengeError,
    ChallengeGenerator,
    GoalType,
    build_goal_value,
    validate_player_filters,
    validate_year_pool,
)


class _ReplayGroup(TyperGroup):
    """Turns "this statement hasn't been run yet" (see `--replay-dir`) into instructions, for every command."""

    def invoke(self, ctx: typer.Context):
        try:
            return super().invoke(ctx)
        except PendingQueries as pending:
            for query in pending.queries:
                kind = "WRITE" if query.is_write else "read"
                typer.echo(f"PENDING {kind} on {query.sql_path.parent.name}: run {query.sql_path} and save its rows to {query.result_path}")
            typer.echo("Then run this same command again.")
            raise typer.Exit(code=PENDING_EXIT_CODE)


PENDING_EXIT_CODE = 3

app = typer.Typer(cls=_ReplayGroup)

# Set by the group's --replay-dir option, read by `_open_db`
_replay_dir: Path | None = None


def _target_db_label(env: str) -> str:
    """`--env prod` hits DATABASE_URL_ARCHIVE, anything else hits DATABASE_URL_LOGS - these are
    two different databases, and inserting a template into one while `rotate` reads the other
    silently looks like "no templates exist" with no error anywhere. Echoing this on every
    command makes that mismatch obvious instead of silent."""
    return "DATABASE_URL_ARCHIVE" if env.lower() == "prod" else "DATABASE_URL_LOGS"


def _open_db(env: str) -> PostgresDB:
    is_archive = env.lower() == "prod"
    via = f" through files in {_replay_dir}" if _replay_dir else ""
    typer.echo(f"Using --env {env} ({_target_db_label(env)}){via}.")
    return ReplayPostgresDB(_replay_dir, is_archive=is_archive) if _replay_dir else PostgresDB(is_archive=is_archive)


def _load_plan(plan_path: Path):
    from ...core.simulation.challenge_week_plan import ChallengeWeekPlan

    try:
        return ChallengeWeekPlan.load(plan_path)
    except ValueError as exc:
        typer.echo(f"ERROR: {exc}")
        raise typer.Exit(code=1)


def _describe_instance(result) -> str:
    """One line summarizing a generated instance, e.g. "Generated 'x': 1927 DET (instance ...)
    - beat NYY (110-44)" - the club-to-beat suffix only appears for a beat_team_record template."""
    line = f"Generated '{result.slug}': {result.year} {result.replaces_abbr} (instance {result.instance_id})"
    if result.beat_team_record:
        b = result.beat_team_record
        line += f" - beat {b['abbr']} ({b['wins']}-{b['losses']})"
    return line


@app.callback(invoke_without_command=True)
def challenges_main(
    replay_dir: Path = typer.Option(
        None, "--replay-dir",
        help="For a machine that can't reach Postgres: write each SQL statement to this folder and read its rows back "
             "from a file there, instead of connecting. Cards come from the public site. See CHALLENGES.md",
    ),
):
    """Manage Team Challenge templates/instances."""
    global _replay_dir
    _replay_dir = replay_dir


@app.command("rotate")
def rotate_challenges(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
    prune_after_days: int = typer.Option(PRUNE_AFTER_DAYS, "--prune-after-days", help="Delete instances expired longer than this many days"),
):
    """Advance the weekly rotation: prune old expired instances, then fill every category that
    has no live challenge with ONE instance - the least-recently-used active template in that
    category. Meant to run weekly (see .github/workflows/rotate_challenges.yml), not by hand.

    To force a specific template outside the rotation, use `challenges instance <slug>`.
    """
    db = _open_db(env)
    try:
        report = ChallengeGenerator(db).rotate(prune_after_days=prune_after_days)
        if report.pruned:
            typer.echo(f"Pruned {report.pruned} expired challenge instance(s).")
        for result in report.created:
            typer.echo(_describe_instance(result))
        for skip in report.skipped:
            typer.echo(f"SKIP {skip}.")
        typer.echo(f"Done. {len(report.created)} new challenge instance(s) generated.")
    finally:
        db.close_connection()


@app.command("instance")
def create_instance(
    slug: str = typer.Argument(..., help="Template slug to instance now"),
    force: bool = typer.Option(False, "--force", help="Generate even if this template already has a live instance"),
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Force one live instance for a single template right now, outside the category rotation.

    Skips the prune and the one-per-category gate that `challenges rotate` enforces. Works on
    inactive templates too (with a notice). Use it right after `create-template`, or to
    hand-pick the next challenge in a category.
    """
    db = _open_db(env)
    try:
        template = db.get_challenge_template_by_slug(slug)
        if template is None:
            typer.echo(f"ERROR: no template with slug '{slug}'.")
            raise typer.Exit(code=1)
        if not template['active']:
            typer.echo(f"NOTE: template '{slug}' is inactive - generating anyway (manual override).")
        try:
            result = ChallengeGenerator(db).instance_from_template(template, force=force)
        except ChallengeError as exc:
            typer.echo(f"ERROR: {exc}")
            raise typer.Exit(code=1)
        typer.echo(_describe_instance(result))
        typer.echo("Done. 1 new challenge instance generated.")
    finally:
        db.close_connection()


@app.command("create-template")
def create_template(
    slug: str = typer.Option(..., "--slug", help="Unique short id, e.g. 'small-budget-pennant'"),
    title: str = typer.Option(..., "--title", help="Display title, e.g. 'Cinderella Run'"),
    description: str = typer.Option(..., "--description", help="Flavor text shown on the challenge card"),
    goal_type: GoalType = typer.Option(..., "--goal-type", help="What the player needs to accomplish"),
    min_wins: int = typer.Option(None, "--min-wins", help="Required when --goal-type is min_wins"),
    beat_team_abbr: str = typer.Option(
        None, "--beat-team-abbr",
        help="Required when --goal-type is beat_team_record - either the club abbr (e.g. NYY) whose win total "
             "must be beaten, or 'best_record'/'worst_record' to target that instance's best- or worst-record "
             "club dynamically each time it's played (which club that is isn't known until the season is simulated)",
    ),
    category: ChallengeCategory = typer.Option(ChallengeCategory.THEMED, "--category", help="Rotation pool + accent color for the challenges list - one live instance per category at a time"),
    pts_limit: int = typer.Option(None, "--pts-limit", help="Team budget cap. Omit for no cap"),
    roster_size: int = typer.Option(25, "--roster-size", help="Minimum roster size a team needs to take on this challenge (also the size a challenge 'New Team' is pre-built at)"),
    year_pool: str = typer.Option("any", "--year-pool", help="'any' | comma list of years | 'random_range:lo,hi'"),
    replaces_pool: str = typer.Option("any", "--replaces-pool", help="'any' | 'worst_record' | comma list of abbrs"),
    player_filters: str = typer.Option(
        None, "--player-filters",
        help='JSON object restricting which players are eligible, e.g. \'{"team": ["NYM", "NYY"], "hand": ["L"]}\'. '
             "Same shape as a team's player_filters (min_year/max_year/organization/league/team/hand), plus "
             "min_fielding/max_fielding (any position; add _if/_of/_ca to scope to infield, outfield, "
             "or catcher, e.g. min_fielding_if) and min_chart_<category>/max_chart_<category> (e.g. min_chart_hr). "
             "Also accepts era_lock_years (int) - resolved into a min_year/max_year window around whatever year "
             "the instance ends up with, for a template whose --year-pool isn't a fixed year. Omit for no restriction.",
    ),
    inactive: bool = typer.Option(False, "--inactive", help="Create it disabled - the generator will skip it"),
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Add a new challenge template - the hand-authored content that `challenges rotate` picks
    concrete year/club instances from. It joins its `--category` rotation pool; run
    `challenges instance <slug>` afterward to produce a live instance right away (rotate only
    fills a category that has no live challenge).

    Example - copy, edit, and run:

    showdown_bot challenges create-template --slug small-budget-pennant --title "Cinderella Run" --description "Take over a real club on a shoestring budget and win the pennant." --goal-type win_pennant --pts-limit 3000 --year-pool any --replaces-pool worst_record --env dev

    Example with a win_division goal:

    showdown_bot challenges create-template --slug take-the-division --title "Division Crown" --description "Take over a real club and finish first in your division." --goal-type win_division --pts-limit 4000 --year-pool any --replaces-pool worst_record --env dev

    Example with a min_wins goal, limited to one year:

    showdown_bot challenges create-template --slug classic-90-wins --title "90-Win Season" --description "Build a 1998 club and hit 90 wins." --goal-type min_wins --min-wins 90 --pts-limit 4500 --year-pool 1998 --replaces-pool any --env dev

    Example restricted to left-handed Mets/Yankees players:

    showdown_bot challenges create-template --slug lefty-subway --title "Lefty Subway Series" --description "Only lefties from the Mets or Yankees allowed." --goal-type made_playoffs --player-filters '{"team": ["NYM", "NYY"], "hand": ["L"]}' --env dev

    Example - beat a specific iconic club's win total in that same simulated season:

    showdown_bot challenges create-template --slug dethrone-27-yankees --title "Dethrone the '27 Yankees" --description "Take over another 1927 club and finish with more wins than Murderers' Row." --goal-type beat_team_record --beat-team-abbr NYY --category legendary --year-pool 1927 --replaces-pool worst_record --env dev

    Example - beat whichever club ends up with the best record that season, year picked at random:

    showdown_bot challenges create-template --slug chase-the-pennant-leader --title "Chase the Leader" --description "Take over any club and out-win that season's best team." --goal-type beat_team_record --beat-team-abbr best_record --year-pool any --replaces-pool any --env dev
    """
    if roster_size < MIN_ROSTER_SIZE:
        typer.echo(f"ERROR: --roster-size must be at least {MIN_ROSTER_SIZE}.")
        raise typer.Exit(code=1)
    try:
        validate_year_pool(year_pool)
        goal_value = build_goal_value(goal_type, min_wins, beat_team_abbr)
    except ChallengeError as exc:
        typer.echo(f"ERROR: {exc}")
        raise typer.Exit(code=1)

    parsed_player_filters = None
    if player_filters is not None:
        try:
            parsed_player_filters = json.loads(player_filters)
        except json.JSONDecodeError as exc:
            typer.echo(f"ERROR: --player-filters must be valid JSON: {exc}")
            raise typer.Exit(code=1)
        if not isinstance(parsed_player_filters, dict):
            typer.echo("ERROR: --player-filters must be a JSON object.")
            raise typer.Exit(code=1)
        try:
            validate_player_filters(parsed_player_filters)
        except ChallengeError as exc:
            typer.echo(f"ERROR: {exc}")
            raise typer.Exit(code=1)

    db = _open_db(env)
    try:
        template_id = db.create_challenge_template(
            slug=slug, title=title, description=description, goal_type=goal_type.value,
            goal_value=goal_value, pts_limit=pts_limit, year_pool=year_pool,
            replaces_pool=replaces_pool, active=not inactive, player_filters=parsed_player_filters,
            category=category.value, roster_size=roster_size,
        )
        typer.echo(f"Created template '{slug}' ({template_id}).")
        typer.echo(f"Run `challenges instance {slug}` to produce a live instance now.")
    finally:
        db.close_connection()


@app.command("check")
def check_week(
    plan_path: Path = typer.Argument(..., exists=True, dir_okay=False, help="Week plan JSON, see CHALLENGES.md"),
    sets: list[str] = typer.Option(None, "--set", "-s", help="Only check these Showdown sets (repeatable). Default: every set"),
    sample: bool = typer.Option(False, "--sample", help="Show one drafted roster per challenge"),
    env: str = typer.Option("dev", "--env", "-e", help="Environment to read cards from"),
):
    """Check a week plan before creating it: rules, club and target, and whether a legal roster can
    be drafted under the cap in every set. Writes nothing. Exits 1 if anything fails."""
    from ...core.simulation.challenge_week_plan import ChallengeChecker

    plan = _load_plan(plan_path)
    db = _open_db(env)
    failed = False
    try:
        checker = ChallengeChecker(db)
        for spec in plan.challenges:
            typer.echo(f"\n{spec.title} ({spec.slug})")
            for problem in checker.target_problems(spec):
                failed = True
                typer.echo(f"  FAIL {problem}")
            for index, result in enumerate(checker.check(spec, sets or checker.playable_sets())):
                failed = failed or bool(result.problems)
                pool = ' '.join(f"{slot}:{count}" for slot, count in result.pool.items())
                typer.echo(f"  {'FAIL' if result.problems else 'ok  '} {result.showdown_set:<9} {result.drafts}/{result.attempts} drafts  {pool}")
                for problem in result.problems:
                    typer.echo(f"         {problem}")
                if sample and index == 0 and result.sample_roster:
                    typer.echo(f"         {checker.roster_cost(result.sample_roster)} pts: " + ', '.join(
                        f"{card['roster_position']} {card['name']} {card['points']}" for card in result.sample_roster
                    ))
    finally:
        db.close_connection()
    if failed:
        raise typer.Exit(code=1)


@app.command("create-week")
def create_week(
    plan_path: Path = typer.Argument(..., exists=True, dir_okay=False, help="Week plan JSON, see CHALLENGES.md"),
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """Create every template in a week plan, each with its live instance. Run `check` first."""
    plan = _load_plan(plan_path)
    db = _open_db(env)
    created, pending = [], []
    try:
        with db.transaction():  # All or nothing, so a failed week can simply be run again
            for spec in plan.challenges:
                try:
                    created.append(spec.create(db))
                except PendingQueries as waiting:
                    # The challenges don't depend on each other, so hand over all their next statements at once
                    pending += waiting.queries
    except ChallengeError as exc:
        typer.echo(f"ERROR: {exc}")
        raise typer.Exit(code=1)
    finally:
        db.close_connection()
    for result in created:
        typer.echo(_describe_instance(result))
    if pending:
        raise PendingQueries(pending)


@app.command("social")
def social(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to read live challenges from"),
    slugs: list[str] = typer.Option(None, "--slug", help="Only include these template slugs (repeatable). Default: every live instance"),
    card_ids: list[str] = typer.Option(
        None, "--card-id",
        help="Key-player card to spotlight (repeatable, max 3), as '{year}-{bref_id}' or the full '{year}-{bref_id}-{set}'. "
             "Default: auto-pick - required players first, then each challenge's top-points eligible card",
    ),
    showdown_set: str = typer.Option("2001", "--set", "-s", help="Showdown set for the spotlighted card images"),
    headline: str = typer.Option(None, "--headline", help="Hero title, e.g. 'Sixties Week'. Default: \"This week's challenges\""),
    subhead: str = typer.Option(None, "--subhead", help="Line under the hero title"),
    start_date: datetime = typer.Option(None, "--start-date", "-d", formats=["%Y-%m-%d"], help="The 'Week of' date shown on the slide (YYYY-MM-DD). Default: today"),
    theme: str = typer.Option("dark", "--theme", "-t", help="Slide color theme: 'dark' or 'light'", case_sensitive=False),
    out: str = typer.Option(None, "--out", "-o", help="Output directory. Defaults to sim_output/challenges_{start date}/"),
    image_format: str = typer.Option("png", "--image-format", "-img", help="Image format for the slide export (challenges_1.<ext>), or 'none' to skip it.", case_sensitive=False),
):
    """Build the socials deliverable for the live challenges: one 1080x1350 slide (2-3 key-player
    cards fanned out over the challenge menu) as HTML, PDF and an image."""
    from ...core.simulation.challenge_week_report import ChallengeWeek, ChallengeWeekReport

    image_format_normalized = None if image_format.lower() == "none" else image_format.lower()
    week_start = start_date.date() if start_date else date.today()
    out_dir = Path(out or f"sim_output/challenges_{week_start.isoformat()}")
    db = _open_db(env)
    try:
        week = ChallengeWeek(db=db, showdown_set=showdown_set, out_dir=out_dir, slugs=slugs, card_ids=card_ids, headline=headline, subhead=subhead, start_date=week_start, theme=theme.lower())
        try:
            html_path = week.write_outputs(image_format=image_format_normalized, status_callback=typer.echo)
        except ValueError as exc:
            typer.echo(f"ERROR: {exc}")
            raise typer.Exit(code=1)
    finally:
        db.close_connection()

    typer.echo(f"\nWROTE {html_path}")
    written = [out_dir / week.PDF_FILE]
    if image_format_normalized:
        written += ChallengeWeekReport.image_paths(out_dir=out_dir, stem=week.IMAGE_STEM, image_format=image_format_normalized)
    written += sorted((out_dir / week.CARDS_DIR).glob("*"))
    for path in written:
        if path.exists():
            typer.echo(f"WROTE {path}")


@app.command("list-templates")
def list_templates(
    env: str = typer.Option("dev", "--env", "-e", help="Environment to run the command in"),
):
    """List every challenge template, active or not."""
    db = _open_db(env)
    try:
        templates = db.list_challenge_templates()
        if not templates:
            typer.echo("No templates found.")
            return
        for t in templates:
            flag = "" if t['active'] else "  (inactive)"
            cap = f"{t['pts_limit']} pts" if t['pts_limit'] is not None else "no cap"
            roster = f"{t.get('roster_size') or 25}-man"
            filters = f"  filters: {t['player_filters']}" if t.get('player_filters') else ""
            category = t.get('category') or "themed"
            typer.echo(f"{t['slug']:<28} {t['title']:<30} {category:<12} {t['goal_type']:<18} {cap:<10} {roster:<8}{flag}{filters}")
    finally:
        db.close_connection()
