"""A league's teams at a glance, for the tiles in the Members tab: what each costs, where its points go and its best cards."""

from collections import defaultdict
from typing import Optional

from ..card.team_builder.team import BULLPEN_ROLES, ROTATION_ROLES
from .card_pool import LeagueCardPool
from .draft import DraftCard, DraftRoster
from .settings import LeagueSettings


class LeagueTeamPreviews:
    """Previews of teams in one league, priced the way the league prices them."""

    TOP_CARDS = 3

    def __init__(self, db, league: dict) -> None:
        self.db = db
        self.settings = LeagueSettings(**(league.get('settings') or {}))
        self.card_pool = LeagueCardPool.from_league(league)

    def for_teams(self, team_ids: list[str]) -> list[dict]:
        """`{team_id, is_full, points, points_by_group, top_cards}` for each team. Each top card has the `thumbnail_path`
        of its image, None until it has one (`LiveCardImages.thumbnail_path`)."""
        slots_by_team: dict[str, list[dict]] = defaultdict(list)
        for slot in self._priced_slots(team_ids):
            slots_by_team[slot['team_id']].append(slot)
        images = self.db.get_league_card_images(team_ids)
        return [self._preview(team_id, slots_by_team[team_id], images) for team_id in team_ids]

    def _priced_slots(self, team_ids: list[str]) -> list[dict]:
        """Every roster slot with its card's fields: as kept for the season, or as the card is now for a team that
        isn't in one. Leaves out cards that no longer exist."""
        slots = self.db.get_league_preview_slots(team_ids)
        unkept = list(dict.fromkeys(slot['card_id'] for slot in slots if not slot['is_kept'] and slot['card_source'] == self.card_pool.source))
        current = {row['release_card_id']: row for row in self.db.fetch_league_cards(self.card_pool, unkept)} if unkept else {}
        priced = [slot if slot['is_kept'] else {**slot, **current[slot['card_id']]} for slot in slots if slot['is_kept'] or slot['card_id'] in current]
        return [{**slot, 'release_card_id': slot['card_id']} for slot in priced]

    def _preview(self, team_id: str, slots: list[dict], images: dict[tuple[str, str], str]) -> dict:
        roster = DraftRoster(
            settings=self.settings,
            positions=[slot['roster_position'] for slot in slots],
            cards=[DraftCard.from_row(slot) for slot in slots],
        )
        by_group = {'lineup': 0.0, 'rotation': 0.0, 'bullpen': 0.0}
        for position, points in zip(roster.positions, roster.slot_points):
            by_group[self._group(position)] += points
        return {
            'team_id': team_id,
            'is_full': len(slots) >= self.settings.roster_size,
            'points': round(roster.points),
            'points_by_group': {group: round(points) for group, points in by_group.items()},
            'top_cards': [{
                'card_id': card.release_card_id,
                'name': card.name,
                'thumbnail_path': images.get((team_id, card.release_card_id)),
            } for card in self._top_cards(roster.cards)],
        }

    @staticmethod
    def _group(position: str) -> str:
        """The bench counts with the lineup."""
        if position in ROTATION_ROLES:
            return 'rotation'
        return 'bullpen' if position in BULLPEN_ROLES else 'lineup'

    @classmethod
    def _top_cards(cls, cards: list[DraftCard]) -> list[DraftCard]:
        """The highest-point cards, one per player (a two-way player has two)."""
        best: dict[str, DraftCard] = {}
        for card in sorted(cards, key=lambda card: (-card.points, card.name, card.release_card_id)):
            best.setdefault(card.player_id or card.release_card_id, card)
        return list(best.values())[:cls.TOP_CARDS]

    def top_card(self, team_id: str, card_id: str) -> Optional[dict]:
        """One of a full team's top cards, or None if it isn't one."""
        [preview] = self.for_teams([team_id])
        if not preview['is_full']:
            return None
        return next((card for card in preview['top_cards'] if card['card_id'] == card_id), None)
