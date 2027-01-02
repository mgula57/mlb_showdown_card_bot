"""Offline checks for a league's chat (`LeagueCommentSubject`): who can read, post and delete, and who hears about it.

Requests go through the real routes and `require_auth`, over the in-memory league of `test_league_cpu_takeover`.
Run as `python tests/test_league_chat.py`.
"""

import contextlib
import io
import os
import sys
import uuid
from pathlib import Path

sys.path.append(str(Path(os.path.dirname(__file__)).parent))
sys.path.append(os.path.dirname(__file__))

import jwt
from flask import Flask

os.environ['SUPABASE_JWT_SECRET'] = 'a-secret-only-for-these-checks-32b'

with contextlib.redirect_stdout(io.StringIO()):
    from test_league_cpu_takeover import FakeDB

from mlb_showdown_bot.api import comments, leagues
from mlb_showdown_bot.core.notifications import notifier

failures: list[str] = []
LEAGUE_ID = str(uuid.uuid4())


def check(label: str, passed: bool, detail='') -> None:
    print(f"{'PASS' if passed else 'FAIL'}  {label}{f' - {detail}' if detail and not passed else ''}")
    if not passed:
        failures.append(label)


class ChatDB(FakeDB):
    def __init__(self):
        super().__init__(4, (0, 1, 2))  # THREE MANAGERS AND A CPU TEAM
        self.messages: list[dict] = []
        self.unread: list[tuple] = []
        self.read: list[tuple] = []
        self.can_count = True

    def get_league(self, league_id):
        return {**super().get_league(league_id), 'league_id': LEAGUE_ID} if league_id == LEAGUE_ID else None

    def get_comments(self, subject_type, subject_id, limit=20, before=None):
        return {'comments': self.messages[::-1][:limit], 'next_cursor': None, 'total': len(self.messages)}

    def get_comment(self, comment_id, include_deleted=False):
        return next((m for m in self.messages if m['id'] == comment_id), None)

    def create_comment(self, subject_type, subject_id, user_id, body, parent_id=None):
        self.messages.append({'id': str(uuid.uuid4()), 'subject_type': subject_type, 'subject_id': subject_id, 'parent_id': None, 'user_id': user_id, 'body': body})
        return self.messages[-1]

    def delete_comment(self, comment_id, deleted_by):
        self.messages = [m for m in self.messages if m['id'] != comment_id]

    def get_notification_prefs(self, user_ids):
        return {'user2': {'league_chat': False}}

    def create_notifications(self, rows, skip_if_unread=False):
        assert not any(row['comment_id'] for row in rows), 'the bell would quote the message'
        new = [(row['user_id'], row['kind']) for row in rows if not (skip_if_unread and (row['user_id'], row['kind']) in self.unread)]
        self.unread += new
        return [user_id for user_id, _ in new]

    def delete_unread_notifications(self, user_id, kind, subject_type, subject_id):
        had = (user_id, kind) in self.unread
        self.unread = [n for n in self.unread if n != (user_id, kind)]
        return had

    def count_unread_league_chat(self, league_id, user_id):
        if not self.can_count:
            raise RuntimeError('no such table')
        return sum(m['user_id'] != user_id for m in self.messages)

    def mark_league_chat_read(self, league_id, user_id, message_id):
        self.read.append((user_id, message_id))


pings: list[tuple] = []


class FakeBroadcaster:
    def notifications_changed(self, user_ids, delay=0): pings.extend(('bell', user_id, delay) for user_id in user_ids)
    def league_chat_changed(self, league_id): pings.append(('chat', league_id))


db = ChatDB()
comments.PostgresDB = leagues.PostgresDB = lambda: db
comments.RealtimeBroadcaster = notifier.RealtimeBroadcaster = FakeBroadcaster
leagues.Notifier = notifier.Notifier

