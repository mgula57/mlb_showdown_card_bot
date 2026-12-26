import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from .models import FictionalCardInfo, FictionalPlayer, FictionalTeam, is_fictional_id


class FictionalPlayerError(Exception):
    """A fictional player request the bot can't build. The message is shown to the user."""


# THE "(Hitter)"/"(Pitcher)" SUFFIX A TWO-WAY BUILD PUTS ON EACH SIDE'S NAME
TYPE_SUFFIX_PATTERN = re.compile(r'\s*\((hitter|hitting|pitcher|pitching)\)', flags=re.IGNORECASE)


class FictionalPlayerRegistry:
    """Every fictional player, loaded from `players/*.json` and `teams/*.json`.

    Adding a character is adding a file: see the README in this folder.
    """

    def __init__(self, folder: Optional[Path] = None) -> None:
        folder = folder or Path(__file__).parent
        self.teams: dict[str, FictionalTeam] = {path.stem: FictionalTeam(**json.loads(path.read_text())) for path in sorted((folder / 'teams').glob('*.json'))}
        self.players: dict[str, FictionalPlayer] = {}
        for path in sorted((folder / 'players').glob('*.json')):
            player = FictionalPlayer(**json.loads(path.read_text()))
            if player.team not in self.teams:
                raise ValueError(f"{path.name}: unknown team '{player.team}'")
            # AUTO IMAGES MATCH ON THE ID BEING ANYWHERE IN THE FILE NAME
            overlapping = next((other for other in self.players if other in player.id or player.id in other), None)
            if overlapping:
                raise ValueError(f"{path.name}: id '{player.id}' overlaps '{overlapping}', so they would share images")
            self.players[player.id] = player

    @classmethod
    @lru_cache(maxsize=1)
    def load(cls) -> 'FictionalPlayerRegistry':
        return cls()

    def team_for(self, player: FictionalPlayer) -> FictionalTeam:
        return self.teams[player.team]

    def card_info(self, player: FictionalPlayer, year: str) -> FictionalCardInfo:
        accolades = [accolade.upper() for accolade in player.seasons[year].accolades]
        return FictionalCardInfo(universe=player.universe, team=self.team_for(player), accolades=accolades, two_way_photo_framing=player.two_way_photo_framing)

    # ------------------------------------------------------------------------
    # SEARCH
    # ------------------------------------------------------------------------

    def search(self, query: str) -> list[dict[str, Any]]:
        """Player search rows for a name, universe, or either with a year (ex: 'pablo', 'backyard 1997')."""
        words = query.lower().split()
        years = [word for word in words if word.isdigit()]
        text = [word for word in words if not word.isdigit()]
        if not text:
            return []

        rows: list[dict[str, Any]] = []
        for player in self.players.values():
            searchable = f'{player.name} {player.universe}'.lower().split()
            if not all(any(part.startswith(word) for part in searchable) for word in text):
                continue
            # TWO-WAY SEASONS COME BACK AS A HITTER AND A PITCHER ROW, WHICH THE BUILDER MERGES INTO ONE TWO-WAY ROW
            rows += [
                {
                    'type': 'fictional',
                    'is_fictional': True,
                    'name': player.name,
                    'year': int(year),
                    'player_id': player.id,
                    'team': self.team_for(player).abbreviation,
                    'universe': player.universe,
                    'is_hof': False,
                    'award_summary': None,
                    'war': None,
                    'war_type': None,
                    'player_type_override': f'({role.lower()})' if season.is_two_way else None,
                }
                for year, season in sorted(player.seasons.items()) if all(year == requested for requested in years)
                for role in season.roles
            ]
        return rows

    # ------------------------------------------------------------------------
    # CARD REQUESTS
    # ------------------------------------------------------------------------

    def find_requested(self, inputs: dict[str, Any]) -> Optional[FictionalPlayer]:
        """The fictional player a card request is for, or None for a real one.

        A typed name only counts for a season the character has, so a real player who shares the name
        can still be built.
        """
        name = TYPE_SUFFIX_PATTERN.sub('', str(inputs.get('name') or '')).strip()
        if is_fictional_id(name):
            player = self.players.get(name.lower())
            if player is None:
                raise FictionalPlayerError(f"There is no fictional player with the id '{name}'.")
            return player
        if inputs.get('player_id') or str(inputs.get('league') or 'MLB').upper() != 'MLB':
            return None
        year = str(inputs.get('year') or '').strip()
        return next((player for player in self.players.values() if player.name.lower() == name.lower() and year in player.seasons), None)

    def stats_for_request(self, player: FictionalPlayer, inputs: dict[str, Any]) -> Optional[dict[str, Any]]:
        """The stat line for a card request. None for a two-way card, whose sides are each requested on their own.

        Raises:
          FictionalPlayerError: the request needs something a fictional player doesn't have.
        """
        def value(key: str, default: str = '') -> str:
            raw = inputs.get(key)
            return str(getattr(raw, 'value', raw) or default).strip().upper()

        if value('stats_period_type', 'REGULAR') != 'REGULAR':
            raise FictionalPlayerError('Fictional players only support regular season cards. Set Period back to Regular Season.')
        if value('league', 'MLB') != 'MLB':
            raise FictionalPlayerError('Fictional players only support the MLB league option.')
        if value('edition') == 'WBC':
            raise FictionalPlayerError("Fictional players don't have a WBC team. Pick another edition.")

        year = value('year')
        if year not in player.seasons:
            raise FictionalPlayerError(f"{player.name} only has cards for {', '.join(player.years)}.")

        if value('team_override') not in ('', 'MLB'):
            raise FictionalPlayerError("Fictional players don't support a Team override. Set Team back to Auto.")

        season = player.seasons[year]
        if value('two_way') in ('TRUE', '1', 'YES'):
            if not season.is_two_way:
                raise FictionalPlayerError(f"{player.name} only has a {season.roles[0].lower()} card for {year}, so he can't be built as a two-way card.")
            return None

        # A TYPE OVERRIDE, OR THE SUFFIX A TWO-WAY BUILD PUTS ON EACH SIDE'S NAME. AUTO IS HIS FIRST LISTED ROLE
        suffix = TYPE_SUFFIX_PATTERN.search(str(inputs.get('name') or ''))
        requested = value('player_type_override').strip('()') or (suffix.group(1).upper() if suffix else '')
        role = ('Pitcher' if requested.startswith('PITCH') else 'Hitter') if requested else season.roles[0]
        if role not in season.roles:
            raise FictionalPlayerError(f"{player.name} only has a {season.roles[0].lower()} card for {year}. Set Type back to Auto.")
        return player.stats(year=year, role=role)
