"""Offline checks that each simulation setting does what its editor says, for the games it's offered in.

No database, no network: cards and teams come from `test_faceoff.py`'s offline helpers and the
database is stubbed, so this runs as `python tests/test_sim_settings.py` anywhere.

Under test:
  1. RULES BY KIND - a rule and its options are only offered where they change a game.
  2. SB ICON - the sim's manager uses it, and a live game's autopilot side still doesn't.
  3. ENGINE SETTINGS - injury severity 0, and a season length in games per club.
  4. GAME SIMS - an MLB game sim and a Faceoff take the rules of the kind of game they are.
  5. LOBBIES - a member's manager style is kept, private to them, and reaches the sim.
  6. BULLPEN REST, ROTATION - who sits out under each limit, and who starts after a day off.
  7. EXTRA-INNINGS RUNNER - where and when he's placed, and that nobody is charged for him.
  8. ON THE BASES, SUBSTITUTIONS - each setting changes what the sim does, legally, and only when it's on.
  9. BUILT TEAMS' INJURIES, SERIES LENGTHS - a takeover covers its own injuries, and rounds take their length.
 10. MANAGER STYLES - each tendency moves its call the right way, and does nothing at its default.
"""

import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path
from random import Random
from types import SimpleNamespace

sys.path.append(str(Path(os.path.dirname(__file__)).parent))

from flask import Flask, g

import mlb_showdown_bot.api.sim as sim_api
import test_faceoff as tf
from mlb_showdown_bot.core.card.team_builder.team import Team
from mlb_showdown_bot.core.shared.hand import Hand
from mlb_showdown_bot.core.shared.icon import Icon
from mlb_showdown_bot.core.shared.player_position import PositionSlot, PositionSlotParent
from mlb_showdown_bot.core.simulation.controller import AUTO_CONTROLLER, GameController
from mlb_showdown_bot.core.simulation.defense import DefenseRules
from mlb_showdown_bot.core.simulation.game import Game
from mlb_showdown_bot.core.simulation.inning import Inning
from mlb_showdown_bot.core.simulation.models import ManagerPreference, PostseasonFormat, PostseasonRound, SeasonSimulationConfig
from mlb_showdown_bot.core.simulation.plate_appearance import PlateAppearance
from mlb_showdown_bot.core.simulation.postseason import PostseasonSeries
from mlb_showdown_bot.core.simulation.result import Result
from mlb_showdown_bot.core.simulation.roster import BuiltRoster
from mlb_showdown_bot.core.simulation.rules import GameKind, GameRules, RulePart
from mlb_showdown_bot.core.simulation.schedule import Schedule
from mlb_showdown_bot.core.simulation.stats import real_card_id
from mlb_showdown_bot.core.simulation.team import SimTeam

check = tf.check


def call(route, body: dict | None = None, user: str | None = None, **kwargs) -> tuple[int, dict]:
    with Flask(__name__).test_request_context("/x", method="POST", json=body or {}):
        g.user_id = user
        sim_api.optional_user_id = lambda: user
        response = getattr(route, "__wrapped__", route)(**kwargs)
    response, status = response if isinstance(response, tuple) else (response, 200)
    return status, response.get_json()


def test_rules_by_kind() -> None:
    print("\nRULES BY KIND")
    rules = {rule.key: rule for rule in GameRules.catalog()}
    fatigue = rules["fatigue"]
    offered = lambda kind: [option.value for option in fatigue.options if kind in option.game_kinds]
    check("only a live game has clubs a person plays", set(offered(GameKind.TABLETOP)) == {"managed", "always", "off"})
    check("the rest choose on or off", all(set(offered(kind)) == {"always", "off"} for kind in (GameKind.SEASON, GameKind.SIMULATED)))
    check("fatigue's default is offered for every kind", all(default in offered(kind) for kind, default in fatigue.defaults.items()), str(fatigue.defaults))
    sim_only = {"rotation", "reliever_innings_limit", "reliever_innings_days", "reliever_days_in_a_row", "reliever_over_ip_rest", "tired_relievers", "reliever_fresh_arms"}
    check("bullpen rest and the rotation are a season's", all(rules[key].game_kinds == [GameKind.SEASON] for key in sim_only))
    check("how the sim manages isn't a live game's to set", all(
        GameKind.TABLETOP not in rules[key].game_kinds for key in ("steal_rate", "runners_sent", "bunts_and_walks", "sim_substitutions")
    ))
    check("only a season has a year to go by for the extra runner", [o.game_kinds for o in rules["extra_inning_runner"].options if o.value == "era"] == [[GameKind.SEASON]])
    sections = list(dict.fromkeys(rule.section.key for rule in rules.values()))
    parts = [section.part for section in sections]
    check("each part's sections are together", parts == sorted(parts, key=list(RulePart).index) and set(parts) == set(RulePart), str(parts))
    check("a game on its own has nothing between games", all(
        rule.section.part.key != RulePart.BETWEEN_GAMES for rule in rules.values() if set(rule.game_kinds) != {GameKind.SEASON}
    ))
    check("how the sim manages is sim only", all(
        rules[key].section.part.key == RulePart.SIM_ONLY for key in ("starter_hook", "steal_rate", "runners_sent", "bunts_and_walks", "sim_substitutions")
    ))
    for kind in GameKind:
        defaults = {key: rule.defaults[kind] for key, rule in rules.items() if kind in rule.game_kinds}
        check(f"{kind.value}: the defaults are what it plays", GameRules.from_request(defaults, kind) == GameRules.preset(kind))
    check("a rule for other games is ignored", GameRules.from_request({"sim_substitutions": True}, GameKind.TABLETOP) == GameRules.tabletop())
    try:
        GameRules.from_request({"reliever_innings_limit": 9}, GameKind.SEASON)
        check("a limit past the choices is refused", False)
    except ValueError:
        check("a limit past the choices is refused", True)


