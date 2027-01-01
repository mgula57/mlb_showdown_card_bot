from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta

from ..simulation.schedule import Schedule


@dataclass(frozen=True)
class ScheduledGame:
    game_index: int   # 1-BASED, IN PLAY ORDER
    day: int          # 1-BASED
    home_key: str
    away_key: str


class LeagueSchedule:
    """A balanced round robin played as series.

    Built with the circle method: every "round" pairs each team with one opponent (a team sits
    out when the count is odd), and each pairing plays a `series_length`-game series on
    consecutive days, so on any day a team plays at most once. Rounds repeat until every team has
    `games_per_team` games or no pairing can be added without passing it. Each series is hosted
    by whichever of its two teams has had fewer home games so far, which keeps home games level.
    """

    def __init__(self, team_keys: list[str], games_per_team: int, series_length: int = 3) -> None:
        if len(team_keys) < 2:
            raise ValueError("A schedule needs at least 2 teams")
        self.team_keys = list(team_keys)
        self.games_per_team = games_per_team
        self.series_length = series_length

    def _rounds(self) -> list[list[tuple[str, str]]]:
        """One cycle of circle-method rounds: each a list of team pairings (the order only breaks
        hosting ties - see `games`)."""
        keys = self.team_keys + ([None] if len(self.team_keys) % 2 else [])
        n = len(keys)
        rounds = []
        for r in range(n - 1):
            pairings = []
            for i in range(n // 2):
                a, b = keys[i], keys[n - 1 - i]
                if a is None or b is None:
                    continue
                pairings.append((a, b) if (r + i) % 2 == 0 else (b, a))
            rounds.append(pairings)
            keys = [keys[0], keys[-1]] + keys[1:-1]  # ROTATE EVERYONE BUT THE FIRST
        return rounds

    def games(self) -> list[ScheduledGame]:
        played = {key: 0 for key in self.team_keys}
        home_games = {key: 0 for key in self.team_keys}
        games: list[ScheduledGame] = []
        day = 0
        cycle = 0
        rounds = self._rounds()
        while min(played.values()) < self.games_per_team:
            added_this_cycle = 0
            for pairings in rounds:
                # PICK EACH SERIES' HOST ONCE, BEFORE ITS FIRST GAME
                series = [
                    (a, b) if home_games[a] < home_games[b] or (home_games[a] == home_games[b] and cycle % 2 == 0) else (b, a)
                    for a, b in pairings
                ]
                for game_number in range(self.series_length):
                    day += 1
                    added_today = 0
                    for home, away in series:
                        if played[home] >= self.games_per_team or played[away] >= self.games_per_team:
                            continue
                        games.append(ScheduledGame(game_index=len(games) + 1, day=day, home_key=home, away_key=away))
                        played[home] += 1
                        played[away] += 1
                        home_games[home] += 1
                        added_today += 1
                    if added_today == 0:
                        day -= 1  # NOBODY PLAYED - DON'T LEAVE AN EMPTY DAY ON THE CALENDAR
                    added_this_cycle += added_today
            if added_this_cycle == 0:
                break  # EVERY REMAINING PAIRING WOULD PUSH SOMEONE PAST THE TARGET
            cycle += 1
        return games


class MlbLeagueSchedule:
    """A real MLB season's games, each club's played by the league team that took it.

    The API lists a postponed game under both dates and leaves out some that were never made up, so clubs
    come out a game or two apart. `_balanced` drops and adds games between the clubs that are off until
    everyone plays the season's usual number.
    """

    FULL_SEASON = 162

    def __init__(self, year: int, key_by_club: dict[str, str], games: list[tuple[date, str, str]] | None = None) -> None:
        """`games` is `(date, home club, away club)` rows; left out, they're the real season's."""
        if games is None:
            games = [(game.date, game.home_team_name, game.away_team_name) for game in Schedule(year=year).games]
        self.key_by_club = key_by_club
        self._games = self._balanced(games)

    @property
    def start_date(self) -> date:
        return self._games[0][0]

    @property
    def games_per_team(self) -> int:
        return max(self._counts(self._games).values())

    @staticmethod
    def _counts(games: list[tuple[date, str, str]]) -> Counter:
        return Counter(club for _, home, away in games for club in (home, away))

    @classmethod
    def _balanced(cls, games: list[tuple[date, str, str]]) -> list[tuple[date, str, str]]:
        games = sorted(games, key=lambda game: game[0])
        counts = cls._counts(games)
        target = min(Counter(counts.values()).most_common(1)[0][0], cls.FULL_SEASON)

        def drop(index: int) -> None:
            _, home, away = games.pop(index)
            counts.subtract((home, away))

        # EXTRA GAMES: BETWEEN TWO CLUBS THAT ARE BOTH OVER, A DAY THEY'RE LISTED TWICE FIRST. A CLUB STILL OVER
        # GIVES UP ITS LAST GAME INSTEAD, WHICH LEAVES THE OTHER CLUB SHORT FOR THE NEXT STEPS
        while over := {club for club in counts if counts[club] > target}:
            both = [index for index, (_, home, away) in enumerate(games) if home in over and away in over]
            same_day = Counter((day, frozenset((home, away))) for day, home, away in games)
            drop(max(both, key=lambda index: (same_day[(games[index][0], frozenset(games[index][1:]))], index)) if both
                 else max(index for index, (_, home, away) in enumerate(games) if home in over or away in over))

        # MISSING GAMES: ON THE LAST DAY BOTH CLUBS ARE OFF. ONE CLUB SHORT BY TWO SPLITS UP A GAME BETWEEN TWO OTHERS
        busy = {(day, club) for day, home, away in games for club in (home, away)}
        days = sorted({day for day, _, _ in games}, reverse=True)
        while short := sorted((club for club in counts if counts[club] < target), key=lambda club: counts[club]):
            if len(short) == 1:
                if target - counts[short[0]] < 2:
                    break  # AN ODD NUMBER OF CLUB-GAMES CAN'T COME OUT EVEN
                drop(max(index for index, game in enumerate(games) if short[0] not in game))
                continue
            home, away = short[:2]
            day = next((day for day in days if (day, home) not in busy and (day, away) not in busy), days[0])
            games.append((day, home, away))
            busy |= {(day, home), (day, away)}
            counts.update((home, away))
        return sorted(games, key=lambda game: game[0])

    def games(self) -> list[ScheduledGame]:
        return [
            ScheduledGame(game_index=index, day=(day - self.start_date).days + 1, home_key=self.key_by_club[home], away_key=self.key_by_club[away])
            for index, (day, home, away) in enumerate(self._games, start=1)
        ]
