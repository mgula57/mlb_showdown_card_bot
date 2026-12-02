import { useRef, useState, type ReactNode } from "react";
import type { ShowdownBotCard, StatsPeriod } from "../../api/showdownBotCard";
import AdvantageBadge from "./card_elements/AdvantageBadge";
import type { CardDatabaseRecord } from "../../api/card_db/cardDatabase";
import { CardChart } from "./card_elements/CardChart";
import { ChartDieOverlay } from "./card_elements/ChartDieOverlay";
import CardCommand from "./card_elements/CardCommand";
import { cardSecondaryStyle, getContrastTextColor } from "../../functions/colors";
import { showdownSets } from "../shared/SiteSettingsContext";
import { SetBadge } from "../shared/SetBadge";
import { CardSource } from "../../types/cardSource";
import { FaStar, FaBook, FaScrewdriverWrench, FaHatWizard, FaWandMagicSparkles } from 'react-icons/fa6';
import LiveIcon from "../shared/icons/LiveIcon";
import type { CardItemActionButton } from './CardItemCompact';
import { formatYear } from "../../functions/formatters";
import CardIcon from "./card_elements/CardIcon";
import PointsEstimateComparison from "./card_elements/PointsEstimateComparison";
import { PointsValue } from "./card_elements/PointsBadge";
import ChartVersionBadge from "./card_elements/ChartVersionBadge";
import type { CardStyleOverrides } from "./cardStyleOverrides";
import { Plate } from "../shared/Plate";
import { buttonVariantClass } from '../shared/buttonStyles';
import TwoWayBadge from "./card_elements/TwoWayBadge";
import { choiceClass } from "../shared/choiceStyles";
import { isTwoWayCard, sidePoints, twoWayRecordSide, type TwoWaySide } from "../../domain/twoWay";
import { useSideSwipe } from "./useSideSwipe";

/** One side of a two-way card: everything the tile swaps when it pages between sides */
export type CardItemTwoWaySide = {
    isPitcher?: boolean;
    command?: number;
    points?: number;
    speed?: number;
    hand?: string;
    ip?: number;
    positionsAndDefenseString?: string;
    chartRanges?: Record<string, string>;
    statHighlightsList?: string[];
    icons?: string[];
};

const TWO_WAY_SIDES: { side: TwoWaySide; label: string }[] = [
    { side: 'hitting', label: 'HIT' },
    { side: 'pitching', label: 'PITCH' },
];

/** Speed/hand/positions for hitters, positions/hand/IP for pitchers */
const sideMetadata = ({ isPitcher, speed, hand, ip, positions }: { isPitcher?: boolean; speed?: number; hand?: string; ip?: number; positions?: string }): string[] => (
    isPitcher ? [
        positions,
        hand ? `${hand}HP` : undefined, // HP = Handed Pitcher
        ip ? `IP ${ip}` : undefined,
    ] : [
        speed ? `SPD ${speed}` : undefined,
        hand ? `BATS ${hand}` : undefined,
        positions,
    ]
).filter((meta): meta is string => !!meta);

/**
 * Props for the CardItem component
 */
type CardItemProps = {
    /** Card Id */
    cardId?: string;

    // Name and Year
    cardName?: string;
    cardYear?: string;
    cardStatsPeriod?: StatsPeriod;

    // Team and League
    cardTeam?: string;
    cardLeague?: string;

    // Set
    cardSet?: string;
    cardExpansion?: string;
    /** Numbers are zero-padded to 3 digits; strings (e.g. a Release edition's "AS007") show as-is. */
    cardSetNumber?: number | string;

    // Points
    cardPoints?: number;
    cardPointsEstimated?: number;
    cardPointsDiffEstimatedVsActual?: number;
    cardPtsChange?: number | null;
    /** Effective points multiplier (e.g. bench multiplier). When set and != 1, shows the original points crossed out next to the effective value. */
    cardPtsMultiplier?: number;
    /** What the headline points (a two-way card's total) cost in the card's roster slot, e.g. after a
     *  two-way discount. Shows the points crossed out next to it when they differ; wins over `cardPtsMultiplier`. */
    cardPtsCost?: number;
    cardPtsChangeLabel?: string;

    // Command and Outs
    cardCommand?: number;
    cardOuts?: number;

    // Card Metadata
    cardIsPitcher?: boolean;
    cardSpeed?: number;
    cardHand?: string;
    cardIp?: number;
    cardPositionsAndDefenseString?: string;

    // Awards and Stats
    cardIcons?: string[];
    cardAwardList?: string[];
    cardStatHighlightsList?: string[];

    // Image
    cardEdition?: string;
    cardPrimaryColor?: string;
    cardSecondaryColor?: string;

    // Chart
    cardChartRanges?: Record<string, string>;
    /** 2+ flags an alternate chart (not the most accurate one) */
    cardChartVersion?: number;

    // Misc
    cardIsErrata?: boolean;
    cardNotes?: string;
    cardIsStatsEstimate?: boolean;

    // Source
    cardSource: CardSource | undefined;

    // Status
    cardStatus?: 'live' | 'final' | null;

    /** Click handler for card selection */
    onClick?: () => void | undefined;
    /** Optional CSS classes for styling */
    className?: string;
    /** Whether this card is currently selected */
    isSelected?: boolean;
    /** Optional action button shown in the top-right corner */
    actionButton?: CardItemActionButton;
    /** A second action, usually `placement: 'left'` so it sits in the top-left corner (e.g. Queue). */
    secondaryActionButton?: CardItemActionButton;
    /** Highlights the card as the winner of a sim plate appearance's advantage roll. */
    hasAdvantage?: boolean;
    /** Sim only — the chart result the swing landed on (e.g. "1b+"); that cell lights up. */
    chartHighlight?: string;
    /** A swing being rolled on this chart: a copy of its die, over the header while it's in the
     *  air, then on the cell it lands on (`ChartDieOverlay`). */
    chartDie?: ReactNode;
    /** Two-way cards: the side the card's own props don't describe. The tile shows one side at a
     *  time, switched with HIT/PITCH chips or a sideways swipe on the header. The points plate shows
     *  the total (`cardPoints` + this side's points). */
    cardTwoWay?: CardItemTwoWaySide;
    /** Two-way cards: the side shown first. Defaults to the side the card's own props describe. */
    initialTwoWaySide?: TwoWaySide;
    /** Two-way cards: called when the user switches sides, e.g. so the detail opens on that side */
    onTwoWaySideChange?: (side: TwoWaySide) => void;
};