def steal_icon_uses(seed: int) -> list[tuple[str, int, int]]:
    """The SB icons used in a game whose away hitters all have one: who, from which base, with how many outs."""
    clubs = []
    for row, key in ((tf.CHALLENGER, "AWAY"), (tf.OPPONENT, "HOME")):
        cards = tf.stub_cards(row["roster"])
        if key == "AWAY":
            for card in cards.values():
                if not card.is_pitcher:
                    card.icons = [Icon.SB]
        clubs.append(SimTeam.from_builder_team(team=Team.from_db_row(row), cards=cards, year=tf.YEAR, name_override=key))
    game = Game(index=0, date=date(tf.YEAR, 6, 15), home_team_name="HOME", away_team_name="AWAY", home_team_game_number=1, away_team_game_number=1)
    game.setup(home_team=clubs[1], away_team=clubs[0])
    uses, with_icon = [], PlateAppearance._steal_with_icon

    def recorded(pa, runner):
        before = (runner.id, runner.base, pa.outs_start)
        used = with_icon(pa, runner)
        if used:
            uses.append(before)
        return used

    PlateAppearance._steal_with_icon = recorded
    try:
        game.simulate(rng=Random(seed), rules=GameRules.simulated(icons=True), collect_log=True)
    finally:
        PlateAppearance._steal_with_icon = with_icon
    return uses


def test_sb_icon() -> None:
    print("\nSB ICON")
    games = [steal_icon_uses(seed) for seed in range(12)]
    uses = [use for game in games for use in game]
    check("the sim's manager uses it", len(uses) > 0, str(len(uses)))
    check("once a game each", all(len({use[0] for use in game}) == len(game) for game in games))
    check("never for home, or for 3rd with 2 outs", all(base == 1 or (base == 2 and outs < 2) for _, base, outs in uses))
    check("a live game's autopilot side still doesn't", AUTO_CONTROLLER.called_steal_icon(None) and not GameController().called_steal_icon(None))


def test_engine_settings() -> None:
    print("\nENGINE SETTINGS")
    parse = lambda **settings: sim_api._parse_engine_settings({"year": 2024, "set": "2001", **settings})
    severity = lambda **settings: parse(**settings)["injury_severity_multiplier"]
    check("severity 0 stays 0", severity(injury_severity_multiplier=0) == 0)
    check("none sent is the usual", severity() == 1.0 and severity(injury_severity_multiplier=None) == 1.0)
    check("a short season is at least 20 games a club", parse(games_per_club=2)["games_per_club"] == 20)
    for key in ("injury_severity_multiplier", "games_per_club"):
        try:
            parse(**{key: "lots"})
            check(f"a bad {key} is refused", False)
        except ValueError as exc:
            check(f"a bad {key} is refused", key in str(exc))

    clubs = [f"T{index:02d}" for index in range(30)]
    scheduled = []
    for day in range(60):
        order = clubs[:1] + [clubs[1 + (index + day) % 29] for index in range(29)]
        for home, away in zip(order[:15], reversed(order[15:])):
            scheduled.append({"date": date(2024, 4, 1) + timedelta(days=day), "home_team": home, "away_team": away, "home_game_number": day + 1,
                              "away_game_number": day + 1, "home_league": "AL", "away_league": "NL"})
    schedule = Schedule.__new__(Schedule)
    schedule._finalize_games_list(scheduled_games=scheduled, game_limit=None, pct_limit=None, original_games_per_team=60, games_per_club=20)
    played = {club: sum(club in (game.home_team_name, game.away_team_name) for game in schedule.games) for club in clubs}
    check("every club plays that many", set(played.values()) == {20}, str(played))


    parsed = parse(injure_built_teams=True, postseason_series_lengths={"WS": 3, "WC": 1}, rules={"reliever_days_in_a_row": 1, "rotation": "rest"})
    stored = json.loads(json.dumps(sim_api._settings_to_stored_config(parsed)))
    config = SeasonSimulationConfig(year=2024, set="2001", **sim_api._config_kwargs_from_stored(stored))
    check("a lobby keeps the new settings", config.injure_built_teams and config.rules == parsed["rules"]
          and config.postseason_series_lengths == {PostseasonRound.WORLD_SERIES: 3, PostseasonRound.WILDCARD: 1}, str(stored))
    for bad in ({"WS": 4}, {"ALCS": 3}, {"WS": True}, [3]):
        try:
            parse(postseason_series_lengths=bad)
            check(f"series lengths {bad} are refused", False)
        except ValueError as exc:
            check(f"series lengths {bad} are refused", "postseason_series_lengths" in str(exc))


