"""The cards of a season whose teams were brought in, frozen so a later rebuild of a card doesn't change it."""

from .draft import DraftError


class LeagueSeasonCards:
    """Copies every rostered card into the season. Reading hundreds of full cards can take a minute, so this
    runs after the season is created and saves as it goes: it can stop anywhere and be run again."""

    BATCH_SIZE = 100

    def __init__(self, db, season_id: str) -> None:
        self.db = db
        self.season_id = season_id

    def freeze(self) -> None:
        """Freeze whatever isn't yet. Raises DraftError if a card can't be loaded."""
        slots = self.db.get_league_unfrozen_cards(self.season_id)
        for start in range(0, len(slots), self.BATCH_SIZE):
            batch = slots[start:start + self.BATCH_SIZE]
            needed = {slot['card_id'] for slot in batch}
            cards = {card_id: card.as_json() for card_id, card in self.db.fetch_cards_for_roster_slots(batch).items() if card_id in needed}
            if len(cards) < len(needed):
                raise DraftError("Some of these teams' cards couldn't be loaded. Try again.")
            self.db.freeze_league_cards(self.season_id, cards)
