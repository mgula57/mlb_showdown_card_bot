/** Small bar charts for the recap slides: one measure each, values labeled directly on the bars that matter.
 *  Single-color bars use `--recap-accent`, the section's color, set by `RecapStory`. */
import type { ReactNode } from 'react';
import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { CommunityRecap, RecapMonth } from '../../api/recap';
import { SetBadge } from '../shared/SetBadge';
import { showdownSets } from '../shared/SiteSettingsContext';
import { CAPS_LABEL_CLASS } from '../shared/fieldStyles';
import { count, monthName, percentLabel } from './recapContent';

/** Builds per month. The busiest month is solid and labeled; hover or focus any bar for its count. */
export function MonthBars({ months }: { months: RecapMonth[] }) {
    const peak = Math.max(...months.map(({ builds }) => builds), 1);
    return (
        <div data-chart className="w-full flex items-end gap-1 h-32">
            {months.map(({ month, builds }) => {
                const isPeak = builds === peak;
                return (
                    <div key={month} tabIndex={0} aria-label={`${monthName(month)}: ${count(builds, 'build')}`} className="group relative flex-1 h-full flex flex-col justify-end items-center gap-1">
                        <div className="relative w-full max-w-6 flex-1 flex items-end">
                            <div
                                className={`relative w-full rounded-t-control ${isPeak ? 'bg-(--recap-accent)' : 'bg-(--recap-accent)/45'}`}
                                style={{ height: builds ? `max(2px, ${(builds / peak) * 80}%)` : 0 }}
                            >
                                <span className={`absolute bottom-full left-1/2 -translate-x-1/2 pb-0.5 text-[11px] leading-none font-semibold tabular-nums ${isPeak ? '' : 'opacity-0 group-hover:opacity-100 group-focus:opacity-100'}`}>
                                    {builds.toLocaleString()}
                                </span>
                            </div>
                        </div>
                        <span aria-hidden className="text-[11px] leading-none text-(--text-tertiary)">{monthName(month)[0]}</span>
                    </div>
                );
            })}
        </div>
    );
}

type RankRow = { key: string; label: ReactNode; value: number; display: string; detail?: string };

/** Labeled rows with a bar under each, in the order given. Pass `peak` when the longest value isn't in the list. */
export function RankBars({ rows, peak = Math.max(...rows.map(({ value }) => value), 1) }: { rows: RankRow[]; peak?: number }) {
    return (
        <ol className="w-full flex flex-col gap-2.5">
            {rows.map(({ key, label, value, display, detail }) => (
                <li key={key} className="flex flex-col gap-1">
                    <div className="flex items-baseline justify-between gap-3 text-sm">
                        <span className="min-w-0 truncate font-semibold">{label}</span>
                        <span className="shrink-0 tabular-nums text-(--text-secondary)">{display}</span>
                    </div>
                    <div className="h-1.5 rounded-r-control bg-(--recap-accent)" style={{ width: `${(value / peak) * 100}%` }} />
                    {detail && <span className="text-left text-xs leading-none text-(--text-tertiary)">{detail}</span>}
                </li>
            ))}
        </ol>
    );
}

type CompareRow = { key: string; label: ReactNode; yours: number; community: number };

function CompareBar({ value, peak, colorClass }: { value: number; peak: number; colorClass: string }) {
    return (
        <div className="flex items-center gap-1.5">
            <div className={`h-2 rounded-r-control ${colorClass}`} style={{ width: `${(value / peak) * 82}%`, minWidth: value ? 2 : 0 }} />
            <span className="text-[11px] leading-none tabular-nums text-(--text-secondary)">{value}%</span>
        </div>
    );
}

/** The user's share next to the community's, as percents. */
export function CompareBars({ rows }: { rows: CompareRow[] }) {
    const peak = Math.max(...rows.flatMap(({ yours, community }) => [yours, community]), 1);
    return (
        <div className="w-full flex flex-col gap-3">
            <div className={`${CAPS_LABEL_CLASS} flex gap-4 text-(--text-secondary)`}>
                <span className="flex items-center gap-1.5"><span className="size-2 rounded-plate bg-(--showdown-blue)" />You</span>
                <span className="flex items-center gap-1.5"><span className="size-2 rounded-plate bg-(--showdown-red)" />Community</span>
            </div>
            {rows.map(({ key, label, yours, community }) => (
                <div key={key} className="grid grid-cols-[5.5rem_1fr] items-center gap-3">
                    <div className="flex justify-end">{label}</div>
                    <div className="flex flex-col gap-0.5">
                        <CompareBar value={yours} peak={peak} colorClass="bg-(--showdown-blue)" />
                        <CompareBar value={community} peak={peak} colorClass="bg-(--showdown-red)" />
                    </div>
                </div>
            ))}
        </div>
    );
}

