import type { SeasonSimSummary } from '../../../api/sim';
import { ROUND_ORDER, roundLabel } from './roundLabel';

export type RoundProgress = {
    round: string;
    label: string;
    /** Only one round is current: the first with a series left to decide. */
    status: 'done' | 'current' | 'next';
    /** Series won, out of `series`. */
    decided: number;
    series: number;
    /** Games in the longest series so far. A round plays a game of each series a day. */
    gamesPlayed: number;
};

/** Every round of a postseason's bracket, first to last, and how far along each is. Empty before there's a bracket. */
export function postseasonProgress(summary: SeasonSimSummary | null | undefined): RoundProgress[] {
    let hasCurrent = false;
    return ROUND_ORDER.flatMap(round => {
        const lines = (summary?.postseason ?? []).filter(line => line.round === round);
        if (lines.length === 0) return [];
        const decided = lines.filter(line => line.winner).length;
        const isDone = decided === lines.length;
        const status = isDone ? 'done' as const : hasCurrent ? 'next' as const : 'current' as const;
        if (!isDone) hasCurrent = true;
        return [{
            round, status, decided, label: roundLabel(round, null), series: lines.length,
            gamesPlayed: Math.max(...lines.map(line => line.home_team_wins + line.away_team_wins)),
        }];
    });
}

export function currentRound(summary: SeasonSimSummary | null | undefined): RoundProgress | null {
    return postseasonProgress(summary).find(round => round.status === 'current') ?? null;
}
