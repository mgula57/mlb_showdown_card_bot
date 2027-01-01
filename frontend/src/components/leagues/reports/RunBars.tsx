import type { ReportVerdict } from '../../../api/leagues';
import { Plate } from '../../shared/Plate';
import { VERDICT, runsColor, signedRuns } from './reportLabels';

export type RunBar = { key: string; label: string; detail: string; runs: number; verdict: ReportVerdict; title?: string; verdictLabel?: string };

/** Runs above or below the league's average, one line each: a bar out from the middle, the number, and what was behind it.
 *  `scale` is the runs that fill a side, so lists on one page can be compared. */
export function RunBars({ bars, scale }: { bars: RunBar[]; scale: number }) {
    return (
        <ul className="flex flex-col rounded-card border border-(--divider) divide-y divide-(--divider) overflow-hidden">
            {bars.map(({ key, label, detail, runs, verdict, title, verdictLabel }) => (
                <li
                    key={key}
                    title={title}
                    className="grid grid-cols-[minmax(0,1fr)_auto_auto] sm:grid-cols-[17rem_minmax(0,1fr)_3.5rem_6.5rem] items-center gap-x-3 gap-y-1.5 px-3 py-2 bg-(--background-secondary)"
                >
                    <div className="min-w-0">
                        <div className="text-[13px] font-bold text-(--text-primary)">{label}</div>
                        <div className="text-[11px] tabular-nums text-(--text-tertiary)">{detail}</div>
                    </div>
                    <div aria-hidden className="relative h-3 max-sm:order-last max-sm:col-span-3">
                        <span className="absolute inset-y-0 left-1/2 w-px bg-(--rule-strong)" />
                        <span
                            className={`absolute inset-y-0 rounded-plate ${runs < 0 ? 'right-1/2 bg-(--error)' : 'left-1/2 bg-(--success)'}`}
                            style={{ width: `${(Math.abs(runs) / scale) * 50}%` }}
                        />
                    </div>
                    <span className={`text-right font-display-upright text-[17px] leading-none tabular-nums ${runsColor(runs)}`}>{signedRuns(runs)}</span>
                    <span className="flex justify-end"><Plate size="sm" variant={VERDICT[verdict].variant}>{verdictLabel ?? VERDICT[verdict].label}</Plate></span>
                </li>
            ))}
        </ul>
    );
}
