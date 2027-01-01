import { useMemo } from 'react';
import type { SeasonSimSummary, SimTeamSeason } from '../../../api/sim';
import { ordinal } from '../../../functions/formatters';
import { computePtsEfficiency } from './simStandings';

export type SeasonKpi = { key: 'place' | 'points' | 'win_pct' | 'pts_plus' | 'win_streak' | 'losing_streak'; label: string; value: string; info?: string };

/** One team's headline numbers, shown in `SimResultHeader` when it's wide enough and in the Summary tab otherwise. */
export function useSeasonKpis(summary: SeasonSimSummary, team: SimTeamSeason | null): SeasonKpi[] {
    return useMemo(() => {
        if (!team) return [];
        const ptsEfficiency = computePtsEfficiency(summary, team);
        // A rest-of-season projection's streaks only ever see the simulated games, not the real season leading up
        // to the resume date, so the label says so. Otherwise a best streak of 3 reads as the whole season's.
        const streakSuffix = Object.keys(summary.seeded_records ?? {}).length > 0 ? ' (since resume)' : '';
        return [
            { key: 'place', label: team.division ?? 'Place', value: team.division_rank ? ordinal(team.division_rank) : '—' },
            { key: 'points', label: 'Points', value: team.points.toLocaleString() },
            { key: 'win_pct', label: 'Win %', value: team.win_pct.toFixed(3).replace(/^0\./, '.') },
            {
                key: 'pts_plus',
                label: 'PTS+',
                value: ptsEfficiency != null ? String(ptsEfficiency) : '—',
                info: 'Wins per roster point, indexed to the league average that season (100 = average, like OPS+/wRC+). Higher means the points were spent more wisely.',
            },
            { key: 'win_streak', label: `Best W Streak${streakSuffix}`, value: String(team.longest_win_streak) },
            { key: 'losing_streak', label: `Worst L Streak${streakSuffix}`, value: String(team.longest_losing_streak) },
        ];
    }, [summary, team]);
}
