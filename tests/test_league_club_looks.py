"""Offline checks for showing league teams as their MLB clubs (`core/league/club_looks.py`).

No database, no network: made-up clubs over an in-memory season. Run as `python tests/test_league_club_looks.py`.
"""

import os
import sys
from pathlib import Path

sys.path.append(str(Path(os.path.dirname(__file__)).parent))

from mlb_showdown_bot.core.league import LeagueClubLooks, LeagueSettings, MlbClub, MlbClubs
from mlb_showdown_bot.core.league.team_guard import LeagueTeamGuard
from mlb_showdown_bot.core.simulation.schedule import normalized_team_abbr

failures: list[str] = []


def check(label: str, passed: bool, detail: str = '') -> None:
    print(f"{'PASS' if passed else 'FAIL'}  {label}{f' - {detail}' if detail and not passed else ''}")
    if not passed:
        failures.append(label)


MlbClubs.for_year = staticmethod(lambda year: (
    MlbClub('STL', 'St. Louis Cardinals', 'NL', 'NL CENTRAL'), MlbClub('OAK' if year < 2025 else 'ATH', 'Athletics', 'AL', 'AL WEST')))

SLOTS = [{'slot_id': 'm0', 'mlb_club': 'STL'}, {'slot_id': 'm1', 'mlb_club': 'ATH'}, {'slot_id': 'm2', 'mlb_club': None}]


class FakeDB:
    LEAGUE_LOOK_STATUSES = ('drafting', 'setup')

    def __init__(self): self.looks = None
    def get_league_slots(self, league_id): return SLOTS
    def set_league_team_looks(self, season_id, looks): self.looks = looks
    def get_league_team_context(self, team_id): return None


def league(is_on=True, year=2026, **settings) -> dict:
    rules = LeagueSettings(team_count=30, schedule_source='mlb', schedule_year=year) if year else LeagueSettings()
    return {'league_id': 'L1', 'uses_club_looks': is_on, 'settings': {**rules.model_dump(), **settings}}


def applied(lg: dict, status='setup', rules=None):
    db = FakeDB()
    LeagueClubLooks.apply(db, lg, {'season_id': 's1', 'status': status, 'rules': rules})
    return db.looks


looks = applied(league())
check("teams get their club's look", {slot: look['abbreviation'] for slot, look in looks.items()} == {'m0': 'STL', 'm1': 'ATH'}, str(looks))
red, green, blue = (int(part) for part in looks['m0']['primary_color'][4:-1].split(','))
check("the Cardinals are red", red > 150 and green < 60 and blue < 90, looks['m0']['primary_color'])
check("only the abbreviation and colors", set(looks['m0']) == {'abbreviation', 'primary_color', 'secondary_color'})
check("switched off, every team gets its own look back", applied(league(is_on=False)) == {})
check("so does a league off the MLB schedule", applied(league(year=None)) == {})
check("a season under way is left alone", applied(league(), 'regular') is None and applied(league(), 'complete') is None)
check("a draft in progress isn't", applied(league(), 'drafting') == looks)
run_back = applied(league(), rules={'settings': league(year=2004)['settings']})
check("clubs look the way they did in the season's own schedule year", run_back['m1']['abbreviation'] == 'OAK', str(run_back))

entry = {'slot_id': 'm0', 'team_id': 't', 'name': 'Silver Lake Loons', 'abbreviation': 'SLL', 'primary_color': 'rgb(1, 1, 1)', 'secondary_color': None, 'logo_url': 'loon.png'}
[shown] = LeagueClubLooks(None, league()).on_entries([entry], SLOTS)
check("an entered team shows its club, with its own name and logo", (shown['abbreviation'], shown['name'], shown['logo_url']) == ('STL', 'Silver Lake Loons', 'loon.png'), str(shown))
check("the entry itself isn't changed", entry['abbreviation'] == 'SLL')
check("one without a club keeps its look", LeagueClubLooks(None, league()).on_entries([{**entry, 'slot_id': 'm2'}], SLOTS)[0]['abbreviation'] == 'SLL')


def edited(has_club_look: bool) -> set[str]:
    payload = {'name': 'N', 'abbreviation': 'X', 'primary_color': 'a', 'secondary_color': 'b', 'logo_url': None}
    LeagueTeamGuard(None, {'season_status': 'setup', 'has_club_look': has_club_look}).update_error('t', payload)
    return set(payload)


check("its manager can still change the name and logo, not the look", edited(True) == {'name', 'logo_url'}, str(edited(True)))
check("and everything again without it", len(edited(False)) == 5)

MODERN = ('ATH', 'ATL', 'AZ', 'BAL', 'BOS', 'CHC', 'CIN', 'CLE', 'COL', 'CWS', 'DET', 'HOU', 'KC', 'LAA', 'LAD', 'MIA', 'MIL', 'MIN', 'NYM', 'NYY',
          'PHI', 'PIT', 'SD', 'SEA', 'SF', 'STL', 'TB', 'TEX', 'TOR', 'WSH')
broken = []
for year in range(1998, 2027):
    codes = [normalized_team_abbr(code, year) for code in MODERN]
    if len(set(codes)) != 30:
        broken.append((year, 'repeated codes'))
    for code in codes:
        try:
            LeagueClubLooks.look(code, year)
        except Exception as exc:
            broken.append((year, code, str(exc)))
check("every club has its own code and colors in every schedule year", not broken, str(broken[:5]))

if failures:
    print(f"\n{len(failures)} CHECK(S) FAILED")
    sys.exit(1)
print("\nAll checks passed.")
