import type { ReportDefense, ReportSpot, ReportVerdict } from '../../../api/leagues';
import { ordinal } from '../../../functions/formatters';
import { RunBars } from './RunBars';
import { signedRuns } from './reportLabels';

const GROUP_LABEL: Record<ReportDefense['group'], string> = { CA: 'Catcher arm', IF: 'Infield', OF: 'Outfield' };

const GROUP_SPOTS: Record<ReportDefense['group'], string[]> = { CA: ['CA'], IF: ['1B', '2B', '3B', 'SS'], OF: ['LF', 'CF', 'RF'] };

/** The rating is a group's, not one card's */
const VERDICT_LABEL: Partial<Record<ReportVerdict, string>> = { good_card: 'Strong rating', bad_card: 'Weak rating' };

const signed = (rating: number) => `${rating < 0 ? '' : '+'}${rating.toFixed(1)}`;

function plays({ group, attempts, outs, chances, league_attempts, league_out_rate }: ReportDefense): string {
    const rate = attempts > 0 ? Math.round((outs / attempts) * 100) : 0;
    const league = `${rate}%, league ${Math.round(league_out_rate * 100)}%`;
    switch (group) {
        case 'CA': return `${attempts} steal tries, average ${league_attempts} · ${outs} caught (${league})`;
        case 'IF': return `${outs} double plays in ${chances} chances (${league})`;
        case 'OF': return `${attempts} runners went, average ${league_attempts} · ${outs} thrown out (${league})`;
    }
}

/** The regular at each of a group's positions. The runs are the group's, so none are given to a player. */
function regulars(group: ReportDefense['group'], spots: ReportSpot[]) {
    return GROUP_SPOTS[group].flatMap(position => {
        const regular = spots.find(({ spot }) => spot === position)?.players[0];
        return regular ? [{ card_id: regular.card_id, name: regular.name, card_year: regular.card_year, position }] : [];
    });
}

/** Runs the catcher, infield and outfield saved or gave up on the bases. */
export function DefenseRuns({ defense, spots, teamCount, scale, onOpenPlayer }: {
    defense: ReportDefense[]; spots: ReportSpot[]; teamCount: number; scale: number; onOpenPlayer: (cardId: string) => void;
}) {
    return (
        <RunBars scale={scale} onOpenPlayer={onOpenPlayer} bars={defense.map(line => ({
            key: line.group, runs: line.runs, verdict: line.verdict, verdictLabel: VERDICT_LABEL[line.verdict],
            players: regulars(line.group, spots),
            label: `${GROUP_LABEL[line.group]} ${signed(line.rating)}`,
            detail: `${ordinal(line.rank)} of ${teamCount} · ${plays(line)}`,
            title: `League average rating ${signed(line.league_rating)}. Rating ${signedRuns(line.card_runs)}, luck and opponents' speed ${signedRuns(line.luck_runs)}`,
        }))} />
    );
}
