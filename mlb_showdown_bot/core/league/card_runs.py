"""What every card in a league season was worth in runs, and in points."""

from collections import defaultdict
from dataclasses import dataclass
from typing import Optional

import numpy as np

from ..card.team_builder.team import ROTATION_ROLES
from ..shared.player_position import PlayerType
from ..simulation.fielding import FieldingGroup, FieldingLine
from ..simulation.stats import StatCategory, Stats, load_woba_weights
from .player_lines import LeaguePlayerLines


class LeagueDefense:
    """Each team's catcher arm, infield and outfield against the league's average for as many chances."""

    GROUP_SPOTS = {FieldingGroup.CATCHER: ('CA',), FieldingGroup.INFIELD: ('1B', '2B', '3B', 'SS'), FieldingGroup.OUTFIELD: ('LF', 'CF', 'RF')}

    def __init__(self, team_rows: list[dict]) -> None:
        # EMPTY FOR A SEASON PLAYED BEFORE FIELDING WAS KEPT
        is_kept = bool(team_rows) and all(row.get('fielding') is not None for row in team_rows)
        self.lines = {
            group: {row['slot_id']: FieldingLine(**row['fielding'][group.value]) for row in team_rows} for group in FieldingGroup
        } if is_kept else {}
        self.league: dict[FieldingGroup, FieldingLine] = {}
        for group, lines in self.lines.items():
            self.league[group] = FieldingLine()
            for line in lines.values():
                self.league[group].add(line)

    @property
    def is_kept(self) -> bool:
        return bool(self.lines)

    def saved(self, group: FieldingGroup, slot_id: str) -> float:
        """Runs a team's group saved."""
        line, league = self.lines[group][slot_id], self.league[group]
        return line.chances * league.runs / league.chances - line.runs if league.chances else 0

    def saved_by_rating(self, group: FieldingGroup, slot_id: str) -> float:
        """The part its rating explains: what the same chances should have cost an average team, less what they
        should have cost this one. The rest is the dice and how fast the runners were."""
        line = self.lines[group][slot_id]
        return line.expected_runs(self.league[group].average_rating) - line.expected_runs(line.average_rating)

    def total_saved(self, slot_id: str) -> float:
        return sum(self.saved(group, slot_id) for group in self.lines)

    def point_value(self, group: FieldingGroup, slot_id: str) -> float:
        """Runs each point between the team's rating and the league's was worth."""
        line = self.lines[group][slot_id]
        low, high = sorted((line.average_rating, self.league[group].average_rating))
        if high - low < 1:  # TOO CLOSE TO MEASURE BETWEEN
            low, high = (low + high - 1) / 2, (low + high + 1) / 2
        return (line.expected_runs(low) - line.expected_runs(high)) / (high - low)


@dataclass
class CardSeason:
    """What one card did for one team. Runs are against the average of whoever played the same spots, and split
    into the card's share (what its chart should have given) and luck's (everything else)."""

    row: dict
    stats: Stats
    shares: dict[str, float]    # SPOT -> SHARE OF ITS PLATE APPEARANCES THERE. 'SP' OR 'RP' FOR A PITCHER
    runs: float = 0
    card_runs: float = 0
    fielding_runs: float = 0    # THE CARD'S SHARE OF ITS TEAM'S DEFENSE, IN BOTH OF THE ABOVE

    @property
    def luck_runs(self) -> float:
        return self.runs - self.card_runs

    @property
    def is_hitter(self) -> bool:
        return self.stats.player_type == PlayerType.HITTER

    @property
    def spot(self) -> str:
        return max(self.shares, key=self.shares.get)

    @property
    def pa(self) -> float:
        return self.stats.stat(StatCategory.PA)

    @property
    def innings_per_game(self) -> float:
        """How deep a pitcher goes. 0 for a hitter."""
        games = self.stats.stat(StatCategory.G)
        return self.stats.stat(StatCategory.IP) / games if games and not self.is_hitter else 0

    def rate(self, runs: float) -> float:
        """Runs over a full season's playing time, so a part-timer compares with a regular."""
        return runs / self.pa * LeagueCardRuns.FULL_SEASON_PA if self.pa else 0


