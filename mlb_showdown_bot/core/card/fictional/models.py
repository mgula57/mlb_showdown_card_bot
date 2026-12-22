from pathlib import Path
from typing import Annotated, Any, Optional

from pydantic import BaseModel, Field, model_validator

# KEEPS IDS FROM EVER COLLIDING WITH A BREF OR MLB ID. MIRRORED IN frontend/src/domain/fictional.ts
FICTIONAL_ID_PREFIX = 'fict_'

RGB = tuple[int, int, int]


def is_fictional_id(player_id: Any) -> bool:
    """Whether a player id belongs to a fictional character rather than a BREF/MLB player."""
    return str(player_id or '').lower().startswith(FICTIONAL_ID_PREFIX)


class BackgroundLogoPlacement(BaseModel):
    """Hand-tuned size and offset for a club's logo in a 2000/2001 card background, like real logos get in `Team`."""

    size: Optional[int] = None # SQUARE SIZE IN PIXELS. NONE KEEPS THE SET'S DEFAULT
    offset: tuple[int, int] = (0, 0) # FROM THE SET'S STANDARD SPOT


class FictionalTeam(BaseModel):
    """A made-up club: its colors, and the custom logo files it uses.

    Logos are square transparent PNGs in `team_logos/`: `{logo}.png`, plus an optional `{logo}-A.png`
    alternate for the sets that use one (2004+). Without a file the card shows the MLB logo.
    """

    name: str
    abbreviation: str = Field(pattern=r'^[A-Z0-9]{2,4}$')
    primary_color: RGB
    secondary_color: RGB
    # RESTRICTED CHARACTERS: CARD JSON FROM A REQUEST CAN CARRY THIS, AND IT BECOMES PART OF A FILE PATH
    logo: str = Field(pattern=r'^[A-Za-z0-9_]+$')
    background_logo: dict[str, BackgroundLogoPlacement] = {} # SET (EX: '2001') -> PLACEMENT

    def color(self, is_secondary: bool = False) -> tuple[int, int, int, int]:
        return (*(self.secondary_color if is_secondary else self.primary_color), 255)

    def logo_path(self, is_alternate: bool = False) -> Optional[str]:
        """Path to the club's logo, or None if it hasn't been added. A missing alternate uses the primary."""
        folder = Path(__file__).parent / 'team_logos'
        names = [f'{self.logo}-A', self.logo] if is_alternate else [self.logo]
        return next((str(folder / f'{name}.png') for name in names if (folder / f'{name}.png').is_file()), None)


class FictionalCardInfo(BaseModel):
    """What a card stores about its fictional player. Marks the card as fictional wherever it's shown."""

    universe: str
    team: FictionalTeam
    accolades: list[str] = []
    two_way_photo_framing: dict[str, str] = {}


class FictionalSeason(BaseModel):
    """One year's stat lines, keyed the same as a BREF season. A player with both is a two-way player."""

    hitting: Optional[dict[str, Any]] = None
    pitching: Optional[dict[str, Any]] = None
    # STAND IN FOR REAL AWARDS AND LEAGUE LEADS (EX: SUPER SEASON TEXT), SO KEEP THEM TRUE TO HIS STORY. BEST FIRST.
    # 2004/05 SUPER SEASON LINES FIT 16, 15 AND 11 CHARACTERS, SO HAVE SOME SHORT ONES
    accolades: list[Annotated[str, Field(max_length=19)]] = []

    @model_validator(mode='after')
    def has_a_stat_line(self) -> 'FictionalSeason':
        if not self.roles:
            raise ValueError('A season needs a hitting or pitching stat line')
        return self

    @property
    def roles(self) -> list[str]:
        """Player types with a stat line ('Hitter', 'Pitcher'). The first is the card Auto builds."""
        return [role for role, line in (('Hitter', self.hitting), ('Pitcher', self.pitching)) if line]

    @property
    def is_two_way(self) -> bool:
        return len(self.roles) == 2

    def line(self, role: str) -> dict[str, Any]:
        return dict((self.hitting if role == 'Hitter' else self.pitching) or {})


class FictionalPlayer(BaseModel):
    """A made-up player, defined by one JSON file in `players/`."""

    # NO HYPHENS: IMAGE FILE NAMES ARE SPLIT ON THEM
    id: str = Field(pattern=rf'^{FICTIONAL_ID_PREFIX}[a-z0-9_]+$', max_length=32) # MATCHES THE LOG TABLE'S bref_id
    name: str
    universe: str # GAME, SHOW, ETC. THE PLAYER IS FROM. ALSO SEARCHABLE
    team: str # NAME OF A FILE IN `teams/`
    # SET -> SET WHOSE CROP TWO-WAY CARDS USE FOR HIS PHOTOS (EX: {"2001": "2000"} ZOOMS OUT A BIG-HEADED CARTOON)
    two_way_photo_framing: dict[str, str] = {}
    seasons: dict[str, FictionalSeason] = Field(min_length=1) # YEAR -> HITTING AND/OR PITCHING STAT LINE

    @property
    def years(self) -> list[str]:
        return sorted(self.seasons)

    def stats(self, year: str, role: str) -> dict[str, Any]:
        """Stats dict for `ShowdownPlayerCard`, with the rate stats worked out from the counting stats
        (a pitcher's are what opponents hit against him)."""
        stats = self.seasons[year].line(role)
        hits, at_bats, plate_appearances = (stats.get(key, 0) for key in ('H', 'AB', 'PA'))
        # THE CHART IS BUILT FROM SINGLES, NOT HITS
        stats.setdefault('1B', hits - sum(stats.get(key, 0) for key in ('2B', '3B', 'HR')))
        if at_bats and plate_appearances:
            total_bases = hits + stats.get('2B', 0) + 2 * stats.get('3B', 0) + 3 * stats.get('HR', 0)
            on_base = (hits + stats.get('BB', 0) + stats.get('HBP', 0)) / plate_appearances
            slugging = total_bases / at_bats
            stats = {
                'batting_avg': round(hits / at_bats, 3),
                'onbase_perc': round(on_base, 3),
                'slugging_perc': round(slugging, 3),
                'onbase_plus_slugging': round(on_base + slugging, 3),
            } | stats
        return stats | {
            'type': role,
            'name': self.name,
            'bref_id': self.id, # ALSO WHAT AUTO IMAGES ARE MATCHED ON
            'bref_url': '',
            'team_ID': 'MLB',
            'year_ID': year,
            'years_played': self.years,
        }
