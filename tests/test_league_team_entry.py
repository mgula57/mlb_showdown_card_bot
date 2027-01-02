"""Offline checks for league card pools and leagues without a draft (`core/league/card_pool.py`,
`core/league/team_entry.py`).

No database, no network: an in-memory DB over the draft tests' synthetic pool. Run as
`python tests/test_league_team_entry.py`.

Under test:
  1. SETTINGS - which card pool, player limits and roster mode go together.
  2. TEAM CHECK - each way a Team Builder team can miss the league's rules, and its league points.
  3. ENTERING - only your own fitting team, only in a league that doesn't draft.
  4. STARTING - copies of the entered teams, checked again, with CPU teams in the open seats.
  5. THE NEXT SEASON - what carries over from the last one.
"""

import contextlib
import copy
import io
import json
import os
import random
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

sys.path.append(str(Path(os.path.dirname(__file__)).parent))
sys.path.append(os.path.dirname(__file__))

from flask import Flask, g
from pydantic import ValidationError

from mlb_showdown_bot.core.league import LeagueAlignment, MlbClub, MlbClubs, DraftCard, DraftError, DraftRoster, LeagueCardPool, LeagueRules, LeagueSeasonCards, LeagueSettings, LeagueTeamCheck, LeagueTeamEntries
from mlb_showdown_bot.api import leagues as leagues_api
from mlb_showdown_bot.core.simulation.rules import GameRules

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
        self.problems: dict[str, list[str]] = {}
        self.added: list = []
        self.started: dict | None = None
        self.carryovers: list[dict] = []

    def fetch_league_cards(self, card_pool, card_ids):
        return [{'year': '2001', **self.cards[i], 'is_in_pool': i not in self.outside} for i in dict.fromkeys(card_ids) if i in self.cards]

    def fetch_league_card_pool(self, season_id, card_pool):
        return [{**card, 'card_source': 'BOT'} for card in self.cards.values()]

    def count_league_card_pool(self, card_pool, max_age=None):
        return [{'kinds': [f"{card['player_type']}:{','.join(card['positions_and_defense'])}"], 'card_count': 1} for card in self.cards.values()]

    def fetch_cards_for_roster_slots(self, slots):
        return {slot['card_id']: FakeCard(slot['card_id']) for slot in slots}

    def get_teams(self, team_ids):
        return {i: copy.deepcopy(self.teams[i]) for i in team_ids if i in self.teams}

    def get_user_teams(self, user_id):
        return [{'team_id': t['team_id'], 'roster_count': len(t['roster'])} for t in self.teams.values() if t['user_id'] == user_id]

    def get_league_entries(self, league_id):
        return [{'slot_id': m, 'team_id': t, 'problems': self.problems.get(m, []), 'copied_from_id': self.teams.get(t, {}).get('copied_from')} for m, t in self.entries.items()]

    def set_league_entry_problems(self, problems):
        self.problems.update(problems)

    def get_league_entry_cards(self, league_id):
        return [{'slot_id': m, 'card_id': s['card_id'], 'card_source': s['card_source']}
                for m, t in self.entries.items() for s in self.teams[t]['roster']]

    def set_league_entry(self, slot_id, team_id):
        self.entries[slot_id] = team_id

    def add_league_slots(self, league_id, managers, max_slots, seats=None):
        slot_ids = [f'cpu{len(self.added) + i}' for i in range(len(managers))]
        self.added += managers
        self.seats = seats
        self.entries.update({slot_id: self.seat(seat) for slot_id, seat in zip(slot_ids, seats or [])})
        return slot_ids

    def seat(self, seat):
        team_id, owner = seat['team_id'], seat['copy_for']
        if not owner:
            return team_id
        self.teams[f'{team_id}-copy'] = {**copy.deepcopy(self.teams[team_id]), 'team_id': f'{team_id}-copy', 'user_id': owner, 'is_public': False, 'copied_from': team_id}
        return f'{team_id}-copy'

    def set_league_cpu_team(self, league_id, slot_id, display_name, seat):
        self.entries[slot_id] = self.seat(seat)
        self.renamed = (slot_id, display_name)
        return True

    def place_league_slots(self, placements):
        self.placed = placements

    def get_league_carryovers(self, league_id, season_number):
        return self.carryovers

    def start_league_season(self, **kwargs):
        self.started = kwargs
        return 'season-1'


# ----------------------------------------------------------
print("SETTINGS")
check("leagues made before these settings keep drafting from releases", LeagueSettings().is_draft and LeagueSettings().pool_source == 'RELEASE')
check("one card per player needs a draft",
      bool(error(lambda: LeagueSettings(roster_mode='bring', pool_source='BOT', one_card_per_player=True), ValidationError)))