/**
 * CardItem - Compact card display component for lists and grids
 * 
 * Displays essential card information in a condensed format including:
 * - Command rating with themed background
 * - Player name, year, team, and special icons
 * - Key metadata (points, speed, positions, etc.)
 * - Interactive chart showing dice roll outcomes
 * - Stat highlights ribbon
 * 
 * The component adapts its styling based on team colors and selection state,
 * providing visual feedback and maintaining design consistency.
 * 
 * @param card - ShowdownBotCard data to display
 * @param onClick - Handler for when the card is clicked
 * @param className - Additional CSS classes
 * @param isSelected - Whether this card is currently selected
 * 
 * @example
 * ```tsx
 * <CardItem 
 *   card={cardData}
 *   onClick={() => setSelectedCard(cardData)}
 *   isSelected={selectedCard?.id === cardData.id}
 *   className="w-full"
 * />
 * ```
 */
export const CardItem = ({
    cardId, cardTeam, cardName, cardYear, cardStatsPeriod,
    cardCommand, cardIsPitcher,
    cardPoints, cardPointsEstimated, cardPointsDiffEstimatedVsActual, cardPtsChange, cardPtsMultiplier, cardPtsCost, cardPtsChangeLabel,
    cardSpeed, cardHand, cardIp, cardPositionsAndDefenseString,
    cardIsErrata, cardNotes, cardIsStatsEstimate,
    cardPrimaryColor, cardSecondaryColor, cardEdition,
    cardSet, cardExpansion, cardSetNumber,
    cardIcons, cardAwardList, cardStatHighlightsList,
    cardChartRanges, cardChartVersion, cardLeague, cardSource, cardStatus,
    onClick, className, isSelected, actionButton, secondaryActionButton, hasAdvantage, chartHighlight, chartDie, cardTwoWay, initialTwoWaySide, onTwoWaySideChange
}: CardItemProps) => {

    // Two-way cards page between sides. `own` is the side the card's props describe.
    const ownSideName: TwoWaySide = cardIsPitcher ? 'pitching' : 'hitting';
    // The user's pick holds until the card or its starting side changes (keyed, so no reset effect)
    const startingSideName = initialTwoWaySide ?? ownSideName;
    const sideResetKey = `${cardId}|${startingSideName}`;
    const [sidePick, setSidePick] = useState<{ key: string; side: TwoWaySide } | null>(null);
    const shownSideName = sidePick?.key === sideResetKey ? sidePick.side : startingSideName;
    const own: CardItemTwoWaySide = {
        isPitcher: cardIsPitcher, command: cardCommand, points: cardPoints, speed: cardSpeed, hand: cardHand, ip: cardIp,
        positionsAndDefenseString: cardPositionsAndDefenseString, chartRanges: cardChartRanges,
        statHighlightsList: cardStatHighlightsList, icons: cardIcons,
    };
    const selectSide = (side: TwoWaySide) => {
        if (side === shownSideName) return;
        setSidePick({ key: sideResetKey, side });
        onTwoWaySideChange?.(side);
    };

    // The sides are pages (hitting left, pitching right) that follow a sideways touch or trackpad drag
    // anywhere on the tile: pushing left shows pitching. Drags give way to scrolling (e.g. inside a
    // CarouselRow or an overflowing row), and the click a touch drag may produce is swallowed.
    const { ref: sideSwipeRef, dragOffset, rootHandlers: sideSwipeRootHandlers, consumeSwipe } =
        useSideSwipe<HTMLDivElement>(cardTwoWay ? (direction) => selectSide(direction === 'left' ? 'pitching' : 'hitting') : undefined);
    const shownPageIndex = TWO_WAY_SIDES.findIndex(({ side }) => side === shownSideName);
    // Past the first or last page the drag only stretches, at a quarter of the finger's pace
    const isDraggingPastEnd = dragOffset != null && (shownPageIndex === 0 ? dragOffset > 0 : shownPageIndex === TWO_WAY_SIDES.length - 1 && dragOffset < 0);
    const pageDragOffset = dragOffset == null ? 0 : isDraggingPastEnd ? dragOffset / 4 : dragOffset;
    const handleClick = onClick ? () => {
        if (consumeSwipe()) return;
        onClick();
    } : undefined;
    // Arrow keys on the focused HIT/PITCH chips switch sides too, keeping focus on the picked chip
    const handleSideKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
        if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
        e.preventDefault();
        e.stopPropagation();
        const side: TwoWaySide = e.key === 'ArrowRight' ? 'pitching' : 'hitting';
        selectSide(side);
        e.currentTarget.querySelector<HTMLButtonElement>(`[data-side="${side}"]`)?.focus();
    };

    const isRedacted = cardId === null || cardId === undefined;
    // Where a swing's die rolled on this chart waits and lands (`ChartDieOverlay`)
    const cardRef = useRef<HTMLDivElement>(null);
    const headerRef = useRef<HTMLDivElement>(null);
    const chartRef = useRef<HTMLDivElement>(null);

    // Some older seasons had 2 All-Star games, which yields duplicate 'AS' entries
    const awardList = (cardAwardList ?? []).filter((award, index, list) => award !== 'AS' || list.indexOf(award) === index);

    
    // Team-specific color handling for better contrast (NYM, SDP, JPN use secondary first)
    const primaryColor = (['NYM', 'SDP', 'JPN'].includes(cardTeam || 'N/A') 
        ? cardSecondaryColor
        : cardPrimaryColor) || 'rgb(0, 0, 0)';
    const colorStylingPrimary = { 
        backgroundColor: primaryColor, 
        color: getContrastTextColor(primaryColor) 
    };
    
    const secondaryColor = (['NYM', 'SDP', 'JPN'].includes(cardTeam || 'N/A') 
        ? cardPrimaryColor
        : cardSecondaryColor) || 'rgb(0, 0, 0)';
    const colorStylingSecondary = cardSecondaryStyle(secondaryColor, cardTeam, cardSet);

    // Determine whether the stats have been estimated
    const isStatsEstimate = cardIsStatsEstimate || (cardLeague && cardEdition === 'WBC' && !['AL', 'NL', 'MLB'].includes(cardLeague)); // WBC cards for MLB players are often estimates
    
    // Determine if the card is a pitcher for conditional metadata display
    const isClickable = onClick !== undefined;

    // Neutral hairline; selection is a navy outline (see frontend/DESIGN.md)
    const borderSettings = isSelected
        ? 'border-(--showdown-blue) ring-1 ring-(--showdown-blue)'
        : `border-(--divider)${isClickable ? ' hover:border-(--rule-strong)' : ''}`;

    const hasSetBadgeContent = cardSource === 'WOTC' || cardSource === 'CUSTOM' || !!cardSetNumber
        || ['TD', 'PR', 'ASG', 'PM'].includes(cardExpansion || '');
    // Redacted/placeholder cards fall back to a blurred 2005 badge
    const badgeSet = cardSet || '2005';
    const hasSetBadge = showdownSets.some(s => s.value === badgeSet);

    // Two-way: the headline plate is the hitting + pitching total, next to each side's own points
    const totalPoints = cardTwoWay && cardPoints != null ? cardPoints + (cardTwoWay.points ?? 0) : undefined;
    const headlinePoints = totalPoints ?? cardPoints;
    const headlineCost = cardPtsCost ?? (cardPtsMultiplier && headlinePoints != null ? headlinePoints * cardPtsMultiplier : undefined);

    // The two-way switch is pinned top right, clear of an action button there, and stays put while the
    // sides slide beneath it. Each side's name row ends in an invisible copy of it, so a long name
    // scrolls out from under the switch instead of running behind it.
    const hasRightActionButton = !!actionButton && actionButton.placement !== 'left';
    const renderSideSwitch = (isPlaceholder: boolean) => (
        <div className={`flex flex-row items-center gap-1 ${isPlaceholder ? 'invisible' : ''}`} aria-hidden={isPlaceholder || undefined}>
            <TwoWayBadge iconOnly />
            <div
                className="flex flex-row gap-0.5"
                role={isPlaceholder ? undefined : 'group'}
                aria-label={isPlaceholder ? undefined : 'Card side'}
                onKeyDown={isPlaceholder ? undefined : handleSideKeyDown}
            >
                {TWO_WAY_SIDES.map(({ side, label }) => (
                    <button
                        key={side}
                        type="button"
                        tabIndex={isPlaceholder ? -1 : undefined}
                        data-side={side}
                        aria-pressed={shownSideName === side}
                        className={choiceClass(shownSideName === side, 'tile')}
                        onClick={isPlaceholder ? undefined : (e) => { e.stopPropagation(); selectSide(side); }}
                    >
                        {label}
                    </button>
                ))}
            </div>
        </div>
    );

    // The total (both sides, after any two-way discount) is pinned under the switch the same way, and
    // each side's points row ends in an invisible copy so its metadata scrolls out from under it.
    const renderTotalPlate = (isPlaceholder: boolean) => (
        <Plate
            variant="outline"
            size="sm"
            title="Total points for both sides"
            className={isPlaceholder ? 'invisible' : ''}
        >
            <span className="text-secondary">TOTAL</span>
            <PointsValue points={headlinePoints ?? 0} cost={headlineCost} suffix="PT." />
        </Plate>
    );
    const hasTotalPlate = !!cardTwoWay && totalPoints != null;

    /** One side's face: header (command, name, points, metadata), chart and highlights ribbon */
    const renderFace = (side: CardItemTwoWaySide, sideName: TwoWaySide) => (
        <>
            {/* Header: Command Rating + Player Info */}
            <div ref={sideName === ownSideName ? headerRef : undefined} className="flex flex-row gap-2 items-center text-nowrap">
                {/* Command rating with themed background */}
                <CardCommand
                    isPitcher={side.isPitcher || false}
                    primaryColor={primaryColor}
                    secondaryColor={secondaryColor}
                    command={side.command}
                    team={cardTeam}
                    className="w-9 h-9 shrink-0" 
                />

                <div className="flex flex-col gap-1.5 pt-0.5 overflow-x-scroll scrollbar-hide">
                    {/* Player name, year/team badge, and special ability icons */}
                    {/* Fixed height so edition logos (which are taller than the text) never change the row height */}
                    {(() => {
                        const nameRowItems = (
                            <>
                                <div className={`font-display-upright text-[17px] leading-none ${isRedacted ? 'redacted text-sm' : ''}`}>{cardName?.toUpperCase() || 'REDACTED NAME'}</div>

                                {cardIsErrata && (
                                    <Plate variant="red" size="sm" title="Errata Card">
                                        <FaScrewdriverWrench className="inline-block w-2 h-2" />
                                        ER
                                    </Plate>
                                )}

                                {cardNotes && (
                                    <FaBook className="inline-block w-3 h-3 text-secondary shrink-0" title={cardNotes} />
                                )}
                        
                                {/* Year and team badge with team colors */}
                                {cardTeam && cardYear && (
                                    <Plate variant="custom" size="sm" className="font-display-upright text-[12px]" style={colorStylingPrimary}>
                                        {formatYear(cardYear)} {cardTeam?.toUpperCase()}
                                    </Plate>
                                )}

                                {/* Edition */}
                                {(cardEdition && cardEdition !== 'NONE') && (
                                    <>
                                        {cardEdition === 'ASG' ? (
                                            <FaStar className="inline-block w-4 h-4 text-(--gold) shrink-0" />
                                        ) : (
                                            <img src={`/images/card/edition-${cardEdition.toLowerCase()}.png`} className="w-6 h-6 max-h-6 shrink-0 object-contain object-center" alt="Edition" />
                                        )}
                                
                                    </>
                                )}
                        
                                {/* Special ability icons (e.g., "R" for Rookie, "S" for Silver Slugger) */}
                                {side.icons?.map((icon, index) => (
                                    <CardIcon
                                        key={`${cardId}-icon-${index}`} 
                                        color={colorStylingSecondary.backgroundColor} 
                                        textColor={colorStylingSecondary.color} 
                                        value={icon} 
                                        circleSize="4" 
                                        textSize={9} 
                                    />
                                ))}
                            </>
                        );
                        return cardTwoWay ? (
                            <div className="flex flex-row items-center h-6 -my-0.5">
                                <div className="flex flex-row gap-1 items-center h-full min-w-0 flex-1 overflow-x-auto scrollbar-hide">{nameRowItems}</div>
                                <div className={`shrink-0 ml-1 ${hasRightActionButton ? 'mr-8 md:mr-6' : 'mr-1.5'}`}>{renderSideSwitch(true)}</div>
                            </div>
                        ) : (
                            <div className="flex flex-row gap-1 items-center h-6 -my-0.5">{nameRowItems}</div>
                        );
                    })()}
                    
                    {/* Point value and player-specific metadata */}
                    {(() => {
                        const pointsRowItems = (
                            <>
                                {/* Two-way: this side's own points (the total is pinned top right) */}
                                <Plate variant="custom" size="sm" textSize="text-[11px]" style={colorStylingSecondary} title={cardTwoWay ? (side.isPitcher ? 'Pitching points' : 'Hitting points') : undefined}>
                                    {isRedacted ? (
                                        <span className="text-transparent">REDACTED</span>
                                    ) : cardTwoWay ? (
                                        <PointsValue points={side.points ?? 0} suffix="PT." />
                                    ) : (
                                        <PointsValue points={headlinePoints ?? 0} cost={headlineCost} suffix="PT." />
                                    )}
                                </Plate>
                                {cardPtsChange != null && cardPtsChange !== 0 && (
                                    <span
                                        className={`text-[9px] font-bold leading-none ${cardPtsChange > 0 ? 'text-(--green)' : 'text-(--red)'}`}
                                        title={cardPtsChangeLabel ? `${cardPtsChangeLabel} points change` : undefined}
                                    >
                                        {cardPtsChange > 0 ? '▲' : '▼'}{Math.abs(cardPtsChange)}
                                    </span>
                                )}
                                {cardPointsEstimated && cardPoints && !cardTwoWay && (
                                    <PointsEstimateComparison estimated={cardPointsEstimated} diff={cardPointsDiffEstimatedVsActual || 0} />
                                )}
                                {sideMetadata({ isPitcher: side.isPitcher, speed: side.speed, hand: side.hand, ip: side.ip, positions: side.positionsAndDefenseString }).map((meta, index) => (
                                    <div key={index} className={`${isRedacted ? 'redacted' : ''}`}>{meta}</div>
                                ))}
                            </>
                        );
                        const rowClass = 'flex flex-row gap-1.5 text-[11px] text-secondary tracking-tight items-center';
                        return hasTotalPlate ? (
                            <div className="flex flex-row items-center">
                                <div className={`${rowClass} min-w-0 flex-1 overflow-x-auto scrollbar-hide`}>{pointsRowItems}</div>
                                {/* flex, not block: an inline plate in a block div gets a 24px line box that stretches the row */}
                                <div aria-hidden className={`flex shrink-0 ml-1 ${hasRightActionButton ? 'mr-8 md:mr-6' : 'mr-1.5'}`}>{renderTotalPlate(true)}</div>
                            </div>
                        ) : (
                            <div className={rowClass}>{pointsRowItems}</div>
                        );
                    })()}
                </div>
            </div>

            {/* Interactive chart showing dice roll outcomes */}
            <div ref={sideName === ownSideName ? chartRef : undefined} className="overflow-x-scroll scrollbar-hide">
                <CardChart
                    showdownSet={cardSet || '2001'}
                    primaryColor={colorStylingPrimary.backgroundColor}
                    secondaryColor={colorStylingSecondary.backgroundColor}
                    team={cardTeam}
                    cellClassName="min-w-6 md:min-w-8"
                    chartRanges={side.chartRanges || {}}
                    highlightResult={sideName === ownSideName ? chartHighlight : undefined}
                />
            </div>

            {/* Bottom bar */}
            <div className={`flex flex-row justify-between items-center gap-x-1`}>

                {/* Statistical highlights ribbon */}
                <div className="flex flex-row items-center text-[9px] gap-1.5 px-1 text-nowrap overflow-x-scroll scrollbar-hide text-secondary">

                    {/* Alternate (V2+) chart */}
                    <ChartVersionBadge chartVersion={cardChartVersion} style={colorStylingSecondary} />

                    {/* On WBC Cards, show the Stat Source */}
                    {cardLeague && cardEdition === 'WBC' && (() => {
                        const leagueGrouped = ['AL', 'NL'].includes(cardLeague) ? 'MLB' : cardLeague;
                        return (
                            <div className="font-semibold text-(--text-secondary)">
                                {leagueGrouped}
                            </div>
                        )
                    })()}

                    {/* Awards as quiet outline plates */}
                    {awardList.length > 0 && (
                        <div className="flex flex-row gap-1">
                            {awardList.map((award, index) => (
                                <Plate key={index} variant="outline" size="xs">{award}</Plate>
                            ))}
                        </div>
                    )}

                    {/* Non-regular stats periods (dates, splits, etc.) */}
                    {cardStatsPeriod && !['REGULAR', 'REPLACEMENT'].includes(cardStatsPeriod.type) && cardStatsPeriod.display_text && (
                        <Plate variant="custom" size="xs" style={colorStylingSecondary}>
                            {cardStatsPeriod.display_text}
                        </Plate>
                    )}

                    {isRedacted && (
                        <div className="space-x-2">
                            {['-----', '----', '----------', '-----'].map((stat, index) => (
                                <span key={index} className="font-semibold redacted">
                                    {stat}
                                </span>
                            ))}
                        </div>
                    )}
                    {cardStatsPeriod?.type === 'REPLACEMENT' ? (
                        <div className="font-semibold text-(--text-secondary)">
                            Showing Replacement Level Stats
                        </div>
                    ) : (
                        <>
                        {isStatsEstimate && (
                            <span>**</span>
                        )}
                        {side.statHighlightsList?.map((stat, index) => (
                            <div key={index} className="">
                                {stat}
                            </div>
                        ))}
                        {/* Add empty space to scroll through, accounting for the image in bottom right */}
                        <div className={`${hasSetBadgeContent ? 'w-40' : 'w-24'} h-2 shrink-0`} />
                        </>
                    )}
                </div>

            </div>
        </>
    );

    return (
        // A size container only for a prominent action (it sizes its label off the card's width) -
        // elsewhere it could collapse a card sitting in a shrink-to-fit layout
        <div className={`${className} relative ${actionButton?.variant === 'prominent' || secondaryActionButton?.variant === 'prominent' ? '@container' : ''}`}>
            {hasAdvantage && <AdvantageBadge />}
            {actionButton && <CardActionButton action={actionButton} />}
            {secondaryActionButton && <CardActionButton action={secondaryActionButton} />}
            <div
                ref={cardRef}
                className={`
                    ${className}
                    relative
                    flex flex-col pl-2 pt-2 pb-1 gap-1.5
                    bg-secondary
                    rounded-trading-card
                    border
                    ${isClickable ? 'cursor-pointer' : ''}
                    ${borderSettings}
                    ${hasAdvantage ? 'card-advantage' : ''}
                `}
                onClick={handleClick}
                {...sideSwipeRootHandlers}
            >
                {cardTwoWay ? (
                    // Two-way: both sides side by side, sliding with the drag (clipped at the tile's border)
                    <div ref={sideSwipeRef} className="-ml-2 overflow-x-clip">
                        <div
                            className={`flex flex-row items-start ${dragOffset == null ? 'transition-transform duration-200 ease-out motion-reduce:transition-none' : ''}`}
                            style={{ transform: `translateX(calc(${-shownPageIndex * 100}% + ${pageDragOffset}px))` }}
                        >
                            {TWO_WAY_SIDES.map(({ side }) => (
                                <div
                                    key={side}
                                    inert={side !== shownSideName}
                                    className="w-full shrink-0 min-w-0 pl-2 flex flex-col gap-1.5"
                                >
                                    {renderFace(side === ownSideName ? own : cardTwoWay, side)}
                                </div>
                            ))}
                        </div>
                    </div>
                ) : renderFace(own, ownSideName)}
                {cardTwoWay && (
                    // Aligned to the name row (switch) and the points row beneath it (total)
                    <div className={`absolute top-2 ${hasRightActionButton ? 'right-8 md:right-6' : 'right-1.5'} z-4 flex flex-col items-end`}>
                        <div className="h-6 flex items-center">{renderSideSwitch(false)}</div>
                        {hasTotalPlate && <div className="flex mt-1">{renderTotalPlate(false)}</div>}
                    </div>
                )}

                {chartDie && (
                    <ChartDieOverlay cardRef={cardRef} headerRef={headerRef} chartRef={chartRef} highlight={chartHighlight}>
                        {chartDie}
                    </ChartDieOverlay>
                )}

                {/* Source, Set Number, Expansion, and Showdown Set badge — pinned to the bottom-right corner,
                    on the panel surface so highlights that scroll beneath don't show through */}
                {hasSetBadge && (
                    <div
                        className="
                            absolute bottom-0 right-0
                            flex flex-row items-center gap-x-1
                            px-0.5 py-0.5 rounded-card rounded-br-trading-card
                            text-[9px] text-nowrap tracking-tight text-primary font-bold
                            bg-(--background-secondary)
                        "
                    >
                        {cardStatus === 'live' && (
                            <LiveIcon size={7} color="var(--live)" title="This card live updates daily" />
                        )}
                        {cardSource === 'WOTC' && (
                            <FaHatWizard className="inline-block w-3 h-3" title="Wizards of the Coast" />
                        )}
                        {cardSource === 'CUSTOM' && (
                            <FaWandMagicSparkles className="inline-block w-3 h-3" title="Custom Card" />
                        )}
                        {cardSetNumber && (
                            <span className="font-medium tabular-nums text-secondary">{typeof cardSetNumber === 'number' ? String(cardSetNumber).padStart(3, '0') : cardSetNumber}</span>
                        )}
                        {cardExpansion && ['TD', 'PR'].includes(cardExpansion) && (
                            <img 
                                src={`/images/card/expansion-${cardExpansion.toLowerCase()}.png`} 
                                className="inline-block w-5 h-4 object-contain object-center shrink-0"
                                alt="Expansion"
                            />
                        )}
                        {cardExpansion && cardExpansion === 'ASG' && (
                            <FaStar className="inline-block w-4 h-3 text-(--gold)" />
                        )}
                        {['PM'].includes(cardExpansion || '') && (
                            <span>PROMO</span>
                        )}
                        <SetBadge set={badgeSet} abbreviated size="sm" />
                    </div>
                )}
            </div>
        </div>
    );
}

