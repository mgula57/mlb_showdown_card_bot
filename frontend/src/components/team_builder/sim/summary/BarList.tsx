type BarTone = 'navy' | 'red' | 'gray';

const TONE_CLASSES: Record<BarTone, string> = {
    navy: 'bg-(--showdown-blue-fill)',
    red: 'bg-(--showdown-red-fill)',
    gray: 'bg-(--text-tertiary)',
};

type Props = {
    bars: { key: string; label: string; value: number; display: string; tone: BarTone }[];
    max: number;
    /** A line across every bar, like a goal. */
    mark?: number;
};

/** Labeled bars on one scale. */
export function BarList({ bars, max, mark }: Props) {
    const share = (value: number) => `${Math.min(value / Math.max(max, 1), 1) * 100}%`;
    return (
        <ul className="flex flex-col gap-2">
            {bars.map(({ key, label, value, display, tone }) => (
                <li key={key} className="flex items-center gap-2.5 text-[12px]">
                    <span className="w-18 shrink-0 font-semibold text-(--text-primary)">{label}</span>
                    <span aria-hidden className="relative flex-1 h-4 rounded-plate bg-(--background-tertiary)">
                        <span className={`absolute inset-y-0 left-0 rounded-plate ${TONE_CLASSES[tone]}`} style={{ width: share(value) }} />
                        {mark != null && <span className="absolute -inset-y-0.5 w-0.5 bg-(--showdown-red)" style={{ left: share(mark) }} />}
                    </span>
                    <span className="min-w-12 shrink-0 text-right font-semibold tabular-nums text-(--text-secondary)">{display}</span>
                </li>
            ))}
        </ul>
    );
}
