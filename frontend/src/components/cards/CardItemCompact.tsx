import type { ShowdownBotCard, ShowdownBotCardCompact } from "../../api/showdownBotCard";
import type { CardDatabaseRecord } from "../../api/card_db/cardDatabase";
import CardCommand from "./card_elements/CardCommand";
import { cardSecondaryStyle, getContrastTextColor } from "../../functions/colors";
import { formatYear } from "../../functions/formatters";
import { FaCaretDown, FaCaretUp, FaHatWizard, FaMinus, FaWandMagicSparkles } from "react-icons/fa6";
import { Plate } from '../shared/Plate';
import { SetBadge } from '../shared/SetBadge';
import { defenseAtPosition, fieldingAtPosition } from "../shared/DefenseUtils";
import CardIcon from "./card_elements/CardIcon";
import AdvantageBadge from "./card_elements/AdvantageBadge";
import ChartVersionBadge from "./card_elements/ChartVersionBadge";
import { getFirstName, getLastName, getFirstInitial } from "../../functions/names"
import { useLayoutEffect, useRef, type Ref } from "react";
import { PointsValue } from './card_elements/PointsBadge';
import TwoWayBadge from "./card_elements/TwoWayBadge";
import type { TwoWaySide } from "../../domain/twoWay";

// =============================================================================
// TYPES
// =============================================================================

// Icons sit inline after the name when the full name and icons fit on the row, otherwise in the
// top-right corner. One observer fits every compact card, so a list mounting a page of cards does
// all its style writes, then all its reads, then all its writes (one forced layout per batch
// instead of two per card).
type NameIconsFit = { name: HTMLElement; icons: HTMLElement };
const nameIconsFits = new Map<Element, NameIconsFit>();
let nameIconsObserver: ResizeObserver | null = null;
let fontsRefitPending = false;

function fitNameIcons(rows: Iterable<Element>) {
    const items = [...rows].flatMap(row => {
        const fit = nameIconsFits.get(row);
        return fit ? [{ row, ...fit }] : [];
    });
    // Measure each name at its natural width with the icons out of the flow
    items.forEach(({ name, icons }) => { icons.dataset.inline = 'false'; name.style.flexShrink = '0'; });
    const inline = items.map(({ row, name, icons }) => {
        const iconsWidth = icons.getBoundingClientRect().width;
        return iconsWidth > 0 && name.getBoundingClientRect().width + iconsWidth + 4 <= row.clientWidth;
    });
    items.forEach(({ name, icons }, i) => { name.style.flexShrink = ''; icons.dataset.inline = String(inline[i]); });
}

/** Fits the row now (the observer's first callback runs before paint) and whenever it resizes. */
function observeNameIcons(row: HTMLElement, fit: NameIconsFit): () => void {
    nameIconsObserver ??= new ResizeObserver(entries => fitNameIcons(entries.map(entry => entry.target)));
    nameIconsFits.set(row, fit);
    nameIconsObserver.observe(row);
    // Names measured before the display font loads are too narrow, so refit everything once it does
    if (document.fonts?.status === 'loading' && !fontsRefitPending) {
        fontsRefitPending = true;
        document.fonts.ready
            .then(() => fitNameIcons(nameIconsFits.keys()))
            .catch(() => { /* fonts API unavailable */ })
            .finally(() => { fontsRefitPending = false; });
    }
    return () => {
        nameIconsObserver?.unobserve(row);
        nameIconsFits.delete(row);
    };
}

/** The team/year and points badges under a compact card's name: the card's condensed bold face, like the plates beside the name on a full card. */
const STAT_BADGE_CLASS = 'font-display-upright uppercase text-[10px] leading-none shrink-0 rounded-plate px-0.75 py-0.5';

