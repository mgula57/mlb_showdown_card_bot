"""One team's season against the rest of its league: where it lost ground, whether its cards or its luck did it,
and what did better for about the same points."""

from collections import defaultdict
from typing import Optional

from .alignment import LeagueAlignment
from .card_pool import LeagueCardPool
from .card_runs import CardSeason, LeagueCardPoints, LeagueCardRuns
from .player_lines import LeaguePlayerLines
from .rules import LeagueRules
from .season import LeagueSeasonRunner
from .usage import LeagueTeamUsage


class LeagueTeamReport:
    """`payload` is everyone's to see; `ideas` is for whoever runs the team."""

    # OVER 162 GAMES, SCALED TO HOW MANY HAVE BEEN PLAYED
    NOTABLE_RUNS = 6.0
    PYTHAGOREAN_EXPONENT = 1.83
    MAX_IDEA_SPOTS, IDEAS_PER_SPOT = 3, 3
    IDEA_MIN_SHARE = 0.4            # HOW MUCH OF A CARD'S TIME HAS TO BE AT THE SPOT FOR IT TO BE AN IDEA THERE
    IDEA_MIN_PA = 200
    IDEA_POINTS_ROOM = 1.1
    IDEA_MIN_GAIN = 5.0             # RUNS OVER A FULL SEASON

    def __init__(self, season: dict, slot_id: str, team_rows: list[dict], player_rows: list[dict], games: list[dict], calendar: dict) -> None:
        """`team_rows` and `player_rows` cover the whole league; `games` are this team's final ones."""
        self.season = season
        self.player_rows = [row for row in player_rows if row['slot_id'] == slot_id]
        self.slot_id = slot_id
        self.calendar = calendar
        self.team = next(row for row in team_rows if row['slot_id'] == slot_id)
        self.teams = team_rows
        self.games = [game for game in games if game['round'] == 'REG']
        self.runs = LeagueCardRuns(player_rows, team_rows, int(calendar['year']))
        self.season_share = (self.team['wins'] + self.team['losses']) / 162
        self.points = LeagueCardPoints(self.runs, self.season_share)
        self.cards = [card for card in self.runs.cards if card.row['slot_id'] == slot_id]

    # MARK: Report

    def payload(self) -> dict:
        return {
            'season_number': self.season['season_number'],
            'team': self.team,
            'team_count': len(self.teams),
            'record': self._record(),
            'spots': self._spots(),
            'defense': self._defense(),
            'points_per_run': self.points.per_run,
            'cards': [self._card(card) for card in sorted(self.cards, key=lambda card: card.runs)],
        }

    def usage(self, box_scores: list[dict], roster: list[dict]) -> dict:
        return LeagueTeamUsage(box_scores, self.player_rows, roster).payload()

    def _record(self) -> dict:
        key, team = self.team['team_key'], self.team
        winning = {row['team_key'] for row in self.teams if row['wins'] > row['losses']}
        splits = {name: [0, 0] for name in ('home', 'road', 'one_run', 'winning_teams')}
        months: dict[tuple[int, int], list[int]] = {}
        for game in self.games:
            is_home = game['home_key'] == key
            scored, allowed = (game['home_score'], game['away_score']) if is_home else (game['away_score'], game['home_score'])
            is_loss = scored < allowed
            when = [splits['home' if is_home else 'road'], months.setdefault(LeagueSeasonRunner._month(self.calendar, game['day']), [0, 0])]
            if abs(scored - allowed) == 1:
                when.append(splits['one_run'])
            if (game['away_key'] if is_home else game['home_key']) in winning:
                when.append(splits['winning_teams'])
            for split in when:
                split[is_loss] += 1
        scored, allowed = (max(team[column], 1) ** self.PYTHAGOREAN_EXPONENT for column in ('runs_scored', 'runs_allowed'))
        return {
            'expected_wins': round((team['wins'] + team['losses']) * scored / (scored + allowed)),
            'runs_scored_rank': 1 + sum(row['runs_scored'] > team['runs_scored'] for row in self.teams),
            'runs_allowed_rank': 1 + sum(row['runs_allowed'] < team['runs_allowed'] for row in self.teams),
            'splits': {name: {'wins': wins, 'losses': losses} for name, (wins, losses) in splits.items()},
            'months': [{'month': month, 'wins': wins, 'losses': losses} for (_, month), (wins, losses) in sorted(months.items())],
        }

    def _spots(self) -> list[dict]:
        """Each lineup position, the rotation and the bullpen against every other team's, worst first."""
        runs, card_runs, points = (defaultdict(lambda: defaultdict(float)) for _ in range(3))
        for card in self.runs.cards:
            for spot, share in card.shares.items():
                slot = card.row['slot_id']
                runs[spot][slot] += share * card.runs
                card_runs[spot][slot] += share * card.card_runs
                points[spot][slot] += share * card.row['points']
        spots = []
        for spot in [*LeagueCardRuns.HITTER_SPOTS, *LeagueCardRuns.PITCHER_SPOTS]:
            if self.slot_id not in runs[spot]:
                continue
            mine, my_points = runs[spot][self.slot_id], points[spot][self.slot_id]
            spots.append({
                'spot': spot,
                'runs': round(mine, 1),
                'card_runs': round(card_runs[spot][self.slot_id], 1),
                'luck_runs': round(mine - card_runs[spot][self.slot_id], 1),
                'rank': 1 + sum(value > mine for value in runs[spot].values()),
                'points': round(my_points),
                'points_rank': 1 + sum(round(value) > round(my_points) for value in points[spot].values()),
                'verdict': self._verdict(mine, card_runs[spot][self.slot_id]),
                'players': self._spot_players(spot),
            })
        return sorted(spots, key=lambda spot: spot['runs'])

    def _spot_players(self, spot: str) -> list[dict]:
        """Who this team used at a spot, most playing time there first. `share` is of the team's, and their runs add up to the spot's."""
        played = sorted(((card, card.shares[spot] * card.pa) for card in self.cards if card.shares.get(spot)), key=lambda entry: entry[1], reverse=True)
        total = sum(pa for _, pa in played)
        return [{
            'card_id': card.row['card_id'],
            'name': card.row['name'],
            'card_year': card.row['card_year'],
            'share': round(pa / total, 3) if total else 0,
            'runs': round(card.shares[spot] * card.runs, 1),
        } for card, pa in played]

    def _defense(self) -> Optional[list[dict]]:
        """The catcher's arm, the infield and the outfield. None for a season played before fielding was kept."""
        defense = self.runs.defense
        if not defense.is_kept:
            return None
        rows = []
        for group, lines in defense.lines.items():
            mine, league = lines[self.slot_id], defense.league[group]
            if not league.chances:
                continue
            saved, by_rating = defense.saved(group, self.slot_id), defense.saved_by_rating(group, self.slot_id)
            rows.append({
                'group': group.value,
                'runs': round(saved, 1),
                'card_runs': round(by_rating, 1),
                'luck_runs': round(saved - by_rating, 1),
                'rank': 1 + sum(defense.saved(group, slot_id) > saved for slot_id in lines),
                'verdict': self._verdict(saved, by_rating),
                'rating': round(mine.average_rating, 1),
                'league_rating': round(league.average_rating, 1),
                'chances': mine.chances,
                'attempts': mine.attempts,
                'outs': mine.outs,
                'league_attempts': round(mine.chances * league.attempts / league.chances),
                'league_out_rate': round(league.outs / max(league.attempts, 1), 3),
            })
        return rows

    def _verdict(self, runs: float, card_runs: float) -> str:
        """Whether a result was good or bad, and which had more to do with it."""
        if abs(runs) < self.NOTABLE_RUNS * self.season_share:
            return 'even'
        cause = 'card' if abs(card_runs) >= abs(runs - card_runs) and (card_runs > 0) == (runs > 0) else 'luck'
        return f"{'good' if runs > 0 else 'bad'}_{cause}"

    def _card(self, card: CardSeason) -> dict:
        row = card.row
        return {
            **LeaguePlayerLines.identity(row),
            'spots': sorted(card.shares, key=card.shares.get, reverse=True),
            'stats': LeaguePlayerLines.values(card.stats, self.runs.league[card.stats.player_type], self.runs.weights),
            'ops': card.stats.ops,
            'expected_ops': self.runs.expected_ops(card),
            'runs': round(card.runs, 1),
            'card_runs': round(card.card_runs, 1),
            'luck_runs': round(card.luck_runs, 1),
            'fielding_runs': round(card.fielding_runs, 1) if card.is_hitter and self.runs.defense.is_kept else None,
            'sim_points': self.points.worth(card),
            'verdict': self._verdict(card.runs, card.card_runs),
        }

    # MARK: Ideas

    def ideas(self, db, league: dict, league_slot: dict) -> list[dict]:
        """For the spots this team's cards were worst at, other teams' cards that did better there for about the
        same points, as long as the team could use them next season. `league` has the rules that season plays by."""
        rules = LeagueRules.of(league)
        allowed_teams = LeagueAlignment(rules.settings).allowed_card_teams(league_slot)
        weak = sorted((spot for spot in self._spots() if spot['card_runs'] < -self.NOTABLE_RUNS * self.season_share), key=lambda spot: spot['card_runs'])
        candidates = {}
        for spot in weak:
            current = min((card for card in self.cards if card.shares.get(spot['spot'], 0) >= self.IDEA_MIN_SHARE and card.pa >= self._idea_min_pa),
                          key=lambda card: card.card_runs, default=None)
            if current is not None and current.card_runs < 0:
                candidates[spot['spot']] = (current, self._better_cards(spot['spot'], current))
        ids = list({card.row['card_id'] for _, cards in candidates.values() for card in cards})
        usable = {
            row['release_card_id'] for row in db.fetch_league_cards(LeagueCardPool.from_league(league), ids)
            if row['is_in_pool'] and (allowed_teams is None or row.get('team') in allowed_teams)
        }
        ideas = []
        for spot, (current, cards) in candidates.items():
            picks = [card for card in cards if card.row['card_id'] in usable][:self.IDEAS_PER_SPOT]
            if picks:
                ideas.append({'spot': spot, 'current': self._idea(current), 'cards': [self._idea(card) for card in picks]})
        return ideas[:self.MAX_IDEA_SPOTS]

    @property
    def _idea_min_pa(self) -> float:
        return self.IDEA_MIN_PA * self.season_share

    def _better_cards(self, spot: str, current: CardSeason) -> list[CardSeason]:
        """Cards at `spot` whose chart and results both beat `current`'s without costing much more, best chart first."""
        mine = {card.row['player_id'] for card in self.cards}
        best: dict[str, CardSeason] = {}
        for card in self.runs.cards:
            if (card.row['player_id'] in mine or card.shares.get(spot, 0) < self.IDEA_MIN_SHARE or card.pa < self._idea_min_pa
                    or card.row['points'] > current.row['points'] * self.IDEA_POINTS_ROOM
                    or card.rate(card.card_runs) < current.rate(current.card_runs) + self.IDEA_MIN_GAIN
                    or card.rate(card.runs) <= current.rate(current.runs)):
                continue
            known = best.get(card.row['card_id'])
            if known is None or card.pa > known.pa:  # SEVERAL TEAMS CAN HAVE THE SAME CARD
                best[card.row['card_id']] = card
        return sorted(best.values(), key=lambda card: card.rate(card.card_runs), reverse=True)

    def _idea(self, card: CardSeason) -> dict:
        return {**self._card(card), 'team_key': next(row['team_key'] for row in self.teams if row['slot_id'] == card.row['slot_id'])}
