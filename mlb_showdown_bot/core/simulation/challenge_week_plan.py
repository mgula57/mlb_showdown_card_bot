"""A week of Team Challenges authored as one JSON file, checked before anything is written.

`ChallengeWeekPlan` holds the templates; `ChallengeChecker` answers "can someone actually draft
this?" (rules valid, club and target real, every roster bucket fillable, required players eligible
and affordable, autofill lands a legal roster under the cap) in every set users can play in.
Driven by `showdown_bot challenges check` / `create-week` - see CHALLENGES.md.
"""

import itertools
import random
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from ..card.sets import Set
from ..card.team_builder.autofill import BUCKET_QUERY_FILTERS, OFFENSE_POSITIONS, _pos_matches, autofill_team, fetch_stratified_candidates
from ..card.team_builder.player_filters import ROSTER_RULE_KEYS, TEAM_DEFENSE_MAX_KEYS, PlayerFilterSet
from ..card.team_builder.team import CardSource, Team, TeamRosterSlot
from ..database.postgres_db import PostgresDB
from .challenge_generator import (
    ERA_LOCK_YEARS_KEY, MIN_ROSTER_SIZE, REQUIRED_PLAYERS_KEY, BeatTarget, ChallengeCategory, ChallengeError,
    ChallengeGenerator, GoalType, InstanceResult, build_goal_value, validate_player_filters, validate_year_pool,
)

# The fields a team's roster is re-checked on at launch (`PostgresDB._TEAM_BASE_SELECT`). A filter on
# any other column works in the card picker but then rejects every team, so it's an authoring error.
_ROSTER_CHECKED_FIELDS = {
    'year', 'team', 'hand', 'organization', 'league', 'points', 'command', 'outs', 'speed', 'player_type',
    'fielding', 'fielding_if', 'fielding_of', 'fielding_ca',
}
_CLUB_ABBR = re.compile(r'^(?!ANY$)[A-Z0-9]{2,4}$')
_SCOPES = ('_hitters', '_pitchers', '_catchers')


class ChallengeTemplateSpec(BaseModel):
    """One template to create, in the same terms as `challenges create-template`."""
    slug: str
    title: str
    description: str
    category: ChallengeCategory
    goal_type: GoalType
    min_wins: Optional[int] = None
    beat_team_abbr: Optional[str] = None
    pts_limit: Optional[int] = None
    roster_size: int = Field(default=25, ge=MIN_ROSTER_SIZE)
    year: int
    replaces_abbr: str
    player_filters: dict

    @field_validator('replaces_abbr')
    @classmethod
    def _one_club(cls, abbr: str) -> str:
        abbr = abbr.strip().upper()
        if not _CLUB_ABBR.match(abbr):
            raise ValueError(f"'{abbr}' must be one club's abbreviation: a pool could pick different clubs in dev and prod")
        return abbr

    @field_validator('player_filters')
    @classmethod
    def _filters_enforceable(cls, filters: dict) -> dict:
        try:
            validate_player_filters(filters)
        except ChallengeError as exc:
            raise ValueError(str(exc))
        checked: dict = {}
        for key, value in filters.items():
            if key in TEAM_DEFENSE_MAX_KEYS:
                raise ValueError(f"'{key}' isn't checked at launch, so teams over it could still play")
            # Launch only checks a membership rule written as a list; the card picker accepts both
            is_scalar_membership = not key.startswith(('min_', 'max_')) and key != ERA_LOCK_YEARS_KEY and not isinstance(value, list)
            checked[key] = [value] if is_scalar_membership and value is not None else value
            if key in ROSTER_RULE_KEYS or key == ERA_LOCK_YEARS_KEY:
                continue
            base = next((key.removesuffix(scope) for scope in _SCOPES if key.endswith(scope)), key)
            base = base.removeprefix('min_').removeprefix('max_')
            if base not in _ROSTER_CHECKED_FIELDS and not base.startswith('chart_'):
                raise ValueError(f"'{key}' can't be checked on a saved roster, so no team could launch the challenge")
        return checked

    @model_validator(mode='after')
    def _goal_complete(self) -> 'ChallengeTemplateSpec':
        try:
            validate_year_pool(str(self.year))
            build_goal_value(self.goal_type, self.min_wins, self.beat_team_abbr)
        except ChallengeError as exc:
            raise ValueError(str(exc))
        return self

    @property
    def template(self) -> dict:
        """`create_challenge_template` kwargs. The year and club are pinned, so the instance made
        in dev and the one made later in prod are the same challenge."""
        return dict(
            slug=self.slug, title=self.title, description=self.description, goal_type=self.goal_type.value,
            goal_value=build_goal_value(self.goal_type, self.min_wins, self.beat_team_abbr), pts_limit=self.pts_limit,
            year_pool=str(self.year), replaces_pool=self.replaces_abbr, player_filters=self.player_filters,
            category=self.category.value, roster_size=self.roster_size,
        )

    @property
    def instance_filters(self) -> dict:
        """`player_filters` as the live instance stores them, with `era_lock_years` made real years."""
        return ChallengeGenerator.resolve_player_filters(self.template, self.year) or {}

    @property
    def card_filters(self) -> dict:
        """The per-card part of `instance_filters` (no required players / team defense totals)."""
        return {k: v for k, v in self.instance_filters.items() if k not in ROSTER_RULE_KEYS}

    def create(self, db: PostgresDB) -> InstanceResult:
        """Create the template and its live instance."""
        template_id = db.create_challenge_template(**self.template)
        result = ChallengeGenerator(db).create_instance({**self.template, 'template_id': template_id})
        if result is None:
            raise ChallengeError(f"No valid year/club combo for '{self.slug}'", status=422)
        return result


