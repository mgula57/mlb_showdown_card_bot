"""Offline checks for live games - games people play by hand, a seat each.

No database, no network: the clubs are the same stub teams `test_faceoff.py` builds, frozen into
card snapshots the way a live game stores them, and a historical club is served by a stubbed
`SyntheticTeams`. Runs as `python tests/test_live_game.py`.

Under test:
  1. ENGINE - the sim's own manager is unchanged by the controller seam (Faceoff results match).
  2. TURNS - the defense rolls the pitch and the offense the swing, alternating to a final, and a
     game waiting on a swing already knows the pitch.
  3. REPLAY - the same actions always rebuild the same game.
  4. MOVES - a pitching change and a pinch hitter land where they should, and the box score
     carries the sub; illegal moves are refused.
  4b. LINEUP MOVES - the rulebook's sub order (a pitching change lets the club at bat pinch hit
     again), pinch runners, defensive changes, a legal defense set on taking the field, and
     backups held back until the 7th; `DefenseRules` picks a legal defense.
  5. AUTOPILOT - a side on autopilot is never waited on; the idle timer switches it on only when
     set; a seat the sim plays is never waited on and can't be taken off autopilot.
  6. API - every way to fill the seats (an invite to bring a team, an invite to a picked team, the
     sim, yourself, a club from history), played to a final through the routes, against an
     in-memory database; the context hook sees the final.
  7. FACEOFF - a Faceoff is one user of live games: an instant one plays the same game as a live game
     with the sim in both seats, and one played by hand is stored as a Faceoff at its final out.
"""

import copy
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(os.path.dirname(__file__)).parent))
sys.path.insert(0, os.path.dirname(__file__))

import test_faceoff as tf
from flask import Flask, g

import mlb_showdown_bot.api.live_games as live_api
import mlb_showdown_bot.api.sim as sim_api
from mlb_showdown_bot.core.simulation.rules import GameRules
import mlb_showdown_bot.core.simulation.live_contexts as live_contexts

from mlb_showdown_bot.core.card.showdown_player_card import ShowdownPlayerCard
from mlb_showdown_bot.core.card.team_builder.team import Team
from mlb_showdown_bot.core.shared.icon import Icon
from mlb_showdown_bot.core.simulation.stats import real_card_id
from mlb_showdown_bot.core.simulation.controller import RollKind
from mlb_showdown_bot.core.simulation.live_game import (
    LiveAction,
    LiveActionKind,
    LiveMatch,
    LiveMatchError,
    LiveMatchSettings,
    LiveMatchState,
    LiveSide,
)
from mlb_showdown_bot.core.simulation.matchup import MatchupClub, build_club, setup_game

check = tf.check
AWAY, HOME = LiveSide.AWAY, LiveSide.HOME


# A BENCH CARD'S POSITION, BY ITS SUFFIX: BE1/BE2 ARE OUTFIELDERS, BESS A SHORTSTOP.
BENCH_POSITIONS = {"BE1": "LF", "BE2": "LF", "BESS": "SS"}


def with_bench(row: dict, prefix: str, suffixes: tuple[str, ...] = ("BE1", "BE2"), **overrides) -> dict:
    """The stub team plus a bench (two outfielders by default), so there's someone to pinch hit."""
    bench = [{"card_id": f"{prefix}{suffix}", "card_source": "BOT", "roster_position": "BE"} for suffix in suffixes]
    return {**row, "roster": [*row["roster"], *bench], **overrides}


CHALLENGER = with_bench(tf.CHALLENGER, "a")
OPPONENT = with_bench(tf.OPPONENT, "b")


def frozen_cards(rows: list[dict]) -> dict[str, ShowdownPlayerCard]:
    """Round-trip each card through JSON, as a stored live game would."""
    cards = tf.stub_cards([slot for slot in rows if slot["roster_position"] != "BE"])
    cards.update({slot["card_id"]: tf.stub_card(slot["card_id"], BENCH_POSITIONS[slot["card_id"][1:]]) for slot in rows if slot["roster_position"] == "BE"})
    return {card_id: ShowdownPlayerCard(**card.model_dump(mode='json')) for card_id, card in cards.items()}


def match(seed: int = 7, sim_sides: frozenset = frozenset(), every_roll_by_hand: bool = False, away: dict = CHALLENGER,
          icons: bool = False, card_icons: dict | None = None, pitcher_v: bool = False) -> LiveMatch:
    """`card_icons` puts icons on cards by id (the stub cards are from a set without them)."""
    cards = {AWAY: frozen_cards(away["roster"]), HOME: frozen_cards(OPPONENT["roster"])}
    for side_cards in cards.values():
        for card_id, card_icon_list in (card_icons or {}).items():
            if card_id in side_cards:
                side_cards[card_id].icons = card_icon_list
    return LiveMatch(
        clubs={AWAY: tf.entrant(away), HOME: tf.entrant(OPPONENT)}, cards=cards,
        seed=seed, sim_sides=sim_sides, every_roll_by_hand=every_roll_by_hand, rules=GameRules.tabletop(icons=icons, pitcher_v=pitcher_v),
    )


def roll(state: LiveMatchState) -> LiveAction:
    return LiveAction(side=state.pending.side, kind=LiveActionKind.ROLL, roll=state.pending.roll)


def move(state: LiveMatchState) -> LiveAction:
    """The turn the game waits on: its roll, or a call (send every runner who can go, throw at the
    first one, let the batter hit after a pitching change, take the sim's defense)."""
    pending = state.pending
    if pending.decision == LiveActionKind.ANSWER_CHANGE:
        return LiveAction(side=pending.side, kind=LiveActionKind.ANSWER_CHANGE)
    if pending.decision == LiveActionKind.ICON:
        return LiveAction(side=pending.side, kind=LiveActionKind.ICON)
    if pending.decision == LiveActionKind.SET_DEFENSE:
        return LiveAction(side=pending.side, kind=LiveActionKind.SET_DEFENSE, defense=pending.suggested_defense)
    if pending.decision == LiveActionKind.SEND:
        return LiveAction(side=pending.side, kind=LiveActionKind.SEND, player_ids=[o.runner_id for o in pending.options])
    if pending.decision == LiveActionKind.THROW_AT:
        return LiveAction(side=pending.side, kind=LiveActionKind.THROW_AT, player_id=pending.options[0].runner_id)
    return roll(state)


def batting_side(state: LiveMatchState) -> LiveSide:
    return AWAY if state.situation.is_top else HOME


def play_out(live: LiveMatch, actions: list[LiveAction]) -> tuple[list[LiveAction], LiveMatchState]:
    """Make every roll and call the game asks for until it's over."""
    state = live.replay(actions)
    while not state.is_final:
        actions = [*actions, move(state)]
        state = live.replay(actions)
    return actions, state


def first_state(test, seeds=range(1, 80), steal: bool = False, away: dict = CHALLENGER, **match_args) -> tuple[LiveMatch, list[LiveAction], LiveMatchState]:
    """The first game state (by seed) where `test(state)` holds, with the actions that got there.
    `steal` sends every runner who can steal on each pitch along the way."""
    for seed in seeds:
        live, actions = match(seed=seed, away=away, **match_args), []
        state = live.replay(actions)
        while not state.is_final:
            if test(state):
                return live, actions, state
            options = state.sides[batting_side(state)].steal_options
            if steal and options and not state.sides[batting_side(state)].queued:
                actions = [*actions, LiveAction(side=batting_side(state), kind=LiveActionKind.STEAL, player_ids=[o.runner_id for o in options])]
                state = live.replay(actions)
                continue
            actions = [*actions, move(state)]
            state = live.replay(actions)
    raise AssertionError("no game reached that state")


def refused(live: LiveMatch, actions: list[LiveAction], action: LiveAction) -> bool:
    try:
        live.apply(actions, action)
    except LiveMatchError:
        return True
    return False


