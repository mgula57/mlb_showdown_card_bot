"""Where each slot sits in its league: the MLB club whose schedule it plays, its division, and which clubs'
cards it may use. A league only uses the ones its settings turn on.
"""

import random
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import date
from functools import lru_cache
from typing import Collection, Iterable, Optional

from ..mlb_stats_api import MLBStatsAPI
from ..shared.team import Team
from ..simulation.schedule import league_abbreviation, normalized_team_abbr
from ..simulation.standings import Standings
from .draft import DraftError
from .settings import LeagueSettings


@dataclass(frozen=True)
class MlbClub:
    abbreviation: str  # THE CARD ARCHIVE'S CODE FOR THE CLUB THAT SEASON
    name: str
    league: str        # AL | NL
    division: str      # "AL EAST"


class MlbClubs:
    """The 30 clubs of an MLB season, and the codes each franchise's cards have carried."""

    FIRST_YEAR = 1900
    DIVISION_ORDER = ('EAST', 'CENTRAL', 'WEST')

    @staticmethod
    @lru_cache(maxsize=None)  # A FAILED LOOKUP RAISES, SO IT ISN'T KEPT
    def for_year(year: int) -> tuple[MlbClub, ...]:
        """A season's clubs by division, East to West. Raises DraftError when MLB can't say."""
        clubs = []
        for team in MLBStatsAPI().teams.get_teams(season=year) or []:
            league = league_abbreviation(team.league)
            if league not in ('AL', 'NL') or team.division is None or team.abbreviation is None:
                continue
            clubs.append(MlbClub(normalized_team_abbr(team.abbreviation, year), team.name, league, Standings.division_name(team, league)))
        if not clubs:
            raise DraftError(f"Couldn't load the {year} MLB clubs. Try again in a minute.")

        def order(club: MlbClub) -> tuple:
            region = club.division.split()[-1]
            return club.league, MlbClubs.DIVISION_ORDER.index(region) if region in MlbClubs.DIVISION_ORDER else len(MlbClubs.DIVISION_ORDER), club.name

        return tuple(sorted(clubs, key=order))

    @staticmethod
    @lru_cache(maxsize=None)
    def franchise_codes(abbreviation: str) -> tuple[str, ...]:
        """Every code a club's franchise has had: MON and WSN for either one."""
        years = range(MlbClubs.FIRST_YEAR, date.today().year + 1)
        for team in Team:
            codes = {team.for_year(year).value for year in years}
            if len(codes) > 1 and abbreviation in codes:
                return tuple(sorted(codes))
        return (abbreviation,)


