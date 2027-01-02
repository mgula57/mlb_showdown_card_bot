"""Offline checks for league reporting: chart odds, season totals, team reports and league history.

No database, no network. Run as `python tests/test_league_reports.py`.
"""

import os
import sys
from collections import Counter
from pathlib import Path
from random import Random
from types import SimpleNamespace

sys.path.append(str(Path(os.path.dirname(__file__)).parent))

from mlb_showdown_bot.core.league import LeagueCardPoints, LeagueCardRuns, LeagueHistory, LeagueSeasonAwards, LeagueTeamReport, LeagueTeamUsage
from mlb_showdown_bot.core.league.season_totals import LeagueSeasonTotals
from mlb_showdown_bot.core.shared.player_position import PlayerType
from mlb_showdown_bot.core.simulation.fielding import FieldingGroup, FieldingLine, FieldingTally, RunExpectancy
from mlb_showdown_bot.core.shared.hand import Hand
from mlb_showdown_bot.core.simulation.matchup_odds import MatchupOdds
from mlb_showdown_bot.core.simulation.rules import GameRules
from mlb_showdown_bot.core.simulation.inning import Inning
from mlb_showdown_bot.core.simulation.plate_appearance import PlateAppearance, Roll
from mlb_showdown_bot.core.simulation.result import Result
from mlb_showdown_bot.core.simulation.rules import SEASON_RULES
from mlb_showdown_bot.core.simulation.runners import Runner, Runners

failures: list[str] = []


def check(label: str, condition: bool, detail: object = "") -> None:
    print(f"  {'PASS' if condition else 'FAIL'}  {label}{f' -- {detail}' if detail != '' and not condition else ''}")
    if not condition:
        failures.append(label)


# ----------------------------------------------------------
print("CHART ODDS")
for chance in (0.15, 0.25, 0.35):
    roller = SimpleNamespace(rules=SEASON_RULES, rng=Random(7))
    rolled = Counter(PlateAppearance.random_plus_or_minus_to_roll(roller, chance) for _ in range(200_000))
    odds = PlateAppearance.nudge_odds(chance)
    check(f"nudges at {chance} add up to 1", abs(sum(odds.values()) - 1) < 1e-9)
    check(f"nudges at {chance} match what's rolled", all(abs(rolled[n] / 200_000 - odds[n]) < 0.004 for n in odds), (rolled, odds))


def card(id: str, player_type: PlayerType, command: int, cutoff: int, good: Result, bad: Result) -> SimpleNamespace:
    return SimpleNamespace(id=id, player_type=player_type, chart=SimpleNamespace(command=command), result_for_roll=lambda roll: good if roll > cutoff else bad)


odds = MatchupOdds()
hitter = card('h', PlayerType.HITTER, 10, 5, Result('hr'), Result('so'))
ace, scrub = card('a', PlayerType.PITCHER, 6, 18, Result('bb'), Result('gb')), card('s', PlayerType.PITCHER, 0, 10, Result('bb'), Result('gb'))
facing = odds.against(hitter, [(ace, 1), (scrub, 1)])
check("a plate appearance always ends in something", abs(sum(facing.values()) - 1) < 1e-9, facing)
check("more control wins more pitches", odds.pitcher_advantage(6, 10) > odds.pitcher_advantage(0, 10))
check("a better pitcher holds a hitter down", odds.against(hitter, [(ace, 1)])['hr'] < odds.against(hitter, [(scrub, 1)])['hr'])
check("a hitter and a pitcher see the same matchup", all(abs(odds.against(hitter, [(ace, 1)])[key] - odds.against(ace, [(hitter, 1)])[key]) < 1e-9 for key in ('hr', 'so', 'bb', 'gb')))
check("no opponents, no odds", odds.against(hitter, []) == {})

by_hand = MatchupOdds(GameRules.league(platoon_roll_adjustment=2))
hitter.hand, ace.hand, scrub.hand = Hand.RIGHT, Hand.RIGHT, Hand.LEFT
check("a same-handed pitcher has the edge", by_hand.against(hitter, [(ace, 1)])['hr'] < odds.against(hitter, [(ace, 1)])['hr'])
check("an opposite-handed hitter does", by_hand.against(hitter, [(scrub, 1)])['hr'] > odds.against(hitter, [(scrub, 1)])['hr'])
check("on the pitcher's chart too", by_hand.chart(scrub, PlateAppearance.platoon_nudge_odds(hitter, scrub, GameRules.league(platoon_roll_adjustment=2)))[Result('bb')] > odds.chart(scrub)[Result('bb')])
check("handed odds still add up", abs(sum(by_hand.against(hitter, [(ace, 1), (scrub, 2)]).values()) - 1) < 1e-9)
check("and both sides still agree", all(abs(by_hand.against(hitter, [(ace, 1)])[key] - by_hand.against(ace, [(hitter, 1)])[key]) < 1e-9 for key in ('hr', 'so', 'bb', 'gb')))

# ----------------------------------------------------------
print("\nFIELDING")


class Dice:
    """Rolls whatever it's told to."""

    def __init__(self, die: int, chance: float = 0.0) -> None:
        self.die, self.chance = die, chance

    def randint(self, low: int, high: int) -> int:
        return min(self.die, high)

    def random(self) -> float:
        return self.chance


