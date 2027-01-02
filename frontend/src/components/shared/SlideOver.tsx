import { FaCaretDown } from 'react-icons/fa6';
import { FloatingActionButton, type FloatingSide } from './FloatingActionButton';
import { Heading } from './Heading';
import { PanelHeader } from './PanelHeader';
import { useBackgroundPointerLock } from '../../hooks/useBackgroundPointerLock';
import { useBodyScrollLock } from '../../hooks/useBodyScrollLock';
import { UnderToolbarFill } from './UnderToolbarFill';

type SlideOverProps = {
    isOpen: boolean;
    onClose: () => void;
    title?: string;
    children: React.ReactNode;
    /**
     * Optional element rendered below the title, inside the panel's fixed header
     * (not part of the scrollable content).
     */
    handleContent?: React.ReactNode;
    /** Corner for a bottom sheet's floating dismiss button - match the button that opened the panel. */
    dismissSide?: FloatingSide;
    /** Edge it slides in from: `bottom` (default, a ~90% tall sheet) or `right` (a full-height panel
     *  that leaves a strip of the page showing, for side content like comments). A panel from the right is
     *  closed by the X in its header, and a bottom sheet by the floating button, near the thumb that opened it. */
    side?: 'bottom' | 'right';
};

/**
 * Full-height mobile slideover: hidden until triggered, then slides up from the
 * bottom (or in from the right with `side="right"`) over a flat scrim. Unlike BottomSheet there's no drag
 * gesture or peek snap point — it's either open (~90% of the screen) or closed.
 * Dismiss via the backdrop, and the X in the header (`side="right"`) or a floating circular button
 * in a bottom corner (right unless `dismissSide` says otherwise). Hidden on lg+ (use the desktop panel instead).
 */
export function SlideOver({ isOpen, onClose, title, children, handleContent, dismissSide = 'right', side = 'bottom' }: SlideOverProps) {
    const fromRight = side === 'right';
    // Lock the background while open: overflow lock for scrolling, plus cutting pointer-events to
    // the page except the panel/backdrop themselves.
    useBodyScrollLock(isOpen);
    useBackgroundPointerLock(isOpen);

    return (
        <>
            {/* Backdrop — the same flat scrim as Modal; height uses the large viewport (lvh) so it
                bleeds under Safari mobile's translucent URL bar instead of leaving a gap. */}
            <div
                className={`
                    lg:hidden fixed top-0 left-0 right-0 h-lvh z-40
                    bg-black/50
                    transition-opacity duration-300
                    ${isOpen ? 'opacity-100 pointer-events-auto' : 'opacity-0 pointer-events-none'}
                `}
                onClick={onClose}
            />
            {isOpen && <UnderToolbarFill zIndex={40} className="left-0 w-full bg-black/50 lg:hidden" />}

            {/* Panel — slides in from fully off-screen. Height uses lvh (same reasoning as
                the backdrop) rather than dvh so it never exposes a gap at the bottom edge
                as Safari's URL bar animates. From the right, the padding ends the content above
                that bar and the home indicator, for anything pinned to the bottom. */}
            <div
                inert={!isOpen}
                className={`
                    lg:hidden fixed z-49
                    bg-(--background-primary) flex flex-col
                    transition-transform duration-300 ease-[cubic-bezier(0.32,0.72,0,1)]
                    ${fromRight
                        ? `top-0 right-0 pb-[calc(100lvh-100dvh+max(env(safe-area-inset-bottom),var(--keyboard-bottom)))] w-[88vw] max-w-md pt-[calc(env(safe-area-inset-top)+var(--keyboard-top))] shadow-overlay border-l border-(--divider)
                           ${isOpen ? 'translate-x-0 pointer-events-auto' : 'translate-x-full pointer-events-none'}`
                        : `bottom-0 left-0 right-0 pb-(--keyboard-bottom) rounded-t-card shadow-sheet border-t border-(--divider)
                           ${isOpen ? 'translate-y-0 pointer-events-auto' : 'translate-y-full pointer-events-none'}`}
                `}
                style={{ height: fromRight ? '100lvh' : '90lvh' }}
            >
                {fromRight ? (
                    <PanelHeader title={title} onClose={onClose}>{handleContent}</PanelHeader>
                ) : (title || handleContent) && (
                    <div className="flex flex-col items-center pt-3 pb-1 shrink-0">
                        {title && <Heading level="section">{title}</Heading>}
                        {handleContent && <div className="w-full mt-2">{handleContent}</div>}
                    </div>
                )}

                <div className="flex-1 min-h-0 overflow-y-auto overscroll-contain">
                    {children}
                </div>
            </div>

            {/* Floating circular dismiss button, in the same corner as the button that opened the panel */}
            {isOpen && !fromRight && (
                <FloatingActionButton side={dismissSide}>
                    <button
                        type="button"
                        onClick={onClose}
                        aria-label="Close"
                        className="
                            pointer-events-auto
                            w-12 h-12 rounded-full flex items-center justify-center
                            bg-(--showdown-red-fill) text-white
                            shadow-overlay
                            cursor-pointer hover:opacity-90 transition-opacity
                        "
                    >
                        <FaCaretDown className="text-[24px]" />
                    </button>
                </FloatingActionButton>
            )}
        </>
    );
}