/**
 * Props for the CardItem component
 */
type CardItemFromCardProps = {
    /** Card **/
    card?: ShowdownBotCard | null;

    /** Click handler for card selection */
    onClick?: () => void | undefined;
    /** Optional CSS classes for styling */
    className?: string;
    /** Whether this card is currently selected */
    isSelected?: boolean;
    /** Optionally hide the year */
    hideYear?: boolean;
    /** Optional weekly pts change from in_season_trends */
    ptsChange?: number | null;
    /** Optional action button shown in the top-right corner */
    actionButton?: CardItemActionButton;
    /** Override the source badge shown (e.g. CUSTOM) — `card.is_wotc` only distinguishes WOTC vs BOT, so callers displaying a user's own custom card (which also has is_wotc: false) must pass this explicitly. */
    sourceOverride?: CardSource;
    /** Highlights the card as the winner of a sim plate appearance's advantage roll. */
    hasAdvantage?: boolean;
    /** Sim only — the chart result the swing landed on (e.g. "1b+"); that cell lights up. */
    chartHighlight?: string;
    /** A swing being rolled on this chart: a copy of its die, leading the chart row. */
    chartDie?: ReactNode;
};

export const CardItemFromCard = ({ card, onClick, className, isSelected, hideYear, ptsChange, actionButton, sourceOverride, hasAdvantage, chartHighlight, chartDie }: CardItemFromCardProps) => {

    const primaryColor = (['NYM', 'SDP'].includes(card?.wbc_team || card?.team || '') 
                            ? card?.image.color_secondary 
                            : card?.image.color_primary) || 'rgb(0, 0, 0)';
    const secondaryColor = (['NYM', 'SDP'].includes(card?.wbc_team || card?.team || '') 
                            ? card?.image.color_primary 
                            : card?.image.color_secondary) || 'rgb(0, 0, 0)';
    const cardYear = card?.stats_period?.year || card?.year;
    const cardId = card === undefined || card === null ? undefined : `${card.bref_id}-${cardYear}-${card.set}`;
    return (
        <CardItem
            cardId={cardId}
            cardTeam={card?.wbc_team || card?.team}
            cardLeague={card?.league || undefined}
            cardName={card?.name}
            cardYear={hideYear ? undefined : (card?.wbc_year && card.wbc_year !== undefined ? String(card?.wbc_year) : String(card?.stats_period?.year))}
            cardStatsPeriod={card?.stats_period}
            cardCommand={card?.chart.command}
            cardOuts={card?.chart.outs}
            cardIsPitcher={card?.chart.is_pitcher}
            cardPoints={card?.points}
            cardPointsEstimated={card?.points_estimated || undefined}
            cardPointsDiffEstimatedVsActual={card?.points_diff_estimated_vs_actual || undefined}
            cardPtsChange={ptsChange}
            cardSpeed={card?.speed.speed || undefined}
            cardHand={card?.hand || undefined}
            cardIp={card?.ip || undefined}
            cardPositionsAndDefenseString={card?.positions_and_defense_string || undefined}
            cardIsErrata={card?.is_errata || false}
            cardNotes={card?.notes || undefined}
            cardIsStatsEstimate={card?.is_stats_estimate || false}
            cardPrimaryColor={primaryColor}
            cardSecondaryColor={secondaryColor}
            cardEdition={card?.image.edition || undefined}
            cardSet={card?.set}
            cardExpansion={card?.image.expansion || undefined}
            cardSetNumber={card?.image.set_number || undefined}
            cardIcons={card?.icons || []}
            cardAwardList={card?.image.award_summary_list || []}
            cardStatHighlightsList={card?.image.stat_highlights_list || []}
            cardChartRanges={card?.chart.ranges || {}}
            cardChartVersion={card?.chart_version}
            cardSource={sourceOverride || (card?.is_wotc ? 'WOTC' : 'BOT')}
            onClick={onClick}
            className={className}
            isSelected={isSelected}
            actionButton={actionButton}
            hasAdvantage={hasAdvantage}
            chartHighlight={chartHighlight}
            chartDie={chartDie}
            cardTwoWay={isTwoWayCard(card) ? {
                isPitcher: card.two_way.chart.is_pitcher,
                command: card.two_way.chart.command,
                points: card.two_way.points,
                hand: card.two_way.hand || undefined,
                ip: card.two_way.ip || undefined,
                positionsAndDefenseString: card.two_way.positions_and_defense_string || undefined,
                chartRanges: card.two_way.chart.ranges || {},
                statHighlightsList: card.two_way.image.stat_highlights_list || [],
                icons: card.two_way.icons || [],
            } : undefined}
        />
    );
}