def play(bases: dict[int, int], outs: int, result: Result, die: int, steals: float = 1.0) -> PlateAppearance:
    """A plate appearance with runners (base -> Speed) that has got to its result. `steals` under the odds of going sends the runner."""
    inning = Inning(inning=1, is_top=True)
    inning.runners = Runners(runners=[Runner(id=f'r{base}', name=f'r{base}', base=base, speed=speed, pitcher_id='p') for base, speed in sorted(bases.items(), reverse=True)])  # LEAD RUNNER FIRST
    inning.outs = outs
    batter = SimpleNamespace(id='h', name='h', speed=15, convert_to_runner=lambda base, pitcher_id: Runner(id='h', name='h', base=base, speed=10, pitcher_id=pitcher_id))
    at_bat = PlateAppearance(hitter=batter, pitcher=SimpleNamespace(id='p', name='p'), inning=inning, rng=Dice(die, steals))
    at_bat.check_and_execute_steal(SimpleNamespace(defense_for_position_slot=lambda _: 5))
    at_bat.swing = Roll(roll=1, result=result)
    at_bat.runners_before_swing = at_bat.runners.snapshot()
    if at_bat.total_outs < 3:
        at_bat._resolve_swing()
    at_bat.check_and_execute_double_play(infield_defense=10)
    at_bat.check_and_execute_advance(outfield_defense=5)
    return at_bat


def fielded(at_bat: PlateAppearance, group: FieldingGroup) -> FieldingLine:
    tally = FieldingTally()
    tally.record(at_bat)
    return tally.lines[group]


value = RunExpectancy.value
CA, IF, OF = FieldingGroup.CATCHER, FieldingGroup.INFIELD, FieldingGroup.OUTFIELD
caught, stolen, held = (fielded(play({1: 15}, 0, Result.SO, die, steals), CA) for die, steals in ((20, 0.0), (1, 0.0), (1, 1.0)))
check("a caught stealing", (caught.outs, caught.attempts) == (1, 1) and abs(caught.runs - (value((), 1) - value({1}, 0))) < 1e-9, caught)
check("a stolen base", (stolen.outs, stolen.attempts) == (0, 1) and abs(stolen.runs - (value({2}, 0) - value({1}, 0))) < 1e-9, stolen)
check("a runner who stays put is still a chance", (held.chances, held.attempts, held.runs) == (1, 0, 0), held)
turned, beaten = (fielded(play({1: 10, 3: 10}, 0, Result.GB, die), IF) for die in (20, 1))
check("a double play lets the run in with nobody out", abs(turned.runs - (value((), 2) - value({1}, 1))) < 1e-9, turned)
check("a batter who beats it costs nothing", (beaten.chances, beaten.outs, beaten.runs) == (1, 0, 0), beaten)
ended = fielded(play({1: 10, 3: 10}, 1, Result.GB, 20), IF)
check("one that ends the inning takes the run away", abs(ended.runs - (0 - value({1}, 2) - 1)) < 1e-9, ended)
scored, thrown_out = (fielded(play({3: 15}, 0, Result.FB, die), OF) for die in (1, 20))
check("a run scored on the outfield", abs(scored.runs - (1 + value((), 1) - value({3}, 1))) < 1e-9, scored)
check("a runner thrown out at home", (thrown_out.outs, thrown_out.runs) == (1, value((), 2) - value({3}, 1)), thrown_out)
slow = fielded(play({2: 8}, 0, Result.SINGLE, 1), OF)
check("a slow runner on 3rd after a single is a chance for the outfield", slow.chances == 1, slow)
check("nobody on, nothing to field", all(line.chances == 0 for line in (fielded(play({}, 0, Result.SINGLE, 1), group) for group in FieldingGroup)))
check("a better infield should cost less", turned.expected_runs(12) < turned.expected_runs(4) < turned.expected_runs(-3))
check("in between two known ratings", abs(turned.expected_runs(6) - (turned.expected_runs(4) + turned.expected_runs(8)) / 2) < 1e-9)
one = FieldingTally()
one.record(play({1: 10}, 0, Result.GB, 20))
twice = one.added_to(one.added_to(None))
check("games add up", (twice['IF']['chances'], twice['IF']['outs'], twice['IF']['rating']) == (2, 2, 20), twice['IF'])

# ----------------------------------------------------------
print("\nSEASON TOTALS")


def game(index: int, home: str, away: str, home_score: int, away_score: int, round: str = 'REG') -> dict:
    return {'game_index': index, 'day': index, 'home_key': home, 'away_key': away, 'home_score': home_score, 'away_score': away_score, 'round': round}


games = [game(1, 'A', 'B', 5, 4), game(2, 'B', 'A', 1, 2), game(3, 'A', 'B', 9, 0), game(4, 'B', 'A', 3, 2), game(5, 'A', 'B', 1, 0, 'WS')]
state = {
    'team_keys': {'A': 'ta', 'B': 'tb'}, 'divisions': {'East': ['A', 'B']}, 'regular_records_final': True,
    'teams': {'A': {'wins': 3, 'losses': 1, 'runs_scored': 18, 'runs_allowed': 8}, 'B': {'wins': 1, 'losses': 3, 'runs_scored': 8, 'runs_allowed': 18}},
}
totals = LeagueSeasonTotals(state, {}, [{'team_id': 'ta', 'slot_id': 'a'}, {'team_id': 'tb', 'slot_id': 'b'}], [], games, True, 'A')
a, b = totals.team_records()
check("streaks only count the regular season", (a['longest_win_streak'], a['longest_losing_streak']) == (3, 1), a)
check("postseason wins are kept apart", (a['wins'], a['postseason_wins'], b['postseason_losses']) == (3, 1, 1))
check("the division goes to the better record", a['is_division_winner'] and not b['is_division_winner'])
check("the champion is marked", a['finish'] == 'CHAMPION' and b['finish'] is None)

