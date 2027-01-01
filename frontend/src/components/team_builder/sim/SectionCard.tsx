import type { ReactNode } from 'react';
import { InfoTooltip } from '../../shared/InfoTooltip';

/** A quiet text button at the right end of the title row, for the fuller view of what's in the panel. */
export type SectionAction = { label: string; onClick: () => void };

/** Titled panel used across the sim result and progress screens: a flat surface with a hairline
 * border (see frontend/DESIGN.md). `info` adds a click-to-reveal tooltip next to the title for
 * context that doesn't fit in the title alone. */
export function SectionCard({ title, count, info, action, children }: { title: string; count?: number; info?: string; action?: SectionAction; children: ReactNode }) {
    return (
        <div className="rounded-card border border-(--divider) bg-(--background-secondary) p-3 flex flex-col gap-2 min-w-0">
            <div className="flex items-center gap-1.5 text-[12px] font-bold text-(--text-primary)">
                {title}
                {count != null && <span className="text-(--text-tertiary) font-semibold"> · {count}</span>}
                {info && <InfoTooltip text={info} />}
                {action && (
                    <button type="button" onClick={action.onClick} className="ml-auto shrink-0 font-semibold text-(--showdown-blue) hover:underline cursor-pointer">
                        {action.label}
                    </button>
                )}
            </div>
            {children}
        </div>
    );
}