DAY = date(tf.YEAR, 6, 15)
BENCH = ("C", "SS", "CF", "1B")


def club(row: dict, key: str, edit=None) -> SimTeam:
    """A built team with a bench. `edit` changes its cards, by the id they have without the team's prefix."""
    prefix = row["roster"][0]["card_id"][0]
    bench = [{"card_id": f"{prefix}B{position}", "card_source": "BOT", "roster_position": "BE"} for position in BENCH]
    cards = tf.stub_cards(row["roster"])
    cards.update({slot["card_id"]: tf.stub_card(slot["card_id"], position) for slot, position in zip(bench, BENCH)})
    if edit is not None:
        for card_id, card in cards.items():
            edit(card_id[len(prefix):], card)
    return SimTeam.from_builder_team(team=Team.from_db_row({**row, "roster": row["roster"] + bench}), cards=cards, year=tf.YEAR, name_override=key)


def played(rules: GameRules, seed: int, edit=None, **setup) -> Game:
    game = Game(index=0, date=DAY, home_team_name="HOME", away_team_name="AWAY", home_team_game_number=1, away_team_game_number=1)
    game.setup(home_team=club(tf.OPPONENT, "HOME", edit), away_team=club(tf.CHALLENGER, "AWAY", edit), rules=rules, **setup)
    game.simulate(rng=Random(seed), rules=rules, collect_log=True)
    return game


def test_bullpen_rest() -> None:
    print("\nBULLPEN REST")
    pen = club(tf.CHALLENGER, "AWAY").bullpen
    short, long, daily, fresh = (pitcher.id for pitcher in pen.players[:4])
    log = {1: {short: 1, daily: 1 / 3}, 2: {daily: 1 / 3}, 3: {long: 3, daily: 1 / 3}}
    pen.pitching_log.daily_appearances = {DAY - timedelta(days=ago): outings for ago, outings in log.items()}
    out = lambda **rules: {short, long, daily, fresh} - pen.rested_ids(DAY, GameRules.season(**rules))
    check("2 IP over 2 days by default", out() == set(), str(out()))
    check("a longer look back sits the long man", out(reliever_innings_days=3) == {long})
    check("a lower limit sits the rest", out(reliever_innings_limit=1) == {short} and out(reliever_innings_limit=1, reliever_innings_days=3) == {short, long, daily})
    check("no limit sits nobody", out(reliever_innings_limit=0, reliever_innings_days=3) == set())
    check("days in a row count however short", [out(reliever_days_in_a_row=days) for days in (1, 2, 3)] == [{short, daily}, {daily}, {daily}])
    outings = {1: {short: 1, daily: 4 / 3}, 2: {long: 2}}
    pen.pitching_log.daily_appearances = {DAY - timedelta(days=ago): day for ago, day in outings.items()}
    for pitcher in pen.players:
        pitcher.card.ip = 1
    past = lambda days: out(reliever_innings_limit=0, reliever_over_ip_rest=days)
    check("going past his IP sits him the days chosen, and reaching it doesn't", [past(days) for days in (0, 1, 2)] == [set(), {daily}, {daily, long}])


