"""Offline checks for the yearly recap's stats and API (no DB)."""
from datetime import datetime, timedelta

import pytest
from flask import Flask

from mlb_showdown_bot.api import recap as recap_api
from mlb_showdown_bot.api.events import ClientEventSchema
from mlb_showdown_bot.core.database.recap import BuilderType, GmRecap, RecapBuild, SimSeason, UserRecap, YearlyRecap
from mlb_showdown_bot.core.utils.client_context import EMPTY_CLIENT_CONTEXT

START = datetime(2026, 7, 1, 12)


def build(id: int, player: str = 'a', season: str = '2015', set: str = '2001', day: int = 0, user: str = 'u1',
          team: str | None = None, has_image: bool = True, has_photo: bool = True) -> RecapBuild:
    return RecapBuild(
        id=id, user_id=user, created_on=START + timedelta(days=day), player_key=player, card_key=f'{player}|{season}|{set}',
        name=player.upper(), season=season, set=set, team=team, has_image=has_image, has_photo=has_photo,
        decade=int(season[:3] + '0') if season.isdigit() else None,
    )


def payload(recap: UserRecap) -> dict:
    return recap.payload(YearlyRecap.builders_by_player([recap]), None)


def test_rebuilds_count_as_one_card():
    result = payload(UserRecap(2026, [build(1), build(2), build(3, player='b'), build(4, set='2002')]))
    assert (result['totals']['cards'], result['totals']['builds'], result['totals']['players']) == (3, 4, 2)
    assert result['top_players'][0] | {'name': 'A', 'builds': 3, 'cards': 2} == result['top_players'][0]
    assert result['tier'] == 'full'


def test_short_tier_has_no_builder_type():
    result = payload(UserRecap(2026, [build(1), build(2)]))
    assert result['tier'] == 'short' and result['builder_type'] is None


def test_image_skips_hidden_builds():
    result = payload(UserRecap(2026, [build(1), build(2, has_image=False), build(3, player='b', has_image=False)]))
    assert [card['build_id'] for card in result['featured_cards']] == [1]


def test_cards_with_photos_are_featured_first():
    result = payload(UserRecap(2026, [
        build(1, has_photo=False), build(2, has_photo=False),
        build(3, player='b'), build(4, player='b', has_photo=False),
    ]))
    assert [card['build_id'] for card in result['featured_cards']] == [3, 2]


def test_streak_and_busiest_month():
    result = payload(UserRecap(2026, [build(i, day=day) for i, day in enumerate([0, 0, 1, 2, 10, 40])]))
    assert result['totals']['longest_streak'] == 3
    assert result['totals']['active_days'] == 5
    assert result['busiest_month'] == 7


def test_points_without_scored_cards_and_best_card():
    recap = UserRecap(2026, [build(1), build(2, player='b')])
    assert payload(recap)['best_card'] is None and payload(recap)['average_points'] is None
    for card, points in zip(recap.cards.values(), (100, 301)):
        card.points = points
    assert payload(recap)['best_card']['name'] == 'B'
    assert payload(recap)['average_points'] == 200


def test_percentiles_handle_ties_and_a_lone_user():
    assert YearlyRecap.percentiles({'a': 1, 'b': 5, 'c': 5}) == {'a': 0, 'b': 50, 'c': 50}
    assert YearlyRecap.percentiles({'a': 1}) == {'a': None}


@pytest.mark.parametrize('builds, expected', [
    ([build(i, season=str(2000 + i)) for i in range(5)], 'superfan'),
    ([build(i, player=str(i), team='NYY') for i in range(5)], 'homer'),
    ([build(i, player=str(i), season='1955') for i in range(5)], 'time_traveler'),
    ([build(i, player=str(i % 5)) for i in range(20)], 'perfectionist'),
    ([build(i, player=str(i), set=str(i)) for i in range(7)], 'completionist'),
    ([build(i, player=str(i), season='2026') for i in range(5)], 'season_ticket_holder'),
    ([build(i, player=str(i)) for i in range(5)], 'set_purist'),
    ([build(i, player=str(i), set=str(i % 2)) for i in range(6)], 'all_rounder'),
])
def test_builder_types(builds, expected):
    assert BuilderType.of(UserRecap(2026, builds))['key'] == expected


def test_superfan_needs_half_of_a_players_builds():
    assert YearlyRecap.superfan_builds(1670, 1126) == 1126
    assert YearlyRecap.superfan_builds(1039, 94) is None


def sim(wins: int, losses: int, champion: bool = False, year: int = 2015) -> SimSeason:
    return SimSeason('u1', f'{wins} wins', year, wins, losses, wins > losses, champion)


def test_gm_averages_and_best_season():
    result = GmRecap(teams=2, seasons=[sim(100, 62, champion=True), sim(80, 82), sim(45, 15, year=2020)]).payload()
    assert (result['teams'], result['seasons'], result['championships']) == (2, 3, 1)
    assert result['averages'] == {'wins': 75, 'losses': 53, 'playoff_pct': 67, 'champion_pct': 33}
    assert result['best_season']['year'] == 2020


def test_gm_without_seasons():
    result = GmRecap(teams=1).payload()
    assert result['averages'] is None and result['best_season'] is None


def test_site_wide_gm_averages_count_each_user_once():
    heavy = GmRecap(teams=1, seasons=[sim(62, 100)] * 99)
    result = GmRecap.community([heavy, GmRecap(teams=1, seasons=[sim(100, 62, champion=True)]), GmRecap(teams=3)])
    assert (result['gms'], result['teams'], result['seasons'], result['championships']) == (3, 5, 100, 1)
    assert (result['averages']['wins'], result['averages']['champion_pct']) == (81, 50)
    assert GmRecap.community([]) is None


def test_me_requires_sign_in():
    app = Flask(__name__)
    app.register_blueprint(recap_api.recap_bp, url_prefix='/api')
    assert app.test_client().get('/api/recap/2026/me').status_code == 401


def test_recap_events_are_accepted():
    events = [
        {'event': 'recap_view', 'route': '/recap', 'properties': {'audience': 'full', 'from_home': False, 'extra': 'x'}},
        {'event': 'recap_complete', 'route': '/recap'},
        {'event': 'recap_share', 'route': '/recap', 'properties': {'method': 'copy'}},
    ]
    rows = ClientEventSchema.parse({'events': events}, None, EMPTY_CLIENT_CONTEXT)
    assert [row['event'] for row in rows] == ['recap_view', 'recap_complete', 'recap_share']
    assert rows[0]['properties'] == {'audience': 'full', 'from_home': False}