check("years out of order are rejected", bool(error(lambda: LeagueSettings(player_filters={'min_year': 2005, 'max_year': 2000}), ValidationError)))
check("an unknown player limit is rejected", bool(error(lambda: LeagueSettings(player_filters={'min_points': 1}), ValidationError)))
league = {'showdown_set': '2005', 'edition_ids': [], 'settings': LeagueSettings(pool_source='BOT', player_filters={'min_year': 2000, 'team': []}).model_dump()}
check("unset limits stay out of the pool's filters", LeagueCardPool.from_league(league).filters == {'min_year': 2000})

for label, settings in (("repeat limits", {'team_overlap': 'card'}), ("one season per player", {'one_version_per_player': True}),
                        ("a full-price bench", {'bench_pts_multiplier': 1})):
    check(f"{label} needs brought teams", bool(error(lambda: LeagueSettings(**settings), ValidationError)))
    check(f"{label} works with them", not error(lambda: LeagueSettings(roster_mode='bring', pool_source='BOT', **settings), ValidationError))
no_small = {'include_small_sample_size': ['false']}
check("small samples can be left out of a Bot pool",
      LeagueCardPool.from_settings(LeagueSettings(pool_source='BOT', player_filters=no_small), '2001').filters == no_small)
check("but not a WOTC one", bool(error(lambda: LeagueSettings(pool_source='WOTC', player_filters=no_small), ValidationError)))
mixed = LeagueSettings(pool_source='WOTC', wotc_sets=['2004', '2002', '2004'], player_filters={'set_expansion': ['2002-BS', '2002-TD'], 'edition': ['SS']})
mixed_pool = LeagueCardPool.from_settings(mixed, '2001')
check("a WOTC pool can mix sets, oldest first", mixed_pool.wotc_sets == ('2002', '2004') and mixed_pool.showdown_set == '2004', str(mixed_pool))
check("and keep to some expansions and editions", mixed_pool.filters == {'set_expansion': ['2002-BS', '2002-TD'], 'edition': ['SS']})
check("a WOTC league from before has its one set", LeagueCardPool.from_settings(LeagueSettings(pool_source='WOTC'), '2001').sets_by_source == {'WOTC': ['2001']})
check("a Bot pool has one set", LeagueCardPool.from_settings(LeagueSettings(pool_source='BOT', wotc_sets=['2002', '2004']), '2001').sets_by_source == {'BOT': ['2001']})
check("and no expansions", bool(error(lambda: LeagueSettings(pool_source='BOT', player_filters={'set_expansion': ['2003-TD']}), ValidationError)))
check("an expansion has to name its set", bool(error(lambda: LeagueSettings(pool_source='WOTC', player_filters={'set_expansion': ['TD']}), ValidationError)))
check("WOTC made no Classic set", bool(error(lambda: LeagueSettings(pool_source='WOTC', wotc_sets=['CLASSIC']), ValidationError)))
both = LeagueSettings(pool_sources=['WOTC', 'BOT'], wotc_sets=['2003', '2004'], player_filters={**no_small, 'min_year': 2000, 'set_expansion': ['2003-BS']})
bot_part, wotc_part = LeagueCardPool.from_settings(both, '2001').parts
check("Bot and WOTC cards can mix, each with its own sets", (bot_part.showdown_sets, wotc_part.showdown_sets) == (('2001',), ('2003', '2004')))
check("and only the limits it can answer", bot_part.filters == {**no_small, 'min_year': 2000} and wotc_part.filters == {'min_year': 2000, 'set_expansion': ['2003-BS']})
check("a mix has to name its WOTC sets", bool(error(lambda: LeagueSettings(pool_sources=['BOT', 'WOTC']), ValidationError)))
check("a draft can mix in releases", LeagueSettings(pool_sources=['RELEASE', 'BOT']).pool_sources == ['BOT', 'RELEASE'])
check("and so can brought teams", LeagueSettings(roster_mode='bring', pool_sources=['BOT', 'RELEASE']).pool_sources == ['BOT', 'RELEASE'])
check("one source reads the same either way", LeagueSettings(pool_source='WOTC') == LeagueSettings(pool_sources=['WOTC']))
one_set = LeagueRules(LeagueSettings(pool_source='WOTC'), '2004')
check("naming the same set again is no change", not one_set.differs(LeagueRules(LeagueSettings(pool_source='WOTC', wotc_sets=['2004']), '2004')))
check("adding one is", one_set.differs(LeagueRules(LeagueSettings(pool_source='WOTC', wotc_sets=['2003', '2004']), '2004')))