class LeagueCardRuns:
    """Every card of a season measured in runs: hitting and fielding, or pitching without the fielding behind it."""

    HITTER_SPOTS = ['CA', '1B', '2B', '3B', 'SS', 'LF', 'CF', 'RF', 'DH']
    PITCHER_SPOTS = ['SP', 'RP']
    FULL_SEASON_PA = 600

    def __init__(self, player_rows: list[dict], team_rows: list[dict], year: int) -> None:
        self.defense = LeagueDefense(team_rows)
        self.weights = load_woba_weights(year)
        self.scale = self.weights.get('wobascale') or 1
        self.cards = [
            CardSeason(row=row, stats=LeaguePlayerLines.stats(row), shares=self._shares(row))
            for row in player_rows if row['totals'].get(StatCategory.PA.value)
        ]
        self.league = {
            player_type: LeaguePlayerLines.total(row for row in player_rows if row['player_type'] == player_type.value) for player_type in PlayerType
        }
        self._measure_hitters([card for card in self.cards if card.is_hitter])
        self._measure_pitchers([card for card in self.cards if not card.is_hitter])
        if self.defense.is_kept:
            self._credit_fielders([card for card in self.cards if card.is_hitter])
            self._take_fielding_from_pitchers([card for card in self.cards if not card.is_hitter])

    @classmethod
    def _shares(cls, row: dict) -> dict[str, float]:
        if row['player_type'] == PlayerType.PITCHER.value:
            is_starter = row['roster_position'] in ROTATION_ROLES if row['roster_position'] else row['position'] == 'STARTER'
            return {'SP' if is_starter else 'RP': 1.0}
        played = {spot: pa for spot, pa in row['positions_played'].items() if spot in cls.HITTER_SPOTS}
        total = sum(played.values())
        return {spot: pa / total for spot, pa in played.items()} if total else {'DH': 1.0}

    def _batting(self, totals: dict[str, float]) -> float:
        """wOBA's numerator, without steals."""
        weigh = self.weights.get
        return (weigh('wbb', 0) * totals.get('bb', 0) + weigh('w1b', 0) * (totals.get('1b', 0) + totals.get('1b+', 0))
                + weigh('w2b', 0) * totals.get('2b', 0) + weigh('w3b', 0) * totals.get('3b', 0) + weigh('whr', 0) * totals.get('hr', 0))

    def _measure_hitters(self, cards: list[CardSeason]) -> None:
        """A hitter's results count in proportion to where the card played: they aren't kept by position."""
        value, pa = defaultdict(float), defaultdict(float)
        # THE CARD'S OWN SPEED IS BEHIND ITS STEALS, SO THEY'RE NEVER PUT DOWN TO LUCK
        steals = {id(card): self.weights.get('runsb', 0) * card.row['totals'].get('sb', 0) + self.weights.get('runcs', 0) * card.row['totals'].get('cs', 0)
                  for card in cards}
        for card in cards:
            for spot, share in card.shares.items():
                value[spot] += share * (self._batting(card.row['totals']) + steals[id(card)])
                pa[spot] += share * card.pa
        for card in cards:
            average = sum(share * value[spot] / pa[spot] for spot, share in card.shares.items()) * card.pa
            actual = self._batting(card.row['totals'])
            expected = self._batting(card.row['expected']) * card.pa if card.row.get('expected') else actual
            card.runs = (actual + steals[id(card)] - average) / self.scale
            card.card_runs = (expected + steals[id(card)] - average) / self.scale

    def _measure_pitchers(self, cards: list[CardSeason]) -> None:
        for spot in self.PITCHER_SPOTS:
            group = [card for card in cards if card.spot == spot]
            innings, faced = sum(card.stats.stat(StatCategory.IP) for card in group), sum(card.pa for card in group)
            if not innings or not faced:
                continue
            earned_per_inning = sum(card.stats.stat(StatCategory.EARNED_RUNS) for card in group) / innings
            allowed_per_pa = sum(self._batting(card.row['totals']) for card in group) / faced
            for card in group:
                card.runs = earned_per_inning * card.stats.stat(StatCategory.IP) - card.stats.stat(StatCategory.EARNED_RUNS)
                expected = self._batting(card.row['expected']) if card.row.get('expected') else self._batting(card.row['totals']) / card.pa
                card.card_runs = (allowed_per_pa - expected) * card.pa / self.scale

    def _credit_fielders(self, cards: list[CardSeason]) -> None:
        """A group's rating is its fielders' added up, so each is credited for how far theirs is from the average at
        the position. How the throws were rolled stays with the team: no one fielder made the play."""
        for group, spots in LeagueDefense.GROUP_SPOTS.items():
            for spot in spots:
                played = [(card, card.shares[spot] * card.pa, (card.row.get('fielding') or {}).get(spot, 0)) for card in cards if card.shares.get(spot)]
                by_team = defaultdict(float)
                for card, pa, _ in played:
                    by_team[card.row['slot_id']] += pa
                average = sum(pa * rating for _, pa, rating in played) / max(sum(by_team.values()), 1)
                for card, pa, rating in played:
                    slot_id = card.row['slot_id']
                    card.fielding_runs += (rating - average) * pa / by_team[slot_id] * self.defense.point_value(group, slot_id)
        for card in cards:
            card.runs += card.fielding_runs
            card.card_runs += card.fielding_runs

    def _take_fielding_from_pitchers(self, cards: list[CardSeason]) -> None:
        """Runs the defense saved are in the pitchers' ERAs. Each gives back as much as the batters they faced."""
        faced = defaultdict(float)
        for card in cards:
            faced[card.row['slot_id']] += card.pa
        for card in cards:
            card.runs -= self.defense.total_saved(card.row['slot_id']) * card.pa / faced[card.row['slot_id']]

    @staticmethod
    def expected_ops(card: CardSeason) -> Optional[float]:
        """The OPS its chart should hit, or give up, against this league."""
        odds = card.row.get('expected')
        if not odds:
            return None
        hits = sum(odds.get(result, 0) for result in ('1b', '1b+', '2b', '3b', 'hr'))
        return Stats(id='', player_type=card.stats.player_type, totals={**odds, 'h': hits, 'ab': 1 - odds.get('bb', 0)}).ops


