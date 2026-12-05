from enum import Enum

class Result(Enum):
    PU = "pu"
    SO = "so"
    GB = "gb"
    FB = "fb"
    BB = "bb"
    SINGLE = "1b"
    SINGLE_PLUS = "1b+"
    DOUBLE = "2b"
    TRIPLE = "3b"
    HOMERUN = "hr"
    PITCHER_ADVANTAGE = "padv"
    HITTER_ADVANTAGE = "hadv"
    OUT = "out"
    SAFE = "safe"
    # A SACRIFICE BUNT THAT MOVED THE RUNNERS UP: THE BATTER IS OUT, NO AT BAT.
    SAC = "sac"
    NONE = "na"

    @property
    def is_out(self):
        return self.name in ['PU','SO','GB','FB','OUT','SAC']
    
    @property
    def is_hit(self):
        return self.name in ['SINGLE','SINGLE_PLUS','DOUBLE','TRIPLE','HOMERUN']
    
    @property
    def is_advanceable(self):
        """Results after which runners may try for an extra base. Triples and homers clear the
        bases, so the only player left is the batter, who never gets an extra-base attempt."""
        return self.name in ['FB', 'SINGLE', 'SINGLE_PLUS', 'DOUBLE']
    
    @property
    def count_as_pa(self):
        return self.name not in ['NONE']
    
    @property
    def count_as_ab(self):
        return self.name not in ['BB','SAC','NONE']

    @property
    def bases(self):
        match self.name:
            case 'SINGLE' | 'BB' | 'SINGLE_PLUS': return 1
            case 'DOUBLE': return 2
            case 'TRIPLE': return 3
            case 'HOMERUN': return 4
            case _: return 0