"""The yearly recap ("2026 Showdown Recap"): each signed-in user's custom card builds, teams and simulated
seasons for a calendar year, plus site-wide trends.

- `internal.recap_builds` (view): the one definition of a countable build. Successful builds only, with
  a `player_key` and `card_key` that hold up for prospects and manual cards (no bref id).
- `internal.recap_user`: one row per (year, user). Card slides are in `payload`, team and sim ones in `gm`;
  each is null for a user who didn't use that part of the site.
- `internal.recap_community`: one row per year.

`YearlyRecap.build()` fills both tables and is safe to re-run; `showdown_bot database build_yearly_recap`
runs it. Pages only read the tables, since the source query is far too slow for a request.

Days and months are UTC, which is how builds are logged.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from statistics import mean
from typing import Iterable, Optional

from psycopg2.extras import Json, RealDictCursor, execute_values

from .postgres_db import PostgresDB


# ------------------------------------------------------------------------
# MARK: USER STATS
# ------------------------------------------------------------------------

@dataclass(frozen=True)
class RecapBuild:
    """One row of `internal.recap_builds`, without the points (read separately, they're slow)."""
    id: int
    user_id: str
    created_on: datetime
    player_key: str
    card_key: str
    name: str
    season: str
    set: str
    team: Optional[str]
    decade: Optional[int]
    has_image: bool
    has_photo: bool


@dataclass
class RecapCard:
    """Every build one user made of the same card (player + season + set), oldest first."""
    builds: list[RecapBuild] = field(default_factory=list)
    points: Optional[int] = None

    @property
    def latest(self) -> RecapBuild:
        return self.builds[-1]

    @property
    def image_build_id(self) -> Optional[int]:
        """The newest build with an image the user hasn't hidden, preferring ones with a player photo."""
        visible = [build for build in reversed(self.builds) if build.has_image]
        return next((build.id for build in visible if build.has_photo), visible[0].id if visible else None)

    @property
    def has_photo(self) -> bool:
        return any(build.has_image and build.has_photo for build in self.builds)

    def as_dict(self) -> dict:
        latest = self.latest
        return {
            'name': latest.name, 'season': latest.season, 'set': latest.set, 'team': latest.team,
            'points': self.points, 'builds': len(self.builds), 'build_id': self.image_build_id,
        }


class UserRecap:
    """One user's year. Cards are what's ranked and shared; builds (re-renders included) are secondary."""

    FULL_RECAP_MIN_CARDS = 3
    TOP_COUNT = 5
    FEATURED_CARD_COUNT = 12

    def __init__(self, year: int, builds: Iterable[RecapBuild]) -> None:
        self.year = year
        self.builds = sorted(builds, key=lambda build: (build.created_on, build.id))
        self.cards: dict[str, RecapCard] = defaultdict(RecapCard)
        for build in self.builds:
            self.cards[build.card_key].builds.append(build)

    @property
    def unique_cards(self) -> int:
        return len(self.cards)

    @property
    def is_full(self) -> bool:
        return self.unique_cards >= self.FULL_RECAP_MIN_CARDS

    @property
    def set_builds(self) -> Counter:
        return Counter(build.set for build in self.builds)

    def _card_counts(self, attribute: str) -> Counter:
        """Unique cards per value of a build attribute, leaving out cards that have none."""
        values = (getattr(card.latest, attribute) for card in self.cards.values())
        return Counter(value for value in values if value is not None)

    def _longest_streak(self) -> int:
        days = sorted({build.created_on.date() for build in self.builds})
        longest = current = 0
        previous: Optional[date] = None
        for day in days:
            current = current + 1 if previous and day - previous == timedelta(days=1) else 1
            longest = max(longest, current)
            previous = day
        return longest

    def _top_players(self, builders_by_player: Counter) -> list[dict]:
        cards_by_player: dict[str, list[RecapCard]] = defaultdict(list)
        for card in self.cards.values():
            cards_by_player[card.latest.player_key].append(card)
        players = []
        for player_key, cards in cards_by_player.items():
            cards.sort(key=lambda card: (not card.has_photo, -len(card.builds)))
            names = Counter(build.name for card in cards for build in card.builds)
            players.append({
                'name': names.most_common(1)[0][0],
                'builds': sum(len(card.builds) for card in cards),
                'cards': len(cards),
                'other_builders': max(builders_by_player[player_key] - 1, 0),
                'build_id': next((card.image_build_id for card in cards if card.image_build_id), None),
            })
        players.sort(key=lambda player: (-player['builds'], -player['cards'], player['name']))
        return players[:self.TOP_COUNT]

    def _featured_cards(self) -> list[dict]:
        """Cards the user can put on their share graphic: ones with a photo, then most built, then highest points."""
        cards = [card for card in self.cards.values() if card.image_build_id]
        cards.sort(key=lambda card: (not card.has_photo, -len(card.builds), -(card.points or 0), card.latest.name))
        return [card.as_dict() for card in cards[:self.FEATURED_CARD_COUNT]]

    def payload(self, builders_by_player: Counter, percentile: Optional[int]) -> dict:
        months = Counter(build.created_on.month for build in self.builds)
        scored = [card for card in self.cards.values() if card.points is not None]
        best = max(scored, key=lambda card: card.points, default=None)
        return {
            'tier': 'full' if self.is_full else 'short',
            'first_build_on': self.builds[0].created_on.date().isoformat(),
            'totals': {
                'cards': self.unique_cards,
                'builds': len(self.builds),
                'players': len({build.player_key for build in self.builds}),
                'active_days': len({build.created_on.date() for build in self.builds}),
                'longest_streak': self._longest_streak(),
            },
            'percentile': percentile,
            'months': [{'month': month, 'builds': months[month]} for month in range(1, 13)],
            'busiest_month': max(months, key=lambda month: (months[month], -month)),
            'top_players': self._top_players(builders_by_player),
            'sets': [{'set': name, 'builds': builds} for name, builds in self.set_builds.most_common()],
            'teams': [{'team': team, 'cards': cards} for team, cards in self._card_counts('team').most_common(self.TOP_COUNT)],
            'decades': [{'decade': decade, 'cards': cards} for decade, cards in self._card_counts('decade').most_common()],
            'best_card': best.as_dict() if best else None,
            'average_points': round(sum(card.points for card in scored) / len(scored)) if scored else None,
            'builder_type': BuilderType.of(self) if self.is_full else None,
            'featured_cards': self._featured_cards(),
        }


class BuilderType:
    """The user's builder label: the first rule they meet, rarest habits first. Returns a key plus the
    number that earned it; the wording belongs to the page."""

    @classmethod
    def of(cls, recap: UserRecap) -> dict:
        cards = recap.unique_cards
        latest = [card.latest for card in recap.cards.values()]

        def top_share(values: Iterable) -> int:
            counts = Counter(value for value in values if value is not None)
            return cls._pct(max(counts.values(), default=0), cards)

        old_cards = cls._pct(sum(build.decade is not None and build.decade < 1990 for build in latest), cards)
        current_cards = cls._pct(sum(build.season == str(recap.year) for build in latest), cards)
        sets = len({build.set for build in latest})
        builds_per_card = round(len(recap.builds) / cards, 1)

        rules = (
            ('superfan', top_share(build.player_key for build in latest), 40),
            ('homer', top_share(build.team for build in latest), 40),
            ('time_traveler', old_cards, 50),
            ('perfectionist', builds_per_card, 4),
            ('completionist', sets, 7),
            ('season_ticket_holder', current_cards, 60),
            ('set_purist', top_share(build.set for build in latest), 80),
        )
        for key, value, minimum in rules:
            if value >= minimum:
                return {'key': key, 'value': value}
        return {'key': 'all_rounder', 'value': sets}

    @staticmethod
    def _pct(part: int, whole: int) -> int:
        return round(100 * part / whole) if whole else 0


# ------------------------------------------------------------------------
# MARK: TEAMS AND SIMS
# ------------------------------------------------------------------------

@dataclass(frozen=True)
class SimSeason:
    """One simulated season played with a team the user built."""
    user_id: str
    team_name: str
    year: int
    wins: int
    losses: int
    made_playoffs: bool
    is_champion: bool

    @property
    def win_pct(self) -> float:
        return self.wins / max(self.wins + self.losses, 1)


@dataclass
class GmRecap:
    """One user's year in the Team Builder and season sims."""
    teams: int = 0
    seasons: list[SimSeason] = field(default_factory=list)

    def _average(self, attribute: str) -> float:
        return mean(getattr(season, attribute) for season in self.seasons)

    def averages(self) -> Optional[dict]:
        """Unrounded, so the site-wide numbers can average them again."""
        if not self.seasons:
            return None
        return {
            'wins': self._average('wins'),
            'losses': self._average('losses'),
            'playoff_pct': 100 * self._average('made_playoffs'),
            'champion_pct': 100 * self._average('is_champion'),
        }

    @staticmethod
    def _rounded(averages: Optional[dict]) -> Optional[dict]:
        return averages and {key: round(value) for key, value in averages.items()}

    def payload(self) -> dict:
        # By win rate, since some seasons are shorter than others
        best = max(self.seasons, key=lambda season: (season.win_pct, season.wins, season.is_champion), default=None)
        return {
            'teams': self.teams,
            'seasons': len(self.seasons),
            'championships': sum(season.is_champion for season in self.seasons),
            'averages': self._rounded(self.averages()),
            'best_season': best and {
                'team': best.team_name, 'year': best.year, 'wins': best.wins, 'losses': best.losses, 'is_champion': best.is_champion,
            },
        }

    @classmethod
    def community(cls, gms: Iterable['GmRecap']) -> Optional[dict]:
        """Site-wide totals. Averages count each user once, not each season: a few users sim so many
        seasons that they'd otherwise set the numbers for everyone."""
        gms = list(gms)
        if not gms:
            return None
        averages = [gm.averages() for gm in gms if gm.seasons]
        return {
            'gms': len(gms),
            'teams': sum(gm.teams for gm in gms),
            'seasons': sum(len(gm.seasons) for gm in gms),
            'championships': sum(season.is_champion for gm in gms for season in gm.seasons),
            'averages': cls._rounded({key: mean(entry[key] for entry in averages) for key in averages[0]} if averages else None),
        }


# ------------------------------------------------------------------------
# MARK: JOB
# ------------------------------------------------------------------------

class YearlyRecap:

    # Players without a bref id are named by whoever built them, so they're only listed site-wide once
    # this many users built them: nobody's one-off custom name shows up on everyone else's recap
    MIN_PLAYER_BUILDERS = 5
    TOP_PLAYERS = 10
    TOP_TEAMS = 10
    # One user with at least this share of a top player's builds gets a (nameless) shout-out
    SUPERFAN_MIN_SHARE = 0.5
    POINTS_CHUNK = 2000

    VIEW_SQL = r"""
        DROP VIEW IF EXISTS internal.recap_builds;
        CREATE VIEW internal.recap_builds AS
        SELECT b.*, concat_ws('|', b.player_key, b.season, b.set) AS card_key
        FROM (
            SELECT
                id,
                nullif(user_id, '') AS user_id,
                created_on,
                coalesce(nullif(bref_id, ''), 'name:' || lower(trim(name))) AS player_key,
                trim(name) AS name,
                upper(trim(year)) AS season,
                set,
                -- Placeholder codes, not clubs
                CASE WHEN team NOT IN ('MLB', 'MILB', 'TBD', 'PRO') THEN nullif(team, '') END AS team,
                CASE WHEN trim(year) ~ '^\d{4}$' THEN (left(trim(year), 3) || '0')::int END AS decade,
                -- is_hidden is null, not false, on some databases
                era,
                (storage_path IS NOT NULL AND is_hidden IS NOT TRUE) AS has_image,
                -- Built without a player photo: the card shows a placeholder
                (image_source IS DISTINCT FROM 'EMPTY') AS has_photo,
                CASE WHEN card_result->>'points' ~ '^\d+$' THEN (card_result->>'points')::int END AS points
            FROM internal.log_custom_card_bot
            WHERE nullif(error, '') IS NULL
              AND nullif(trim(name), '') IS NOT NULL
              AND year IS NOT NULL
              AND set IS NOT NULL
        ) b
    """

    TABLES_SQL = """
        CREATE TABLE IF NOT EXISTS internal.recap_user (
            recap_year integer NOT NULL,
            user_id text NOT NULL,
            payload jsonb,
            gm jsonb,
            generated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (recap_year, user_id)
        );
        ALTER TABLE internal.recap_user ALTER COLUMN payload DROP NOT NULL;
        ALTER TABLE internal.recap_user ADD COLUMN IF NOT EXISTS gm jsonb;
        CREATE TABLE IF NOT EXISTS internal.recap_community (
            recap_year integer PRIMARY KEY,
            payload jsonb NOT NULL,
            generated_at timestamptz NOT NULL DEFAULT now()
        );
    """

    def __init__(self, db: PostgresDB, year: int) -> None:
        self.db = db
        self.year = year

    @property
    def _bounds(self) -> tuple[date, date]:
        return date(self.year, 1, 1), date(self.year + 1, 1, 1)

    # -- write ------------------------------------------------------------

    def ensure_schema(self) -> None:
        with self.db.transaction() as cur:
            cur.execute(self.VIEW_SQL)
            cur.execute(self.TABLES_SQL)

    def build(self) -> dict:
        """Recompute the year for everyone, replacing what was there in one transaction. Returns the
        community payload."""
        self.ensure_schema()
        with self.db.transaction() as cur:
            # One pass over the big log table; everything after reads this copy
            cur.execute("""
                CREATE TEMP TABLE recap_scan ON COMMIT DROP AS
                SELECT id, user_id, created_on, player_key, card_key, name, season, set, team, decade, era, has_image, has_photo
                FROM internal.recap_builds
                WHERE created_on >= %s AND created_on < %s
            """, self._bounds)

            totals = self._site_totals(cur)
            if not totals['builds']:
                raise ValueError(f"No builds found in {self.year}, so the existing recap was left as is")

            recaps = self._user_recaps(cur)
            self._load_points(cur, recaps.values())
            builders_by_player = self.builders_by_player(recaps.values())
            percentiles = self.percentiles({user_id: recap.unique_cards for user_id, recap in recaps.items()})
            payloads = {
                user_id: recap.payload(builders_by_player, percentiles[user_id])
                for user_id, recap in recaps.items()
            }
            gms = self._gm_recaps(cur)
            community = {
                **totals,
                'gm': GmRecap.community(gms.values()),
                'builders': len(recaps),
                'builder_types': dict(Counter(payload['builder_type']['key'] for payload in payloads.values() if payload['builder_type'])),
            }

            cur.execute("DELETE FROM internal.recap_user WHERE recap_year = %s", (self.year,))
            execute_values(
                cur, "INSERT INTO internal.recap_user (recap_year, user_id, payload, gm) VALUES %s",
                [
                    (
                        self.year, user_id,
                        Json(payloads[user_id]) if user_id in payloads else None,
                        Json(gms[user_id].payload()) if user_id in gms else None,
                    )
                    for user_id in sorted(payloads.keys() | gms.keys())
                ],
            )
            cur.execute("DELETE FROM internal.recap_community WHERE recap_year = %s", (self.year,))
            cur.execute("INSERT INTO internal.recap_community (recap_year, payload) VALUES (%s, %s)", (self.year, Json(community)))
        return community

    @classmethod
    def _site_totals(cls, cur) -> dict:
        """Counts over every build, signed in or not."""
        cur.execute("""
            SELECT count(*), max(created_on)::date, min(created_on) FILTER (WHERE user_id IS NOT NULL)::date
            FROM recap_scan
        """)
        builds, through, signed_in_since = cur.fetchone()
        cur.execute("SELECT extract(month FROM created_on)::int, set, count(*) FROM recap_scan GROUP BY 1, 2")
        month_sets: dict[int, Counter] = defaultdict(Counter)
        for month, set_name, count in cur.fetchall():
            month_sets[month][set_name] = count
        sets = sum(month_sets.values(), Counter())
        cur.execute("SELECT team, count(*) FROM recap_scan WHERE team IS NOT NULL GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT %s", (cls.TOP_TEAMS,))
        teams = cur.fetchall()
        cur.execute("SELECT era, count(*) FROM recap_scan WHERE era IS NOT NULL GROUP BY 1 ORDER BY 2 DESC, 1")
        eras = cur.fetchall()
        cur.execute("""
            WITH top AS (
                SELECT player_key, mode() WITHIN GROUP (ORDER BY name) AS name, count(*) AS builds
                FROM recap_scan
                GROUP BY player_key
                HAVING player_key NOT LIKE 'name:%%' OR count(DISTINCT user_id) >= %s
                ORDER BY 3 DESC, 2
                LIMIT %s
            )
            SELECT name, builds, coalesce((
                SELECT count(*) FROM recap_scan s
                WHERE s.player_key = top.player_key AND s.user_id IS NOT NULL
                GROUP BY s.user_id ORDER BY 1 DESC LIMIT 1
            ), 0)
            FROM top ORDER BY 2 DESC, 1
        """, (cls.MIN_PLAYER_BUILDERS, cls.TOP_PLAYERS))
        players = cur.fetchall()
        return {
            'builds': builds,
            'through': through.isoformat() if through else None,
            # Builds weren't tied to accounts before this day, so personal stats start here
            'signed_in_since': signed_in_since.isoformat() if signed_in_since else None,
            'months': [
                {'month': month, 'builds': month_sets[month].total(), 'sets': dict(month_sets[month])}
                for month in range(1, 13)
            ],
            'sets': [{'set': name, 'builds': count} for name, count in sets.most_common()],
            'teams': [{'team': team, 'builds': count} for team, count in teams],
            'eras': [{'era': era, 'builds': count} for era, count in eras],
            'top_players': [
                {'name': name, 'builds': count, 'superfan_builds': cls.superfan_builds(count, most_by_one_user)}
                for name, count, most_by_one_user in players
            ],
        }

    @classmethod
    def superfan_builds(cls, builds: int, most_by_one_user: int) -> Optional[int]:
        """The top user's builds of a player, if that one user made most of them."""
        return most_by_one_user if most_by_one_user >= builds * cls.SUPERFAN_MIN_SHARE else None

    def _user_recaps(self, cur) -> dict[str, UserRecap]:
        cur.execute("""
            SELECT id, user_id, created_on, player_key, card_key, name, season, set, team, decade, has_image, has_photo
            FROM recap_scan WHERE user_id IS NOT NULL
        """)
        columns = [column.name for column in cur.description]
        builds: dict[str, list[RecapBuild]] = defaultdict(list)
        for row in cur.fetchall():
            build = RecapBuild(**dict(zip(columns, row)))
            builds[build.user_id].append(build)
        return {user_id: UserRecap(self.year, user_builds) for user_id, user_builds in builds.items()}

    def _gm_recaps(self, cur) -> dict[str, GmRecap]:
        gms: dict[str, GmRecap] = defaultdict(GmRecap)
        # Teams saved with no cards don't count as built, nor do the copies made for CPU teams in a league
        cur.execute("""
            SELECT user_id, count(*)
            FROM internal.user_teams t
            WHERE created_at >= %s AND created_at < %s AND user_id <> '' AND source = 'user'
              AND creation_source IS DISTINCT FROM 'league_cpu'
              AND EXISTS (SELECT 1 FROM internal.user_team_roster r WHERE r.team_id = t.team_id)
            GROUP BY 1
        """, self._bounds)
        for user_id, teams in cur.fetchall():
            gms[user_id].teams = teams
        # No team means the user watched real clubs play, so the record isn't theirs
        cur.execute("""
            SELECT user_id, team_name, year, wins, losses, coalesce(made_playoffs, false), coalesce(is_champion, false)
            FROM internal.sim_season
            WHERE created_at >= %s AND created_at < %s AND user_id <> '' AND team_id IS NOT NULL
        """, self._bounds)
        for row in cur.fetchall():
            season = SimSeason(*row)
            gms[season.user_id].seasons.append(season)
        return dict(gms)

    def _load_points(self, cur, recaps: Iterable[UserRecap]) -> None:
        """Points come out of the large `card_result` json, so read only each card's latest build,
        a chunk at a time to stay clear of the statement timeout."""
        cards = {card.latest.id: card for recap in recaps for card in recap.cards.values()}
        ids = sorted(cards)
        for start in range(0, len(ids), self.POINTS_CHUNK):
            cur.execute("SELECT id, points FROM internal.recap_builds WHERE id = ANY(%s)", (ids[start:start + self.POINTS_CHUNK],))
            for build_id, points in cur.fetchall():
                cards[build_id].points = points

    # -- signed-in trends -----------------------------------------------------

    @staticmethod
    def builders_by_player(recaps: Iterable[UserRecap]) -> Counter:
        """Distinct users who built each player."""
        return Counter(player for recap in recaps for player in {build.player_key for build in recap.builds})

    @staticmethod
    def percentiles(cards_by_user: dict[str, int]) -> dict[str, Optional[int]]:
        """Percent of other builders each user made more unique cards than."""
        others = len(cards_by_user) - 1
        if others < 1:
            return {user_id: None for user_id in cards_by_user}
        users_at = Counter(cards_by_user.values())
        below, running = {}, 0
        for cards in sorted(users_at):
            below[cards] = running
            running += users_at[cards]
        return {user_id: 100 * below[cards] // others for user_id, cards in cards_by_user.items()}

    # -- read -------------------------------------------------------------

    def _fetch(self, query: str, params: tuple) -> list[dict]:
        # Not `execute_query`: it swallows errors, which would read as "no recap"
        if not self.db.connection:
            raise RuntimeError("No database connection")
        with self.db.connection.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, params)
            return cur.fetchall()

    def community(self) -> Optional[dict]:
        rows = self._fetch("SELECT payload FROM internal.recap_community WHERE recap_year = %s", (self.year,))
        return rows[0]['payload'] if rows else None

    def user(self, user_id: str) -> Optional[dict]:
        """The user's `payload` (cards) and `gm` (teams and sims); either can be null."""
        rows = self._fetch("SELECT payload, gm FROM internal.recap_user WHERE recap_year = %s AND user_id = %s", (self.year, user_id))
        return rows[0] if rows else None

    def card_image_paths(self, user_id: str, payload: dict) -> dict[int, dict]:
        """Storage paths for the cards in a user's payload, looked up live so a card hidden after the
        recap was built doesn't appear."""
        cards = [*payload['top_players'], *payload['featured_cards'], payload['best_card'] or {}]
        ids = sorted({card['build_id'] for card in cards if card.get('build_id')})
        rows = self._fetch("""
            SELECT id, storage_path, thumbnail_storage_path
            FROM internal.log_custom_card_bot
            WHERE id = ANY(%s) AND user_id = %s AND is_hidden IS NOT TRUE AND storage_path IS NOT NULL
        """, (ids, user_id))
        return {row['id']: row for row in rows}
