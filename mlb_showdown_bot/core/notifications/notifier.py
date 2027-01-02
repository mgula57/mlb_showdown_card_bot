"""In-app notifications for signed-in users: what other people (and their sims) did that concerns them.

Routes call a `Notifier` after the action they notify about has been saved. Notifying is best-effort:
a failure is logged and never fails the request. Nobody is notified about their own actions, or about
a group they've turned off (`NotificationPreferences`). Each new notification pings its recipient's
Realtime channel so an open bell refreshes at once.

The frontend words each `NotificationKind` (`frontend/src/api/notifications.ts`), so adding a kind means
adding it here and there.
"""

import traceback
from enum import Enum
from functools import wraps
from typing import Iterable, Optional

from ..database.postgres_db import PostgresDB
from ..league.commissioners import LeagueCommissioners
from ..supabase.realtime_broadcast import RealtimeBroadcaster


class NotificationGroup(str, Enum):
    """What a user can turn off on the Account page. Matches `NOTIFICATION_GROUPS` in the frontend."""
    COMMENTS = 'comments'
    REMIXES = 'remixes'
    LEAGUES = 'leagues'
    LEAGUE_CHAT = 'league_chat'
    GAMES = 'games'
    LOBBIES = 'lobbies'


class NotificationKind(str, Enum):
    # Someone replied to your comment
    COMMENT_REPLY = 'comment_reply'
    # Someone commented on your release or team (a reply in one of its threads too)
    SUBJECT_COMMENT = 'subject_comment'
    # Someone remixed your release
    RELEASE_REMIX = 'release_remix'
    # Someone joined your league (commissioner)
    LEAGUE_JOIN = 'league_join'
    # Someone took the last seat in your league, so it can draft (commissioner). Sent instead of LEAGUE_JOIN
    LEAGUE_FULL = 'league_full'
    # Someone asked to join your league (commissioner)
    LEAGUE_REQUEST = 'league_request'
    # The commissioner let you into a league, or turned your request down
    LEAGUE_REQUEST_APPROVED = 'league_request_approved'
    LEAGUE_REQUEST_DECLINED = 'league_request_declined'
    # The commissioner started a draft (members)
    LEAGUE_DRAFT_START = 'league_draft_start'
    # The commissioner called off a draft before it finished (members)
    LEAGUE_DRAFT_CANCELLED = 'league_draft_cancelled'
    # It's your pick. At most one unread per league, and making a pick marks it read
    LEAGUE_ON_THE_CLOCK = 'league_on_the_clock'
    # The commissioner removed you from a league
    LEAGUE_REMOVED = 'league_removed'
    # The commissioner gave you a team to manage, on top of any you had
    LEAGUE_TEAM_ASSIGNED = 'league_team_assigned'
    # A commissioner invited you to take over a team
    LEAGUE_INVITE = 'league_invite'
    # The head commissioner made you a co-commissioner, or handed you the league
    LEAGUE_CO_COMMISSIONER = 'league_co_commissioner'
    LEAGUE_HEAD_COMMISSIONER = 'league_head_commissioner'
    # The commissioner started a season with the teams everyone brought (leagues without a draft)
    LEAGUE_SEASON_START = 'league_season_start'
    # The commissioner set or moved the deadline for lineups (managers who aren't ready). At most one unread per league
    LEAGUE_LINEUPS_DUE = 'league_lineups_due'
    # The last manager got ready, so the season can start (commissioner). At most one unread per league
    LEAGUE_ALL_READY = 'league_all_ready'
    # The commissioner had the CPU take over your drafting
    LEAGUE_CPU_TAKEOVER = 'league_cpu_takeover'
    # The commissioner simmed games. At most one unread per league, however many batches they play
    LEAGUE_GAMES_PLAYED = 'league_games_played'
    # The commissioner changed the rules before a season (members). At most one unread per league
    LEAGUE_RULES_CHANGED = 'league_rules_changed'
    # A season's regular season is over (members)
    LEAGUE_REGULAR_SEASON_END = 'league_regular_season_end'
    # A season is over (members)
    LEAGUE_SEASON_COMPLETE = 'league_season_complete'
    # Someone posted in your league's chat (members). At most one unread per league, and reading the chat takes it back
    LEAGUE_CHAT_MESSAGE = 'league_chat_message'
    # Someone took the open seat in your live game
    LIVE_GAME_ACCEPTED = 'live_game_accepted'
    # A live game you play in is final
    LIVE_GAME_FINAL = 'live_game_final'
    # Someone claimed a club in your sim lobby (host)
    LOBBY_JOIN = 'lobby_join'
    # The host started a sim lobby you're in (members)
    LOBBY_START = 'lobby_start'
    # A sim lobby's season finished (host and members)
    LOBBY_FINISHED = 'lobby_finished'

    @property
    def group(self) -> NotificationGroup:
        return _KIND_GROUPS[self]


