import type { LeagueSeason } from '../../../api/leagues';
import { Plate } from '../../shared/Plate';
import { seasonName } from '../leagueUi';

/** Marks a season that's left out of the league's history. */
export function TestSeasonPlate() {
    return <Plate variant="outline" size="sm" title="Doesn't count in the league's history">Test</Plate>;
}

/** What a season goes by, and a plate when it's a test. Takes the type of whatever it's in. */
export function SeasonLabel({ season, suffix }: { season: Pick<LeagueSeason, 'season_number' | 'name' | 'is_test'>; suffix?: string }) {
    return (
        <span className="inline-flex max-w-full items-center gap-1.5">
            <span className="min-w-0 truncate">{seasonName(season)}{suffix && ` ${suffix}`}</span>
            {season.is_test && <TestSeasonPlate />}
        </span>
    );
}
