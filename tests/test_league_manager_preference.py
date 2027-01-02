"""Offline checks for how a league manager has the sim run their team: saving it, who sees it, and each sim using it.

No database, no network, no sign-in. Run as `python tests/test_league_manager_preference.py`.
"""

import os
import sys
from pathlib import Path

sys.path.append(str(Path(os.path.dirname(__file__)).parent))

from flask import Flask, g

from mlb_showdown_bot.api import leagues as api
from mlb_showdown_bot.core.league import LeagueSeasonRunner, LeagueSettings, season as season_module
from mlb_showdown_bot.core.simulation.models import ManagerPreference

NEUTRAL = ManagerPreference().model_dump()
AGGRESSIVE = {**NEUTRAL, 'steal_aggression': 5}
failures: list[str] = []


def check(label: str, passed: bool, detail='') -> None:
    print(f"{'PASS' if passed else 'FAIL'}  {label}{f' - {detail}' if detail and not passed else ''}")
    if not passed:
        failures.append(label)


class FakeDB:
    """Slots s0 (commissioner), s1, and s2, a CPU team. Mid-season, with games being simmed."""

    def __init__(self):
        self.slots = {f's{i}': {'slot_id': f's{i}', 'user_id': user_id, 'display_name': f's{i}', 'manager_preference': None}
                      for i, user_id in enumerate(['user0', 'user1', None])}
        self.season = {'season_id': 'season-1', 'season_number': 1, 'status': 'regular', 'job_status': 'running', 'config': {}}

    def __enter__(self): return self
    def __exit__(self, *_): return False

    def get_league(self, league_id):
        return {'league_id': 'league-1', 'name': 'L', 'status': 'active', 'commissioner_user_id': 'user0', 'co_commissioner_user_ids': [],
                'visibility': 'public', 'is_pool_shared': True, 'settings': LeagueSettings(team_count=4).model_dump()}

    def get_league_slots(self, league_id): return [dict(slot) for slot in self.slots.values()]
    def get_league_season(self, league_id, season_number=None): return dict(self.season)
    def get_league_teams(self, season_id): return [{'slot_id': slot_id, 'team_id': f'team-{slot_id}'} for slot_id in self.slots]

    def set_league_slot_manager_preference(self, slot_id, user_id, manager_preference):
        self.slots[slot_id]['manager_preference'] = manager_preference
        return self.slots[slot_id]['user_id'] == user_id


app = Flask(__name__)
db = FakeDB()
api.PostgresDB = lambda *a, **k: db


def payload_for(context, _db) -> dict:
    """Only the slots, from the real payload's own code."""
    return {'slots': real_payload(context, db, None)['slots']}


real_payload = api._LeagueContext._payload
for name, value in {'get_league_season_names': [], 'get_league_entries': [], 'get_league_join_requests': [], 'count_unread_league_chat': 0}.items():
    setattr(db, name, lambda *a, _value=value, **k: _value)
api._LeagueContext.payload = payload_for


def save(user_id: str, slot_id: str, body: dict) -> tuple[int, dict]:
    with app.test_request_context(json=body):
        g.user_id = user_id
        response, status = api.set_slot_manager_preference.__wrapped__('league-1', slot_id)
        return status, response.get_json()


def seen_by(user_id) -> dict:
    with app.test_request_context():
        g.user_id = user_id
        return {slot['slot_id']: slot['manager_preference'] for slot in api._LeagueContext.load_for_viewer(db, 'league-1').payload(db)['slots']}


status, payload = save('user1', 's1', {'manager': AGGRESSIVE})
check("a manager can set theirs, even while games are simmed", status == 200 and db.slots['s1']['manager_preference'] == AGGRESSIVE, payload)
check("and sees it", seen_by('user1')['s1'] == AGGRESSIVE)
check("the commissioner doesn't", seen_by('user0')['s1'] is None)
check("nor does someone signed out", seen_by(None)['s1'] is None)

for user_id, slot_id, whose in (('user0', 's1', "another manager's"), ('user0', 's2', "a CPU team's"), ('stranger', 's1', "one from outside the league")):
    check(f"nobody can set {whose}", save(user_id, slot_id, {'manager': NEUTRAL})[0] == 403)
check("a level outside 1-5 is rejected", save('user1', 's1', {'manager': {**NEUTRAL, 'bullpen_hook': 9}})[0] == 400)
check("so is leaving it out", save('user1', 's1', {})[0] == 400)
check("none of which changed anything", db.slots['s1']['manager_preference'] == AGGRESSIVE)

built: dict = {}
season_module.SimTeam = type('StubSimTeam', (), {'from_builder_team': staticmethod(lambda name_override, manager, **_: built.update({name_override: manager}))})


class StubRunner(LeagueSeasonRunner):
    def _frozen_cards(self): return {}
    def _team_leagues(self, state): return dict.fromkeys(state['team_keys'], 'L')
    def _restore_team(self, team, saved): pass


def managers_in_next_sim() -> dict:
    keys = {'AAA': 'team-s0', 'BBB': 'team-s1', 'CPU': 'team-s2'}
    roster = type('Roster', (), {'roster': []})
    StubRunner(db, db.get_league('league-1'), db.season)._sim_teams(
        {'team_keys': keys, 'teams': dict.fromkeys(keys), 'year': '2026'}, dict.fromkeys(keys.values(), roster))
    return dict(built)


check("the sim runs only that team their way", managers_in_next_sim() == {'AAA': None, 'BBB': ManagerPreference(**AGGRESSIVE), 'CPU': None}, built)
save('user1', 's1', {'manager': NEUTRAL})
check("going back to neutral clears it, and the next sim picks that up", db.slots['s1']['manager_preference'] is None and managers_in_next_sim()['BBB'] is None)

if failures:
    print(f"\n{len(failures)} CHECK(S) FAILED")
    sys.exit(1)
print("\nAll checks passed.")
