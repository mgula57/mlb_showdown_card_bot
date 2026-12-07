/**
 * Small "ADV" pill pinned to a card's bottom edge, paired with the `card-advantage` glow class on
 * the card itself. Shared by `CardItem` and `CardItemCompact` so both flag the winner of a sim
 * plate appearance's advantage roll the same way. The parent must be `relative`.
 *
 * `isStatic` is the same tag without the halo or the pop, for a list that marks many past winners
 * at once (the play-by-play), where anything moving would compete with the board.
 */
export default function AdvantageBadge({ isStatic = false }: { isStatic?: boolean }) {
    return (
        <>
        {/* Sits at the card's box (the parent), behind it, so only its halo shows past the edges */}
        {!isStatic && <span aria-hidden className="card-advantage-glow pointer-events-none absolute inset-0 rounded-trading-card" />}
        <span
            aria-label="Won the advantage"
            className={`${isStatic ? "" : "advantage-badge-pop"} pointer-events-none absolute -bottom-2 left-1/2 z-10 -translate-x-1/2 rounded-plate bg-(--advantage) px-1.5 py-px text-[8px] font-bold uppercase leading-none tracking-wider text-black`}
        >
            ADV
        </span>
        </>
    );
}