export type CardItemActionButton = {
    icon: React.ReactNode;
    onClick: () => void;
    /** aria-label for the action button */
    label?: string;
    /** `primary` makes it the navy raised action (e.g. "Add" from a search); default is a quiet icon button. Full-size cards only. */
    emphasis?: 'quiet' | 'primary';
    placement?: 'left' | 'right'; // Optionally change which side the button appears on
    /** Greys out the button and blocks clicks — e.g. while a previous pick is still saving. */
    disabled?: boolean;
    /** Tooltip / aria-label while disabled. Defaults to "Saving your last pick…". */
    disabledLabel?: string;
    /** `prominent` (full-size cards only): a filled pill that shows `label` beside the icon when
     *  the card is wide enough - for the page's main action, e.g. Draft. Defaults to `icon`. */
    variant?: 'icon' | 'prominent';
    /** Look of a `prominent` button: `feature` (the default, the screen's headline action like
     *  Draft), `secondary` (a bordered toggle that's off) or `gold` (a toggle that's on, e.g. Queued). */
    tone?: 'feature' | 'secondary' | 'gold';
};

type CardItemCompactProps = {
    card?: ShowdownBotCardCompact | null;
    className?: string;
    isSelected?: boolean;
    isLoading?: boolean;
    onClick?: () => void;
    /** Optional action button shown in the top-right corner */
    actionButton?: CardItemActionButton;
    /** Show defense only for this position (e.g. 'SS', 'CF'). Falls back to full string. */
    fieldPosition?: string;
    /** Optional override for the player's defensive rating at the specified field position */
    detailStat1Category?: 'defense' | 'hr' | 'outs' | 'speed';
    /** Always hide the set icon and defense/handedness row, regardless of container width */
    hideDetails?: boolean;
    /** Effective points multiplier (e.g. bench multiplier). When set and != 1, shows the original points crossed out next to the effective value. */
    ptsMultiplier?: number;
    /** What the shown points cost in the card's roster slot (bench multiplier, two-way discount).
     *  Shows the points crossed out next to it when they differ; wins over `ptsMultiplier`. */
    ptsCost?: number;
    /** Hide the CardCommand badge — for layouts too tight for it (e.g. on-field markers). Also hides the set icon, which leans on the same badge for context. */
    hideCommand?: boolean;
    /** Hide the team/points row, leaving just the name and (if shown) the detail-stat row */
    hideTeamPoints?: boolean;
    /** For pitchers with detailStat1Category 'defense': show this in-game IP instead of the card's season IP (e.g. a live boxscore line) */
    liveIp?: number | string | null;
    /** Override the card's border color, e.g. to distinguish offense/defense on a field diagram. Any CSS color value. */
    accentColor?: string;
    /** Optional background settings for the card container, e.g., "bg-secondary" */
    backgroundSettings?: string;
    /** Highlights the card as the winner of a sim plate appearance's advantage roll. */
    hasAdvantage?: boolean;
    /** A stat shown in place of the command badge (or, with `placement: 'corner'`, in the set
     *  icon's bottom-left slot under it), always visible — e.g. the runner's tested speed on a sim steal. */
    statBadge?: CardItemStatBadge;
    /** Two-way cards: the side the slot uses (a lineup slot hits, a rotation slot pitches). Omitted,
     *  the card shows both commands and the hitting + pitching total. */
    twoWaySide?: TwoWaySide;
    /** One side of a two-way card on its own, e.g. a team slot holding a search row's side: shows the TWP badge */
    isTwoWaySide?: boolean;
    /** A release card that has left its release, and only stays on teams that already had it */
    isRetired?: boolean;
};

export type CardItemStatBadge = {
    label: string;
    value: string | number;
    /** 'command' (default) replaces the command badge; 'corner' replaces the set icon in the
     *  bottom-left corner (label stacked over value + trend) and keeps the command badge. */
    placement?: 'command' | 'corner';
    /** Colored caret against a reference value (e.g. the player's real-life stat) — green when the
     *  direction is good for the stat, red when bad. Structurally a `computeDiff` result. */
    trend?: { direction: 'up' | 'down' | 'flat'; isGood: boolean };
    /** Hover text, e.g. the reference value the trend compares against. */
    title?: string;
};