# ----------------------------------------------------------
SETTINGS = LeagueSettings(roster_mode='bring', pool_source='BOT', team_count=4, roster_size=14, min_bench=1, min_bullpen=1, num_starters=2)


def make_league(**settings) -> dict:
    return {'league_id': 'L1', 'commissioner_user_id': 'user0', 'name': 'L', 'status': 'open', 'showdown_set': '2005', 'edition_ids': [],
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

full_price = LeagueTeamCheck(db, make_league(bench_pts_multiplier=1, two_way_pts_multiplier=1)).check(team)[0]
check("multipliers of 1 charge full points", full_price == sum(db.cards[s['card_id']]['points'] for s in team['roster']))
check("a two-way player's two cards are one season", LeagueTeamCheck(db, make_league(one_version_per_player=True)).check(team)[1] == [])
db.cards['two-p']['year'] = '1999'
check("two seasons of a player are caught when limited", 'More than one season of' in '. '.join(LeagueTeamCheck(db, make_league(one_version_per_player=True)).check(team)[1]))
check("and fine when not", LeagueTeamCheck(db, make_league()).check(team)[1] == [])

db.cards['rel'] = {**card_row('rel', 'SS', 300, player='ss'), 'card_source': 'RELEASE'}
with_release = {'pool_sources': ['BOT', 'RELEASE'], 'pool_source': 'BOT'}
add_release = lambda r: r[4].update(card_id='rel', card_source='RELEASE')
check("a release card fits a league with releases", problems(add_release, **with_release) == '', problems(add_release, **with_release))
check("and not one without", "not from the league's" in problems(add_release))
db.cards['rel']['source_card_id'] = db.cards['IF-0']['source_card_id'] = 'same'
check("a card and a release's copy of it can't both be on a team", 'Has a card and a copy of it' in problems(add_release, **with_release), problems(add_release, **with_release))
release_league = {**make_league(**with_release), 'edition_ids': ['e1']}
check("a manager's copy is held to the league's editions", LeagueTeamEntries(db, release_league).inherited_fields()['player_filters']['release_edition_id'] == ['e1'])
check("which a league without releases doesn't have", 'release_edition_id' not in LeagueTeamEntries(db, make_league()).inherited_fields()['player_filters'])

# ----------------------------------------------------------
print("\nSHARED BETWEEN TEAMS")
db = FakeEntryDB(build_pool(seed=4))
pair = [{'slot_id': f'm{i}', 'user_id': f'user{i}', 'display_name': f'Manager {i}'} for i in range(2)]
db.teams = {'t0': make_team(), 'same': make_team('same', 'user1'), 'other': make_team('other', 'user1', card='3')}
no_cards, no_players = (LeagueTeamEntries(db, make_league(team_overlap=overlap, cpu_fill=True)) for overlap in ('card', 'player'))
no_cards.enter(pair[0], 't0')
check("a card on an entered team is taken", 'Already on another team' in error(lambda: no_cards.enter(pair[1], 'same')))
check("your own entry doesn't count against you", not error(lambda: no_cards.enter(pair[0], 't0')))
check("the options say so too", {o['team_id']: bool(o['problems']) for o in no_cards.options(pair[1])} == {'same': True, 'other': False}, str(no_cards.options(pair[1])))
db.cards['C-3'].update(bref_id=db.cards['C-0']['bref_id'], year='1998')
check("another season of a player is fine when only cards are limited", not error(lambda: no_cards.enter(pair[1], 'other')))
check("and taken when players are", 'Already on another team: C C-3' in error(lambda: no_players.enter(pair[1], 'other')))
no_cards.start(pair, 1)
taken = {db.cards[s['card_id']]['bref_id'] for t in db.started['teams'].values() if t['user_id'] for s in t['roster']}
check("CPU teams leave entered players alone",
      not taken & {db.cards[s['card_id']]['bref_id'] for t in db.started['teams'].values() if t['user_id'] is None for s in t['roster']})
db.teams['other']['roster'][0]['card_id'] = 'C-0'
db.added.clear()
clash = error(lambda: no_cards.start(pair, 1))
check("a clash added after entering stops the start and names the later team", 'Team other' in clash and 'C C-0' in clash and not db.added, clash)

# ----------------------------------------------------------
print("\nCLUBS AND CARD LIMITS")
CLUBS = tuple(MlbClub(code, code, league, f"{league} EAST") for code, league in (('WSN', 'NL'), ('ATH', 'AL')))
MlbClubs.for_year = staticmethod(lambda year: CLUBS)
db = FakeEntryDB(build_pool(seed=4))
for index, card in enumerate(db.cards.values()):
    card['team'] = 'MON' if index % 2 else 'OAK'
limited = make_league(card_team_limit='custom')
montreal = {'slot_id': 'm0', 'user_id': 'user0', 'display_name': 'Manager 0', 'card_teams': ['WSN']}
check("a franchise covers its old codes", LeagueAlignment(LeagueSettings(**limited['settings'])).allowed_card_teams(montreal) == ['MON', 'WSN'])
db.teams = {'t0': make_team()}
check("cards from another franchise keep a team out", 'can only use MON/WSN cards' in error(lambda: LeagueTeamEntries(db, limited).enter(montreal, 't0')))
check("a team without limits of its own can use any", not error(lambda: LeagueTeamEntries(db, limited).enter({**montreal, 'card_teams': []}, 't0')))
check("nor does a limit apply when the league has none", not error(lambda: LeagueTeamEntries(db, make_league()).enter(montreal, 't0')))

mlb = LeagueSettings(**{**SETTINGS.model_dump(), 'team_count': 30, 'schedule_source': 'mlb', 'schedule_year': 2026, 'card_team_limit': 'club'})
people = [{'slot_id': 'm0', 'user_id': 'u0', 'display_name': 'Ann', 'mlb_club': 'ATH'}, {'slot_id': 'm1', 'user_id': 'u1', 'display_name': 'Bo'}]
place = LeagueAlignment(mlb).place
check("a manager without a club holds up the start", 'an MLB club from Bo' in error(lambda: place(people, 0, random.Random(1))))
check("so does a seat nobody fills", 'needs 2 teams' in error(lambda: place(people[:1], 0, random.Random(1))))
check("a CPU team takes the club that's left", [p['mlb_club'] for p in place(people[:1], 1, random.Random(1))] == ['ATH', 'WSN'])
halves = LeagueAlignment(LeagueSettings(team_count=6, divisions=['East', 'West']))
check("teams without a division even them out",
      sorted(p['division'] for p in halves.place([{'division': 'East'}, {'division': 'East'}, {'division': 'Gone'}], 3, random.Random(1))) == ['East'] * 3 + ['West'] * 3)
for label, settings in (("an MLB schedule needs a season", {'schedule_source': 'mlb', 'team_count': 30}),
                        ("and 30 teams", {'schedule_source': 'mlb', 'schedule_year': 2026, 'team_count': 8}),
                        ("one division isn't enough", {'divisions': ['East']}), ("names can't repeat", {'divisions': ['East', 'east']}),
                        ("a club limit needs clubs", {'roster_mode': 'bring', 'pool_source': 'BOT', 'card_team_limit': 'club'}),
                        ("card limits need brought teams", {'card_team_limit': 'custom'})):
    check(label, bool(error(lambda: LeagueSettings(**settings), ValidationError)))

# ----------------------------------------------------------
print("\nCHANGING THE RULES")


def rules(**changes) -> LeagueRules:
    return LeagueRules(LeagueSettings(**{**SETTINGS.model_dump(), **changes}), '2001')


old = rules()
check("no change is no news", not old.differs(rules()) and not old.differs(rules(cpu_fill=not SETTINGS.cpu_fill)))
check("a new cap is", old.differs(rules(pts_cap=4321)))
check("so is a new simulation setting", old.differs(rules(game_rules={'icons': True})))
check("a league from before simulation settings plays as it did", LeagueSettings().game_rules == GameRules.season(fatigue='off'))
check("a new one starts with fatigue on", rules(game_rules={}).settings.game_rules == GameRules.season(fatigue='always'))
check("settings left out keep the league's default", rules(game_rules={'platoon_roll_adjustment': 2}).settings.game_rules == GameRules.league(platoon_roll_adjustment=2))
check("a stored copy reads back the same", LeagueSettings(**json.loads(json.dumps(rules(game_rules={'fatigue': 'always'}).as_row()['settings']))).game_rules.fatigue == 'always')
ended = datetime(2027, 1, 1, 12)  # NO TIME ZONE, AS THE COLUMN HAS IT
changed = {'rule_changes': [{'changed_at': f'2027-01-01T{hour}:00:00+00:00', 'rules': {}} for hour in (11, 13)]}
check("every change shows until a season is over", len(LeagueRules.changes_since_season(changed, {'status': 'setup', 'completed_at': None})) == 2)
check("then only ones for the next season", LeagueRules.changes_since_season(changed, {'status': 'complete', 'completed_at': ended}) == changed['rule_changes'][1:])


class RulesDB:
    """A league whose season is on. `is_open` is whether it still takes simulation settings."""

    def __init__(self, is_open: bool) -> None:
        self.is_open, self.saved = is_open, None

    def get_league_season(self, league_id): return {'season_id': 's1', 'league_id': 'l1', 'season_number': 1, 'status': 'setup', 'rules': LeagueRules.snapshot(LEAGUE)}
    def set_league_game_rules(self, league_id, season_id, game_rules, replaced):
        self.saved = (game_rules, replaced) if self.is_open else None
        return self.is_open


LEAGUE = {'league_id': 'l1', 'commissioner_user_id': 'u', 'settings': SETTINGS.model_dump(), 'showdown_set': '2003', 'edition_ids': []}


def change_in_season(payload: dict, is_open: bool = True) -> tuple[RulesDB, str]:
    db, told = RulesDB(is_open), leagues_api.Notifier
    leagues_api.Notifier = lambda _db: SimpleNamespace(league_rules_changed=lambda *_: None)
    try:
        with Flask('test').test_request_context():
            g.user_id = 'u'
            return db, error(lambda: leagues_api._change_rules(db, SimpleNamespace(league=LEAGUE, slots=[]), payload, is_public=False), leagues_api._ApiError)
    finally:
        leagues_api.Notifier = told


db, problem = change_in_season({'settings': {'game_rules': {'icons': True}}})
check("simulation settings can change before the first game", not problem and db.saved[0]['icons'] is True and db.saved[1]['settings']['game_rules']['icons'] is False, problem)
check("but not after it", 'locked' in (change_in_season({'settings': {'game_rules': {'icons': True}}}, is_open=False)[1] or ''))
for label, payload in (("nothing else can", {'settings': {'pts_cap': 9}}), ("nor anything along with them", {'settings': {'game_rules': {'icons': True}, 'pts_cap': 9}}), ("nor the set", {'settings': {'game_rules': {'icons': True}}, 'showdown_set': '2001'})):
    db, problem = change_in_season(payload)
    check(label, 'locked' in (problem or '') and db.saved is None, problem)
check("handedness has a limit", bool(error(lambda: LeagueSettings(game_rules={'platoon_roll_adjustment': 9}), ValidationError)))
check("so is a new set", old.differs(LeagueRules(old.settings, '2002')))
check("the card source is fixed", 'card source' in (old.change_problem(rules(pool_source='WOTC'), 'open', 2) or ''))
check("so is drafting", 'drafts' in (old.change_problem(rules(roster_mode='draft'), 'open', 2) or ''))
grown = rules(team_count=SETTINGS.team_count + 2)
check("an open league can grow", old.change_problem(grown, 'open', 2) is None)
check("but not under the teams it has", 'already has 9' in (old.change_problem(grown, 'open', 9) or '') or grown.settings.team_count >= 9)
check("teams are set once it has played", "can't change after the first season" in (old.change_problem(grown, 'active', 2) or ''))
played = {'rules': LeagueRules.snapshot({**make_league(), 'showdown_set': '2001'})}
check("a season keeps the rules it started with", LeagueRules.in_season({**make_league(pts_cap=1), 'showdown_set': '2005'}, played)['showdown_set'] == '2001')
check("a season from before copies uses the league's", LeagueRules.in_season({'showdown_set': '2005'}, {'rules': None})['showdown_set'] == '2005')
MlbClubs.for_year = staticmethod(lambda year: (MlbClub('OAK' if year < 2025 else 'ATH', 'A', 'AL', 'AL WEST'), MlbClub('MON' if year < 2005 else 'WSN', 'W', 'NL', 'NL EAST')))
back = rules(team_count=30, schedule_source='mlb', schedule_year=2004)
check("clubs follow their franchise to another year", back.moved_clubs([{'slot_id': 'a', 'mlb_club': 'ATH'}, {'slot_id': 'b', 'mlb_club': 'MON'}, {'slot_id': 'c', 'mlb_club': None}]) == {'a': 'OAK'})

db = FakeEntryDB(build_pool(seed=4))
db.teams = {'t0': make_team(), 't1': make_team(team_id='t1', user_id='user1')}
two = [{'slot_id': f'm{i}', 'user_id': f'user{i}', 'display_name': f'Manager {i}'} for i in range(2)]
for slot, team_id in zip(two, ('t0', 't1')):
    LeagueTeamEntries(db, make_league()).enter(slot, team_id)
check("teams that still fit aren't marked", LeagueTeamEntries(db, make_league()).recheck(two) == {} and db.problems == {'m0': [], 'm1': []})
LeagueTeamEntries(db, make_league(pts_cap=1000)).recheck(two)
check("a lower cap marks both, and both stay in", all('over the 1000' in db.problems[m][0] for m in ('m0', 'm1')) and len(db.entries) == 2, db.problems)
check("both hold up the start", "2 teams don't fit" in error(lambda: LeagueTeamEntries(db, make_league(pts_cap=1000)).start(two, 1)))
LeagueTeamEntries(db, make_league()).recheck(two, {'m0'})
check("one can be checked on its own", db.problems['m0'] == [] and db.problems['m1'] != [])
LeagueTeamEntries(db, make_league(team_overlap='card')).recheck(two)
check("whoever entered first keeps a shared card", db.problems['m0'] == [] and 'Already on another team' in db.problems['m1'][0], db.problems)

# ----------------------------------------------------------
print("\nONE MANAGER, TWO TEAMS")
db = FakeEntryDB(build_pool(seed=4))
both = [{'slot_id': f'm{i}', 'user_id': 'user0', 'display_name': 'Manager 0'} for i in range(2)]
db.teams = {'t0': make_team(), 'copy': make_team('copy'), 'other': make_team('other', card='3')}
shared, unshared = LeagueTeamEntries(db, make_league()), LeagueTeamEntries(db, make_league(team_overlap='card'))
check("both are waited on", 'Manager 0 (2 teams)' in error(lambda: shared.start(both, 1)), error(lambda: shared.start(both, 1)))
shared.enter(both[0], 't0')
check("the same team can't be entered twice", 'Already entered as another team' in error(lambda: shared.enter(both[1], 't0')))
check("and the options say so", [o['team_id'] for o in shared.options(both[1]) if o['problems']] == ['t0'])
check("their two teams follow the repeat limits too", 'Already on another team' in error(lambda: unshared.enter(both[1], 'copy')))
unshared.enter(both[1], 'other')
unshared.start(both, 1)
check("each slot gets its own team", [t['name'] for t in db.started['teams'].values()] == ['Team t0', 'Team other'])

# ----------------------------------------------------------
print("\nENTERING")
db = FakeEntryDB(build_pool(seed=4))
db.teams = {'t0': make_team(), 't1': make_team('t1', 'user1'), 'short': make_team('short')}
db.teams['short']['roster'].pop()
members = [{'slot_id': f'm{i}', 'user_id': f'user{i}', 'display_name': f'Manager {i}'} for i in range(2)]
entries = LeagueTeamEntries(db, make_league())
options = {o['team_id']: o['problems'] for o in entries.options(members[0])}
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
shared_cards = {s['card_id'] for t in started['teams'].values() for s in t['roster']}
check("the same card can be on both teams", len(shared_cards) == 14)

frozen: dict = {}
db.get_league_unfrozen_cards = lambda season_id: [{'card_id': c, 'card_source': 'BOT'} for c in sorted(shared_cards - set(frozen))]
db.freeze_league_cards = lambda season_id, cards: frozen.update(cards)
LeagueSeasonCards(db, 'season-1').freeze()
check("every card is frozen once", set(frozen) == shared_cards)
kept = dict(frozen)
LeagueSeasonCards(db, 'season-1').freeze()
check("and stays as it was when run again", frozen == kept)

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
      "Team t1 (Manager 1) doesn't fit" in error(lambda: filling.start(members, 1)) and not db.added)