@dataclass
class GoingRate:
    """Points a card costs over the average one at its spots, for each run it's better by over a full season, and for
    each inning a game it goes deeper."""

    per_run: float
    per_inning: float

    @classmethod
    def fit(cls, runs: list[float], innings: list[float], points: list[float], weights: list[float]) -> Optional['GoingRate']:
        """All but the weights are gaps from the average. None if better cards don't cost more."""
        scale = np.sqrt(weights)
        # INNINGS ARE LEFT OUT WHERE THEY DON'T RAISE THE PRICE
        for gaps in ([runs, innings], [runs]):
            per_run, *per_inning = np.linalg.lstsq((np.array(gaps) * scale).T, np.array(points) * scale, rcond=None)[0]
            if per_run > 0 and all(value >= 0 for value in per_inning):
                return cls(float(per_run), float(sum(per_inning)))
        return None


class LeagueCardPoints:
    """What each card's season was worth in points: its own cost, plus its luck at the league's going rate. Hitters,
    starters and relievers each have a rate: what their cards cost for the runs their charts and gloves are good for,
    apart from what a pitcher's innings cost."""

    MIN_CARDS = 8               # TO TELL A GOING RATE FROM
    MIN_PA = 200                # OVER 162 GAMES
    LOWEST = 10

    def __init__(self, card_runs: LeagueCardRuns, season_share: float) -> None:
        self.min_pa = self.MIN_PA * season_share
        self.averages: dict[str, float] = {}                # SPOT -> POINTS OF ITS AVERAGE CARD
        self.innings: dict[str, float] = {}                 # SPOT -> INNINGS A GAME OF ITS AVERAGE CARD
        self.going_rates: dict[str, GoingRate] = {}         # FOR EACH KIND OF CARD
        # WITHOUT FIELDING, A GOOD GLOVE WOULD ALWAYS LOOK OVERPAID
        if not card_runs.defense.is_kept:
            return
        cards = [card for card in card_runs.cards if self._qualifies(card)]
        points, innings, played = defaultdict(float), defaultdict(float), defaultdict(float)
        for card in cards:
            for spot, share in card.shares.items():
                points[spot] += share * card.pa * card.row['points']
                innings[spot] += share * card.pa * card.innings_per_game
                played[spot] += share * card.pa
        self.averages = {spot: points[spot] / played[spot] for spot in played}
        self.innings = {spot: innings[spot] / played[spot] for spot in played}
        for kind in ('hitter', *LeagueCardRuns.PITCHER_SPOTS):
            group = [card for card in cards if self._kind(card) == kind]
            if len(group) < self.MIN_CARDS:
                continue
            rate = GoingRate.fit(
                # THE CHARTS AND NOT THE RESULTS, SO ONE SEASON'S LUCK DOESN'T SET THE RATE
                runs=[card.rate(card.card_runs) for card in group],
                innings=[self._extra_innings(card) for card in group],
                points=[card.row['points'] - self._average(card, self.averages) for card in group],
                weights=[card.pa for card in group],
            )
            if rate:
                self.going_rates[kind] = rate

    def worth(self, card: CardSeason) -> Optional[int]:
        """What the card cost, plus or minus the runs its chart can't explain. Never above its cost for a card that did
        worse than its chart. None without enough playing time, a chart to compare with or a going rate."""
        rate = self.going_rates.get(self._kind(card))
        if rate is None or not self._qualifies(card) or not card.row.get('expected'):
            return None
        points = card.row['points'] + rate.per_run * card.rate(card.luck_runs)
        return max(round(points / 10) * 10, self.LOWEST)

    @property
    def per_run(self) -> dict[str, float]:
        """Points for each run over a full season, by kind of card."""
        return {kind: round(rate.per_run, 1) for kind, rate in self.going_rates.items()}

    def _qualifies(self, card: CardSeason) -> bool:
        return card.pa >= max(self.min_pa, 1)

    def _extra_innings(self, card: CardSeason) -> float:
        """Innings a game past the average card in its role."""
        return card.innings_per_game - self._average(card, self.innings)

    @staticmethod
    def _average(card: CardSeason, by_spot: dict[str, float]) -> float:
        return sum(share * by_spot[spot] for spot, share in card.shares.items())

    @staticmethod
    def _kind(card: CardSeason) -> str:
        return 'hitter' if card.is_hitter else card.spot