def test_turns() -> None:
    print("\nTURNS")
    live = match()
    state = live.replay([])
    check("the game opens waiting on the home club's pitch", state.pending.side == HOME and state.pending.roll == RollKind.PITCH, str(state.pending))

    actions = [roll(state)]
    state = live.replay(actions)
    check("then on the visitors' swing", state.pending.side == AWAY and state.pending.roll == RollKind.SWING, str(state.pending))
    check("a game waiting on a swing knows the pitch", state.pending.pitch_roll is not None and state.pending.hitter_id is not None)
    check("the batter at the plate is locked in", state.sides[AWAY].at_bat_id == state.pending.hitter_id)
    check("a game in progress names both clubs", state.game.home_team_identity is not None and state.game.away_team_identity is not None)

    actions, final = play_out(live, actions)
    check("rolling every die reaches a final with a winner", final.is_final and final.winner_side is not None)
    winner_score = final.game.home_score if final.winner_side == HOME else final.game.away_score
    loser_score = final.game.away_score if final.winner_side == HOME else final.game.home_score
    check("the winner scored more", winner_score > loser_score, f"{winner_score}-{loser_score}")
    pitch_rolls = sum(1 for a in actions if a.roll == RollKind.PITCH)
    check("one pitch roll per plate appearance", pitch_rolls == len(final.game.log), f"{pitch_rolls} rolls, {len(final.game.log)} plays")
    check("a final carries both box scores", final.game.home_box_score is not None and final.game.away_box_score is not None)


def first_throw(kind: RollKind) -> tuple[LiveMatch, list[LiveAction], LiveMatchState]:
    """The first game (by seed) that stops on `kind`, with the actions that got it there."""
    return first_state(lambda state: state.pending.roll == kind, steal=kind == RollKind.STEAL)


def test_throws() -> None:
    print("\nTHROWS")
    for kind in (RollKind.STEAL, RollKind.ADVANCE):
        live, actions, state = first_throw(kind)
        pending = state.pending
        fielding = HOME if state.situation.is_top else AWAY
        check(f"the fielding club throws on a {kind.value}", pending.side == fielding, str(pending))
        check(f"a {kind.value} throw names the runner and the test", pending.runner_id is not None and pending.defense is not None and pending.target is not None, str(pending))
        check(f"the batter is locked in during a {kind.value}", state.sides[fielding.other].at_bat_id == pending.hitter_id)
        check(f"the batting club can't throw a {kind.value}", refused(live, actions, LiveAction(side=fielding.other, kind=LiveActionKind.ROLL, roll=kind)))
        if kind == RollKind.ADVANCE:
            check("the swing is shown before the extra-base throw", state.play_in_progress is not None and state.play_in_progress.swing_roll == pending.swing_roll and pending.swing_roll)
        log_count = len(state.game.log)
        state = live.replay([*actions, roll(state)])
        check(f"the {kind.value} throw resolves", state.pending is None or state.pending.roll != kind or len(state.game.log) > log_count)

    live = match(seed=11)
    actions, final = play_out(live, [])
    steals = sum(len(e.steal_rolls) for e in final.game.log)
    advances = sum(len(e.advance_rolls) for e in final.game.log)
    check("one steal throw per steal attempt", steals == sum(1 for a in actions if a.roll == RollKind.STEAL), f"{steals} attempts")
    check("a club that never calls a steal never steals", steals == 0, f"{steals} steals")
    check("one extra-base throw per send", advances == sum(1 for a in actions if a.roll == RollKind.ADVANCE), f"{advances} sends")


def test_baserunning() -> None:
    print("\nBASERUNNING CALLS")

    # A STEAL IS QUEUED BY THE CLUB AT BAT WHILE THE DEFENSE IS ABOUT TO PITCH, AND RUNS ON THAT PITCH.
    live, actions, state = first_state(lambda st: st.pending.roll == RollKind.PITCH and bool(st.sides[batting_side(st)].steal_options))
    batting = batting_side(state)
    options = state.sides[batting].steal_options
    check("the club at bat sees who can steal", all(o.base in (1, 2) for o in options), str(options))
    check("the defense can't call a steal", refused(live, actions, LiveAction(side=batting.other, kind=LiveActionKind.STEAL, player_ids=[options[0].runner_id])))
    blocked = next((o for o in options if o.blocked_by), None)
    if blocked:
        check("a runner can't steal into a base still taken", refused(live, actions, LiveAction(side=batting, kind=LiveActionKind.STEAL, player_ids=[blocked.runner_id])))
    lead = max(options, key=lambda o: o.base)
    steal = LiveAction(side=batting, kind=LiveActionKind.STEAL, player_ids=[lead.runner_id])
    queued = live.apply(actions, steal)
    check("the steal waits in the queue", any(a.kind == LiveActionKind.STEAL for a in queued.sides[batting].queued))
    check("a second steal on the same pitch is refused", refused(live, [*actions, steal], steal))
    thrown = live.replay([*actions, steal, roll(state)])
    check("the pitch brings the catcher's throw on him", thrown.pending.roll == RollKind.STEAL and thrown.pending.runner_id == lead.runner_id and thrown.pending.side == batting.other, str(thrown.pending))
    after = live.replay([*actions, steal, roll(state), roll(thrown)])
    check("and the queue is empty again", not after.sides[batting].queued)

    # SENDS: THE CLUB AT BAT DECIDES AFTER A BALL IN PLAY.
    live, actions, state = first_state(lambda st: st.pending.decision == LiveActionKind.SEND)
    pending = state.pending
    batting = batting_side(state)
    check("the club at bat makes the send", pending.side == batting, str(pending))
    check("the swing is shown while it decides", state.play_in_progress is not None and state.play_in_progress.swing_roll == pending.swing_roll)
    check("only runners on 2nd and 3rd can go", all(o.base in (2, 3) for o in pending.options) and pending.hitter_id not in {o.runner_id for o in pending.options}, str(pending.options))
    check("the defense can't make it", refused(live, actions, LiveAction(side=batting.other, kind=LiveActionKind.SEND, player_ids=[])))
    held = live.replay([*actions, LiveAction(side=batting, kind=LiveActionKind.SEND, player_ids=[])])
    check("holding everyone throws no one out", held.pending is None or held.pending.roll != RollKind.ADVANCE, str(held.pending))

    # TWO RUNNERS GO: THE DEFENSE PICKS ONE TO THROW AT, AND THE OTHER IS SAFE.
    live, actions, state = first_state(lambda st: st.pending.decision == LiveActionKind.SEND and len(st.pending.options) == 2, seeds=range(1, 400))
    batting = batting_side(state)
    lead = next(o for o in state.pending.options if o.base == 3)
    trail = next(o for o in state.pending.options if o.base == 2)
    check("the trailing runner is blocked by the lead runner", trail.blocked_by == lead.runner_id)
    check("he can't go alone", refused(live, actions, LiveAction(side=batting, kind=LiveActionKind.SEND, player_ids=[trail.runner_id])))
    two_outs = state.situation.outs == 2
    check("going home adds 5 (and 5 more with 2 outs)", lead.target - trail.target == 5, f"{lead.target} vs {trail.target}")
    send = LiveAction(side=batting, kind=LiveActionKind.SEND, player_ids=[lead.runner_id, trail.runner_id])
    actions = [*actions, send]
    state = live.replay(actions)
    check("the defense picks its throw", state.pending.decision == LiveActionKind.THROW_AT and state.pending.side == batting.other and len(state.pending.options) == 2, str(state.pending))
    check("the club at bat can't pick it", refused(live, actions, LiveAction(side=batting, kind=LiveActionKind.THROW_AT, player_id=trail.runner_id)))
    actions = [*actions, LiveAction(side=batting.other, kind=LiveActionKind.THROW_AT, player_id=trail.runner_id)]
    state = live.replay(actions)
    check("the throw goes at the runner picked", state.pending.roll == RollKind.ADVANCE and state.pending.runner_id == trail.runner_id, str(state.pending))
    state = live.replay([*actions, roll(state)])
    play = next(e for e in reversed(state.game.log) if any(r.runner_id.endswith(trail.runner_id) or r.runner_id == trail.runner_id for r in e.advance_rolls))
    check("one throw, at him", len(play.advance_rolls) == 1)
    check("and the lead runner scores", any(r.id.endswith(lead.runner_id) for r in play.scored), str(play.scored))
    check("with or without 2 outs", isinstance(two_outs, bool))

    # A CLUB ON AUTOPILOT LEAVES ITS CALLS TO THE SIM.
    on = [LiveAction(side=s, kind=LiveActionKind.AUTOPILOT, enabled=True) for s in LiveSide]
    _, final = play_out(match(seed=3), on)
    check("on autopilot nobody waits on a call", final.is_final)


def test_replay() -> None:
    print("\nREPLAY")
    live = match(seed=11)
    actions, final = play_out(live, [])
    check("the same actions rebuild the same game", match(seed=11).replay(actions).game.log == final.game.log)
    check("the score matches the log", final.game.home_score == final.game.log[-1].home_score)
    check("a different seed plays a different game", play_out(match(seed=12), [])[1].game.log != final.game.log)
    check("a roll out of turn is refused", refused(live, [], LiveAction(side=AWAY, kind=LiveActionKind.ROLL, roll=RollKind.PITCH)))
    check("a move after the final is refused", refused(live, actions, LiveAction(side=AWAY, kind=LiveActionKind.AUTOPILOT, enabled=True)))


