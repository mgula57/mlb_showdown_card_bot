import type { ReactNode } from 'react';
import { Heading } from '../../../shared/Heading';

type LeadTone = 'navy' | 'red';

const TONE_CLASSES: Record<LeadTone, string> = {
    navy: 'bg-(--showdown-blue-fill)',
    red: 'bg-(--showdown-red-fill)',
};

type Props = {
    title: string;
    headline: string;
    description: string;
    /** Red only for a failed challenge. */
    tone?: LeadTone;
    children?: ReactNode;
};

/** The first tile of a season summary: the one thing to know about the season, on a solid fill. One per page. */
export function LeadTile({ title, headline, description, tone = 'navy', children }: Props) {
    return (
        <section className={`flex flex-col justify-center gap-2.5 min-w-0 rounded-card text-white p-4 ${TONE_CLASSES[tone]}`}>
            <p className="text-[12px] font-bold">{title}</p>
            <Heading level="page" as="h2" style={{ color: 'inherit' }}>{headline}</Heading>
            <p className="text-[13px] max-w-prose">{description}</p>
            {children}
        </section>
    );
}

/** The lead tile's place while it loads. */
export function LeadTileSkeleton() {
    return <div aria-label="Loading" className="min-h-44 rounded-card bg-(--background-tertiary) animate-pulse" />;
}

type LeadBarProps = {
    label: string;
    /** Out of `max`. */
    value: number;
    max: number;
    display: string;
    /** Behind the one being looked at. */
    isFaded?: boolean;
};

/** A labeled bar on the lead tile's fill. */
export function LeadBar({ label, value, max, display, isFaded = false }: LeadBarProps) {
    return (
        <div className="flex items-center gap-2.5 text-[12px]">
            <span className="w-20 shrink-0 font-semibold truncate">{label}</span>
            <span aria-hidden className="relative flex-1 h-3.5 rounded-plate overflow-hidden bg-white/20">
                <span className={`absolute inset-y-0 left-0 ${isFaded ? 'bg-white/55' : 'bg-white'}`} style={{ width: `${Math.min(value / Math.max(max, 1), 1) * 100}%` }} />
            </span>
            <span className="min-w-14 shrink-0 text-right font-semibold tabular-nums">{display}</span>
        </div>
    );
}
