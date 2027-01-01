import type { SeasonSimSummary, SimTeamSeason } from '../../../../api/sim';
import { formatSlashlineValue, ordinal } from '../../../../functions/formatters';
import { useRealClubs } from '../simStandings';
import { LeadBar, LeadTile, LeadTileSkeleton } from './LeadTile';
import { compareRecords } from './recordGap';

/** How a team did next to the real club it took over. Just its own record when there's no real one to compare. */
export function RealClubTile({ summary, team }: { summary: SeasonSimSummary; team: SimTeamSeason }) {
    const clubs = useRealClubs(summary.year);
    if (clubs === null) return <LeadTileSkeleton />;

    const real = clubs.find(club => club.abbreviation === team.replaced_abbr);
    const gap = real && compareRecords(team, real);
    const record = `${team.wins}-${team.losses}`;
    if (!real || !gap) {
        const place = team.division && team.division_rank ? `${ordinal(team.division_rank)} in the ${team.division}.` : '';
        return <LeadTile title="The season" headline={record} description={place} />;
    }

    const size = Math.abs(gap.diff);
    const amount = gap.isWins ? `${size} ${size === 1 ? 'win' : 'wins'}` : `${formatSlashlineValue(size)} in win %`;
    const headline = gap.isEven ? `Even with the real ${real.name}` : `${amount} ${gap.diff > 0 ? 'better' : 'worse'} than the real ${real.name}`;
    return (
        <LeadTile
            title="Against the real club"
            headline={headline}
            description={`The ${summary.year} ${real.name} finished ${real.wins}-${real.losses}. This roster went ${record} in their place.`}
        >
            <div className="flex flex-col gap-2">
                <LeadBar label="This team" value={team.wins} max={team.wins + team.losses} display={record} />
                <LeadBar label={`Real ${real.abbreviation}`} value={real.wins} max={real.wins + real.losses} display={`${real.wins}-${real.losses}`} isFaded />
            </div>
        </LeadTile>
    );
}