def test_tired_relievers() -> None:
    print("\nTIRED RELIEVERS")
    from mlb_showdown_bot.core.simulation.inning import Inning
    from mlb_showdown_bot.core.simulation.player import SimPitcher

    def reliever(runs: int = 0, walks: int = 0, entered: float = 7, **state) -> SimPitcher:
        pitcher = club(tf.CHALLENGER, "AWAY").bullpen.players[0]
        pitcher.card.ip = 1
        pitcher.start_inning, pitcher.runs_allowed, pitcher.walks_allowed = entered, runs, walks
        pitcher.is_short_of_rest = state.get("is_short_of_rest", False)
        return pitcher

    def lost(pitcher: SimPitcher, innings=(7, 8, 9, 10), **rules) -> list[int]:
        return [pitcher.fatigue_penalty(Inning(inning=n, is_top=True), GameRules.league(**rules)) for n in innings]

    check("by default he loses 1 an inning past his IP", lost(reliever()) == [0, 1, 2, 3])
    ladder = {"rising": [0, 1, 3, 5], "two": [0, 2, 4, 6], "three": [0, 3, 6, 9]}
    check("or what the rules charge", all(lost(reliever(), tired_control_loss=key) == steps for key, steps in ladder.items()))
    check("a starter pays the same", lost(reliever(entered=1), innings=(1, 2, 3), tired_control_loss="three") == [0, 3, 6])
    check("and tires from runs and walks too", lost(reliever(entered=1, runs=1, walks=2), innings=(1,), runs_per_ip=1, walks_per_ip=2) == [2])
    two_runs = lambda per: lost(reliever(runs=2), innings=(7,), runs_per_ip=per)
    check("runs tire him by the rules", [two_runs(per) for per in (0, 1, 2, 3)] == [[0], [2], [1], [0]])
    check("walks only when chosen", lost(reliever(walks=3), innings=(7,)) == [0] and lost(reliever(walks=3), innings=(7,), walks_per_ip=3) == [1])
    check("and add to his runs", lost(reliever(runs=2, walks=2), innings=(7,), runs_per_ip=2, walks_per_ip=2) == [2])
    check("short of rest he's tired from the start", lost(reliever(is_short_of_rest=True), innings=(7, 8)) == [1, 2])

    # THE SIM'S MANAGER PULLS HIM SOONER FOR THEM, BUT NOT JUST FOR BEING SHORT OF REST.
    opening = Inning(inning=7, is_top=True, outs=1)
    tired = lambda pitcher, **rules: pitcher.is_tired(opening, rules=GameRules.league(**rules))
    check("the sim pulls him sooner for walks", not tired(reliever(walks=2)) and tired(reliever(walks=2), walks_per_ip=2))
    check("one short of rest gets his inning", not tired(reliever(is_short_of_rest=True)))

    # WHO CAN PITCH, AND WHO'S PICKED
    def ready(rule: str, tired_count: int) -> tuple[SimTeam, set[str]]:
        team = club(tf.CHALLENGER, "AWAY")
        worn = {p.id for p in team.bullpen.players[:tired_count]}
        team.bullpen.pitching_log.daily_appearances = {DAY - timedelta(days=1): {pid: 3 for pid in worn}}
        game = Game(index=0, date=DAY, home_team_name="HOME", away_team_name="AWAY", home_team_game_number=1, away_team_game_number=1)
        game.setup(home_team=club(tf.OPPONENT, "HOME"), away_team=team, rules=GameRules.league(tired_relievers=rule))
        return team, worn
    team, worn = ready("sit", 2)
    check("a tired reliever sits by default", not worn & team.available_reliever_ids)
    team, worn = ready("pitch", 2)
    options = team.bullpen.pitchers_available(DAY, available_ids=team.available_reliever_ids)
    check("or can pitch, after everyone who's rested", worn <= team.available_reliever_ids and not worn & {p.id for p in options})
    team, worn = ready("pitch", len(club(tf.CHALLENGER, "AWAY").bullpen.players))
    check("and does when nobody is", len(team.bullpen.pitchers_available(DAY, available_ids=team.available_reliever_ids)) == len(worn))

    # A WHOLE GAME COUNTS THE WALKS IT'S GIVEN UP
    game = played(GameRules.league(walks_per_ip=2), seed=3)
    walks = {p.id: p.walks_allowed for team in (game.home_team, game.away_team) for p in team._pitchers_used}
    logged = {pid: sum(e.pitcher_id == pid and e.swing_result == "bb" and e.event != "Intent Walk" for e in game.logs) for pid in walks}
    check("a game keeps count of walks", walks == logged and sum(walks.values()) > 0, f"{walks} {logged}")


def test_rotation() -> None:
    print("\nROTATION")

    def starters(rotation: str, days: list[int]) -> list[str]:
        team = club(tf.CHALLENGER, "AWAY")
        team.rules = GameRules.season(rotation=rotation)
        order = []
        for day in days:
            team.reset_pitchers_used()
            order.append(real_card_id(team.assign_starting_pitcher(game_date=DAY + timedelta(days=day)).id))
            team.rotation.move_to_next_pitcher_index()
        return order

    daily, day_off = list(range(10)), [0, 1, 2, 3, 5, 6]
    check("with no days off, both go in order", starters("turn", daily) == starters("rest", daily))
    check("in strict turn, a day off changes nothing", starters("turn", day_off)[4] == "aSP5")
    check("by rest, it skips the back of the rotation", starters("rest", day_off)[4:] == ["aSP1", "aSP2"], str(starters("rest", day_off)))


def test_extra_inning_runner() -> None:
    print("\nEXTRA-INNINGS RUNNER")
    era = lambda year: GameRules.season(extra_inning_runner="era").has_extra_inning_runner(year)
    check("by era, from 2020", not era(2019) and era(2020))

    def extras(rules: GameRules, **setup) -> list[Game]:
        games = (played(rules, seed, **setup) for seed in range(60))
        return [game for game in games if game.logs[-1].inning > 9]

    placed = lambda games: [entry for game in games for entry in game.logs if entry.placed_runner]
    on = GameRules.simulated(extra_inning_runner="on")
    games = extras(on)
    halves = {(index, entry.inning, entry.is_top) for index, game in enumerate(games) for entry in game.logs if entry.inning > 9}
    check("one each half-inning from the 10th, on 2nd", len(games) > 0 and len(placed(games)) == len(halves)
          and all(entry.inning > 9 and entry.placed_runner.base == 2 for entry in placed(games)), f"{len(placed(games))} of {len(halves)}")
    previous_batter = {}
    right_man = []
    for game in games:
        previous_batter.clear()
        for entry in game.logs:
            if entry.placed_runner:
                right_man.append(entry.placed_runner.id == previous_batter[entry.is_top])
            previous_batter[entry.is_top] = entry.hitter_id
    check("he's the last batter of the inning before", all(right_man))
    charged = [runner.pitcher_id == "" for game in games for entry in game.logs if entry.placed_runner for runner in entry.scored if runner.id == entry.placed_runner.id]
    check("nobody is charged with him", len(charged) > 0 and all(charged), str(charged))
    check("off, there's nobody", not placed(extras(GameRules.simulated())))
    check("never in a postseason game", not placed(extras(on, postseason=True)))
    check("a Faceoff, set up like one, has him", len(placed(extras(on, postseason=True, is_exhibition=True))) > 0)