/** The colored up/down/flat caret for a stat badge's `trend` - also used beside names in the sim stat tables. */
export function StatBadgeTrend({ trend }: { trend: NonNullable<CardItemStatBadge['trend']> }) {
    const color = trend.direction === 'flat' ? 'text-(--text-tertiary)' : trend.isGood ? 'text-(--green)' : 'text-(--red)';
    return (
        <span className={`flex items-center ${color}`}>
            {trend.direction === 'up' && <FaCaretUp className="text-[10px]" />}
            {trend.direction === 'down' && <FaCaretDown className="text-[10px]" />}
            {trend.direction === 'flat' && <FaMinus className="text-[7px]" />}
        </span>
    );
}

// =============================================================================
// COMPONENT
// =============================================================================

function getDefenseDisplay(card: ShowdownBotCardCompact | null | undefined, fieldPosition?: string, liveIp?: number | string | null): string | number {
    if (!card) return 'N/A';
    if (card.is_pitcher) return `IP ${liveIp ?? card.ip ?? 0}`;
    if (fieldPosition === 'DH') return 'DH';

    // Out of position (any hitter can play first) reads as the penalty: "1B-1"
    const defAtPos = fieldingAtPosition(card.positions_and_defense, fieldPosition || '');
    if (defAtPos !== null) return `${fieldPosition}${defAtPos >= 0 ? '+' : ''}${defAtPos}`;
    return defenseAtPosition(card.positions_and_defense, fieldPosition || '') || card.positions_and_defense_string || 'N/A';
}

const CardItemCompactIcons = ({ className, iconsList, color, textColor, cardId, ref }: { className?: string; iconsList: string[]; color: string; textColor: string; cardId: string; ref?: Ref<HTMLDivElement> }) => {
    return (
        <div ref={ref} className={`flex gap-0.5 ${className || ''}`}>
            {iconsList.map((icon, index) => (
                <CardIcon 
                    key={`${cardId}-icon-${index}`} 
                    color={color} 
                    textColor={textColor} 
                    value={icon} 
                    circleSize={((iconsList?.length ?? 0) > 2 ? "3" : "4")}
                    textSize={(iconsList?.length ?? 0) > 2 ? 8 : 9} 
                />
            ))}
        </div>
    );
};

