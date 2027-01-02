/**
 * @fileoverview Keeps `--keyboard-top` and `--keyboard-bottom` (index.css) matching the phone or tablet's
 * on-screen keyboard.
 *
 * The keyboard covers the page without resizing it: `dvh` and `position: fixed` still measure the whole
 * screen, and iOS may also slide the page up under the top edge to show the focused field. Only
 * `visualViewport` knows what's left in view. `--keyboard-bottom` is how much is covered at the bottom and
 * `--keyboard-top` how much has slid off the top; both are 0px with no keyboard.
 */

/** Less than this is a browser toolbar coming or going, not a keyboard. */
const MIN_KEYBOARD_HEIGHT = 120;

const NON_TEXT_INPUTS = ['button', 'checkbox', 'color', 'file', 'image', 'radio', 'range', 'reset', 'submit'];

function isTyping(): boolean {
    const element = document.activeElement;
    if (element instanceof HTMLInputElement) return !NON_TEXT_INPUTS.includes(element.type);
    return element instanceof HTMLTextAreaElement || element instanceof HTMLSelectElement || (element instanceof HTMLElement && element.isContentEditable);
}

/** Call once, when the app starts. */
export function trackKeyboardInsets(): void {
    const viewport = window.visualViewport;
    if (!viewport) return;
    const root = document.documentElement;
    let wasOpen = false;

    const update = () => {
        const hidden = root.clientHeight - viewport.height;
        // Pinching in shrinks the visual viewport too
        const isOpen = isTyping() && Math.abs(viewport.scale - 1) < 0.01 && hidden > MIN_KEYBOARD_HEIGHT;
        if (!isOpen && !wasOpen) return;
        const top = isOpen ? Math.max(0, viewport.offsetTop) : 0;
        root.style.setProperty('--keyboard-top', `${Math.round(top)}px`);
        root.style.setProperty('--keyboard-bottom', `${isOpen ? Math.max(0, Math.round(hidden - top)) : 0}px`);
        // An overlay that just got shorter can leave the field out of view
        if (isOpen && !wasOpen) requestAnimationFrame(() => document.activeElement?.scrollIntoView({ block: 'nearest' }));
        wasOpen = isOpen;
    };
    viewport.addEventListener('resize', update);
    viewport.addEventListener('scroll', update);
}
