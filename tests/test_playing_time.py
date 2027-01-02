"""Offline checks for a built team's days off (`core/simulation/playing_time.py`): how often regulars sit, by the
bench usage and real playing time rules, and who fills in.

No database, no network. Run as `python tests/test_playing_time.py`.
"""

import os
import sys
from datetime import date, timedelta
from pathlib import Path
from random import Random
from types import SimpleNamespace

sys.path.append(str(Path(os.path.dirname(__file__)).parent))

from mlb_showdown_bot.core.card.sets import Set
from mlb_showdown_bot.core.card.showdown_player_card import ShowdownPlayerCard
from mlb_showdown_bot.core.card.stats.stats_period import StatsPeriod, StatsPeriodType
from mlb_showdown_bot.core.data.replacement_season_averages import build_replacement_level_stats_for_card
from mlb_showdown_bot.core.shared.player_position import Position
from mlb_showdown_bot.core.simulation.game import Game
from mlb_showdown_bot.core.simulation.models import SimTeamIdentity
from mlb_showdown_bot.core.simulation.playing_time import PlayingTime
from mlb_showdown_bot.core.simulation.rules import GameKind, GameRules
from mlb_showdown_bot.core.simulation.team import SimTeam

YEAR, GAMES = 2023, 162
SPOTS = ["C", "1B", "2B", "3B", "SS", "LF", "CF", "RF", "DH"]
FIELDS = {"LF": "LF/RF", "RF": "LF/RF"}
failures: list[str] = []


def check(label: str, passed: bool, detail='') -> None:
    print(f"{'PASS' if passed else 'FAIL'}  {label}{f' - {detail}' if detail != '' and not passed else ''}")
    if not passed:
        failures.append(label)


def card(name: str, position: str, points: int = 300, games: int = 150, year: str = str(YEAR)) -> ShowdownPlayerCard:
    made = ShowdownPlayerCard(
        name=name, year=str(YEAR), set=Set._2003, build_on_init=True, print_to_cli=False,
        stats=build_replacement_level_stats_for_card(year=YEAR, player_type="PITCHER" if position in ("STARTER", "RELIEVER") else "HITTER", positions=[Position(position)]),
        stats_period=StatsPeriod(year=str(YEAR), type=StatsPeriodType.REPLACEMENT),
    )
    made.points, made.stats['G'], made.stats_period = points, games, StatsPeriod(year=year)
    return made


BASE = {spot: card(spot, FIELDS.get(spot, spot)) for spot in SPOTS}
SP, RP = card('SP', 'STARTER'), card('RP', 'RELIEVER')


def club(bench: dict[str, str] = {'B-SS': 'SS'}, **changed: dict) -> SimTeam:
    """Nine regulars, named by spot, with any `changed` ({points, games, year, stats}), and a bench of {id: position}."""
    cards = {spot: made.model_copy(deep=True) for spot, made in BASE.items()}
    for spot, changes in changed.items():
        cards[spot].points = changes.get('points', 300)
        cards[spot].stats['G'] = changes.get('games', 150)
        if 'year' in changes:
            cards[spot].stats_period = StatsPeriod(year=changes['year'])
        cards[spot].stats.update(changes.get('stats', {}))
    for player_id, position in bench.items():
        cards[player_id] = BASE[position].model_copy(deep=True)
    hitters = list(cards)
    cards.update({'P1': SP.model_copy(deep=True), 'R1': RP.model_copy(deep=True)})
    return SimTeam.from_mlb_game_roster(
        year=YEAR, cards=cards, identity=SimTeamIdentity(abbreviation='HOM', name='HOM'), lineup=[(spot, spot) for spot in SPOTS],
        starting_pitcher_id='P1', position_player_ids=hitters, bullpen_ids=['R1'],
    )


def season(team: SimTeam, rules: GameRules = GameRules.season(), games: int = GAMES) -> dict[str, int]:
    """Starts for each player."""
    team.rules = rules
    starts = {player.id: 0 for player in team.position_players}
    for index in range(games):
        team.fill_starting_position_players(SimpleNamespace(date=date(YEAR, 4, 1), index=index))
        assert len({p.position_slot for p in team.starting_lineup}) == 9
        for player in team.starting_lineup:
            starts[player.id] += 1
        team.update_consecutive_starts()
    return starts


def usage(percent: int, **rules) -> GameRules:
    return GameRules.season(bench_usage=percent, **rules)