export const CardItemCompact = ({
    card: cardProp,
    className,
    isSelected,
    isLoading,
    onClick,
    actionButton,
    fieldPosition,
    detailStat1Category,
    hideDetails,
    ptsMultiplier,
    ptsCost,
    hideCommand,
    hideTeamPoints,
    liveIp,
    accentColor,
    backgroundSettings,
    hasAdvantage,
    statBadge,
    twoWaySide,
    isTwoWaySide = false,
    isRetired = false,
}: CardItemCompactProps) => {

    // Two-way: in a slot the card shows that side; otherwise both commands and the total points
    const isTwoWay = !!cardProp?.two_way;
    const card = twoWaySide === 'pitching' && cardProp?.two_way ? cardProp.two_way : cardProp;
    const pitchingSide = isTwoWay && !twoWaySide ? cardProp?.two_way : undefined;
    const shownPoints = pitchingSide && card ? card.points + pitchingSide.points : card?.points;

    const primaryColor = (['NYM', 'SDP', 'JPN'].includes(card?.team || 'N/A')
        ? card?.color_secondary
        : card?.color_primary) || 'rgb(0, 0, 0)';

    const secondaryColor = (['NYM', 'SDP', 'JPN'].includes(card?.team || 'N/A')
        ? card?.color_primary
        : card?.color_secondary) || 'rgb(0, 0, 0)';

    const pointsBadgeStyle = cardSecondaryStyle(secondaryColor, card?.team, card?.set);

    const teamStyle = {
        backgroundColor: primaryColor,
        color: getContrastTextColor(primaryColor),
    };

    const isClickable = onClick !== undefined;

    // Neutral hairline; selection is a navy outline (see frontend/DESIGN.md). `accentColor`
    // still overrides the border color inline.
    const borderSettings = isSelected
        ? 'border border-(--showdown-blue) ring-1 ring-(--showdown-blue)'
        : `border border-(--divider)${isClickable ? ' hover:border-(--rule-strong)' : ''}`;

    const isRedacted = card?.isEmpty || false;
    const commandStatBadge = statBadge && statBadge.placement !== 'corner' ? statBadge : undefined;
    const cornerStatBadge = statBadge?.placement === 'corner' ? statBadge : undefined;
    // A card too narrow for its bottom row (a field on a phone) has room for the corner badge or the command, not both
    const commandVisibility = cornerStatBadge ? 'invisible @[95px]:visible' : '';

    const shownCost = ptsCost ?? (ptsMultiplier && shownPoints != null ? shownPoints * ptsMultiplier : undefined);

    // Name
    const firstInitial = getFirstInitial(card?.name);
    const firstName = getFirstName(card?.name);
    const lastName = getLastName(card?.name);

    const nameRowRef = useRef<HTMLDivElement>(null);
    const nameRef = useRef<HTMLSpanElement>(null);
    const iconsRef = useRef<HTMLDivElement>(null);
    const iconsKey = card?.icons_list?.join(',') ?? '';

    useLayoutEffect(() => {
        const row = nameRowRef.current;
        const name = nameRef.current;
        const icons = iconsRef.current;
        if (!row || !name || !icons) return;
        // Re-observing on a name/icons change refits it, since observe() always reports once
        return observeNameIcons(row, { name, icons });
    }, [card?.name, iconsKey, isRedacted]);

    return (
        <div
            role={onClick ? 'button' : undefined}
            tabIndex={onClick ? 0 : undefined}
            onClick={onClick}
            onKeyDown={onClick ? (e) => { if (e.key === 'Enter' || e.key === ' ') onClick(); } : undefined}
            style={accentColor ? { borderColor: accentColor } : undefined}
            className={`
                ${className || ''}
                relative @container
                w-full min-w-0
                flex items-top gap-2
                rounded-trading-card pl-1 py-1
                ${backgroundSettings || 'bg-secondary'}
                ${borderSettings}
                ${hasAdvantage ? 'card-advantage' : ''}
                ${onClick ? 'cursor-pointer' : 'cursor-default'}
            `}
        >
            {hasAdvantage && <AdvantageBadge />}
            {/* A stat badge takes the command's slot — e.g. the runner's tested speed on a sim steal. */}
            {commandStatBadge ? (
                <div title={commandStatBadge.title} className="self-center shrink-0 flex flex-col items-center gap-0.5 rounded-plate bg-(--background-primary)/60 px-1.5 py-1">
                    <span className="text-[7px] font-bold uppercase leading-none tracking-wider text-(--tertiary)">{commandStatBadge.label}</span>
                    <span className="flex items-center font-display-upright text-[13px] leading-none tabular-nums text-(--text-primary)">
                        {commandStatBadge.value}
                        {commandStatBadge.trend && <StatBadgeTrend trend={commandStatBadge.trend} />}
                    </span>
                </div>
            ) : !hideCommand && pitchingSide ? (
                // Both sides: On-Base over Control
                <div className={`shrink-0 flex flex-col gap-0.5 ${commandVisibility}`}>
                    <CardCommand isPitcher={false} primaryColor={primaryColor} secondaryColor={secondaryColor} command={card?.command} team={card?.team || 'N/A'} className="w-5 h-5" />
                    <CardCommand isPitcher primaryColor={primaryColor} secondaryColor={secondaryColor} command={pitchingSide.command} team={card?.team || 'N/A'} className="w-5 h-5" />
                </div>
            ) : !hideCommand && (
                <CardCommand
                    isPitcher={card?.is_pitcher || false}
                    primaryColor={primaryColor}
                    secondaryColor={secondaryColor}
                    command={card?.command}
                    team={card?.team || 'N/A'}
                    className={`w-5 h-5 @[75px]:w-6 @[75px]:h-6 shrink-0 ${hideDetails ? '' : '@[70px]:mt-0.5'} ${commandVisibility}`}
                />
            )}

            <div className="min-w-0 flex-1 flex flex-col justify-center gap-0.5 text-left">
                <div ref={nameRowRef} className={`flex gap-x-0.5 font-display-upright uppercase text-[13px] leading-none text-(--text-primary) overflow-x-scroll scrollbar-hide truncate ${isRedacted ? 'redacted' : ''}`}>
                    <span ref={nameRef} className="flex gap-x-0.5 min-w-0">
                    {isRedacted 
                        ? 'REDACTED NAME' 
                        : 
                            <>
                                {/* First Initial */}
                                <span className={`hidden @[95px]:flex @[110px]:hidden`}>{firstInitial}. </span>

                                {/* Full First Name */}
                                {firstName !== 'TBD' && (
                                    <span className={`hidden @[110px]:flex`}>{firstName} </span>
                                )}
                            
                                {/* Last Name */}
                                <span className={`max-w-15 truncate @[95px]:max-w-full`}>{lastName} </span>
                            </>
                    }
                    </span>
                    <CardItemCompactIcons
                        ref={iconsRef}
                        className="absolute -top-2 -right-0.5 shrink-0 data-[inline=true]:static data-[inline=true]:ml-0.5"
                        cardId={card?.id || 'card'}
                        iconsList={card?.icons_list || []}
                        color={pointsBadgeStyle.backgroundColor}
                        textColor={pointsBadgeStyle.color}
                    />
                </div>
                {!hideTeamPoints && (
                    <div className="hidden @[75px]:flex items-center gap-1 min-w-0 overflow-x-scroll scrollbar-hide">
                        <div
                            className={`flex ${STAT_BADGE_CLASS} ${isRedacted ? 'redacted' : ''}`}
                            style={isRedacted ? undefined : teamStyle}
                        >
                            {card?.team || 'N/A'}
                            <span className="hidden @[100px]:block @[130px]:hidden ml-0.5"> {formatYear(card?.year || '-', true)}</span>
                            <span className="hidden @[130px]:block ml-0.5"> {formatYear(card?.year || '-')}</span>
                        </div>
                        <div
                            className={`hidden @[80px]:flex ${STAT_BADGE_CLASS} tabular-nums text-nowrap ${isRedacted ? 'redacted' : ''}`}
                            style={isRedacted ? undefined : pointsBadgeStyle}
                        >
                            {shownPoints != null ? <PointsValue points={shownPoints} cost={shownCost} /> : '-- PT'}
                            <span className="hidden @[120px]:block">S</span>
                        </div>
                        {(isTwoWay || isTwoWaySide) && <TwoWayBadge size="xs" iconOnly className="hidden @[90px]:flex" />}
                        {isRetired && <Plate variant="outline" size="xs" title="No longer in its release" className="hidden @[90px]:flex">Retired</Plate>}
                        <ChartVersionBadge chartVersion={card?.chart_version} className="hidden @[110px]:flex text-[8px] px-0.5 rounded-plate" />
                    </div>
                )}
                {!hideDetails && (
                    <>
                        {(detailStat1Category === 'defense' && !card?.is_pitcher && hideTeamPoints) && (
                            <div className="hidden @[70px]:block @[95px]:hidden fixed top-1/2 translate-y-[-50%] right-0 text-[9px] bg-(--text-primary)/50 tracking-tight font-bold text-(--text-tertiary) truncate text-nowrap px-1">
                                {(detailStat1Category === undefined || detailStat1Category === 'defense') && getDefenseDisplay(card, fieldPosition, liveIp)}
                            </div>
                        )}
                        <div className={`hidden @[95px]:flex text-[9px] tracking-tight w-full font-bold text-(--text-tertiary) truncate text-nowrap overflow-x-scroll scrollbar-hide ${isRedacted ? 'redacted' : ''}`}>
                            {isRedacted ? '--- • ---' : (
                                <>
                                    {/* STAT 1 */}
                                    {(detailStat1Category === undefined || detailStat1Category === 'defense') && getDefenseDisplay(card, fieldPosition, liveIp)}
                                    {detailStat1Category === 'hr' && (`${card?.hr_range?.split('–')[0].split('+')[0]}+ HR`).replace('—+', '–')}
                                    {detailStat1Category === 'outs' && (`${card?.outs} OUT`)}
                                    {detailStat1Category === 'speed' && (`SPD ${card?.speed ?? '-'}`)}

                                    {/* OUTS/SPEED */}
                                    <span className="hidden @[90px]:flex">
                                        <span className="px-0.5 opacity-50">•</span>
                                        {card?.is_pitcher ? `${card.outs} OUT` : `SPD ${card?.speed || '-'}`}
                                    </span>

                                    {/* HANDEDNESS, or the pitching side's IP on a two-way card */}
                                    <span className="hidden @[110px]:flex">
                                        <span className="px-0.5 opacity-50">•</span>
                                        {pitchingSide ? `IP ${pitchingSide.ip ?? 0}` : card?.is_pitcher ? `${card?.hand}HP` : `${card?.hand}H`}
                                    </span>
                                </>
                            )}
                        </div>
                    </>
                )}
            </div>

            {/* Absolute positioned elements */}
            {cornerStatBadge && !isRedacted ? (
                <div
                    title={cornerStatBadge.title ?? cornerStatBadge.label}
                    className="absolute bottom-0.5 left-0.5 flex flex-col items-start gap-px rounded-plate bg-(--background-primary)/60 px-0.5 py-px leading-none"
                >
                    <span className="text-[7px] font-bold uppercase tracking-wider text-(--text-tertiary)">{cornerStatBadge.label}</span>
                    <span className="flex items-center">
                        <span className="font-display-upright text-[10px] tabular-nums text-(--text-primary)">{cornerStatBadge.value}</span>
                        {cornerStatBadge.trend && <StatBadgeTrend trend={cornerStatBadge.trend} />}
                    </span>
                </div>
            ) : !hideDetails && !isRedacted && !hideCommand && !commandStatBadge && (
                <div className="hidden @[95px]:block absolute bottom-0 left-0.5 rounded-plate">
                    <SetBadge set={card?.set || ''} abbreviated size="sm" />
                </div>
            )}

            {card?.source === 'WOTC' && (
                <FaHatWizard className="absolute bottom-1 right-1 w-3 h-3 text-(--secondary) bg-(--background-primary)/50" title="WOTC Card" />
            )}
            {card?.source === 'CUSTOM' && (
                <FaWandMagicSparkles className="absolute bottom-1 right-1 w-3 h-3 text-(--secondary)" title="Custom Card" />
            )}

            {/* Optional action button — top corner */}
            {actionButton && (
                <button
                    type="button"
                    disabled={actionButton.disabled}
                    aria-label={actionButton.disabled ? actionButton.disabledLabel ?? 'Saving your last pick…' : actionButton.label}
                    title={actionButton.disabled ? actionButton.disabledLabel ?? 'Saving your last pick…' : undefined}
                    onClick={(e) => { e.stopPropagation(); if (!actionButton.disabled) actionButton.onClick(); }}
                    className={`
                        absolute -top-2 ${actionButton.placement === 'left' ? '-left-2' : '-right-2'}
                        flex items-center justify-center
                        w-5 h-5 rounded-control
                        text-(--text-tertiary)
                        transition-colors
                        ${actionButton.disabled
                            ? 'opacity-40 cursor-not-allowed'
                            : 'cursor-pointer hover:bg-(--background-quaternary) hover:text-(--text-primary)'}
                    `}
                >
                    {actionButton.icon}
                </button>
            )}

            {isLoading && (
                <div className="absolute inset-0 flex items-center justify-center gap-1 rounded-[inherit] bg-(--background-secondary)/80">
                    <span className="w-1.5 h-1.5 rounded-full bg-(--secondary) animate-bounce" style={{ animationDelay: '0ms' }} />
                    <span className="w-1.5 h-1.5 rounded-full bg-(--secondary) animate-bounce" style={{ animationDelay: '150ms' }} />
                    <span className="w-1.5 h-1.5 rounded-full bg-(--secondary) animate-bounce" style={{ animationDelay: '300ms' }} />
                </div>
            )}
        </div>
    );
};