def test_bases() -> None:
    print("\nON THE BASES")

    def quick(_, card) -> None:
        if not card.is_pitcher:
            card.speed.speed = 20

    def totals(**rules) -> tuple[int, int]:
        logs = [entry for seed in range(25) for entry in played(GameRules.season(**rules), seed, quick).logs]
        return sum(len(entry.steal_rolls) for entry in logs), max(len({roll.runner_id for roll in entry.advance_rolls}) for entry in logs)

    steals, _ = totals()
    cards_only, _ = totals(steal_rate="cards")
    check("with cards only, no runner goes by himself", steals > 0 and cards_only == 0, f"{steals}, {cards_only}")

    sent = []
    original = PlateAppearance._send_any_number

    def spied(pa, options, threshold):
        original(pa, options, threshold)
        sent.append((len(pa.advance_attempts), len(options)))

    PlateAppearance._send_any_number = spied
    try:
        totals()
        check("one runner goes by default", not sent)
        totals(runners_sent="all")
        check("any number can go", max(count for count, _ in sent) > 1, str(sorted(set(sent))))
    finally:
        PlateAppearance._send_any_number = original


def test_handedness() -> None:
    print("\nHANDEDNESS")
    hitter = club(tf.CHALLENGER, "AWAY").position_players[0]
    pitcher = club(tf.OPPONENT, "HOME").rotation.players[0]
    pitcher.card.hand = Hand.RIGHT

    def average_rolls(hand: Hand, level: int) -> tuple[float, float]:
        """How often the hitter wins the pitch, and the average swing roll off the pitcher's chart."""
        hitter.card.hand = hand
        rules, rng, won, swings = GameRules.season(platoon_roll_adjustment=level), Random(4), 0, []
        for _ in range(20000):
            play = PlateAppearance(hitter=hitter, pitcher=pitcher, inning=Inning(inning=1, is_top=True), rng=rng, rules=rules)
            play.execute_pitch()
            play.execute_swing()
            if play.pitch.result == Result.HITTER_ADVANTAGE:
                won += 1
            else:
                swings.append(play.swing.roll)
        return won / 20000, sum(swings) / len(swings)

    check("off, hands change nothing", average_rolls(Hand.LEFT, 0) == average_rolls(Hand.RIGHT, 0))
    (left_won, left_swing), (right_won, right_swing) = average_rolls(Hand.LEFT, 3), average_rolls(Hand.RIGHT, 3)
    check("the opposite hand wins more pitches", left_won > right_won, f"{left_won}, {right_won}")
    check("and swings better on the pitcher's chart too, where low rolls are outs", left_swing > right_swing + 0.4, f"{left_swing}, {right_swing}")
    check("a switch hitter always has the edge", average_rolls(Hand.SWITCH, 3) == (left_won, left_swing))


def test_substitutions() -> None:
    print("\nSUBSTITUTIONS AND SMALL BALL")

    def uneven(card_id, card) -> None:
        # WEAK, SLOW REGULARS WITH POOR GLOVES, AND A BENCH THAT'S BETTER AT EACH
        if card.is_pitcher:
            return
        on_bench = card_id.startswith("B")
        card.speed.speed = 20 if on_bench else 8
        card.chart.command += 2 if on_bench else 0

    def subs(rules: GameRules) -> tuple[int, list[bool], int]:
        entered, legal, early = 0, [], 0
        for seed in range(25):
            game = played(rules, seed, uneven)
            for team in (game.home_team, game.away_team):
                entered += sum(len(history) - 1 for history in team.batting_slot_history)
                legal.append(len({p.id for p in team.batting_order}) == 9 and all(
                    slot in DefenseRules.eligible_slots(p) for p in team.batting_order for slot in [p.position_slot]
                ))
            early += sum(real_card_id(entry.hitter_id)[1:].startswith("B") for entry in game.logs if entry.inning < 7)
        return entered, legal, early

    check("the sim leaves its bench alone by default", subs(GameRules.season())[0] == 0)
    entered, legal, early = subs(GameRules.season(sim_substitutions=True))
    check("turned on, it uses it", entered > 0, str(entered))
    check("every club ends with a legal nine", all(legal))
    check("nobody comes in before the 7th", early == 0)

    def calls(**rules) -> int:
        events = [entry.event for seed in range(60) for entry in played(GameRules.season(**rules), seed).logs]
        return sum("bunt" in event.lower() or "sac" in event.lower() and "fly" not in event.lower() or "intent" in event.lower() for event in events)

    check("no bunts or intentional walks by default", calls() == 0)
    check("turned on, there are some", calls(bunts_and_walks=True) > 0)


