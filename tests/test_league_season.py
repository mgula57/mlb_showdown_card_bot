"""Offline checks for league season building blocks: the round-robin schedule and the bracket.

No database, no network. Run as `python tests/test_league_season.py`. The season runner (chunked play
against saved state) needs the league tables, so here it only plays stub teams to check which rules its
games are simmed under. The rest is exercised against the database instead.
"""

import contextlib
import io
import os
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from random import Random
from types import SimpleNamespace

sys.path.append(str(Path(os.path.dirname(__file__)).parent))
sys.path.append(os.path.dirname(__file__))

from pydantic import ValidationError

from mlb_showdown_bot.core.card.team_builder.team import Team as BuilderTeam, TeamRosterSlot
from mlb_showdown_bot.core.league import BracketConfig, LeagueBracket, LeagueRecap, LeagueSchedule, LeagueSeasonRunner, MlbLeagueSchedule, SeasonConfig
from mlb_showdown_bot.core.league.season import SimTarget
from mlb_showdown_bot.core.simulation.game import Game
from mlb_showdown_bot.core.shared.player_position import PlayerSubType, PlayerType
from mlb_showdown_bot.core.simulation.models import SeasonSimulationConfig, SeasonSimulationResult
from mlb_showdown_bot.core.simulation.rules import GameRules
from mlb_showdown_bot.core.simulation.standings import Standings
from mlb_showdown_bot.core.simulation.stats import Stats, builder_sim_id
from mlb_showdown_bot.core.simulation.summary import SeasonSummaryBuilder

with contextlib.redirect_stdout(io.StringIO()):
    from test_rotation_rest import build_team

failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    if condition:
        print(f"  PASS  {label}")
    else:
        failures.append(f"{label}{f' -- {detail}' if detail else ''}")
        print(f"  FAIL  {label}{f' -- {detail}' if detail else ''}")


# ----------------------------------------------------------
print("SCHEDULE")
for teams, games_per_team in ((2, 10), (4, 20), (5, 30), (7, 162), (8, 162), (12, 162), (30, 162)):
    keys = [f"T{i}" for i in range(teams)]
    games = LeagueSchedule(keys, games_per_team).games()
    played, home, by_day = Counter(), Counter(), {}
    for game in games:
        played[game.home_key] += 1
        played[game.away_key] += 1
        home[game.home_key] += 1
        by_day.setdefault(game.day, []).extend([game.home_key, game.away_key])
    label = f"{teams} teams x {games_per_team}"
    check(f"{label}: every team plays exactly {games_per_team}", set(played.values()) == {games_per_team}, dict(played))
    check(f"{label}: nobody plays twice in a day", all(len(day) == len(set(day)) for day in by_day.values()))
    check(f"{label}: no empty days on the calendar", sorted(by_day) == list(range(1, len(by_day) + 1)))
    check(f"{label}: home games within 6 of even", max(home.values()) - min(home.values()) <= 6, dict(home))
    check(f"{label}: game indexes run 1..N in order", [g.game_index for g in games] == list(range(1, len(games) + 1)))

# ----------------------------------------------------------
print("\nBRACKET CONFIG")
for teams, lengths, ok in ((4, [5, 7], True), (6, [3, 5, 7], True), (8, [1, 5, 7], True), (12, [3, 5, 7, 7], True), (16, [3, 5, 7, 7], True), (0, [], True),
                           (4, [5], False), (4, [4, 7], False), (5, [5, 7], False), (12, [3, 5, 7], False), (10, [3, 5, 7, 7], False)):
    try:
        BracketConfig(teams=teams, series_lengths=lengths)
        valid = True
    except ValidationError:
        valid = False
    check(f"{teams} teams {lengths} {'accepted' if ok else 'rejected'}", valid == ok)
check("round labels end with CS and WS", [r.value for r in BracketConfig.round_labels(3)] == ['DIV', 'CS', 'WS'])
check("four rounds start with the Wild Card", [r.value for r in BracketConfig.round_labels(4)] == ['WC', 'DIV', 'CS', 'WS'])
for teams, lengths, most in ((0, [], 0), (2, [7], 7), (6, [3, 5, 7], 23), (12, [3, 5, 7, 7], 53), (16, [3, 5, 7, 7], 65)):
    config = BracketConfig(teams=teams, series_lengths=lengths)
    check(f"{teams} teams: at most {most} games", config.max_games == most, config.max_games)


