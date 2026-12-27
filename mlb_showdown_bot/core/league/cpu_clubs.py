"""The fictional clubs CPU teams play as."""

import random
from dataclasses import dataclass
from typing import ClassVar, Iterable, Optional


@dataclass(frozen=True)
class CpuClub:
    name: str
    abbreviation: str
    primary_color: str
    secondary_color: str


class CpuClubs:
    """Hands out clubs to CPU seats. A CPU member's display name is its club's name, which is how
    `by_name` finds the club again when a later season redrafts."""

    # MORE THAN THE 11 A LEAGUE CAN NEED, SO LEAGUES DIFFER. NOT REAL CLUBS, AND NO REAL CLUB'S ABBREVIATION.
    ALL: ClassVar[tuple[CpuClub, ...]] = (
        CpuClub('Harbor City Gulls', 'HCG', 'rgb(0,76,129)', 'rgb(255,255,255)'),
        CpuClub('Iron Valley Smelters', 'IVS', 'rgb(70,70,75)', 'rgb(240,110,30)'),
        CpuClub('Cedar Ridge Axemen', 'CRA', 'rgb(20,83,45)', 'rgb(222,184,135)'),
        CpuClub('Dry Creek Rattlers', 'DCR', 'rgb(133,77,14)', 'rgb(250,204,21)'),
        CpuClub('Lakeport Herons', 'LPH', 'rgb(14,116,144)', 'rgb(226,232,240)'),
        CpuClub('Summit Springs Yetis', 'SSY', 'rgb(30,58,138)', 'rgb(186,230,253)'),
        CpuClub('Copper Canyon Miners', 'CCM', 'rgb(154,72,36)', 'rgb(35,35,35)'),
        CpuClub('Granite Point Badgers', 'GPB', 'rgb(40,40,40)', 'rgb(200,205,210)'),
        CpuClub('Fox Hollow Night Owls', 'FHO', 'rgb(76,29,149)', 'rgb(253,186,60)'),
        CpuClub('Millbrook Steamers', 'MBS', 'rgb(153,27,27)', 'rgb(245,245,220)'),
        CpuClub('Port Sterling Pilots', 'PSP', 'rgb(23,37,84)', 'rgb(220,38,38)'),
        CpuClub('Red Mesa Coyotes', 'RMC', 'rgb(185,50,30)', 'rgb(250,220,170)'),
        CpuClub('Thunder Bluff Bison', 'TBB', 'rgb(68,48,34)', 'rgb(125,180,220)'),
        CpuClub('Palm Key Pelicans', 'PKP', 'rgb(0,128,120)', 'rgb(255,140,105)'),
        CpuClub('Northgate Comets', 'NGC', 'rgb(49,46,129)', 'rgb(251,146,60)'),
        CpuClub('Big Timber Moose', 'BTM', 'rgb(54,83,20)', 'rgb(254,243,199)'),
    )

    @classmethod
    def by_name(cls, name: str) -> Optional[CpuClub]:
        return next((club for club in cls.ALL if club.name == name), None)

    @classmethod
    def pick(cls, count: int, taken_names: Iterable[str], rng: random.Random) -> list[CpuClub]:
        """`count` random clubs that aren't already in the league under one of `taken_names`."""
        taken = {name.casefold() for name in taken_names}
        return rng.sample([club for club in cls.ALL if club.name.casefold() not in taken], count)