def test_built_injuries() -> None:
    print("\nBUILT TEAMS' INJURIES")
    team = club(tf.CHALLENGER, "AWAY")
    team.roster = BuiltRoster(team)
    lineup = lambda: {real_card_id(p.id): (p.preset_position_slot, p.preset_lineup_spot) for p in team.position_players if p.preset_position_slot is not None}
    hurt = lambda player_id, group, day=0: team.roster.place_on_il(
        team, next(p for p in [*team.position_players, *team.rotation.players, *team.bullpen.players] if real_card_id(p.id) == player_id), group, DAY + timedelta(days=day), 10)
    injured = lambda: {real_card_id(player_id): stint for player_id, stint in team.roster.injured.items()}
    heal = lambda player_id: team.roster.activate(team, injured()[player_id], DAY + timedelta(days=10))
    before = lineup()

    hurt("aSS", PositionSlotParent.INFIELD)
    after = lineup()
    check("the bench covers a hurt regular, in his spot in the order", len(after) == 9 and "aSS" not in after
          and {spots[1] for spots in after.values()} == {spots[1] for spots in before.values()} and after["aBSS"][1] == before["aSS"][1], str(after))
    hurt("aBSS", PositionSlotParent.INFIELD)
    check("an injury nobody can cover doesn't happen", "aBSS" not in injured() and len(lineup()) == 9)
    heal("aSS")
    check("he gets his spot back", lineup() == before)

    hurt("aSP1", PositionSlotParent.ROTATION)
    check("the next starter takes a hurt one's turn", real_card_id(team.rotation.current_pitcher.id) == "aSP2")
    hurt("aSP2", PositionSlotParent.ROTATION)
    check("one starter is out at a time", set(injured()) == {"aSP1"})
    heal("aSP1")
    check("and he comes back", real_card_id(team.rotation.current_pitcher.id) == "aSP1")

    for pitcher_id in [real_card_id(p.id) for p in team.bullpen.players]:
        hurt(pitcher_id, PositionSlotParent.BULLPEN)
    check("the bullpen keeps three arms", len(team.bullpen.players) == 3)


def test_series_lengths() -> None:
    print("\nSERIES LENGTHS")

    def series(**kwargs) -> PostseasonSeries:
        return PostseasonSeries(
            id="s", league="AL", round=PostseasonRound.DIVISIONAL, format=PostseasonFormat.WILDCARD_3, start_date=DAY,
            home_team=club(tf.OPPONENT, "HOME"), away_team=club(tf.CHALLENGER, "AWAY"), **kwargs,
        )

    check("a round plays its usual length", series().length == 5 == len(series().games))
    for length in (1, 3, 7):
        check(f"or the {length} chosen", series(length=length).length == length == len(series(length=length).games))


def styled(edit=None, rules: GameRules = GameRules.season(), **levels) -> tuple[SimTeam, SimTeam]:
    """A club run with `levels`, and the one it faces."""
    home, away = club(tf.OPPONENT, "HOME", edit), club(tf.CHALLENGER, "AWAY", edit)
    away.manager = ManagerPreference(**levels)
    away.playing_time.rest_factor = away.manager.rest_factor
    for team in (home, away):
        team.rules = rules
    return away, home


