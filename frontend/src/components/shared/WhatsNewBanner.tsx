import { FaXmark } from 'react-icons/fa6';
import { WHATS_NEW, WHATS_NEW_VERSION, type WhatsNewScreen } from './whatsNew';
import { useWhatsNew } from '../../hooks/useWhatsNew';

/**
 * Dismissable "What's New" popover pinned to the top right of a screen, listing that screen's
 * changes from `whatsNew.tsx`. Shows until dismissed or until the update's end date.
 */
export function WhatsNewBanner({ screen }: { screen: WhatsNewScreen }) {
    const { isOpen, dismiss } = useWhatsNew(screen);
    if (!isOpen) return null;

    return (
        <div className="fixed top-12 right-3 z-50 w-72 max-w-[calc(100vw-1.5rem)] rounded-card bg-(--showdown-blue-fill) border-b-2 border-(--showdown-red) text-white shadow-overlay overflow-hidden">
            <div className="flex items-center justify-between px-3 pt-2.5 pb-1">
                <span className="flex items-baseline gap-1.5">
                    <span className="font-display uppercase text-base leading-none">What's New</span>
                    <span className="text-[11px] font-semibold tabular-nums text-white/70">v{WHATS_NEW_VERSION}</span>
                </span>
                <button type="button" onClick={dismiss} aria-label="Dismiss" className="text-white/70 hover:text-white transition-colors cursor-pointer -mr-0.5">
                    <FaXmark size={13} />
                </button>
            </div>

            <div className="px-3 pb-3 flex flex-col gap-2">
                {WHATS_NEW[screen].map(({ Icon, text }) => (
                    <span key={text} className="flex items-start gap-1.5 text-sm leading-tight text-white/90">
                        <Icon className="opacity-75 shrink-0 mt-0.5" /> {text}
                    </span>
                ))}
            </div>
        </div>
    );
}
