import type { ReactNode } from 'react';
import { FloatingPortal } from '@floating-ui/react';
import { FaEllipsis } from 'react-icons/fa6';
import { useAnchoredPopover } from '../../hooks/useAnchoredPopover';
import { buttonClass } from './buttonStyles';

export type MenuAction = {
    label: string;
    icon: ReactNode;
    onSelect: () => void;
    /** What it does, when the label doesn't say it all. */
    title?: string;
    /** Takes something away. */
    isDanger?: boolean;
};

type ActionMenuProps = {
    /** What the actions are for, e.g. "Actions for Red Sox". */
    label: string;
    actions: MenuAction[];
    disabled?: boolean;
};

/** A "⋯" button that opens a menu of an item's less-used actions. Nothing without any. */
export function ActionMenu({ label, actions, disabled = false }: ActionMenuProps) {
    const { isOpen, setIsOpen, setReferenceElement, setFloatingElement, floatingStyles } = useAnchoredPopover();
    if (actions.length === 0) return null;
    return (
        <>
            <button
                ref={setReferenceElement}
                type="button"
                onClick={() => setIsOpen(open => !open)}
                disabled={disabled}
                aria-label={label}
                aria-haspopup="menu"
                aria-expanded={isOpen}
                title="More actions"
                className={buttonClass('ghost', 'sm', 'px-2')}
            >
                <FaEllipsis />
            </button>
            {isOpen && (
                <FloatingPortal>
                    <div
                        ref={setFloatingElement}
                        role="menu"
                        aria-label={label}
                        style={floatingStyles}
                        className="z-50 min-w-48 max-w-[calc(100vw-1rem)] py-1 bg-(--background-secondary) border border-(--rule-strong) rounded-card shadow-overlay"
                    >
                        {actions.map(action => (
                            <button
                                key={action.label}
                                type="button"
                                role="menuitem"
                                title={action.title}
                                onClick={() => { setIsOpen(false); action.onSelect(); }}
                                className={`w-full flex items-center gap-2.5 px-3 py-2 text-left text-[13px] font-semibold cursor-pointer hover:bg-(--background-tertiary) ${action.isDanger ? 'text-(--red)' : 'text-(--text-primary)'}`}
                            >
                                <span aria-hidden className="w-4 flex justify-center shrink-0">{action.icon}</span> {action.label}
                            </button>
                        ))}
                    </div>
                </FloatingPortal>
            )}
        </>
    );
}
