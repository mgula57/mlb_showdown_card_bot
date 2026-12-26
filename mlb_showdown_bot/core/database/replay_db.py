"""`PostgresDB` for machines that can reach HTTPS but not Postgres itself (e.g. a Claude cloud
session, where the Supabase connector can run SQL but port 5432/6543 is blocked).

Two swaps make the ordinary code paths work unchanged:

- **SQL is written out and replayed.** Each statement is rendered to `<dir>/<env>/<key>.sql`. If
  `<key>.json` sits next to it, those rows are the result; if not, `PendingQueries` is raised so the
  caller can report which statements to run. Run them, save the output as the `.json`, and rerun the
  same command. A recorded INSERT is replayed rather than repeated, so reruns are safe.
- **Cards come from the public site API**, cached under `<dir>/cards/`: card rows are far too big to
  pass around by hand. Note that this is always the live site's card data, whatever the env.

Use a fresh directory per batch of work: a recorded read is never refreshed.
"""

import hashlib
import json
import re
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Iterator, Optional
from uuid import UUID

import requests
from psycopg2 import extensions, extras, sql

from ..card.showdown_player_card import ShowdownPlayerCard
from .postgres_db import PostgresDB

_PLACEHOLDER = re.compile(r'%(?:\((\w+)\)s|s|%)')
_WRITE = re.compile(r'\b(INSERT|UPDATE|DELETE|ALTER|CREATE|DROP|TRUNCATE)\b', re.IGNORECASE)
# The Supabase connector wraps rows as {"result": "...<untrusted-data-UUID>\n[rows]\n</untrusted-data-UUID>..."}
_CONNECTOR_ROWS = re.compile(r'<(untrusted-data-[0-9a-f-]+)>\s*(\[.*\])\s*</\1>', re.DOTALL)


class SqlRenderer:
    """Renders a psycopg2 query plus its values to plain SQL text without a connection (psycopg2's
    own `mogrify`/`as_string` need a live one)."""

    @classmethod
    def render(cls, query: 'str | sql.Composable', values: 'tuple | list | dict | None' = None) -> str:
        text = cls._compose(query)
        if values is None:
            return text
        positional: Iterator[Any] = iter(()) if isinstance(values, dict) else iter(values)

        def substitute(match: re.Match) -> str:
            if match.group(0) == '%%':
                return '%'
            return cls.literal(values[match.group(1)] if match.group(1) else next(positional))

        rendered = _PLACEHOLDER.sub(substitute, text)
        if next(positional, None) is not None:
            raise ValueError("More values than placeholders in query")
        return rendered

    @classmethod
    def _compose(cls, query: 'str | sql.Composable') -> str:
        if isinstance(query, str):
            return query
        if isinstance(query, sql.Composed):
            return ''.join(cls._compose(part) for part in query.seq)
        if isinstance(query, sql.SQL):
            return query.string
        if isinstance(query, sql.Identifier):
            return '.'.join('"' + part.replace('"', '""') + '"' for part in query.strings)
        if isinstance(query, sql.Literal):
            # A literal's text can hold a '%', which must survive placeholder substitution
            return cls.literal(query.wrapped).replace('%', '%%')
        raise TypeError(f"Can't render {type(query).__name__}")

    @classmethod
    def literal(cls, value: Any) -> str:
        if value is None:
            return 'NULL'
        if isinstance(value, bool):
            return 'TRUE' if value else 'FALSE'
        if isinstance(value, (int, float)):
            return str(value)
        if isinstance(value, extras.Json):
            return cls._quote(json.dumps(value.adapted, ensure_ascii=False))
        if isinstance(value, dict):
            return cls._quote(json.dumps(value, ensure_ascii=False))
        if isinstance(value, tuple):
            return f"({', '.join(cls.literal(v) for v in value)})"
        if isinstance(value, list):
            return f"ARRAY[{', '.join(cls.literal(v) for v in value)}]" if value else "'{}'"
        if isinstance(value, (str, UUID, date, datetime)):
            return cls._quote(str(value))
        raise TypeError(f"Can't render a {type(value).__name__} value")

    @staticmethod
    def _quote(text: str) -> str:
        """Standard-conforming string literal: only the quote itself needs escaping."""
        if '\x00' in text:
            raise ValueError("SQL text can't hold a NUL character")
        return "'" + text.replace("'", "''") + "'"


@dataclass
class PendingQuery:
    """A statement with no recorded result yet."""
    sql_path: Path
    is_write: bool

    @property
    def result_path(self) -> Path:
        return self.sql_path.with_suffix('.json')


class PendingQueries(BaseException):
    """Raised when a statement has to be run elsewhere before the command can go on. A
    BaseException so the `except Exception` fallbacks in `PostgresDB` can't turn "not run yet"
    into "no rows"."""

    def __init__(self, queries: list[PendingQuery]) -> None:
        super().__init__(f"{len(queries)} statement(s) waiting for a result")
        self.queries = queries


