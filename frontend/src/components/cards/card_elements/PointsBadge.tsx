import { getContrastTextColor } from "../../../functions/colors";

/**
 * A card's points as its roster slot costs them. When `cost` differs from `points` (a bench
 * multiplier, a two-way discount), the card's own points show crossed out before the cost.
 * Shared by every points plate: `PointsBadge`, `CardItem` and `CardItemCompact`.
 */
export function PointsValue({ points, cost, suffix = 'PT' }: { points: number; cost?: number | null; suffix?: string }) {
    const shownCost = cost == null ? points : Math.round(cost);
    if (shownCost === points) return <>{points} {suffix}</>;
    return (
        <span className="inline-flex items-center gap-0.5">
            <span className="line-through opacity-60">{points}</span>
            <span>{shownCost} {suffix}</span>
        </span>
    );
}

export default function PointsBadge({ points, cost, bg_color, textColor, className }: { points: number, cost?: number | null, bg_color?: string | null, textColor?: string, className?: string }) {
    return (
        <span
            className={`inline-flex items-center justify-center min-w-5 px-1 py-0.5 rounded-plate text-[9px] font-bold leading-none text-nowrap ${className ?? ''}`}
            style={
                { backgroundColor: bg_color ?? 'var(--secondary)/15', color: textColor ?? getContrastTextColor(bg_color ?? 'var(--secondary)/15') }}
        >
            <PointsValue points={points} cost={cost} />
        </span>
    );
}
