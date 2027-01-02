import type { ReactNode } from 'react';
import { FaXmark } from 'react-icons/fa6';
import { Heading } from './Heading';

type PanelHeaderProps = {
    title?: string;
    subtitle?: string;
    onClose: () => void;
    /** Under the title, pinned with it (e.g. a section switcher). */
    children?: ReactNode;
};

/** The top of a panel that comes in from the right: its title, and the X that closes it. */
export function PanelHeader({ title, subtitle, onClose, children }: PanelHeaderProps) {
    return (
        <div className="flex flex-col gap-3 px-4 pt-3 pb-3 border-b border-(--divider) shrink-0">
            <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                    {title && <Heading level="section" fit>{title}</Heading>}
                    {subtitle && <p className="text-[12px] text-(--text-secondary) mt-0.5">{subtitle}</p>}
                </div>
                {/* The negative margin gives a finger more to hit without making the header taller */}
                <button
                    type="button"
                    onClick={onClose}
                    aria-label="Close"
                    className="-m-2.5 p-2.5 text-(--text-secondary) hover:text-(--text-primary) text-xl cursor-pointer"
                >
                    <FaXmark />
                </button>
            </div>
            {children}
        </div>
    );
}
