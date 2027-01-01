import type { ReportSpot } from '../../../api/leagues';
import { ordinal } from '../../../functions/formatters';
import { RunBars } from './RunBars';
import { SPOT_LABEL, signedRuns } from './reportLabels';

/** Hitting at each position, the rotation and the bullpen, worst first, with what the team spent on each. */
export function SpotRuns({ spots, teamCount, scale }: { spots: ReportSpot[]; teamCount: number; scale: number }) {
    return (
        <RunBars scale={scale} bars={spots.map(({ spot, runs, card_runs, luck_runs, rank, points, points_rank, verdict }) => ({
            key: spot, runs, verdict,
            label: SPOT_LABEL[spot] ?? spot,
            detail: `${ordinal(rank)} of ${teamCount} · ${points} pts, ${points_rank === 1 ? 'most' : `${ordinal(points_rank)} most`}`,
            title: `Card ${signedRuns(card_runs)}, luck ${signedRuns(luck_runs)}`,
        }))} />
    );
}
