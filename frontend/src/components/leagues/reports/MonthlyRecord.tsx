import type { LeagueTeamReport } from '../../../api/leagues';
import { Heading } from '../../shared/Heading';
import { winLoss } from './reportLabels';

/** The plot's height in pixels, shared by the best month's bar and the worst one's. */
const PLOT_HEIGHT = 130;
/** Keeps a one-game edge from filling the plot when every month was close to even. */
const MAX_GAME_HEIGHT = 12;

type Month = LeagueTeamReport['record']['months'][number];

const overEven = ({ wins, losses }: Month): number => wins - losses;
const winPct = ({ wins, losses }: Month): string => (wins / Math.max(wins + losses, 1)).toFixed(3).replace(/^0/, '');

/** Each month's record as a bar of games over .500 (up) or under it (down), so hot and cold stretches stand out. */
export function MonthlyRecord({ months }: { months: Month[] }) {
    const best = Math.max(0, ...months.map(overEven));
    const worst = Math.max(0, ...months.map(month => -overEven(month)));
    const gameHeight = Math.min(PLOT_HEIGHT / Math.max(best + worst, 1), MAX_GAME_HEIGHT);

    return (
        <div className="flex flex-col gap-3 rounded-card border border-(--divider) bg-(--background-secondary) p-3 min-w-0">
            <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                <Heading level="panel" as="h3">Month by month</Heading>
                <span className="text-[12px] text-(--text-tertiary)">Games over or under .500</span>
            </div>
            <ul className="mt-auto flex">
                {months.map(month => {
                    const games = overEven(month);
                    const bar = Math.abs(games) * gameHeight;
                    const date = new Date(2000, month.month - 1, 1);
                    const record = <span className="font-display-upright text-[15px] sm:text-[17px] leading-5 tabular-nums text-(--text-primary)">{winLoss(month)}</span>;
                    return (
                        <li key={month.month} title={`${date.toLocaleDateString(undefined, { month: 'long' })}: ${winLoss(month)}, ${winPct(month)}`} className="flex flex-1 min-w-0 flex-col items-center">
                            {/* The record sits at the end of its bar, so both sides leave it 20px */}
                            <div className="flex w-full flex-col items-center justify-end border-b border-(--rule-strong)" style={{ height: best * gameHeight + 20 }}>
                                {games >= 0 && record}
                                {games > 0 && <span aria-hidden className="w-3/5 max-w-10 rounded-t-plate bg-(--success)" style={{ height: bar }} />}
                            </div>
                            <div className="flex w-full flex-col items-center" style={{ height: worst > 0 ? worst * gameHeight + 20 : 0 }}>
                                {games < 0 && <span aria-hidden className="w-3/5 max-w-10 rounded-b-plate bg-(--error)" style={{ height: bar }} />}
                                {games < 0 && record}
                            </div>
                            <span className="mt-1.5 text-[12px] font-bold text-(--text-secondary)">{date.toLocaleDateString(undefined, { month: 'short' })}</span>
                            <span className="text-[11px] tabular-nums text-(--text-tertiary)">{winPct(month)}</span>
                        </li>
                    );
                })}
            </ul>
        </div>
    );
}
