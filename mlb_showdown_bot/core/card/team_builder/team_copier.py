"""Copies users' tagged teams from one database to another (PROD to DEV), for testing with real rosters."""

from dataclasses import dataclass
from typing import Optional

from psycopg2.extras import RealDictCursor

from ...database.postgres_db import PostgresDB


@dataclass
class TeamCopy:
    """One team as it will land in the target."""
    team_id: str
    name: str
    columns: dict
    roster: list[dict]
    lineups: list[dict]
    missing_card_ids: list[str]
    is_update: bool


class TeamCopier:
    """A copy keeps its team id, so running it again updates it. The source is only read.

    - Owner: the target account with the same email, else the source's user id, which has no account there.
      It's then a public team by someone else, as it is in the source.
    - Not copied: likes, views, and links to a challenge or the team it was forked from.
    """

    COLUMNS = sorted(PostgresDB._USER_TEAM_FIELDS - {'origin_template_id', 'forked_from_id'}) + ['source', 'tags', 'created_at', 'updated_at']

    def __init__(self, source_db: PostgresDB, target_db: PostgresDB) -> None:
        if not source_db.connection or not target_db.connection:
            raise ValueError("Both databases must be connected.")
        self.source_db = source_db
        self.target_db = target_db

    @staticmethod
    def _query(db: PostgresDB, query: str, *params) -> list[dict]:
        with db.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, params)
            return [dict(row) for row in cur.fetchall()]

    def plan(self, tag: str, exclude: Optional[list[str]] = None) -> list[TeamCopy]:
        """What `apply` will write for the listed teams carrying `tag`. Read-only."""
        team_ids = [t['team_id'] for t in self.source_db.find_teams_for_tagging(tag=tag, exclude=exclude) if t['is_public'] and not t['is_archived']]
        if not team_ids:
            return []
        teams = self._query(self.source_db, f"""
            SELECT team_id::text AS team_id, user_id, {', '.join(self.COLUMNS)}
              FROM internal.user_teams WHERE team_id = ANY(%s::uuid[]) ORDER BY name
        """, team_ids)
        roster = self._query(self.source_db, """
            SELECT team_id::text AS team_id, card_id, card_source, roster_position, draft_order, pick_source
              FROM internal.user_team_roster WHERE team_id = ANY(%s::uuid[]) ORDER BY sort_order, id
        """, team_ids)
        lineup_slots = self._query(self.source_db, """
            SELECT team_id::text AS team_id, lineup_index, lineup_name, card_id, card_source, batting_order
              FROM internal.user_team_lineups WHERE team_id = ANY(%s::uuid[]) ORDER BY lineup_index, batting_order
        """, team_ids)

        existing = {row['team_id'] for row in self._query(
            self.target_db, "SELECT team_id::text AS team_id FROM internal.user_teams WHERE team_id = ANY(%s::uuid[])", team_ids)}
        card_ids = list({slot['card_id'] for slot in roster})
        found = {row['card_id'] for row in self._query(self.target_db, """
            SELECT card_id FROM card_bot WHERE card_id = ANY(%s) UNION SELECT card_id FROM card_wotc WHERE card_id = ANY(%s)
        """, card_ids, card_ids)}
        owners = self._owners(list({team['user_id'] for team in teams if team['user_id']}))

        copies = []
        for team in teams:
            team_id, user_id = team.pop('team_id'), team.pop('user_id')
            slots = [slot for slot in roster if slot['team_id'] == team_id]
            lineups: dict[int, dict] = {}
            for slot in lineup_slots:
                if slot['team_id'] == team_id:
                    lineups.setdefault(slot['lineup_index'], {'name': slot['lineup_name'], 'slots': []})['slots'].append(slot)
            copies.append(TeamCopy(
                team_id=team_id,
                name=team['name'],
                columns={**team, 'user_id': owners.get(user_id, user_id)},
                roster=slots,
                lineups=list(lineups.values()),
                missing_card_ids=[slot['card_id'] for slot in slots if slot['card_id'] not in found],
                is_update=team_id in existing,
            ))
        return copies

    def _owners(self, user_ids: list[str]) -> dict[str, str]:
        """Source user id -> target user id, for owners with an account under the same email in both."""
        emails = {row['email']: row['id'] for row in self._query(
            self.source_db, "SELECT id::text AS id, lower(email) AS email FROM auth.users WHERE id::text = ANY(%s) AND email IS NOT NULL", user_ids)}
        return {emails[row['email']]: row['id'] for row in self._query(
            self.target_db, "SELECT id::text AS id, lower(email) AS email FROM auth.users WHERE lower(email) = ANY(%s)", list(emails))}

    def apply(self, copies: list[TeamCopy]) -> None:
        """Write them all, or none if one fails."""
        with self.target_db._transaction() as cur:
            for copy in copies:
                columns = list(copy.columns)
                cur.execute(
                    f"""
                    INSERT INTO internal.user_teams (team_id, {', '.join(columns)})
                    VALUES (%s::uuid, {', '.join(['%s'] * len(columns))})
                    ON CONFLICT (team_id) DO UPDATE SET {', '.join(f'{column} = EXCLUDED.{column}' for column in columns)}
                    """,
                    [copy.team_id] + [PostgresDB._serialize_team_field(column, copy.columns[column]) for column in columns],
                )
                PostgresDB._upsert_roster(cur, copy.team_id, copy.roster)
                PostgresDB._upsert_lineups(cur, copy.team_id, copy.lineups)