print("HOW OFTEN")
by_level = [GAMES - season(club(), usage(percent))['SS'] for percent in (0, 25, 50, 75, 100, 150, 200, 300, 400)]
check("each level sits a regular more than the last, from never", by_level[0] == 0 and by_level == sorted(set(by_level)), by_level)
stars = [season(club(bench={'B': spot}, **{spot: {'points': points}}))[spot] for spot, points in (('SS', 500), ('SS', 150), ('C', 150))]
check("at standard, stars sit least and cheap catchers most", stars[0] > 155 and 138 <= stars[1] <= 146 and 115 <= stars[2] <= 125, stars)
check("real games don't matter unless they're asked for", season(club(SS={'games': 40})) == season(club(SS={'games': 160})))

print("\nREAL GAMES")
real = lambda percent=100, **changes: season(club(SS=changes), usage(percent, real_playing_time=True))['SS']
for games in (160, 120, 81, 40):
    check(f"{games} real games is about {games} here", abs(real(games=games) - games) <= 3, real(games=games))
check("a full short season is a full season", real(games=60, year='2020') == GAMES, real(games=60, year='2020'))
check("a card of several seasons goes by all of them", abs(real(games=243, year='2022-2023') - 122) <= 3, real(games=243, year='2022-2023'))
gibson = {'games': 69, 'year': '1943', 'stats': {'team_ID': 'HG'}}
check("a Negro Leagues card goes by its own team's season", real(**gibson) > 150, real(**gibson))
check("an MLB card from that year doesn't", abs(real(**{**gibson, 'stats': {'team_ID': 'NYY'}}) - 73) <= 3)
both_teams = {'games': 68 + 48, 'year': '1933+1942', 'stats': {'team_ID': 'HG', 'team_games_played_dict': {'PC': 68, 'HG': 48}}}
check("nor does a card of several seasons mix up its teams", real(**both_teams) > 145, real(**both_teams))
check("bench starts scales from there", abs(real(50, games=120) - 141) <= 3 and real(0, games=40) == GAMES, (real(50, games=120), real(0, games=40)))
check("a card without games goes by points", real(games=0) == season(club())['SS'])

print("\nWHO FILLS IN")
often = usage(400)
check("nobody sits without cover", season(club(bench={'B-C': 'C'}), often)['SS'] == GAMES)
starts = season(club(bench={'B1': 'SS', 'B2': 'SS'}), often)
check("the bench shares the starts", starts['B1'] > 0 and abs(starts['B1'] - starts['B2']) <= 3, starts)
versatile = club(bench={'B-3B': '3B'}, SS={'games': 81}, **{'3B': {'games': 162}})
next(p for p in versatile.position_players if p.id == '3B').card.positions_and_defense[Position.SS] = 1
starts = season(versatile, usage(100, real_playing_time=True))
check("someone in the lineup can slide over to let the bench in", abs(starts['SS'] - 81) <= 3 and starts['3B'] == GAMES and starts['B-3B'] >= 70, starts)

print("\nIN GAMES")
october = club(SS={'games': 40})
october.is_postseason = True
check("nobody sits in the postseason", season(october, usage(400, real_playing_time=True), games=20)['SS'] == 20)
straight, paused = club(), club()
season(straight, often, 30)
season(paused, often, 15)
rebuilt = club()
rebuilt.playing_time = PlayingTime(dict(paused.playing_time.owed))
season(rebuilt, often, 15)
check("a season simmed in chunks comes out the same", rebuilt.playing_time.owed == straight.playing_time.owed)
home, away = club(), club()
rested = []
for index in range(6):
    game = Game(index=index, date=date(YEAR, 4, 1) + timedelta(days=index * 5), home_team_name='HOM', away_team_name='AWY', home_team_game_number=index + 1, away_team_game_number=index + 1)
    rules = usage(400, real_playing_time=True)
    next(p for p in home.position_players if p.id == 'SS').card.stats['G'] = 40
    game.setup(home_team=home, away_team=away, rules=rules)
    rested.append('SS' not in {p.id for p in home.starting_lineup})
    game.simulate(rng=Random(index), rules=rules)
check("full games give days off too, never on the first day", not rested[0] and sum(rested) >= 4, rested)

print("\nTHE RULES")
check("a league's commissioner can choose both", {'bench_usage', 'real_playing_time'} <= set(GameRules.choosable_keys(GameKind.SEASON)))
check("a single game can't", not {'bench_usage', 'real_playing_time'} & set(GameRules.choosable_keys(GameKind.TABLETOP)))

if failures:
    print(f"\n{len(failures)} CHECK(S) FAILED")
    sys.exit(1)
print("\nAll checks passed.")