members[1]['is_cpu_controlled'] = True
db.entries.pop('m1')
filling.start(members, 1)
check("a manager who handed over to the CPU gets a roster", len(db.started['teams']['m1']['roster']) == 14)

# ----------------------------------------------------------
print("\nTHE NEXT SEASON")
db = FakeEntryDB(build_pool(seed=4))
trio = [*({'slot_id': f'm{i}', 'user_id': f'user{i}', 'display_name': f'Manager {i}'} for i in range(2)), {'slot_id': 'cpu', 'user_id': None, 'display_name': 'CPU'}]
db.teams = {'t0': make_team(), 't1': make_team('t1', 'user1')}
again = LeagueTeamEntries(db, {**make_league(), 'status': 'active'})
for slot, team_id in zip(trio, ('t0', 't1')):
    again.enter(slot, team_id)
again.start(trio, 1)
first = db.started['teams']
check("entered teams are marked, and the CPU's own build isn't", [t.get('creation_source') for t in first.values()] == ['league_entry', 'league_entry', None])


def last_season(slot_id, **changes) -> dict:
    """Season 1's team for a slot as it finished, renamed during the season."""
    db.teams[f'{slot_id}-s1'] = {**make_team(f'{slot_id}-s1'), 'source': 'league', 'name': f'Renamed {slot_id}', 'roster': first[slot_id]['roster']}
    is_cpu = slot_id == 'cpu'
    return {'slot_id': slot_id, 'team_id': f'{slot_id}-s1', 'own_look': None, 'was_entered': not is_cpu, 'has_entry': not is_cpu, 'is_entry_unchanged': not is_cpu, **changes}