def play_out(bracket: LeagueBracket, seed: int = 1) -> LeagueBracket:
    """Play every game, saving and reloading the bracket between days. Returns the final bracket."""
    rng, index, days = Random(seed), 0, 0
    while not bracket.is_complete:
        days += 1
        for series, home, away, _ in bracket.todays_games():
            index += 1
            bracket.record_game(series.series_id, home if rng.random() < 0.55 else away, index)
        bracket = LeagueBracket.from_state(bracket.to_state())  # SAVED AND RELOADED BETWEEN EVERY DAY
    return bracket


print("\nBRACKET PLAY")
seeds = [f"S{i}" for i in range(1, 17)]
six = LeagueBracket.create(BracketConfig(teams=6, series_lengths=[3, 5, 7]), seeds)
first_round = [(six.seeds[s.high_seed], six.seeds[s.low_seed]) for s in six.series if s.round_index == 0 and not s.is_bye]
check("6 teams: 3v6 and 4v5 play the first round", sorted(first_round) == [('S3', 'S6'), ('S4', 'S5')], first_round)
round_two = [(s.high_seed, s.low_seed) for s in six.series if s.round_index == 1]
check("6 teams: seeds 1 and 2 wait in round 2", sorted(r[0] for r in round_two) == [1, 2] and all(r[1] is None for r in round_two), round_two)
check("6 teams: only the first round plays day 1", {s.round_index for s, *_ in six.todays_games()} == {0})

twelve = LeagueBracket.create(BracketConfig(teams=12, series_lengths=[3, 5, 7, 7]), seeds)
check("12 teams: seeds 1-4 wait in round 2", sorted(s.high_seed for s in twelve.series if s.round_index == 1) == [1, 2, 3, 4])
for teams in (12, 16):  # BETTER SEED ALWAYS WINS: EVERY ROUND SHOULD PAIR BEST WITH WORST OF WHO'S LEFT
    chalk = LeagueBracket.create(BracketConfig(teams=teams, series_lengths=[1, 1, 1, 1]), seeds)
    while not chalk.is_complete:
        for series, *_ in chalk.todays_games():
            chalk.record_game(series.series_id, chalk.seeds[series.high_seed], 1)
    pairs = [sorted((s.high_seed, s.low_seed) for s in chalk.series if s.round_index == r) for r in (1, 2, 3)]
    check(f"{teams} teams: favorites meet in seed order", pairs == [[(1, 8), (2, 7), (3, 6), (4, 5)], [(1, 4), (2, 3)], [(1, 2)]], pairs)

for teams, lengths in ((2, [7]), (4, [5, 7]), (6, [3, 5, 7]), (8, [1, 5, 7]), (12, [3, 5, 7, 7]), (16, [3, 5, 7, 7])):
    bracket = play_out(LeagueBracket.create(BracketConfig(teams=teams, series_lengths=lengths), seeds))
    check(f"{teams} teams: reaches a champion", bracket.is_complete and bracket.champion_key in seeds[:teams], bracket.champion_key)
    result = bracket.as_result({}, {})
    check(f"{teams} teams: result rounds match the bracket", list(result.rounds) == [r.value for r in BracketConfig.round_labels(len(lengths))], list(result.rounds))
    for round_value, series_list in result.rounds.items():
        for s in series_list:
            needed = lengths[[r.value for r in BracketConfig.round_labels(len(lengths))].index(round_value)] // 2 + 1
            if max(s.home_team_wins, s.away_team_wins) != needed or s.winner is None:
                check(f"{teams} teams: every series decided at {needed} wins", False, s)
    for s in [s for s in result.rounds['WS']]:
        check(f"{teams} teams: better seed hosts the final", s.home_team_seed < s.away_team_seed, (s.home_team_seed, s.away_team_seed))