_KIND_GROUPS: dict[NotificationKind, NotificationGroup] = {
    NotificationKind.COMMENT_REPLY: NotificationGroup.COMMENTS,
    NotificationKind.SUBJECT_COMMENT: NotificationGroup.COMMENTS,
    NotificationKind.RELEASE_REMIX: NotificationGroup.REMIXES,
    NotificationKind.LEAGUE_JOIN: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_FULL: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_REQUEST: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_REQUEST_APPROVED: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_REQUEST_DECLINED: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_DRAFT_START: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_DRAFT_CANCELLED: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_ON_THE_CLOCK: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_REMOVED: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_TEAM_ASSIGNED: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_INVITE: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_CO_COMMISSIONER: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_HEAD_COMMISSIONER: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_SEASON_START: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_LINEUPS_DUE: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_ALL_READY: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_CPU_TAKEOVER: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_GAMES_PLAYED: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_RULES_CHANGED: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_REGULAR_SEASON_END: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_SEASON_COMPLETE: NotificationGroup.LEAGUES,
    NotificationKind.LEAGUE_CHAT_MESSAGE: NotificationGroup.LEAGUE_CHAT,
    NotificationKind.LIVE_GAME_ACCEPTED: NotificationGroup.GAMES,
    NotificationKind.LIVE_GAME_FINAL: NotificationGroup.GAMES,
    NotificationKind.LOBBY_JOIN: NotificationGroup.LOBBIES,
    NotificationKind.LOBBY_START: NotificationGroup.LOBBIES,
    NotificationKind.LOBBY_FINISHED: NotificationGroup.LOBBIES,
}
assert set(_KIND_GROUPS) == set(NotificationKind)


class NotificationPreferences:
    """A user's `notification_prefs`: `{group: false}` for each group they've turned off. Everything is on
    until turned off, so a user who never saved any gets every notification."""

    @staticmethod
    def clean(raw) -> Optional[dict[str, bool]]:
        """The known groups' on/off values from a settings payload, or None if it isn't an object."""
        if not isinstance(raw, dict):
            return None
        return {group.value: raw[group.value] for group in NotificationGroup if isinstance(raw.get(group.value), bool)}

    @staticmethod
    def allows(prefs: Optional[dict], kind: NotificationKind) -> bool:
        return (prefs or {}).get(kind.group.value) is not False


def _best_effort(method):
    @wraps(method)
    def wrapped(*args, **kwargs) -> None:
        try:
            method(*args, **kwargs)
        except Exception:
            traceback.print_exc()
    return wrapped


def _humans(user_ids: Iterable[Optional[str]]) -> list[str]:
    """The distinct real users among `user_ids` (bot and sim seats have none)."""
    return list(dict.fromkeys(user_id for user_id in user_ids if user_id))


