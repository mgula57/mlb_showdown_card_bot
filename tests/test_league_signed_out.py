"""Offline checks for reading a league signed out (`api/leagues.py`): which ones open, that a visitor is nobody's
manager, that account ids stay out of what they get, and that nothing but reading is allowed.

Requests go through the real routes and `require_auth`, over the in-memory league of `test_league_cpu_takeover`.
Run as `python tests/test_league_signed_out.py`.
"""

import contextlib
import io
import os
import sys
from pathlib import Path

sys.path.append(str(Path(os.path.dirname(__file__)).parent))
sys.path.append(os.path.dirname(__file__))

import jwt
from flask import Flask

os.environ['SUPABASE_JWT_SECRET'] = 'a-secret-only-for-these-checks-32b'

with contextlib.redirect_stdout(io.StringIO()):
    from test_league_cpu_takeover import FakeDB

from mlb_showdown_bot.api import leagues as api
from mlb_showdown_bot.api.utils.signed_out_payload import SignedOutPayload

failures: list[str] = []


def check(label: str, passed: bool, detail: str = '') -> None:
    print(f"{'PASS' if passed else 'FAIL'}  {label}{f' - {detail}' if detail and not passed else ''}")
    if not passed:
        failures.append(label)


db = FakeDB(4, (0, 1))  # TWO MANAGERS AND TWO CPU TEAMS
db.cos = ['user1']
for team in db.teams:
    if team['user_id']:
        team['avatar_url'] = f"https://x.supabase.co/storage/v1/object/public/avatars/{team['user_id']}/avatar"
api.PostgresDB = lambda: db

app = Flask('test')
app.register_blueprint(api.leagues_bp, url_prefix='/api')
client = app.test_client()


def signed_in(user_id: str) -> dict:
    return {'Authorization': f"Bearer {jwt.encode({'sub': user_id, 'aud': 'authenticated'}, os.environ['SUPABASE_JWT_SECRET'], algorithm='HS256')}"}


LEAGUE = '/api/leagues/league-1'

for visibility, status in (('public', 200), ('viewable', 200), ('invite', 401)):
    db.visibility = visibility
    response = client.get(LEAGUE)
    check(f"a league set to {visibility} answers a signed-out visitor with {status}", response.status_code == status, response.get_data(as_text=True)[:300])
check("one that's members only asks them to sign in", 'Sign in' in response.get_json().get('error', ''))
check("and still refuses someone signed in who isn't a member", client.get(LEAGUE, headers=signed_in('stranger')).status_code == 403)

db.visibility = 'viewable'
state = client.get(LEAGUE).get_json()
member = client.get(LEAGUE, headers=signed_in('user0')).get_json()
check("a visitor doesn't manage the CPU's teams", state['my_slot_ids'] == [] and not state['is_commissioner'] and not state['is_head_commissioner'], str(state['my_slot_ids']))
check("and doesn't get the join code", state['league']['join_code'] is None)

text = client.get(LEAGUE).get_data(as_text=True)
check("no account id or photo reaches them", 'user0' not in text and 'user1' not in text and 'avatars' not in text)
ids = {slot['slot_id']: slot['user_id'] for slot in state['slots']}
member_ids = {slot['slot_id']: slot['user_id'] for slot in member['slots']}
check("the CPU's teams still look like the CPU's", {s for s, u in ids.items() if u is None} == {s for s, u in member_ids.items() if u is None} and None in ids.values())
commissioner_slot = next(s for s, u in member_ids.items() if u == 'user0')
check("the commissioner can still be told apart", state['league']['commissioner_user_id'] == ids[commissioner_slot] and len({u for u in ids.values() if u}) == 2)
check("co-commissioners too", state['league']['co_commissioner_user_ids'] == [ids[next(s for s, u in member_ids.items() if u == 'user1')]])
check("members still get the real ids", member['league']['commissioner_user_id'] == 'user0' and len(member['my_slot_ids']) == 1)
check("a person's stand-in differs between leagues", SignedOutPayload('a').stand_in('user0') != SignedOutPayload('b').stand_in('user0'))

expired = {'Authorization': f"Bearer {jwt.encode({'sub': 'user0', 'aud': 'authenticated', 'exp': 1}, os.environ['SUPABASE_JWT_SECRET'], algorithm='HS256')}"}
check("an expired session is refused, not shown a visitor's view", client.get(LEAGUE, headers=expired).status_code == 401)