class ChallengeWeekPlan(BaseModel):
    challenges: list[ChallengeTemplateSpec] = Field(min_length=1)

    @model_validator(mode='after')
    def _unique_slugs(self) -> 'ChallengeWeekPlan':
        repeats = [slug for slug, count in Counter(c.slug for c in self.challenges).items() if count > 1]
        if repeats:
            raise ValueError(f"Repeated slug(s): {', '.join(repeats)}")
        return self

    @classmethod
    def load(cls, path: Path) -> 'ChallengeWeekPlan':
        return cls.model_validate_json(Path(path).read_text())


@dataclass
class SetCheck:
    """How one challenge drafts in one Showdown set."""
    showdown_set: str
    pool: dict[str, int]
    drafts: int = 0
    attempts: int = 0
    problems: list[str] = field(default_factory=list)
    sample_roster: list[dict] = field(default_factory=list)


class _PoolSampler:
    """`PostgresDB.fetch_card_sample_by_price_band` over cards already in hand: first matching
    points band, random within it."""

    def __init__(self, cards: list[dict]) -> None:
        self.cards = cards

    def fetch_card_sample_by_price_band(self, filters: dict, bands: list[tuple[int, int, int]], **_) -> list[dict]:
        player_types, positions = filters.get('player_type'), filters.get('positions')
        by_band: list[list[dict]] = [[] for _ in bands]
        for card in self.cards:
            if player_types and card.get('player_type') not in player_types:
                continue
            if positions and not set(positions) & set(card.get('positions_list') or []):
                continue
            band = next((i for i, (low, high, _) in enumerate(bands) if low <= card['points'] <= high), None)
            if band is not None:
                by_band[band].append(card)
        return [dict(card) for cards, (_, _, limit) in zip(by_band, bands) for card in random.sample(cards, min(limit, len(cards)))]


