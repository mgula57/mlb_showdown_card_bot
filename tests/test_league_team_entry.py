"""Offline checks for league card pools and leagues without a draft (`core/league/card_pool.py`,
`core/league/team_entry.py`).

No database, no network: an in-memory DB over the draft tests' synthetic pool. Run as
`python tests/test_league_team_entry.py`.

Under test:
  1. SETTINGS - which card pool, player limits and roster mode go together.
  2. TEAM CHECK - each way a Team Builder team can miss the league's rules, and its league points.
  3. ENTERING - only your own fitting team, only in a league that doesn't draft.
  4. STARTING - copies of the entered teams, checked again, with CPU teams in the open seats.
"""

import contextlib
import copy
import io
import os
import sys
from pathlib import Path

sys.path.append(str(Path(os.path.dirname(__file__)).parent))
sys.path.append(os.path.dirname(__file__))

from pydantic import ValidationError

from mlb_showdown_bot.core.league import DraftCard, DraftError, DraftRoster, LeagueCardPool, LeagueSettings, LeagueTeamCheck, LeagueTeamEntries

with contextlib.redirect_stdout(io.StringIO()):
    from test_league_draft import build_pool, card_row

failures: list[str] = []


def check(label: str, passed: bool, detail: str = '') -> None:
    print(f"{'PASS' if passed else 'FAIL'}  {label}{f' - {detail}' if detail and not passed else ''}")
    if not passed:
        failures.append(label)


def error(fn, exc=DraftError) -> str:
    """The message `fn` fails with, or an empty string."""
    try:
        fn()
    except exc as caught:
        return str(caught)
    return ''


class FakeCard:
    def __init__(self, card_id): self.card_id = card_id
    def as_json(self): return {'id': self.card_id}


class FakeEntryDB:
    def __init__(self, cards):
        self.cards = {card['release_card_id']: card for card in cards}
        self.outside: set[str] = set()
        self.teams: dict[str, dict] = {}
        self.entries: dict[str, str] = {}
        self.added: list = []
        self.started: dict | None = None

    def fetch_league_cards(self, card_pool, card_ids):
        return [{**self.cards[i], 'year': '2001', 'is_in_pool': i not in self.outside} for i in dict.fromkeys(card_ids) if i in self.cards]

    def fetch_league_card_pool(self, season_id, card_pool):
        return [dict(card) for card in self.cards.values()]

    def count_league_card_pool(self, card_pool):
        return len(self.cards)

    def fetch_cards_for_roster_slots(self, slots):
        return {slot['card_id']: FakeCard(slot['card_id']) for slot in slots}

    def get_team(self, team_id, user_id):
        return copy.deepcopy(self.teams.get(team_id))

    def get_user_teams(self, user_id):
        return [{'team_id': t['team_id'], 'roster_count': len(t['roster'])} for t in self.teams.values() if t['user_id'] == user_id]

    def get_league_entries(self, league_id):
        return [{'member_id': m, 'team_id': t} for m, t in self.entries.items()]

    def set_league_entry(self, member_id, team_id):
        self.entries[member_id] = team_id

    def add_league_members(self, league_id, members, max_members):
        self.added += members
        return [f'cpu{i}' for i in range(len(members))]

    def start_league_season(self, **kwargs):
        self.started = kwargs
        return 'season-1'


# ----------------------------------------------------------
print("SETTINGS")
check("leagues made before these settings keep drafting from releases", LeagueSettings().is_draft and LeagueSettings().pool_source == 'RELEASE')
check("bringing teams needs a Bot or WOTC pool", bool(error(lambda: LeagueSettings(roster_mode='bring'), ValidationError)))
check("one card per player needs a draft",
      bool(error(lambda: LeagueSettings(roster_mode='bring', pool_source='BOT', one_card_per_player=True), ValidationError)))
check("years out of order are rejected", bool(error(lambda: LeagueSettings(player_filters={'min_year': 2005, 'max_year': 2000}), ValidationError)))
check("an unknown player limit is rejected", bool(error(lambda: LeagueSettings(player_filters={'min_points': 1}), ValidationError)))
league = {'showdown_set': '2005', 'edition_ids': [], 'settings': LeagueSettings(pool_source='BOT', player_filters={'min_year': 2000, 'team': []}).model_dump()}
check("unset limits stay out of the pool's filters", LeagueCardPool.from_league(league).filters == {'min_year': 2000})

# ----------------------------------------------------------
SETTINGS = LeagueSettings(roster_mode='bring', pool_source='BOT', team_count=4, roster_size=14, min_bench=1, min_bullpen=1, num_starters=2)


def make_league(**settings) -> dict:
    return {'league_id': 'L1', 'name': 'L', 'status': 'open', 'showdown_set': '2005', 'edition_ids': [],
            'settings': {**SETTINGS.model_dump(), **settings}}


def make_team(team_id='t0', user_id='user0', abbreviation='ABC', card='0') -> dict:
    spots = [('C', 'C'), ('1B', '1B'), ('2B', '2B'), ('3B', '3B'), ('SS', 'SS'), ('LF/RF', 'LF'), ('LF/RF', 'RF'), ('CF', 'CF'), ('DH', 'DH'),
             ('STARTER', 'SP1'), ('STARTER', 'SP2'), ('RELIEVER', 'RP'), ('CLOSER', 'CL'), ('IF', 'BE')]
    used: dict[str, int] = {}
    roster = []
    for kind, position in spots:
        index = used.get(kind, int(card))
        used[kind] = index + 1
        roster.append({'card_id': f'{kind}-{index}', 'card_source': 'BOT', 'roster_position': position})
    return {'team_id': team_id, 'user_id': user_id, 'source': 'user', 'name': f'Team {team_id}', 'abbreviation': abbreviation,
            'primary_color': 'rgb(1,1,1)', 'secondary_color': 'rgb(2,2,2)', 'logo_url': None, 'bullpen_order_custom': True, 'roster': roster}


