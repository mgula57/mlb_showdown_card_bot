"""How many games a team played in a season: MLB's by year, the Negro Leagues' by year and team."""

from typing import Iterable

# A strike or other disruption cut these short. Rainouts aside every MLB team in a season has the same schedule, so a
# year is accurate enough.
_SHORT_SEASON_GAMES = {1918: 126, 1919: 140, 1972: 155, 1981: 107, 1994: 115, 1995: 144, 2020: 60}

# The Negro Leagues' seasons varied too much by team to go by year alone, and records of them are incomplete. Each is
# the most games anyone is credited with for that team (Baseball Reference's team codes, from `player_season_stats`), so
# someone who never missed a recorded game played all of them.
_NEGRO_LEAGUES_GAMES: dict[int, dict[str, int]] = {
    1920: {'ABC': 95, 'CAG': 67, 'COG': 40, 'CSW': 61, 'DM': 42, 'DS': 64, 'KCM': 78, 'SLG': 65},
    1921: {'ABC': 106, 'CAG': 84, 'COB': 90, 'COG': 53, 'CS': 80, 'DS': 80, 'KCM': 101, 'SLG': 79},
    1922: {'ABC': 101, 'CAG': 74, 'CSW': 59, 'CTS': 58, 'DS': 81, 'KCM': 84, 'PK': 41, 'SLS': 64},
    1923: {'ABC': 84, 'AC': 54, 'BBS': 54, 'BRG': 30, 'CAG': 78, 'CSE': 35, 'CSW': 62, 'DS': 71, 'HIL': 61, 'KCM': 98, 'MB': 62, 'NLG': 33, 'SLS': 81, 'TT': 26},
    1924: {'ABC': 20, 'AC': 65, 'BBB': 79, 'BBS': 55, 'BRG': 36, 'CAG': 77, 'CBN': 30, 'CSE': 49, 'CSW': 46, 'DS': 62, 'HBG': 54, 'HIL': 68, 'KCM': 75, 'MRS': 62, 'NLG': 61, 'SLS': 70, 'WP': 50},
    1925: {'ABC': 57, 'AC': 73, 'BBB': 76, 'BBS': 65, 'BRG': 35, 'CAG': 89, 'CSE': 45, 'CSW': 43, 'DS': 94, 'HBG': 73, 'HIL': 71, 'KCM': 80, 'MRS': 76, 'NLG': 48, 'SLS': 87, 'WMP': 32},
    1926: {'ABC': 81, 'AC': 56, 'BBS': 59, 'BRG': 28, 'CAG': 81, 'CEL': 42, 'CSE': 43, 'CSW': 62, 'DM': 35, 'DS': 93, 'HBG': 48, 'HIL': 88, 'KCM': 78, 'NLG': 49, 'NS': 9, 'SLS': 92},
    1927: {'AC': 89, 'BBB': 94, 'BBS': 67, 'BRG': 33, 'CAG': 89, 'CHT': 37, 'CSE': 55, 'CSW': 61, 'DS': 91, 'HBG': 69, 'HIL': 87, 'KCM': 87, 'MRS': 87, 'NLG': 29, 'SLS': 97},
    1928: {'AC': 54, 'BBB': 86, 'BBS': 60, 'CAG': 70, 'CSE': 30, 'CSW': 47, 'CTG': 58, 'DS': 80, 'KCM': 76, 'MRS': 77, 'NLG': 36, 'PTG': 8, 'SLS': 79},
    1929: {'AC': 67, 'BBB': 80, 'BBS': 79, 'CAG': 73, 'CSE': 55, 'CSW': 43, 'DS': 68, 'HG': 66, 'HIL': 81, 'KCM': 74, 'MRS': 74, 'NLG': 66, 'SLS': 95},
    1930: {'BBB': 68, 'CAG': 78, 'CSW': 48, 'DS': 71, 'KCM': 67, 'LVB': 24, 'MRS': 66, 'NEG': 46, 'SLS': 91},
    1931: {'AB2': 45, 'CAG': 18, 'CCU': 33, 'DS': 45, 'LOW': 30, 'SLS': 35},
    1932: {'AB2': 42, 'BBB': 14, 'BBS': 60, 'BCA': 11, 'CAG': 44, 'CLS': 16, 'CUP': 28, 'DW': 29, 'HG': 37, 'HIL': 29, 'LRG': 11, 'LVB': 16, 'MGS': 26, 'MRM': 51, 'MRS': 42, 'NEG': 36, 'NWB': 4, 'WAP': 59},
    1933: {'AG': 10, 'BBS': 36, 'CAG': 41, 'CBB': 27, 'CG': 1, 'HG': 21, 'ID': 36, 'NEG': 37, 'PC': 73},
    1934: {'CAG': 40, 'CRS': 22, 'ND': 35, 'NEG': 38, 'PBG': 18, 'PC': 69, 'PS': 70},
    1935: {'BE': 50, 'CAG': 48, 'CEG': 31, 'HG': 45, 'ND': 39, 'NYC': 42, 'PC': 51, 'PS': 58},
    1936: {'HG': 39, 'NBY': 33, 'NE': 32, 'NYC': 42, 'PC': 63, 'PS': 52, 'WEG': 45},
    1937: {'BBB': 28, 'CAG': 45, 'CT': 40, 'DTS': 20, 'HG': 52, 'IA': 20, 'KCM': 56, 'MRS': 20, 'NBY': 35, 'NE': 32, 'PC': 38, 'PS': 36, 'SL2': 26, 'WEG': 37},
    1938: {'AB3': 19, 'BBB': 28, 'BCA': 42, 'BEG': 36, 'CAG': 37, 'HG': 46, 'JRC': 17, 'KCM': 47, 'MRS': 35, 'NBY': 30, 'NE': 28, 'PC': 39, 'PS': 65, 'SEN': 14},
    1939: {'BEG': 27, 'CAG': 35, 'CBR': 23, 'HG': 33, 'IAB': 17, 'KCM': 49, 'MRS': 22, 'NBY': 32, 'NE': 33, 'NYC': 16, 'PS': 50, 'SL3': 23},
    1940: {'BBB': 29, 'BEG': 59, 'CAG': 20, 'CBR': 27, 'HG': 56, 'KCM': 38, 'MRS': 48, 'NBY': 33, 'NE': 40, 'NYC': 29, 'PS': 61, 'SNS': 29, 'TC': 13},
    1941: {'BBB': 26, 'BEG': 59, 'CAG': 16, 'HG': 54, 'JRC': 11, 'KCM': 38, 'MRS': 19, 'NBY': 39, 'NE': 52, 'NYC': 44, 'PS': 56, 'SNS': 20},
    1942: {'BBB': 29, 'BEG': 53, 'CAG': 28, 'CCB': 32, 'HG': 50, 'JRC': 10, 'KCM': 36, 'MRS': 24, 'NBY': 33, 'NE': 50, 'NYC': 25, 'PS': 49},
    1943: {'BBB': 42, 'BEG': 50, 'CAG': 34, 'CBE': 36, 'CC': 36, 'HAR': 14, 'HG': 71, 'KCM': 53, 'MRS': 25, 'NBY': 31, 'NE': 35, 'NYC': 36, 'PS': 49},
    1944: {'BBB': 33, 'BEG': 33, 'CAG': 21, 'CBE': 23, 'CC': 27, 'HG': 55, 'KCM': 50, 'MRS': 26, 'NBY': 22, 'NE': 34, 'NYC': 38, 'PS': 53},
    1945: {'BBB': 27, 'BEG': 56, 'CAG': 36, 'CBE': 21, 'CC': 20, 'HG': 47, 'KCM': 49, 'MRS': 23, 'NBY': 31, 'NE': 22, 'NYC': 30, 'PS': 51},
    1946: {'BBB': 10, 'BEG': 64, 'CAG': 19, 'CBE': 19, 'HG': 59, 'IC': 26, 'KCM': 39, 'MRS': 12, 'NBY': 42, 'NE': 62, 'NYC': 48, 'PS': 63},
    1947: {'BBB': 16, 'BEG': 67, 'CAG': 29, 'CBE': 21, 'HG': 62, 'IC': 29, 'KCM': 65, 'MRS': 21, 'NBY': 34, 'NE': 59, 'NYC': 41, 'PS': 48},
    1948: {'BBB': 29, 'BEG': 59, 'CAG': 13, 'CBE': 22, 'HG': 42, 'IC': 31, 'KCM': 47, 'MRS': 13, 'NBY': 23, 'NE': 54, 'NYC': 38, 'PS': 47},
}


def team_games_scheduled(year: int, teams: Iterable[str] = ()) -> int:
    """`teams`: who the player was with, by Baseball Reference code. Any of them in the Negro Leagues that year sets the
    length, the longest if there are several. They can be left out for MLB."""
    negro_leagues_games = [games for team, games in _NEGRO_LEAGUES_GAMES.get(year, {}).items() if team in teams]
    if negro_leagues_games:
        return max(negro_leagues_games)
    if year in _SHORT_SEASON_GAMES:
        return _SHORT_SEASON_GAMES[year]
    if year <= 1903:
        return 140
    if year <= 1961:
        return 154
    return 162