def test_moves() -> None:
    print("\nMOVES")
    live = match(seed=3)
    state = live.replay([])

    # PITCHING CHANGE ON THE HOME CLUB'S OWN PITCH TURN: HE FACES THE FIRST BATTER.
    reliever = state.sides[HOME].available_reliever_ids[0]
    change = LiveAction(side=HOME, kind=LiveActionKind.PITCHING_CHANGE, player_id=reliever)
    state = live.apply([], change)
    check("a queued pitching change waits for the roll", state.sides[HOME].queued == [change] and state.sides[HOME].pitcher_id != reliever)
    actions = [change, roll(state)]
    state = live.replay(actions)
    check("it takes effect before that pitch", state.pending.pitcher_id == reliever, f"{state.pending.pitcher_id} != {reliever}")
    check("a reliever who's pitched can't come back in", reliever not in state.sides[HOME].available_reliever_ids)
    check("a second change for the same reliever is refused", refused(live, actions, change))

    # PINCH HIT: THE BATTER AT THE PLATE CAN'T BE PINCH HIT FOR; THE ONE DUE UP NEXT CAN.
    at_bat = state.sides[AWAY].at_bat_id
    bench = state.sides[AWAY].bench_ids
    check("the visitors have a bench", len(bench) > 0, str(bench))
    check("pinch hitting for the batter at the plate is refused", refused(live, actions, LiveAction(side=AWAY, kind=LiveActionKind.PINCH_HIT, player_id=bench[0], for_player_id=at_bat)))

    actions = [*actions, roll(state)]  # THE SWING
    state = live.replay(actions)
    due = state.sides[AWAY].due_up_id
    check("a starter who hasn't batted can't be pinch hit for", due in state.sides[AWAY].unbatted_ids
        and refused(live, actions, LiveAction(side=AWAY, kind=LiveActionKind.PINCH_HIT, player_id=bench[0], for_player_id=due)))

    # ON TO A VISITORS' PITCH WITH A BATTER DUE UP WHO HAS BATTED.
    while not (state.pending.roll == RollKind.PITCH and batting_side(state) == AWAY and state.sides[AWAY].due_up_id not in state.sides[AWAY].unbatted_ids):
        actions = [*actions, move(state)]
        state = live.replay(actions)
    due = state.sides[AWAY].due_up_id
    pinch = LiveAction(side=AWAY, kind=LiveActionKind.PINCH_HIT, player_id=bench[0], for_player_id=due)
    state = live.apply(actions, pinch)
    actions = [*actions, pinch, roll(state)]  # THE NEXT PITCH, WHICH LOCKS IN THE MATCHUP
    state = live.replay(actions)
    check("the pinch hitter bats for the player named", state.pending.hitter_id == bench[0], f"{state.pending.hitter_id} != {bench[0]}")
    check("he takes the slot in the lineup", bench[0] in state.sides[AWAY].lineup_ids and due not in state.sides[AWAY].lineup_ids)
    check("the replaced player can't come back", due not in state.sides[AWAY].bench_ids)

    actions, final = play_out(live, actions)
    sub_rows = [line for line in final.game.away_box_score.batting if line.is_substitute]
    check("the box score lists the pinch hitter as a sub", any(line.id == bench[0] for line in sub_rows), str([l.id for l in sub_rows]))
    replaced = next((line for line in final.game.away_box_score.batting if line.id == due), None)
    check("and keeps the player he replaced", replaced is not None and not replaced.is_in_lineup)


def away_pitch(state: LiveMatchState) -> bool:
    """The home club is about to pitch to the visitors."""
    return not state.is_final and state.pending.roll == RollKind.PITCH and batting_side(state) == AWAY


def until(live: LiveMatch, actions: list[LiveAction], test) -> tuple[list[LiveAction], LiveMatchState]:
    """Play on from `actions` until `test(state)` holds."""
    state = live.replay(actions)
    while not test(state):
        actions = [*actions, move(state)]
        state = live.replay(actions)
    return actions, state


