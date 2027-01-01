import type { ReportDefense, ReportVerdict } from '../../../api/leagues';
import { ordinal } from '../../../functions/formatters';
import { RunBars } from './RunBars';
import { signedRuns } from './reportLabels';

const GROUP_LABEL: Record<ReportDefense['group'], string> = { CA: 'Catcher arm', IF: 'Infield', OF: 'Outfield' };

/** The rating is a group's, not one card's */
const VERDICT_LABEL: Partial<Record<ReportVerdict, string>> = { good_card: 'Strong rating', bad_card: 'Weak rating' };

const signed = (rating: number) => `${rating < 0 ? '' : '+'}${rating.toFixed(1)}`;

function plays({ group, attempts, outs, chances, league_out_rate }: ReportDefense): string {
    const rate = attempts > 0 ? Math.round((outs / attempts) * 100) : 0;
    const league = `${rate}%, league ${Math.round(league_out_rate * 100)}%`;
    switch (group) {
        case 'CA': return `${outs} caught of ${attempts} steals (${league})`;
        case 'IF': return `${outs} double plays in ${chances} chances (${league})`;
        case 'OF': return `${outs} thrown out of ${attempts} who ran (${league})`;
    }
}

/** Runs the catcher, infield and outfield saved or gave up on the bases. */
export function DefenseRuns({ defense, teamCount, scale }: { defense: ReportDefense[]; teamCount: number; scale: number }) {
    return (
        <RunBars scale={scale} bars={defense.map(line => ({
            key: line.group, runs: line.runs, verdict: line.verdict, verdictLabel: VERDICT_LABEL[line.verdict],
            label: `${GROUP_LABEL[line.group]} ${signed(line.rating)}`,
            detail: `${ordinal(line.rank)} of ${teamCount} · ${plays(line)}`,
            title: `League average rating ${signed(line.league_rating)}. Rating ${signedRuns(line.card_runs)}, luck and opponents' speed ${signedRuns(line.luck_runs)}`,
        }))} />
    );
}
