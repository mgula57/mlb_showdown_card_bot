import { useMemo } from 'react';
import type { SeasonSimSummary, SimGameLine, SimTeamSeason } from '../../../../api/sim';
import { SectionCard } from '../SectionCard';
import { SimWinPctChart } from '../SimWinPctChart';

type Props = {
    summary: SeasonSimSummary;
    team: SimTeamSeason;
    teamKey: string;
    games: SimGameLine[];
    /** The line to clear. The playoff cutoff by default. */
    cutline?: { winPct: number; label: string };
};

/** A team's win % through the season, against what it took to make the playoffs or meet a goal. */
export function WinPctTile({ summary, team, teamKey, games, cutline }: Props) {
    const playoffCutlinePct = useMemo(() => {
        const playoffTeams = Object.values(summary.standings.divisions).flat().filter(record => record.playoff_seeding != null);
        return playoffTeams.length > 0 ? Math.min(...playoffTeams.map(record => record.win_pct)) : null;
    }, [summary.standings]);

    // This club's real record as of the resume date, for the chart to plot as a distinct landmark ahead of the
    // simulated games. None (not resumed, or this club wasn't a real one that season) is the same as 0-0.
    const seedRecord = useMemo(() => {
        const seeded = summary.seeded_records?.[teamKey];
        return seeded ? { wins: seeded[0], losses: seeded[1] } : null;
    }, [summary.seeded_records, teamKey]);

    return (
        <SectionCard title={`Win % Over Time · ${team.wins}–${team.losses}`}>
            <SimWinPctChart games={games} playoffCutlinePct={cutline?.winPct ?? playoffCutlinePct} cutlineLabel={cutline?.label} seedRecord={seedRecord} noRegularSeasonGames={summary.schedule_length === 0} />
        </SectionCard>
    );
}
