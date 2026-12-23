"""Offline tests for the challenge week plan and the file-backed database (no DB or network)."""

import json

import pytest
from psycopg2 import extras, sql
from typer.testing import CliRunner

from mlb_showdown_bot.cli.commands import challenges
from mlb_showdown_bot.core.database.replay_db import PendingQueries, ReplayCursor, ReplayPostgresDB, SqlRenderer
from mlb_showdown_bot.core.simulation.challenge_week_plan import ChallengeChecker, ChallengeTemplateSpec, ChallengeWeekPlan


def spec(**overrides) -> dict:
    return {
        'slug': 'test-82', 'title': "Whitey's", 'description': "It's 100% test", 'category': 'budget_cap',
        'goal_type': 'win_pennant', 'pts_limit': 5000, 'year': 1982, 'replaces_abbr': 'STL',
        'player_filters': {'min_year': 1982, 'max_year': 1982}, **overrides,
    }


def card(index: int, **overrides) -> dict:
    return {
        'card_id': f'1982-p{index:03d}-2001', 'name': f'P{index}', 'year': '1982', 'points': 10 + index % 20 * 20, 'player_type': 'HITTER',
        'positions_list': ['C', '1B', '2B', '3B', 'SS', 'LF/RF', 'CF'], 'positions_and_defense': {'SS': 3}, **overrides,
    }


@pytest.mark.parametrize('query, values, expected', [
    ("SELECT %s, %s", ("it's", None), "SELECT 'it''s', NULL"),
    ("SELECT %(a)s, %(a)s", {'a': 1}, "SELECT 1, 1"),
    ("WHERE id IN %s", (('a', 'b'),), "WHERE id IN ('a', 'b')"),
    ("WHERE x && %s", (['a'],), "WHERE x && ARRAY['a']"),
    ("SELECT '5%%', %s", ('50% %s',), "SELECT '5%', '50% %s'"),
    ("SELECT %s", (extras.Json({'name': "O'Neil"}),), """SELECT '{"name": "O''Neil"}'"""),
    ("SELECT '5%'", None, "SELECT '5%'"),
    (sql.SQL("SELECT {} FROM {} WHERE a = {} AND b = %s").format(sql.Identifier('x"y'), sql.Identifier('s', 't'), sql.Literal('9%')), (True,),
     'SELECT "x""y" FROM "s"."t" WHERE a = \'9%\' AND b = TRUE'),
])
def test_sql_rendering(query, values, expected):
    assert SqlRenderer.render(query, values) == expected


def test_extra_values_are_an_error():
    with pytest.raises(ValueError):
        SqlRenderer.render("SELECT %s", (1, 2))


def test_result_file_formats():
    rows = [{'a': 1}]
    wrapped = {'result': f"Notice.\n<untrusted-data-12ab-34>\n{json.dumps(rows)}\n</untrusted-data-12ab-34>\nNotice."}
    assert ReplayCursor.parse_result(json.dumps(rows)) == rows
    assert ReplayCursor.parse_result(json.dumps(wrapped)) == rows
    with pytest.raises(ValueError):
        ReplayCursor.parse_result(json.dumps({'error': 'denied'}))


def test_write_waits_for_its_result_then_replays(tmp_path):
    db = ReplayPostgresDB(tmp_path)
    template = ChallengeTemplateSpec(**spec()).template
    with pytest.raises(PendingQueries) as pending:
        db.create_challenge_template(**template)
    query = pending.value.queries[0]
    assert query.is_write and query.sql_path.parent.name == 'dev'
    assert "Whitey''s" in query.sql_path.read_text() and "100% test" in query.sql_path.read_text()
    query.result_path.write_text('[{"template_id": "abc"}]')
    assert db.create_challenge_template(**template) == 'abc'


def test_dev_result_is_never_used_for_prod(tmp_path):
    template = ChallengeTemplateSpec(**spec()).template
    with pytest.raises(PendingQueries) as pending:
        ReplayPostgresDB(tmp_path).create_challenge_template(**template)
    pending.value.queries[0].result_path.write_text('[{"template_id": "abc"}]')
    with pytest.raises(PendingQueries):
        ReplayPostgresDB(tmp_path, is_archive=True).create_challenge_template(**template)


def test_cli_reports_pending_reads(tmp_path):
    result = CliRunner().invoke(challenges.app, ['--replay-dir', str(tmp_path), 'list-templates'])
    assert result.exit_code == challenges.PENDING_EXIT_CODE
    assert 'PENDING read on dev' in result.output


@pytest.mark.parametrize('overrides', [
    {'player_filters': {'max_ip_pitchers': 6}},  # Saved rosters carry no innings, so every team would be rejected
    {'player_filters': {'min_team_defense_if': -1}},
    {'goal_type': 'min_wins'},
    {'goal_type': 'beat_team_record'},
    {'roster_size': 20},
])
def test_unplayable_specs_are_rejected(overrides):
    with pytest.raises(ValueError):
        ChallengeTemplateSpec(**spec(**overrides))


def test_plan_rejects_repeated_slugs():
    with pytest.raises(ValueError):
        ChallengeWeekPlan(challenges=[spec(), spec()])


class FakeDB:
    def __init__(self, cards):
        self.cards = cards

    def fetch_card_list(self, filters):
        return self.cards


def full_pool() -> list[dict]:
    pitchers = {'player_type': 'PITCHER', 'positions_and_defense': {}}
    return (
        [card(i) for i in range(60)]
        + [card(i, positions_list=['STARTER'], **pitchers) for i in range(100, 140)]
        + [card(i, positions_list=['RELIEVER'], **pitchers) for i in range(200, 240)]
    )


def test_checker_drafts_a_legal_roster():
    [result] = ChallengeChecker(FakeDB(full_pool())).check(ChallengeTemplateSpec(**spec(pts_limit=4000)), ['2001'])
    assert result.drafts > 0 and not result.problems
    assert len(result.sample_roster) == 25
    assert ChallengeChecker.roster_cost(result.sample_roster) <= 4000


def test_checker_flags_thin_position_and_ineligible_required_player():
    filters = {'min_year': 1982, 'max_year': 1982, 'max_points_hitters': 200, 'required_players': [{'bref_id': 'star', 'name': 'Star', 'position': 'SS'}]}
    cards = [c for c in full_pool() if c['positions_list'] != ['RELIEVER']] + [card(999, card_id='1982-star-2001', points=700)]
    [result] = ChallengeChecker(FakeDB(cards)).check(ChallengeTemplateSpec(**spec(player_filters=filters)), ['2001'])
    assert any('RP' in p for p in result.problems)
    assert any("Star isn't eligible" in p for p in result.problems)
