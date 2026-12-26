"""Offline checks for fictional players (`core/card/fictional`).

No database, no network: every outside source raises if a build reaches it. Run as `python tests/test_fictional_players.py`.

  1. REGISTRY - files load, logos are usable, and search finds players by name, universe and year.
  2. CARD - every season builds on every set, marked fictional, through the same entry point as the website.
  3. REQUESTS - unsupported options get a message for the user, and real players aren't picked up.
  4. IMAGES - custom colors and logos are used, and the Drive file naming matches.
"""

import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

sys.path.append(str(Path(os.path.dirname(__file__)).parent))

from PIL import Image

from mlb_showdown_bot.core.card import card_generation
from mlb_showdown_bot.core.card.fictional import FictionalPlayerRegistry, models
from mlb_showdown_bot.core.card.images import AutoImageFile
from mlb_showdown_bot.core.card.two_way_image import TwoWayCardImage
from mlb_showdown_bot.core.card.sets import Set
from mlb_showdown_bot.core.card.showdown_player_card import ShowdownPlayerCard
from mlb_showdown_bot.core.shared.team import Team

PABLO = 'fict_pablo_sanchez'
OUTSIDE_SOURCES = ['PostgresDB', 'BaseballReferenceScraper', 'MLBStatsAPI_V2', 'FangraphsAPIClient', 'StatcastAPIClient']


@contextmanager
def outside_sources_blocked():
    """Yields the mocks for every outside source. They raise, and the test can assert none was called
    (a raise alone could be swallowed by generate_card's own error handling)."""
    patches = {name: patch.object(card_generation, name, side_effect=AssertionError(f'{name} was used')) for name in OUTSIDE_SOURCES}
    mocks = {name: p.start() for name, p in patches.items()}
    try:
        yield mocks
    finally:
        for p in patches.values():
            p.stop()


def build(**overrides) -> dict:
    """A build with the same inputs the Custom Card Builder sends."""
    inputs = dict(
        name='Pablo Sanchez', player_id=PABLO, year='1997', set='2001', datasource='BREF', stats_period_type='REGULAR', league='MLB',
        edition='NONE', expansion='BS', show_historical_points=True, season_trend_date_aggregation='WEEK', era='DYNAMIC', two_way=False,
    ) | overrides
    with outside_sources_blocked() as mocks:
        payload = card_generation.generate_card(**inputs)
        used = [name for name, mock in mocks.items() if mock.called]
        assert not used, f'Reached {used}'
    return payload


def test_registry():
    registry = FictionalPlayerRegistry.load()
    assert PABLO in registry.players
    for team in registry.teams.values():
        for path in {team.logo_path(), team.logo_path(is_alternate=True)} - {None}:
            with Image.open(path) as logo:
                assert logo.width == logo.height, f'{path} must be square'
                assert logo.mode == 'RGBA', f'{path} needs a transparent background'

    def found(query: str) -> list[str]:
        return [row['player_id'] for row in registry.search(query)]
    for query in ['pablo', 'Pablo Sanchez', 'sanch', 'backyard', 'pablo 1997']:
        assert PABLO in found(query), query
    for query in ['1997', 'pablo 2001', 'judge', 'career', 'ablo']:
        assert PABLO not in found(query), query

    # A TWO-WAY SEASON IS A HITTER AND A PITCHER ROW, WHICH THE BUILDER MERGES INTO ONE TWO-WAY ROW
    assert sorted(row['player_type_override'] for row in registry.search('pablo 1997')) == ['(hitter)', '(pitcher)']


def test_every_season_builds_on_every_set():
    registry = FictionalPlayerRegistry.load()
    for player in registry.players.values():
        for year, season in player.seasons.items():
            for set in Set:
                # AUTO BUILDS THE FIRST LISTED ROLE
                types = [None] + [role.upper() for role in season.roles]
                for type in types:
                    payload = build(name=player.name, player_id=player.id, year=year, set=set.value, player_type_override=type)
                    assert payload['error'] is None, (player.id, set, type, payload['error'])
                    card = ShowdownPlayerCard(**payload['card'])
                    assert card.player_type.value == (type.title() if type else season.roles[0]), (set, type)
                    assert (card.name, card.bref_id, card.mlb_id) == (player.name, player.id, None)
                    assert card.points > 0 and card.positions_and_defense
                    assert card.fictional.universe == player.universe, 'Marker should survive the JSON round trip'
                    assert card.rebuilt().fictional == card.fictional
                    assert card.accolades == [a.upper() for a in season.accolades] if season.accolades else True
                    if type:
                        print(f'{player.name} {year} {set.value} {type}: {card.chart.command_outs_concat} {card.points} PTS, {card.positions_and_defense_string}, IP {card.ip}, speed {card.speed.speed}')

                if season.is_two_way and set in TwoWayCardImage.SUPPORTED_SETS:
                    payload = build(name=player.name, player_id=player.id, year=year, set=set.value, two_way=True)
                    assert payload['error'] is None, (player.id, set, 'two-way', payload['error'])
                    card = ShowdownPlayerCard(**payload['card'])
                    assert card.is_hitter and card.two_way.is_pitcher and card.two_way.fictional == card.fictional
                    assert card.total_points == card.points + card.two_way.points
                    for framed_set, framing in card.fictional.two_way_photo_framing.items():
                        assert Set(framed_set) and Set(framing), 'Framing names real sets'
                    print(f'{player.name} {year} {set.value} TWO-WAY: {card.total_points} PTS')


