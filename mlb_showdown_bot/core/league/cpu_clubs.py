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

    # MORE THAN THE 29 A LEAGUE CAN NEED, SO LEAGUES DIFFER. NOT REAL CLUBS, AND NO REAL CLUB'S ABBREVIATION.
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
        CpuClub('Bayou Bend Gators', 'BBG', 'rgb(22,101,52)', 'rgb(249,115,22)'),
        CpuClub('Frostburg Huskies', 'FBH', 'rgb(51,65,85)', 'rgb(147,197,253)'),
        CpuClub('Silver Lake Loons', 'SLL', 'rgb(30,41,59)', 'rgb(203,213,225)'),
        CpuClub('Canyon Diablo Scorpions', 'CDS', 'rgb(127,29,29)', 'rgb(251,191,36)'),
        CpuClub('Maple Falls Lumberjacks', 'MFL', 'rgb(160,30,30)', 'rgb(253,230,138)'),
        CpuClub('Cape Lantern Keepers', 'CLK', 'rgb(12,74,110)', 'rgb(253,224,71)'),
        CpuClub('Prairie Junction Express', 'PJX', 'rgb(63,63,70)', 'rgb(220,38,38)'),
        CpuClub('Orchard Grove Hornets', 'OGH', 'rgb(24,24,27)', 'rgb(234,179,8)'),
        CpuClub('Stonebridge Knights', 'SBK', 'rgb(67,56,120)', 'rgb(212,212,216)'),
        CpuClub('Whiskey Run Outlaws', 'WRO', 'rgb(87,52,24)', 'rgb(217,160,90)'),
        CpuClub('Emerald Pass Foxes', 'EPF', 'rgb(4,102,80)', 'rgb(251,146,60)'),
        CpuClub('Mission Vista Condors', 'MVC', 'rgb(136,19,55)', 'rgb(253,186,116)'),
        CpuClub('Boulder Gap Rams', 'BGR', 'rgb(29,78,137)', 'rgb(214,211,209)'),
        CpuClub('Windmill Flats Cranes', 'WFC', 'rgb(3,105,161)', 'rgb(255,255,255)'),
        CpuClub('Saltwater Cove Krakens', 'SCK', 'rgb(17,54,71)', 'rgb(94,234,212)'),
        CpuClub('Juniper Hills Jackrabbits', 'JHJ', 'rgb(101,84,60)', 'rgb(167,210,150)'),
        CpuClub('Ember Falls Dragons', 'EFD', 'rgb(154,28,20)', 'rgb(255,170,50)'),
        CpuClub('Blackwater Otters', 'BWO', 'rgb(41,37,36)', 'rgb(56,189,248)'),
        CpuClub('Violet Springs Wasps', 'VSW', 'rgb(107,33,168)', 'rgb(250,204,21)'),
        CpuClub('Rook Island Ravens', 'RIR', 'rgb(23,23,23)', 'rgb(167,139,250)'),
    )

    @classmethod
    def by_name(cls, name: str) -> Optional[CpuClub]:
        return next((club for club in cls.ALL if club.name == name), None)

    @classmethod
    def pick(cls, count: int, taken_names: Iterable[str], rng: random.Random) -> list[CpuClub]:
        """`count` random clubs that aren't already in the league under one of `taken_names`."""
        taken = {name.casefold() for name in taken_names}
        return rng.sample([club for club in cls.ALL if club.name.casefold() not in taken], count)