class ReplayCursor:
    """The slice of the DB-API cursor `PostgresDB` uses, answering from recorded results."""

    def __init__(self, directory: Path, as_dicts: bool) -> None:
        self.directory = directory
        self.as_dicts = as_dicts
        self.rows: list[dict] = []

    def __enter__(self) -> 'ReplayCursor':
        return self

    def __exit__(self, *_) -> None:
        pass

    def execute(self, query, values=None) -> None:
        statement = SqlRenderer.render(query, values).strip()
        key = hashlib.sha256(statement.encode()).hexdigest()[:12]
        pending = PendingQuery(sql_path=self.directory / f"{key}.sql", is_write=bool(_WRITE.search(statement)))
        if not pending.result_path.exists():
            self.directory.mkdir(parents=True, exist_ok=True)
            pending.sql_path.write_text(statement + '\n')
            raise PendingQueries([pending])
        self.rows = self.parse_result(pending.result_path.read_text())

    @staticmethod
    def parse_result(text: str) -> list[dict]:
        """Rows from a result file: a bare JSON array, or the connector's raw response."""
        payload = json.loads(text)
        if isinstance(payload, dict) and isinstance(payload.get('result'), str):
            match = _CONNECTOR_ROWS.search(payload['result'])
            if match is None:
                raise ValueError("No rows found in the connector response")
            payload = json.loads(match.group(2))
        if not isinstance(payload, list) or not all(isinstance(row, dict) for row in payload):
            raise ValueError("A result file must hold a JSON array of row objects")
        return payload

    def _shape(self, row: dict) -> 'dict | tuple':
        return row if self.as_dicts else tuple(row.values())

    def fetchone(self):
        return self._shape(self.rows.pop(0)) if self.rows else None

    def fetchall(self) -> list:
        rows, self.rows = self.rows, []
        return [self._shape(row) for row in rows]


class ReplayConnection:
    autocommit = True

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def cursor(self, cursor_factory: Optional[type[extensions.cursor]] = None) -> ReplayCursor:
        return ReplayCursor(self.directory, as_dicts=cursor_factory is extras.RealDictCursor)

    def close(self) -> None:
        pass


class PublicCardApi:
    """Read-only card lookups against the public site, cached on disk. Every uncached call adds a
    row to the site's search / card-view logs, hence the cache."""

    BASE_URL = 'https://www.showdownbot.com/api'
    SOURCE = 'challenge_cli'

    def __init__(self, cache_dir: Path) -> None:
        self.cache_dir = cache_dir

    def _post(self, route: str, payload: dict) -> Any:
        key = hashlib.sha256(json.dumps([route, payload], sort_keys=True).encode()).hexdigest()[:12]
        cache_path = self.cache_dir / f"{key}.json"
        if cache_path.exists():
            return json.loads(cache_path.read_text())
        response = requests.post(f"{self.BASE_URL}{route}", json=payload, timeout=60)
        response.raise_for_status()
        data = response.json()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(data))
        return data

    def search(self, filters: dict) -> list[dict]:
        rows = self._post('/cards/search', filters)
        if not isinstance(rows, list):
            raise RuntimeError(f"Card search failed: {rows}")
        return rows

    def by_ids(self, card_ids: list[str]) -> dict[str, dict]:
        return self._post('/cards/by_ids', {'ids': card_ids, 'src': self.SOURCE})['cards']


class ReplayPostgresDB(PostgresDB):
    """See the module docstring. Only what the challenge commands touch is covered; anything else
    that reads cards straight from SQL still renders a statement, just an impractically large one."""

    parallel_reads = True  # Cards are independent HTTP calls here, not queries on one connection

    def __init__(self, directory: Path, is_archive: bool = False) -> None:
        super().__init__(skip_connection=True, is_archive=is_archive)
        directory = Path(directory)
        self.connection = ReplayConnection(directory / ('prod' if is_archive else 'dev'))
        self.card_api = PublicCardApi(directory / 'cards')

    @contextmanager
    def transaction(self):
        """Nothing to commit here: a rerun resumes from the recorded results instead."""
        yield

    def remember(self, key: str, compute: Callable[[], Any]) -> Any:
        """The first non-None JSON-able value computed for `key` in this folder. Without it, a rerun
        that picked another random year or club would ask for a second, different INSERT."""
        path = self.connection.directory / f"{key}.remembered"
        if path.exists():
            return json.loads(path.read_text())
        value = compute()
        if value is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(value))
        return value

    def execute_query(self, query, filter_values=None) -> list[dict]:
        with self.connection.cursor(cursor_factory=extras.RealDictCursor) as cursor:
            cursor.execute(query, filter_values)
            return cursor.fetchall()

    def fetch_card_list(self, filters: dict = {}, user_id: Optional[str] = None) -> list[dict]:
        return self.card_api.search(filters)

    def fetch_cards_by_ids(self, card_ids: list[str]) -> dict[str, ShowdownPlayerCard]:
        return {card_id: ShowdownPlayerCard(**card) for card_id, card in self.card_api.by_ids(card_ids).items()}
