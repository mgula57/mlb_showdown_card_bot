"""One row per team and per player for a league season, kept beside the season so reports can read many
seasons without opening each one's whole sim state."""

from collections import defaultdict
from typing import Iterable, Optional

from ..shared.player_position import PlayerType, PositionSlot
from ..simulation.matchup_odds import MatchupOdds
from ..simulation.player import SimPlayer
from ..simulation.rules import SEASON_RULES, GameRules
from ..simulation.stats import StatCategory, real_card_id
from ..simulation.team import SimTeam
from .bracket import BracketConfig, LeagueBracket


class LeagueSeasonTotals:
    """A season so far, as rows for `league_team_season` and `league_player_season`."""

    REGULAR, POSTSEASON = 'REG', 'POST'
    CHAMPION = 'CHAMPION'

    def __init__(self, state: dict, teams: dict[str, SimTeam], team_rows: list[dict], builder_teams: Iterable, games: list[dict],
                 is_complete: bool, champion_key: Optional[str], rules: GameRules = SEASON_RULES) -> None:
        """`team_rows` are `get_league_teams`', and `games` every final game. `champion_key` is None until there is one.
        `rules` are what its games were played under."""
        self.state = state
        self.rules = rules
        self.teams = teams
        self.games = sorted(games, key=lambda game: game['game_index'])
        self.is_complete = is_complete
        self.champion_key = champion_key
        self.bracket = LeagueBracket.from_state(state['bracket']) if state.get('bracket') else None
        slot_by_team = {row['team_id']: row['slot_id'] for row in team_rows}
        self.slots = {key: slot_by_team[team_id] for key, team_id in state['team_keys'].items() if team_id in slot_by_team}
        key_by_team = {team_id: key for key, team_id in state['team_keys'].items()}
        self.roster = {  # (SCHEDULE KEY, CARD ID) -> ITS ROSTER SLOT
            (key_by_team[team.team_id], slot.card_id): slot
            for team in builder_teams if team.team_id in key_by_team for slot in team.roster
        }

    # ------------------------------------------------------------------
    # MARK: - TEAMS
    # ------------------------------------------------------------------

    def team_records(self) -> list[dict]:
        division_by_key = {key: name for name, keys in (self.state.get('divisions') or {}).items() for key in keys}
        leagues = self.state.get('leagues') or {}
        is_regular_over = self.is_complete or bool(self.state.get('regular_records_final'))
        winners = self._division_winners() if is_regular_over else set()
        seeds = {key: self.bracket.display_seed(seed) for seed, key in self.bracket.seeds.items()} if self.bracket else {}
        rows = []
        for key, slot_id in self.slots.items():
            saved = self.state['teams'][key]
            win_streak, losing_streak = self._longest_streaks(key)
            postseason = [game for game in self._games_of(key) if game['round'] != self.REGULAR]
            postseason_wins = sum(self._is_win(game, key) for game in postseason)
            rows.append({
                'slot_id': slot_id,
                'team_key': key,
                'wins': saved.get('wins', 0),
                'losses': saved.get('losses', 0),
                'runs_scored': saved.get('runs_scored', 0),
                'runs_allowed': saved.get('runs_allowed', 0),
                'league': leagues.get(key),
                'division': division_by_key.get(key),
                'is_division_winner': key in winners,
                'playoff_seed': seeds.get(key),
                'finish': self._finish(key),
                'postseason_wins': postseason_wins,
                'postseason_losses': len(postseason) - postseason_wins,
                'longest_win_streak': win_streak,
                'longest_losing_streak': losing_streak,
                'fielding': saved.get('fielding'),
            })
        return rows

    def _finish(self, key: str) -> Optional[str]:
        """The last postseason round a team got to, CHAMPION for winning it all, or None for missing it."""
        if key == self.champion_key:
            return self.CHAMPION
        if self.bracket is None:
            return None
        labels = BracketConfig.round_labels(self.bracket.config.round_count)
        rounds = [
            series.round_index for series in self.bracket.series
            if not series.is_bye and key in (self.bracket.seeds.get(series.high_seed), self.bracket.seeds.get(series.low_seed))
        ]
        return labels[max(rounds)].value if rounds else None

    def _division_winners(self) -> set[str]:
        """Whoever finished first in each division. A postseason has already broken its ties, in its seeds."""
        order = {key: -seed for seed, key in self.bracket.seeds.items()} if self.bracket else {}

        def rank(key: str) -> tuple:
            saved = self.state['teams'][key]
            wins, losses = saved.get('wins', 0), saved.get('losses', 0)
            return wins / max(wins + losses, 1), wins, order.get(key, float('-inf')), saved.get('runs_scored', 0) - saved.get('runs_allowed', 0)
        return {max(keys, key=rank) for keys in (self.state.get('divisions') or {}).values() if keys}

    def _games_of(self, key: str) -> list[dict]:
        return [game for game in self.games if key in (game['home_key'], game['away_key'])]

    @staticmethod
    def _is_win(game: dict, key: str) -> bool:
        return (game['home_score'] > game['away_score']) == (game['home_key'] == key)

    def _longest_streaks(self, key: str) -> tuple[int, int]:
        longest = {True: 0, False: 0}
        current, last = 0, None
        for game in self._games_of(key):
            if game['round'] != self.REGULAR:
                continue
            is_win = self._is_win(game, key)
            current = current + 1 if is_win == last else 1
            last = is_win
            longest[is_win] = max(longest[is_win], current)
        return longest[True], longest[False]

    # ------------------------------------------------------------------
    # MARK: - PLAYERS
    # ------------------------------------------------------------------

    def player_records(self) -> list[dict]:
        players = {player.id: player for team in self.teams.values() for player in team.all_players}
        regular = self.state.get('player_totals') or {}
        expected = self._expected(players, regular)
        rows = []
        for stage, saved in ((self.REGULAR, regular), (self.POSTSEASON, self.state.get('postseason_player_totals') or {})):
            for player_id, stats in saved.items():
                player = players.get(player_id)
                key = stats.get('team')
                if key not in self.slots:
                    continue
                card_id = real_card_id(player_id)
                slot = self.roster.get((key, card_id))
                rows.append({
                    'slot_id': self.slots[key],
                    'card_id': card_id,
                    'stage': stage,
                    'player_type': stats['player_type'],
                    'player_id': (player.card.bref_id if player else None) or card_id,  # THE SAME FOR EVERY CARD OF A PLAYER
                    'name': stats['name'],
                    'card_year': str(player.card.year) if player else None,
                    'card_team': player.card.team.value if player and player.card.team else None,
                    'card_source': slot.card_source.value if slot and hasattr(slot.card_source, 'value') else (slot.card_source if slot else 'BOT'),
                    'points': stats.get('points') or 0,
                    'command': stats.get('command') or 0,
                    'position': stats.get('position'),
                    'roster_position': slot.roster_position.upper() if slot else None,
                    'totals': stats['totals'],
                    'positions_played': stats.get('positions_played') or {},
                    'fielding': {spot: player.defense_for_position_slot(PositionSlot(spot)) for spot in stats.get('positions_played') or {}} if player else {},
                    'expected': expected.get(player_id) if stage == self.REGULAR else None,
                })
        return rows

    def _expected(self, players: dict[str, SimPlayer], totals: dict[str, dict]) -> dict[str, dict[str, float]]:
        """Player -> the chance of each result per plate appearance, against everyone else's hitters or pitchers
        in proportion to how much they've played."""
        odds = MatchupOdds(self.rules)
        facing: dict[PlayerType, dict[str, list[tuple[SimPlayer, float]]]] = {PlayerType.HITTER: defaultdict(list), PlayerType.PITCHER: defaultdict(list)}
        for player_id, stats in totals.items():
            if player_id in players:
                player = players[player_id]
                facing[player.player_type][stats['team']].append((player, stats['totals'].get(StatCategory.PA.value, 0)))
        expected = {}
        for player_id, stats in totals.items():
            if player_id not in players:
                continue
            player = players[player_id]
            others = facing[PlayerType.PITCHER if player.player_type == PlayerType.HITTER else PlayerType.HITTER]
            opponents = [opponent for key, group in others.items() if key != stats['team'] for opponent in group]
            expected[player_id] = {result: round(chance, 5) for result, chance in odds.against(player, opponents).items()}
        return expected
