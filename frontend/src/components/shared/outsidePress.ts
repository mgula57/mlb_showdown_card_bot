/**
 * @fileoverview Helpers for floating menus that close on a press outside them.
 */

/**
 * Swallows the click that follows the press which just dismissed a menu, so a tap meant only to
 * close it doesn't also land on whatever sits beneath (e.g. a CardItem under a search-bar dropdown;
 * on touch screens the menu covers the list, so dismissing taps almost always hit a card).
 * Call it from the menu's outside `mousedown` handler, right as it closes.
 *
 * Only that one click is eaten: the guard drops at the next press, so a dismissing press that
 * turned into a scroll (no click) never eats a later tap.
 */
export function swallowNextClick() {
    const cleanup = () => {
        document.removeEventListener('click', swallow, true);
        document.removeEventListener('pointerdown', cleanup, true);
    };
    const swallow = (e: MouseEvent) => {
        e.preventDefault();
        e.stopPropagation();
        cleanup();
    };
    // Capture on the document runs before React's root listener, so the click never reaches React
    document.addEventListener('click', swallow, true);
    document.addEventListener('pointerdown', cleanup, true);
}