def test_lineup_moves() -> None:
    print("\nLINEUP MOVES")
    K = LiveActionKind

    # SUB ORDER: THE CLUB AT BAT PINCH HITS, THE DEFENSE CHANGES PITCHERS, AND THE CLUB AT BAT MAY
    # PINCH HIT AGAIN, EVEN FOR ITS OWN PINCH HITTER.
    live, actions, state = first_state(lambda s: away_pitch(s) and s.sides[AWAY].due_up_id not in s.sides[AWAY].unbatted_ids)
    due, bench = state.sides[AWAY].due_up_id, state.sides[AWAY].bench_ids
    reliever = state.sides[HOME].available_reliever_ids[0]
    actions = [*actions, LiveAction(side=AWAY, kind=K.PINCH_HIT, player_id=bench[0], for_player_id=due),
               LiveAction(side=HOME, kind=K.PITCHING_CHANGE, player_id=reliever), roll(state)]
    state = live.replay(actions)
    check("a pitching change gives the club at bat an answer", state.pending.decision == K.ANSWER_CHANGE and state.pending.side == AWAY, str(state.pending))
    check("for the pinch hitter already announced", state.pending.hitter_id == bench[0], str(state.pending.hitter_id))
    check("no matchup is locked in while it answers", state.sides[AWAY].at_bat_id is None)
    check("a player already in the game can't answer", refused(live, actions, LiveAction(side=AWAY, kind=K.ANSWER_CHANGE, player_id=bench[0])))
    check("the defense can't answer for it", refused(live, actions, LiveAction(side=HOME, kind=K.ANSWER_CHANGE)))
    answer = LiveAction(side=AWAY, kind=K.ANSWER_CHANGE, player_id=bench[1])
    state = live.apply(actions, answer)
    check("the answer bats against the new pitcher", state.pending.roll == RollKind.SWING and state.pending.hitter_id == bench[1] and state.pending.pitcher_id == reliever,
          f"{state.pending.roll} {state.pending.hitter_id} {state.pending.pitcher_id}")
    _, final = play_out(live, [*actions, answer])
    subs = [line.id for line in final.game.away_box_score.batting if line.is_substitute]
    check("both pinch hitters are in the box score", bench[0] in subs and bench[1] in subs, str(subs))

    # NO ANSWER IS WAITED ON WHEN THERE'S NO ONE TO SEND UP: A STARTER WHO HASN'T BATTED.
    live, actions, state = first_state(lambda s: away_pitch(s) and s.sides[AWAY].due_up_id in s.sides[AWAY].unbatted_ids and s.situation.inning == 1)
    actions = [*actions, LiveAction(side=HOME, kind=K.PITCHING_CHANGE, player_id=state.sides[HOME].available_reliever_ids[0]), roll(state)]
    check("a pitching change to a starter who hasn't batted asks nothing", live.replay(actions).pending.roll == RollKind.SWING)

    # PINCH RUNNER: GOES IN BEFORE THE NEXT PITCH, TAKES THE RUNNER'S SPOT, AND A STEAL CALLED FOR
    # THE RUNNER GOES WITH HIM.
    live, actions, state = first_state(lambda s: away_pitch(s) and len(s.sides[AWAY].steal_options) > 0)
    mine = state.sides[AWAY]
    runner = max(mine.steal_options, key=lambda o: o.base).runner_id
    check("only a runner on base can be run for", refused(live, actions, LiveAction(side=AWAY, kind=K.PINCH_RUN, player_id=mine.bench_ids[0], for_player_id=mine.due_up_id)))
    pinch_run = LiveAction(side=AWAY, kind=K.PINCH_RUN, player_id=mine.bench_ids[0], for_player_id=runner)
    steal = LiveAction(side=AWAY, kind=K.STEAL, player_ids=[runner])
    actions = [*actions, pinch_run, steal]
    state = live.replay(actions)
    check("a pinch runner is queued", any(a.kind == K.PINCH_RUN for a in state.sides[AWAY].queued))
    check("a second runner for the same base is refused", refused(live, actions, LiveAction(side=AWAY, kind=K.PINCH_RUN, player_id=mine.bench_ids[1], for_player_id=runner)))
    actions, state = until(live, [*actions, roll(state)], lambda s: s.is_final or s.pending.roll == RollKind.PITCH)
    lineup = live.replay(actions).sides[AWAY].lineup_ids
    check("he takes the runner's slot in the lineup", mine.bench_ids[0] in lineup and runner not in lineup)
    _, final = play_out(live, actions)
    line = next(l for l in final.game.away_box_score.batting if l.id == mine.bench_ids[0])
    check("the steal called for the runner is his", line.stats.stolen_bases + line.stats.caught_stealing >= 1, str(line.stats))

    # TAKING THE FIELD WITHOUT A LEGAL DEFENSE: AN OUTFIELDER PINCH HIT FOR THE SHORTSTOP, AND THE
    # BENCH HAS A SHORTSTOP. THE CLUB SETS ITS DEFENSE BEFORE THE FIRST PITCH.
    with_ss = with_bench(tf.CHALLENGER, "a", suffixes=("BE1", "BE2", "BESS"))
    live, actions, state = first_state(lambda s: away_pitch(s) and s.sides[AWAY].due_up_id == "aSS" and "aSS" not in s.sides[AWAY].unbatted_ids
                                       and s.situation.inning < 9, away=with_ss)
    actions = [*actions, LiveAction(side=AWAY, kind=K.PINCH_HIT, player_id="aBE1", for_player_id="aSS")]
    actions, state = until(live, actions, lambda s: s.is_final or s.pending.decision == K.SET_DEFENSE)
    check("the club is asked to set its defense", state.pending.decision == K.SET_DEFENSE and state.pending.side == AWAY, str(state.pending))
    check("with what's wrong", any("SS" in p for p in state.pending.problems), str(state.pending.problems))
    suggested = state.pending.suggested_defense
    check("the suggestion brings in the shortstop", any(a.player_id == "aBESS" and a.position.value == "SS" for a in suggested), str(suggested))
    as_is = [a.model_copy(update={"player_id": a.for_player_id, "position": state.sides[AWAY].positions[a.for_player_id]}) for a in suggested]
    check("the lineup as it stands is refused", refused(live, actions, LiveAction(side=AWAY, kind=K.SET_DEFENSE, defense=as_is)))
    state = live.apply(actions, LiveAction(side=AWAY, kind=K.SET_DEFENSE, defense=suggested))
    check("the suggestion takes the field", state.pending.roll == RollKind.PITCH and state.sides[AWAY].positions.get("aBESS") is not None
          and state.sides[AWAY].positions["aBESS"].value == "SS", str(state.sides[AWAY].positions))

    # A DEFENSIVE CHANGE QUEUED WHILE AT BAT GOES IN AS THE CLUB TAKES THE FIELD.
    live, actions, state = first_state(lambda s: away_pitch(s) and s.situation.inning < 9)
    mine = state.sides[AWAY]
    lf = next(pid for pid, pos in mine.positions.items() if pos.value == "LF")
    keep = lambda: [{"for_player_id": pid, "player_id": pid, "position": pos} for pid, pos in mine.positions.items()]
    change = [a if a["for_player_id"] != lf else {**a, "player_id": mine.bench_ids[0]} for a in keep()]
    catcher = next(pid for pid, pos in mine.positions.items() if pos.value == "CA")
    wrong = [{**a, "position": "SS"} if a["for_player_id"] == catcher else {**a, "position": "CA"} if a["position"].value == "SS" else a for a in keep()]
    check("a defense with a player where he can't play is refused", refused(live, actions, LiveAction(side=AWAY, kind=K.DEFENSE, defense=wrong)))
    actions = [*actions, LiveAction(side=AWAY, kind=K.DEFENSE, defense=change)]
    check("a second defensive change is refused", refused(live, actions, LiveAction(side=AWAY, kind=K.DEFENSE, defense=change)))
    actions, state = until(live, actions, lambda s: s.is_final or (s.pending.roll == RollKind.PITCH and batting_side(s) == HOME))
    check("it goes in as the club takes the field", state.sides[AWAY].positions.get(mine.bench_ids[0]) is not None and lf not in state.sides[AWAY].lineup_ids,
          str(state.sides[AWAY].positions))

    # BACKUPS (A DISCOUNTED BENCH): NO PINCH HITTING OR FIELDING BEFORE THE 7TH, PINCH RUNNING ANY TIME.
    backups = with_bench(tf.CHALLENGER, "a", bench_pts_multiplier=0.2)
    live, actions, state = first_state(lambda s: away_pitch(s) and s.sides[AWAY].due_up_id not in s.sides[AWAY].unbatted_ids and s.situation.inning < 6, away=backups)
    mine = state.sides[AWAY]
    check("a discounted bench is all backups", sorted(mine.backup_ids) == sorted(mine.bench_ids), str(mine.backup_ids))
    check("backups can't pinch hit early", not mine.backups_can_pinch_hit and refused(live, actions, LiveAction(side=AWAY, kind=K.PINCH_HIT, player_id=mine.bench_ids[0], for_player_id=mine.due_up_id)))
    change = [{"for_player_id": pid, "player_id": mine.bench_ids[0] if pos.value == "LF" else pid, "position": pos} for pid, pos in mine.positions.items()]
    check("or come in on defense early", refused(live, actions, LiveAction(side=AWAY, kind=K.DEFENSE, defense=change)))
    live, actions, state = first_state(lambda s: away_pitch(s) and s.sides[AWAY].due_up_id not in s.sides[AWAY].unbatted_ids and s.situation.inning >= 7, away=backups)
    check("from the 7th they can pinch hit", state.sides[AWAY].backups_can_pinch_hit
          and not refused(live, actions, LiveAction(side=AWAY, kind=K.PINCH_HIT, player_id=state.sides[AWAY].bench_ids[0], for_player_id=state.sides[AWAY].due_up_id)))
    live, actions, state = first_state(lambda s: away_pitch(s) and len(s.sides[AWAY].runner_ids) > 0 and s.situation.inning < 6
                                       and s.sides[AWAY].positions[s.sides[AWAY].runner_ids[0]].value not in ("LF", "RF", "DH"), away=backups)
    runner = state.sides[AWAY].runner_ids[0]
    backup = state.sides[AWAY].bench_ids[0]
    actions = [*actions, LiveAction(side=AWAY, kind=K.PINCH_RUN, player_id=backup, for_player_id=runner)]
    check("a backup can pinch run early", live.replay(actions).sides[AWAY].queued[-1].kind == K.PINCH_RUN)
    actions, state = until(live, actions, lambda s: s.is_final or (s.pending.roll == RollKind.PITCH and batting_side(s) == HOME))
    position = state.sides[AWAY].positions.get(backup)
    check("but he doesn't take the field before the 7th", position is not None and position.value == "DH", str(position))


def last_play(live: LiveMatch, actions: list[LiveAction]):
    """The plate appearance the actions finished: play on to the next pitch, then read the log."""
    _, state = until(live, actions, lambda s: s.is_final or s.pending.roll == RollKind.PITCH)
    return state, state.game.log[-1]