app = Flask('test')
app.register_blueprint(comments.comments_bp, url_prefix='/api')
app.register_blueprint(leagues.leagues_bp, url_prefix='/api')
client = app.test_client()
CHAT = f'/api/comments/league/{LEAGUE_ID}'
READ = f'/api/leagues/{LEAGUE_ID}/chat/read'


def signed_in(user_id: str) -> dict:
    return {'Authorization': f"Bearer {jwt.encode({'sub': user_id, 'aud': 'authenticated'}, os.environ['SUPABASE_JWT_SECRET'], algorithm='HS256')}"}


def post(user_id: str, body: str = 'hello', **extra):
    pings.clear()
    return client.post(CHAT, headers=signed_in(user_id), json={'body': body, **extra})


# WHO CAN READ AND POST
db.visibility = 'public'
check("a manager can read the chat", client.get(CHAT, headers=signed_in('user1')).status_code == 200)
check("a signed-out visitor can't, even in a public league with CPU teams", client.get(CHAT).status_code == 404)
check("nor can someone signed in who isn't in it", client.get(CHAT, headers=signed_in('stranger')).status_code == 404)
check("who can't post either", post('stranger').status_code == 404 and not db.messages)
check("a league that isn't there is not found", client.get(f'/api/comments/league/{uuid.uuid4()}', headers=signed_in('user1')).status_code == 404)

# POSTING
response = post('user1')
check("a manager can post", response.status_code == 201 and len(db.messages) == 1, response.get_data(as_text=True))
check("the other managers are notified, except one who muted chat", db.unread == [('user0', 'league_chat_message')], db.unread)
check("their bell waits for an open chat, which hears right away", pings == [('bell', 'user0', notifier.Notifier.CHAT_PING_DELAY_SECONDS), ('chat', LEAGUE_ID)], pings)
post('user1')
check("more messages don't add up in the bell", db.unread == [('user0', 'league_chat_message')] and pings == [('chat', LEAGUE_ID)], pings)
check("there are no threads", post('user1', parent_id=db.messages[0]['id']).status_code == 400)

# UNREAD
unread = lambda headers: client.get(f'/api/leagues/{LEAGUE_ID}', headers=headers).get_json()['chat_unread_count']
check("the league page counts other people's messages", (unread(signed_in('user0')), unread(signed_in('user1'))) == (2, 0))
check("and none for a visitor", unread({}) == 0)
with contextlib.redirect_stderr(io.StringIO()):
    db.can_count = False
    check("the league page loads even if they can't be counted", unread(signed_in('user0')) == 0)
    db.can_count = True
pings.clear()
newest = db.messages[-1]['id']
check("reading it is saved", client.post(READ, headers=signed_in('user0'), json={'message_id': newest}).status_code == 200 and db.read == [('user0', newest)])
check("and takes the notification back", not db.unread and pings == [('bell', 'user0', 0)], pings)
check("a visitor can't mark it read", client.post(READ, headers=signed_in('stranger'), json={'message_id': newest}).status_code == 403)
check("it has to be a message", client.post(READ, headers=signed_in('user0'), json={'message_id': 'x'}).status_code == 400 and client.post(READ, headers=signed_in('user0'), json={}).status_code == 400)

# DELETING
delete = lambda user_id: client.delete(f"/api/comments/{db.messages[0]['id']}", headers=signed_in(user_id)).status_code
check("another manager can't delete a message", delete('user2') == 403)
pings.clear()
check("whoever wrote it can", delete('user1') == 200 and len(db.messages) == 1)
check("and open chats hear", pings == [('chat', LEAGUE_ID)], pings)
db.cos = ['user2']
check("so can a co-commissioner", delete('user2') == 200 and not db.messages)

# RATE LIMIT
statuses = [post('user2', f'message {i}').status_code for i in range(25)]
check("20 messages a minute go through, and no more", statuses == [201] * 20 + [429] * 5, statuses)

if failures:
    print(f"\n{len(failures)} CHECK(S) FAILED")
    sys.exit(1)
print("\nAll checks passed.")
