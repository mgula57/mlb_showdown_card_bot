"""A league across its seasons: every team's record, the all-time leaders, the record book and one card's career in it."""

from collections import defaultdict
from dataclasses import dataclass
from typing import Callable, Optional

from ..shared.player_position import PlayerType
from ..simulation.stats import StatCategory, Stats, load_woba_weights
from .card_runs import LeagueDefense
from .player_lines import LeaguePlayerLines
from .season import LeagueSeasonRunner
from .season_totals import LeagueSeasonTotals


@dataclass(frozen=True)
class LeaderBoard:
    category: StatCategory
    label: str
    player_type: PlayerType
    is_rate: bool = False       # NEEDS ENOUGH PLAYING TIME TO COUNT
    is_low_best: bool = False


class LeagueHistory:

    LEADERS_SHOWN = 10
    BOARDS = [
        LeaderBoard(StatCategory.HOMERUNS, 'Home runs', PlayerType.HITTER),
        LeaderBoard(StatCategory.BA, 'Batting average', PlayerType.HITTER, is_rate=True),
        LeaderBoard(StatCategory.OPS, 'OPS', PlayerType.HITTER, is_rate=True),
        LeaderBoard(StatCategory.HITS, 'Hits', PlayerType.HITTER),
        LeaderBoard(StatCategory.RBI, 'RBI', PlayerType.HITTER),
        LeaderBoard(StatCategory.SB, 'Stolen bases', PlayerType.HITTER),
        LeaderBoard(StatCategory.WINS, 'Wins', PlayerType.PITCHER),
        LeaderBoard(StatCategory.ERA, 'ERA', PlayerType.PITCHER, is_rate=True, is_low_best=True),
        LeaderBoard(StatCategory.WHIP, 'WHIP', PlayerType.PITCHER, is_rate=True, is_low_best=True),
        LeaderBoard(StatCategory.SO, 'Strikeouts', PlayerType.PITCHER),
        LeaderBoard(StatCategory.IP, 'Innings', PlayerType.PITCHER),
        LeaderBoard(StatCategory.SAVES, 'Saves', PlayerType.PITCHER),
    ]
    # SHOWN AS LEADERS, WITH THE KIND OF PLAYER WHO WINS THEM
    AWARD_BOARDS = {'mvp': PlayerType.HITTER, 'cy_young': PlayerType.PITCHER, 'gold_gloves': PlayerType.HITTER, 'silver_sluggers': PlayerType.HITTER}
    AWARD_LABELS = {'mvp': 'MVP', 'cy_young': 'Cy Young', 'rookie_of_year': 'Rookie of the Year', 'silver_sluggers': 'Silver Slugger',
                    'gold_gloves': 'Gold Glove'}
    SERIES_LABELS = {'CS': 'Championship Series MVP', 'WS': 'World Series MVP'}

    def __init__(self, team_rows: list[dict]) -> None:
        """`team_rows` are `get_league_team_seasons`', every season's. Test seasons only show on a card's own page
        (`card`), and never count toward anything."""
        self.test_seasons = {row['season_number'] for row in team_rows if row['is_test']}
        self.teams = self._counted(team_rows)
        self.team_by_season = {(row['season_number'], row['slot_id']): row for row in team_rows}

    def _counted(self, rows: list[dict]) -> list[dict]:
        """The `rows` that aren't from a test season."""
        return [row for row in rows if row['season_number'] not in self.test_seasons]

    @property
    def _finished(self) -> list[dict]:
        return [row for row in self.teams if row['status'] == 'complete']

    # MARK: Standings

    def standings(self) -> list[dict]:
        """Each slot's seasons added up, best record first."""
        by_slot: dict[str, list[dict]] = defaultdict(list)
        for row in self.teams:
            by_slot[row['slot_id']].append(row)
        standings = []
        for slot_id, seasons in by_slot.items():
            wins, losses = sum(row['wins'] for row in seasons), sum(row['losses'] for row in seasons)
            finishes = [row['finish'] for row in seasons if row['status'] == 'complete']
            standings.append({
                'slot_id': slot_id,
                'latest': seasons[-1],
                'wins': wins,
                'losses': losses,
                'win_pct': round(wins / max(wins + losses, 1), 3),
                'runs_scored': sum(row['runs_scored'] for row in seasons),
                'runs_allowed': sum(row['runs_allowed'] for row in seasons),
                'championships': finishes.count(LeagueSeasonTotals.CHAMPION),
                'pennants': sum(self._won_pennant(row) for row in seasons),
                'division_titles': sum(row['is_division_winner'] for row in seasons),
                'playoff_trips': sum(row['playoff_seed'] is not None for row in seasons),
                'seasons': [self._season_line(row) for row in seasons],
            })
        return sorted(standings, key=lambda team: (team['win_pct'], team['wins']), reverse=True)

    @staticmethod
    def _won_pennant(row: dict) -> bool:
        """It got to the final. A champion without a postseason had no pennant to win."""
        return row['playoff_seed'] is not None and row['finish'] in ('WS', LeagueSeasonTotals.CHAMPION)

    @staticmethod
    def _season_line(row: dict) -> dict:
        return {key: row[key] for key in ('season_number', 'season_name', 'status', 'wins', 'losses', 'finish', 'playoff_seed', 'is_division_winner',
                                          'name', 'abbreviation', 'user_id', 'manager')}

    # MARK: Leaders

    def leaders(self, player_rows: list[dict]) -> dict[str, list[dict]]:
        """`career` and `season` boards from every regular-season player row. A player's cards are each their own entry."""
        player_rows = self._counted(player_rows)
        careers: dict[str, list[dict]] = defaultdict(list)
        for row in player_rows:
            careers[row['card_id']].append(row)
        # A CAREER RATE HAS TO HOLD UP OVER HALF THE LEAGUE'S SEASONS
        league_seasons = sum(max(row['wins'] + row['losses'] for row in self.teams if row['season_number'] == number) for number in {row['season_number'] for row in self.teams}) / 162
        return {
            'career': self._boards([(rows, LeaguePlayerLines.total(rows)) for rows in careers.values()], lambda _: max(league_seasons / 2, min(league_seasons, 1))),
            'season': self._boards([([row], LeaguePlayerLines.stats(row)) for row in player_rows], lambda rows: self._season_length(rows[0])),
        }

    def _season_length(self, row: dict) -> float:
        team = self.team_by_season[(row['season_number'], row['slot_id'])]
        return (team['wins'] + team['losses']) / 162

    def _boards(self, lines: list[tuple[list[dict], Stats]], seasons_needed: Callable[[list[dict]], float]) -> list[dict]:
        boards = []
        for board in self.BOARDS:
            entries = []
            for rows, stats in lines:
                if stats.player_type != board.player_type or (board.is_rate and not self._qualifies(stats, seasons_needed(rows))):
                    continue
                value = stats.stat(board.category)
                if value or board.is_rate:
                    entries.append((float(value), rows))
            entries.sort(key=lambda entry: entry[0], reverse=not board.is_low_best)
            boards.append({
                'key': board.category.value, 'label': board.label, 'player_type': board.player_type.value,
                'entries': [
                    {**self._leader(value, rows), 'per_season': None if board.is_rate else self._per_season(board.category, rows)}
                    for value, rows in entries[:self.LEADERS_SHOWN]
                ],
            })
        return [board for board in boards if board['entries']]

    def _per_season(self, category: StatCategory, rows: list[dict]) -> Optional[float]:
        """A counting stat's average over the regular seasons that are finished. None before the first one is."""
        finished = [row for row in rows if self.team_by_season[(row['season_number'], row['slot_id'])]['status'] in ('postseason', 'complete')]
        if not finished:
            return None
        return round(float(LeaguePlayerLines.total(finished).stat(category)) / len({row['season_number'] for row in finished}), 1)

    @staticmethod
    def _qualifies(stats: Stats, seasons: float) -> bool:
        if stats.player_type == PlayerType.HITTER:
            return stats.stat(StatCategory.PA) >= LeagueSeasonRunner.FULL_SEASON_MIN_PA * seasons
        return stats.stat(StatCategory.IP) >= LeagueSeasonRunner.FULL_SEASON_MIN_IP * seasons

    def _leader(self, value: float, rows: list[dict]) -> dict:
        seasons = sorted({row['season_number'] for row in rows})
        team_rows = [self.team_by_season[(row['season_number'], row['slot_id'])] for row in rows]
        teams = {team['slot_id']: team['abbreviation'] for team in team_rows}
        return {
            'card_id': rows[-1]['card_id'], 'card_year': rows[-1]['card_year'], 'name': rows[-1]['name'], 'value': round(value, 3),
            'teams': list(teams.values()), 'managers': list(dict.fromkeys(team['manager'] for team in team_rows)),
            'seasons': seasons,
        }

    # MARK: Awards

    def gold_gloves(self, player_rows: list[dict]) -> dict[int, list[dict]]:
        """Season -> the rows of each league's best fielder at every position, once the season is over. The highest
        rating among regulars there wins, then whoever played it more. A player is only up for their main position."""
        spots = [spot for group in LeagueDefense.GROUP_SPOTS.values() for spot in group]
        best: dict[tuple, tuple[tuple[float, float], dict]] = {}
        for row in player_rows:
            team = self.team_by_season[(row['season_number'], row['slot_id'])]
            played = row.get('positions_played') or {}
            if team['status'] != 'complete' or row['player_type'] != PlayerType.HITTER.value or not played:
                continue
            spot = max(played, key=played.get)
            rating = (row.get('fielding') or {}).get(spot)
            if spot not in spots or rating is None or played[spot] < LeagueSeasonRunner.FULL_SEASON_MIN_PA * self._season_length(row):
                continue
            key, score = (row['season_number'], team.get('league'), spot), (rating, played[spot])
            if key not in best or score > best[key][0]:
                best[key] = (score, row)
        winners: dict[int, list[dict]] = defaultdict(list)
        for (season_number, _, _), (_, row) in best.items():
            winners[season_number].append(row)
        return winners

    def with_gold_gloves(self, awards: dict[int, Optional[dict]], player_rows: list[dict]) -> dict[int, dict]:
        """Each season's saved awards, plus its Gold Gloves. The sim itself doesn't pick those."""
        gloves = self.gold_gloves(player_rows)
        return {number: {**(season or {}), 'gold_gloves': [
            {'player': {'id': row['card_id'], 'team': self.team_by_season[(number, row['slot_id'])]['team_key']}} for row in gloves.get(number, [])
        ]} for number, season in awards.items()}

    def award_leaders(self, awards: dict[int, dict], player_rows: list[dict]) -> list[dict]:
        """Who has won each award the most, the latest winner first in a tie. `awards` are `with_gold_gloves`'."""
        rows_by_card: dict[tuple[int, str], list[dict]] = defaultdict(list)
        for row in player_rows:
            rows_by_card[(row['season_number'], row['card_id'])].append(row)
        boards = []
        for key, player_type in self.AWARD_BOARDS.items():
            won: dict[str, list[dict]] = defaultdict(list)
            for season_number, season in sorted(awards.items()):
                if season_number in self.test_seasons:
                    continue
                for winner in season.get(key) or []:
                    player = winner['player']
                    rows = rows_by_card.get((season_number, player['id']))
                    if rows:  # MORE THAN ONE TEAM CAN HAVE THE SAME CARD
                        won[player['id']].append(next(
                            (row for row in rows if self.team_by_season[(season_number, row['slot_id'])]['team_key'] == player.get('team')), rows[-1]))
            entries = sorted(won.values(), key=lambda rows: (len(rows), rows[-1]['season_number']), reverse=True)
            if entries:
                boards.append({
                    'key': key, 'label': f'{self.AWARD_LABELS[key]}s', 'player_type': player_type.value,
                    'entries': [{**self._leader(len(rows), rows), 'per_season': None} for rows in entries[:self.LEADERS_SHOWN]],
                })
        return boards

    # MARK: Records

    def records(self, extreme_games: dict[str, dict]) -> list[dict]:
        """The best and worst seasons and games. Season totals only count once the season is over."""
        done = self._finished
        by_season = [
            ('Most wins', done, lambda row: row['wins'], max),
            ('Fewest wins', done, lambda row: row['wins'], min),
            ('Longest win streak', self.teams, lambda row: row['longest_win_streak'], max),
            ('Longest losing streak', self.teams, lambda row: row['longest_losing_streak'], max),
            ('Most runs scored', done, lambda row: row['runs_scored'], max),
            ('Fewest runs allowed', done, lambda row: row['runs_allowed'], min),
            ('Best run differential', done, lambda row: row['runs_scored'] - row['runs_allowed'], max),
            ('Most playoff wins', done, lambda row: row['postseason_wins'], max),
        ]
        records = []
        for label, rows, amount, best in by_season:
            value = best((amount(row) for row in rows), default=None)
            if value is None or (best is max and value <= 0):
                continue
            holders = [row for row in rows if amount(row) == value]
            records.append({'label': label, 'value': f"{value:+d}" if 'differential' in label else str(value), 'holders': [
                {'season_number': row['season_number'], 'slot_id': row['slot_id'], 'abbreviation': row['abbreviation'], 'name': row['name'],
                 'manager': row['manager']} for row in holders
            ]})
        for key, label in (('margin', 'Biggest blowout'), ('runs', 'Most runs in a game')):
            game = extreme_games.get(key)
            if game is None:
                continue
            is_home = game['home_score'] > game['away_score']
            winner, loser = (game['home_key'], game['away_key']) if is_home else (game['away_key'], game['home_key'])
            high, low = max(game['home_score'], game['away_score']), min(game['home_score'], game['away_score'])
            team = next((row for row in self.teams if row['season_number'] == game['season_number'] and row['team_key'] == winner), None)
            if team is not None:
                records.append({'label': label, 'value': f'{high}-{low}', 'holders': [{
                    'season_number': game['season_number'], 'slot_id': team['slot_id'], 'abbreviation': winner, 'name': team['name'],
                    'manager': team['manager'], 'opponent': loser,
                }]})
        return records

    # MARK: Cards

    def card(self, rows: list[dict], season_sums: list[dict], years: dict[str, int], awards: dict[int, Optional[dict]]) -> dict:
        """One card's whole time in the league, whichever teams had it. Test seasons are listed, but aren't in its totals or awards. `rows` are its own, both stages, oldest first;
        `season_sums` each season's league totals; `years` the stats year each season uses; `awards` each season's
        (`with_gold_gloves`)."""
        league = {
            (row['season_id'], row['player_type']): Stats(id='', player_type=PlayerType(row['player_type']), totals=row['totals']) for row in season_sums
        }
        by_team: dict[tuple[int, str], dict[str, dict]] = defaultdict(dict)
        for row in rows:
            by_team[(row['season_number'], row['slot_id'])][row['stage']] = row
        seasons = []
        for (season_number, slot_id), stages in sorted(by_team.items(), key=lambda item: item[0][0], reverse=True):
            row = next(iter(stages.values()))
            team = self.team_by_season[(season_number, slot_id)]
            weights = load_woba_weights(years[row['season_id']])
            regular, postseason = stages.get(LeagueSeasonTotals.REGULAR), stages.get(LeagueSeasonTotals.POSTSEASON)
            seasons.append({
                'season_number': season_number,
                'season_name': team['season_name'],
                'is_test': team['is_test'],
                'slot_id': slot_id,
                'team': {key: team[key] for key in ('team_id', 'name', 'abbreviation', 'primary_color', 'secondary_color')},
                'manager': team['manager'],
                'regular': LeaguePlayerLines.values(LeaguePlayerLines.stats(regular), league.get((row['season_id'], row['player_type'])), weights) if regular else None,
                'postseason': LeaguePlayerLines.values(LeaguePlayerLines.stats(postseason)) if postseason else None,
            })
        return {
            **{key: rows[-1][key] for key in ('card_id', 'card_source', 'card_year', 'card_team', 'name', 'player_type', 'points', 'command')},
            'seasons': seasons,
            'regular': self._total(self._counted(rows), LeagueSeasonTotals.REGULAR),
            'postseason': self._total(self._counted(rows), LeagueSeasonTotals.POSTSEASON),
            'awards': self._card_awards(rows[-1]['card_id'], awards),
        }

    @staticmethod
    def _total(rows: list[dict], stage: str) -> Optional[dict]:
        matching = [row for row in rows if row['stage'] == stage]
        return LeaguePlayerLines.values(LeaguePlayerLines.total(matching)) if matching else None

    def _card_awards(self, card_id: str, awards: dict[int, Optional[dict]]) -> list[dict]:
        won = []
        for season_number, season in sorted(awards.items(), reverse=True):
            if season_number in self.test_seasons:
                continue
            season = season or {}
            for key, label in self.AWARD_LABELS.items():
                won += [{'season_number': season_number, 'label': label} for winner in season.get(key) or [] if winner['player']['id'] == card_id]
            won += [{'season_number': season_number, 'label': self.SERIES_LABELS.get(winner['round'], 'Series MVP')}
                    for winner in season.get('series_mvps') or [] if winner['player']['id'] == card_id]
        return won