# ----------------------------------------------------------
print("\nTEAM REPORT")


def hitter_row(slot: str, card_id: str, spot: str, points: int, hr: int, expected_hr: float, pa: int = 600) -> dict:
    singles = 100
    return {
        'season_id': 's', 'season_number': 1, 'slot_id': slot, 'card_id': card_id, 'player_id': f'p-{card_id}', 'player_type': 'Hitter', 'name': card_id, 'card_year': '2001', 'card_team': 'NYY',
        'card_source': 'BOT', 'points': points, 'command': 10, 'position': spot, 'roster_position': spot, 'positions_played': {spot: pa}, 'stage': 'REG',
        'totals': {'g': 150, 'pa': pa, 'ab': pa - 50, 'h': singles + hr, '1b': singles, 'hr': hr, 'bb': 50, 'r': hr, 'rbi': hr, 'so': 100},
        'expected': {'1b': singles / pa, 'hr': expected_hr / pa, 'bb': 50 / pa, 'so': 1 - (singles + expected_hr + 50) / pa},
    }


def pitcher_row(slot: str, card_id: str, role: str, earned: int, expected_hr: float) -> dict:
    return {
        'season_id': 's', 'season_number': 1, 'slot_id': slot, 'card_id': card_id, 'player_id': f'p-{card_id}', 'player_type': 'Pitcher', 'name': card_id, 'card_year': '2001', 'card_team': 'NYY',
        'card_source': 'BOT', 'points': 300, 'command': 4, 'position': 'STARTER', 'roster_position': role, 'positions_played': {}, 'stage': 'REG',
        'totals': {'g': 30, 'pa': 800, 'ip': 200, 'er': earned, 'h': 200, '1b': 180, 'hr': 20, 'bb': 50, 'so': 150, 'wins': 10, 'losses': 10},
        'expected': {'1b': 180 / 800, 'hr': expected_hr / 800, 'bb': 50 / 800, 'so': 1 - (230 + expected_hr) / 800},
    }


def team_row(slot: str, wins: int, scored: int, allowed: int, number: int = 1, **more) -> dict:
    return {'season_number': number, 'season_name': None, 'is_test': False, 'season_id': 's', 'slot_id': slot, 'team_id': f't{slot}', 'team_key': slot.upper(), 'abbreviation': slot.upper(), 'name': f'Team {slot}', 'user_id': 'u', 'display_name': slot, 'manager': f'@{slot}',
            'primary_color': None, 'secondary_color': None, 'status': 'complete', 'wins': wins, 'losses': 162 - wins, 'runs_scored': scored, 'runs_allowed': allowed, 'is_division_winner': False,
            'playoff_seed': None, 'finish': None, 'postseason_wins': 0, 'postseason_losses': 0, 'longest_win_streak': 5, 'longest_losing_streak': 4, **more}


players = [
    # a's CATCHER IS A BAD CARD, ITS SHORTSTOP A GOOD ONE THAT HAD NO LUCK
    hitter_row('a', 'weak-c', 'CA', 100, 5, 5), hitter_row('b', 'good-c', 'CA', 100, 35, 35), hitter_row('c', 'dear-c', 'CA', 500, 40, 40),
    hitter_row('a', 'luckless-ss', 'SS', 200, 5, 30), hitter_row('b', 'ss', 'SS', 200, 30, 30), hitter_row('c', 'ss-2', 'SS', 200, 30, 30),
    pitcher_row('a', 'ace', 'SP1', 50, 10), pitcher_row('b', 'arm', 'SP1', 100, 30), pitcher_row('c', 'arm-2', 'CLOSER', 100, 30),
]
team_rows = [team_row('a', 90, 700, 700), team_row('b', 85, 750, 650), team_row('c', 68, 600, 800)]
season_games = [game(1, 'A', 'B', 5, 4), game(2, 'B', 'A', 1, 2), game(3, 'A', 'C', 0, 9), game(4, 'A', 'B', 1, 0, 'WS')]
report = LeagueTeamReport({'season_number': 1}, 'a', team_rows, players, season_games, {'year': 2001, 'start_date': None})
payload = report.payload()
spots = {spot['spot']: spot for spot in payload['spots']}
check("only spots the team filled, worst first", list(spots)[-1] == 'SP' and set(spots) == {'CA', 'SS', 'SP'}, list(spots))
check("runs at a spot add up to nothing across the league", abs(sum(card.runs for card in report.runs.cards if card.is_hitter)) < 1e-6)
check("a weak card is the card's fault", spots['CA']['verdict'] == 'bad_card' and spots['CA']['rank'] == 3, spots['CA'])
check("a good card that slumped is bad luck", spots['SS']['verdict'] == 'bad_luck', spots['SS'])
check("a good season from a good card", spots['SP']['verdict'] == 'good_card' and spots['SP']['rank'] == 1, spots['SP'])
check("each spot names who played it", [player['card_id'] for player in spots['CA']['players']] == ['weak-c'] and spots['CA']['players'][0]['share'] == 1, spots['CA']['players'])
split_time = [{**hitter_row('a', 'regular', 'LF', 300, 30, 30), 'positions_played': {'LF': 500, 'DH': 100}}, hitter_row('a', 'backup', 'LF', 50, 2, 5, pa=100)]
left = next(spot for spot in LeagueTeamReport({'season_number': 1}, 'a', team_rows, players + split_time, season_games, {'year': 2001, 'start_date': None}).payload()['spots'] if spot['spot'] == 'LF')
check("most used first, by time at the spot", [(player['card_id'], player['share']) for player in left['players']] == [('regular', 0.833), ('backup', 0.167)], left['players'])
check("a spot's players add up to its runs", abs(sum(player['runs'] for player in left['players']) - left['runs']) < 0.11, left)
check("ties share a points rank", spots['SS']['points_rank'] == 1 and spots['CA']['points_rank'] == 2, spots['CA'])
check("card and luck make up the runs", all(abs(card.card_runs + card.luck_runs - card.runs) < 1e-9 for card in report.runs.cards))
record = payload['record']
check("no defense for a season that didn't keep it", payload['defense'] is None)
tallies = {slot: {group: {'chances': 100, 'attempts': attempts, 'outs': outs, 'rating': rating * 100, 'runs': runs, 'curve': [40 - 4 * step for step in range(8)]} for group in ('CA', 'IF', 'OF')}
           for slot, attempts, outs, rating, runs in (('a', 35, 30, 8, -10), ('b', 55, 20, 4, 20), ('c', 60, 25, 0, 20))}