def test_manager_styles() -> None:
    print("\nMANAGER STYLES")
    levels = lambda key: [ManagerPreference(**{key: level}) for level in range(1, 6)]
    check("each one's default is neutral", ManagerPreference().is_neutral and not ManagerPreference(platoon_use=3).is_neutral)
    check("a style saved before a tendency existed is still neutral", ManagerPreference(steal_aggression=3).is_neutral)

    # RUNNING BY THE SCORE
    aware = levels("score_awareness")
    check("by default he runs the same whatever the score", {aware[0].steal_score_factor(m, i) for m in (-9, 0, 9) for i in (1, 9)} == {1.0}
          and aware[0].send_threshold(9, 9) == 0.5)
    check("the more he cares, the less he runs in a blowout", [m.steal_score_factor(8, 5) for m in aware] == [1.0, 0.75, 0.5, 0.25, 0.0]
          and aware[4].send_threshold(-8, 5) > aware[2].send_threshold(-8, 5) > 0.5)
    check("and the more in a close game late", aware[4].steal_score_factor(0, 8) > 1 and aware[4].send_threshold(0, 8) < 0.5)

    # ACE USAGE
    def starters(days: list[int], is_postseason: bool = False, **style) -> list[str]:
        team, _ = styled(**style)
        team.is_postseason = is_postseason
        order = []
        for day in days:
            team.reset_pitchers_used()
            assign = team.assign_postseason_starting_pitcher if is_postseason else team.assign_starting_pitcher
            order.append(real_card_id(assign(game_date=DAY + timedelta(days=day)).id)[-1])
            team.rotation.move_to_next_pitcher_index()
        return order

    day_off, daily = [0, 1, 2, 3, 5, 6], list(range(8))
    by_rest = GameRules.season(rotation="rest")
    check("the rules decide who starts by default", "".join(starters(day_off)) == "123451" and "".join(starters(day_off, rules=by_rest)) == "123412")
    check("or he keeps everyone in turn", "".join(starters(day_off, rules=by_rest, ace_usage=1)) == "123451")
    check("or skips the back end", "".join(starters(day_off, ace_usage=4)) == "123412")
    check("or goes with four", "".join(starters(daily, ace_usage=5)) == "12341234")
    check("October goes the same way", "".join(starters(daily, True)) == "12345123" and "".join(starters(daily, True, ace_usage=4)) == "12341234")

    team, _ = styled(ace_usage=5)
    for day in range(5):
        team.reset_pitchers_used()
        ace = team.assign_starting_pitcher(game_date=DAY + timedelta(days=day))
    check("short rest costs him innings", ace.short_rest_ip == 2 and ace.effective_ip() == ace.ip - 2)
    team, _ = styled(ace_usage=4)
    ace = team.rotation.players[0]
    team.bullpen.pitching_log.daily_appearances = {DAY - timedelta(days=1): {ace.id: 6}}
    check("changing to it mid-season, yesterday's starter still rests", team.probable_starter(DAY).id != ace.id)

    # A STARTER WHO'S DEALING
    chances = [manager.dominant_start_chance for manager in levels("starter_leash")]
    check("a longer leash keeps a dealing starter in more often", chances == sorted(chances) and chances[2] == 0.35)

    # RESTING REGULARS
    def days_off(level: int) -> int:
        team, home = styled(rest_regulars=level)
        sat = 0
        for day in range(60):
            game = Game(index=day, date=DAY + timedelta(days=day), home_team_name="HOME", away_team_name="AWAY", home_team_game_number=day, away_team_game_number=day)
            game.setup(home_team=home, away_team=team)
            sat += sum(real_card_id(p.id)[1:].startswith("B") for p in team.starting_lineup)
            team.update_consecutive_starts()
        return sat

    off = [days_off(level) for level in (1, 3, 5)]
    check("regulars sit as often as he likes", off[0] == 0 < off[1] < off[2], str(off))

    # PLATOONING: RIGHT-HANDED REGULARS, A LEFTY SHORTSTOP ON THE BENCH, AND A RIGHTY ON THE MOUND
    def hands(card_id, card) -> None:
        card.hand = Hand.LEFT if card_id == "BSS" else Hand.RIGHT

    def shortstop(edit=hands, rules: GameRules = GameRules.season(platoon_roll_adjustment=1), **style) -> str:
        team, home = styled(edit, rules, **style)
        game = Game(index=0, date=DAY, home_team_name="HOME", away_team_name="AWAY", home_team_game_number=1, away_team_game_number=1)
        game.setup(home_team=home, away_team=team)
        return real_card_id(team.position_map[PositionSlot.SS].id)

    check("by default hands don't pick the lineup", shortstop() == "aSS")
    check("a manager who platoons starts the better matchup", shortstop(platoon_use=3) == "aBSS")
    check("but not where hands don't change the dice", shortstop(rules=GameRules.season(), platoon_use=5) == "aSS")

    def lefty(card_id, card) -> None:
        hands(card_id, card)
        if card_id == "RP5":
            card.hand = Hand.LEFT
        elif not card.is_pitcher:
            card.hand = Hand.LEFT

    team, home = styled(lefty, GameRules.season(platoon_roll_adjustment=1), platoon_use=5)
    Game(index=0, date=DAY, home_team_name="HOME", away_team_name="AWAY", home_team_game_number=1, away_team_game_number=1).setup(home_team=home, away_team=team)
    fits = {real_card_id(p.id): team.platoon_fit(p) for p in team.bullpen.players}
    check("and likes a lefty reliever for lefties", fits["aRP5"] > 1 > fits["aRP1"], str(fits))

    # BENCH USE, SMALL BALL
    def bench(card_id, card) -> None:
        if not card.is_pitcher:
            card.projected = {**card.projected, "onbase_plus_slugging": 0.70 if card_id.startswith("B") else 0.64}

    def moves(rules: GameRules, **style) -> int:
        count = 0
        for seed in range(12):
            game = Game(index=0, date=DAY, home_team_name="HOME", away_team_name="AWAY", home_team_game_number=1, away_team_game_number=1)
            team, home = styled(bench, rules, **style)
            game.setup(home_team=home, away_team=team, rules=rules)
            game.simulate(rng=Random(seed), rules=rules, collect_log=True)
            count += sum(len(history) - 1 for history in team.batting_slot_history)
            count += sum(entry.is_top and "bunt" in f"{entry.event} {entry.description}".lower() for entry in game.logs)
        return count

    subs, small = GameRules.season(sim_substitutions=True), GameRules.season(bunts_and_walks=True)
    check("bench use sets how ready he is to go to it", moves(subs, bench_use=1) < moves(subs, bench_use=5))
    check("small ball sets how often he bunts", moves(small, small_ball=1) < moves(small, small_ball=5))
    check("neither does anything without its rule", moves(GameRules.season(), bench_use=5, small_ball=5) == 0)

    # VARIED MANAGERS
    drawn = [ManagerPreference.varied(Random(f"1-{index}")) for index in range(200)]
    check("varied managers differ, and the same seed draws the same one", len({str(m) for m in drawn}) > 190 and drawn[0] == ManagerPreference.varied(Random("1-0")))
    check("a lobby keeps the setting", sim_api._config_kwargs_from_stored(sim_api._settings_to_stored_config(
        sim_api._parse_engine_settings({"year": 2024, "set": "2001", "varied_managers": True})))["varied_managers"] is True)


