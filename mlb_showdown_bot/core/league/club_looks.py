"""Showing a league's teams as the MLB clubs whose schedules they play (the `uses_club_looks` league setting): STL in
Cardinals red, whatever the team calls itself. Names and logos stay the team's own.

A season's teams take their club's look while the season is being drafted or set up. Once it starts the abbreviation is
what its schedule and stats are kept under, so the look stays until the next one.
"""

from typing import Optional

from ..shared.team import Team
from .alignment import LeagueAlignment
from .rules import LeagueRules
from .settings import LeagueSettings


class LeagueClubLooks:
    """The club look of each of a league's slots. None of them have one when the setting's off, or the league isn't on an MLB schedule."""

    def __init__(self, db, league: dict) -> None:
        self.db = db
        self.league = league
        self.settings = LeagueSettings(**(league.get('settings') or {}))
        self.alignment = LeagueAlignment(self.settings)

    @property
    def is_on(self) -> bool:
        return bool(self.league.get('uses_club_looks')) and self.settings.is_mlb_schedule

    @staticmethod
    def look(club_code: str, year: int) -> dict[str, str]:
        """A club's abbreviation and colors in `year`."""
        def rgb(is_secondary: bool) -> str:
            red, green, blue, *_ = Team(club_code).color(year=year, is_secondary=is_secondary)
            return f'rgb({red}, {green}, {blue})'
        return {'abbreviation': club_code, 'primary_color': rgb(False), 'secondary_color': rgb(True)}

    def for_slot(self, slot: dict) -> Optional[dict[str, str]]:
        code = self.alignment.club_code(slot) if self.is_on else None
        return self.look(code, self.settings.schedule_year) if code else None

    def on_entries(self, entries: list[dict], slots: list[dict]) -> list[dict]:
        """Teams entered for the next season, as they'll look in it. Only for show: they're still their managers' own."""
        if not self.is_on:
            return entries
        slot_by_id = {slot['slot_id']: slot for slot in slots}
        return [{**entry, **(self.for_slot(slot_by_id[entry['slot_id']]) or {})} if entry['slot_id'] in slot_by_id else entry for entry in entries]

    @classmethod
    def apply(cls, db, league: dict, season: dict) -> None:
        """Give `season`'s teams their clubs' looks, or their own back if they no longer get one. Does nothing once the season has started."""
        if season['status'] not in db.LEAGUE_LOOK_STATUSES:
            return
        looks = cls(db, LeagueRules.in_season(league, season))
        by_slot = {slot['slot_id']: looks.for_slot(slot) for slot in db.get_league_slots(league['league_id'])} if looks.is_on else {}
        db.set_league_team_looks(season['season_id'], {slot_id: look for slot_id, look in by_slot.items() if look})