defense = LeagueTeamReport({'season_number': 1}, 'a', [{**row, 'fielding': tallies[row['slot_id']]} for row in team_rows], players, season_games, {'year': 2001, 'start_date': None}).payload()['defense']
check("each group against the league's average", [(line['group'], line['runs'], line['rank']) for line in defense] == [(group, 20, 1) for group in ('CA', 'IF', 'OF')], defense)
check("attempts next to an average team's in as many chances", (defense[0]['attempts'], defense[0]['league_attempts']) == (35, 50), defense[0])
check("the rating's share, then the rest", (defense[0]['card_runs'], defense[0]['luck_runs'], defense[0]['rating'], defense[0]['league_rating']) == (4, 16, 8, 4), defense[0])
check("even runs point to an even record", record['expected_wins'] == 81)
check("splits skip the postseason", record['splits']['one_run'] == {'wins': 2, 'losses': 0} and record['splits']['home'] == {'wins': 1, 'losses': 1}, record['splits'])
check("winning teams are the ones over .500", record['splits']['winning_teams'] == {'wins': 2, 'losses': 0}, record['splits'])
check("run ranks", (record['runs_scored_rank'], record['runs_allowed_rank']) == (2, 2))


class FakeDb:
    def __init__(self, banned: tuple = ()) -> None:
        self.banned = banned

    def fetch_league_cards(self, pool, ids):
        return [{'release_card_id': id, 'is_in_pool': id not in self.banned, 'team': 'NYY'} for id in ids]


def league(**settings) -> dict:
    return {'league_id': 'l', 'showdown_set': '2001', 'edition_ids': [], 'settings': {
        'team_count': 3, 'roster_size': 25, 'num_starters': 5, 'min_bench': 4, 'min_bullpen': 5, 'pts_cap': 5000, 'roster_mode': 'bring', 'pool_source': 'BOT', **settings}}


slot = {'slot_id': 'a', 'mlb_club': None, 'division': None, 'card_teams': ['BOS']}
ideas = report.ideas(FakeDb(), league(), slot)
check("an idea is a better card at a similar cost", [(idea['spot'], [card['card_id'] for card in idea['cards']]) for idea in ideas] == [('CA', ['good-c'])], ideas)
check("bad luck gets no ideas", all(idea['spot'] != 'SS' for idea in ideas))
check("a card the league doesn't allow isn't one", report.ideas(FakeDb(('good-c',)), league(), slot) == [])
check("nor one from a club the team can't use", report.ideas(FakeDb(), league(card_team_limit='custom'), slot) == [])

# ----------------------------------------------------------
print("\nPLAYER DEFENSE AND POINTS")


def tally(infield_rating: float, infield_runs: float) -> dict:
    """A team whose infield is worth 4 runs a point, with nothing going on elsewhere."""
    quiet = {'chances': 100, 'attempts': 0, 'outs': 0, 'rating': 500, 'runs': 0, 'curve': [0] * 8}
    return {'CA': quiet, 'OF': quiet, 'IF': {'chances': 100, 'attempts': 100, 'outs': 50, 'rating': infield_rating * 100, 'runs': infield_runs, 'curve': [100 - 16 * step for step in range(8)]}}


