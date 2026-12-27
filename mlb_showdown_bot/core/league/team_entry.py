"""Leagues without a draft (`roster_mode` 'bring'): each manager enters a team they built in the Team
Builder, checked against the league's rules, and the season starts from copies of those teams.

The same card may be on several teams. A CPU seat gets a roster the CPU drafter picks from the pool.
"""

import random
from collections import Counter
from typing import Optional

from ..card.team_builder.autofill import OFFENSE_POSITIONS
from ..card.team_builder.team import BULLPEN_ROLES, ROTATION_ROLES
from .card_pool import LeagueCardPool
from .draft import DraftCard, DraftConflict, DraftError, DraftRoster, LeagueDraft, LeagueDraftBot
from .settings import LeagueSettings


class LeagueTeamCheck:
    """Whether a Team Builder team fits a league's rules, and what's wrong with it if not."""

    SOURCE_LABELS = {'BOT': 'Showdown Bot', 'WOTC': 'WOTC'}
    MAX_NAMED_CARDS = 5

    def __init__(self, db, league: dict) -> None:
        self.db = db
        self.settings = LeagueSettings(**(league.get('settings') or {}))
        self.card_pool = LeagueCardPool.from_league(league)

    def roster_size_problem(self, count: int) -> Optional[str]:
        """The one check that doesn't need the roster itself."""
        size = self.settings.roster_size
        return None if count == size else f"Has {count} player{'' if count == 1 else 's'}, needs exactly {size}"

    def check(self, team: dict) -> tuple[Optional[float], list[str]]:
        """`(points, problems)` for a `get_team` row, priced the way the league prices a drafted roster.
        Points are None when a card couldn't be read from the league's card source."""
        slots = team.get('roster') or []
        problems = [problem for problem in [self.roster_size_problem(len(slots))] if problem]
        problems += self._shape_problems([str(slot['roster_position']).upper() for slot in slots])

        source = self.card_pool.source
        other_sources = sum(1 for slot in slots if slot['card_source'] != source)
        if other_sources:
            problems.append(f"{other_sources} card{' is' if other_sources == 1 else 's are'} not from the league's {self.SOURCE_LABELS[source]} card pool")
        rows = {row['release_card_id']: row for row in self.db.fetch_league_cards(
            self.card_pool, [slot['card_id'] for slot in slots if slot['card_source'] == source])}
        outside = [self._card_name(row) for row in rows.values() if not row['is_in_pool']]
        if outside:
            named = ', '.join(outside[:self.MAX_NAMED_CARDS])
            more = f" and {len(outside) - self.MAX_NAMED_CARDS} more" if len(outside) > self.MAX_NAMED_CARDS else ''
            problems.append(f"Outside the card pool: {named}{more}")
        if len(rows) < len(slots) - other_sources:
            problems.append("Some of its cards no longer exist")

        if len(rows) < len(slots):
            return None, problems
        points = DraftRoster(
            settings=self.settings,
            positions=[str(slot['roster_position']).upper() for slot in slots],
            cards=[DraftCard.from_row(rows[slot['card_id']]) for slot in slots],
        ).points
        if self.settings.hard_cap and points > self.settings.hard_cap:
            problems.append(f"Costs {round(points)} points, over the {self.settings.hard_cap}-point cap")
        return points, problems

    @staticmethod
    def _card_name(row: dict) -> str:
        return f"{row['name']} {row['year']}" if row.get('year') else row['name']

    def _shape_problems(self, positions: list[str]) -> list[str]:
        counts = Counter(positions)
        problems = []
        empty = [pos for pos in OFFENSE_POSITIONS if not counts[pos]]
        if empty:
            problems.append(f"No one at {', '.join(empty)}")
        starters = sum(counts[role] for role in ROTATION_ROLES)
        rotation = ROTATION_ROLES[:self.settings.num_starters]
        if starters != len(rotation) or any(not counts[role] for role in rotation):
            problems.append(f"Has {starters} starting pitcher{'' if starters == 1 else 's'}, needs exactly {len(rotation)}")
        bullpen = sum(counts[role] for role in BULLPEN_ROLES)
        if bullpen < self.settings.min_bullpen:
            problems.append(f"Has {bullpen} in the bullpen, needs at least {self.settings.min_bullpen}")
        if counts['BE'] < self.settings.min_bench:
            problems.append(f"Has {counts['BE']} on the bench, needs at least {self.settings.min_bench}")
        return problems


