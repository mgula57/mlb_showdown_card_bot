import type { ReportCard } from '../../../api/leagues';
import { StatTile } from '../../shared/StatTile';
import { signed, signedColor } from '../../team_builder/sim/summary/recordGap';
import { signedRuns } from './reportLabels';

const sum = (values: number[]): number => values.reduce((total, value) => total + value, 0);

/** Keeps float error from turning an even total into +0.0. */
const toTenth = (value: number): number => Math.round(value * 10) / 10;

/** The whole team against what its charts and its points said to expect: the table's columns added up. */
export function CardTotals({ cards }: { cards: ReportCard[] }) {
    const actual = toTenth(sum(cards.map(card => card.runs)));
    const expected = toTenth(sum(cards.map(card => card.card_runs)));
    // From the two totals shown, since adding up each card's rounded luck can land a few tenths off
    const luck = toTenth(actual - expected);
    const priced = cards.filter(card => card.sim_points !== null);
    const cost = sum(priced.map(card => card.points));
    const worth = sum(priced.map(card => card.sim_points ?? 0));
    const unpriced = cards.length - priced.length;

    return (
        <div className="flex flex-col gap-1.5">
            <div className={`grid grid-cols-3 gap-2 ${priced.length ? 'lg:grid-cols-6' : ''}`}>
                <StatTile label="Expected runs" value={signedRuns(expected)} />
                <StatTile label="Actual runs" value={signedRuns(actual)} />
                <StatTile label="Runs +/-" value={<span className={signedColor(luck)}>{signedRuns(luck)}</span>} />
                {priced.length > 0 && (
                    <>
                        <StatTile label="Card PTS" value={cost} />
                        <StatTile label="Sim PTS" value={worth} />
                        <StatTile label="PTS +/-" value={<span className={signedColor(worth - cost)}>{signed(worth - cost)}</span>} />
                    </>
                )}
            </div>
            {priced.length > 0 && unpriced > 0 && (
                <p className="text-[12px] text-(--text-tertiary)">
                    Point totals leave out {unpriced} {unpriced === 1 ? 'card' : 'cards'} without enough playing time.
                </p>
            )}
        </div>
    );
}