gloves = [
    {**hitter_row(slot, f'{slot}-{spot}', spot, 200, 20, 20), 'fielding': {spot: rating}}
    for slot, ratings in (('a', {'SS': 5, '2B': 3}), ('b', {'SS': 1, '2B': 3})) for spot, rating in ratings.items()
]
arms = [pitcher_row('a', 'starter', 'SP1', 80, 20), {**pitcher_row('a', 'reliever', 'CLOSER', 80, 20)}, pitcher_row('b', 'starter-b', 'SP1', 80, 20), pitcher_row('b', 'reliever-b', 'CLOSER', 80, 20)]
clubs = [{**team_row('a', 90, 700, 700), 'fielding': tally(8, -30)}, {**team_row('b', 72, 700, 700), 'fielding': tally(4, 10)}]
fielded_runs = LeagueCardRuns([*gloves, *arms], clubs, 2001)
runs = {card.row['card_id']: card for card in fielded_runs.cards}
check("a better glove than the average shortstop's", (runs['a-SS'].fielding_runs, runs['b-SS'].fielding_runs) == (8, -8), runs['a-SS'])
check("an average glove is worth nothing", (runs['a-2B'].fielding_runs, runs['b-2B'].fielding_runs) == (0, 0), runs['a-2B'])
check("the fielders add up to their team's rating", all(
    abs(sum(card.fielding_runs for card in fielded_runs.cards if card.row['slot_id'] == slot) - sum(fielded_runs.defense.saved_by_rating(group, slot) for group in FieldingGroup)) < 1e-6 for slot in 'ab'))
check("a glove counts as the card's, not luck's", abs(runs['a-SS'].card_runs - 8) < 1e-6 and abs(runs['a-SS'].luck_runs) < 1e-6, runs['a-SS'])
check("what the defense saved comes off the pitchers, by batters faced", (round(runs['starter'].runs, 6), round(runs['reliever'].runs, 6), round(runs['starter-b'].runs, 6)) == (-10, -10, 10), runs['starter'])
moved = {**hitter_row('a', 'utility', 'SS', 200, 20, 20), 'positions_played': {'SS': 300, 'DH': 300}, 'fielding': {'SS': 5, 'DH': 0}}
split = {card.row['card_id']: card for card in LeagueCardRuns([moved, *gloves[1:]], clubs, 2001).cards}
check("time at DH earns nothing in the field", split['utility'].fielding_runs > 0 and split['utility'].shares['SS'] == 0.5)

untracked = LeagueCardRuns(gloves, [team_row('a', 90, 700, 700), team_row('b', 72, 700, 700)], 2001)
check("no credit for a season that didn't keep defense", all(card.fielding_runs == 0 for card in untracked.cards))
check("nor points", LeagueCardPoints(untracked, 1).worth(untracked.cards[0]) is None)

# TEN SHORTSTOPS WHOSE CHARTS COST WHAT THEY'RE WORTH, ONE OF WHICH HAD A TERRIBLE YEAR, AND A PART-TIMER
priced = [{**hitter_row('a' if n % 2 else 'b', f'ss{n}', 'SS', 100 + 40 * n, 5 + 3 * n if n != 9 else 5, 5 + 3 * n), 'fielding': {'SS': 0}} for n in range(10)]
priced.append({**hitter_row('a', 'part', 'SS', 200, 1, 1, pa=150), 'fielding': {'SS': 0}})
market = LeagueCardRuns(priced, [{**club, 'fielding': tally(5, 0)} for club in clubs], 2001)
worth = LeagueCardPoints(market, 1)
cards = {card.row['card_id']: card for card in market.cards}
fair = [worth.worth(cards[f'ss{n}']) for n in range(9)]
check("cards that played to their charts are worth what they cost", fair == [100 + 40 * n for n in range(9)], fair)
check("a terrible year is worth less than the card", worth.worth(cards['ss9']) < 250, worth.worth(cards['ss9']))
check("too little playing time to say", worth.worth(cards['part']) is None)
cards['ss1'].runs = cards['ss1'].card_runs + 20
check("luck is paid at the going rate", worth.worth(cards['ss1']) == round((140 + 20 * worth.going_rates['hitter'].per_run) / 10) * 10, worth.worth(cards['ss1']))
check("a chart nobody measured can't be compared with", (cards['ss2'].row.pop('expected'), worth.worth(cards['ss2']))[1] is None)
cards['ss0'].runs = -500
check("never under the cheapest card", worth.worth(cards['ss0']) == 10)
check("too few pitchers for a going rate", LeagueCardPoints(fielded_runs, 1).worth(runs['starter']) is None)

# TEN STARTERS AS GOOD AS EACH OTHER PER BATTER, PRICED BY HOW DEEP THEY GO: 4 TO 8.5 INNINGS
def workhorse(n: int, points: int) -> dict:
    row = pitcher_row('a' if n % 2 else 'b', f'sp{n}', 'SP1', 80, 20)
    outings = {'g': 30, 'ip': 120 + 15 * n}
    return {**row, 'points': points, 'totals': {**row['totals'], **outings, 'er': outings['ip'] * 0.4, 'pa': outings['ip'] * 4}}


def rotation(points: list[int]) -> tuple[LeagueCardPoints, dict]:
    season = LeagueCardRuns([workhorse(n, cost) for n, cost in enumerate(points)], [{**club, 'fielding': tally(5, 0)} for club in clubs], 2001)
    return LeagueCardPoints(season, 1), {card.row['card_id']: card for card in season.cards}