/**
 * Props for the CardItem component
 */
type CardItemFromCardDatabaseRecordProps = {
    /** Card **/
    card?: CardDatabaseRecord;

    /** Click handler for card selection */
    onClick?: () => void | undefined;
    /** Optional CSS classes for styling */
    className?: string;
    /** Whether this card is currently selected */
    isSelected?: boolean;
    /** Optionally hide the year */
    hideYear?: boolean;
    /** Which points-change field to display (weekly vs. year-over-year); defaults to weekly */
    ptsChangeField?: 'points_change' | 'points_change_yoy';
    /** Optional action button shown in the top-right corner */
    actionButton?: CardItemActionButton;
    secondaryActionButton?: CardItemActionButton;
    /** Effective points multiplier (e.g. bench multiplier). When set and != 1, shows the original points crossed out next to the effective value. */
    cardPtsMultiplier?: number;
    /** What the headline points cost in the card's roster slot (see `CardItem`'s `cardPtsCost`) */
    cardPtsCost?: number;
    /** Overrides `card.stat_highlights_list` (the card's own real-life highlights) — e.g. a
     * simulated season's line instead of the real one, on the sim result screens. */
    statHighlightsOverride?: string[];
    /** Overrides `card.awards_list` (the card's own real-life awards) — pass e.g. `['SIM:']` on
     * sim result screens, since a card's real awards have nothing to do with what it did in a
     * simulated season and showing them alongside `statHighlightsOverride` would be misleading. */
    awardListOverride?: string[];
    /** Shows the card as it appears with this styling (e.g. a Release edition's edition/expansion
     * and set number) instead of its own — same overrides CardDetail takes. */
    styleOverrides?: CardStyleOverrides;
    /** Two-way cards: the side shown first. Defaults to the row's own side (a pitching row comes
     *  back when only that side matched the search). */
    initialTwoWaySide?: TwoWaySide;
    /** Two-way cards: called when the user switches sides */
    onTwoWaySideChange?: (side: TwoWaySide) => void;
};