def second_season(*carryovers, league=again) -> dict:
    db.carryovers = list(carryovers)
    league.start(trio, 2)
    return db.started['teams']


inherited = LeagueTeamEntries(db, make_league(player_filters={'min_year': 1990})).inherited_fields()
check("a new manager's copy follows the league's rules",
      (inherited['roster_size'], inherited['allowed_sets_by_source'], inherited['player_filters'].get('min_year')) == (14, {'BOT': ['2005']}, 1990), str(inherited))
check("a drafting league has no team to hand over", LeagueTeamEntries(db, make_league(roster_mode='draft')).inherited_fields() is None)
OWN_LOOK = {'abbreviation': 'OWN', 'primary_color': 'rgb(3,3,3)', 'secondary_color': 'rgb(4,4,4)'}
second = second_season(last_season('m0', own_look=OWN_LOOK), last_season('m1', is_entry_unchanged=False), last_season('cpu'))
check("an unchanged team keeps last season's name and lineups", (second['m0']['name'], second['m0']['lineups_from_team_id']) == ('Renamed m0', 'm0-s1'))
check("under its own look, not its club's", second['m0']['abbreviation'] == 'OWN')
check("a changed or swapped one plays as it is now", (second['m1']['name'], second['m1']['lineups_from_team_id']) == ('Team t1', 't1'))
check("a CPU-built roster plays on", second['cpu']['roster'] == first['cpu']['roster'] and second['cpu']['lineups_from_team_id'] == 'cpu-s1')
check("and is still marked as the CPU's", 'creation_source' not in second['cpu'])
rebuilt = second_season(last_season('m0'), last_season('m1'), last_season('cpu', was_entered=True))
check("a seat whose entered team came out gets a new build", 'lineups_from_team_id' not in rebuilt['cpu'] and len(rebuilt['cpu']['roster']) == 14)
late = last_season('m0')
db.teams['m0-s1']['roster'] = db.teams['m0-s1']['roster'][:-1]
check("a team that no longer fits falls back to the entered one", second_season(late, last_season('m1'), last_season('cpu'))['m0']['lineups_from_team_id'] == 't0')