worth, cards = rotation([200 + 40 * n for n in range(10)])
check("what innings cost isn't put down to runs", worth.going_rates['SP'].per_inning > 50, worth.going_rates)
underpriced = cards['sp0']
underpriced.runs = underpriced.card_runs - 5
check("a card that did worse than its chart is never worth more than it cost", worth.worth(underpriced) <= 200, worth.worth(underpriced))
worth, cards = rotation([600 - 40 * n for n in range(10)])
check("innings never count against a pitcher", all(rate.per_inning >= 0 for rate in worth.going_rates.values()), worth.going_rates)

# ----------------------------------------------------------
print("\nUSAGE")


def pitched(id: str, order: int, outs: int, entered: float = 1.0, runs: int = 0, note: str = '', score: tuple = None) -> dict:
    kept = {'team_runs_at_entry': score[0], 'opp_runs_at_entry': score[1]} if score else {}
    return {'id': id, 'order': order, 'entered_in_inning': entered, 'stats': {'outs': outs, 'earned_runs': runs, 'note': note}, **kept}


def played(day: int, is_home: bool, lineup: dict, pitching: list[dict], innings: list[tuple] = ()) -> dict:
    return {'day': day, 'is_home': is_home, 'pitching': pitching, 'batting': [{'id': id, 'position': spot, 'is_substitute': False} for id, spot in lineup.items()],
            'innings': [{'num': n, 'away_runs': away, 'home_runs': home} for n, (away, home) in enumerate(innings, start=1)]}


def rostered(id: str, position: str, player_type: str, ip: int = 0) -> dict:
    return {'card_id': id, 'card_source': 'BOT', 'roster_position': position, 'player_type': player_type, 'player_id': id, 'name': id, 'card_year': '2001', 'card_team': 'NYY', 'points': 100, 'command': 4, 'ip': ip}


roster = [rostered('c', 'C', 'Hitter'), rostered('lf', 'LF', 'Hitter'), rostered('rf', 'RF', 'Hitter'), rostered('sub', 'BE', 'Hitter'), rostered('sub-c', 'BE', 'Hitter'), rostered('idle', 'BE', 'Hitter'),
          rostered('sp', 'SP1', 'Pitcher', 6), rostered('sp-idle', 'SP2', 'Pitcher', 6), rostered('rp', 'RP', 'Pitcher', 1), rostered('rp-idle', 'RP', 'Pitcher', 1)]
regulars = {'c': 'CA', 'lf': 'LF', 'rf': 'RF'}
season_rows = [{**card, 'totals': {'pa': 4, 'ab': 4, 'h': 1, '1b': 1}} for card in roster if card['card_id'] in ('c', 'lf', 'rf', 'sub', 'sub-c')]
innings = [(1, 0)] * 6 + [(0, 3), (0, 0), (0, 0)]   # VISITORS LEAD 6-0 AFTER SIX, HOME SCORES 3 IN THE 7TH
box = LeagueTeamUsage([
    played(1, True, regulars, [pitched('sp', 0, 27, note='(W)')]),                                                          # FINISHED IT HIMSELF
    played(2, True, {'c': 'CA', 'rf': 'LF', 'sub': 'RF'}, [pitched('sp', 0, 15), pitched('rp', 1, 6, 8.0, 1, '(BS, W)')], innings),     # rf MOVED OVER FOR lf
    played(3, False, {'sub-c': 'CA', 'sub': 'LF', 'rf': 'RF'}, [pitched('sp', 0, 19), pitched('rp', 1, 3, 7.0)], innings),
    played(5, True, regulars, [pitched('sp', 0, 12), pitched('rp', 1, 3, 7 + 1 / 3, score=(2, 2))], innings),
], season_rows, roster).payload()
starter, starter_idle = box['starters']
check("short starts are the ones someone else finished", (starter['games'], starter['short_starts'], starter['long_starts'], starter['card_ip']) == (4, 2, 2, 6), starter)
reliever, reliever_idle = box['bullpen']
check("the score as he came in", (reliever['ahead'], reliever['tied'], reliever['behind'], reliever['close']) == (1, 1, 1, 2), reliever)
check("a score that was kept isn't an estimate", not box['is_entry_score_estimated'])
check("a day after pitching", reliever['back_to_back'] == 1, reliever)
check("decisions", (reliever['wins'], reliever['blown_saves'], reliever['saves'], starter['wins']) == (1, 1, 0, 1), reliever)
check("the whole bullpen's innings", reliever['innings_share'] == 1 and reliever['innings'] == 4)
check("pitchers who never got in are listed by role", (starter_idle['card_id'], reliever_idle['card_id'], reliever_idle['games'], reliever_idle['entered']) == ('sp-idle', 'rp-idle', 0, []), box)
bench = {row['card_id']: row for row in box['bench']}
check("only the bench, those who never played included", {id: row['games'] for id, row in bench.items()} == {'sub': 2, 'sub-c': 1, 'idle': 0}, bench)
check("whoever sat, even when a regular moved over", [(row['name'], row['games']) for row in bench['sub']['filled_in_for']] == [('lf', 2)], bench['sub'])
check("and the catcher's backup for the catcher", [row['name'] for row in bench['sub-c']['filled_in_for']] == ['c'], bench['sub-c'])
late = LeagueTeamUsage([played(1, True, regulars, [pitched('sp', 0, 19), pitched('rp', 1, 3, 7 + 1 / 3)], innings)], season_rows, roster).payload()
check("mid-inning without one is an estimate", late['is_entry_score_estimated'] and late['bullpen'][0]['behind'] == 1, late['bullpen'])