# EVERY ROUTE: THE READ-ONLY ONES A VISITOR CAN USE, AND NOTHING ELSE
OPEN = {
    'list_public_leagues', 'get_league', 'get_league_team', 'list_team_previews', 'league_team_card_thumbnail', 'get_draft', 'get_season', 'list_season_games', 'get_season_game',
    'league_history', 'league_history_standings', 'league_history_totals', 'league_player', 'league_card_image', 'list_player_games', 'get_team_report',
}
PARAMS = {'league_id': 'league-1', 'season_number': 1, 'game_index': 0, 'slot_id': 's', 'team_id': 't', 'card_id': 'c', 'user_id': 'u', 'code': 'x'}
db.visibility = 'invite'  # OPEN ROUTES ANSWER "SIGN IN TO SEE THIS LEAGUE", THE REST STOP AT THE MISSING TOKEN
opened = set()
listed_for = []
db.list_public_leagues = lambda user_id, limit: listed_for.append(user_id) or [{'league_id': 'league-1', 'name': 'L', 'commissioner_user_id': 'user0', 'settings': {}}]
urls = app.url_map.bind('localhost')
for rule in app.url_map.iter_rules():
    if not rule.endpoint.startswith('leagues.'):
        continue
    method = next(iter(rule.methods - {'HEAD', 'OPTIONS'}))
    response = client.open(urls.build(rule.endpoint, {k: PARAMS[k] for k in rule.arguments}, method=method), method=method, json={} if method != 'GET' else None)
    if rule.endpoint == 'leagues.list_public_leagues':  # NOT ABOUT ONE LEAGUE, SO IT ANSWERS
        opened.add('list_public_leagues')
        check("the public list opens signed out, without account ids", response.status_code == 200 and listed_for == [None] and 'user0' not in response.get_data(as_text=True))
        continue
    if response.status_code != 401:
        check(f"{rule.endpoint} refuses a signed-out visitor to a members-only league", False, str(response.status_code))
    if 'Missing Authorization' not in response.get_json()['error']:
        opened.add(rule.endpoint.removeprefix('leagues.'))
check("only the read-only routes are open to visitors", opened == OPEN, str(opened ^ OPEN))


# CARD IMAGES: ONES ALREADY MADE, NEVER A NEW ONE
class FakeImages:
    stored: set = set()
    rendered = 0

    def __init__(self, libraries):
        self.owner = libraries

    def stored_path(self, card):
        return f'{self.owner}.webp' if self.owner in self.stored else None

    def image_json(self, card):
        FakeImages.rendered += 1
        return {'storage_path': 'new.webp'}

    def thumbnail_path(self, card):
        FakeImages.rendered += 1
        return 'new.webp'


class FakeLibraries:
    @staticmethod
    def for_card_build(user_id):
        return user_id or 'bot'


api.LiveCardImages, api.UserImageLibraries, api.ShowdownPlayerCard = FakeImages, FakeLibraries, lambda **card: card
db.get_league_card = lambda league_id, card_id: {'name': 'Card'}
db.visibility = 'public'
IMAGE = f'{LEAGUE}/cards/c1/image'
check("a card nobody has rendered asks a visitor to sign in", client.get(IMAGE).status_code == 401 and FakeImages.rendered == 0)
FakeImages.stored = {'user0'}
check("one made with the commissioner's images is shown", client.get(IMAGE).get_json() == {'storage_path': 'user0.webp'})
FakeImages.stored = {'user0', 'bot'}
check("the bot's own comes first", client.get(IMAGE).get_json() == {'storage_path': 'bot.webp'} and FakeImages.rendered == 0)
check("someone signed in still gets a new one rendered", client.get(IMAGE, headers=signed_in('stranger')).get_json() == {'storage_path': 'new.webp'} and FakeImages.rendered == 1)


class FakePreviews:
    made = None

    def top_card(self, team_id, card_id):
        return {'card_id': card_id, 'thumbnail_path': self.made}


api._LeagueContext.team_previews = lambda self, db, shows_entered: (FakePreviews(), {'t1': 'user0'})
THUMBNAIL = f'{LEAGUE}/teams/t1/cards/c1/thumbnail'
check("a tile's card that isn't made isn't rendered for a visitor", client.get(THUMBNAIL).status_code == 401 and FakeImages.rendered == 1)
FakePreviews.made = 'made.webp'
check("one that's made is shown", client.get(THUMBNAIL).get_json() == {'thumbnail_path': 'made.webp'})

if failures:
    print(f"\n{len(failures)} CHECK(S) FAILED")
    sys.exit(1)
print("\nAll checks passed.")
