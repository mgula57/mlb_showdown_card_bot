"""Which Release Builder cards a user's team may hold.

A roster slot points at the release card itself, so a card that leaves its release (retired) or whose release goes private
stays on the teams that already have it. These rules only cover what's being added, and teams being made public.
"""

from typing import Optional

from .team import CardSource


class TeamReleaseCards:
    """Checks the release cards in a team save, for the user making it."""

    MAX_NAMED_CARDS = 3

    def __init__(self, db, user_id: str) -> None:
        self.db = db
        self.user_id = user_id

    def problem(self, payload: dict, team_id: Optional[str] = None) -> Optional[str]:
        """Why this create (no `team_id`) or update can't be saved, or None. A copy may keep whatever the team it was copied from has."""
        roster = payload.get('roster')
        is_going_public = bool(payload.get('is_public'))
        asked = self._release_ids((slot.get('card_source'), slot.get('card_id')) for slot in roster if isinstance(slot, dict)) if isinstance(roster, list) else None
        if not asked and not is_going_public:
            return None  # NOTHING TO CHECK, AND MOST SAVES END HERE

        was_public = bool(team_id) and self.db.is_team_public(team_id)
        kept_from = team_id or payload.get('forked_from_id')
        kept = self._release_ids(self.db.get_team_roster_cards(kept_from)) if kept_from else set()
        held = kept if asked is None else asked
        added = held - kept
        is_public = is_going_public if payload.get('is_public') is not None else was_public
        unshared_matter = held if is_public and not was_public else added if is_public else set()
        cards = {card['release_card_id']: card for card in self.db.get_release_card_access(sorted(added | unshared_matter), self.user_id)}

        if added - cards.keys():
            return "A release card you picked no longer exists. Refresh and try again."
        retired = [cards[card_id] for card_id in added if cards[card_id]['is_retired']]
        if retired:
            return f"No longer in its release, so it can't be added: {self._names(retired)}."
        closed = [cards[card_id] for card_id in added if not cards[card_id]['is_usable']]
        if closed:
            return f"Only cards from published releases you can open can be added. Not available: {self._names(closed)}."
        two_way = [cards[card_id] for card_id in added if cards[card_id]['is_two_way_card']]
        if two_way:
            return f"Two-way cards from a release can't go on a team yet: {self._names(two_way)}."
        unshared = [cards[card_id] for card_id in unshared_matter if card_id in cards and not cards[card_id]['is_shared']]
        if unshared:
            return f"A public team can't have cards from a private release: {self._names(unshared)}."
        return None

    @staticmethod
    def _release_ids(cards) -> set[str]:
        """The release card ids out of `(card_source, card_id)` pairs."""
        return {str(card_id) for source, card_id in cards if str(source or '').upper() == CardSource.RELEASE.value}

    @classmethod
    def _names(cls, cards: list[dict]) -> str:
        names = sorted(card['name'] or 'Unknown' for card in cards)
        more = f" and {len(names) - cls.MAX_NAMED_CARDS} more" if len(names) > cls.MAX_NAMED_CARDS else ''
        return f"{', '.join(names[:cls.MAX_NAMED_CARDS])}{more}"