export const CardItemFromCardDatabaseRecord = ({ card, onClick, className, isSelected, hideYear, ptsChangeField = 'points_change', actionButton, secondaryActionButton, cardPtsMultiplier, cardPtsCost, statHighlightsOverride, awardListOverride, styleOverrides, initialTwoWaySide, onTwoWaySideChange }: CardItemFromCardDatabaseRecordProps) => {
    const primaryColor = (['NYM', 'SDP'].includes(card?.wbc_team || card?.team || '') 
                            ? card?.color_secondary
                            : card?.color_primary) || 'rgb(0, 0, 0)';
    const secondaryColor = (['NYM', 'SDP'].includes(card?.wbc_team || card?.team || '') 
                            ? card?.color_primary 
                            : card?.color_secondary) || 'rgb(0, 0, 0)';
    const edition = styleOverrides?.style?.edition ?? card?.edition;
    const expansion = styleOverrides?.style?.expansion ?? card?.expansion;
    // `setNumber: null` clears the card's own number
    const setNumber = styleOverrides && 'setNumber' in styleOverrides
        ? styleOverrides.setNumber ?? undefined
        : (card?.set_number ? parseInt(card.set_number) : undefined);

    // Two-way rows are priced at the total in searches and at their side in rosters: show the row's own side
    const otherSide = twoWayRecordSide(card) ? card?.two_way : undefined;
    const points = otherSide && card ? sidePoints(card) : card?.points;

    return (
        <CardItem
            // Custom release cards have no archived `card_id`; without an id the item renders redacted
            cardId={card ? (card.card_id || card.id) : undefined}
            cardTeam={card?.wbc_team || card?.team}
            cardName={card?.name}
            cardYear={hideYear ? undefined : card?.card_year}
            cardStatsPeriod={card?.card_data?.stats_period}
            cardCommand={card?.command}
            cardOuts={card?.outs}
            cardIsPitcher={card?.is_pitcher}
            cardPoints={points}
            cardPointsEstimated={card?.points_estimated || undefined}
            cardPointsDiffEstimatedVsActual={card?.points_diff_estimated_vs_actual || undefined}
            cardSource={card?.source}
            cardPtsChange={(ptsChangeField === 'points_change_yoy' ? card?.points_change_yoy : card?.points_change) || undefined}
            cardPtsChangeLabel={ptsChangeField === 'points_change_yoy' ? 'Yearly' : 'Weekly'}
            cardSpeed={card?.speed || undefined}
            cardHand={card?.hand || undefined}
            cardIp={card?.ip || undefined}
            cardPositionsAndDefenseString={card?.positions_and_defense_string || undefined}
            cardIsErrata={card?.is_errata || false}
            cardNotes={card?.notes || undefined}
            cardPrimaryColor={primaryColor}
            cardSecondaryColor={secondaryColor}
            cardEdition={edition || undefined}
            cardSet={card?.showdown_set}
            cardExpansion={expansion || undefined}
            cardSetNumber={setNumber}
            cardIcons={card?.icons_list || []}
            cardAwardList={awardListOverride ?? (card?.awards_list || [])}
            cardStatHighlightsList={statHighlightsOverride ?? (card?.stat_highlights_list || [])}
            cardLeague={card?.league || undefined}
            cardChartRanges={card?.chart_ranges || {}}
            cardChartVersion={card?.card_data?.chart_version}
            cardPtsMultiplier={cardPtsMultiplier}
            cardPtsCost={cardPtsCost}
            cardStatus={card?.status || undefined}
            onClick={onClick}
            className={className}
            isSelected={isSelected}
            actionButton={actionButton}
            secondaryActionButton={secondaryActionButton}
            cardTwoWay={otherSide ? {
                isPitcher: otherSide.is_pitcher,
                command: otherSide.command,
                points: otherSide.points,
                speed: otherSide.speed,
                hand: otherSide.hand,
                ip: otherSide.ip,
                positionsAndDefenseString: otherSide.positions_and_defense_string,
                chartRanges: otherSide.chart_ranges || {},
                statHighlightsList: otherSide.stat_highlights_list || [],
                icons: otherSide.icons_list || [],
            } : undefined}
            initialTwoWaySide={initialTwoWaySide}
            onTwoWaySideChange={onTwoWaySideChange}
        />
    );
}

