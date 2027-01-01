import type { ReactNode } from 'react';

type FactTone = 'plain' | 'good' | 'bad';

const TONE_CLASSES: Record<FactTone, string> = {
    plain: 'text-(--text-primary)',
    good: 'text-(--green)',
    bad: 'text-(--red)',
};

export type Fact = {
    key: string;
    label: ReactNode;
    /** Quiet words after the label. */
    detail?: ReactNode;
    value: ReactNode;
    tone?: FactTone;
    /** About the viewer's own team. */
    isMine?: boolean;
};

/** Short labeled facts, one to a line, with the number at the right. */
export function FactList({ facts }: { facts: Fact[] }) {
    return (
        <ul className="flex flex-col divide-y divide-(--divider)">
            {facts.map(({ key, label, detail, value, tone = 'plain', isMine }) => (
                <li key={key} className={`flex items-center justify-between gap-2 px-1 py-1.5 text-[12px] ${isMine ? 'bg-(--showdown-blue)/10' : ''}`}>
                    <span className="flex flex-wrap items-center gap-x-1.5 min-w-0">
                        <span className="font-bold text-(--text-primary)">{label}</span>
                        {detail && <span className="flex items-center gap-1.5 min-w-0 text-(--text-tertiary)">{detail}</span>}
                    </span>
                    <span className={`shrink-0 font-bold tabular-nums ${TONE_CLASSES[tone]}`}>{value}</span>
                </li>
            ))}
        </ul>
    );
}
