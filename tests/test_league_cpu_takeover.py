"""Offline checks for changing who runs a team (`api/leagues.py`): handing it to the CPU or to someone else in
the league, one person managing several, and co-commissioners.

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
            team.update(is_cpu_controlled=False, avatar_url=None)
            team.setdefault('name', team['display_name'])
        self.is_simming = False
        self.head, self.cos, self.league_status = 'user0', [], 'active'
        self.visibility = 'invite'
        self.added = []
        self.invites = {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def get_league(self, league_id):
        return {'league_id': 'league-1', 'name': 'L', 'showdown_set': '2001', 'requires_approval': False, 'primary_color': None, 'secondary_color': None, 'logo_url': None, 'commissioner_user_id': self.head, 'co_commissioner_user_ids': list(self.cos), 'status': self.league_status, 'visibility': self.visibility, 'is_pool_shared': True,
                'edition_ids': [EDITION_A], 'settings': LeagueSettings(team_count=len(self.teams)).model_dump()}

    def get_league_slots(self, league_id):
        return [dict(t) for t in self.teams]

    def get_league_season(self, league_id, season_number=None):
        return {'season_id': 's1', 'season_number': 1, 'status': self.status, 'seed': 3}

    def get_league_season_names(self, league_id):
        return [{'season_number': 1, 'name': None, 'is_test': False}]

    def get_league_teams(self, season_id):
        return [dict(t) for t in self.teams]

    def set_league_slot_manager(self, league_id, slot_id, user_id, display_name, inherited_fields=None, invite_code=None):
        if self.is_simming or (invite_code is not None and not self.get_league_slot_invite(invite_code)):
            return False
        if invite_code:
            self.invites.pop(slot_id)
        next(t for t in self.teams if t['slot_id'] == slot_id).update(user_id=user_id, display_name=display_name, is_cpu_controlled=False)
        return True

    def get_league_by_code(self, code):
        return None

    def is_league_join_code_taken(self, code):
        return False

    def get_profile_username(self, user_id):
        return f'{user_id} name'

    def create_league_slot_invite(self, slot_id, user_id, code, created_by):
        held = self.invites.get(slot_id)
        self.invites[slot_id] = {'code': held['code'] if held and held['user_id'] == user_id else code, 'slot_id': slot_id, 'user_id': user_id, 'created_by': created_by, 'league_id': 'league-1'}
        return self.invites[slot_id]['code']

    def delete_league_slot_invite(self, slot_id):
        self.invites.pop(slot_id, None)

    def get_league_slot_invite(self, code):
        managers = {t['slot_id']: t['user_id'] for t in self.teams}
        return next((i for i in self.invites.values() if i['code'] == code and managers[i['slot_id']] == i['user_id']), None)

    def get_league_edition_summaries(self, edition_ids, user_id):
        return []

    def get_user_by_username(self, username):
        return {'user_id': username, 'username': username, 'avatar_url': None, 'primary_color': None} if username != 'nobody' else None

    def set_league_commissioners(self, league_id, old_head_id, head_id, co_ids):
        if self.head != old_head_id:
            return False
        self.head, self.cos = head_id, co_ids
        return True

    def remove_league_slot(self, league_id, slot_id):
        self.teams = [t for t in self.teams if t['slot_id'] != slot_id]
        return True

    def add_league_slots(self, league_id, managers, max_slots, allow_extra=False):
        self.added.append((managers, max_slots, allow_extra))
        return ['new']

    def get_league_join_requests(self, league_id, user_id=None):
        return []

    def get_league_entries(self, league_id):
        return []

    def count_unread_league_chat(self, league_id, user_id):
        return 0

    def set_league_slot_cpu_controlled(self, league_id, slot_id, enabled):
        team = next(t for t in self.teams if t['slot_id'] == slot_id)
        changed = team['is_cpu_controlled'] != enabled
        team['is_cpu_controlled'] = enabled
        return changed


events: list[tuple] = []


class FakeNotifier:
    def __init__(self, db):
        pass

    def league_cpu_took_over(self, league, user_id, actor_id):
        events.append(('takeover', user_id, actor_id))

    def league_team_assigned(self, league, user_id, actor_id):
        events.append(('assigned', user_id))

    def can_reach(self, user_id, kind):
        return user_id != 'muted'

    def league_manager_invited(self, slot_id, user_id, actor_id):
        events.append(('invited', slot_id, user_id))

    def league_joined(self, league, user_id, is_full):
        events.append(('joined', user_id, is_full))

    def league_commissioner_named(self, league, user_id, actor_id, is_head):
        events.append(('named', user_id, is_head))

    def league_member_removed(self, league, removed_user_id, actor_id):
        events.append(('removed', removed_user_id))

    def league_draft_advanced(self, league, picker_id, on_the_clock):
        events.append(('advanced', on_the_clock and on_the_clock['slot_id']))


class FakeBroadcaster:
    def league_draft_changed(self, league_id, season_number):
        events.append(('ping',))


api.Notifier, api.RealtimeBroadcaster = FakeNotifier, FakeBroadcaster
api._TopCardImages.prepare = lambda league_id: None  # RENDERS IN THE BACKGROUND
app = Flask(__name__)


def call(route, db: FakeDB, user_id: str, body: dict, *args) -> int:
    """Call the route as `user_id`; returns the status once any background picks are done."""
    events.clear()
    api.PostgresDB = lambda: db
    with app.test_request_context(method='PUT', json=body):
        g.user_id = user_id
        _, status = route.__wrapped__('league-1', *args)
    for thread in threading.enumerate():
        if thread.name.startswith('league-draft-'):
            thread.join()
    return status


def set_cpu(db: FakeDB, user_id: str, slot_id: str, enabled) -> int:
    return call(api.set_slot_cpu_control, db, user_id, {'enabled': enabled}, slot_id)


def set_manager(db: FakeDB, user_id: str, slot_id: str, new_user_id) -> int:
    return call(api.set_slot_manager, db, user_id, {'user_id': new_user_id}, slot_id)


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
check("the CPU picks at once when that seat is on the clock, and stops at the next manager", [p['slot_id'] for p in db.picks] == ['m1'])
check("they're told, and the next manager is up", ('takeover', 'user1', 'user0') in events and ('advanced', 'm0') in events, str(events))
check("setting it again does nothing", set_cpu(db, 'user0', 'm1', True) == 200 and not events)

set_cpu(db, 'user0', 'm0', True)
total = 3 * LeagueSettings().roster_size
check("with every manager handed over, the draft finishes in the background", len(db.picks) == total and db.status == 'setup', f"{len(db.picks)} of {total}")
check("draft rooms are pinged as it goes", events.count(('ping',)) > 5, str(events.count(('ping',))))

db = FakeDB(4, human_slots=(0, 1, 2))
check("only the commissioner hands a team over", set_manager(db, 'user1', 'm1', 'user2') == 403)
check("and only to someone in the league", set_manager(db, 'user0', 'm1', 'stranger') == 400 and set_manager(db, 'user0', 'm1', None) == 400)
check("not to whoever already has it", set_manager(db, 'user0', 'm1', 'user1') == 400)
check("the commissioner keeps at least one team", set_manager(db, 'user0', 'm0', 'user1') == 409)
db.is_simming = True
check("not while games are being simulated", set_manager(db, 'user0', 'm1', 'user2') == 409)
db.is_simming = False
check("a manager can take a CPU team as well as their own", set_manager(db, 'user0', 'm3', 'user1') == 200 and db.teams[3]['user_id'] == 'user1')
check("and hears about it, with nobody removed", ('assigned', 'user1') in events and not any(e[0] == 'removed' for e in events), str(events))
check("giving up one of two teams keeps them in the league", set_manager(db, 'user0', 'm3', 'user2') == 200 and not any(e[0] == 'removed' for e in events))
check("giving up their last team takes them out", set_manager(db, 'user0', 'm1', 'user2') == 200 and ('removed', 'user1') in events)
check("the commissioner can give up a team once they have two", set_manager(db, 'user0', 'm1', 'user0') == 200 and set_manager(db, 'user0', 'm0', 'user2') == 200)

check("only the commissioner adds an extra team", call(api.add_slot, db, 'user2', {'user_id': 'user2'}) == 403)
check("for someone already in the league", call(api.add_slot, db, 'user0', {'user_id': 'stranger'}) == 400 and not db.added)
check("and it counts against the league's size", call(api.add_slot, db, 'user0', {'user_id': 'user2'}) == 201 and db.added[0][1:] == (4, True), str(db.added))

print("\nINVITES TO TAKE OVER A TEAM")


def invite(db: FakeDB, user_id: str, slot_id: str) -> int:
    return call(api.create_slot_invite, db, user_id, {}, slot_id)


def use_code(db: FakeDB, user_id: str, code: str, name=None) -> int:
    events.clear()
    api.PostgresDB = lambda: db
    with app.test_request_context(method='POST', json={'display_name': name}):
        g.user_id = user_id
        return api.join_league_by_code.__wrapped__(code)[1]


def preview(db: FakeDB, user_id: str, code: str):
    api.PostgresDB = lambda: db
    with app.test_request_context():
        g.user_id = user_id
        return api.preview_league_by_code.__wrapped__(code)[0].get_json().get('invited_team')


db = FakeDB(4, human_slots=(0, 1, 2))
check("only a commissioner makes one", invite(db, 'user1', 'm1') == 403 and not db.invites)
check("not for the head's only team", invite(db, 'user0', 'm0') == 409 and not db.invites)
check("the same one comes back", invite(db, 'user0', 'm1') == 200 and (code := db.invites['m1']['code']) and invite(db, 'user0', 'm1') == 200 and db.invites['m1']['code'] == code)
shown = preview(db, 'stranger', code)
check("an outsider sees what they'd take over", shown is not None and shown['manager_name'] == db.teams[1]['display_name'] and not shown['is_mine'], str(shown))
check("its manager is told it's theirs", preview(db, 'user1', code)['is_mine'] and use_code(db, 'user1', code) == 400)
db.is_simming = True
check("not while games are being simulated, which doesn't use it up", use_code(db, 'stranger', code) == 409 and 'm1' in db.invites)
db.is_simming = False
check("an outsider takes the team over", use_code(db, 'stranger', code.lower(), 'Newbie') == 200 and (db.teams[1]['user_id'], db.teams[1]['display_name']) == ('stranger', 'Newbie'))
check("the commissioner and the old manager hear", ('joined', 'stranger', False) in events and ('removed', 'user1') in events, str(events))
check("it only works once", use_code(db, 'other', code) == 404)
invite(db, 'user0', 'm3')
check("a CPU team can be taken over, by someone in the league too", use_code(db, 'user2', db.invites['m3']['code']) == 200 and db.teams[3]['user_id'] == 'user2' and not events.count(('joined', 'user2', False)))
invite(db, 'user0', 'm1')
code = db.invites['m1']['code']
set_manager(db, 'user0', 'm1', 'user2')
check("handing the team to someone else ends it", use_code(db, 'other', code) == 404)
invite(db, 'user0', 'm1')
code = db.invites['m1']['code']
check("so does turning it off", call(api.cancel_slot_invite, db, 'user0', {}, 'm1') == 200 and use_code(db, 'other', code) == 404)
db.cos = ['user2']
invite(db, 'user2', 'm1')
code, db.cos = db.invites['m1']['code'], []
check("and its maker no longer being a commissioner", use_code(db, 'other', code) == 404)


db = FakeDB(4, human_slots=(0, 1, 2))
invite_user = lambda user_id, username, slot_id='m1': call(api.invite_to_slot, db, user_id, {'username': username}, slot_id)
check("only a commissioner invites by username", invite_user('user1', 'newbie') == 403 and call(api.find_slot_invitee, db, 'user1', {}, 'm1') == 403)
check("inviting someone makes the code and tells them", invite_user('user0', ' newbie ') == 200 and 'm1' in db.invites and events == [('invited', 'm1', 'newbie')], str(events))
check("nobody by that name", invite_user('user0', 'nobody') == 404 and not events)
check("not its manager, yourself, or someone who'd never see it", [invite_user('user0', name) for name in ('user1', 'user0', 'muted')] == [409] * 3 and not events)
check("the head's only team can't be offered", invite_user('user0', 'newbie', 'm0') == 409 and 'm0' not in db.invites and not events)


def set_role(db: FakeDB, user_id: str, member_id: str, role) -> int:
    return call(api.set_commissioner, db, user_id, {'role': role}, member_id)


print("\nCO-COMMISSIONERS")
db = FakeDB(5, human_slots=(0, 1, 2, 3))
check("a member can't name themselves", set_role(db, 'user1', 'user1', 'co') == 403)
check("the role has to be a real one", set_role(db, 'user0', 'user1', 'boss') == 400 and call(api.set_commissioner, db, 'user0', {}, 'user1') == 400)
check("only someone in the league can be one", set_role(db, 'user0', 'stranger', 'co') == 400)
check("the head names one, who hears about it", set_role(db, 'user0', 'user1', 'co') == 200 and db.cos == ['user1'] and events == [('named', 'user1', False)], str(events))
check("naming them again does nothing", set_role(db, 'user0', 'user1', 'co') == 200 and db.cos == ['user1'] and not events)
check("they can do what a commissioner can", set_cpu(db, 'user1', 'm2', True) == 200 and call(api.add_slot, db, 'user1', {'user_id': 'user2'}) == 201)
check("but not name others, or take over", set_role(db, 'user1', 'user2', 'co') == 403 and set_role(db, 'user1', 'user1', 'head') == 403 and set_role(db, 'user1', 'user0', None) == 403)
check("or take out the head", set_manager(db, 'user1', 'm0', 'user1') == 409)
set_role(db, 'user0', 'user2', 'co')
check("or another co-commissioner", set_manager(db, 'user1', 'm2', 'user1') == 403)
check("they can step down", set_role(db, 'user2', 'user2', None) == 200 and db.cos == ['user1'] and not events)
check("the head can't just step down", set_role(db, 'user0', 'user0', None) == 409 and set_role(db, 'user0', 'user0', 'co') == 409)
check("handing over the league swaps the two", set_role(db, 'user0', 'user1', 'head') == 200 and (db.head, db.cos) == ('user1', ['user0']) and ('named', 'user1', True) in events)
check("and the old head can't name anyone", set_role(db, 'user0', 'user2', 'co') == 403)
db.league_status = 'open'
remove = lambda user_id, slot_id: call(api.remove_slot, db, user_id, {}, slot_id)
check("a co-commissioner can remove a member, but not the head", remove('user0', 'm3') == 200 and remove('user0', 'm1') == 409)
check("the head can remove a co-commissioner", remove('user1', 'm0') == 200 and ('removed', 'user0') in events)
check("a co-commissioner who's out of the league has no say", set_cpu(db, 'user0', 'm2', False) == 403)

db = FakeDB(2, human_slots=(0, 1))
db.league_status = 'open'


def join_by_id(visibility: str, user_id: str = 'stranger') -> tuple[bool, str]:
    """Whether someone can view the league, and why they can't join it without a code."""
    db.visibility = visibility
    with Flask('test').test_request_context(json={}):
        g.user_id = user_id
        can_view = api._LeagueContext.load(db, 'league-1', require_member=False).can_view
    real, api.PostgresDB = api.PostgresDB, lambda: db
    try:
        with Flask('test').test_request_context(json={}):
            g.user_id = user_id
            response, status = api.join_league.__wrapped__('league-1')
            return can_view, (response.get_json() or {}).get('error', '') if status != 200 else ''
    finally:
        api.PostgresDB = real


can_view, problem = join_by_id('viewable')
check("anyone can view a league that needs an invite to join", can_view and 'need an invite' in problem, problem)
can_view, problem = join_by_id('invite')
check("nobody else can view an invite only one", not can_view and 'not a member' in problem, problem)
can_view, problem = join_by_id('public')
check("a public one doesn't ask for an invite", can_view and 'invite' not in problem, problem)

if failures:
    print(f"\n{len(failures)} CHECK(S) FAILED")
    sys.exit(1)
print("\nAll checks passed.")