/** Placeholder shaped like `CardItemCompact`. `animated={false}` gives a still placeholder, e.g. behind an empty state. */
export function CardItemCompactSkeleton({ className, animated = true }: { className?: string; animated?: boolean }) {
    return (
        <div aria-hidden className={`${className ?? ''} w-full min-w-0 flex items-start gap-2 rounded-trading-card pl-1 pr-2 py-1 border border-(--divider) ${animated ? 'animate-pulse' : ''}`}>
            <div className="w-6 h-6 mt-0.5 rounded-full bg-(--background-tertiary) shrink-0" />
            <div className="flex-1 min-w-0 flex flex-col gap-1">
                <div className="h-3 w-3/4 rounded-plate bg-(--background-tertiary)" />
                <div className="h-3 w-1/2 rounded-plate bg-(--background-tertiary)" />
                <div className="h-2 w-2/3 rounded-plate bg-(--background-tertiary)" />
            </div>
        </div>
    );
}

// =============================================================================
// WRAPPER VARIANTS
// =============================================================================

type CardItemCompactFromCardProps = {
    card?: ShowdownBotCard | null;
    className?: string;
    fieldPosition?: string;
    hideDetails?: boolean;
    detailStat1Category?: 'defense' | 'hr' | 'outs' | 'speed';
    isSelected?: boolean;
    onClick?: () => void;
    actionButton?: CardItemActionButton;
    hideCommand?: boolean;
    hideTeamPoints?: boolean;
    liveIp?: number | string | null;
    accentColor?: string;
    backgroundSettings?: string;
    hasAdvantage?: boolean;
    statBadge?: CardItemStatBadge;
    twoWaySide?: TwoWaySide;
};