# ----------------------------------------------------------
print("\nCPU TEAMS THE COMMISSIONER PICKS")
MlbClubs.for_year = staticmethod(lambda year: CLUBS)
db = FakeEntryDB(build_pool(seed=4))
for card_id, card in db.cards.items():
    card['team'] = 'MON' if card_id.endswith('-0') or card_id.endswith('-1') or card_id.endswith('-2') else 'OAK'
db.teams = {
    'mine': make_team('mine'), 'public': {**make_team('public', 'user9', card='3'), 'is_public': True},
    'private': {**make_team('private', 'user9', card='3'), 'is_public': False}, 'copy': {**make_team('copy', 'user8'), 'is_public': True},
}
solo = [{'slot_id': 'm0', 'user_id': 'user0', 'display_name': 'Manager 0'}]
cpu_entries = LeagueTeamEntries(db, make_league(team_overlap='card', cpu_fill=True, card_team_limit='custom'))
checked = {o['team_id']: o['problems'] for o in cpu_entries.cpu_options(solo, ['mine', 'public', 'private', 'gone'])}
check("the commissioner's own and public teams can be used", checked['mine'] == [] and checked['public'] == [], str(checked))
check("private and deleted ones can't", all('deleted or made private' in checked[t][0] for t in ('private', 'gone')), str(checked))
check("no more teams than open seats", 'open seat' in error(lambda: cpu_entries.add_cpu_teams(solo * 3, ['mine', 'public']), Exception))
skipped = cpu_entries.add_cpu_teams(solo, ['mine', 'copy', 'public'])
check("teams that clash with one picked before them are skipped", [s['team_id'] for s in skipped] == ['copy'] and 'Already on another team' in skipped[0]['problems'][0], str(skipped))
check("the rest get CPU seats under their names", db.added == [(None, 'Team mine'), (None, 'Team public')], str(db.added))
check("someone else's team is copied, the commissioner's own isn't", [db.entries['cpu0'], db.entries['cpu1']] == ['mine', 'public-copy'], str(db.entries))
check("limited to their franchise's cards", [seat['card_teams'] for seat in db.seats] == [['WSN'], ['ATH']], str(db.seats))
seated = solo + [{'slot_id': f'cpu{i}', 'user_id': None, 'display_name': f'Team {name}'} for i, name in enumerate(('mine', 'public'))]
check("a team already in the league can't go in twice", 'Already entered' in cpu_entries.cpu_options(seated, ['public'])[0]['problems'][0])
check("but can stay in its own seat", cpu_entries.cpu_options(seated, ['public'], seated[2])[0]['problems'] == [])
check("nor can its owner enter it", 'Already entered' in error(lambda: cpu_entries.enter({'slot_id': 'm9', 'user_id': 'user9'}, 'public')))
co_league = {**make_league(team_overlap='allowed', cpu_fill=True), 'co_commissioner_user_ids': ['user5']}
db.teams.update({'theirs': make_team('theirs', 'user5'), 'cpu-copy': {**make_team('cpu-copy', 'user7'), 'creation_source': 'league_cpu'}})
by_co = LeagueTeamEntries(db, co_league, 'user5')
CPU_SEAT = {'slot_id': 'x', 'user_id': None}
usable = lambda entries: {t for t in ('mine', 'theirs', 'private', 'public', 'cpu-copy') if entries._usable(CPU_SEAT, db.teams[t])}
check("a co-commissioner picks their own or public teams, not the head's private ones", usable(by_co) == {'theirs', 'public'}, str(usable(by_co)))
check("and gets the copies", [by_co._cpu_entry(db.teams[t])['copy_for'] for t in ('theirs', 'public')] == [None, 'user5'])
check("once entered, any commissioner's team or CPU copy stays good, even if who added it has left",
      usable(LeagueTeamEntries(db, co_league)) == {'mine', 'theirs', 'public', 'cpu-copy'})