print("\nTWO LEAGUES")
al, nl = [f"A{i}" for i in range(1, 7)], [f"N{i}" for i in range(1, 7)]
by_record = [key for pair in zip(nl, al) for key in pair]  # EVERY NL SEED HAS A BETTER RECORD THAN ITS AL TWIN
mlb_config = SeasonConfig.mlb().postseason
mlb = LeagueBracket.create_by_league(mlb_config, {'AL': al, 'NL': nl}, by_record)
opening = sorted((mlb.seeds[s.high_seed], mlb.seeds[s.low_seed]) for s, *_ in mlb.todays_games())
check("3v6 and 4v5 open in each league", opening == [('A3', 'A6'), ('A4', 'A5'), ('N3', 'N6'), ('N4', 'N5')], opening)
while not mlb.is_complete:
    for series, *_ in mlb.todays_games():
        mlb.record_game(series.series_id, mlb.seeds[series.high_seed], 1)
    mlb = LeagueBracket.from_state(mlb.to_state())
rounds = mlb.as_result({}, {}).rounds
check("leagues stay apart until the final", all(s.home_team[0] == s.away_team[0] == s.league[0] for name, group in rounds.items() if name != 'WS' for s in group))
check("the 1 seed waits for 4v5's winner", {(s.home_team, s.away_team) for s in rounds['DIV']} == {('A1', 'A4'), ('A2', 'A3'), ('N1', 'N4'), ('N2', 'N3')}, rounds['DIV'])
check("both 1 seeds show as 1", [(s.home_team_seed, s.away_team_seed, s.league) for s in rounds['WS']] == [(1, 1, None)])
check("the better record hosts the final", rounds['WS'][0].home_team == 'N1' and mlb.champion_key == 'N1')
check("division winners are seeded first", LeagueSeasonRunner._division_winners_first(['a', 'b', 'c', 'd'], [['a', 'b', 'c'], ['d']]) == ['a', 'd', 'b', 'c'])

print("\nMLB SCHEDULE")
clubs = ['AAA', 'BBB', 'CCC', 'DDD']
opening_day = date(2026, 3, 25)
rows = [(opening_day + timedelta(days=game.day - 1), game.home_key, game.away_key) for game in LeagueSchedule(clubs, 30).games()]
twice = next(row for row in rows if {'AAA', 'BBB'} == set(row[1:]))
gone = next(row for row in rows if {'CCC', 'DDD'} == set(row[1:]))
lopsided = [row for row in rows if row is not gone] + [twice]
for label, source in (("an even season is left alone", rows), ("a doubled game and a missing one even out", lopsided), ("a club two short is made whole", rows[1:-1])):
    real = MlbLeagueSchedule(2026, {club: club.lower() for club in clubs}, games=source)
    counts = Counter(key for game in real.games() for key in (game.home_key, game.away_key))
    check(label, len(set(counts.values())) == 1 and set(counts) == {'aaa', 'bbb', 'ccc', 'ddd'}, dict(counts))
state = {'year': 2026, 'start_date': '2026-03-25'}
check("days fall on the real dates", LeagueSeasonRunner._date(state, 8) == date(2026, 4, 1))
check("opening week in March plays with April", LeagueSeasonRunner._month(state, 1) == LeagueSeasonRunner._month(state, 37) == (2026, 4))
check("May is its own month", LeagueSeasonRunner._month(state, 38) == (2026, 5))

print("\nRECAPS")


def recap(seen: tuple[int, int], last_day: int, games: list[tuple]) -> dict | None:
    rows = [{'day': day, 'round': kind, 'status': 'final', 'home_key': 'ME' if home else 'XX', 'away_key': 'XX' if home else 'ME',
             'home_score': mine if home else theirs, 'away_score': theirs if home else mine} for day, kind, home, mine, theirs in games]
    slot = {'slot_id': 's', 'recap_season': seen[0], 'recap_day': seen[1]}
    return LeagueRecap({}, {'season_number': 2, 'last_day': last_day, 'config': {'games_per_team': 10}}, slot, {'abbreviation': 'ME'}).payload(rows, state)