// By site order, not rank, so a set keeps its color whatever the numbers say. Counted down so 2000 is
// red and Expanded blue, like their badges
const SET_SERIES = showdownSets.map(({ value, name }, index) => ({
    set: value,
    name,
    color: `var(--series-${showdownSets.length - index})`,
}));

/** Each set's share of builds by month, stacked to 100%. The key below doubles as the year's totals; `aside` sits next to it. */
export function SetShareChart({ months, sets, aside }: Pick<CommunityRecap, 'months' | 'sets'> & { aside?: ReactNode }) {
    const total = sets.reduce((sum, { builds }) => sum + builds, 0);
    // Months with no builds have no shares to plot
    const data = months.filter(({ builds }) => builds > 0).map(({ month, builds, sets: monthSets }) => ({
        month,
        ...Object.fromEntries(SET_SERIES.map(({ set }) => [set, (100 * (monthSets[set] ?? 0)) / builds])),
    }));
    return (
        <div data-chart className="w-full flex flex-col gap-4">
            <div className={`w-full ${aside ? 'h-40' : 'h-64'}`} role="img" aria-label="Share of builds by set each month">
                <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={data} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
                        <XAxis dataKey="month" tickFormatter={(month: number) => monthName(month)[0]} interval={0} tick={{ fill: 'var(--text-tertiary)', fontSize: 11 }} tickLine={false} axisLine={{ stroke: 'var(--divider)' }} />
                        <YAxis domain={[0, 100]} ticks={[0, 25, 50, 75, 100]} tickFormatter={(value: number) => `${value}%`} tick={{ fill: 'var(--text-tertiary)', fontSize: 11 }} tickLine={false} axisLine={false} width={38} allowDataOverflow />
                        <Tooltip
                            cursor={{ stroke: 'var(--text-primary)' }}
                            content={({ active, payload, label }) => active && payload?.length ? (
                                <div className="rounded-card border border-(--divider) bg-(--background-secondary) px-2.5 py-1.5 text-left text-[11px] shadow-overlay">
                                    <p className="font-semibold">{monthName(Number(label))}</p>
                                    {[...payload].reverse().map(({ dataKey, name, value, color }) => (
                                        <p key={String(dataKey)} className="flex items-center gap-1.5 tabular-nums text-(--text-secondary)">
                                            <span className="size-2 rounded-plate" style={{ backgroundColor: color }} />
                                            {name} <span className="ml-auto pl-3 font-semibold text-(--text-primary)">{Math.round(Number(value))}%</span>
                                        </p>
                                    ))}
                                </div>
                            ) : null}
                        />
                        {SET_SERIES.map(({ set, name, color }) => (
                            <Area key={set} dataKey={set} name={name} stackId="sets" type="linear" fill={color} fillOpacity={1} stroke="var(--background-primary)" strokeWidth={1.5} color={color} activeDot={false} isAnimationActive={false} />
                        ))}
                    </AreaChart>
                </ResponsiveContainer>
            </div>
            <div className="flex items-center gap-6">
                {aside}
                <ul className={`flex-1 grid gap-x-6 gap-y-2 ${aside ? '' : 'grid-cols-2'}`}>
                    {SET_SERIES.map(({ set, color }) => (
                        <li key={set} className="flex items-center gap-2">
                            <span className="size-2.5 shrink-0 rounded-plate" style={{ backgroundColor: color }} />
                            <SetBadge set={set} size="sm" />
                            <span className="ml-auto text-sm tabular-nums text-(--text-secondary)">{percentLabel(sets.find(entry => entry.set === set)?.builds ?? 0, total)}</span>
                        </li>
                    ))}
                </ul>
            </div>
        </div>
    );
}
