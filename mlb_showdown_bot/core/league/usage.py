"""How a team used its starters, bullpen and bench over a season, read from its box scores."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from ..shared.player_position import PlayerType
from ..simulation.stats import StatCategory
from .player_lines import LeaguePlayerLines


@dataclass
class ReliefOuting:
    """A pitcher coming into a game someone else started."""

    day: int
    inning: float       # 6.33 IS ONE OUT INTO THE 6TH
    margin: int         # HIS TEAM'S LEAD AS HE CAME IN. NEGATIVE WHEN BEHIND
    is_estimated: bool  # THE SCORE WAS TAKEN FROM THE START OF THE INNING

    @classmethod
    def of(cls, game: dict, line: dict) -> 'ReliefOuting':
        inning, scored = line['entered_in_inning'], line.get('team_runs_at_entry')
        if scored is not None:
            return cls(game['day'], inning, scored - line['opp_runs_at_entry'], False)
        # SEASONS PLAYED BEFORE THE SCORE WAS KEPT. THE VISITORS HAVE ALREADY BATTED WHEN THEY TAKE THE FIELD
        mine, theirs = ('home_runs', 'away_runs') if game['is_home'] else ('away_runs', 'home_runs')
        last_batted = int(inning) - (1 if game['is_home'] else 0)
        innings = game['innings'] or []
        scored = sum(frame[mine] or 0 for frame in innings if frame['num'] <= last_batted)
        allowed = sum(frame[theirs] or 0 for frame in innings if frame['num'] < int(inning))
        return cls(game['day'], inning, scored - allowed, inning != int(inning))


@dataclass
class PitcherUsage:
    """One pitcher's work in one role. He can have a line as a starter and another as a reliever."""

    games: int = 0
    outs: int = 0
    earned_runs: int = 0
    decisions: Counter = field(default_factory=Counter)     # W, L, SV, BS
    start_outs: list[int] = field(default_factory=list)
    unfinished_starts: list[int] = field(default_factory=list)  # OUTS IN EACH START SOMEONE ELSE FINISHED
    outings: list[ReliefOuting] = field(default_factory=list)

    def add(self, line: dict) -> None:
        stats = line['stats']
        self.games += 1
        self.outs += stats['outs']
        self.earned_runs += stats['earned_runs']
        self.decisions.update(note.strip() for note in (stats.get('note') or '').strip('()').split(',') if note.strip())

    def as_dict(self) -> dict:
        return {
            'games': self.games,
            'innings': self.outs / 3,
            'innings_per_game': self.outs / 3 / self.games if self.games else None,
            'era': 27 * self.earned_runs / self.outs if self.outs else None,
            'wins': self.decisions['W'], 'losses': self.decisions['L'], 'saves': self.decisions['SV'], 'blown_saves': self.decisions['BS'],
        }


