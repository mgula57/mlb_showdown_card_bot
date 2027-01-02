import type { ReactNode } from 'react';

/**
 * Mobile-only floating button slot in the bottom-right corner of the screen. Give the
 * child button `shadow-overlay` so it stays legible over busy scrolling content (e.g. a wall of
 * card results).
 *
 * The slot ignores pointer events; give the child `pointer-events-auto`.
 */
export function FloatingActionButton({ children, hideAt = 'lg' }: {
    children: ReactNode;
    /** Breakpoint at which the slot hides (the desktop layout takes over) - `lg` by default, or
     *  `split` for pages that switch to side-by-side at `--breakpoint-split`. */
    hideAt?: 'lg' | 'split';
}) {
    return (
        <div className={`${hideAt === 'split' ? 'split:hidden' : 'lg:hidden'} fixed bottom-0 right-0 z-50 w-24 h-24 flex items-center justify-center pointer-events-none`}>
            {children}
        </div>
    );
}
