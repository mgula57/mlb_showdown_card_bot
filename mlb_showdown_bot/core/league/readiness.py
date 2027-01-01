from datetime import datetime, timezone
from typing import Optional

from ..card.team_builder.team import Team as BuilderTeam
from .season import LeagueSeasonError, LeagueSeasonRunner


class LeagueReadiness:
    """Managers saying their lineups are set while a season is in `setup`, and the commissioner's deadline for it.

    A team is ready once its manager says so, or once the deadline passes. CPU teams always are. None of that is
    written down when the deadline passes: `PostgresDB.get_league_teams` works out `is_ready` from the deadline each
    time, so moving it moves everyone it covers. Being ready doesn't lock a lineup, and the commissioner can start the
    season without everyone.
    """

    def __init__(self, db, season: dict) -> None:
        self.db = db
        self.season = season

    def set_ready(self, slot_id: str, is_ready: bool) -> bool:
        """Mark a team ready, or take it back. Returns whether that made it the last one everyone was waiting on."""
        self._check_in_setup()
        team = next((team for team in self._teams() if team['slot_id'] == slot_id), None)
        if team is None:
            raise LeagueSeasonError("That team isn't playing this season.")
        if not is_ready and self.is_past_deadline:
            raise LeagueSeasonError("The deadline has passed, so every team counts as ready.")
        if is_ready:
            self._check_lineup(team)
        if not self.db.set_league_team_ready(self.season['season_id'], slot_id, is_ready):
            raise LeagueSeasonError("This season has already started.")
        return is_ready and not team['is_ready'] and all(team['is_ready'] for team in self._teams())

    def set_deadline(self, ready_by: Optional[datetime]) -> None:
        """When every team counts as ready, or None for no deadline."""
        self._check_in_setup()
        if ready_by is not None and ready_by <= datetime.now(timezone.utc):
            raise LeagueSeasonError("Pick a deadline that hasn't passed yet.")
        if not self.db.set_league_season_ready_by(self.season['season_id'], ready_by):
            raise LeagueSeasonError("This season has already started.")

    @property
    def is_past_deadline(self) -> bool:
        ready_by = self.season.get('ready_by')
        return ready_by is not None and ready_by <= datetime.now(timezone.utc)

    def _teams(self) -> list[dict]:
        return self.db.get_league_teams(self.season['season_id'])

    def _check_in_setup(self) -> None:
        if self.season['status'] != 'setup':
            raise LeagueSeasonError("Teams can only get ready while rosters are being finalized.")

    def _check_lineup(self, team: dict) -> None:
        """A lineup with a hole would keep the whole season from starting."""
        stored = self.db.get_team(team['team_id'], team.get('user_id'))
        problems = LeagueSeasonRunner.roster_problems(BuilderTeam.from_db_row(stored)) if stored else []
        if problems:
            raise LeagueSeasonError(f"Fix your lineup first: {'; '.join(problems)}.")
