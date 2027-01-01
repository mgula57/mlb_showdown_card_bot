"""Which awards a league season shows: the ones its rules give out, once the whole season is over."""

from typing import Optional, get_args

from .settings import LeagueAward, LeagueSettings


class LeagueSeasonAwards:
    """The sim works out every award after each chunk. This decides what of that anyone sees, by the copy of the
    rules the season started with. `season` is a `league_season` row."""

    def __init__(self, season: dict) -> None:
        self.season = season
        self.is_final = season['status'] == 'complete'
        self.given = LeagueSettings(**((season.get('rules') or {}).get('settings') or {})).awards

    def visible(self, awards: Optional[dict]) -> Optional[dict]:
        """`awards` with the ones the league doesn't give out emptied. None until the postseason is over, or if it gives none."""
        if not awards or not self.is_final or not self.given:
            return None
        hidden = set(get_args(LeagueAward)) - set(self.given)
        return {key: [] if key in hidden else winners for key, winners in awards.items()}

    def visible_season(self) -> dict:
        """The season with only the awards to show, in its own `awards` and its summary's."""
        season = {**self.season, 'awards': self.visible(self.season.get('awards'))}
        if season.get('summary'):
            season['summary'] = {**season['summary'], 'awards': self.visible(season['summary'].get('awards'))}
        return season
