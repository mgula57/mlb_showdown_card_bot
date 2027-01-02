"""Offline checks for the Members tab's team tiles: `LeagueTeamPreviews`, and who gets a preview or a card image.

No database, no network, no rendering. Run as `python tests/test_league_team_previews.py`.
"""

import os
import sys
import threading
from pathlib import Path

sys.path.append(str(Path(os.path.dirname(__file__)).parent))

from flask import Flask, g

from mlb_showdown_bot.api import leagues as api
from mlb_showdown_bot.core.league import LeagueSettings

PLAYED, ENTERED = 'team-played', 'team-entered'
failures: list[str] = []


def check(label: str, passed: bool) -> None:
    print(f"{'PASS' if passed else 'FAIL'}  {label}")
    if not passed:
        failures.append(label)


def slot(card_id: str, position: str, points: int, player_type: str = 'Hitter', bref_id: str | None = None, is_kept: bool = True) -> dict:
    return {'card_id': card_id, 'card_source': 'BOT', 'roster_position': position, 'is_kept': is_kept, 'name': card_id.title(),
            'points': points, 'player_type': player_type, 'bref_id': bref_id or card_id}


ROSTER = [
    slot('ss', 'SS', 500), slot('cf', 'CF', 300), slot('bench', 'BE', 100), slot('twp-h', 'DH', 450, bref_id='twp'),
    slot('twp-p', 'SP1', 400, 'Pitcher', bref_id='twp'), slot('closer', 'CL', 120, 'Pitcher'),
    *(slot(f'filler{i}', 'BE', 0) for i in range(14)),  # A FULL ROSTER
]


class FakeDB:
    season_status = 'regular'
    visibility = 'public'
    roster_size = len(ROSTER)
    saved: dict = {}
    made: dict = {}

    def __enter__(self): return self
    def __exit__(self, *_): return False

    def get_league(self, league_id):
        settings = {**LeagueSettings().model_dump(), 'roster_mode': 'bring', 'pool_source': 'BOT', 'roster_size': self.roster_size,
                    'bench_pts_multiplier': 0.2, 'two_way_pts_multiplier': 0.5}
        return {'league_id': league_id, 'commissioner_user_id': 'user0', 'visibility': self.visibility, 'is_pool_shared': True,
                'settings': settings, 'showdown_set': '2001'}

    def get_league_slots(self, league_id): return [{'slot_id': 's0', 'user_id': 'user1'}]
    def get_league_season(self, league_id, number=None): return {'season_id': 'x', 'status': self.season_status, 'rules': None}
    def get_league_teams(self, season_id): return [{'slot_id': 's0', 'team_id': PLAYED}]
    def get_league_entries(self, league_id): return [{'slot_id': 's0', 'team_id': ENTERED}]
    def get_league_team_context(self, team_id): return {'league_id': 'league-1'} if team_id == PLAYED else None
    def get_league_cards(self, league_id, card_ids): return {card_id: {'from': 'kept'} for card_id in card_ids}
    def get_team_roster_cards(self, team_id): return [(s['card_source'], s['card_id']) for s in ROSTER]
    def fetch_cards_for_roster_slots(self, slots): return {s['card_id']: 'current' for s in slots}
    def get_league_card_images(self, team_ids): return self.saved
    def get_league_card_image_paths(self, card_ids): return {c: p for c, p in self.made.items() if c in card_ids}
    def save_league_card_images(self, images): type(self).saved = {**self.saved, **images}

    def get_league_preview_slots(self, team_ids):
        return [{**s, 'team_id': t, **({} if t == PLAYED else {'is_kept': False, 'name': None, 'points': None, 'bref_id': None, 'player_type': None})}
                for t in team_ids for s in ROSTER]

    def fetch_league_cards(self, pool, card_ids):
        return [{'release_card_id': s['card_id'], **{k: s[k] for k in ('name', 'points', 'player_type', 'bref_id')}} for s in ROSTER if s['card_id'] in card_ids]


class FakeImages:
    rendered: list = []

    def __init__(self, libraries): self.libraries = libraries

    def expected_thumbnail_path(self, card): return f'{self.libraries}-{card}.jpg'

    def thumbnail_path(self, card):
        self.rendered.append((self.libraries, card))
        return 'thumb.jpg'


api.LiveCardImages = FakeImages
api.UserImageLibraries.for_card_build = staticmethod(lambda user_id: user_id)
api.ShowdownPlayerCard = lambda **kept: kept['from']
app = Flask(__name__)


def call(route, user_id: str, *args, **db):
    fake = type('DB', (FakeDB,), db)
    api.PostgresDB = fake
    with app.test_request_context():
        g.user_id = user_id
        response, status = route.__wrapped__('league-1', *args)
        return response.get_json(), status