class LeagueTeamEntries:
    """The teams entered in one league for its next season."""

    def __init__(self, db, league: dict) -> None:
        self.db = db
        self.league = league
        self.settings = LeagueSettings(**(league.get('settings') or {}))
        self.team_check = LeagueTeamCheck(db, league)

    def options(self, user_id: str) -> list[dict]:
        """Every team `user_id` has built, with its points and what keeps it out of the league (nothing if
        it fits)."""
        options = []
        for summary in self.db.get_user_teams(user_id):
            size_problem = self.team_check.roster_size_problem(summary['roster_count'])
            if size_problem:  # NO NEED TO READ THE ROSTER
                options.append({'team_id': summary['team_id'], 'points': None, 'problems': [size_problem]})
                continue
            team = self.db.get_team(summary['team_id'], user_id)
            if team is not None:
                points, problems = self.team_check.check(team)
                options.append({'team_id': summary['team_id'], 'points': points, 'problems': problems})
        return options

    def enter(self, member: dict, team_id: str) -> None:
        """Enter `member`'s own team, replacing any they had in. Raises DraftError if it doesn't fit."""
        self._require_bring()
        team = self._own_team(member, team_id)
        if team is None:
            raise DraftError("That team isn't one of yours.")
        _, problems = self.team_check.check(team)
        if problems:
            raise DraftError(f"{team['name']} doesn't fit this league. {'. '.join(problems)}.")
        self.db.set_league_entry(member['member_id'], team_id)

    def _require_bring(self) -> None:
        if self.settings.is_draft:
            raise DraftError("This league drafts its teams.")

    def _own_team(self, member: dict, team_id: str) -> Optional[dict]:
        team = self.db.get_team(team_id, member['user_id'])
        return team if team and team.get('user_id') == member['user_id'] and team.get('source') != 'league' else None

    # MARK: Start

    def start(self, members: list[dict], season_number: int) -> str:
        """Create season `season_number` in `setup` with a copy of every entered team. Each is checked again,
        since it may have changed since it was entered. CPU teams take open seats as they do in a draft.
        Returns the season id."""
        self._require_bring()
        open_seats = LeagueDraft.open_cpu_seats(self.league, self.settings, members)
        entries = {entry['member_id']: entry['team_id'] for entry in self.db.get_league_entries(self.league['league_id'])}
        waiting = [m['display_name'] for m in members if m['member_id'] not in entries and not LeagueDraft.is_cpu_seat(m)]
        if waiting:
            raise DraftError(f"Still waiting on a team from {', '.join(waiting)}.")

        entered: dict[str, dict] = {}
        for member in members:
            if member['member_id'] not in entries:
                continue
            team = self._own_team(member, entries[member['member_id']])
            problems = ["That team no longer exists"] if team is None else self.team_check.check(team)[1]
            if problems:
                raise DraftError(f"{member['display_name']}'s team doesn't fit the league anymore. {'. '.join(problems)}.")
            entered[member['member_id']] = team

        seed = random.SystemRandom().getrandbits(62)
        cpu_rosters = self._cpu_rosters(len(members) + open_seats - len(entered), random.Random(seed))
        # ONLY ONCE NOTHING ELSE CAN STOP THE START, SO A FAILED ONE LEAVES THE SEATS OPEN
        cards = self._season_cards([slot for team in entered.values() for slot in team['roster']] + [slot for roster in cpu_rosters for slot in roster])
        if open_seats:
            members = members + LeagueDraft._add_cpu_members(
                self.db, self.league, members, open_seats, self.settings.team_count, random.Random(seed))

        teams = {}
        for member, identity in zip(members, self._identities(members, entered)):
            team = entered.get(member['member_id'])
            teams[member['member_id']] = {
                'user_id': member.get('user_id'),
                **identity,
                **LeagueDraft.team_rules(self.league, self.settings),
                'roster': team['roster'] if team else cpu_rosters.pop(),
                **({'lineups_from_team_id': team['team_id'], 'bullpen_order_custom': bool(team.get('bullpen_order_custom'))} if team else {}),
            }
        season_id = self.db.start_league_season(
            league_id=self.league['league_id'],
            season_number=season_number,
            status='setup',
            draft_slots={member['member_id']: slot for slot, member in enumerate(members)},
            teams=teams,
            seed=seed,
            cards=cards,
        )
        if season_id is None:
            raise DraftConflict(f"Season {season_number} has already started.")
        return season_id

    @staticmethod
    def _identities(members: list[dict], entered: dict[str, dict]) -> list[dict]:
        """Each team's name, abbreviation, colors and logo: its own if it was entered, else the ones a
        drafted team starts with."""
        identities = LeagueDraft._team_identities(members)
        for index, member in enumerate(members):
            team = entered.get(member['member_id'])
            if team:
                identities[index] = {key: team.get(key) for key in ('name', 'abbreviation', 'primary_color', 'secondary_color', 'logo_url')}
        abbreviations = LeagueDraft._unique_abbreviations([identity['abbreviation'] for identity in identities], max_letters=4)
        return [{**identity, 'abbreviation': abbreviation} for identity, abbreviation in zip(identities, abbreviations)]

    def _cpu_rosters(self, count: int, rng: random.Random) -> list[list[dict]]:
        """`count` full rosters from the card pool, no player on more than one of them."""
        if count == 0:
            return []
        card_pool = self.team_check.card_pool
        LeagueDraft.check_pool(self.db, card_pool, self.settings, count)
        pool = [DraftCard.from_row(row) for row in self.db.fetch_league_card_pool(None, card_pool)]
        bot = LeagueDraftBot(rng)
        rosters = [DraftRoster(settings=self.settings) for _ in range(count)]
        for _ in range(self.settings.roster_size):
            for roster in rosters:
                choice = bot.choose(roster, pool, team_count=count, pts_cap=self.settings.pts_cap)
                if choice is None:
                    raise DraftError("The card pool ran out of cards for the CPU teams. Widen it or shrink the rosters.")
                card, slot = choice
                roster.add(slot, card)
                pool = [other for other in pool if not other.is_same_card(card, one_card_per_player=True)]
        return [
            [{'card_id': card.release_card_id, 'card_source': card_pool.source, 'roster_position': position}
             for card, position in zip(roster.cards, roster.positions)]
            for roster in rosters
        ]

    def _season_cards(self, slots: list[dict]) -> dict[str, dict]:
        """card_id -> full card, frozen for the season so a later rebuild of the card doesn't change it."""
        cards = {card_id: card.as_json() for card_id, card in self.db.fetch_cards_for_roster_slots(slots).items()}
        if any(slot['card_id'] not in cards for slot in slots):
            raise DraftError("Some of these teams' cards couldn't be loaded. Try again.")
        needed = {slot['card_id'] for slot in slots}
        return {card_id: card for card_id, card in cards.items() if card_id in needed}
