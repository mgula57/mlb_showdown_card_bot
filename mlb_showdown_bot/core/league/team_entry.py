"""Leagues without a draft (`roster_mode` 'bring'): each manager enters a team they built in the Team
Builder, checked against the league's rules, and the season starts from copies of those teams.

Whether teams may share cards or players is the league's `team_overlap`. The commissioner can have a CPU seat play a
team they built, or a copy of anyone's public one. Any other CPU seat gets a roster the CPU drafter picks from the pool.
"""

import random
from dataclasses import replace
from collections import Counter, defaultdict
from typing import Iterable, Optional

from ..card.team_builder.autofill import OFFENSE_POSITIONS
from ..card.team_builder.team import BULLPEN_ROLES, ROTATION_ROLES
from .alignment import LeagueAlignment
from .commissioners import LeagueCommissioners
from .card_pool import LeagueCardPool
from .draft import DraftCard, DraftConflict, DraftError, DraftRoster, LeagueDraft, LeagueDraftBot
from .rules import LeagueRules
from .settings import LeagueSettings


class LeagueTeamCheck:
    """Whether a Team Builder team fits a league's rules, and what's wrong with it if not."""

    SOURCE_LABELS = {'BOT': 'Showdown Bot', 'WOTC': 'WOTC', 'RELEASE': 'release'}
    MAX_NAMED_CARDS = 5

    def __init__(self, db, league: dict) -> None:
        self.db = db
        self.settings = LeagueSettings(**(league.get('settings') or {}))
        self.card_pool = LeagueCardPool.from_league(league)
        self._cards_by_id: dict[str, Optional[dict]] = {}

    def load_cards(self, teams: Iterable[dict]) -> None:
        """Read the cards on all of `teams` at once, ahead of checking them one by one."""
        self.cards([slot for team in teams for slot in team.get('roster') or []])

    def cards(self, slots: list[dict]) -> list[dict]:
        """The league's version of each card on these roster slots, leaving out any from a card source it doesn't use."""
        card_ids = list(dict.fromkeys(slot['card_id'] for slot in slots if slot['card_source'] in self.card_pool.sources))
        unread = [card_id for card_id in card_ids if card_id not in self._cards_by_id]
        if unread:
            found = {row['release_card_id']: row for row in self.db.fetch_league_cards(self.card_pool, unread)}
            self._cards_by_id.update({card_id: found.get(card_id) for card_id in unread})
        return [row for row in (self._cards_by_id[card_id] for card_id in card_ids) if row]

    def roster_size_problem(self, count: int) -> Optional[str]:
        """The one check that doesn't need the roster itself."""
        size = self.settings.roster_size
        return None if count == size else f"Has {count} player{'' if count == 1 else 's'}, needs exactly {size}"

    def check(self, team: dict, allowed_teams: Optional[list[str]] = None) -> tuple[Optional[float], list[str]]:
        """`(points, problems)` for a `get_team` row, priced the way the league prices a drafted roster.
        `allowed_teams` is the team codes its cards may have, None for any. Points are None when a card couldn't
        be read from the league's card source."""
        slots = team.get('roster') or []
        problems = [problem for problem in [self.roster_size_problem(len(slots))] if problem]
        problems += self.shape_problems([str(slot['roster_position']).upper() for slot in slots])

        sources = self.card_pool.sources
        other_sources = sum(1 for slot in slots if slot['card_source'] not in sources)
        if other_sources:
            problems.append(f"{other_sources} card{' is' if other_sources == 1 else 's are'} not from the league's {' and '.join(self.SOURCE_LABELS[source] for source in sources)} card pool")
        rows = {row['release_card_id']: row for row in self.cards(slots)}
        outside = [self._card_name(row) for row in rows.values() if not row['is_in_pool']]
        if outside:
            problems.append(f"Outside the card pool: {self.name_list(outside)}")
        if allowed_teams is not None:
            wrong_team = [f"{self._card_name(row)} ({row.get('team')})" for row in rows.values() if row['is_in_pool'] and row.get('team') not in allowed_teams]
            if wrong_team:
                problems.append(f"This team can only use {'/'.join(allowed_teams)} cards: {self.name_list(wrong_team)}")
        problems += self._copied_card_problems(list(rows.values()))
        if self.settings.one_version_per_player:
            problems += self._repeated_player_problems(list(rows.values()))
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

    @classmethod
    def name_list(cls, names: list[str]) -> str:
        more = f" and {len(names) - cls.MAX_NAMED_CARDS} more" if len(names) > cls.MAX_NAMED_CARDS else ''
        return f"{', '.join(names[:cls.MAX_NAMED_CARDS])}{more}"

    @classmethod
    def _copied_card_problems(cls, rows: list[dict]) -> list[str]:
        """The same card twice: a Bot card and a release's copy of it, or copies from two editions."""
        by_card: dict[str, list[dict]] = defaultdict(list)
        for row in rows:
            by_card[row.get('source_card_id') or row['release_card_id']].append(row)
        # A BOT TWO-WAY CARD'S SIDES SHARE THEIR SOURCE, BUT AREN'T COPIES
        copied = [cls._card_name(cards[0]) for cards in by_card.values() if len(cards) > 1 and any(card.get('card_source') == 'RELEASE' for card in cards)]
        return [f"Has a card and a copy of it: {cls.name_list(copied)}"] if copied else []

    @classmethod
    def _repeated_player_problems(cls, rows: list[dict]) -> list[str]:
        by_player: dict[str, list[dict]] = defaultdict(list)
        for row in rows:
            if row.get('bref_id'):
                by_player[row['bref_id']].append(row)
        repeated, doubled = [], []
        for cards in by_player.values():
            seasons = sorted({str(card.get('year')) for card in cards})
            if len(seasons) > 1:
                repeated.append(f"{cards[0]['name']} ({', '.join(seasons)})")
            elif len({card['player_type'] for card in cards}) < len(cards):  # NOT HIS HITTING AND PITCHING CARDS
                doubled.append(cls._card_name(cards[0]))
        return [f"More than one {what} {', '.join(names)}" for what, names in (('season of', repeated), ('card of', doubled)) if names]

    def claims(self, slots: list[dict]) -> dict[tuple, str]:
        """What a roster keeps other teams from using under `team_overlap`, each with the name to show for it.
        A two-way player's hitting and pitching cards from one season are the same claim."""
        if self.settings.team_overlap == 'allowed':
            return {}
        by_player = self.settings.team_overlap == 'player'
        claims = {}
        for row in self.cards(slots):
            player = row.get('bref_id') or row['release_card_id']
            claims[(player,) if by_player else (player, str(row.get('year')))] = row['name'] if by_player else self._card_name(row)
        return claims

    def shape_problems(self, positions: list[str]) -> list[str]:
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

    OPEN_SEAT = {'slot_id': None, 'user_id': None}
    # MARKS A SEASON'S TEAM THAT CAME FROM AN ENTERED ONE, NOT A ROSTER THE CPU BUILT
    ENTERED_SOURCE = 'league_entry'

    def __init__(self, db, league: dict, actor_id: Optional[str] = None) -> None:
        """`actor_id` is the commissioner picking CPU teams, who can use their own private ones and gets the copies."""
        self.db = db
        self.league = league
        self.actor_id = actor_id
        self.settings = LeagueSettings(**(league.get('settings') or {}))
        self.team_check = LeagueTeamCheck(db, league)
        self.alignment = LeagueAlignment(self.settings)

    def options(self, league_slot: dict) -> list[dict]:
        """Every team the slot's manager has built, with its points and what keeps it from being entered for
        the slot (nothing if it fits)."""
        self._require_bring()
        options = []
        user_id = league_slot['user_id']
        taken = self._taken_by_others(league_slot)
        entered_elsewhere = self._entered_elsewhere(league_slot)
        summaries = self.db.get_user_teams(user_id)
        teams = self._load_teams([s['team_id'] for s in summaries if not self.team_check.roster_size_problem(s['roster_count'])])
        for summary in summaries:
            size_problem = self.team_check.roster_size_problem(summary['roster_count'])
            if size_problem:  # NO NEED TO READ THE ROSTER
                options.append({'team_id': summary['team_id'], 'points': None, 'problems': [size_problem]})
                continue
            team = teams.get(summary['team_id'])
            if team is not None:
                points, problems = self._check(team, league_slot)
                problems += self._taken_problems(team, taken, entered_elsewhere)
                options.append({'team_id': summary['team_id'], 'points': points, 'problems': problems})
        return options

    def enter(self, league_slot: dict, team_id: str) -> None:
        """Enter one of the slot manager's own teams for the slot, replacing any it had in. Raises DraftError if it doesn't fit."""
        self._require_bring()
        team = self._usable(league_slot, self._load_teams([team_id]).get(team_id))
        if team is None:
            raise DraftError("That team isn't one of yours.")
        _, problems = self._check(team, league_slot)
        problems += self._taken_problems(team, self._taken_by_others(league_slot), self._entered_elsewhere(league_slot))
        if problems:
            raise DraftError(f"{team['name']} doesn't fit this league. {'. '.join(problems)}.")
        self.db.set_league_entry(league_slot['slot_id'], team_id)

    def inherited_fields(self) -> Optional[dict]:
        """The `user_teams` columns of the copy a seat's new manager gets, so the Team Builder holds it to the league's
        rules. None for a league that drafts."""
        if self.settings.is_draft:
            return None
        sets_by_source = self.team_check.card_pool.sets_by_source
        return {
            **LeagueDraft.team_rules(self.league, self.settings),
            'allowed_card_sources': list(sets_by_source),
            'allowed_sets': sorted({showdown_set for sets in sets_by_source.values() for showdown_set in sets}),
            'allowed_sets_by_source': sets_by_source,
            'player_filters': {
                **self.team_check.card_pool.filters,
                **({'release_edition_id': self.team_check.card_pool.edition_ids} if 'RELEASE' in sets_by_source else {}),
            },
        }

    def _check(self, team: dict, league_slot: dict) -> tuple[Optional[float], list[str]]:
        points, problems = self.team_check.check(team, self.alignment.allowed_card_teams(league_slot))
        if self.settings.card_team_limit == 'club' and self.alignment.needs_club(league_slot):
            problems.append("Pick an MLB club first, since it decides which cards this team can use" if league_slot.get('user_id')
                            else "Its cards have to come from one MLB club that no other team here plays as")
        return points, problems

    # MARK: CPU teams

    def cpu_options(self, league_slots: list[dict], team_ids: list[str], league_slot: Optional[dict] = None) -> list[dict]:
        """Each of `team_ids` with its points and what keeps a CPU team from playing it, in `league_slot` or
        (None) an open seat."""
        self._require_bring()
        seat = league_slot or self.OPEN_SEAT
        taken, entered_elsewhere = self._taken_by_others(seat), self._entered_elsewhere(seat)
        teams = self._load_teams(team_ids)
        options = []
        for team_id in team_ids:
            _, points, problems = self._seat_cpu_team(seat, teams.get(team_id), league_slots, taken, entered_elsewhere)
            options.append({'team_id': team_id, 'points': points, 'problems': problems})
        return options

    def add_cpu_teams(self, league_slots: list[dict], team_ids: list[str]) -> list[dict]:
        """Give each of `team_ids` that fits an open seat of its own, run by the CPU. Returns the ones that didn't,
        as `{team_id, name, problems}`: two teams that each fit can still clash with each other."""
        self._require_bring()
        open_seats = self.settings.team_count - len(league_slots)
        if len(team_ids) > open_seats:
            raise DraftConflict(f"This league has {open_seats} open seat{'' if open_seats == 1 else 's'}, but you picked {len(team_ids)} teams.")
        taken, entered = self._taken_by_others(self.OPEN_SEAT), self._entered_elsewhere(self.OPEN_SEAT)
        teams = self._load_teams(team_ids)
        seats, skipped = [], []
        for team_id in team_ids:
            team = teams.get(team_id)
            seat, _, problems = self._seat_cpu_team(self.OPEN_SEAT, team, league_slots + seats, taken, entered)
            if problems:
                skipped.append({'team_id': team_id, 'name': team['name'] if self._usable(seat, team) else None, 'problems': problems})
                continue
            seats.append({**seat, 'slot_id': f'new-{team_id}', **self._cpu_entry(team)})
            entered.add(team_id)
            taken |= set(self.team_check.claims(team['roster']))
        if seats and self.db.add_league_slots(
            self.league['league_id'], [(None, self._cpu_name(teams[seat['team_id']])) for seat in seats],
            max_slots=self.settings.team_count, seats=seats,
        ) is None:
            raise DraftConflict("Someone just took a seat or a club, or the season already started. Refresh and try again.")
        return skipped

    def set_cpu_team(self, league_slots: list[dict], league_slot: dict, team_id: str) -> None:
        """Have a CPU team already in the league play `team_id` next season. Raises DraftError if it doesn't fit."""
        self._require_bring()
        team = self._load_teams([team_id]).get(team_id)
        seat, _, problems = self._seat_cpu_team(
            league_slot, team, league_slots, self._taken_by_others(league_slot), self._entered_elsewhere(league_slot))
        if problems:
            raise DraftError(f"That team doesn't fit this league. {'. '.join(problems)}.")
        if not self.db.set_league_cpu_team(self.league['league_id'], league_slot['slot_id'], self._cpu_name(team), {**seat, **self._cpu_entry(team)}):
            raise DraftConflict("That team just changed, or a season is under way. Refresh and try again.")

    def _seat_cpu_team(self, league_slot: dict, team: Optional[dict], league_slots: list[dict], taken: set[tuple],
                       entered_elsewhere: set[str]) -> tuple[dict, Optional[float], list[str]]:
        """`(slot, points, problems)` for the CPU playing `team`. When its cards all come from one franchise, the slot
        gets that club (if it's free) and card limit, whichever the league uses."""
        if self._usable(league_slot, team) is None:
            return league_slot, None, ["It was deleted or made private"]
        league_slot = dict(league_slot)
        home = self.alignment.home_club({card['team'] for card in self.team_check.cards(team['roster']) if card.get('team')})
        if home:
            others = {self.alignment.club_code(slot) for slot in league_slots if slot['slot_id'] != league_slot['slot_id']}
            if self.settings.is_mlb_schedule and home not in others:
                league_slot['mlb_club'] = home
            if self.settings.card_team_limit == 'custom':
                league_slot['card_teams'] = [home]
        points, problems = self._check(team, league_slot)
        return league_slot, points, problems + self._taken_problems(team, taken, entered_elsewhere)

    def _cpu_entry(self, team: dict) -> dict:
        """What to enter for a CPU seat: the commissioner's own team, or a copy of someone else's to be theirs."""
        owner = self.actor_id or self.league['commissioner_user_id']
        return {'team_id': team['team_id'], 'copy_for': None if team.get('user_id') == owner else owner}

    @staticmethod
    def _cpu_name(team: dict) -> str:
        """A CPU team goes by its team's name, cut to what a slot can hold."""
        return team['name'][:40].strip()

    # MARK: Repeats

    def _entered_elsewhere(self, league_slot: dict) -> set[str]:
        """Teams entered for other slots, and the ones CPU teams have copies of, so none is used twice."""
        others = [entry for entry in self.db.get_league_entries(self.league['league_id']) if entry['slot_id'] != league_slot['slot_id']]
        return {team_id for entry in others for team_id in (entry['team_id'], entry.get('copied_from_id')) if team_id}

    def _taken_by_others(self, league_slot: dict) -> set[tuple]:
        """Every claim held by the teams entered for other slots, as those teams are now."""
        if self.settings.team_overlap == 'allowed':
            return set()
        others = [slot for slot in self.db.get_league_entry_cards(self.league['league_id']) if slot['slot_id'] != league_slot['slot_id']]
        return set(self.team_check.claims(others))

    def _taken_problems(self, team: dict, taken: set[tuple], entered_elsewhere: set[str]) -> list[str]:
        if team['team_id'] in entered_elsewhere:
            return ["Already entered as another team in this league"]
        if not taken:
            return []
        return self._shared_problems(self.team_check.claims(team['roster']), taken)

    def _shared_problems(self, claims: dict[tuple, str], taken: set[tuple]) -> list[str]:
        shared = [name for claim, name in claims.items() if claim in taken]
        return [f"Already on another team: {self.team_check.name_list(shared)}"] if shared else []

    # MARK: Rechecking

    def recheck(self, league_slots: list[dict], slot_ids: Optional[set[str]] = None) -> dict[str, list[str]]:
        """Check the teams already entered (just `slot_ids`' ones, if given) against the league as it is now, and
        keep what's wrong with each on its entry. A team that no longer fits stays entered, but holds up the start."""
        entries = {entry['slot_id'] for entry in self.db.get_league_entries(self.league['league_id'])}
        checked = entries if slot_ids is None else entries & slot_ids
        if not checked:
            return {}
        _, problems = self._review(league_slots, checked)
        self.db.set_league_entry_problems({slot_id: problems.get(slot_id, []) for slot_id in checked})
        return problems

    def _review(self, league_slots: list[dict], slot_ids: Optional[set[str]] = None) -> tuple[dict[str, dict], dict[str, list[str]]]:
        """`(teams, problems)` by slot id for the teams entered (only looking for problems with `slot_ids`' ones,
        if given). Whoever entered first keeps a card two teams can't share."""
        slots = {slot['slot_id']: slot for slot in league_slots}
        teams: dict[str, dict] = {}
        problems: dict[str, list[str]] = {}
        taken: set[tuple] = set()
        entries = self.db.get_league_entries(self.league['league_id'])
        entered = self._load_teams([entry['team_id'] for entry in entries])
        for entry in entries:  # OLDEST FIRST
            slot = slots.get(entry['slot_id'])
            if slot is None:
                continue
            is_checked = slot_ids is None or slot['slot_id'] in slot_ids
            if not is_checked and self.settings.team_overlap == 'allowed':
                continue
            team = self._usable(slot, entered.get(entry['team_id']))
            if team is None:
                found = ["That team no longer exists" if slot.get('user_id') else "That team was deleted or made private"]
            else:
                teams[slot['slot_id']] = team
                claims = self.team_check.claims(team['roster'])
                found = [*(self._check(team, slot)[1] if is_checked else []), *self._shared_problems(claims, taken)]
                taken |= set(claims)
            if found and is_checked:
                problems[slot['slot_id']] = found
        return teams, problems

    def _require_bring(self) -> None:
        if self.settings.is_draft:
            raise DraftError("This league drafts its teams.")

    def _load_teams(self, team_ids: list[str]) -> dict[str, dict]:
        """These teams by id, with their cards ready to check."""
        teams = self.db.get_teams(team_ids)
        self.team_check.load_cards(teams.values())
        return teams

    def _usable(self, league_slot: dict, team: Optional[dict]) -> Optional[dict]:
        """`team`, if the slot may play it: one its manager built, or for a CPU slot, any public one, a copy made
        for a CPU team, or a commissioner's own (just `actor_id`'s, while they're picking)."""
        if team is None or team.get('source') == 'league':
            return None
        if league_slot.get('user_id'):
            return team if team.get('user_id') == league_slot['user_id'] else None
        owners = [self.actor_id] if self.actor_id else LeagueCommissioners(self.league).user_ids
        is_entered_copy = not self.actor_id and team.get('creation_source') == 'league_cpu'
        return team if team.get('is_public') or is_entered_copy or team.get('user_id') in owners else None

    # MARK: Start

    def start(self, league_slots: list[dict], season_number: int) -> str:
        """Create season `season_number` in `setup` with a copy of every entered team. Each is checked again,
        since it may have changed since it was entered. Teams nobody changed since last season carry over from it
        (`_carried_over`). CPU teams take open seats as they do in a draft.
        Returns the season id. The caller freezes its cards next (`LeagueSeasonCards`)."""
        self._require_bring()
        open_seats = LeagueDraft.open_cpu_seats(self.league, self.settings, league_slots)
        entries = {entry['slot_id']: entry['team_id'] for entry in self.db.get_league_entries(self.league['league_id'])}
        missing = Counter(m['display_name'] for m in league_slots if m['slot_id'] not in entries and not LeagueDraft.is_cpu_seat(m))
        waiting = [name if count == 1 else f"{name} ({count} teams)" for name, count in missing.items()]
        if waiting:
            raise DraftError(f"Still waiting on a team from {', '.join(waiting)}.")

        seed = random.SystemRandom().getrandbits(62)
        placements = self.alignment.place(league_slots, open_seats, random.Random(seed))
        entered, problems = self._review(league_slots)
        if problems:
            self.db.set_league_entry_problems(problems)
            names = {slot['slot_id']: slot['display_name'] for slot in league_slots}
            is_cpu = {slot['slot_id'] for slot in league_slots if not slot.get('user_id')}
            misfits = [names[slot_id] if slot_id in is_cpu else f"{entered[slot_id]['name']} ({names[slot_id]})" if slot_id in entered else f"{names[slot_id]}'s team" for slot_id in problems]
            if len(misfits) == 1:
                raise DraftError(f"{misfits[0]} doesn't fit the league anymore. {'. '.join(next(iter(problems.values())))}.")
            raise DraftError(f"{len(misfits)} teams don't fit the league anymore: {self.team_check.name_list(misfits)}.")

        carried = self._carried_over(league_slots, entered, season_number)
        kept_cpu = [team for slot_id, team in carried.items() if slot_id not in entered]
        claimed_players = {claim[0] for team in entered.values() for claim in self.team_check.claims(team['roster'])}
        claimed_players |= {row.get('bref_id') or row['release_card_id'] for team in kept_cpu for row in self.team_check.cards(team['roster'])}
        playing = {**entered, **carried}
        # EACH CPU TEAM'S CARD LIMIT, IN SLOT ORDER, WITH THE CLUB IT'S ABOUT TO GET
        cpu_limits = [
            self.alignment.allowed_card_teams({**slot, **placed})
            for slot, placed in zip(league_slots + [{}] * open_seats, placements) if slot.get('slot_id') not in playing
        ]
        cpu_rosters = self._cpu_rosters(cpu_limits, random.Random(seed), claimed_players)
        # ONLY ONCE NOTHING ELSE CAN STOP THE START, SO A FAILED ONE LEAVES THE SEATS OPEN
        if open_seats:
            league_slots = league_slots + LeagueDraft._add_cpu_slots(
                self.db, self.league, league_slots, open_seats, self.settings.team_count, random.Random(seed))

        self.db.place_league_slots({slot['slot_id']: placed for slot, placed in zip(league_slots, placements)})

        teams = {}
        remaining_rosters = iter(cpu_rosters)
        for league_slot, identity in zip(league_slots, self._identities(league_slots, playing)):
            team = playing.get(league_slot['slot_id'])
            teams[league_slot['slot_id']] = {
                'user_id': league_slot.get('user_id'),
                **identity,
                **LeagueDraft.team_rules(self.league, self.settings),
                'roster': team['roster'] if team else next(remaining_rosters),
                **({'creation_source': self.ENTERED_SOURCE} if league_slot['slot_id'] in entered else {}),
                **({'lineups_from_team_id': team['team_id'], 'bullpen_order_custom': bool(team.get('bullpen_order_custom'))} if team else {}),
            }
        season_id = self.db.start_league_season(
            league_id=self.league['league_id'],
            season_number=season_number,
            status='setup',
            draft_slots={league_slot['slot_id']: slot for slot, league_slot in enumerate(league_slots)},
            teams=teams,
            seed=seed,
            rules=LeagueRules.snapshot(self.league),
        )
        if season_id is None:
            raise DraftConflict(f"Season {season_number} has already started, or the rules just changed. Refresh and try again.")
        return season_id

    def _carried_over(self, league_slots: list[dict], entered: dict[str, dict], season_number: int) -> dict[str, dict]:
        """Last season's teams that play on, by slot id, with the names, positions and lineups they finished with: an
        entered team that hasn't been edited or swapped since that season started, and a roster the CPU built
        for a seat that still has none entered. One that no longer fits the league doesn't."""
        if season_number <= 1:
            return {}
        slots = {slot['slot_id']: slot for slot in league_slots}
        candidates = {}
        for last in self.db.get_league_carryovers(self.league['league_id'], season_number - 1):
            slot = slots.get(last['slot_id'])
            if slot is None:
                continue
            is_same_entry = last['slot_id'] in entered and last['is_entry_unchanged']
            is_same_cpu_build = not last['has_entry'] and not last['was_entered'] and LeagueDraft.is_cpu_seat(slot)
            if is_same_entry or is_same_cpu_build:
                candidates[last['slot_id']] = last
        teams = self._load_teams([last['team_id'] for last in candidates.values()])
        taken = {claim for team in entered.values() for claim in self.team_check.claims(team['roster'])}
        carried = {}
        for slot_id, last in candidates.items():
            team = teams.get(last['team_id'])
            if team is None or self._check(team, slots[slot_id])[1]:
                continue
            if slot_id not in entered:
                claims = self.team_check.claims(team['roster'])
                if self._shared_problems(claims, taken):
                    continue
                taken |= set(claims)
            carried[slot_id] = {**team, **(last['own_look'] or {})}
        return carried

    @staticmethod
    def _identities(league_slots: list[dict], entered: dict[str, dict]) -> list[dict]:
        """Each team's name, abbreviation, colors and logo: its own if it was entered, else the ones a
        drafted team starts with."""
        identities = LeagueDraft._team_identities(league_slots)
        for index, league_slot in enumerate(league_slots):
            team = entered.get(league_slot['slot_id'])
            if team:
                identities[index] = {key: team.get(key) for key in ('name', 'abbreviation', 'primary_color', 'secondary_color', 'logo_url')}
        abbreviations = LeagueDraft._unique_abbreviations([identity['abbreviation'] for identity in identities], max_letters=4)
        return [{**identity, 'abbreviation': abbreviation} for identity, abbreviation in zip(identities, abbreviations)]

    def _limited_pool(self, allowed_teams: Optional[tuple[str, ...]]) -> LeagueCardPool:
        """The league's card pool, narrowed to `allowed_teams`' cards."""
        card_pool = self.team_check.card_pool
        if allowed_teams is None:
            return card_pool
        league_teams = card_pool.filters.get('team')
        teams = [team for team in allowed_teams if not league_teams or team in league_teams]
        if not teams:
            raise DraftError(f"The card pool has no {'/'.join(allowed_teams)} cards for the CPU team limited to them.")
        return replace(card_pool, filters={**card_pool.filters, 'team': teams})

    def _cpu_rosters(self, limits: list[Optional[list[str]]], rng: random.Random, claimed_players: set[str]) -> list[list[dict]]:
        """A full roster from the card pool for each of `limits` (the team codes its cards may have, None for
        any), no player on more than one of them and none of `claimed_players`."""
        if not limits:
            return []
        card_pool = self.team_check.card_pool
        keys = [tuple(limit) if limit is not None else None for limit in limits]
        sharing = Counter(keys)
        if None in sharing:
            # NO PLAYER GOES ON TWO OF THEM
            LeagueDraft.check_pool(self.db, replace(card_pool, one_card_per_player=True), self.settings, sharing[None])
        pools = {
            key: [card for card in map(DraftCard.from_row, self.db.fetch_league_card_pool(None, self._limited_pool(key)))
                  if (card.player_id or card.release_card_id) not in claimed_players]
            for key in sharing
        }

        def without(card: DraftCard) -> dict[Optional[tuple[str, ...]], list[DraftCard]]:
            return {
                key: [other for other in pool if not other.is_same_card(card, one_card_per_player=True)]
                for key, pool in pools.items()
            }

        bot = LeagueDraftBot(rng)
        rosters = [DraftRoster(settings=self.settings) for _ in limits]
        for _ in range(self.settings.roster_size):
            for roster, key in zip(rosters, keys):
                choice = bot.choose(roster, pools[key], team_count=sharing[key], pts_cap=self.settings.pts_cap)
                if choice is None:
                    limit_note = f" limited to {'/'.join(key)}" if key else ''
                    raise DraftError(f"The card pool ran out of cards for a CPU team{limit_note}. Widen it or shrink the rosters.")
                card, slot = choice
                roster.add(slot, card)
                pools = without(card)
        # ANOTHER TEAM CAN TAKE THE BARGAINS ONE WAS COUNTING ON, SO A ROSTER MAY END UP A LITTLE OVER THE CAP
        for roster, key in zip(rosters, keys):
            while self.settings.pts_cap and roster.points > self.settings.pts_cap:
                card = bot.swap_for_cheaper(roster, pools[key], self.settings.pts_cap)
                if card is None:
                    raise DraftError("The CPU couldn't build a team under the points cap. Raise the cap or widen the card pool.")
                pools = without(card)
        for roster, key in zip(rosters, keys):
            problems = self.team_check.shape_problems(roster.positions)
            if problems:
                limit_note = f" limited to {'/'.join(key)}" if key else ''
                raise DraftError(f"The card pool can't fill a CPU team{limit_note}. {'. '.join(problems)}. Widen it or change the rosters.")
        return [
            [{'card_id': card.release_card_id, 'card_source': card.card_source, 'roster_position': position}
             for card, position in zip(roster.cards, roster.positions)]
            for roster in rosters
        ]
