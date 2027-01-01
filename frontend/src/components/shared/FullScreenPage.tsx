import type { ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { useBodyScrollLock } from '../../hooks/useBodyScrollLock';
import { UnderToolbarFill } from './UnderToolbarFill';

/**
 * A page that covers the app's nav to get the whole window (the draft room, a league player).
 * Portaled to `<body>`: the app's `<main>` is its own stacking context, so a fixed layer inside it
 * would sit under the header. Locks the page behind it and fills under mobile Safari's toolbar,
 * like any full-screen overlay (see frontend/DESIGN.md).
 */
export function FullScreenPage({ children }: { children: ReactNode }) {
    useBodyScrollLock(true);
    return createPortal(
        <>
            <UnderToolbarFill zIndex={55} className="left-0 w-full bg-(--background-primary)" />
            <div className="fixed inset-0 z-55 flex flex-col overflow-y-auto bg-(--background-primary) text-(--text-primary)">
                {children}
            </div>
        </>,
        document.body,
    );
}

/** The bar pinned to the top of a `FullScreenPage`, with the way out. Under z-40, so a modal opened from the page covers it. */
export function FullScreenTopBar({ children }: { children: ReactNode }) {
    return <div className="sticky top-0 z-30 h-14 shrink-0 flex items-center gap-3 px-4 sm:px-6 border-b border-(--divider) bg-(--background-primary)">{children}</div>;
}