# ----------------------------------------------------------
print("\nLEAGUE HISTORY")
history = LeagueHistory([
    team_row('a', 90, 700, 600, 1, finish='CHAMPION', playoff_seed=1, is_division_winner=True), team_row('b', 72, 600, 700, 1, finish='WS', playoff_seed=2),
    team_row('a', 70, 500, 700, 2), team_row('b', 92, 700, 500, 2, finish='CHAMPION', playoff_seed=1),
    team_row('a', 5, 40, 20, 3, losses=1, status='regular', longest_win_streak=9), team_row('b', 1, 20, 40, 3, losses=5, status='regular'),
])
first, second = history.standings()
check("records add up", (first['slot_id'], first['wins'], first['losses']) == ('a', 165, 165) or (first['slot_id'], first['wins']) == ('b', 165), first)
by_slot = {team['slot_id']: team for team in (first, second)}
check("titles and pennants", (by_slot['a']['championships'], by_slot['a']['pennants'], by_slot['b']['championships'], by_slot['b']['pennants']) == (1, 1, 1, 2), by_slot)
records = {row['label']: row for row in history.records({'margin': {**season_games[2], 'season_number': 1, 'home_key': 'A', 'away_key': 'B'}})}
check("a season under way isn't the fewest wins", records['Fewest wins']['value'] == '70', records['Fewest wins'])
check("but its streak counts", records['Longest win streak']['value'] == '9')
check("a blowout goes to the winner", records['Biggest blowout']['holders'][0]['abbreviation'] == 'B' and records['Biggest blowout']['value'] == '9-0', records['Biggest blowout'])
check("nobody's playoff wins, no record", 'Most playoff wins' not in records)

rows = [
    {**hitter_row('a', 'x-1998', 'SS', 300, 40, 40), 'player_id': 'x', 'name': 'X', 'season_number': 1, 'season_id': 's1'},
    {**hitter_row('b', 'x-2001', 'SS', 400, 20, 20), 'player_id': 'x', 'name': 'X', 'season_number': 2, 'season_id': 's2'},
    {**hitter_row('a', 'short', 'SS', 400, 9, 9, pa=20), 'player_id': 'y', 'name': 'Y', 'season_number': 2, 'season_id': 's2', 'totals': {'g': 5, 'pa': 20, 'ab': 20, 'h': 18, 'hr': 9, '1b': 9}},
]
leaders = {span: {board['key']: board for board in boards} for span, boards in history.leaders(rows).items()}
check("two cards of one player are two careers", [(entry['card_id'], entry['value'], entry['card_year']) for entry in leaders['career']['hr']['entries'][:2]] == [('x-1998', 40, '2001'), ('x-2001', 20, '2001')], leaders['career']['hr'])
moved = {**rows[0], 'slot_id': 'b', 'season_number': 2, 'season_id': 's2'}
careers = {board['key']: board for board in history.leaders([*rows, moved])['career']}
check("a career adds up a card's seasons and teams", (careers['hr']['entries'][0]['value'], len(careers['hr']['entries'][0]['teams'])) == (80, 2), careers['hr'])
check("with everyone who managed it", careers['hr']['entries'][0]['managers'] == ['@a', '@b'], careers['hr'])
check("a season is one line", leaders['season']['hr']['entries'][0]['value'] == 40)
check("a few at bats don't win a batting title", [entry['card_id'] for entry in leaders['season']['ba']['entries']] == ['x-1998', 'x-2001'])
awards = {1: {'mvp': [{'player': {'id': 'x-1998'}}, {'player': {'id': 'x-2001'}}], 'series_mvps': [{'round': 'WS', 'player': {'id': 'x-1998'}}]}, 2: None}
card = history.card([rows[0], {**rows[0], 'stage': 'POST'}, moved], [], {'s1': 2001, 's2': 2001}, awards)
check("a card's seasons, newest first", [(season['season_number'], season['slot_id']) for season in card['seasons']] == [(2, 'b'), (1, 'a')])
check("postseason beside the regular season", card['seasons'][1]['postseason'] is not None and card['seasons'][0]['postseason'] is None)
check("a card's totals, each stage apart", (card['regular']['hr'], card['postseason']['hr']) == (80, 40), card['regular'])
check("only its own awards", [award['label'] for award in card['awards']] == ['MVP', 'World Series MVP'], card['awards'])

averages = {entry['card_id']: entry['per_season'] for entry in careers['hr']['entries']}
check("a career average is per season", (averages['x-1998'], averages['x-2001']) == (40, 20), averages)
check("a batting average has none", all(entry['per_season'] is None for entry in careers['ba']['entries']), careers['ba'])
playing = {**rows[0], 'season_number': 3, 'season_id': 's3'}
under_way = {board['key']: board for board in history.leaders([rows[0], playing])['career']}['hr']['entries'][0]
check("a season under way isn't in the average", (under_way['value'], under_way['per_season']) == (80, 40), under_way)


def fielder(slot: str, id: str, season: int, rating: int, pa: int, spot: str = 'SS') -> dict:
    return {**rows[0], 'slot_id': slot, 'card_id': id, 'season_number': season, 'season_id': f's{season}', 'positions_played': {spot: pa}, 'fielding': {spot: rating}}