class ChallengeChecker:
    """Drafts each challenge the way the app does: real card pool, real autofill."""

    # The Autofill panel's default split and presets (`AUTOFILL_PRESETS` in frontend/src/api/userTeams.ts)
    DISTRIBUTIONS = (
        {'offense': 0.52, 'rotation': 0.28, 'bullpen': 0.19, 'bench': 0.01},
        {'offense': 0.42, 'rotation': 0.38, 'bullpen': 0.18, 'bench': 0.02},
        {'offense': 0.57, 'rotation': 0.25, 'bullpen': 0.17, 'bench': 0.01},
        {'offense': 0.47, 'rotation': 0.25, 'bullpen': 0.27, 'bench': 0.01},
    )
    # Mirrors the challenge "New Team" payload in the frontend's TeamBuilder.tsx / newTeam.ts
    NEW_TEAM_SETTINGS = {'num_starters': 5, 'min_bench': 3, 'min_bullpen': 5, 'bench_pts_multiplier': 0.2}
    # A pool of exactly one card per slot is a forced roster, not a draft
    MIN_CHOICES_PER_SLOT = 3
    # Autofill needs a budget. Without a cap any budget is legal, so one that drafts is enough
    UNCAPPED_TARGETS = (5000, 7500, 10000)
    _PAGE_SIZE = 5000  # The most `fetch_card_list` returns at once
    _PARALLEL_FETCHES = 4

    def __init__(self, db: PostgresDB) -> None:
        self.db = db

    def target_problems(self, spec: ChallengeTemplateSpec) -> list[str]:
        """Problems with the season/club the challenge resolves to."""
        target = ChallengeGenerator(self.db).resolve_target(spec.template)
        if target is None:
            return [f"{spec.replaces_abbr} isn't a playable club in {spec.year} for this goal"]
        clubs = {club.abbreviation for club in target[2].clubs}
        dynamic = {t.value for t in BeatTarget}
        goal_target = (spec.template['goal_value'] or {}).get('target_abbr')
        if goal_target and goal_target not in clubs | dynamic:
            return [f"{goal_target} did not play in {spec.year}"]
        return []

    def check(self, spec: ChallengeTemplateSpec, sets: list[str]) -> list[SetCheck]:
        """One result per set. Pools are fetched together, since each is a separate slow lookup."""
        if getattr(self.db, 'parallel_reads', False):
            with ThreadPoolExecutor(self._PARALLEL_FETCHES) as executor:
                pools = list(executor.map(lambda showdown_set: self._fetch_pool(spec, showdown_set), sets))
        else:
            pools = [self._fetch_pool(spec, showdown_set) for showdown_set in sets]
        return [self._check_set(spec, showdown_set, cards) for showdown_set, cards in zip(sets, pools)]

    def _fetch_pool(self, spec: ChallengeTemplateSpec, showdown_set: str) -> list[dict]:
        cards: list[dict] = []
        for page in itertools.count(1):
            batch = self.db.fetch_card_list(filters={**spec.card_filters, 'showdown_set': showdown_set, 'limit': self._PAGE_SIZE, 'page': page})
            cards += batch
            if len(batch) < self._PAGE_SIZE:
                break
        return [card for card in cards if PlayerFilterSet(filters=spec.card_filters).matches(card)]

    def _check_set(self, spec: ChallengeTemplateSpec, showdown_set: str, cards: list[dict]) -> SetCheck:
        rules = PlayerFilterSet(filters=spec.instance_filters)
        check = SetCheck(showdown_set=showdown_set, pool=self._pool_counts(cards))
        slots = {position: 1 for position in OFFENSE_POSITIONS} | {'SP': 5, 'RP': 5}
        for position, needed in slots.items():
            if check.pool[position] < needed * self.MIN_CHOICES_PER_SLOT:
                check.problems.append(f"only {check.pool[position]} players for {needed} {position} slot(s)")
        required = self._required_cards(spec, cards, showdown_set, check)
        if check.problems:
            return check

        by_id = {card['card_id']: card for card in cards}
        failures: list[str] = []
        budgets = (None,) if spec.pts_limit else self.UNCAPPED_TARGETS
        for distribution, budget in itertools.product(self.DISTRIBUTIONS, budgets):
            check.attempts += 1
            # Resampled per draft, as the app does per click
            candidates = {
                bucket: fetch_stratified_candidates(_PoolSampler(cards), bucket_filters, {}, ['BOT'], columns=None)
                for bucket, bucket_filters in BUCKET_QUERY_FILTERS.items()
            }
            result = autofill_team(
                team=self._starting_team(spec, required), candidates_by_bucket=candidates, pts_distribution=distribution,
                pitching_strategy=None, hitting_strategy=None, pts_target=budget,
                existing_card_points={card['card_id']: card['points'] for _, card in required},
                defense_minimums=rules.team_defense_minimums(),
                existing_defense=PlayerFilterSet.team_defense_totals(self._roster_rows(required)),
            )
            if isinstance(result, tuple):
                failures.append(f"autofill failed: {result[1]}")
                continue
            roster = self._roster_rows([(slot['roster_position'], by_id[slot['card_id']]) for slot in result['roster']])
            problems = self._roster_problems(spec, rules, roster)
            if problems:
                failures += problems
            else:
                check.drafts += 1
                check.sample_roster = check.sample_roster or roster
        # Autofill missing one split is normal in the app too; missing all of them isn't
        if check.drafts == 0:
            check.problems += dict.fromkeys(failures)
        return check

    @staticmethod
    def _pool_counts(cards: list[dict]) -> dict[str, int]:
        """Eligible players per roster slot, by the positions their cards are rated at."""
        hitters = [card for card in cards if card.get('player_type') == 'HITTER']
        counts = {position: sum(_pos_matches(card, position) for card in hitters) for position in OFFENSE_POSITIONS}
        for slot, positions in {'SP': {'STARTER'}, 'RP': {'RELIEVER', 'CLOSER'}}.items():
            counts[slot] = sum(1 for card in cards if positions & set(card.get('positions_list') or []))
        return counts

    @staticmethod
    def _required_cards(spec: ChallengeTemplateSpec, cards: list[dict], showdown_set: str, check: SetCheck) -> list[tuple[str, dict]]:
        by_id = {card['card_id']: card for card in cards}
        required: list[tuple[str, dict]] = []
        for entry in spec.player_filters.get(REQUIRED_PLAYERS_KEY) or []:
            card = by_id.get(f"{spec.year}-{entry['bref_id']}-{showdown_set}")
            if card is None:
                check.problems.append(f"required player {entry.get('name') or entry['bref_id']} isn't eligible under the challenge's own rules")
            else:
                required.append((entry['position'], card))
        return required

    @staticmethod
    def _starting_team(spec: ChallengeTemplateSpec, required: list[tuple[str, dict]]) -> Team:
        """The team a challenge's "New Team" button creates, required players already placed."""
        roster = [TeamRosterSlot(card_id=card['card_id'], card_source=CardSource.BOT, roster_position=position) for position, card in required]
        lineups = [{'slots': [
            {'card_id': slot.card_id, 'card_source': slot.card_source, 'field_position': slot.roster_position, 'batting_order': order}
            for order, slot in enumerate(roster, start=1)
        ]}] if roster else []
        return Team(
            name=spec.title, abbreviation=spec.replaces_abbr, pts_limit=spec.pts_limit, roster_size=spec.roster_size,
            roster=roster, lineups=lineups, **ChallengeChecker.NEW_TEAM_SETTINGS,
        )

    @staticmethod
    def _roster_rows(slots: list[tuple[str, dict]]) -> list[dict]:
        return [{**card, 'roster_position': position} for position, card in slots]

    @staticmethod
    def _roster_problems(spec: ChallengeTemplateSpec, rules: PlayerFilterSet, roster: list[dict]) -> list[str]:
        """The launch-time checks from `start_season_sim`, minus the ones about team ownership."""
        problems = []
        total = ChallengeChecker.roster_cost(roster)
        if spec.pts_limit is not None and total > spec.pts_limit:
            problems.append(f"drafted roster costs {total}, over the {spec.pts_limit} cap")
        if len(roster) < spec.roster_size:
            problems.append(f"drafted roster has {len(roster)} players, under {spec.roster_size}")
        problems += [reason for card in roster if card['roster_position'] != 'BE' and (reason := rules.ineligible_reason(card))]
        problems += [f"missing {name}" for name in rules.missing_required_players(roster)]
        return problems + rules.team_defense_shortfalls(roster)

    @classmethod
    def roster_cost(cls, roster: list[dict]) -> int:
        """Full price, bench discounted - what `start_season_sim` compares with the cap."""
        bench_rate = cls.NEW_TEAM_SETTINGS['bench_pts_multiplier']
        return round(sum(card['points'] * (bench_rate if card['roster_position'] == 'BE' else 1) for card in roster))

    @staticmethod
    def playable_sets() -> list[str]:
        return [s.value for s in Set]