class SimStubDB(tf.StubDB):
    """A lobby and its members, and the games it was asked to record."""

    members: list[dict] = []
    status = "open"

    def get_sim_lobby(self, lobby_id):
        return {"lobby_id": lobby_id, "host_user_id": "host", "status": SimStubDB.status, "year": 2024, "showdown_set": "2001", "config": {}, "job_id": None}

    def get_sim_lobby_members(self, lobby_id): return [dict(member) for member in SimStubDB.members]
    def get_team(self, team_id, user_id=None): return tf.CHALLENGER
    def get_active_sim_job(self, user_id): return None
    def set_sim_lobby_running(self, lobby_id, job_id): SimStubDB.status = "running"

    def claim_sim_lobby_club(self, lobby_id, user_id, club_abbr, team_id, manager_preference=None):
        SimStubDB.members = [m for m in SimStubDB.members if m["user_id"] != user_id]
        SimStubDB.members.append({"user_id": user_id, "club_abbr": club_abbr, "team_id": team_id, "manager_preference": manager_preference})
        return True


def test_game_sims() -> None:
    print("\nGAME SIMS")
    seen = []

    def from_request(raw, kind=None, base=None):
        seen.append(kind)
        raise ValueError("stop")

    original = sim_api.GameRules
    sim_api.GameRules = SimpleNamespace(from_request=from_request)
    try:
        body = {"team_id": tf.CHALLENGER_ID, "opponent_team_id": tf.OPPONENT_ID}
        call(sim_api.start_faceoff, body, user=tf.ME)
        call(sim_api.start_faceoff, {**body, "play_live": True}, user=tf.ME)
        call(sim_api.start_game_sim, {}, user=tf.ME, game_pk=1)
    finally:
        sim_api.GameRules = original
    check("a Faceoff, one played live, and a game sim", seen == [GameKind.SIMULATED, GameKind.TABLETOP, GameKind.SIMULATED], str(seen))
    status, body = call(sim_api.start_game_sim, {"rules": {"fatigue": "sometimes"}}, user=tf.ME, game_pk=1)
    check("a bad rule is refused before the game loads", status == 400, str(body))


def test_lobbies() -> None:
    print("\nLOBBIES")
    launched = []
    sim_api.TakeoverOptions = lambda year: SimpleNamespace(resolve=lambda club: club)
    sim_api.Notifier = lambda db: SimpleNamespace(lobby_joined=lambda *a: None, lobby_started=lambda *a: None)
    sim_api._launch_open_sim_job = lambda user_id, plan_factory, job_config_echo: (launched.append((plan_factory().config, job_config_echo)), ("job", None))[1]
    claim = lambda user, **body: call(sim_api.claim_sim_lobby, body, user=user, lobby_id="l")
    mine = lambda state, user: next(m["manager_preference"] for m in state["members"] if m["user_id"] == user)

    status, state = claim("host", club_abbr="NYY", team_id=tf.CHALLENGER_ID, manager={"steal_aggression": 5})
    check("a takeover keeps its manager style", status == 200 and mine(state, "host")["steal_aggression"] == 5, str(state))
    _, state = claim("guest", club_abbr="BOS", team_id=tf.CHALLENGER_ID, manager={"steal_aggression": 1})
    check("only its manager sees it", mine(state, "host") is None and mine(state, "guest")["steal_aggression"] == 1)
    _, state = claim("fan", club_abbr="CHC", manager={"steal_aggression": 1})
    check("following a club has nothing to manage", mine(state, "fan") is None)
    check("a bad level is refused", claim("fan", club_abbr="CHC", manager={"steal_aggression": 9})[0] == 400)

    status, _ = call(sim_api.start_sim_lobby, user="host", lobby_id="l")
    config, echo = launched[-1] if launched else (None, None)
    check("the sim starts with everyone's", status == 202 and {club: pref.steal_aggression for club, pref in config.manager_preferences.items()} == {"NYY": 5, "BOS": 1})
    check("the job other members read doesn't have them", "manager" not in str(echo))


if __name__ == "__main__":
    tf.release_features()
    sim_api.PostgresDB = SimStubDB
    test_rules_by_kind()
    test_sb_icon()
    test_engine_settings()
    test_game_sims()
    test_lobbies()
    test_bullpen_rest()
    test_tired_relievers()
    test_rotation()
    test_extra_inning_runner()
    test_bases()
    test_handedness()
    test_substitutions()
    test_built_injuries()
    test_series_lengths()
    test_manager_styles()
    if tf.failures:
        print(f"\n{len(tf.failures)} CHECK(S) FAILED:")
        for line in tf.failures:
            print(f"  - {line}")
        sys.exit(1)
    print("\nAll checks passed.")
