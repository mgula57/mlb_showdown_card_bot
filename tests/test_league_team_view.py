"""Offline checks for who may open a league team's roster (`GET /leagues/<id>/teams/<team_id>`).

No database, no network. Run as `python tests/test_league_team_view.py`.
"""

import os
import sys
from pathlib import Path

sys.path.append(str(Path(os.path.dirname(__file__)).parent))

from flask import Flask, g

from mlb_showdown_bot.api import leagues as api
from mlb_showdown_bot.core.league import LeagueSettings

PLAYED, ENTERED, OTHER_LEAGUE, UNRELATED = (f'00000000-0000-0000-0000-00000000000{i}' for i in range(1, 5))
failures: list[str] = []


def check(label: str, passed: bool) -> None:
    print(f"{'PASS' if passed else 'FAIL'}  {label}")
    if not passed:
        failures.append(label)


class FakeDB:
    def __init__(self, visibility: str = 'invite', roster_mode: str = 'bring'):
        self.visibility = visibility
        self.settings = {**LeagueSettings().model_dump(), 'roster_mode': roster_mode, 'pool_source': 'BOT' if roster_mode == 'bring' else 'RELEASE'}

    def __enter__(self): return self
    def __exit__(self, *_): return False

    def get_league(self, league_id):
        return {'league_id': league_id, 'commissioner_user_id': 'user0', 'visibility': self.visibility, 'is_pool_shared': True, 'settings': self.settings}

    def get_league_slots(self, league_id): return [{'slot_id': 'm0', 'user_id': 'user0'}, {'slot_id': 'm1', 'user_id': 'user1'}]
    def get_league_entries(self, league_id): return [{'slot_id': 'm0', 'team_id': ENTERED, 'abbreviation': 'ABC', 'primary_color': None, 'secondary_color': None}]
    def get_league_team_context(self, team_id): return {PLAYED: {'league_id': 'league-1'}, OTHER_LEAGUE: {'league_id': 'league-2'}}.get(team_id)
    def get_teams(self, team_ids): return {i: {'team_id': i, 'is_public': False} for i in team_ids}


app = Flask(__name__)


def view(user_id: str, team_id: str, **league) -> int:
    api.PostgresDB = lambda: FakeDB(**league)
    with app.test_request_context():
        g.user_id = user_id
        return api.get_league_team.__wrapped__('league-1', team_id)[1]


check("a member can open another manager's team", view('user1', PLAYED) == 200)
check("and one entered for the next season", view('user1', ENTERED) == 200)
check("an outsider can't open a private league's team", view('stranger', PLAYED) == 403)
check("anyone can open a public league's team", view('stranger', PLAYED, visibility='public') == 200)
check("but not one that's only entered", view('stranger', ENTERED, visibility='public') == 404)
check("an entry left from before a league drafted stays private", view('user1', ENTERED, roster_mode='draft') == 404)
check("another league's team isn't found", view('user1', OTHER_LEAGUE) == 404)
check("nor is a team in no league", view('user1', UNRELATED) == 404)
check("nor something that isn't a team id", view('user1', 'nope') == 404)

if failures:
    print(f"\n{len(failures)} CHECK(S) FAILED")
    sys.exit(1)
print("\nAll checks passed.")
