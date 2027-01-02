import { useEffect, type ReactNode } from 'react';
import { PanelHeader } from './PanelHeader';

type SideDrawerProps = {
    isOpen: boolean;
    onClose: () => void;
    title: string;
    subtitle?: string;
    /** Pinned under the title, outside the scrolling body (e.g. a section switcher). */
    headerContent?: ReactNode;
    /** Pinned to the bottom edge, outside the scrolling body. */
    footer?: ReactNode;
    /** Where its top edge sits: under the app header, unless the page has a bar of its own. */
    topClass?: string;
    children: ReactNode;
};

/**
 * Desktop (lg+) reference panel docked to the right edge, under the app header. Non-modal: no
 * scrim and no scroll lock, so the page beside it stays usable while it's open. Escape or the X
 * closes it. Hidden below lg; pair it with `SlideOver` there.
 */
export function SideDrawer({ isOpen, onClose, title, subtitle, headerContent, footer, topClass = 'top-10', children }: SideDrawerProps) {
    useEffect(() => {
        if (!isOpen) return;
        const handleEscape = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
        document.addEventListener('keydown', handleEscape);
        return () => document.removeEventListener('keydown', handleEscape);
    }, [isOpen, onClose]);

    return (
        <aside
            aria-label={title}
            aria-hidden={!isOpen}
            inert={!isOpen}
            className={`
                hidden lg:flex flex-col fixed ${topClass} bottom-(--keyboard-bottom) right-0 z-30 w-96
                bg-(--background-primary) border-l border-(--divider)
                transition-[translate,box-shadow] motion-reduce:duration-[1ms]
                ${isOpen
                    ? 'translate-x-0 shadow-overlay duration-300 ease-(--side-menu-ease)'
                    : 'translate-x-full shadow-none duration-200 ease-[cubic-bezier(0.32,0,0.67,0)]'}
            `}
        >
            <PanelHeader title={title} subtitle={subtitle} onClose={onClose}>{headerContent}</PanelHeader>
            <div className="flex-1 min-h-0 overflow-y-auto overscroll-contain">
                {children}
            </div>
            {footer && <div className="shrink-0 border-t border-(--divider) px-4 py-3">{footer}</div>}
        </aside>
    );
}