/** Maps a full card to the compact shape, including a two-way card's pitching side */
const compactFromCard = (card: ShowdownBotCard | null | undefined): ShowdownBotCardCompact => {
    const primaryColor = (['NYM', 'SDP', 'JPN'].includes(card?.wbc_team || card?.team || 'N/A')
        ? card?.image.color_secondary
        : card?.image.color_primary) || 'rgb(0, 0, 0)';

    const secondaryColor = (['NYM', 'SDP', 'JPN'].includes(card?.wbc_team || card?.team || 'N/A')
        ? card?.image.color_primary
        : card?.image.color_secondary) || 'rgb(0, 0, 0)';

    return {
        id: `${card?.wbc_year || card?.year || '----'}-${card?.bref_id || card?.mlb_id || '---'}`,
        name: card?.name || 'Unknown Player',
        year: card?.wbc_year || card?.year || '----',
        team: card?.wbc_team || card?.team || 'N/A',
        set: card?.set || '---',
        points: card?.points ?? 0,
        command: card?.chart.command || 0,
        outs: card?.chart.outs_full || 0,
        is_pitcher: card?.chart.is_pitcher || false,
        color_primary: primaryColor,
        color_secondary: secondaryColor,
        positions_and_defense_string: card?.positions_and_defense_string || '',
        positions_and_defense: card?.positions_and_defense || {},
        ip: card?.ip || 0,
        speed: card?.speed.speed || null,
        icons_list: card?.icons || [],
        hand: card?.hand || null,
        hr_range: card?.chart.ranges.HR || null,
        source: card?.is_wotc ? 'WOTC' : 'BOT',
        isEmpty: card == null || card === undefined,
        chart_version: card?.chart_version,
        two_way: card?.two_way ? compactFromCard(card.two_way) : null,
    };
};