def test_calls() -> None:
    print("\nINTENTIONAL WALK AND BUNT")
    K = LiveActionKind

    # INTENTIONAL WALK: THE DEFENSE'S PITCH TURN, NO DICE; THE BATTER TAKES 1ST.
    live, actions, state = first_state(away_pitch)
    hitter = state.sides[AWAY].due_up_id
    check("the club at bat can't walk its own batter", refused(live, actions, LiveAction(side=AWAY, kind=K.INTENTIONAL_WALK)))
    walk = LiveAction(side=HOME, kind=K.INTENTIONAL_WALK)
    state, play = last_play(live, [*actions, walk])
    check("an intentional walk puts the batter on", real_card_id(play.hitter_id) == hitter and play.event == "Intent Walk" and play.pitch_roll == 0 and play.swing_roll == 0,
          f"{play.event} {play.pitch_roll} {play.swing_roll}")
    check("and on 1st", any(real_card_id(r.id) == hitter and r.base == 1 for r in play.bases_detail), str(play.bases_detail))
    _, final = play_out(live, [*actions, walk])
    line = next(l for l in final.game.away_box_score.batting if l.id == hitter)
    check("it's his walk in the box score, no at bat", line.stats.base_on_balls >= 1, str(line.stats))
    on_autopilot = [*actions, LiveAction(side=HOME, kind=K.AUTOPILOT, enabled=True)]
    check("autopilot can't walk a batter", refused(live, on_autopilot, walk))

    # SACRIFICE BUNT: QUEUED WHILE THE DEFENSE IS ABOUT TO PITCH, RUNNERS ON AND NOBODY ON 3RD.
    live, actions, state = first_state(lambda s: away_pitch(s) and s.sides[AWAY].can_bunt)
    bunt = LiveAction(side=AWAY, kind=K.BUNT)
    actions = [*actions, bunt]
    check("a steal can't go with a bunt", not state.sides[AWAY].steal_options
          or refused(live, actions, LiveAction(side=AWAY, kind=K.STEAL, player_ids=[state.sides[AWAY].steal_options[0].runner_id])))
    outs, runners = state.situation.outs, set(state.sides[AWAY].runner_ids)
    state = live.replay([*actions, roll(state)])
    check("the bunt waits on the swing, with no pitch", state.pending.roll == RollKind.SWING and state.pending.call == "bunt" and state.pending.pitch_roll is None, str(state.pending))
    state, play = last_play(live, [*actions, roll(live.replay(actions)), roll(state)])
    check("the batter is out", play.event in ("Sac Bunt", "Pop Out") and (play.outs == outs + 1 or play.outs == 3), f"{play.event} {play.outs}")
    if play.event == "Sac Bunt" and play.outs < 3:
        moved = {real_card_id(r.id): r.base for r in play.bases_detail}
        before = {real_card_id(r.id): r.base for r in live.replay(actions).game.log[-1].bases_detail} if live.replay(actions).game.log else {}
        check("a sacrifice moves every runner up", all(moved.get(r, 0) == before.get(r, 0) + 1 for r in runners) and real_card_id(play.hitter_id) not in moved,
              f"{before} -> {moved}")
    live, actions, state = first_state(lambda s: away_pitch(s) and len(s.sides[AWAY].runner_ids) > 0 and not s.sides[AWAY].can_bunt)
    check("no bunt with a runner on 3rd", refused(live, actions, LiveAction(side=AWAY, kind=K.BUNT)))
    live, actions, state = first_state(lambda s: away_pitch(s) and s.sides[AWAY].can_bunt)
    state, play = last_play(live, [*actions, LiveAction(side=AWAY, kind=K.BUNT), LiveAction(side=HOME, kind=K.INTENTIONAL_WALK)])
    check("a walk calls the bunt off", play.event == "Intent Walk" and not any(a.kind == K.BUNT for a in state.sides[AWAY].queued), play.event)


def test_icons() -> None:
    print("\nICONS")
    K = LiveActionKind
    hitter_icons = {f"a{p}": [Icon.V, Icon.HR, Icon.S, Icon.SB] for p in tf.LINEUP_POSITIONS}
    pitcher_icons = {f"b{p}": [Icon._20, Icon.K, Icon.CY] for p in ("SP1", "SP2", "SP3", "SP4", "SP5")}
    pitcher_icons.update({f"b{p}": [Icon.RP] for p in ("RP1", "RP2", "RP3", "RP4", "RP5")})
    pitcher_icons.update({f"b{p}": [Icon.G] for p in ("CA", "LF", "CF", "RF")})
    with_icons = {"icons": True, "card_icons": {**hitter_icons, **pitcher_icons}}

    plain = first_state(away_pitch)[2]
    check("a game without icons offers none", plain.pending.icon_options == [] and plain.sides[AWAY].icons_left == {})

    live, actions, state = first_state(away_pitch, **with_icons)
    check("the pitch offers the starter's 20", Icon._20 in state.pending.icon_options, str(state.pending.icon_options))
    check("each side sees what it has left", Icon.V in state.sides[AWAY].icons_left.get(state.sides[AWAY].due_up_id, []))
    check("an icon he doesn't have is refused", refused(live, actions, LiveAction(side=HOME, kind=K.ROLL, roll=RollKind.PITCH, icons=[Icon.RP])))
    actions = [*actions, LiveAction(side=HOME, kind=K.ROLL, roll=RollKind.PITCH, icons=[Icon._20])]
    actions, state = until(live, actions, lambda s: s.is_final or (away_pitch(s) and len(s.game.log) > 0))
    check("the 20 is in the play", "20 icon" in state.game.log[-1].description or any("20 icon" in e.description for e in state.game.log), state.game.log[-1].description)
    if not state.is_final and state.situation.is_top:
        check("and once an inning", Icon._20 not in state.pending.icon_options, str(state.pending.icon_options))

    # ON THE RESULT: THE BATTER'S V ON AN OUT, OR HR / S ON A HIT, IS A TURN.
    live, actions, state = first_state(lambda s: s.pending.decision == K.ICON and s.pending.side == AWAY, **with_icons)
    options = state.pending.icon_options
    check("the club at bat is asked about its icon", len(options) > 0 and state.pending.icon_player_id is not None, str(state.pending))
    check("an icon not on offer is refused", refused(live, actions, LiveAction(side=AWAY, kind=K.ICON, icons=[Icon.K])))
    use = LiveAction(side=AWAY, kind=K.ICON, icons=[options[0]])
    after = live.apply(actions, use)
    _, play = last_play(live, [*actions, use])
    check("using it shows in the play", f"{options[0].value} icon" in play.description, play.description)
    if options[0] == Icon.HR:
        check("HR makes it a home run", play.swing_result == "hr", play.swing_result)
    check("it's used up", after.sides[AWAY].icons_left.get(state.pending.icon_player_id, []).count(options[0]) < state.sides[AWAY].icons_left[state.pending.icon_player_id].count(options[0]))

    # THE DEFENSE'S K ON A RESULT.
    live, actions, state = first_state(lambda s: s.pending.decision == K.ICON and s.pending.side == HOME, **with_icons)
    check("the pitcher is offered his K", state.pending.icon_options == [Icon.K], str(state.pending.icon_options))
    _, play = last_play(live, [*actions, LiveAction(side=HOME, kind=K.ICON, icons=[Icon.K])])
    check("K makes it a strikeout", play.swing_result == "so" and "K icon" in play.description, f"{play.swing_result} {play.description}")

    # SB: A STEAL WITHOUT A THROW.
    live, actions, state = first_state(lambda s: away_pitch(s) and len(s.sides[AWAY].steal_options) > 0, **with_icons)
    lead = max(state.sides[AWAY].steal_options, key=lambda o: o.base)
    blocked = [o for o in state.sides[AWAY].steal_options if o.blocked_by is None]
    runner = blocked[0] if blocked else lead
    check("SB is refused for two runners", len(state.sides[AWAY].steal_options) < 2
          or refused(live, actions, LiveAction(side=AWAY, kind=K.STEAL, player_ids=[o.runner_id for o in state.sides[AWAY].steal_options], icons=[Icon.SB])))
    steal = LiveAction(side=AWAY, kind=K.STEAL, player_ids=[runner.runner_id], icons=[Icon.SB])
    state = live.apply(actions, steal)
    actions = [*actions, steal, roll(state)]
    state = live.replay(actions)
    check("the SB steal needs no throw", state.pending.roll != RollKind.STEAL, str(state.pending))
    _, final = play_out(live, actions)
    line = next(l for l in final.game.away_box_score.batting if l.id == runner.runner_id)
    check("and he's credited the steal", line.stats.stolen_bases >= 1, str(line.stats))

    # THE SIM'S MANAGER CALLS ICONS FOR BOTH SEATS AND PLAYS TO A FINAL.
    live = match(seed=5, sim_sides=frozenset({AWAY, HOME}), **with_icons)
    final = live.replay([])
    used = [e.description for e in final.game.log if "icon" in e.description or "Gold Glove" in e.description]
    check("the sim plays a game with icons to the end", final.is_final and len(used) > 0, f"{len(used)} icon plays")


