"""Ids of a two-way card's archived (card_bot) rows.

A two-way card is archived once in `internal.dim_card` and gets one `card_bot` row per side, each with
its own `card_id` so a team roster can hold the two sides in separate slots:

- hitting side: `{year}-{player}-(two_way)-{set}` (also the dim_card id of the whole two-way card)
- pitching side: `{year}-{player}-(two_way)-(pitcher)-{set}`

`{player}` is the MLB id (or the bref id when there's none). Single-role cards are
`{year}-{player}-{set}` (hitter) and `{year}-{player}-(pitcher)-{set}`, or `{year}-{player}-(hitter)-{set}`
for a hitter card with a type override (Baseball Reference seasons of two-way players). Mirrored in
frontend/src/domain/twoWay.ts (TWO_WAY_CARD_ID): keep both in sync.
"""

from typing import ClassVar, Optional

from ..shared.player_position import PlayerType


class TwoWayCardId:
    """Parses and builds the BOT card ids of a two-way card's sides."""

    # SUFFIXES ON THE ARCHIVE PLAYER ID (`dim_card.player_id` / `card_bot.id`)
    TWO_WAY_SUFFIX: ClassVar[str] = '(two_way)'
    PITCHER_SUFFIX: ClassVar[str] = f'({PlayerType.PITCHER.value})'.lower()

    _TWO_WAY_MARKER: ClassVar[str] = f'-{TWO_WAY_SUFFIX}-'
    _PITCHING_MARKER: ClassVar[str] = f'-{TWO_WAY_SUFFIX}-{PITCHER_SUFFIX}-'

    @classmethod
    def is_two_way(cls, card_id: Optional[str]) -> bool:
        """True for either side's id of a two-way card."""
        return bool(card_id) and cls._TWO_WAY_MARKER in str(card_id)

    @classmethod
    def side(cls, card_id: Optional[str]) -> Optional[PlayerType]:
        """The side a two-way card id points at, or None for any other card."""
        if not cls.is_two_way(card_id):
            return None
        return PlayerType.PITCHER if cls._PITCHING_MARKER in str(card_id) else PlayerType.HITTER

    @classmethod
    def archive_id(cls, card_id: str) -> str:
        """The `dim_card` id holding the whole card (the hitting side's id). Other ids are returned as-is."""
        return str(card_id).replace(cls._PITCHING_MARKER, cls._TWO_WAY_MARKER) if cls.is_two_way(card_id) else str(card_id)

    @classmethod
    def side_id(cls, card_id: str, side: PlayerType) -> str:
        """The id of one side of the two-way card `card_id` belongs to."""
        archive_id = cls.archive_id(card_id)
        return archive_id.replace(cls._TWO_WAY_MARKER, cls._PITCHING_MARKER) if side == PlayerType.PITCHER else archive_id

    @classmethod
    def partner_id(cls, card_id: str) -> Optional[str]:
        """The other side's id, or None for a card that isn't two-way."""
        side = cls.side(card_id)
        if side is None:
            return None
        return cls.side_id(card_id, PlayerType.HITTER if side == PlayerType.PITCHER else PlayerType.PITCHER)

    @staticmethod
    def player_season_key(card_id: Optional[str]) -> Optional[str]:
        """`{year}-{player}` for a BOT card id, shared by every card of that player season (hitter,
        pitcher and two-way, in any set). None when the id doesn't look like a BOT archive id."""
        parts = str(card_id or '').split('-')
        if len(parts) < 3 or not parts[0].isdigit():
            return None
        return f'{parts[0]}-{parts[1]}'
