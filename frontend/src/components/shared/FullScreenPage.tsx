import type { ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { FaXmark } from 'react-icons/fa6';
import { useBodyScrollLock } from '../../hooks/useBodyScrollLock';
import IconButton from './IconButton';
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
            <div className="fixed inset-x-0 top-(--keyboard-top) bottom-(--keyboard-bottom) z-55 flex flex-col overflow-y-auto bg-(--background-primary) text-(--text-primary)">
                {children}
            </div>
        </>,
        document.body,
    );
}

type FullScreenTopBarProps = {
    children: ReactNode;
    onClose: () => void;
    /** What the X closes, for screen readers ("Close draft"). */
    closeLabel: string;
};

/** The bar pinned to the top of a `FullScreenPage`, ending in the X that closes it. Under z-40, so a modal opened from the page covers it. */
export function FullScreenTopBar({ children, onClose, closeLabel }: FullScreenTopBarProps) {
    return (
        <div className="sticky top-0 z-30 h-14 shrink-0 flex items-center gap-3 px-4 sm:px-6 border-b border-(--divider) bg-(--background-primary)">
            <div className="flex flex-1 items-center gap-3 min-w-0">{children}</div>
            <IconButton icon={<FaXmark className="text-[18px]" />} label={closeLabel} onClick={onClose} className="shrink-0" />
        </div>
    );
}