season_games = [(1, 'REG', True, 5, 2), (2, 'REG', False, 1, 3), (3, 'REG', True, 4, 0), (4, 'REG', False, 6, 5)]
full = recap((1, 90), 4, season_games)
check("a new season starts unwatched", full is not None and all(game['is_new'] for game in full['games']))
check("it carries the running record", [(g['wins'], g['losses'], g['is_win']) for g in full['games']] == [(1, 0, True), (1, 1, False), (2, 1, True), (3, 1, True)])
later = recap((2, 1), 4, season_games)
check("only games since you last looked are new", [g['is_new'] for g in later['games']] == [False, True, True, True])
check("nothing once you're caught up", recap((2, 4), 4, season_games) is None)
check("a game or two waits for the next batch", recap((2, 2), 4, season_games) is None)
check("unless it's the postseason", [g['wins'] for g in recap((2, 4), 9, season_games + [(9, 'WC', True, 1, 0)])['games']][-1] == 3)

# ----------------------------------------------------------
print("\nSIMULATION SETTINGS")


class StubRunner(LeagueSeasonRunner):
    """Plays two stub teams from opening day, keeping what it would have saved."""

    def _builder_teams(self): return {}
    def _sim_teams(self, state, builder_teams): return {key: build_team(key) for key in state['team_keys']}
    def _save(self, *args): self.status, self.played = args[-2:]


class StubSeasonDB:
    def get_league_season_state(self, season_id):
        return {'year': 2023, 'team_keys': {'AAA': 'a', 'BBB': 'b'}, 'teams': {'AAA': {}, 'BBB': {}}, 'regular_days': 4, 'last_day': 0,
                'player_totals': {}, 'postseason_player_totals': {}, 'series_player_totals': {}}

    def get_league_games(self, season_id, status):
        return [game.__dict__ for game in LeagueSchedule(['AAA', 'BBB'], 4).games()]


def season_rules(season_settings: dict, league_settings: dict) -> tuple[StubRunner, list[GameRules]]:
    """Play a whole season, and the rules each of its games got."""
    used, simulate = [], Game.simulate
    config = {'games_per_team': 4, 'postseason': {'teams': 2, 'series_lengths': [3]}}
    runner = StubRunner(StubSeasonDB(), {'name': 'Test', 'settings': league_settings},
                        {'season_id': 's', 'status': 'regular', 'seed': 7, 'config': config, 'rules': {'settings': season_settings}})
    Game.simulate = lambda game, *args, **kwargs: (used.append(kwargs.get('rules')), simulate(game, *args, **kwargs))[1]
    try:
        runner.run(SimTarget.POSTSEASON_END)
    finally:
        Game.simulate = simulate
    return runner, used


chosen = {'icons': True, 'fatigue': 'always', 'starter_hook': 'runs', 'random_roll_adjustments': False, 'platoon_roll_adjustment': 2}
runner, used = season_rules({'game_rules': chosen}, {})
check("a season plays to a champion under them", runner.status == 'complete' and len(used) == len(runner.played) >= 6, (runner.status, len(used)))
check("every game gets them, postseason included", set(used) == {GameRules(**chosen)}, set(used))
before, used = season_rules({}, {'game_rules': chosen})
check("a season keeps the ones it started with", set(used) == {GameRules.league(fatigue='off')}, set(used))
usual = [(game['home_score'], game['away_score']) for game in before.played]
with_season_rules, _ = season_rules({'game_rules': GameRules.season().model_dump()}, {})
check("the defaults play out as leagues always have", usual == [(game['home_score'], game['away_score']) for game in with_season_rules.played])

# ----------------------------------------------------------
print("\nMy Team roster view")

league_teams = [
    BuilderTeam(name=abbr, abbreviation=abbr, roster=[TeamRosterSlot(card_id=f'{abbr}-card', card_source='BOT', roster_position='C')])
    for abbr in ('AAA', 'BBB')
]
season_config = SeasonSimulationConfig(year=2026, set='EXPANDED', custom_teams=league_teams)
club_rosters = SeasonSummaryBuilder(result=SimpleNamespace(config=season_config))._build_club_rosters()
check("every league team's roster is in the summary under its schedule key",
      {abbr: [slot.card_id for slot in roster.roster] for abbr, roster in club_rosters.items()} == {'AAA': ['AAA-card'], 'BBB': ['BBB-card']}, club_rosters)

# ----------------------------------------------------------
print("\nStarting pitchers")