export const CardItemCompactFromCard = ({ card, className, fieldPosition,  hideDetails, detailStat1Category, isSelected, onClick, actionButton, hideCommand, hideTeamPoints, liveIp, accentColor, backgroundSettings, hasAdvantage, statBadge, twoWaySide }: CardItemCompactFromCardProps) => {
    return (
        <CardItemCompact
            card={compactFromCard(card)}
            twoWaySide={twoWaySide}
            className={className}
            isSelected={isSelected}
            fieldPosition={fieldPosition}
            hideDetails={hideDetails}
            detailStat1Category={detailStat1Category}
            onClick={onClick}
            actionButton={actionButton}
            hideCommand={hideCommand}
            hideTeamPoints={hideTeamPoints}
            liveIp={liveIp}
            accentColor={accentColor}
            backgroundSettings={backgroundSettings}
            hasAdvantage={hasAdvantage}
            statBadge={statBadge}
        />
    );
};

type CardItemCompactFromCardDatabaseRecordProps = {
    card?: CardDatabaseRecord;
    className?: string;
    isSelected?: boolean;
    isLoading?: boolean;
    onClick?: () => void;
    actionButton?: CardItemActionButton;
    fieldPosition?: string;
    detailStat1Category?: 'defense' | 'hr' | 'outs';
    hideDetails?: boolean;
    ptsMultiplier?: number;
    ptsCost?: number;
    backgroundSettings?: string;
    statBadge?: CardItemStatBadge;
};