class LeagueAlignment:
    """One league's clubs, divisions and card limits by slot. A slot row carries `mlb_club`, `division` and `card_teams`."""

    def __init__(self, settings: LeagueSettings) -> None:
        self.settings = settings

    # MARK: Clubs and card limits

    def clubs(self) -> tuple[MlbClub, ...]:
        """The clubs this league picks from, for schedules or card limits. Empty when it uses neither."""
        if self.settings.is_mlb_schedule:
            return MlbClubs.for_year(self.settings.schedule_year)
        return MlbClubs.for_year(date.today().year) if self.settings.card_team_limit == 'custom' else ()

    def limit_clubs(self, slot: dict) -> list[str]:
        """The franchises a slot's cards are limited to, as club codes. Empty means no limit (or none set yet)."""
        match self.settings.card_team_limit:
            case 'club':
                return [slot['mlb_club']] if slot.get('mlb_club') else []
            case 'custom':
                return list(slot.get('card_teams') or [])
            case _:
                return []

    def allowed_card_teams(self, slot: dict) -> Optional[list[str]]:
        """Every team code a slot's cards may have, its franchises' old ones included. None = any."""
        clubs = self.limit_clubs(slot)
        return sorted({code for club in clubs for code in MlbClubs.franchise_codes(club)}) if clubs else None

    def home_club(self, card_teams: Collection[str]) -> Optional[str]:
        """The one club of the league's whose franchise covers every team code in `card_teams`, None if there isn't one."""
        codes = set(card_teams)
        return next((club.abbreviation for club in self.clubs() if codes and codes <= set(MlbClubs.franchise_codes(club.abbreviation))), None)

    def needs_club(self, slot: dict) -> bool:
        return self.settings.is_mlb_schedule and not slot.get('mlb_club')

    def club_code(self, slot: dict) -> Optional[str]:
        """A slot's club as the schedule's season names it. The slot may have it under the code from another year."""
        codes = {club.abbreviation for club in self.clubs()}
        club = slot.get('mlb_club')
        if club is None or club in codes:
            return club
        return next((code for code in MlbClubs.franchise_codes(club) if code in codes), None)

    def division(self, slot: dict) -> Optional[str]:
        """A slot's division, ignoring one the league has since dropped."""
        return slot.get('division') if slot.get('division') in self.settings.divisions else None

    # MARK: Starting a season

    def place(self, slots: list[dict], open_seats: int, rng: random.Random) -> list[dict]:
        """`{mlb_club, division}` for each of `slots` and then each of `open_seats` CPU teams still to be added.
        CPU teams take whatever clubs are left; teams without a division go to the smallest ones. Raises
        DraftError when a manager still has to pick a club or the league can't fill the schedule."""
        slots = slots + [{'user_id': None}] * open_seats
        clubs: list[Optional[str]] = [None] * len(slots)
        divisions = [self.division(slot) for slot in slots]

        if self.settings.is_mlb_schedule:
            every_club = [club.abbreviation for club in self.clubs()]
            if len(slots) != len(every_club):
                raise DraftError(f"The {self.settings.schedule_year} MLB schedule needs {len(every_club)} teams, but this league has {len(slots)}. "
                                 "Fill the open seats, or turn on CPU teams.")
            waiting = list(dict.fromkeys(slot['display_name'] for slot in slots if slot.get('user_id') and self.needs_club(slot)))
            if waiting:
                raise DraftError(f"Still waiting on an MLB club from {', '.join(waiting)}.")
            clubs = [self.club_code(slot) for slot in slots]
            left = [club for club in every_club if club not in clubs]
            rng.shuffle(left)
            clubs = [club or left.pop() for club in clubs]
        elif self.settings.divisions:
            sizes = Counter({name: 0 for name in self.settings.divisions})
            sizes.update(division for division in divisions if division)
            for index, division in enumerate(divisions):
                if division is None:
                    divisions[index] = min(self.settings.divisions, key=lambda name: sizes[name])
                    sizes[divisions[index]] += 1
        return [{'mlb_club': club, 'division': division} for club, division in zip(clubs, divisions)]

    def standings_groups(self, slots: Iterable[dict], key_by_slot: dict[str, str]) -> tuple[Optional[dict[str, list[str]]], dict[str, str]]:
        """`(divisions, leagues)`: division name -> its teams' schedule keys (None without divisions), and
        schedule key -> AL or NL (empty without an MLB schedule)."""
        if self.settings.is_mlb_schedule:
            club_by_code = {club.abbreviation: club for club in self.clubs()}
            divisions: dict[str, list[str]] = {name: [] for name in dict.fromkeys(club.division for club in club_by_code.values())}
            leagues = {}
            for slot in slots:
                club = club_by_code[self.club_code(slot)]
                divisions[club.division].append(key_by_slot[slot['slot_id']])
                leagues[key_by_slot[slot['slot_id']]] = club.league
            return divisions, leagues
        if not self.settings.divisions:
            return None, {}
        divisions = {name: [] for name in self.settings.divisions}
        for slot in slots:
            divisions[self.division(slot) or self.settings.divisions[0]].append(key_by_slot[slot['slot_id']])
        return {name: keys for name, keys in divisions.items() if keys}, {}

    def payload(self) -> list[dict]:
        return [asdict(club) for club in self.clubs()]