[preview], _ = call(api.list_team_previews, 'user1')
check("the season's team is previewed", preview['team_id'] == PLAYED)
# TWO-WAY: 400 * 0.5. BENCH: 100 * 0.2
check("points go to the group they're spent on, as the league prices them", preview['points_by_group'] == {'lineup': 1270, 'rotation': 200, 'bullpen': 120})
check("and add up to the team's", preview['points'] == 1590)
check("a two-way player takes one of the three spots", [c['card_id'] for c in preview['top_cards']] == ['ss', 'twp-h', 'cf'])
check("nothing has an image yet", all(c['thumbnail_path'] is None for c in preview['top_cards']))

[entered], _ = call(api.list_team_previews, 'user1', season_status='complete')
check("between seasons it's the entered team, priced from the cards as they are now", entered['team_id'] == ENTERED and entered['points'] == 1590)
check("which visitors don't get", call(api.list_team_previews, 'stranger', season_status='complete')[0] == [])
check("though they see a season's teams", len(call(api.list_team_previews, 'stranger')[0]) == 1)


def status(user_id: str, *args, **db) -> int:
    return call(api.league_team_card_thumbnail, user_id, *args, **db)[1]


check("a top card renders in its manager's images, from the card the season kept",
      status('stranger', PLAYED, 'ss') == 200 and FakeImages.rendered == [('user1', 'kept')])
check("an entered one from the card as it is now", status('user1', ENTERED, 'ss', season_status='complete') == 200 and FakeImages.rendered[-1] == ('user1', 'current'))
check("but not for a visitor", status('stranger', ENTERED, 'ss', season_status='complete') == 404)
check("other cards on the team don't render", status('user1', PLAYED, 'closer') == 404)
check("nor does a team that isn't full yet", status('user1', PLAYED, 'ss', roster_size=25) == 404)
rendered = len(FakeImages.rendered)
check("one with an image isn't rendered again", status('user1', PLAYED, 'ss', saved={(PLAYED, 'ss'): 'old.jpg'}) == 200 and len(FakeImages.rendered) == rendered)

made = {'ss': {'user1-kept.jpg', 'user9-kept.jpg'}, 'cf': {'user9-kept.jpg'}, 'twp-h': {'user1-older.jpg'}}
[preview], _ = call(api.list_team_previews, 'user1', made=made)
images = {c['card_id']: c['thumbnail_path'] for c in preview['top_cards']}
check("an image made for another team with the same card and libraries is used right away", images['ss'] == 'user1-kept.jpg')
check("and kept for this team", api.PostgresDB.saved == {(PLAYED, 'ss'): 'user1-kept.jpg'})
check("but not one from other libraries, or from before the card changed", images['cf'] is None and images['twp-h'] is None)
[preview], _ = call(api.list_team_previews, 'user1', made=made, roster_size=25)
check("nor for a team that isn't full yet", all(c['thumbnail_path'] is None for c in preview['top_cards']))


def prepare(**db) -> tuple[list, dict]:
    """What getting a league's images ready renders and saves. Outside a request, like the background thread."""
    api.PostgresDB = type('DB', (FakeDB,), {'saved': {}, **db})
    before = len(FakeImages.rendered)
    api._TopCardImages.render_missing('league-1')
    return FakeImages.rendered[before:], api.PostgresDB.saved


rendered, saved = prepare()
check("getting images ready renders every top card and keeps them", len(rendered) == 3 and set(saved) == {(PLAYED, c) for c in ('ss', 'twp-h', 'cf')})
rendered, saved = prepare(season_status='complete')
check("including for teams entered for the next season", set(saved) == {(ENTERED, c) for c in ('ss', 'twp-h', 'cf')} and rendered[0] == ('user1', 'current'))
rendered, saved = prepare(made=made)
check("but not ones already made", len(rendered) == 2 and saved[(PLAYED, 'ss')] == 'user1-kept.jpg')
check("nor for a team that isn't full yet", prepare(roster_size=25) == ([], {}))


class OneBadCard(FakeImages):
    def thumbnail_path(self, card):
        if not self.rendered[broken_from:]:
            self.rendered.append('failed')
            raise RuntimeError('this failure is part of the check')
        return super().thumbnail_path(card)


broken_from = len(FakeImages.rendered)
api.LiveCardImages = OneBadCard
check("a card that fails doesn't stop the rest", len(prepare()[1]) == 2)
api.LiveCardImages = FakeImages

asked: list = []
api._TopCardImages.render_missing = staticmethod(lambda league_id: (asked.append(league_id), api._TopCardImages.prepare('b') if league_id == 'a' else None))
api._TopCardImages.prepare('a')
for thread in threading.enumerate():
    if thread.name == 'league-card-images':
        thread.join(5)
check("a league added while another is being done gets its turn, and the line ends", asked == ['a', 'b'] and not api._TopCardImages._is_running)

if failures:
    print(f"\n{len(failures)} CHECK(S) FAILED")
    sys.exit(1)
print("\nAll checks passed.")