# REPEATS ALLOWED FROM HERE: THE POOL ISN'T BIG ENOUGH FOR THREE TEAMS THAT SHARE NOTHING
loose = LeagueTeamEntries(db, make_league(cpu_fill=True, card_team_limit='custom'))
db.teams['spare'] = {**make_team('spare')}
db.entries['m0'] = 'spare'
loose.start(seated, 1)
started_cpu = [t for t in db.started['teams'].values() if t['user_id'] is None]
check("the season starts with them as built", [t['name'] for t in started_cpu[:2]] == ['Team mine', 'Team public'] and started_cpu[0]['lineups_from_team_id'] == 'mine')
check("and the CPU still fills the seat left over", len(db.started['teams']) == 4 and len(started_cpu) == 3 and db.added[-1][0] is None)
db.teams.pop('public')
check("its owner deleting theirs changes nothing", not error(lambda: loose.start(seated, 1)))
db.entries.pop('cpu1')
db.teams['next'] = make_team('next')
loose.set_cpu_team(seated, seated[2], 'next')
check("a CPU team can be given another, and takes its name", db.entries['cpu1'] == 'next' and db.renamed == ('cpu1', 'Team next'))
db.entries.pop('cpu1')
loose.start(seated, 1)
check("without one, the CPU builds its roster under the same name", db.started['teams']['cpu1']['name'] == 'Team public' and len(db.started['teams']['cpu1']['roster']) == 14)
clubs = LeagueAlignment(LeagueSettings(**{**mlb.model_dump(), 'card_team_limit': 'none'}))
check("a team's club is the franchise all its cards are from", clubs.home_club({'MON', 'WSN'}) == 'WSN' and clubs.home_club({'MON', 'OAK'}) is None and clubs.home_club(set()) is None)

# ----------------------------------------------------------
print("\nPOOL SIZE")
# THE USUAL POOL HAS 12 CATCHERS
def pool_size_problem(**settings) -> str:
    league = make_league(roster_mode='bring', pool_source='BOT', pool_sources=['BOT'], team_count=13, **settings)
    rules = LeagueSettings(**league['settings'])
    return error(lambda: leagues_api._check_pool_size(FakeEntryDB(build_pool(seed=4)), LeagueCardPool.from_league(league), rules, 13))


check("teams that may share cards only need a pool for one", pool_size_problem() == '', pool_size_problem())
check("teams that can't share need enough to go around", 'need' in pool_size_problem(team_overlap='player'), pool_size_problem(team_overlap='player'))

if failures:
    print(f"\n{len(failures)} CHECK(S) FAILED:")
    for line in failures:
        print(f"  - {line}")
    sys.exit(1)
print("\nAll checks passed.")