export const CardItemCompactFromCardDatabaseRecord = ({ card, className, isSelected, isLoading, onClick, actionButton, fieldPosition, hideDetails, detailStat1Category, ptsMultiplier, ptsCost, backgroundSettings, statBadge }: CardItemCompactFromCardDatabaseRecordProps) => {
    const primaryColor = (['NYM', 'SDP', 'JPN'].includes(card?.wbc_team || card?.team || 'N/A')
        ? card?.color_secondary
        : card?.color_primary) || 'rgb(0, 0, 0)';

    const secondaryColor = (['NYM', 'SDP', 'JPN'].includes(card?.wbc_team || card?.team || 'N/A')
        ? card?.color_primary
        : card?.color_secondary) || 'rgb(0, 0, 0)';

    return (
        <CardItemCompact
            card={{
                id: card?.id || '',
                name: card?.name || 'Unknown Player',
                // A custom card's `year` is its first year; `card_year` keeps the range (e.g. "1999-2000")
                year: (card?.source === 'CUSTOM' && card?.card_year) || card?.year || '----',
                set: card?.showdown_set || '---',
                team: card?.wbc_team || card?.team || 'N/A',
                points: card?.points ?? 0,
                command: card?.command || 0,
                outs: Math.round(card?.outs || 0),
                is_pitcher: card?.is_pitcher || false,
                color_primary: primaryColor,
                color_secondary: secondaryColor,
                positions_and_defense_string: card?.positions_and_defense_string || '',
                positions_and_defense: card?.positions_and_defense || {},
                ip: card?.ip || 0,
                speed: card?.speed || null,
                hand: card?.hand || null,
                hr_range: card?.chart_ranges?.HR || null,
                icons_list: card?.icons_list || [],
                source: card?.source || 'BOT',
                isEmpty: card == null || card === undefined,
                chart_version: card?.card_data?.chart_version,
            }}
            className={className}
            isSelected={isSelected}
            isLoading={isLoading}
            onClick={onClick}
            actionButton={actionButton}
            fieldPosition={fieldPosition}
            hideDetails={hideDetails}
            detailStat1Category={detailStat1Category}
            ptsMultiplier={ptsMultiplier}
            ptsCost={ptsCost}
            backgroundSettings={backgroundSettings}
            statBadge={statBadge}
            isTwoWaySide={!!card?.is_two_way_card}
            isRetired={!!card?.release_is_retired}
        />
    );
};