/** `animated={false}` gives a still placeholder, e.g. behind an empty state. */
export function CardItemSkeleton({ className, animated = true }: { className?: string; animated?: boolean }) {
    return (
        <div aria-hidden className={`${className ?? ''} relative flex flex-col p-2 gap-1.5 rounded-trading-card border border-(--divider) ${animated ? 'animate-pulse' : ''}`}>
            <div className="flex flex-row gap-2 items-center">
                <div className="w-9 h-9 rounded-full bg-(--background-tertiary) shrink-0" />
                <div className="flex flex-col gap-1.5 flex-1 min-w-0">
                    <div className="h-3 w-20 rounded-plate bg-(--background-tertiary)" />
                    <div className="h-2.5 w-14 rounded-plate bg-(--background-tertiary)" />
                </div>
            </div>
            <div className="h-8 w-full rounded-plate bg-(--background-tertiary)" />
            <div className="h-2.5 w-full rounded-plate bg-(--background-tertiary)" />
        </div>
    );
}

/** A `prominent` corner action's look per `tone` (see `CardItemActionButton`). */
const PROMINENT_TONE_CLASSES = {
    feature: buttonVariantClass('feature'),
    secondary: `${buttonVariantClass('secondary')} font-display uppercase leading-none`,
    // design-ok: gold is the on state of a toggle (Queued), like a starred team
    gold: 'bg-(--gold) text-(--field-ink) shadow-raised hover:brightness-110 cursor-pointer font-display uppercase leading-none',
} as const;