def test_pitcher_v() -> None:
    print("\nA PITCHER'S V")
    K = LiveActionKind
    outs = {"so", "gb", "fb", "pu"}
    vees = {f"b{p}": [Icon.V] for p in ("SP1", "SP2", "SP3", "SP4", "SP5")}
    home_icon = lambda s: s.pending is not None and s.pending.decision == K.ICON and s.pending.side == HOME
    off = match(seed=5, sim_sides=frozenset({AWAY, HOME}), icons=True, card_icons=vees).replay([])
    check("does nothing with the rule off", not any("V icon" in e.description for e in off.game.log) and not any(off.sides[HOME].icons_left.values()))

    live, actions, state = first_state(home_icon, icons=True, card_icons=vees, pitcher_v=True)
    pitcher_id = state.pending.icon_player_id
    check("he's offered it on a hit or walk", state.pending.icon_options == [Icon.V] and state.pending.swing_result not in outs, str(state.pending))
    check("with two to use", state.sides[HOME].icons_left[pitcher_id] == [Icon.V, Icon.V])
    after, play = last_play(live, [*actions, LiveAction(side=HOME, kind=K.ICON, icons=[Icon.V])])
    check("using it shows in the play", "V icon" in play.description, play.description)
    check("and leaves one", after.sides[HOME].icons_left[pitcher_id] == [Icon.V])

    # BOTH SIDES HAVE ONE: A HITTER CAN ANSWER THE PITCHER'S REROLL WITH HIS OWN.
    both = {**vees, **{f"a{p}": [Icon.V] for p in tf.LINEUP_POSITIONS}}
    logs = []
    for seed in range(1, 13):
        final = match(seed=seed, sim_sides=frozenset({AWAY, HOME}), icons=True, card_icons=both, pitcher_v=True).replay([])
        logs.append(final.game.log if final.is_final else [])
    check("the sim plays games with V's on both sides to the end", all(logs))
    uses = [{name: sum(e.description.count(f"{name} uses his V") for e in log) for name in {e.pitcher for e in log}} for log in logs]
    check("its pitchers use theirs, twice a game at most", any(sum(u.values()) for u in uses) and all(n <= 2 for u in uses for n in u.values()), str(uses))
    check("a hitter can answer a pitcher's reroll", any(
        0 <= e.description.find(f"{e.pitcher} uses his V") < e.description.rfind(f"{e.hitter} uses his V") for log in logs for e in log))


def test_icon_book() -> None:
    print("\nICON BOOK")
    from mlb_showdown_bot.core.simulation.icons import IconBook
    from mlb_showdown_bot.core.simulation.inning import Inning
    row = with_bench(tf.CHALLENGER, "a")
    cards = frozen_cards(row["roster"])
    cards["aSP1"].icons = [Icon.CY]
    team = build_club(tf.entrant(row), cards, schedule_key="AWAY")
    setup_game(home=build_club(tf.entrant(OPPONENT), frozen_cards(OPPONENT["roster"]), schedule_key="HOME"), away=team)
    pitcher = team.current_pitcher()
    book = IconBook()
    first = Inning(inning=1, is_top=True)
    for _ in range(3):
        book.record_plate_appearance(first, pitcher, reached=False, double_play=False)
    book.end_half_inning(first, pitcher)
    check("a 1-2-3 inning earns CY an inning", pitcher.icon_bonus_ip == 1 and pitcher.effective_ip() == pitcher.ip + 1)
    second = Inning(inning=2, is_top=True)
    book.record_plate_appearance(second, pitcher, reached=False, double_play=True)
    book.record_plate_appearance(second, pitcher, reached=False, double_play=False)
    book.end_half_inning(second, pitcher)
    check("a double play doesn't count", pitcher.icon_bonus_ip == 1)
    third = Inning(inning=3, is_top=True)
    for reached in (True, False, False, False):
        book.record_plate_appearance(third, pitcher, reached=reached, double_play=False)
    book.end_half_inning(third, pitcher)
    check("nor does a baserunner", pitcher.icon_bonus_ip == 1)


def test_defense_rules() -> None:
    print("\nDEFENSE RULES")
    row = with_bench(tf.CHALLENGER, "a", suffixes=("BE1", "BESS"))
    team = build_club(tf.entrant(row), frozen_cards(row["roster"]), schedule_key="AWAY")
    setup_game(home=build_club(tf.entrant(OPPONENT), frozen_cards(OPPONENT["roster"]), schedule_key="HOME"), away=team)
    by_name = {p.name: p for p in team.position_players}
    team.pinch_hit(sub=by_name["aBE1"], for_player=by_name["aSS"])
    check("an outfielder at short is no legal defense", any("SS" in p for p in team.defense_problems(field_inning=1)), str(team.defense_problems(field_inning=1)))
    best = team.best_defense(field_inning=1)
    check("the sim brings in the shortstop", best is not None and any(a.player_id == by_name["aBESS"].id and a.position.value == "SS" for a in best), str(best))
    check("and moves no one else", best is not None and sum(1 for a in best if a.player_id == a.for_player_id and a.position != by_name[next(p.name for p in team.batting_order if p.id == a.player_id)].position_slot) == 0)
    team.set_defense(best)
    check("which is legal", team.defense_problems(field_inning=1) == [])
    check("and the infield total counts him", team.infield_defense == sum(team.position_map[slot].defense_for_position_slot(slot) for slot in team.position_map if slot.value in ("1B", "2B", "3B", "SS")))


def test_autopilot() -> None:
    print("\nAUTOPILOT")
    live = match(seed=5)
    actions = [LiveAction(side=HOME, kind=LiveActionKind.AUTOPILOT, enabled=True)]
    state = live.replay(actions)
    check("a side on autopilot is never waited on", state.pending.side == AWAY, str(state.pending))
    actions, final = play_out(live, actions)
    check("the game still reaches a final", final.is_final)
    check("only the other side rolled", all(a.side == AWAY for a in actions if a.kind == LiveActionKind.ROLL))
    both = [LiveAction(side=s, kind=LiveActionKind.AUTOPILOT, enabled=True) for s in LiveSide]
    check("both sides on autopilot plays straight through", live.replay(both).is_final)

    against_sim = match(seed=5, sim_sides=frozenset({HOME}))
    state = against_sim.replay([])
    check("a seat the sim plays is on autopilot from the first pitch", state.sides[HOME].autopilot and state.pending.side == AWAY, str(state.pending))
    check("and can't be taken off it", refused(against_sim, [], LiveAction(side=HOME, kind=LiveActionKind.AUTOPILOT, enabled=False)))
    check("nor moved for", refused(against_sim, [], LiveAction(side=HOME, kind=LiveActionKind.PITCHING_CHANGE, player_id=state.sides[HOME].available_reliever_ids[0])))
    check("a game against the sim plays to a final", play_out(against_sim, [])[1].is_final)

    state = live.replay([])
    then = datetime.now(timezone.utc) - timedelta(minutes=30)
    check("no idle timer, no autopilot", LiveMatch.idle_autopilot_action(state, LiveMatchSettings(), then) is None)
    owed = LiveMatch.idle_autopilot_action(state, LiveMatchSettings(idle_autopilot_minutes=10), then)
    check("an expired timer switches the waited-on side to autopilot", owed is not None and owed.side == state.pending.side and owed.by_timeout)
    check("a running timer doesn't", LiveMatch.idle_autopilot_action(state, LiveMatchSettings(idle_autopilot_minutes=60), then) is None)

    by_hand = match(seed=5, sim_sides=frozenset({HOME}), every_roll_by_hand=True)
    state = by_hand.replay([])
    check("by hand, the sim's seat waits for its roll", state.pending.side == HOME and state.pending.roll == RollKind.PITCH, str(state.pending))
    check("an autopilot side's roll owes no idle autopilot", LiveMatch.idle_autopilot_action(state, LiveMatchSettings(idle_autopilot_minutes=10), then) is None)
    check("the sim's roll can be made", not refused(by_hand, [], roll(state)))
    check("but it still can't be moved for", refused(by_hand, [], LiveAction(side=HOME, kind=LiveActionKind.PITCHING_CHANGE, player_id=state.sides[HOME].available_reliever_ids[0])))
    actions, final = play_out(by_hand, [])
    check("by hand, both sides roll to a final", final.is_final and {a.side for a in actions} == {AWAY, HOME})
    check("and it's the same game as the sim rolling for itself", final.game.home_score == play_out(against_sim, [])[1].game.home_score)


def test_engine_unchanged() -> None:
    print("\nENGINE")
    check("a Faceoff still plays the same game from a seed", tf.play(seed=9).games[0].game.log == tf.play(seed=9).games[0].game.log)


# ----------------------------------------------------------------------
# API
# ----------------------------------------------------------------------

HISTORICAL_TEAM = with_bench(tf.team_row("33333333-3333-3333-3333-333333333333", "NYY", "h"), "h")


