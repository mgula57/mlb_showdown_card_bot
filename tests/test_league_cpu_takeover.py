"""Offline checks for handing a seat to the CPU (`api/leagues.py`): who may, and how its picks run.

No database, no network, no sign-in: the routes run unwrapped from `require_auth` over an in-memory
league, with Realtime and notifications recorded. Run as `python tests/test_league_cpu_takeover.py`.
"""

import contextlib
import io
import os
import sys
import threading
from pathlib import Path

sys.path.append(str(Path(os.path.dirname(__file__)).parent))
sys.path.append(os.path.dirname(__file__))

from flask import Flask, g

from mlb_showdown_bot.api import leagues as api
from mlb_showdown_bot.core.league import LeagueSettings

with contextlib.redirect_stdout(io.StringIO()):
    from test_league_draft import EDITION_A, FakeLeagueDB, build_pool

failures: list[str] = []


def check(label: str, passed: bool, detail: str = '') -> None:
    print(f"{'PASS' if passed else 'FAIL'}  {label}{f' - {detail}' if detail and not passed else ''}")
    if not passed:
        failures.append(label)


class FakeDB(FakeLeagueDB):
    def __init__(self, member_count: int, human_slots: tuple[int, ...]):
        super().__init__(build_pool(), member_count, human_slots)
        for team in self.teams:
            team['is_cpu_controlled'] = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def get_league(self, league_id):
        return {'league_id': 'league-1', 'commissioner_user_id': 'user0', 'status': 'active', 'visibility': 'invite', 'is_pool_shared': True,
                'edition_ids': [EDITION_A], 'settings': LeagueSettings(team_count=len(self.teams)).model_dump()}

    def get_league_members(self, league_id):
        return [dict(t) for t in self.teams]

    def get_league_season(self, league_id, season_number=None):
        return {'season_id': 's1', 'season_number': 1, 'status': self.status, 'seed': 3}

    def set_league_member_cpu_controlled(self, league_id, member_id, enabled):
        team = next(t for t in self.teams if t['member_id'] == member_id)
        changed = team['is_cpu_controlled'] != enabled
        team['is_cpu_controlled'] = enabled
        return changed


events: list[tuple] = []


class FakeNotifier:
    def __init__(self, db):
        pass

    def league_cpu_took_over(self, league, user_id, actor_id):
        events.append(('takeover', user_id, actor_id))

    def league_draft_advanced(self, league, picker_id, on_the_clock):
        events.append(('advanced', on_the_clock and on_the_clock['member_id']))


class FakeBroadcaster:
    def league_draft_changed(self, league_id, season_number):
        events.append(('ping',))


api.Notifier, api.RealtimeBroadcaster = FakeNotifier, FakeBroadcaster
app = Flask(__name__)


def set_cpu(db: FakeDB, user_id: str, member_id: str, enabled) -> int:
    """Call the route as `user_id`; returns the status once any background picks are done."""
    events.clear()
    api.PostgresDB = lambda: db
    with app.test_request_context(method='PUT', json={'enabled': enabled}):
        g.user_id = user_id
        _, status = api.set_member_cpu_control.__wrapped__('league-1', member_id)
    for thread in threading.enumerate():
        if thread.name.startswith('league-draft-'):
            thread.join()
    return status


db = FakeDB(3, human_slots=(0, 1))
check("a member can't hand over someone else's seat", set_cpu(db, 'user1', 'm0', True) == 403 and not db.picks)
check("a CPU team can't be handed over", set_cpu(db, 'user0', 'm2', True) == 400)
check("enabled has to be true or false", set_cpu(db, 'user0', 'm0', 'yes') == 400)
check("an outsider can't", set_cpu(db, 'stranger', 'm0', True) == 403)

check("a member can hand over their own", set_cpu(db, 'user1', 'm1', True) == 200 and db.teams[1]['is_cpu_controlled'])
check("nobody picks while another manager is up", not db.picks and ('ping',) in events)
check("and can take it back", set_cpu(db, 'user1', 'm1', False) == 200 and not db.teams[1]['is_cpu_controlled'])

db = FakeDB(3, human_slots=(0, 1))
db.teams = [db.teams[1], db.teams[0], db.teams[2]]  # USER1 PICKS FIRST
check("the commissioner can hand over anyone's", set_cpu(db, 'user0', 'm1', True) == 200)
check("the CPU picks at once when that seat is on the clock, and stops at the next manager", [p['member_id'] for p in db.picks] == ['m1'])
check("they're told, and the next manager is up", ('takeover', 'user1', 'user0') in events and ('advanced', 'm0') in events, str(events))
check("setting it again does nothing", set_cpu(db, 'user0', 'm1', True) == 200 and not events)

set_cpu(db, 'user0', 'm0', True)
total = 3 * LeagueSettings().roster_size
check("with every manager handed over, the draft finishes in the background", len(db.picks) == total and db.status == 'setup', f"{len(db.picks)} of {total}")
check("draft rooms are pinged as it goes", events.count(('ping',)) > 5, str(events.count(('ping',))))

if failures:
    print(f"\n{len(failures)} CHECK(S) FAILED")
    sys.exit(1)
print("\nAll checks passed.")