def test_unsupported_requests():
    cases = [
        dict(stats_period_type='POST'), dict(stats_period_type='DATES', start_date='1997-04-01', end_date='1997-05-01'),
        dict(stats_period_type='SPLIT', split='First Half'), dict(league='MILB'), dict(edition='WBC'), dict(year='2001'), dict(year='CAREER'),
        dict(team_override='NYM'), dict(player_id='fict_nobody'),
    ]
    for overrides in cases:
        payload = build(**overrides)
        assert payload['card'] is None, overrides
        assert 'ictional' in payload['error_for_user'] or 'Pablo Sanchez only' in payload['error_for_user'], (overrides, payload['error_for_user'])

    # A ROLE THE SEASON DOESN'T HAVE
    registry = FictionalPlayerRegistry.load()
    hitter_only = registry.players[PABLO].model_copy(deep=True)
    hitter_only.seasons['1997'].pitching = None
    for overrides in [dict(two_way=True), dict(player_type_override='PITCHER'), dict(name=f'{PABLO} (Pitcher)')]:
        try:
            registry.stats_for_request(hitter_only, dict(name=PABLO, year='1997') | overrides)
            raise RuntimeError(f'Accepted {overrides}')
        except Exception as e:
            assert 'only has a hitter card' in str(e), (overrides, e)


def test_who_counts_as_fictional():
    registry = FictionalPlayerRegistry.load()
    assert registry.find_requested({'name': 'pablo sanchez', 'year': '1997'}).id == PABLO
    assert registry.find_requested({'name': f'{PABLO} (Pitcher)', 'year': '1997'}).id == PABLO, "A two-way build's side"
    for real in [
        {'name': 'Pablo Sanchez', 'year': '2026'}, {'name': 'Pablo Sanchez', 'year': '1997', 'league': 'MILB'},
        {'name': 'judgeaa01', 'player_id': 'judgeaa01', 'year': '2024'}, {'name': 592450, 'player_id': 592450, 'year': '2026'},
    ]:
        assert registry.find_requested(real) is None, real


def test_images():
    file = AutoImageFile.from_file_name(f'CUT-1997-Sanchez-({PABLO})-(MLB).png')
    assert (file.player_id, file.year, file.team_id) == (PABLO, '1997', 'MLB')

    card = ShowdownPlayerCard(**build()['card'])
    team = card.fictional.team
    assert card._team_color_rgbs() == team.color()
    assert card._team_color_rgbs(is_secondary_color=True) == team.color(is_secondary=True)

    # CUSTOM LOGO, FROM A STAND-IN FOLDER SO THE CHECK DOESN'T DEPEND ON WHICH LOGOS ARE ADDED
    with tempfile.TemporaryDirectory() as folder:
        logos = Path(folder) / 'team_logos'
        logos.mkdir()
        with patch.object(models, '__file__', str(Path(folder) / 'models.py')):
            assert card._team_logo_path('MLB').endswith('card/team_logos/MLB.png'), 'No file falls back to the MLB logo'
            Image.new('RGBA', (1000, 1000), (0, 255, 0, 255)).save(logos / f'{team.logo}.png')
            assert card._team_logo_path('MLB') == card._team_logo_path('MLB-A') == str(logos / f'{team.logo}.png')
            assert card._team_logo_image(ignore_dynamic_elements=True)[0].convert('RGB').getpixel((60, 60)) == (0, 255, 0)
            assert card._team_logo_path('CCC').endswith('card/team_logos/CCC.png'), 'Edition logos are unchanged'

            # 2000/2001 BACKGROUND: THE CLUB'S OWN PLACEMENT, ELSE PLACED LIKE A STANDARD CLUB
            for set, placement in [(Set._2000, None), (Set._2001, team.background_logo.get('2001'))]:
                logo, location = card.team_logo_for_background(set_override=set)
                standard = Team.SEA.background_logo_size(year=1997, set=set.value)
                expected_size = (placement.size, placement.size) if placement and placement.size else standard
                expected_location = Team.standard_background_logo_paste_location(set=set.value, logo_size=expected_size, image_size=set.card_size)
                if placement:
                    expected_location = (expected_location[0] + placement.offset[0], expected_location[1] + placement.offset[1])
                assert location == expected_location, (set, location, expected_location)
            card.image.hide_team_logo = True
            assert card._team_logo_path('MLB').endswith('card/team_logos/MLB.png')

    # A LOGO NAME FROM REQUEST JSON CAN'T LEAVE THE FOLDER
    try:
        ShowdownPlayerCard(**(build()['card'] | {'fictional': {'universe': 'x', 'team': team.model_dump() | {'logo': '../../secret'}}}))
        raise RuntimeError('Accepted a path as a logo name')
    except ValueError:
        pass


if __name__ == '__main__':
    test_registry()
    test_every_season_builds_on_every_set()
    test_unsupported_requests()
    test_who_counts_as_fictional()
    test_images()
    print('ALL PASSED')
