"""Offline checks for managers getting ready before a season (`core/league/readiness.py` and its routes).

No database, no network, no sign-in: the routes run unwrapped from `require_auth` over an in-memory league that
works out `is_ready` the way `PostgresDB` does. Run as `python tests/test_league_readiness.py`.
"""

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.append(str(Path(os.path.dirname(__file__)).parent))

from flask import Flask, g

from mlb_showdown_bot.api import leagues as api
from mlb_showdown_bot.core.league import LeagueSeasonRunner, LeagueSettings, readiness

failures: list[str] = []
events: list[tuple] = []


def check(label: str, passed: bool, detail='') -> None:
    print(f"{'PASS' if passed else 'FAIL'}  {label}{f' - {detail}' if detail and not passed else ''}")
    if not passed:
        failures.append(label)


class FakeDB:
    """Slots s0 (commissioner), s1, and s2, a CPU team."""

    def __init__(self):
        self.users = {'s0': 'user0', 's1': 'user1', 's2': None}
        self.ready_at: set[str] = set()
        self.season = {'season_id': 'season-1', 'season_number': 1, 'status': 'setup', 'ready_by': None}
        self.holes: set[str] = set()

    def __enter__(self): return self
    def __exit__(self, *_): return False

    def get_league(self, league_id):
        return {'league_id': 'league-1', 'name': 'L', 'commissioner_user_id': 'user0', 'co_commissioner_user_ids': [], 'settings': LeagueSettings(team_count=4).model_dump()}

    def get_league_slots(self, league_id):
        return [{'slot_id': slot_id, 'user_id': user_id, 'display_name': slot_id} for slot_id, user_id in self.users.items()]

    def get_league_season(self, league_id, season_number=None): return dict(self.season)

    def get_league_teams(self, season_id):
        ready_by = self.season['ready_by']
        is_past = ready_by is not None and ready_by <= datetime.now(timezone.utc)
        return [{'slot_id': slot_id, 'team_id': slot_id, 'user_id': user_id, 'is_ready': user_id is None or slot_id in self.ready_at or is_past}
                for slot_id, user_id in self.users.items()]

    def get_team(self, team_id, user_id): return {'team_id': team_id}

    def set_league_team_ready(self, season_id, slot_id, is_ready):
        (self.ready_at.add if is_ready else self.ready_at.discard)(slot_id)
        return self.season['status'] == 'setup'

    def set_league_season_ready_by(self, season_id, ready_by):
        self.season['ready_by'] = ready_by
        return True


class FakeNotifier:
    def __init__(self, db): pass
    def league_all_ready(self, league, actor_id): events.append(('all_ready', actor_id))
    def league_lineups_due(self, league, teams, actor_id): events.append(('due', [t['slot_id'] for t in teams if not t['is_ready']]))


app = Flask(__name__)
db = FakeDB()
api.PostgresDB = lambda *a, **k: db
api.Notifier = FakeNotifier
readiness.BuilderTeam = SimpleNamespace(from_db_row=lambda row: row['team_id'])
LeagueSeasonRunner.roster_problems = staticmethod(lambda team_id: [f'{team_id} has no SS'] if team_id in db.holes else [])


def call(route, user_id, body, *args):
    with app.test_request_context(json=body):
        g.user_id = user_id
        response, status = route.__wrapped__('league-1', 1, *args)
        return status, response.get_json()


def ready(user_id, slot_id, is_ready=True): return call(api.set_team_ready, user_id, {'ready': is_ready}, slot_id)
def due(user_id, value): return call(api.set_season_ready_by, user_id, {'ready_by': value})
def ready_slots(payload): return {team['slot_id'] for team in payload['teams'] if team['is_ready']}


now = datetime.now(timezone.utc)

status, payload = ready('user1', 's1')
check('a manager gets ready, and the CPU already is', status == 200 and ready_slots(payload) == {'s1', 's2'}, payload)
check('nobody hears until everyone is', events == [])
check("not for someone else's team", ready('user1', 's0')[0] == 403 and ready('user0', 's1')[0] == 403)
check('not by someone outside the league', ready('stranger', 's0')[0] == 403)
check('ready has to be true or false', ready('user1', 's1', 'yes')[0] == 400)
check('they can take it back', ready_slots(ready('user1', 's1', False)[1]) == {'s2'})

db.holes = {'s1'}
status, payload = ready('user1', 's1')
check("a lineup with a hole isn't ready", status == 400 and 'no SS' in payload['error'] and not db.ready_at, payload)
db.holes = set()

ready('user0', 's0')
ready('user1', 's1')
check('the last one ready tells the commissioner', events == [('all_ready', 'user1')], events)
ready('user1', 's1')
check('only once', len(events) == 1, events)
ready('user1', 's1', False)
events.clear()

check('only the commissioner sets a deadline', due('user1', (now + timedelta(days=1)).isoformat())[0] == 403)
check('not one in the past', due('user0', (now - timedelta(hours=1)).isoformat())[0] == 400)
check('not one without a time zone', due('user0', '2099-01-01T20:00')[0] == 400)
check('not nonsense', due('user0', 'soon')[0] == 400)
status, payload = due('user0', '2099-01-01T20:00:00.000Z')
check("a browser's ISO time works", status == 200 and payload['season']['ready_by'].startswith('2099-01-01T20:00'), payload)
check("only teams that aren't ready hear about it", events == [('due', ['s1'])], events)
check('a deadline ahead readies nobody', ready_slots(payload) == {'s0', 's2'})

db.season['ready_by'] = now - timedelta(minutes=1)
check('once it passes, everyone is ready', ready_slots({'teams': db.get_league_teams('')}) == {'s0', 's1', 's2'})
check("and can't take it back", ready('user0', 's0', False)[0] == 400)
events.clear()
status, payload = due('user0', None)
check('without the deadline, only those who said so are', status == 200 and ready_slots(payload) == {'s0', 's2'} and events == [], payload)

db.season['status'] = 'regular'
check('not once the season starts', ready('user1', 's1')[0] == 400 and due('user0', '2099-01-01T20:00:00Z')[0] == 400)

print(f"\n{len(failures)} failure(s)" if failures else '\nAll passed')
sys.exit(1 if failures else 0)