gloves = [fielder('a', 'slick', 1, 5, 500), fielder('b', 'steady', 1, 4, 600), fielder('b', 'sub', 1, 6, 30), fielder('b', 'bat', 1, 0, 600, 'DH'),
          fielder('b', 'slick', 2, 5, 600), fielder('a', 'other', 2, 5, 500), fielder('a', 'other', 3, 5, 500)]
won = history.gold_gloves(gloves)
check("the best regular wins, more playing time breaks a tie", {n: [row['card_id'] for row in winners] for n, winners in won.items()} == {1: ['slick'], 2: ['slick']}, won)
trophies = history.with_gold_gloves({1: {'mvp': [{'player': {'id': 'steady', 'team': 'B'}}]}, 2: None, 3: None}, gloves)
boards = {board['key']: board for board in history.award_leaders(trophies, gloves)}
check("awards add up over seasons and teams", [(entry['card_id'], entry['value'], entry['seasons'], len(entry['teams'])) for entry in boards['gold_gloves']['entries']] == [('slick', 2, [1, 2], 2)], boards)
check("only awards somebody won", list(boards) == ['mvp', 'gold_gloves'], list(boards))

# ----------------------------------------------------------
print("\nTEST SEASONS")


def league_with(*test_seasons: int) -> LeagueHistory:
    """`a` wins 90, 120 and 70 games over three seasons, with a title in the second."""
    return LeagueHistory([
        team_row(slot, wins, 700, 600, number, is_test=number in test_seasons, **({'finish': 'CHAMPION', 'playoff_seed': 1} if (slot, number) == ('a', 2) else {}))
        for number, wins_by_slot in ((1, {'a': 90, 'b': 72}), (2, {'a': 120, 'b': 42}), (3, {'a': 70, 'b': 92})) for slot, wins in wins_by_slot.items()
    ])


def titles(league: LeagueHistory) -> tuple[int, int]:
    team = next(team for team in league.standings() if team['slot_id'] == 'a')
    return team['wins'], team['championships']


across = [{**rows[0], 'season_number': number, 'season_id': f's{number}'} for number in (1, 2, 3)]
mvps = {number: {'mvp': [{'player': {'id': 'x-1998', 'team': 'A'}}]} for number in (1, 2, 3)}
years = {f's{number}': 2001 for number in (1, 2, 3)}
tested, real = league_with(2), league_with()
check("a test between two seasons doesn't count in the standings", titles(tested) == (160, 0), titles(tested))
check("and unmarking it brings it back", titles(real) == (280, 1), titles(real))
check("nor in the season by season", all([line['season_number'] for line in team['seasons']] == [1, 3] for team in tested.standings()))
check("nor in records", {row['label']: row['value'] for row in tested.records({})}['Most wins'] == '92', tested.records({}))
boards = {span: {board['key']: board['entries'] for board in found} for span, found in tested.leaders(across).items()}
check("nor in career or season leaders", (boards['career']['hr'][0]['value'], len(boards['season']['hr'])) == (80, 2), boards['career']['hr'])
check("nor in award leaders", tested.award_leaders(mvps, across)[0]['entries'][0]['seasons'] == [1, 3], tested.award_leaders(mvps, across))
card = tested.card(across, [], years, mvps)
check("a card's page lists it, marked", [(season['season_number'], season['is_test']) for season in card['seasons']] == [(3, False), (2, True), (1, False)], card['seasons'])
check("without adding it up", (card['regular']['hr'], [award['season_number'] for award in card['awards']]) == (80, [3, 1]), card['awards'])
card = tested.card([across[1]], [], years, {2: mvps[2]})
check("a card that only played in a test still has a page", (len(card['seasons']), card['regular'], card['awards']) == (1, None, []), card)
empty = league_with(1, 2, 3)
check("a league of only tests has no history", (empty.standings(), empty.leaders(across), empty.award_leaders(mvps, across), empty.records({})) == ([], {'career': [], 'season': []}, [], []))


def award_season(status: str, **settings) -> dict:
    won = {key: [key] for key in ('mvp', 'cy_young', 'rookie_of_year', 'silver_sluggers', 'series_mvps')}
    return LeagueSeasonAwards({'status': status, 'rules': {'settings': settings}, 'awards': won, 'summary': {'year': 2001, 'awards': won}}).visible_season()


for status in ('regular', 'postseason'):
    shown = award_season(status)
    check(f"no awards during the {status} stage", shown['awards'] is None and shown['summary'] == {'year': 2001, 'awards': None}, shown)
shown = award_season('complete')
check("awards once it's over, without rookies by default", shown['awards'] == shown['summary']['awards'] and [key for key, won in shown['awards'].items() if won] == ['mvp', 'cy_young', 'silver_sluggers', 'series_mvps'], shown)
check("only the awards picked", [key for key, won in award_season('complete', awards=['rookie_of_year', 'mvp'])['awards'].items() if won] == ['mvp', 'rookie_of_year'])
shown = award_season('complete', awards=[])
check("a league can have none", shown['awards'] is None and shown['summary']['awards'] is None, shown)
check("a season without results", LeagueSeasonAwards({'status': 'setup', 'rules': None, 'awards': None, 'summary': None}).visible_season()['summary'] is None)

print(f"\n{len(failures)} failed: {failures}" if failures else "\nAll checks passed.")
sys.exit(1 if failures else 0)
