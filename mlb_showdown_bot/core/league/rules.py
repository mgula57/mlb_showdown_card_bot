"""A league's rules: its settings and card pool, kept as each season started with them.

The commissioner can change a league's rules until its first season starts and between seasons after that. A
season plays by the copy it started with (`league_season.rules`), so a change only reaches the next one. The
simulation settings (`LeagueSettings.game_rules`) are the exception: until a season's first game is played they
can still change, in its copy too, since no roster or schedule depends on them.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from .alignment import LeagueAlignment
from .card_pool import LeagueCardPool
from .settings import LeagueSettings


@dataclass(frozen=True)
class LeagueRules:
    settings: LeagueSettings
    showdown_set: str
    edition_ids: tuple[str, ...] = ()

    # SETTINGS ABOUT GETTING STARTED RATHER THAN HOW TEAMS ARE BUILT OR PLAY, SO NOBODY NEEDS TO HEAR THEY CHANGED
    QUIET_SETTINGS = frozenset({'cpu_fill', 'draft_order_mode'})

    @classmethod
    def of(cls, league: dict) -> 'LeagueRules':
        return cls(LeagueSettings(**(league.get('settings') or {})), league.get('showdown_set') or '', tuple(league.get('edition_ids') or ()))

    @staticmethod
    def in_season(league: dict, season: Optional[dict]) -> dict:
        """The league as `season` plays it: its own copy of the rules over whatever they are now."""
        return {**league, **((season or {}).get('rules') or {})}

    @staticmethod
    def snapshot(league: dict) -> dict:
        """The rules exactly as the league stores them, for a season to keep."""
        return {'settings': league.get('settings') or {}, 'showdown_set': league.get('showdown_set') or '', 'edition_ids': list(league.get('edition_ids') or [])}

    @staticmethod
    def changes_since_season(league: dict, season: Optional[dict]) -> list[dict]:
        """The rule changes to show members: the ones `season` didn't play under, once it's over. Simulation
        settings can change after a season starts, and those aren't news for the next one."""
        changes = league.get('rule_changes') or []
        if not season or season['status'] != 'complete' or not season.get('completed_at'):
            return changes
        completed_at = season['completed_at']
        if completed_at.tzinfo is None:  # THE COLUMN HAS NO TIME ZONE: IT'S UTC
            completed_at = completed_at.replace(tzinfo=timezone.utc)
        return [change for change in changes if datetime.fromisoformat(change['changed_at']) > completed_at]

    def as_row(self) -> dict:
        """The league columns the rules are stored in."""
        return {'settings': self.settings.model_dump(), 'showdown_set': self.showdown_set, 'edition_ids': list(self.edition_ids)}

    def differs(self, other: 'LeagueRules') -> bool:
        """Whether anything a manager would care about changed."""
        def parts(rules: LeagueRules):
            pool = LeagueCardPool.from_settings(rules.settings, rules.showdown_set)
            return rules.settings.model_dump(exclude={*self.QUIET_SETTINGS, 'wotc_sets'}), pool.showdown_set, pool.wotc_sets, set(rules.edition_ids)
        return parts(self) != parts(other)

    def change_problem(self, new: 'LeagueRules', league_status: str, slot_count: int) -> Optional[str]:
        """Why these rules can't become `new` in a league with `slot_count` teams, or None. `league_status` is
        'open' until the first season starts, which is when its teams are set for good."""
        before, after = self.settings, new.settings
        # WHAT PEOPLE JOINED FOR
        if (after.pool_sources, after.roster_mode) != (before.pool_sources, before.roster_mode):
            return "A league's card sources, and whether it drafts, can't change after it's created"
        if after.team_count < slot_count:
            return f'The league already has {slot_count} teams'
        if league_status == 'open':
            return None
        if after.team_count != before.team_count:
            return "The number of teams can't change after the first season starts"
        if after.is_mlb_schedule and slot_count != after.team_count:
            return f"An MLB schedule needs {after.team_count} teams, and this league has {slot_count}"
        return None

    def moved_clubs(self, league_slots: list[dict]) -> dict[str, Optional[str]]:
        """Slot id -> its franchise's code in the season these rules play, for each club that goes by another
        one there (ATH is OAK in 2004)."""
        if not self.settings.is_mlb_schedule:
            return {}
        alignment = LeagueAlignment(self.settings)
        codes = {slot['slot_id']: alignment.club_code(slot) for slot in league_slots if slot.get('mlb_club')}
        return {slot['slot_id']: codes[slot['slot_id']] for slot in league_slots if slot['slot_id'] in codes and codes[slot['slot_id']] != slot['mlb_club']}
