"""Offline checks that a manager with the draft open isn't notified it's their pick (`Notifier.league_draft_seen`).

No database, no network. Run as `python tests/test_draft_notifications.py`.
"""

import os
import sys
from pathlib import Path

sys.path.append(str(Path(os.path.dirname(__file__)).parent))

from flask import Flask, g

from mlb_showdown_bot.api import leagues as api
from mlb_showdown_bot.core.notifications import notifier

failures: list[str] = []
LEAGUE = {'league_id': 'league-1'}


def check(label: str, passed: bool, detail='') -> None:
    print(f"{'PASS' if passed else 'FAIL'}  {label}{f' - {detail}' if detail and not passed else ''}")
    if not passed:
        failures.append(label)


class FakeDB:
    """Keeps unread notifications as (user_id, kind, subject_id)."""

    def __init__(self):
        self.unread: list[tuple] = []

    def __enter__(self): return self
    def __exit__(self, *_): return False

    def get_notification_prefs(self, user_ids): return {}

    def mark_stale_notifications_read(self, kind, subject_type, subject_id, current_user_id=None):
        self.unread = [n for n in self.unread if n[1:] != (kind, subject_id) or n[0] == current_user_id]

    def create_notifications(self, rows, skip_if_unread=False):
        new = [(r['user_id'], r['kind'], r['subject_id']) for r in rows]
        new = [n for n in new if not (skip_if_unread and n in self.unread)]
        self.unread += new
        return [n[0] for n in new]

    def delete_unread_notifications(self, user_id, kind, subject_type, subject_id):
        before = len(self.unread)
        self.unread = [n for n in self.unread if n != (user_id, kind, subject_id)]
        return len(self.unread) < before


pings: list[tuple] = []


class FakeBroadcaster:
    def notifications_changed(self, user_ids, delay=0): pings.extend((user_id, delay) for user_id in user_ids)


class FakeContext:
    league = LEAGUE
    my_slot_ids: list[str] = []

    @classmethod
    def load_for_viewer(cls, db, league_id):
        context = cls()
        context.my_slot_ids = [f'slot-{g.user_id}'] if g.user_id else []
        return context

    def season(self, db, season_number): return {'season_number': season_number}


class FakeDraft:
    def __init__(self, db, league, season): self.season = season
    def state(self, viewer_slot_ids=()): return {'on_the_clock_slot_id': 'slot-up'}


db = FakeDB()
notifier.RealtimeBroadcaster = FakeBroadcaster
api.PostgresDB, api._LeagueContext, api.LeagueDraft = lambda: db, FakeContext, FakeDraft
app = Flask(__name__)


def open_draft(user_id) -> int:
    pings.clear()
    with app.test_request_context():
        g.user_id = user_id
        _, status = api.get_draft.__wrapped__('league-1', 1)
    return status


notifier.Notifier(db).league_draft_advanced(LEAGUE, 'picker', {'user_id': 'up'})
check("whoever is up is notified", [n[0] for n in db.unread] == ['up'])
check("but their bell hears about it late", pings == [('up', notifier.Notifier.ON_THE_CLOCK_PING_DELAY_SECONDS)], str(pings))

check("someone else loading the draft changes nothing", open_draft('other') == 200 and len(db.unread) == 1 and not pings)
check("nor does a signed-out visitor", open_draft(None) == 200 and len(db.unread) == 1 and not pings)

db.unread.append(('up', 'league_rules_changed', 'league-1'))
check("loading it on your pick takes the notification back", open_draft('up') == 200 and [n[1] for n in db.unread] == ['league_rules_changed'], str(db.unread))
check("and refreshes the bell", pings == [('up', 0)], str(pings))
check("loading it again does nothing", open_draft('up') == 200 and not pings)

if failures:
    print(f"\n{len(failures)} CHECK(S) FAILED")
    sys.exit(1)
print("\nAll checks passed.")
