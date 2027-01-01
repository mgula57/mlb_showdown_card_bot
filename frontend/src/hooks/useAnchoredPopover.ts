import { useEffect, useState } from 'react';
import { autoUpdate, flip, offset, shift, useFloating } from '@floating-ui/react';

/** A panel that opens under a button, lined up with its right edge and kept on screen. A press outside or Escape closes it.
 *  Put `setReferenceElement` on the button (or a wrapper) and `setFloatingElement` and `floatingStyles` on the panel. */
export function useAnchoredPopover() {
    const [isOpen, setIsOpen] = useState(false);
    // Elements held in state (not floating-ui's refs) so render never reads a ref
    const [referenceElement, setReferenceElement] = useState<HTMLElement | null>(null);
    const [floatingElement, setFloatingElement] = useState<HTMLElement | null>(null);
    const { floatingStyles } = useFloating({
        open: isOpen,
        elements: { reference: referenceElement, floating: floatingElement },
        placement: 'bottom-end',
        strategy: 'fixed',
        middleware: [offset(6), flip({ padding: 8 }), shift({ padding: 8 })],
        whileElementsMounted: autoUpdate,
    });

    useEffect(() => {
        if (!isOpen) return;
        const handlePointerDown = (event: PointerEvent) => {
            const target = event.target as Node;
            if (referenceElement?.contains(target) || floatingElement?.contains(target)) return;
            setIsOpen(false);
        };
        const handleKeyDown = (event: KeyboardEvent) => {
            if (event.key === 'Escape') setIsOpen(false);
        };
        document.addEventListener('pointerdown', handlePointerDown);
        document.addEventListener('keydown', handleKeyDown);
        return () => {
            document.removeEventListener('pointerdown', handlePointerDown);
            document.removeEventListener('keydown', handleKeyDown);
        };
    }, [isOpen, referenceElement, floatingElement]);

    return { isOpen, setIsOpen, setReferenceElement, setFloatingElement, floatingStyles };
}
