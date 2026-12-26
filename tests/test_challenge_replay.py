"""Offline tests for the challenge week plan and the file-backed database (no DB or network)."""

import json
from contextlib import contextmanager

import pytest
from psycopg2 import extras, sql
from typer.testing import CliRunner

from mlb_showdown_bot.cli.commands import challenges
from mlb_showdown_bot.core.database.replay_db import PendingQueries, ReplayCursor, ReplayPostgresDB, SqlRenderer
from mlb_showdown_bot.core.simulation.challenge_generator import ChallengeError, ChallengeGenerator, InstanceResult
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
    {'replaces_abbr': 'any'},
    {'replaces_abbr': 'NYY,BOS'},
    {'replaces_abbr': 'worst_record'},
    {'player_filters': {'max_team_defense_if': 5}},  # Only minimums are checked at launch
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
        self.filters = dict(filters)
        start = (filters['page'] - 1) * filters['limit']
        return self.cards[start:start + filters['limit']]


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


def test_scalar_membership_filter_becomes_a_list():
    assert ChallengeTemplateSpec(**spec(player_filters={'hand': 'R'})).player_filters == {'hand': ['R']}


def test_checker_applies_era_lock_years():
    db = FakeDB(full_pool() + [card(998, year='1990')])
    era_locked = ChallengeTemplateSpec(**spec(player_filters={'era_lock_years': 0}))
    [result] = ChallengeChecker(db).check(era_locked, ['2001'])
    assert (db.filters['min_year'], db.filters['max_year']) == (1982, 1982)
    assert result.pool['C'] == 60


def test_checker_reads_every_page_of_the_pool(monkeypatch):
    monkeypatch.setattr(ChallengeChecker, '_PAGE_SIZE', 50)
    [result] = ChallengeChecker(FakeDB(full_pool())).check(ChallengeTemplateSpec(**spec(pts_limit=4000)), ['2001'])
    assert (result.pool['C'], result.pool['SP'], result.pool['RP']) == (60, 40, 40)


def test_checker_drafts_uncapped_challenge():
    [result] = ChallengeChecker(FakeDB(full_pool())).check(ChallengeTemplateSpec(**spec(pts_limit=None)), ['2001'])
    assert result.drafts > 0 and not result.problems


def test_random_target_is_picked_once(tmp_path, monkeypatch):
    clubs = iter(['NYY', 'BOS'])
    monkeypatch.setattr(ChallengeGenerator, 'resolve_target', lambda self, template: (1982, next(clubs), None))
    template = {**ChallengeTemplateSpec(**spec()).template, 'template_id': 'abc', 'replaces_pool': 'any'}
    statements = set()
    for _ in range(2):
        with pytest.raises(PendingQueries) as pending:
            ChallengeGenerator(ReplayPostgresDB(tmp_path)).create_instance(template)
        statements.add(pending.value.queries[0].sql_path)
    assert len(statements) == 1


def test_prune_count_replays(tmp_path):
    db = ReplayPostgresDB(tmp_path)
    with pytest.raises(PendingQueries) as pending:
        db.prune_expired_challenge_instances()
    pending.value.queries[0].result_path.write_text('[{"instance_id": "a"}, {"instance_id": "b"}]')
    assert db.prune_expired_challenge_instances() == 2


def test_create_week_is_all_or_nothing(tmp_path, monkeypatch):
    events = []

    class FakeTransactionDB:
        @contextmanager
        def transaction(self):
            try:
                yield
                events.append('commit')
            except BaseException:
                events.append('rollback')
                raise

        def close_connection(self):
            pass

    def create(self, db):
        if self.slug == 'second':
            raise ChallengeError('no such club')
        return InstanceResult(instance_id='1', slug=self.slug, year=1982, replaces_abbr='STL')

    monkeypatch.setattr(challenges, '_open_db', lambda env: FakeTransactionDB())
    monkeypatch.setattr(ChallengeTemplateSpec, 'create', create)
    plan = tmp_path / 'week.json'
    plan.write_text(json.dumps({'challenges': [spec(slug='first'), spec(slug='second')]}))
    result = CliRunner().invoke(challenges.app, ['create-week', str(plan)])
    assert result.exit_code == 1 and events == ['rollback'] and 'Generated' not in result.output