print("\nTEAM CHECK")
db = FakeEntryDB(build_pool(seed=4))


def problems(change=None, **settings) -> str:
    team = make_team()
    if change:
        change(team['roster'])
    return '. '.join(LeagueTeamCheck(db, make_league(**settings)).check(team)[1])


check("a complete team fits", problems() == '', problems())
points, _ = LeagueTeamCheck(db, make_league()).check(make_team())
expected = sum(db.cards[s['card_id']]['points'] * (0.2 if s['roster_position'] == 'BE' else 1) for s in make_team()['roster'])
check("bench players cost the league's discount", abs(points - expected) < 0.01, f"{points} vs {expected}")
check("over the cap doesn't fit", 'over the 1000-point cap' in problems(pts_cap=1000), problems(pts_cap=1000))
check("the wrong roster size doesn't fit", problems(roster_size=15) == 'Has 14 players, needs exactly 15', problems(roster_size=15))
check("an empty lineup spot is named", 'No one at SS' in problems(lambda r: r[4].update(roster_position='BE')))
check("too many starters doesn't fit", 'needs exactly 1' in problems(num_starters=1), problems(num_starters=1))
check("bullpen and bench minimums apply", all(t in problems(roster_size=15, min_bullpen=3, min_bench=2, num_starters=1) for t in ('needs at least 3', 'needs at least 2')))
check("a card from another source is counted", "1 card is not from the league's Showdown Bot" in problems(lambda r: r[0].update(card_source='CUSTOM')),
      problems(lambda r: r[0].update(card_source='CUSTOM')))
db.outside = {'SS-0'}
check("a card outside the years or teams is named", problems() == 'Outside the card pool: SS SS-0 2001', problems())
db.outside = set()

db.cards['two-h'], db.cards['two-p'] = card_row('two-h', 'DH', 500, player='two'), card_row('two-p', 'STARTER', 400, player='two')
team = make_team()
team['roster'][8]['card_id'], team['roster'][9]['card_id'] = 'two-h', 'two-p'
two_way = LeagueTeamCheck(db, make_league()).check(team)[0]
base = DraftRoster(settings=SETTINGS, positions=[s['roster_position'] for s in team['roster']],
                   cards=[DraftCard.from_row(db.cards[s['card_id']]) for s in team['roster']]).points
check("a two-way player is priced the way the draft prices one", two_way == base)

# ----------------------------------------------------------
print("\nENTERING")
db = FakeEntryDB(build_pool(seed=4))
db.teams = {'t0': make_team(), 't1': make_team('t1', 'user1'), 'short': make_team('short')}
db.teams['short']['roster'].pop()
members = [{'member_id': f'm{i}', 'user_id': f'user{i}', 'display_name': f'Manager {i}'} for i in range(2)]
entries = LeagueTeamEntries(db, make_league())
options = {o['team_id']: o['problems'] for o in entries.options('user0')}
check("your teams are listed with what's wrong", options == {'t0': [], 'short': ['Has 13 players, needs exactly 14']}, str(options))
entries.enter(members[0], 't0')
check("a fitting team is entered", db.entries == {'m0': 't0'})
check("someone else's team isn't", bool(error(lambda: entries.enter(members[0], 't1'))))
check("nor one that doesn't fit", 'needs exactly 14' in error(lambda: entries.enter(members[0], 'short')))
check("a drafting league takes no teams", bool(error(lambda: LeagueTeamEntries(db, make_league(roster_mode='draft')).enter(members[0], 't0'))))

# ----------------------------------------------------------
print("\nSTARTING")
check("the season waits for every manager", 'Manager 1' in error(lambda: entries.start(members, 1)))
entries.enter(members[1], 't1')
entries.start(members, 1)
started = db.started
check("starts in setup with a team each", started['status'] == 'setup' and list(started['teams']) == ['m0', 'm1'])
check("teams keep their name, roster and lineups",
      started['teams']['m0']['name'] == 'Team t0' and started['teams']['m0']['lineups_from_team_id'] == 't0' and len(started['teams']['m0']['roster']) == 14)
check("a shared abbreviation is told apart", {t['abbreviation'] for t in started['teams'].values()} == {'ABC', 'ABC2'})
check("the same card can be on both teams, frozen once", len(started['cards']) == 14)

filling = LeagueTeamEntries(db, make_league(cpu_fill=True, pts_cap=6000))
filling.start(members, 1)
cpu = [t for t in db.started['teams'].values() if t['user_id'] is None]
check("CPU teams take the open seats", len(cpu) == 2 and len(db.added) == 2)
cpu_checks = [LeagueTeamCheck(db, make_league(cpu_fill=True, pts_cap=6000)).check(t)[1] for t in cpu]
check("their rosters fit the rules too", cpu_checks == [[], []], str(cpu_checks))
check("CPU teams don't share players", len({s['card_id'] for t in cpu for s in t['roster']}) == 28)

db.added.clear()
db.teams['t1']['roster'].pop()
check("a team changed since it was entered stops the start, leaving the seats open",
      "Manager 1's team doesn't fit" in error(lambda: filling.start(members, 1)) and not db.added)
members[1]['is_cpu_controlled'] = True
db.entries.pop('m1')
filling.start(members, 1)
check("a manager who handed over to the CPU gets a roster", len(db.started['teams']['m1']['roster']) == 14)

if failures:
    print(f"\n{len(failures)} CHECK(S) FAILED:")
    for line in failures:
        print(f"  - {line}")
    sys.exit(1)
print("\nAll checks passed.")
