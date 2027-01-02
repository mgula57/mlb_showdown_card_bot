import type { ReactNode } from 'react';

import { useMediaQuery } from '../../hooks/useMediaQuery';
import { SideDrawer } from './SideDrawer';
import { SlideOver } from './SlideOver';

type RightPanelProps = {
    isOpen: boolean;
    onClose: () => void;
    title: string;
    /** Under the title, desktop only. */
    subtitle?: string;
    /** Desktop only: where its top edge sits, on a page with a top bar of its own (see `SideDrawer`). */
    topClass?: string;
    /** The children lay out the whole body themselves and scroll inside it, like a chat. */
    fillsHeight?: boolean;
    children: ReactNode;
};

/** A panel that comes in from the right on every screen: a docked `SideDrawer` on desktop (lg+), a
 *  `SlideOver` from the right below it. Stays mounted while closed, so reopening it is instant. */
export function RightPanel({ isOpen, onClose, title, subtitle, topClass, fillsHeight = false, children }: RightPanelProps) {
    const isDesktop = useMediaQuery('(min-width: 1024px)');

    const body = fillsHeight ? children : <div className="px-4 py-4">{children}</div>;

    if (isDesktop) {
        return (
            <SideDrawer isOpen={isOpen} onClose={onClose} title={title} subtitle={subtitle} topClass={topClass}>
                {body}
            </SideDrawer>
        );
    }
    return (
        <SlideOver isOpen={isOpen} onClose={onClose} title={title} side="right">
            {body}
        </SlideOver>
    );
}