/** A card's corner action. `icon` is a small square in the corner; `prominent` is a filled
 *  button that adds its label beside the icon once the card is 400px+ wide (the pool grid's cards
 *  are never under 300px, so a lower bar would always show it). */
export function CardActionButton({ action }: { action: CardItemActionButton }) {
    const isProminent = action.variant === 'prominent';
    const isPrimary = action.emphasis === 'primary';
    const disabledLabel = action.disabledLabel ?? 'Saving your last pick…';
    const corner = action.placement === 'left' ? '-left-2' : isProminent ? '-right-1' : '-right-1.5';
    const shape = isProminent
        ? 'gap-1.5 px-2.5 py-1.5 @[400px]:px-3 rounded-control text-[13px]'
        : `${isPrimary ? 'p-2 md:p-1' : 'p-1'} ${action.label ? 'rounded-control' : 'rounded-full'}`;
    const colors = action.disabled
        ? 'bg-(--background-tertiary) border border-(--divider) text-(--text-tertiary) opacity-60 grayscale cursor-not-allowed'
        : isProminent
            ? PROMINENT_TONE_CLASSES[action.tone ?? 'feature']
            : isPrimary
                ? buttonVariantClass('primary')
                : 'bg-tertiary border text-(--text-tertiary) hover:bg-(--background-quaternary) hover:text-(--text-primary) cursor-pointer';

    return (
        <button
            type="button"
            disabled={action.disabled}
            aria-label={action.disabled ? disabledLabel : action.label}
            title={action.disabled ? disabledLabel : undefined}
            onClick={(e) => { e.stopPropagation(); if (!action.disabled) action.onClick(); }}
            className={`absolute -top-2 ${corner} z-5 flex items-center justify-center transition-all ${shape} ${colors}`}
        >
            {action.icon}
            {isProminent && action.label && <span className="hidden @[400px]:inline">{action.label}</span>}
        </button>
    );
}