class LeagueTeamUsage:
    """`games` are `get_league_team_box_scores`', `player_rows` the team's `league_player_season` ones and `roster`
    `get_league_team_cards`', which has the cards that never played too."""

    CLOSE_MARGIN = 3
    BENCH, STARTER_ROLES = 'BE', ('SP', 'STARTER')
    # A ROSTER'S NAME FOR A SPOT -> THE BOX SCORE'S
    SPOTS = {'C': 'CA'}

    def __init__(self, games: list[dict], player_rows: list[dict], roster: list[dict]) -> None:
        self.games = games
        self.card_ips = {card['card_id']: card['ip'] for card in roster if card['ip']}
        played = {row['card_id'] for row in player_rows}
        rows = [*player_rows, *({**card, 'totals': {}} for card in roster if card['card_id'] not in played)]
        self.hitters = {row['card_id']: row for row in rows if row['player_type'] == PlayerType.HITTER.value}
        self.pitchers = {row['card_id']: row for row in rows if row['player_type'] == PlayerType.PITCHER.value}
        self.regulars = {  # CARD ID -> ITS SPOT
            card_id: self.SPOTS.get(row['roster_position'], row['roster_position'])
            for card_id, row in self.hitters.items() if row['roster_position'] and row['roster_position'] != self.BENCH
        }

    def payload(self) -> dict:
        starts, relief = defaultdict(PitcherUsage), defaultdict(PitcherUsage)
        for game in self.games:
            for line in game['pitching']:
                usage = (relief if line['order'] else starts)[line['id']]
                usage.add(line)
                if line['order']:
                    usage.outings.append(ReliefOuting.of(game, line))
                else:
                    usage.start_outs.append(line['stats']['outs'])
                    if len(game['pitching']) > 1:
                        usage.unfinished_starts.append(line['stats']['outs'])
        # ONE WHO NEVER GOT IN IS LISTED UNDER THE ROLE HE WAS ROSTERED FOR
        for card_id, row in self.pitchers.items():
            if card_id not in starts and card_id not in relief:
                (starts if (row['roster_position'] or '').startswith(self.STARTER_ROLES) else relief)[card_id]
        return {
            'games': len(self.games),
            'starters': self._starters(starts),
            'bullpen': self._bullpen(relief),
            'bench': self._bench(),
            'is_entry_score_estimated': any(outing.is_estimated for usage in relief.values() for outing in usage.outings),
        }

    # MARK: Pitchers

    def _starters(self, starts: dict[str, PitcherUsage]) -> list[dict]:
        rows = []
        for card_id, usage in starts.items():
            if card_id not in self.pitchers:
                continue
            card_ip = self.card_ips.get(card_id)
            rows.append({
                **LeaguePlayerLines.identity(self.pitchers[card_id]), **usage.as_dict(),
                'card_ip': card_ip,
                'short_starts': None if card_ip is None else sum(outs < card_ip * 3 for outs in usage.unfinished_starts),
                'long_starts': None if card_ip is None else sum(outs > card_ip * 3 for outs in usage.start_outs),
            })
        return sorted(rows, key=lambda row: (-row['games'], -row['innings']))

    def _bullpen(self, relief: dict[str, PitcherUsage]) -> list[dict]:
        total_outs = sum(usage.outs for usage in relief.values())
        rows = []
        for card_id, usage in relief.items():
            if card_id not in self.pitchers:
                continue
            days = {outing.day for outing in usage.outings}
            margins = [outing.margin for outing in usage.outings]
            rows.append({
                **LeaguePlayerLines.identity(self.pitchers[card_id]), **usage.as_dict(),
                'innings_share': round(usage.outs / total_outs, 3) if total_outs else 0,
                'entered': self._usual_innings([int(outing.inning) for outing in usage.outings]),
                'ahead': sum(margin > 0 for margin in margins),
                'tied': margins.count(0),
                'behind': sum(margin < 0 for margin in margins),
                'close': sum(abs(margin) <= self.CLOSE_MARGIN for margin in margins),
                'back_to_back': sum(day - 1 in days for day in days),
            })
        return sorted(rows, key=lambda row: (-row['games'], -row['innings']))

    @staticmethod
    def _usual_innings(innings: list[int]) -> list[int]:
        """First and last of the innings he came in for the middle half of his games. Empty if he never did."""
        ordered = sorted(innings)
        return [ordered[len(ordered) // 4], ordered[(3 * len(ordered) - 1) // 4]] if ordered else []

    # MARK: Bench

    def _bench(self) -> list[dict]:
        """The sim's managers never pinch hit or pinch run, so a bench card plays by starting on a regular's day off."""
        starts: dict[str, Counter] = defaultdict(Counter)
        rested: dict[str, Counter] = defaultdict(Counter)
        for game in self.games:
            lineup = {line['id']: line['position'] for line in game['batting'] if not line['is_substitute']}
            for card_id, spot in lineup.items():
                starts[card_id][spot] += 1
            for card_id, regular in self._fill_ins(lineup).items():
                rested[card_id][regular] += 1
        rows = []
        for card_id, row in self.hitters.items():
            if row['roster_position'] != self.BENCH:
                continue
            games = sum(starts[card_id].values())
            rows.append({
                **LeaguePlayerLines.identity(row),
                'games': games,
                'games_share': round(games / len(self.games), 3) if self.games else 0,
                'pa': int(row['totals'].get(StatCategory.PA.value, 0)),
                'ops': LeaguePlayerLines.stats(row).ops if games else None,
                'positions': [{'position': spot, 'games': count} for spot, count in starts[card_id].most_common()],
                'filled_in_for': [{'card_id': regular, 'name': self.hitters[regular]['name'], 'games': count} for regular, count in rested[card_id].most_common()],
            })
        return sorted(rows, key=lambda row: -row['games'])

    def _fill_ins(self, lineup: dict[str, str]) -> dict[str, str]:
        """Bench card -> the regular who sat for it. The one at its own spot if he did. Otherwise someone else moved
        over to cover, and it's whoever is left."""
        sat = {card_id: spot for card_id, spot in self.regulars.items() if card_id not in lineup}
        bench = {card_id: spot for card_id, spot in lineup.items() if card_id not in self.regulars}
        filled = {}
        for card_id, spot in bench.items():
            regular = next((other for other, his in sat.items() if his == spot), None)
            if regular:
                filled[card_id] = regular
                del sat[regular]
        return {**filled, **dict(zip((card_id for card_id in bench if card_id not in filled), sat))}