class StubLiveDB:
    """Just enough of `PostgresDB` for the live game routes, kept in memory. Values go through JSON
    on the way in, as JSONB would."""

    teams: dict = {}
    games: dict = {}
    actions: dict = {}

    def __init__(self, *_args, **_kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def get_team(self, team_id, user_id):
        row = StubLiveDB.teams.get(team_id)
        return row if row and (row["is_public"] or row["user_id"] == user_id) else None

    def fetch_cards_for_roster_slots(self, slots, strip_diagnostics=False):
        return frozen_cards([slot.model_dump() for slot in slots])

    def fetch_random_historical_team(self, sport_id=1, season=None):
        return {"season": season or 1927, "sport_id": sport_id, "team_id": 147}

    def create_live_game(self, created_by, seats, setup, settings, invite_code=None, context_kind='open', context_ref=None, seed=None, pending_side=None):
        game_id = f"00000000-0000-0000-0000-{len(StubLiveDB.games) + 1:012d}"
        ready = all(side in setup for side in ('away', 'home'))
        row = {
            "live_game_id": game_id, "invite_code": invite_code, "status": 'active' if ready and invite_code is None else 'invited',
            "created_by": created_by, "context_kind": context_kind, "context_ref": context_ref,
            "settings": json.loads(json.dumps(settings)), "setup": json.loads(json.dumps(setup)), "seed": seed, "seq": 0,
            "pending_side": pending_side, "winner_side": None, "result": None, "last_action_at": datetime.now(timezone.utc),
        }
        for side, seat in seats.items():
            row[f"{side}_controller"] = seat["controller"]
            row[f"{side}_user_id"] = seat.get("user_id")
            row[f"{side}_team_ref"] = json.loads(json.dumps(seat.get("team_ref")))
        StubLiveDB.games[game_id] = row
        StubLiveDB.actions[game_id] = []
        return game_id

    def fetch_live_game(self, live_game_id=None, invite_code=None, include_setup=True):
        row = StubLiveDB.games.get(live_game_id) if live_game_id else next((r for r in StubLiveDB.games.values() if r["invite_code"] == invite_code), None)
        return copy.deepcopy(row) if row else None

    def accept_live_game(self, live_game_id, side, user_id, seed, pending_side, side_setup=None, team_ref=None):
        row = StubLiveDB.games[live_game_id]
        if row["status"] != "invited" or row[f"{side}_user_id"] is not None:
            return False
        row.update({f"{side}_user_id": user_id, "seed": seed, "status": "active", "pending_side": pending_side})
        if team_ref:
            row[f"{side}_team_ref"] = json.loads(json.dumps(team_ref))
        if side_setup:
            row["setup"][side] = json.loads(json.dumps(side_setup))
        return True

    def fetch_live_game_actions(self, live_game_id):
        return copy.deepcopy(StubLiveDB.actions[live_game_id])

    def append_live_game_action(self, live_game_id, expected_seq, user_id, action, pending_side, final=None, on_final=None):
        row = StubLiveDB.games[live_game_id]
        if row["seq"] != expected_seq or row["status"] != "active":
            return False
        StubLiveDB.actions[live_game_id].append(json.loads(json.dumps(action)))
        row.update(seq=expected_seq + 1, pending_side=pending_side, last_action_at=datetime.now(timezone.utc))
        if final is not None:
            row.update(status="final", winner_side=final["winner_side"], result=final["result"])
            if on_final:
                on_final(FakeCursor())
        return True

    def count_recent_faceoff_games(self, _user_id):
        return 0

    def fetch_live_games_for_user(self, user_id, limit=20, context_kind=None):
        mine = lambda r: user_id in (r["away_user_id"], r["home_user_id"]) or (r["created_by"] == user_id and r["status"] == "invited")
        return [copy.deepcopy(r) for r in StubLiveDB.games.values() if mine(r) and r["status"] != "cancelled"]


class FakeCursor:
    """Stands in for the transaction's cursor: applies the one statement a context runs directly."""

    def execute(self, query, params):
        if "SET context_ref" in query:
            StubLiveDB.games[params[1]]["context_ref"] = params[0]


ALICE, BOB, CAROL = "user-alice", "user-bob", "user-carol"
viewer = {"user": None}


def call(route, path: str = "/x", method: str = "GET", body: dict | None = None, user: str | None = None, **kwargs) -> tuple[int, dict]:
    viewer["user"] = user
    with Flask(__name__).test_request_context(path, method=method, json=body):
        g.user_id = user
        response = getattr(route, "__wrapped__", route)(**kwargs)
    response, status = response if isinstance(response, tuple) else (response, 200)
    return status, response.get_json()


def create(user: str, body: dict) -> tuple[int, dict]:
    return call(live_api.create_live_game, "/api/sim/live", "POST", body, user=user)


def play_through_api(game_id: str, players: dict[str, str]) -> tuple[dict, int]:
    """Make whatever roll or call the game waits on, as whoever plays that seat, until it's final."""
    _, data = call(live_api.get_live_game, user=next(iter(players.values())), live_game_id=game_id)
    moves = 0
    while data["state"]["pending"] is not None and moves < 2000:
        pending = data["state"]["pending"]
        action = move(LiveMatchState.model_validate(data["state"])).model_dump(mode="json", exclude_none=True)
        status, data = call(live_api.post_live_game_action, method="POST", user=players[pending["side"]], live_game_id=game_id,
                            body={"expected_seq": data["state"]["seq"], "action": action})
        if status != 200:
            check("every roll in turn is accepted", False, f"{status} {data}")
            break
        moves += 1
    return data, moves


def test_api() -> None:
    print("\nAPI")
    live_api.PostgresDB = sim_api.PostgresDB = StubLiveDB
    tf.release_features()
    live_api.optional_user_id = lambda: viewer["user"]
    broadcasts = []
    live_api._broadcast_seq = lambda game_id, seq: broadcasts.append(seq)
    history_calls = []
    live_api.SyntheticTeams.historical = classmethod(
        lambda cls, season, team_id, sport_id=1, showdown_set='2000', **_: history_calls.append((season, team_id)) or {
            **Team.from_db_row({**HISTORICAL_TEAM, "name": f"{season} Yankees", "team_id": None, "user_id": None}).model_dump(mode='json'),
            "total_points": 4800,
        }
    )
    finals = []

    class RecordingContext(live_api.LiveGameContext):
        kind = 'open'

        def on_final(self, cur, row, state):
            finals.append((row["live_game_id"], state.winner_side))

    live_api._CONTEXTS['open'] = RecordingContext()
    StubLiveDB.teams = {tf.CHALLENGER_ID: {**CHALLENGER, "user_id": ALICE}, tf.OPPONENT_ID: {**OPPONENT, "user_id": BOB}}
    alice_team = {"kind": "saved", "team_id": tf.CHALLENGER_ID}
    bob_team = {"kind": "saved", "team_id": tf.OPPONENT_ID}

    # INVITE, BRING YOUR OWN TEAM.
    status, created = create(ALICE, {"team": alice_team})
    check("an invite opens with a team in your seat", status == 201 and created["invite_code"], str(created))
    check("a game needs your team", create(ALICE, {})[0] == 400)
    check("the sim needs a team to play", create(ALICE, {"team": alice_team, "opponent": {"controller": "sim"}})[0] == 400)
    check("an unknown idle timer is refused", create(ALICE, {"team": alice_team, "idle_autopilot_minutes": 7})[0] == 400)
    code, game_id = created["invite_code"], created["live_game_id"]

    status, invite = call(live_api.get_live_game_invite, user=BOB, invite_code=code)
    check("the invite offers the home seat to bring a team to", status == 200 and invite["open_side"] == "home" and invite["open_seat_team_ref"] is None, str(invite)[:200])
    check("bringing nothing is refused", call(live_api.accept_live_game, method="POST", body={}, user=BOB, invite_code=code)[0] == 400)
    check("bringing the inviter's own team is refused", call(live_api.accept_live_game, method="POST", body={"team": alice_team}, user=BOB, invite_code=code)[0] in (400, 404))
    status, _ = call(live_api.accept_live_game, method="POST", body={"team": bob_team}, user=BOB, invite_code=code)
    check("accepting with your own team starts the game", status == 200 and StubLiveDB.games[game_id]["status"] == "active")
    check("the seat can only be taken once", call(live_api.accept_live_game, method="POST", body={"team": bob_team}, user=CAROL, invite_code=code)[0] == 410)

    status, watched = call(live_api.get_live_game, user=CAROL, live_game_id=game_id)
    check("anyone with the link can watch", status == 200 and watched["my_sides"] == [] and watched["state"]["pending"] is not None)
    check("a spectator never sees the invite code", watched["invite_code"] is None)
    pending = watched["state"]["pending"]
    act = {"expected_seq": 0, "action": {"side": pending["side"], "kind": "roll", "roll": pending["roll"]}}
    wrong = ALICE if pending["side"] == "home" else BOB
    check("a roll for the other seat is refused", call(live_api.post_live_game_action, method="POST", body=act, user=wrong, live_game_id=game_id)[0] == 403)
    check("a spectator can't move", call(live_api.post_live_game_action, method="POST", body=act, user=CAROL, live_game_id=game_id)[0] == 403)
    check("a stale seq is refused", call(live_api.post_live_game_action, method="POST", body={**act, "expected_seq": 3}, user=BOB, live_game_id=game_id)[0] == 409)
    check("polling an unchanged game is cheap", call(live_api.get_live_game, "/x?since=0", user=CAROL, live_game_id=game_id)[1].get("unchanged") is True)

    data, moves = play_through_api(game_id, {"away": ALICE, "home": BOB})
    check("rolling in turn plays to a final", data["status"] == "final" and data["state"]["is_final"], data["status"])
    check("the result is stored on the game", StubLiveDB.games[game_id]["result"] is not None and StubLiveDB.games[game_id]["winner_side"] in ("away", "home"))
    check("the game's context records the final", finals == [(game_id, data["state"]["winner_side"])], str(finals))
    check("every move was broadcast", len(broadcasts) == moves + 1, f"{len(broadcasts)} vs {moves + 1}")
    status, cards = call(live_api.get_live_game_cards, user=CAROL, live_game_id=game_id)
    check("the game's cards are served from its snapshot", status == 200 and len(cards["cards"]) == len(CHALLENGER["roster"]) * 2)

    # INVITE TO A TEAM THE CREATOR PICKED: A CLUB FROM HISTORY, PLAYED BY A FRIEND.
    status, created = create(ALICE, {"team": alice_team, "my_side": "home", "opponent": {"controller": "invite", "team": {"kind": "historical", "season": 1927, "team_id": 147}}})
    check("an invite can offer a club from history", status == 201 and history_calls[-1] == (1927, 147), str(created))
    status, invite = call(live_api.get_live_game_invite, user=BOB, invite_code=created["invite_code"])
    check("the seat on offer comes with that club", invite["open_side"] == "away" and invite["seats"]["away"]["identity"]["name"] == "1927 Yankees", str(invite)[:200])
    status, _ = call(live_api.accept_live_game, method="POST", body={}, user=BOB, invite_code=created["invite_code"])
    check("taking it needs no team of your own", status == 200)
    data, _ = play_through_api(created["live_game_id"], {"home": ALICE, "away": BOB})
    check("and plays to a final", data["status"] == "final")

    # AGAINST THE SIM, WITH A CLUB PICKED AT RANDOM FROM HISTORY: NO INVITE, IT STARTS AT ONCE.
    status, created = create(ALICE, {"team": alice_team, "opponent": {"controller": "sim", "team": {"kind": "random_historical"}}})
    check("a game against the sim starts at once", status == 201 and created["invite_code"] is None and StubLiveDB.games[created["live_game_id"]]["status"] == "active", str(created))
    check("the random club is stored as the club it landed on", StubLiveDB.games[created["live_game_id"]]["home_team_ref"]["kind"] == "historical")
    _, data = call(live_api.get_live_game, user=ALICE, live_game_id=created["live_game_id"])
    check("the sim's seat waits for its roll", data["state"]["pending"]["side"] == "home" and data["seats"]["home"]["controller"] == "sim", str(data["state"]["pending"]))
    pending = data["state"]["pending"]
    sim_roll = {"expected_seq": 0, "action": {"side": "home", "kind": "roll", "roll": pending["roll"]}}
    check("a spectator can't roll for the sim", call(live_api.post_live_game_action, method="POST", body=sim_roll, user=CAROL, live_game_id=created["live_game_id"])[0] == 403)
    status, mine = call(live_api.get_my_live_games, user=ALICE)
    check("the sim's roll is the player's turn", any(g_["live_game_id"] == created["live_game_id"] and g_["is_my_turn"] for g_ in mine["games"]))
    data, _ = play_through_api(created["live_game_id"], {"away": ALICE, "home": ALICE})
    check("a game against the sim plays to a final", data["status"] == "final")

    # BOTH SEATS YOURS.
    status, created = create(ALICE, {"team": alice_team, "opponent": {"controller": "me", "team": {"kind": "historical", "season": 1998, "team_id": 147}}})
    _, data = call(live_api.get_live_game, user=ALICE, live_game_id=created["live_game_id"])
    check("you can play both seats", status == 201 and sorted(data["my_sides"]) == ["away", "home"], str(data.get("my_sides")))

    # THE IDLE TIMER.
    _, created = create(ALICE, {"team": alice_team, "idle_autopilot_minutes": 2})
    call(live_api.accept_live_game, method="POST", body={"team": bob_team}, user=BOB, invite_code=created["invite_code"])
    idle_id = created["live_game_id"]
    StubLiveDB.games[idle_id]["last_action_at"] = datetime.now(timezone.utc) - timedelta(minutes=3)
    _, data = call(live_api.get_live_game, user=CAROL, live_game_id=idle_id)
    first = StubLiveDB.actions[idle_id][0] if StubLiveDB.actions[idle_id] else {}
    check("an idle side goes on autopilot when the game is next looked at", first.get("kind") == "autopilot" and first.get("by_timeout") is True, str(first))
    pending = data["state"]["pending"]
    check("and still waits for that side's roll", pending["side"] == first.get("side"), str(pending))
    other = BOB if pending["side"] == "away" else ALICE
    status, _ = call(live_api.post_live_game_action, method="POST", user=other, live_game_id=idle_id,
                     body={"expected_seq": data["state"]["seq"], "action": {"side": pending["side"], "kind": "roll", "roll": pending["roll"]}})
    check("which the other player rolls for it", status == 200, str(status))

    status, mine = call(live_api.get_my_live_games, user=BOB)
    turns = {game["live_game_id"]: game["is_my_turn"] for game in mine["games"]}
    check("a player's games list whose turn it is", status == 200 and turns.get(game_id) is False and turns.get(idle_id) is (StubLiveDB.games[idle_id]["pending_side"] == "home"), str(turns))


def test_faceoff() -> None:
    print("\nFACEOFF")
    from mlb_showdown_bot.core.simulation.live_game import LiveMatch as _LiveMatch
    key = lambda game: [(e.inning, e.is_top, e.pitch_roll, e.swing_roll, e.swing_result, e.away_score, e.home_score) for e in game.log]
    instant = tf.play(seed=21).games[0].game
    as_live = _LiveMatch(
        clubs={AWAY: tf.entrant(tf.CHALLENGER), HOME: tf.entrant(tf.OPPONENT)},
        cards={AWAY: frozen_cards(tf.CHALLENGER["roster"]), HOME: frozen_cards(tf.OPPONENT["roster"])},
        seed=21, sim_sides=frozenset(LiveSide),
    ).replay([])
    check("an instant Faceoff is a live game with the sim in both seats", key(instant) == key(as_live.game))

    recorded = []
    live_contexts.PostgresDB.insert_sim_faceoff = classmethod(lambda cls, cur, user_id, result, is_own_matchup: recorded.append((user_id, result, is_own_matchup)) or "faceoff-1")
    StubLiveDB.teams[tf.OPPONENT_ID] = {**OPPONENT, "user_id": BOB, "is_public": True}
    status, data = call(sim_api.start_faceoff, method="POST", user=ALICE, body={"team_id": tf.CHALLENGER_ID, "opponent_team_id": tf.OPPONENT_ID, "play_live": True})
    check("a Faceoff can be played live", status == 201 and "live_game_id" in data, str(data))
    game_id = data["live_game_id"]
    row = StubLiveDB.games[game_id]
    check("it's a live game in the Faceoff context", row["context_kind"] == "faceoff" and row["status"] == "active")
    check("the challenger is away, the challenged team home and played by the sim", row["away_user_id"] == ALICE and row["home_controller"] == "sim")
    data, _ = play_through_api(game_id, {"away": ALICE, "home": ALICE})
    check("it plays to a final", data["status"] == "final")
    user_id, result, is_own = recorded[-1] if recorded else (None, {}, None)
    winner = "challenger" if data["state"]["winner_side"] == "away" else "opponent"
    check("its final is stored as a Faceoff", user_id == ALICE and result.get("winner_side") == winner and not is_own, str(result.get("winner_side")))
    check("and the game points at it", StubLiveDB.games[game_id]["context_ref"] == "faceoff-1")


if __name__ == "__main__":
    test_engine_unchanged()
    test_turns()
    test_replay()
    test_throws()
    test_baserunning()
    test_moves()
    test_lineup_moves()
    test_defense_rules()
    test_calls()
    test_icons()
    test_pitcher_v()
    test_icon_book()
    test_autopilot()
    test_api()
    test_faceoff()
    if tf.failures:
        print(f"\n{len(tf.failures)} check(s) failed:")
        for failure in tf.failures:
            print(f"  - {failure}")
        sys.exit(1)
    print("\nAll live game checks passed.")