class Notifier:
    """Records notifications through an open `PostgresDB`."""

    # How long the bell waits to hear about "on the clock": long enough for an open draft room to reload the
    # board (at most 3 seconds without Realtime) and call `league_draft_seen` first
    ON_THE_CLOCK_PING_DELAY_SECONDS = 6
    # The same for a chat message, and an open chat's `league_chat_seen`
    CHAT_PING_DELAY_SECONDS = 6

    def __init__(self, db: PostgresDB) -> None:
        self.db = db

    # MARK: Comments and releases

    @_best_effort
    def comment_posted(self, comment: dict, owner_id: Optional[str]) -> None:
        """A comment (as `PostgresDB.create_comment` returns it) on a subject `owner_id` owns. The person
        it replied to hears about it as a reply; the owner hears about it once, unless it replied to them."""
        recipients: dict[str, NotificationKind] = {}
        if comment.get('parent_id'):
            reply_target = self.db.get_comment_reply_target(comment['id'])
            if reply_target:
                recipients[reply_target] = NotificationKind.COMMENT_REPLY
        if owner_id:
            recipients.setdefault(owner_id, NotificationKind.SUBJECT_COMMENT)
        self._send(comment['user_id'], comment['subject_type'], comment['subject_id'], recipients, comment_id=comment['id'])

    @_best_effort
    def release_remixed(self, source_release: dict, remixer_id: str) -> None:
        """`remixer_id` started a remix of `source_release`. Points at the source, since the remix is
        the remixer's own until they publish it."""
        owner_id = source_release.get('created_by')
        if owner_id:
            self._send(remixer_id, 'release', str(source_release['id']), {owner_id: NotificationKind.RELEASE_REMIX})

    # MARK: Leagues

    @_best_effort
    def league_joined(self, league: dict, user_id: str, is_full: bool) -> None:
        kind = NotificationKind.LEAGUE_FULL if is_full else NotificationKind.LEAGUE_JOIN
        self._send_league(league, user_id, LeagueCommissioners(league).user_ids, kind)

    @_best_effort
    def league_join_requested(self, league: dict, user_id: str) -> None:
        self._send_league(league, user_id, LeagueCommissioners(league).user_ids, NotificationKind.LEAGUE_REQUEST)

    @_best_effort
    def league_request_answered(self, league: dict, user_id: str, actor_id: str, is_approved: bool) -> None:
        kind = NotificationKind.LEAGUE_REQUEST_APPROVED if is_approved else NotificationKind.LEAGUE_REQUEST_DECLINED
        self._send_league(league, actor_id, [user_id], kind)

    @_best_effort
    def league_member_removed(self, league: dict, removed_user_id: Optional[str], actor_id: str) -> None:
        """Only when someone else removed them; leaving on your own isn't news to you."""
        if removed_user_id and removed_user_id != actor_id:
            self._send_league(league, actor_id, [removed_user_id], NotificationKind.LEAGUE_REMOVED)

    @_best_effort
    def league_team_assigned(self, league: dict, user_id: str, actor_id: str) -> None:
        self._send_league(league, actor_id, [user_id], NotificationKind.LEAGUE_TEAM_ASSIGNED)

    def can_reach(self, user_id: str, kind: NotificationKind) -> bool:
        """Whether they haven't turned this kind off."""
        return NotificationPreferences.allows(self.db.get_notification_prefs([user_id]).get(user_id), kind)

    def league_manager_invited(self, slot_id: str, user_id: str, actor_id: str) -> None:
        """Points at the team's invite. Not best effort: the notification is the invite."""
        self._send(actor_id, 'league_invite', slot_id, {user_id: NotificationKind.LEAGUE_INVITE}, skip_if_unread=True)

    @_best_effort
    def league_commissioner_named(self, league: dict, user_id: str, actor_id: str, is_head: bool) -> None:
        kind = NotificationKind.LEAGUE_HEAD_COMMISSIONER if is_head else NotificationKind.LEAGUE_CO_COMMISSIONER
        self._send_league(league, actor_id, [user_id], kind)

    @_best_effort
    def league_cpu_took_over(self, league: dict, user_id: str, actor_id: str) -> None:
        """Only reaches them when someone else did it: `_send` never notifies you about your own actions."""
        self._send_league(league, actor_id, [user_id], NotificationKind.LEAGUE_CPU_TAKEOVER)

    @_best_effort
    def league_draft_started(self, league: dict, league_slots: list[dict], actor_id: str) -> None:
        self._send_league(league, actor_id, [m.get('user_id') for m in league_slots], NotificationKind.LEAGUE_DRAFT_START)

    @_best_effort
    def league_draft_cancelled(self, league: dict, league_slots: list[dict], actor_id: str) -> None:
        self.db.mark_stale_notifications_read(NotificationKind.LEAGUE_ON_THE_CLOCK.value, 'league', str(league['league_id']), None)
        self._send_league(league, actor_id, [m.get('user_id') for m in league_slots], NotificationKind.LEAGUE_DRAFT_CANCELLED)

    @_best_effort
    def league_season_started(self, league: dict, league_slots: list[dict], actor_id: str) -> None:
        """A season started without a draft: everyone can set their lineup."""
        self._send_league(league, actor_id, [m.get('user_id') for m in league_slots], NotificationKind.LEAGUE_SEASON_START)

    @_best_effort
    def league_lineups_due(self, league: dict, teams: list[dict], actor_id: str) -> None:
        waiting_on = [team.get('user_id') for team in teams if not team['is_ready']]
        self._send_league(league, actor_id, waiting_on, NotificationKind.LEAGUE_LINEUPS_DUE, skip_if_unread=True)

    @_best_effort
    def league_all_ready(self, league: dict, actor_id: str) -> None:
        self._send_league(league, actor_id, LeagueCommissioners(league).user_ids, NotificationKind.LEAGUE_ALL_READY, skip_if_unread=True)

    @_best_effort
    def league_rules_changed(self, league: dict, league_slots: list[dict], actor_id: str) -> None:
        self._send_league(league, actor_id, [m.get('user_id') for m in league_slots], NotificationKind.LEAGUE_RULES_CHANGED, skip_if_unread=True)

    @_best_effort
    def league_draft_advanced(self, league: dict, picker_id: Optional[str], on_the_clock: Optional[dict]) -> None:
        """After a pick (and any bot picks after it): everyone else's "on the clock" is done, and whoever
        is up now hears about it, unless they already have an unread one for this league or the CPU
        is picking for them. Ping the draft rooms after this: one that's open takes the notification back
        (`league_draft_seen`) before the bell hears about it."""
        up_next = on_the_clock.get('user_id') if on_the_clock and not on_the_clock.get('is_cpu_controlled') else None
        self.db.mark_stale_notifications_read(NotificationKind.LEAGUE_ON_THE_CLOCK.value, 'league', str(league['league_id']), up_next)
        if up_next:
            self._send_league(league, picker_id, [up_next], NotificationKind.LEAGUE_ON_THE_CLOCK, skip_if_unread=True,
                              ping_delay=self.ON_THE_CLOCK_PING_DELAY_SECONDS)

    @_best_effort
    def league_draft_seen(self, league_id: str, user_id: str) -> None:
        """The manager on the clock has the draft open, so they don't need telling it's their pick."""
        self._take_back_league(league_id, user_id, NotificationKind.LEAGUE_ON_THE_CLOCK)

    @_best_effort
    def league_chat_posted(self, league: dict, league_slots: list[dict], actor_id: str) -> None:
        """Says only that there's something to read, not what, since a message can give away results the
        recipient hasn't watched yet. Ping the open chats after this, as with `league_draft_advanced`."""
        self._send_league(league, actor_id, [m.get('user_id') for m in league_slots], NotificationKind.LEAGUE_CHAT_MESSAGE,
                          skip_if_unread=True, ping_delay=self.CHAT_PING_DELAY_SECONDS)

    @_best_effort
    def league_chat_seen(self, league_id: str, user_id: str) -> None:
        self._take_back_league(league_id, user_id, NotificationKind.LEAGUE_CHAT_MESSAGE)

    def _take_back_league(self, league_id: str, user_id: str, kind: NotificationKind) -> None:
        if self.db.delete_unread_notifications(user_id, kind.value, 'league', str(league_id)):
            RealtimeBroadcaster().notifications_changed([user_id])

    @_best_effort
    def league_season_advanced(self, league: dict, league_slots: list[dict], actor_id: str, status_before: str, status_after: str) -> None:
        """A sim chunk finished. When it ended the regular season or the whole season, that's the news, and the
        commissioner who pressed play hears it too. Otherwise the managers hear there are games to look at."""
        managers = [m.get('user_id') for m in league_slots]
        if status_after == status_before:
            self._send_league(league, actor_id, managers, NotificationKind.LEAGUE_GAMES_PLAYED, skip_if_unread=True)
        elif status_after == 'complete':
            self._send_league(league, None, managers, NotificationKind.LEAGUE_SEASON_COMPLETE)
        elif status_after == 'postseason':
            self._send_league(league, None, managers, NotificationKind.LEAGUE_REGULAR_SEASON_END)

    def _send_league(self, league: dict, actor_id: Optional[str], user_ids: Iterable[Optional[str]], kind: NotificationKind,
                     skip_if_unread: bool = False, ping_delay: float = 0) -> None:
        self._send(actor_id, 'league', str(league['league_id']), {user_id: kind for user_id in _humans(user_ids)},
                   skip_if_unread=skip_if_unread, ping_delay=ping_delay)

    # MARK: Live games

    @_best_effort
    def live_game_accepted(self, game: dict, accepter_id: str) -> None:
        self._send(accepter_id, 'live_game', str(game['live_game_id']),
                   {game['created_by']: NotificationKind.LIVE_GAME_ACCEPTED})

    @_best_effort
    def live_game_final(self, game: dict, actor_id: Optional[str]) -> None:
        """Both seats' players hear it's over, except whoever made the final play (they saw it)."""
        players = _humans([game.get('away_user_id'), game.get('home_user_id')])
        self._send(actor_id, 'live_game', str(game['live_game_id']), {user_id: NotificationKind.LIVE_GAME_FINAL for user_id in players})

    # MARK: Sim lobbies

    @_best_effort
    def lobby_joined(self, lobby: dict, user_id: str) -> None:
        self._send(user_id, 'sim_lobby', str(lobby['lobby_id']), {lobby['host_user_id']: NotificationKind.LOBBY_JOIN})

    @_best_effort
    def lobby_started(self, lobby: dict, members: list[dict]) -> None:
        self._send(lobby['host_user_id'], 'sim_lobby', str(lobby['lobby_id']),
                   {user_id: NotificationKind.LOBBY_START for user_id in _humans(m.get('user_id') for m in members)})

    @_best_effort
    def sim_job_finished(self, job_id: str) -> None:
        """A sim job succeeded. If it was a lobby's season, its host and members hear about it."""
        lobby = self.db.get_sim_lobby_by_job(job_id)
        if lobby is None:
            return
        members = self.db.get_sim_lobby_members(lobby['lobby_id'])
        players = _humans([lobby['host_user_id'], *(m.get('user_id') for m in members)])
        self._send(None, 'sim_lobby', lobby['lobby_id'], {user_id: NotificationKind.LOBBY_FINISHED for user_id in players})

    # MARK: Sending

    def _send(self, actor_id: Optional[str], subject_type: str, subject_id: str, recipients: dict[str, NotificationKind],
              comment_id: Optional[str] = None, skip_if_unread: bool = False, ping_delay: float = 0) -> None:
        recipients = {user_id: kind for user_id, kind in recipients.items() if user_id and user_id != actor_id}
        if not recipients:
            return
        prefs = self.db.get_notification_prefs(list(recipients))
        rows = [
            {
                'user_id': user_id, 'kind': kind.value, 'actor_id': actor_id,
                'subject_type': subject_type, 'subject_id': subject_id, 'comment_id': comment_id,
            }
            for user_id, kind in recipients.items() if NotificationPreferences.allows(prefs.get(user_id), kind)
        ]
        notified = self.db.create_notifications(rows, skip_if_unread=skip_if_unread)
        RealtimeBroadcaster().notifications_changed(notified, delay=ping_delay)