fresh = runner.played[0]
saved = {**{key: value for key, value in runner.played[1].items() if key != 'result'},
         **{key: runner.played[1]['result'][key] for key in ('home_starting_pitcher', 'away_starting_pitcher')}}
undated = {key: value for key, value in saved.items() if not key.endswith('_starting_pitcher')}
light = [runner._light_game_result({'year': 2023}, row, {}) for row in (fresh, saved, undated)]
check("a game keeps its starters, just played or read back", all(game.home_starting_pitcher and game.away_starting_pitcher for game in light[:2]))
check("a game without any is fine", light[2].home_starting_pitcher is None)
for abbr in (None, light[0].home_team):
    builder = SeasonSummaryBuilder(result=SimpleNamespace(config=season_config, games=light, seeded_records={}), team_abbr=abbr)
    starters = builder._build_starters()
    lines = builder._build_season_games() if abbr is None else builder._build_games()
    ids = [(line.home_starter_id, line.away_starter_id) if abbr is None else (line.starter_id, line.opponent_starter_id) for line in lines]
    check(f"games point at their starters ({abbr or 'whole league'})", all(i in starters and starters[i].card_source for pair in ids[:2] for i in pair) and ids[2] == (None, None), ids)

# ----------------------------------------------------------
print("Stat leaders")


def hitter(index: int, homers: int, pa: int = 600, sim_id: str | None = None) -> Stats:
    return Stats(id=sim_id or f'hitter-{index}', name=f'Hitter {index}', team='CCC', player_type=PlayerType.HITTER, player_sub_type=PlayerSubType.POSITION_PLAYER,
                 totals={'pa': pa, 'ab': pa, 'h': homers, 'hr': homers})


lines = [hitter(i, homers=i) for i in range(1, 9)] + [hitter(9, homers=5, pa=5), hitter(10, homers=50, sim_id=builder_sim_id('AAA', 'AAA-card'))]
leader_result = SimpleNamespace(
    config=SimpleNamespace(all_takeovers={'AAA': league_teams[0]}, card_sources={}), player_stats=lines, league_totals={}, woba_weights={},
    stats_min_pa=250, stats_min_ip=60, stats_min_ip_rp=30,
)
leader_result.top_players = lambda **kwargs: SeasonSimulationResult.top_players(leader_result, **kwargs)
leaders = {line.name: line for line in SeasonSummaryBuilder(result=leader_result, team_abbr='AAA')._stat_leaders()}
check("a team's run keeps the rest of the league's leaders, once each", {'Hitter 10', 'Hitter 8', 'Hitter 7', 'Hitter 6'} <= set(leaders), list(leaders))
check("an average needs enough playing time", 'Hitter 9' not in leaders, list(leaders))
check("leaders go by schedule key", leaders['Hitter 10'].team == 'AAA' and leaders['Hitter 8'].team == 'CCC')

# ----------------------------------------------------------
print("Standings")


def standings_of(records: dict[str, tuple[int, int]]) -> Standings:
    teams = {name: build_team(name) for name in records}
    for name, (wins, losses) in records.items():
        teams[name].wins, teams[name].losses = wins, losses
    return Standings(year=2024, tournament=None, team_leagues={name: 'AL' for name in teams}, teams=teams, divisions_mapping={'AL EAST': list(teams)})


uneven = standings_of({'AAA': (10, 5), 'BBB': (10, 7), 'CCC': (8, 7), 'DDD': (10, 5)})
snapshot = uneven.as_result()
gaps = {record.name: record.games_back for record in snapshot.divisions['AL EAST']}
check("games back with uneven games played", gaps == {'AAA': None, 'DDD': None, 'BBB': 1.0, 'CCC': 2.0}, gaps)
uneven.teams['BBB'].playoff_seeding = 4
uneven.add_seeding(snapshot)
seeds = {record.name: record.playoff_seeding for record in snapshot.divisions['AL EAST']}
check("seeds reach a snapshot taken before the postseason", seeds == {'AAA': None, 'DDD': None, 'BBB': 4, 'CCC': None}, seeds)

# ----------------------------------------------------------

if failures:
    print(f"\n{len(failures)} CHECK(S) FAILED:")
    for line in failures:
        print(f"  - {line}")
    sys.exit(1)
print("\nAll checks passed.")
