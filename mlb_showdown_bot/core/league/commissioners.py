"""Who runs a league: its head commissioner, and any co-commissioners they've named. All of them can do everything
a commissioner can, but only the head decides who the commissioners are."""

from typing import Literal, Optional

CommissionerRole = Literal['head', 'co']


class LeagueCommissioners:
    """The commissioners on a `PostgresDB.get_league` row. The database takes a co-commissioner off when they leave the league."""

    def __init__(self, league: dict) -> None:
        self.head_id: str = league['commissioner_user_id']
        self.co_ids: list[str] = list(league.get('co_commissioner_user_ids') or [])

    @property
    def user_ids(self) -> list[str]:
        return [self.head_id, *self.co_ids]

    def role(self, user_id: Optional[str]) -> Optional[CommissionerRole]:
        if user_id == self.head_id:
            return 'head'
        return 'co' if user_id in self.co_ids else None

    def with_role(self, user_id: str, role: Optional[CommissionerRole]) -> tuple[str, list[str]]:
        """`(head_id, co_ids)` once `user_id` has `role` (None for an ordinary member). A head who hands the league over stays on as a co-commissioner."""
        others = [co_id for co_id in self.co_ids if co_id != user_id]
        if role == 'head':
            return user_id, [*others, self.head_id]
        return self.head_id, [*others, user_id] if role == 'co' else others
