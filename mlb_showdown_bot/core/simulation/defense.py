"""Who may play where, and when a bench player may come in, as the tabletop rulebook has it.

One set of rules read by the engine (`SimTeam`, whenever a club takes the field) and by a live game's
move checks (`LiveMatch.validate`), which only sees plain ids, so both take the same plain inputs.

  - A legal defense: the nine players in the batting order hold the eight spots in the field and DH,
    one each, every fielder at a spot his card lists. First base is open to any hitter (fielding -1,
    or -2 with no position: `SimPlayer.defense_for_position_slot`).
  - Backups (bench players on a club whose bench is bought at a discount, `SimTeam.is_backup`) can't
    take the field before the 7th, or pinch hit before the 7th (the home club's bottom of the 6th
    excepted). They may pinch run at any time. With a DH in every game there's no pitcher to pinch
    hit for, which is the rulebook's only earlier pinch hit for a backup.
"""

from typing import Optional

from pydantic import BaseModel

from ..shared.player_position import PlayerType, PositionSlot
from .player import FIELD_SLOTS, SimPlayer

# THE NINE SPOTS IN A LINEUP: THE FIELD AND THE DH.
LINEUP_SLOTS = (*FIELD_SLOTS, PositionSlot.DH)

# THE FIRST INNING A BACKUP CAN TAKE THE FIELD OR PINCH HIT IN (THE HOME CLUB PINCH HITS IN THE BOTTOM
# OF THE INNING BEFORE IT).
BACKUP_INNING = 7


class DefenseAssignment(BaseModel):
    """One batting slot after a defensive change: the player holding it now (`for_player_id`), who
    holds it after (`player_id`, the same player or a bench player coming in) and where he plays."""

    for_player_id: str
    player_id: str
    position: PositionSlot


class DefenseRules:
    """The rulebook's lineup rules, on plain ids so a live game can check a move without the engine."""

    @staticmethod
    def eligible_slots(player: SimPlayer) -> list[PositionSlot]:
        """Where a player may play: the spots his card covers, first base for any hitter, and DH."""
        return [
            slot for slot in LINEUP_SLOTS
            if slot == PositionSlot.DH or player.qualifies_at(slot) or (slot == PositionSlot._1B and player.player_type == PlayerType.HITTER)
        ]

    @staticmethod
    def backups_can_field(inning: int) -> bool:
        return inning >= BACKUP_INNING

    @staticmethod
    def backups_can_pinch_hit(inning: int, is_top: bool) -> bool:
        return inning >= BACKUP_INNING or (inning == BACKUP_INNING - 1 and not is_top)

    @classmethod
    def problems(
        cls, assignments: list[tuple[str, PositionSlot]], eligible: dict[str, list[PositionSlot]], names: dict[str, str],
        backup_ids: set[str], entering_ids: set[str], field_inning: int,
    ) -> list[str]:
        """What keeps a lineup (player id, spot) from being a legal defense in `field_inning`, as
        sentences for the player. Empty when it's legal. `entering_ids` are bench players coming in."""
        name = lambda player_id: names.get(player_id, 'A player')
        problems: list[str] = []
        by_slot: dict[PositionSlot, list[str]] = {}
        for player_id, slot in assignments:
            by_slot.setdefault(slot, []).append(player_id)
        for slot in LINEUP_SLOTS:
            held = by_slot.get(slot, [])
            if not held:
                problems.append(f'No one is at {slot.value}.')
            elif len(held) > 1:
                problems.append(f'{" and ".join(name(p) for p in held)} are both at {slot.value}.')
        backups_can_field = cls.backups_can_field(field_inning)
        for player_id, slot in assignments:
            if slot not in eligible.get(player_id, []):
                problems.append(f"{name(player_id)} can't play {slot.value}.")
            elif player_id in backup_ids and not backups_can_field and (slot != PositionSlot.DH or player_id in entering_ids):
                problems.append(f"{name(player_id)} is a backup and can't come in before the {BACKUP_INNING}th.")
        return problems

    @classmethod
    def best(
        cls, lineup: list[SimPlayer], bench: list[SimPlayer], allow_out_of_position: bool = False,
        can_enter=lambda player: True, can_field=lambda player: True,
    ) -> Optional[list[DefenseAssignment]]:
        """The strongest legal defense from the batting order, bringing in as few bench players as it
        can (`can_enter` says who may come in), and moving as few players as it can. None when there
        is none. `allow_out_of_position` lets anyone play anywhere at his out-of-position fielding,
        the sim's own fallback when the rulebook's lineup can't be made.

        A forward pass over the nine spots, keyed by the set of players used so far: a club has at
        most a couple of dozen hitters, so the sets reachable stay in the tens of thousands."""
        pool = list(lineup) + [p for p in bench if can_enter(p)]
        lineup_count = len(lineup)

        def fits(player: SimPlayer, slot: PositionSlot) -> bool:
            if slot == PositionSlot.DH:
                return True
            if not can_field(player):
                return False
            return allow_out_of_position or slot in cls.eligible_slots(player)

        def score(index: int, slot: PositionSlot) -> int:
            player = pool[index]
            # A BENCH PLAYER COMING IN COSTS MORE THAN ANY FIELDING GAINED; A PLAYER KEPT AT HIS
            # SPOT BREAKS TIES.
            value = player.defense_for_position_slot(slot) * 100
            if index >= lineup_count:
                value -= 10_000
            elif player.position_slot == slot:
                value += 1
            return value

        # (INDEX, SCORE) OF EVERY PLAYER WHO FITS EACH SPOT, WORKED OUT ONCE.
        options = [[(index, score(index, slot)) for index, player in enumerate(pool) if fits(player, slot)] for slot in LINEUP_SLOTS]

        layer: dict[int, tuple[int, tuple[int, ...]]] = {0: (0, ())}
        for slot_options in options:
            next_layer: dict[int, tuple[int, tuple[int, ...]]] = {}
            for mask, (total, picks) in layer.items():
                for index, value in slot_options:
                    if mask & (1 << index):
                        continue
                    key = mask | (1 << index)
                    candidate = (total + value, picks + (index,))
                    if key not in next_layer or candidate[0] > next_layer[key][0]:
                        next_layer[key] = candidate
            layer = next_layer
            if not layer:
                return None
        _, picks = max(layer.values(), key=lambda entry: entry[0])

        # EACH BENCH PLAYER COMING IN TAKES THE BATTING SLOT OF A PLAYER LEFT OUT, IN ORDER.
        slot_for = {index: slot for index, slot in zip(picks, LINEUP_SLOTS)}
        left_out = iter(i for i in range(lineup_count) if i not in slot_for)
        entering = {index: next(left_out) for index in sorted(i for i in slot_for if i >= lineup_count)}
        return [
            DefenseAssignment(
                for_player_id=lineup[i].id if i < lineup_count else lineup[entering[i]].id,
                player_id=pool[i].id, position=slot,
            )
            for i, slot in slot_for.items()
        ]
