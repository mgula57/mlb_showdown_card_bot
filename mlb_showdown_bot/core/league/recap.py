"""What a manager's team did in the games simmed since they last looked, for the replay the league page opens with."""

from typing import Optional

from .season import LeagueSeasonRunner


class LeagueRecap:
    """The unwatched stretch of one season for one slot's team."""

    # A FEW GAMES AREN'T MUCH OF A REPLAY, SO A DAY OR TWO WAITS AND JOINS THE NEXT BATCH. EVERY POSTSEASON GAME COUNTS
    MIN_REGULAR_GAMES = 3

    def __init__(self, league: dict, season: dict, league_slot: dict, team: dict) -> None:
        self.league = league
        self.season = season
        self.league_slot = league_slot
        self.team = team

    @property
    def seen_day(self) -> int:
        """The last day of this season the manager has watched."""
        slot = self.league_slot
        return slot['recap_day'] if slot['recap_season'] == self.season['season_number'] else 0

    @property
    def is_caught_up(self) -> bool:
        watched_later = self.league_slot['recap_season'] > self.season['season_number']
        return watched_later or self.seen_day >= self.season['last_day']

    @classmethod
    def is_worth_replaying(cls, regular: int, postseason: int) -> bool:
        """Whether this many unwatched games get a replay."""
        return postseason > 0 or regular >= cls.MIN_REGULAR_GAMES

    def payload(self, games: list[dict], state: dict) -> Optional[dict]:
        """Every game the team has played so far, with the new ones marked, or None when there isn't enough new
        to replay. `games` is the team's `get_league_games` rows; `state` only needs `year` and `start_date`."""
        if self.is_caught_up:
            return None
        key = self.team['abbreviation']
        final = [game for game in games if game['status'] == 'final']
        new = [game for game in final if game['day'] > self.seen_day]
        if not self.is_worth_replaying(regular=sum(game['round'] == 'REG' for game in new), postseason=sum(game['round'] != 'REG' for game in new)):
            return None
        wins = losses = 0
        lines = []
        for game in final:
            is_home = game['home_key'] == key
            scored, allowed = (game['home_score'], game['away_score']) if is_home else (game['away_score'], game['home_score'])
            is_regular = game['round'] == 'REG'
            if is_regular:
                wins, losses = wins + (scored > allowed), losses + (scored < allowed)
            lines.append({
                'date': LeagueSeasonRunner._date(state, game['day']).isoformat(),
                'round': game['round'],
                'opponent': game['away_key'] if is_home else game['home_key'],
                'is_home': is_home,
                'runs_scored': scored,
                'runs_allowed': allowed,
                'is_win': scored > allowed,
                # THE REGULAR-SEASON RECORD AFTER THIS GAME; THE POSTSEASON LEAVES IT ALONE
                'wins': wins,
                'losses': losses,
                'is_new': game['day'] > self.seen_day,
            })
        return {
            'slot_id': self.league_slot['slot_id'],
            'season_number': self.season['season_number'],
            'through_day': self.season['last_day'],
            'games_per_team': (self.season.get('config') or {}).get('games_per_team'),
            'team': self.team,
            'games': lines,
        }
