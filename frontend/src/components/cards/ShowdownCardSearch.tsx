/**
 * @fileoverview ShowdownCardSearch - Advanced card database browser and filter system
 * 
 * This component provides a comprehensive interface for exploring the MLB Showdown card database
 * with advanced filtering, sorting, and team hierarchy navigation capabilities.
 * 
 * SOURCE-SPECIFIC FILTERING & SORTING:
 * - Filters and sort options are conditionally displayed based on the card source (BOT vs WOTC)
 * - BOT cards support real stats, multi-team seasons, chart outliers, and image classification
 * - WOTC cards only show basic Showdown attributes and position/hand filters
 * - BOT sorting includes all real stats (PA, IP, ERA, OPS, etc.)
 * - WOTC sorting includes real vs estimated points, estimated points, and original set
 * - FILTER_AVAILABILITY configuration defines which filters are available for each source
 * - getSortOptions() function returns appropriate sort options for each source
 * - Filters and sort options are automatically cleaned when switching between sources
 */

import { useState, useEffect, useRef, useCallback, useMemo } from "react";
import { type CardDatabaseRecord, fetchCardData, IMAGE_MATCH_TYPE_OPTIONS } from "../../api/card_db/cardDatabase";
import { CardDetail } from "./CardDetail";
import type { CardReleaseSource } from "./card_detail/ReleaseSourceBadge";
import { type ShowdownBotCardAPIResponse } from "../../api/showdownBotCard";
import type { CardStyleOverrides } from "./cardStyleOverrides";
import { Modal } from "../shared/Modal";
import PinnedFooterScrollArea from "../shared/PinnedFooterScrollArea";
import { PanelCloseContext, type PanelClose } from "../shared/panelClose";
import { CARD_STYLE_DEFAULTS } from "../releases/editionStyle";
import { wotcReleaseLabels, type WotcSetExpansion } from "../../domain/wotcReleases";
import { useSiteSettings } from "../shared/SiteSettingsContext";
import { showdownSets } from '../../functions/showdownSets';
import { SetBadge } from '../shared/SetBadge';
import { setSelectOption } from '../shared/setSelectOptions';
import {
    FaFilter, FaBaseballBall, FaArrowUp, FaArrowDown, FaHashtag,
    FaDollarSign, FaMitten, FaCalendarAlt,
    FaSort, FaTable, FaImage, FaAddressCard, FaLayerGroup, FaCheck,
    FaChartLine, FaStar
} from "react-icons/fa";
import { FaArrowRotateRight, FaTableList, FaXmark, FaAnglesUp, FaAnglesDown } from "react-icons/fa6";
import { snakeToTitleCase } from "../../functions/text";
import { FaO, FaI } from "react-icons/fa6";

// Filter components
import FormInput from "../customs/FormInput";
import MultiSelect from "../shared/MultiSelect";
import FormDropdown from "../customs/FormDropdown";
import FormSection from "../customs/FormSection";
import FormEnabler from "../customs/FormEnabler";
import { hasVariableSpeedSet } from "../../functions/showdownSets";
import CustomSelect, { type SelectOption } from '../shared/CustomSelect';
import { CardItemFromCardDatabaseRecord, CardItemFromCard, CardItemSkeleton } from "./CardItem";
import { CardThumbnailFromCardDatabaseRecord, CardThumbnailSkeleton } from "./CardThumbnail";
import { twoWayRecordSide, type TwoWaySide } from "../../domain/twoWay";
import { type CardItemActionButton } from "./CardItemCompact";
import { FaPersonRunning } from "react-icons/fa6";
import RangeFilter from "../customs/RangeFilter";
import SetMultiSelect from "./SetMultiSelect";
import YearsInput from "../releases/YearsInput";
import HintAligned from "../shared/HintAligned";

import { TeamHierarchy } from "./TeamHierarchy";
import SortButton from "./SortButton";
import { FilterChip, type FilterChipText } from "./FilterChip";
import { formSectionSummary } from "../customs/FormSectionSummary";
import { fetchTeamHierarchy, type TeamHierarchyRecord } from '../../api/card_db/cardDatabase';
import { CardSource } from '../../types/cardSource';
import { QuickFiltersDropdown } from './QuickFiltersDropdown';
import { useAuth } from '../auth/AuthContext';
import { useIsSmallScreen } from '../../hooks/useIsSmallScreen';
import { useResizablePanel } from '../../hooks/useResizablePanel';
import { ResizeHandle } from '../shared/ResizeHandle';

import { fieldClass, FIELD_LABEL_CLASS, FIELD_FRAME_CLASS } from '../shared/fieldStyles';
import { Heading } from '../shared/Heading';
import { buttonClass } from '../shared/buttonStyles';
import { smoothScrollBehavior } from '../../hooks/usePrefersReducedMotion';
/**
 * Props for the ShowdownCardSearch component
 */
type ShowdownCardSearchProps = {
    /** Optional initial card data to display */
    showdownCards?: CardDatabaseRecord[] | null;
    /** Additional CSS classes */
    className?: string;
    /** Vertical offset of the content that lives above */
    verticalOffset?: string;
    /** Source of the card data */
    source: CardSource;
    /**
     * Optional default filters merged on top of source defaults. Seeded on mount and
     * re-applied whenever this prop changes; the user can still remove them unless the
     * key is also listed in `lockedFilters`.
     */
    defaultFilters?: Partial<FilterSelections>;
    /**
     * Optional flexible year string ("2023", "2000-2004", "2006+2014") seeded as year filters
     * alongside `defaultFilters` — see `yearFiltersFromString`.
     */
    defaultYears?: string;
    /**
     * Keys from `defaultFilters` the user cannot clear: their controls in the filter
     * modal are disabled and their chip in the "Selected Filters" row shows a lock icon
     * instead of an ✕. Keys not listed here seed as normal, removable chips.
     */
    lockedFilters?: string[];
    /** Optionally disable storing and loading from local storage */
    disableLocalStorage?: boolean;
    /**
     * Compact mode: hides the sidebar toggle, removes the
     * fixed-height container so the component fills its parent. Use when
     * embedding inside a panel or bottom sheet.
     */
    compact?: boolean;
    /**
     * Optional action button shown on each card. The `onClick` receives the
     * card record so callers can act on it (e.g. add to team, open confirm modal).
     */
    actionButton?: {
        icon: React.ReactNode;
        label?: string;
        /** Label for the button in the card detail sidebar/modal, where there's room to spell out
         * the action (e.g. "Add to Edition"). Defaults to CardDetail's "Draft". */
        detailLabel?: string;
        emphasis?: CardItemActionButton['emphasis'];
        onClick: (card: CardDatabaseRecord) => void;
        /** Greys out the button and blocks clicks everywhere it's rendered (grid, sidebar, modal) — e.g. while a previous pick is still saving. */
        disabled?: boolean;
        /** Why it's disabled - the tooltip on the grid button. */
        disabledLabel?: string;
        /** `prominent`: a filled pill with `label` beside the icon on cards wide enough (see `CardItemActionButton`). */
        variant?: CardItemActionButton['variant'];
    };
    /** A second per-card action in each card's top-left corner (e.g. add to / remove from a draft
     *  queue) - resolved per card so it can reflect that card's state. */
    secondaryAction?: (card: CardDatabaseRecord) => CardItemActionButton | undefined;
    /** Card IDs to hide from results (e.g. already-drafted players). Filtered client-side. */
    excludeIds?: string[];
    /** Players to hide every card of, by bref id (a league draft with one card per player). Also left out of
     *  each new search, so a long list doesn't leave whole pages empty. */
    excludePlayerIds?: string[];
    /**
     * Filters always sent with the query but never shown, saved or editable - a hard scope the
     * caller owns (e.g. an edition's per-player-type sets via `showdown_set_hitters`/`_pitchers`).
     */
    scopeFilters?: Record<string, unknown>;
    /**
     * Change this value (e.g. bump a counter) to clear the search text and reset all filters
     * back to source defaults — used by callers to start fresh after a pick completes.
     */
    resetTrigger?: unknown;
    /**
     * Lets the user preview the selected card in a different Showdown set from the detail
     * modal/sidebar (see `CardDetail`'s `enableSetSwitcher`). Off by default — only pages that
     * want this (currently just the Cards explorer) should pass it.
     */
    enableSetSwitcher?: boolean;
    /**
     * Shows a Showdown set dropdown in the filters bar that overrides the header's set for this
     * search only (not persisted). Only applies to sources without their own `showdown_set`
     * filter. Off by default — currently just the Cards explorer.
     */
    enableSetOverride?: boolean;
    /**
     * Adds a toggle in the search bar between the detailed `CardItem` grid and an image grid of
     * `CardThumbnail`s (remembered per source). Only for sources whose records carry rendered
     * images - currently RELEASE.
     */
    enableThumbnailView?: boolean;
    /**
     * Adds Customize to the detail modal/sidebar: restyles the selected card in place without
     * saving (see `CardDetail`'s `localStyleDefaults`). Off by default — currently just the Cards
     * explorer.
     */
    enableStyleEditor?: boolean;
    /** Extra controls rendered in the search bar after the Filter button (e.g. the release edition picker) */
    toolbarSlot?: React.ReactNode;
    /**
     * Overrides the source's default sort - what the search starts on and resets back to. Unlike
     * `defaultFilters`, the user can still change it (e.g. the league draft pool leads with
     * points, where a release otherwise sorts by card number).
     */
    defaultSort?: Pick<FilterSelections, 'sort_by' | 'sort_direction'>;

    /**
     * Shows a toggle next to the sort that switches 2000/2001 cards between standard (10/15/20) and
     * variable speed, with points to match. Off by default — currently the Cards explorer and the
     * Edition Builder's manual search.
     */
    enableVariableSpeedToggle?: boolean;

    /**
     * Includes two-way cards (both roles on one card) in BOT results. Each shows the side that fits
     * the search: the full card, or one side when the search is scoped to one player type or only
     * that side matched. Off by default until a page's flow handles them — currently just the
     * Cards explorer.
     */
    includeTwoWayCards?: boolean;
    /** BOT only: the points filters price a two-way card at its own side's points, not its total, so a
     *  drafter's points budget lets it through when one side fits (it can be drafted one way) */
    priceTwoWayBySide?: boolean;
};

// =============================================================================
// MARK: - FILTERS
// =============================================================================

/**
 * Complete filter selections interface for card database queries
 * 
 * Provides comprehensive filtering across multiple dimensions:
 * - Sorting and ordering
 * - Real baseball statistics (PA, IP)
 * - Showdown game mechanics (points, command, speed)
 * - Team and league hierarchies
 * - Player characteristics (position, handedness)
 * - Data quality indicators
 */
export interface FilterSelections {
    // Sorting and display order
    /** Field to sort results by */
    sort_by?: string;
    /** Sort direction: "asc" or "desc" */
    sort_direction?: string;

    // Real baseball statistics filters
    /** Minimum plate appearances (hitters) */
    min_pa?: number;
    /** Maximum plate appearances (hitters) */
    max_pa?: number;
    /** Minimum innings pitched (pitchers) */
    min_real_ip?: number;
    /** Maximum innings pitched (pitchers) */
    max_real_ip?: number;
    /** Include players with limited sample sizes */
    include_small_sample_size?: string[];
    /** Awards received (e.g., ["mvp-", "false"]) */
    awards?: string[];
    is_hof?: string[];

    // Showdown game mechanics filters
    /** Minimum point value */
    min_points?: number;
    /** Maximum point value */
    max_points?: number;
    /** Minimum speed rating */
    min_speed?: number;
    /** Maximum speed rating */
    max_speed?: number;
    /** Minimum innings pitched (Showdown stat) */
    min_ip?: number;
    /** Maximum innings pitched (Showdown stat) */
    max_ip?: number;

    /** Special ability icons (e.g., ["R", "S", "HR"]) */
    icons?: string[]; 

    /** Minimum command/control rating */
    min_command?: number;
    /** Maximum command/control rating */
    max_command?: number;
    /** Minimum outs on chart */
    min_outs?: number;
    /** Maximum outs on chart */
    max_outs?: number;
    /** Minimum fielding rating — matches if ANY of the player's positions meets this rating */
    min_fielding?: number;
    /** Maximum fielding rating — matches if ANY of the player's positions meets this rating */
    max_fielding?: number;

    /** Minimum number of chart slots (1-20, excludes 21+ overflow) for a given chart category */
    min_chart_pu?: number;
    max_chart_pu?: number;
    min_chart_so?: number;
    max_chart_so?: number;
    min_chart_gb?: number;
    max_chart_gb?: number;
    min_chart_fb?: number;
    max_chart_fb?: number;
    min_chart_bb?: number;
    max_chart_bb?: number;
    min_chart_1b?: number;
    max_chart_1b?: number;
    'min_chart_1b+'?: number;
    'max_chart_1b+'?: number;
    min_chart_2b?: number;
    max_chart_2b?: number;
    min_chart_3b?: number;
    max_chart_3b?: number;
    min_chart_hr?: number;
    max_chart_hr?: number;

    // Temporal filters
    /** Minimum season year */
    min_year?: number;
    /** Maximum season year */
    max_year?: number;
    /** Specific season years, for non-consecutive seasons that min/max can't express (e.g. "2006+2014") */
    year?: string[];

    // Organizational hierarchy filters
    /** Organizations (e.g., ["MLB", "NGL"]) */
    organization?: string[];
    /** Leagues (e.g., ["AL", "NL", "NEGRO LEAGUES"]) */
    league?: string[];
    /** Specific teams (e.g., ["NYY", "BOS"]) */
    team?: string[];
    /** Players who played for multiple teams in one season */
    is_multi_team?: string[];

    // Player characteristic filters
    /** Player types (e.g., ["Hitter", "Pitcher"]) */
    player_type?: string[];
    /** Defensive positions (e.g., ["C", "1B", "SS"]) */
    positions?: string[];
    /** Batting/throwing handedness (e.g., ["R", "L", "S"]) */
    hand?: string[];
    /** Two-way cards only (["true"]) or left out (["false"]) */
    is_two_way_card?: string[];

    // Data quality filters
    /** Cards with unusual statistical profiles */
    is_chart_outlier?: string[];

    // Errata
    is_errata?: string[];

    // Image attributes
    /** Lets user filter for cards with/without images */
    image_match_type?: string[];

    // Showdown set filtering
    showdown_set?: string[];
    expansion?: string[];
    /** Expansions allowed per set, like "2003-BS". Only ever set by a league's or team's rules, not picked here */
    set_expansion?: string[];
    edition?: string[];

    // WBC
    wbc_team?: string[];
    pro_league?: string[];

    // Release Builder editions (RELEASE source) — required to search that source
    release_edition_id?: string[];

    /** Show, filter and sort 2000/2001 hitters with variable speed. Unset (never `false`) when off */
    variable_speed?: boolean;
}

/**
 * Get default filter selections based on the data source
 * 
 * @param source - The data source (CardSource enum value)
 * @returns Default filter selections optimized for the specific source
 */
const getDefaultFilterSelections = (source: CardSource): FilterSelections => {
    const baseDefaults: FilterSelections = {
        include_small_sample_size: ["false"],
        sort_by: "points",
        sort_direction: "desc",
        organization: ["MLB"],
    };

    // Customize defaults based on source
    switch (source) {
        case CardSource.BOT:
            // Variable speed is on by default; it only applies when 2000/2001 is searched
            return { ...baseDefaults, variable_speed: true };
        case CardSource.WOTC:
            return {
                sort_by: "points",
                sort_direction: "desc",
            };
        case CardSource.WBC:
            return {
                sort_by: "points",
                sort_direction: "desc",
            };
        case CardSource.CUSTOM:
            return {
                sort_by: "points",
                sort_direction: "desc",
            };
        case CardSource.RELEASE:
            return {
                sort_by: "card_number",
                sort_direction: "asc",
            };
        default:
            return baseDefaults;
    }
};

/**
 * Converts a flexible year string (mirrors `convert_year_string_to_list` on the backend) into
 * year filters: a single year or range becomes min/max, a "+" list of seasons becomes `year`.
 * A range may leave one end open ("2010-" / "-2015"), setting only that bound.
 * Blank, "CAREER" or unparseable input adds no filter.
 */
const yearFiltersFromString = (years: string | undefined): Partial<FilterSelections> => {
    const value = (years ?? '').trim();
    const toYear = (part: string | undefined) => part !== undefined && /^\d{4}$/.test(part.trim()) ? parseInt(part, 10) : undefined;
    if (value.includes('+')) {
        const list = value.split('+').map(toYear);
        return list.every(y => y !== undefined) ? { year: list.map(String) } : {};
    }
    if (!value.includes('-')) {
        const single = toYear(value);
        return single ? { min_year: single, max_year: single } : {};
    }
    const [startText, endText, ...rest] = value.split('-');
    const start = toYear(startText), end = toYear(endText);
    if (rest.length > 0 || (startText.trim() && !start) || (endText.trim() && !end)) return {};
    return start || end ? { min_year: start, max_year: end } : {};
};

/** Inverse of `yearFiltersFromString`: the YearsInput string for the current year filters. */
const yearsStringFromFilters = (filters: FilterSelections): string => {
    if (filters.year && filters.year.length > 0) return filters.year.join('+');
    const { min_year: min, max_year: max } = filters;
    if (min && max) return min === max ? String(min) : `${min}-${max}`;
    if (min) return `${min}-`;
    if (max) return `-${max}`;
    return '';
};

/** YearsInput helper text for card search, where blank means every season */
const SEARCH_YEARS_HINTS = {
    single: 'Cards from this season only.',
    range: 'Every season from the first year through the last. Leave one side blank for an open range.',
    list: 'Only these seasons. Paste several at once, separated by commas.',
};

/**
 * Configuration for which filters are available for each card source
 */
type FilterAvailability = {
    [K in keyof FilterSelections]?: CardSource[];
};

/**
 * Defines which filters are available for which card sources
 * If a filter is not listed here, it's available for all sources
 */
/** WOTC printed sets (the Classic/Expanded sets are Bot-only) */
const WOTC_SET_VALUES = ['2000', '2001', '2002', '2003', '2004', '2005'];
/** Stat seasons the WOTC sets drew from (2000 set = 1999 stats … 2005 set = 2004 stats) */
const WOTC_MIN_STATS_YEAR = 1999;
const WOTC_MAX_STATS_YEAR = 2005;

const FILTER_AVAILABILITY: FilterAvailability = {
    // BOT-specific filters (not available for WOTC). Release edition cards are card_bot snapshots,
    // so they carry the same columns.
    is_multi_team: [CardSource.BOT, CardSource.RELEASE],
    include_small_sample_size: [CardSource.BOT, CardSource.RELEASE],
    image_match_type: [CardSource.BOT],
    is_two_way_card: [CardSource.BOT],
    
    // Real stats filters - only available for BOT since WOTC cards don't have real stats
    min_pa: [CardSource.BOT, CardSource.RELEASE],
    max_pa: [CardSource.BOT, CardSource.RELEASE],
    min_real_ip: [CardSource.BOT, CardSource.RELEASE],
    max_real_ip: [CardSource.BOT, CardSource.RELEASE],
    awards: [CardSource.BOT, CardSource.RELEASE],

    // Organization/League filtering might not make sense for WOTC
    organization: [CardSource.BOT, CardSource.RELEASE],
    league: [CardSource.BOT, CardSource.RELEASE],
    // Teams work for every source except WBC (which uses wbc_team); Organization/League tiers above
    // are Bot/Release-only. CUSTOM is seeded with `team` by the Edition Builder's scope.
    team: [CardSource.BOT, CardSource.WOTC, CardSource.RELEASE, CardSource.CUSTOM],
    wbc_team: [CardSource.WBC],
    pro_league: [CardSource.WBC],

    // Expansion and edition filters - only for WOTC
    expansion: [CardSource.WOTC],
    set_expansion: [CardSource.WOTC],
    edition: [CardSource.WOTC],
    showdown_set: [CardSource.WOTC],

    // Errata filtering - only for WOTC
    is_errata: [CardSource.WOTC],

    release_edition_id: [CardSource.RELEASE],
};

/**
 * Check if a filter is available for the given card source
 */
const isFilterAvailable = (filterKey: keyof FilterSelections, source: CardSource): boolean => {
    const availableSources = FILTER_AVAILABILITY[filterKey];
    // If not specified in the config, it's available for all sources
    return !availableSources || availableSources.includes(source);
};

/**
 * Clean up filter selections by removing filters not available for the current source
 * Also ensures sort option is available for the new source
 */
const cleanFiltersForSource = (filters: FilterSelections, source: CardSource): FilterSelections => {
    const cleaned: FilterSelections = {};
    
    for (const [key, value] of Object.entries(filters)) {
        const filterKey = key as keyof FilterSelections;
        if (isFilterAvailable(filterKey, source)) {
            cleaned[filterKey] = value;
        }
    }
    
    // Check if the current sort option is available for this source
    if (cleaned.sort_by) {
        const availableSortOptions = getSortOptions(source);
        const isSortOptionAvailable = availableSortOptions.some(option => option.value === cleaned.sort_by);
        
        if (!isSortOptionAvailable) {
            // Reset to default sort option for this source
            const defaultFilters = getDefaultFilterSelections(source);
            cleaned.sort_by = defaultFilters.sort_by;
            cleaned.sort_direction = defaultFilters.sort_direction;
        }
    }
    
    return cleaned;
};

/**
 * Base sort options available for all card sources
 */
const BASE_SORT_OPTIONS: SelectOption[] = [
    { value: 'points', label: 'Points', icon: <FaDollarSign /> },
    { value: 'year', label: 'Year', icon: <FaCalendarAlt /> },
    { value: 'speed', label: 'Speed', icon: <FaPersonRunning /> },
    { value: 'ip', label: 'IP', icon: <FaI /> },
    { value: 'command', label: 'Control/Onbase', icon: <FaBaseballBall /> },
    { value: 'outs', label: 'Outs', icon: <FaO /> },
];

/**
 * Defensive position rating sort options (available for all sources)
 */
const DEFENSE_SORT_OPTIONS: SelectOption[] = [
    { value: 'positions_and_defense_c', label: 'Defense (CA)', icon: <FaMitten /> },
    { value: 'positions_and_defense_1b', label: 'Defense (1B)', icon: <FaMitten /> },
    { value: 'positions_and_defense_2b', label: 'Defense (2B)', icon: <FaMitten /> },
    { value: 'positions_and_defense_3b', label: 'Defense (3B)', icon: <FaMitten /> },
    { value: 'positions_and_defense_ss', label: 'Defense (SS)', icon: <FaMitten /> },
    { value: 'positions_and_defense_if', label: 'Defense (IF)', icon: <FaMitten /> },
    { value: 'positions_and_defense_lf/rf', label: 'Defense (LF/RF)', icon: <FaMitten /> },
    { value: 'positions_and_defense_cf', label: 'Defense (CF)', icon: <FaMitten /> },
    { value: 'positions_and_defense_of', label: 'Defense (OF)', icon: <FaMitten /> },
];

/**
 * Chart values sort options (available for all sources)
 */
const CHART_VALUES_SORT_OPTIONS: SelectOption[] = [
    { value: 'chart_values_pu', label: 'Chart Values (PU)', icon: <FaTableList /> },
    { value: 'chart_values_so', label: 'Chart Values (SO)', icon: <FaTableList /> },
    { value: 'chart_values_gb', label: 'Chart Values (GB)', icon: <FaTableList /> },
    { value: 'chart_values_fb', label: 'Chart Values (FB)', icon: <FaTableList /> },
    { value: 'chart_values_bb', label: 'Chart Values (BB)', icon: <FaTableList /> },
    { value: 'chart_values_1b', label: 'Chart Values (1B)', icon: <FaTableList /> },
    { value: 'chart_values_1b+', label: 'Chart Values (1B+)', icon: <FaTableList /> },
    { value: 'chart_values_2b', label: 'Chart Values (2B)', icon: <FaTableList /> },
    { value: 'chart_values_3b', label: 'Chart Values (3B)', icon: <FaTableList /> },
    { value: 'chart_values_hr', label: 'Chart Values (HR)', icon: <FaTableList /> },
];

/**
 * Trend-based sort options (available for Bot source)
 * 
 */
const TREND_SORT_OPTIONS: SelectOption[] = [
    { value: 'points_change', label: 'Points Trend (Weekly)', icon: <FaChartLine /> },
    { value: 'points_change_yoy', label: 'Points Trend (Yearly)', icon: <FaChartLine /> },
];

/**
 * Real stats sort options (BOT only)
 */
const REAL_STATS_SORT_OPTIONS: SelectOption[] = [

    { value: 'real_stats_pa', label: 'Real Stats (PA)', icon: <FaHashtag /> },
    { value: 'real_stats_ip', label: 'Real Stats (IP)', icon: <FaHashtag /> },
    { value: 'real_stats_G', label: 'Real Stats (G)', icon: <FaHashtag /> },
    { value: 'real_stats_bWAR', label: 'Real Stats (bWAR)', icon: <FaHashtag /> },
    { value: 'real_stats_dWAR', label: 'Real Stats (dWAR)', icon: <FaHashtag /> },

    { value: 'real_stats_batting_avg', label: 'Real Stats (BA)', icon: <FaHashtag /> },
    { value: 'real_stats_onbase_perc', label: 'Real Stats (OBP)', icon: <FaHashtag /> },
    { value: 'real_stats_slugging_perc', label: 'Real Stats (SLG)', icon: <FaHashtag /> },
    { value: 'real_stats_onbase_plus_slugging', label: 'Real Stats (OPS)', icon: <FaHashtag /> },
    { value: 'real_stats_onbase_plus_slugging_plus', label: 'Real Stats (OPS+)', icon: <FaHashtag /> },

    { value: 'real_stats_earned_run_avg', label: 'Real Stats (ERA)', icon: <FaHashtag /> },
    { value: 'real_stats_whip', label: 'Real Stats (WHIP)', icon: <FaHashtag /> },
    
    { value: 'real_stats_H', label: 'Real Stats (H)', icon: <FaHashtag /> },
    { value: 'real_stats_1B', label: 'Real Stats (1B)', icon: <FaHashtag /> },
    { value: 'real_stats_2B', label: 'Real Stats (2B)', icon: <FaHashtag /> },
    { value: 'real_stats_3B', label: 'Real Stats (3B)', icon: <FaHashtag /> },
    { value: 'real_stats_HR', label: 'Real Stats (HR)', icon: <FaHashtag /> },
    { value: 'real_stats_SB', label: 'Real Stats (SB)', icon: <FaHashtag /> },

    { value: 'real_stats_SO', label: 'Real Stats (SO)', icon: <FaHashtag /> },
    { value: 'real_stats_BB', label: 'Real Stats (BB)', icon: <FaHashtag /> },
    { value: 'real_stats_W', label: 'Real Stats (W)', icon: <FaHashtag /> },
    { value: 'real_stats_SV', label: 'Real Stats (SV)', icon: <FaHashtag /> },
];

/**
 * WOTC-specific sort options
 */
const WOTC_SPECIFIC_SORT_OPTIONS: SelectOption[] = [
    { value: 'points_diff_estimated_vs_actual', label: 'Points Diff: Estimated vs Original', icon: <FaDollarSign /> },
    { value: 'points_estimated', label: 'Estimated Points', icon: <FaDollarSign /> },
];

/**
 * Release Builder edition sort options
 */
const RELEASE_SPECIFIC_SORT_OPTIONS: SelectOption[] = [
    { value: 'card_number', label: 'Card #', icon: <FaHashtag /> },
];

/**
 * Get available sort options based on the card source
 */
const getSortOptions = (source: CardSource): SelectOption[] => {
    const baseOptions = [
        ...BASE_SORT_OPTIONS,
        ...DEFENSE_SORT_OPTIONS,
        ...CHART_VALUES_SORT_OPTIONS,
    ];

    switch (source) {
        case CardSource.BOT:
            return [
                ...baseOptions,
                ...TREND_SORT_OPTIONS,
                ...REAL_STATS_SORT_OPTIONS,
            ];
        case CardSource.WOTC:
            return [
                ...WOTC_SPECIFIC_SORT_OPTIONS,
                ...baseOptions,
            ];
        case CardSource.RELEASE:
            return [
                ...RELEASE_SPECIFIC_SORT_OPTIONS,
                ...baseOptions,
                ...REAL_STATS_SORT_OPTIONS,
            ];
        case CardSource.CUSTOM:
            // A personal card list — only the fields the backend flattens out of card_result
            // are sortable (no defense/chart-value breakdown columns like Bot/WOTC have).
            return BASE_SORT_OPTIONS;
        default:
            return baseOptions;
    }
};

/**
 * Configuration for range filter UI components
 */
type RangeDef = {
    /** Display label for the range filter */
    label: string;
    /** FilterSelections key for minimum value */
    minKey: keyof FilterSelections;
    /** FilterSelections key for maximum value */
    maxKey: keyof FilterSelections;
    /** Step size for range inputs */
    step?: number;
};

/** Season-based range filters */
/** Real baseball statistics range filters */
const REAL_RANGE_FILTERS: RangeDef[] = [
    { label: "PA", minKey: "min_pa", maxKey: "max_pa", step: 1 },
    { label: "IP", minKey: "min_real_ip", maxKey: "max_real_ip", step: 1 },
];

/** Showdown game metadata range filters */
const SHOWDOWN_METADATA_RANGE_FILTERS: RangeDef[] = [
    { label: "PTS", minKey: "min_points", maxKey: "max_points", step: 1 },
    { label: "Speed", minKey: "min_speed", maxKey: "max_speed", step: 1 },
    { label: "IP", minKey: "min_ip", maxKey: "max_ip", step: 1 },
];

/** Showdown chart mechanics range filters */
const SHOWDOWN_CHART_RANGE_FILTERS: RangeDef[] = [
    { label: "Ctrl/OB", minKey: "min_command", maxKey: "max_command", step: 1 },
    { label: "Outs", minKey: "min_outs", maxKey: "max_outs", step: 1 },
];

/** Position filter options, grouped by player sub-type (group headers in the chip-row dropdown) */
const POSITION_OPTIONS: { value: string; label: string; group: string }[] = [
    { value: 'C', label: 'CA', group: 'Infield' },
    { value: '1B', label: '1B', group: 'Infield' },
    { value: '2B', label: '2B', group: 'Infield' },
    { value: '3B', label: '3B', group: 'Infield' },
    { value: 'SS', label: 'SS', group: 'Infield' },
    { value: 'IF', label: 'IF', group: 'Infield' },
    { value: 'LF/RF', label: 'LF/RF', group: 'Outfield' },
    { value: 'CF', label: 'CF', group: 'Outfield' },
    { value: 'OF', label: 'OF', group: 'Outfield' },
    { value: 'DH', label: 'DH', group: 'Designated Hitter' },
    { value: 'STARTER', label: 'SP', group: 'Pitchers' },
    { value: 'RELIEVER', label: 'RP', group: 'Pitchers' },
    { value: 'CLOSER', label: 'CL', group: 'Pitchers' },
];

/** Fielding range filter — matches if ANY of the player's positions meets the rating (OR) */
const SHOWDOWN_FIELDING_RANGE_FILTERS: RangeDef[] = [
    { label: "Fielding (Any Position)", minKey: "min_fielding", maxKey: "max_fielding", step: 1 },
];

/**
 * Per-category chart slot-count range filters. Counts reflect the number of chart slots
 * (out of 20) awarded to the category — 21+ overflow slots (expanded sets) are excluded.
 */
const SHOWDOWN_CHART_VALUES_RANGE_FILTERS: RangeDef[] = [
    { label: "PU", minKey: "min_chart_pu", maxKey: "max_chart_pu", step: 1 },
    { label: "SO", minKey: "min_chart_so", maxKey: "max_chart_so", step: 1 },
    { label: "GB", minKey: "min_chart_gb", maxKey: "max_chart_gb", step: 1 },
    { label: "FB", minKey: "min_chart_fb", maxKey: "max_chart_fb", step: 1 },
    { label: "BB", minKey: "min_chart_bb", maxKey: "max_chart_bb", step: 1 },
    { label: "1B", minKey: "min_chart_1b", maxKey: "max_chart_1b", step: 1 },
    { label: "1B+", minKey: "min_chart_1b+", maxKey: "max_chart_1b+", step: 1 },
    { label: "2B", minKey: "min_chart_2b", maxKey: "max_chart_2b", step: 1 },
    { label: "3B", minKey: "min_chart_3b", maxKey: "max_chart_3b", step: 1 },
    { label: "HR", minKey: "min_chart_hr", maxKey: "max_chart_hr", step: 1 },
];

const rangeKeys = (defs: RangeDef[]) => defs.flatMap(def => [def.minKey, def.maxKey]);
const YEAR_FILTER_KEYS: (keyof FilterSelections)[] = ['min_year', 'max_year', 'year'];

/** The filters each section of the filter modal edits, for its reset button and changed state.
 *  Popular repeats keys from its home sections, so resetting either clears both copies. */
const FILTER_SECTION_KEYS = {
    popular: [...YEAR_FILTER_KEYS, 'positions', 'team'],
    sorting: ['sort_by', 'sort_direction'],
    expansion: ['expansion', 'edition'],
    seasons: [...YEAR_FILTER_KEYS, 'organization', 'league', 'team', 'is_multi_team', 'wbc_team', 'pro_league'],
    positions: ['player_type', 'is_two_way_card', 'positions', 'hand'],
    realStats: [...rangeKeys(REAL_RANGE_FILTERS), 'include_small_sample_size', 'awards', 'is_hof'],
    attributes: [...rangeKeys(SHOWDOWN_METADATA_RANGE_FILTERS), ...rangeKeys(SHOWDOWN_FIELDING_RANGE_FILTERS), 'icons'],
    chart: ['is_errata', ...rangeKeys(SHOWDOWN_CHART_RANGE_FILTERS), ...rangeKeys(SHOWDOWN_CHART_VALUES_RANGE_FILTERS), 'is_chart_outlier'],
    image: ['image_match_type'],
} satisfies Record<string, (keyof FilterSelections)[]>;
type FilterSectionId = keyof typeof FILTER_SECTION_KEYS;
const FILTER_SECTION_IDS = Object.keys(FILTER_SECTION_KEYS) as FilterSectionId[];

/** Filter value in a comparable form: empty means unset, and list order doesn't matter */
const comparableFilterValue = (value: unknown): string | undefined => {
    if (value === undefined || value === null || value === '' || (Array.isArray(value) && value.length === 0)) return undefined;
    return Array.isArray(value) ? value.map(String).sort().join('|') : String(value);
};

const FILTER_SECTION_STATES_KEY = 'cardSearch.filterSectionStates';
const loadFilterSectionStates = (): Partial<Record<FilterSectionId, boolean>> => {
    try {
        return JSON.parse(localStorage.getItem(FILTER_SECTION_STATES_KEY) ?? '{}');
    } catch {
        return {};
    }
};

// =============================================================================
// MARK: - FILTER PERSISTENCE & UTILITIES
// =============================================================================

/** localStorage key for persisting filter selections across sessions */
const FILTERS_STORAGE_KEY = 'exploreFilters:v1.02';

/** A set filter value, as the filter chips describe it */
type FilterValue = string | number | boolean | string[];

/**
 * Removes empty/null/undefined values from filter objects
 * @param obj - Filter object to clean
 * @returns Cleaned object with only meaningful values
 */
const stripEmpty = (obj: object | null | undefined) =>
    Object.fromEntries(
        Object.entries(obj || {}).filter(
            ([, v]) => !(v === undefined || v === null || (Array.isArray(v) && v.length === 0))
        )
    );

/**
 * Loads previously saved filter selections from localStorage
 * @returns Saved filters merged with defaults, or null if none exist
 */
const loadSavedFilters = (source: CardSource, defaultFilters: Partial<FilterSelections> = {}, disableLocalStorage = false): FilterSelections | null => {
    if (typeof window === 'undefined') return null;
    if (disableLocalStorage) return null;
    try {
        const raw = localStorage.getItem(FILTERS_STORAGE_KEY + ':' + source);
        if (!raw) return null;
        const parsed = JSON.parse(raw);
        return { ...getDefaultFilterSelections(source), ...parsed, ...defaultFilters } as FilterSelections;
    } catch {
        return null;
    }
};

const saveFilters = (filters: FilterSelections, source: CardSource, disableLocalStorage = false) => {
    if (typeof window === 'undefined') return;
    if (disableLocalStorage) return;
    try {
        localStorage.setItem(FILTERS_STORAGE_KEY + ':' + source, JSON.stringify(stripEmpty(filters)));
    } catch {
        // ignore storage errors
    }
};

/** localStorage key for the grid's card view (detailed list vs. thumbnails), suffixed by source */
const VIEW_MODE_STORAGE_KEY = 'cardSearchViewMode';
type CardViewMode = 'list' | 'thumbnail';

const loadViewMode = (source: CardSource): CardViewMode => {
    try {
        return localStorage.getItem(VIEW_MODE_STORAGE_KEY + ':' + source) === 'thumbnail' ? 'thumbnail' : 'list';
    } catch {
        return 'list';
    }
};

const saveViewMode = (mode: CardViewMode, source: CardSource) => {
    try {
        localStorage.setItem(VIEW_MODE_STORAGE_KEY + ':' + source, mode);
    } catch {
        // ignore storage errors
    }
};

/** The card detail sidebar's width: remembered as a fraction of the search container's width. */
const SIDEBAR_WIDTH_STORAGE_KEY = 'exploreSidebarWidthPct:v1';
const SIDEBAR_DEFAULT_WIDTH = 384; // matches w-96
const SIDEBAR_MIN_WIDTH = 280;
const SIDEBAR_MAX_WIDTH = 840;
const sidebarMaxWidth = () => SIDEBAR_MAX_WIDTH;

// Helper used for lazy init so we don't set state in an effect
const getInitialFilters = (source: CardSource, defaultFilters: Partial<FilterSelections> = {}, disableLocalStorage = false): FilterSelections =>
    loadSavedFilters(source, defaultFilters, disableLocalStorage) ?? ({ ...getDefaultFilterSelections(source), ...defaultFilters });

// =============================================================================
// MARK: - QUICK FILTER PRESETS
// =============================================================================

/**
 * Hardcoded presets shown to all users regardless of login state.
 * Keys must match FilterSelections exactly so they can be spread directly.
 */
const DEFAULT_QUICK_FILTERS: Record<CardSource, { id: string; name: string; filters: Partial<FilterSelections> }[]> = {
    [CardSource.BOT]: [
        { id: 'preset-current-season', name: 'Current Season', filters: { min_year: 2026, max_year: 2026, organization: ['MLB'] } },
        { id: 'preset-mvp', name: 'MVP Winners', filters: { awards: ['MVP-1'], include_small_sample_size: [] } },
        { id: 'preset-rookie-of-the-year', name: 'RoY Winners', filters: { awards: ['ROY-1'], include_small_sample_size: [] } },
        { id: 'preset-cy-young', name: 'Cy Young Winners', filters: { awards: ['CYA-1'], include_small_sample_size: [] } },
        { id: 'preset-hof', name: 'Hall of Famers', filters: { is_hof: ['true'], organization: [] } },
    ],
    [CardSource.WOTC]: [
        { id: 'preset-00-01', name: '2000/2001 Sets', filters: { showdown_set: ['2000', '2001'] } },
        { id: 'preset-02-03', name: '2002/2003 Sets', filters: { showdown_set: ['2002', '2003'] } },
        { id: 'preset-04-05', name: '2004/2005 Sets', filters: { showdown_set: ['2004', '2005'] } },
        { id: 'preset-cooperstown', name: 'Cooperstown Collection', filters: { edition: ['CC'] } },
        { id: 'preset-super-season', name: 'Super Season', filters: { edition: ['SS'] } },
    ],
    [CardSource.WBC]: [],
    [CardSource.CUSTOM]: [],
    [CardSource.RELEASE]: [],
};

// --------------------------------------------
// MARK: - Component
// --------------------------------------------

/**
 * ShowdownCardSearch - Advanced card database browser with filtering and search
 * 
 * This is the main card exploration interface providing:
 * - Advanced multi-dimensional filtering system
 * - Team hierarchy navigation 
 * - Infinite scroll pagination
 * - Real-time search and sorting
 * - Detailed card previews and full detail modals
 * - Filter persistence across sessions
 * - Responsive design for mobile and desktop
 * 
 * The component manages a complex state system for filters, pagination, and UI interactions
 * while providing smooth performance through debounced searches and lazy loading.
 * 
 * @param className - Additional CSS classes for the container
 * @param source - Source of the card data (CardSource enum)
 * @param disableLocalStorage - Optionally disable storing and loading from local storage
 * @param verticalOffset - Vertical offset of the content that lives above
 */
export default function ShowdownCardSearch({ className, verticalOffset='22', source = CardSource.BOT, defaultFilters: defaultFiltersProp, defaultYears, lockedFilters, disableLocalStorage = false, compact = false, actionButton, excludeIds, excludePlayerIds, scopeFilters, resetTrigger, enableSetSwitcher = false, enableSetOverride = false, enableThumbnailView = false, enableStyleEditor = false, toolbarSlot, defaultSort, secondaryAction, enableVariableSpeedToggle = false, includeTwoWayCards = false, priceTwoWayBySide = false }: ShowdownCardSearchProps) {
    // =============================================================================
    // CORE STATE MANAGEMENT
    // =============================================================================

    /** Main card data state */
    const [showdownCards, setShowdownCards] = useState<CardDatabaseRecord[] | null>(null);
    /** Loading state for initial data fetch */
    const [isLoading, setIsLoading] = useState(false);
    /** Detailed `CardItem` grid vs. image thumbnails (only when `enableThumbnailView`) */
    const [viewMode, setViewMode] = useState<CardViewMode>(() => loadViewMode(source));
    const isThumbnailView = enableThumbnailView && viewMode === 'thumbnail';
    const handleViewModeChange = (mode: CardViewMode) => {
        setViewMode(mode);
        saveViewMode(mode, source);
    };
    /** Currently selected card for detail view */
    const [selectedCardForModal, setSelectedCardForModal] = useState<CardDatabaseRecord | null>(null);
    const [selectedCardForSidebar, setSelectedCardForSidebar] = useState<CardDatabaseRecord | null>(null);

    // Pagination state management
    /** Current page number for infinite scroll */
    const [page, setPage] = useState(1);
    /** Whether more cards are available to load */
    const [hasMore, setHasMore] = useState(true);
    /** Loading state for pagination requests */
    const [isLoadingMore, setIsLoadingMore] = useState(false);
    /** No result found messaging */
    const [warningMessage, setWarningMessage] = useState<string | null>(null);

    // UI modal visibility state
    /** Show/hide filters modal on mobile */
    const [showFiltersModal, setShowFiltersModal] = useState(false);
    /** Show/hide player detail modal */
    const [showPlayerDetailModal, setShowPlayerDetailModal] = useState(false);
    /** Show/hide player detail sidebar */
    const [showPlayerDetailSidebar, setShowPlayerDetailSidebar] = useState(false);
    // The sidebar keeps its last card while it slides shut, so only count it as selected while open
    const selectedCard = window.innerWidth >= 1000
        ? (showPlayerDetailSidebar ? selectedCardForSidebar : null)
        : selectedCardForModal;

    // Global application state
    /** Current user's selected Showdown set */
    const { userShowdownSet } = useSiteSettings();
    /** Optional per-search set override (see `enableSetOverride`); null falls back to the header's set */
    const [showdownSetOverride, setShowdownSetOverride] = useState<string | null>(null);
    const showSetOverride = enableSetOverride && !isFilterAvailable('showdown_set', source);
    const effectiveShowdownSet = (showSetOverride ? showdownSetOverride : null) ?? userShowdownSet;
    const { session } = useAuth();
    // Only My Customs (and Release cards, where owners also see their draft editions) need auth —
    // derived so other sources see a stable `undefined` and don't treat an unrelated session
    // change (e.g. resolving on mount) as a reason to refetch.
    const authToken = source === CardSource.CUSTOM || source === CardSource.RELEASE ? session?.access_token : undefined;

    // Separate search from filters
    const [searchText, setSearchText] = useState('');
    const [debouncedSearchText, setDebouncedSearchText] = useState('');
    // Content key, so a caller passing a fresh `scopeFilters` object each render doesn't refetch
    const scopeFiltersKey = JSON.stringify(scopeFilters ?? {});

    // Filters
    const defaultFilters = useMemo<Partial<FilterSelections>>(
        () => ({ ...yearFiltersFromString(defaultYears), ...defaultFiltersProp }),
        [defaultFiltersProp, defaultYears]
    );
    // The source's defaults, with the caller's sort (if any) in place of the source's own
    const sourceDefaults = useMemo(
        () => ({ ...getDefaultFilterSelections(source), ...defaultSort }),
        // eslint-disable-next-line react-hooks/exhaustive-deps
        [source, defaultSort?.sort_by, defaultSort?.sort_direction],
    );
    const defaultFiltersForSource = { ...sourceDefaults, ...defaultFilters };
    // Every provided default filter is seeded and re-applied whenever `defaultFilters` changes.
    const seededDefaultFilters = useMemo(
        () => Object.fromEntries(Object.entries(defaultFilters).filter(([, value]) => value !== undefined)) as Partial<FilterSelections>,
        [defaultFilters]
    );
    // The subset of those the user isn't allowed to remove.
    const lockedFilterKeys = useMemo(
        () => new Set(lockedFilters ?? []),
        [lockedFilters]
    );
    const isFilterLocked = (key: keyof FilterSelections) => lockedFilterKeys.has(key);
    const applyLockedFilters = useCallback(
        (nextFilters: FilterSelections): FilterSelections => ({ ...nextFilters, ...seededDefaultFilters }),
        [seededDefaultFilters]
    );
    const [filters, setFilters] = useState<FilterSelections>(() => getInitialFilters(source, { ...defaultSort, ...defaultFilters }, disableLocalStorage));
    // Two-way cards: the side each result was paged to, so its detail opens on that side
    const [twoWaySideByRowId, setTwoWaySideByRowId] = useState<Record<string, TwoWaySide>>({});
    const detailTwoWaySide = (record: CardDatabaseRecord | null): TwoWaySide =>
        (record && twoWaySideByRowId[record.id]) ?? twoWayRecordSide(record) ?? 'hitting';
    const [filtersForEditing, setFiltersForEditing] = useState<FilterSelections>(() => getInitialFilters(source, { ...defaultSort, ...defaultFilters }, disableLocalStorage));
    // Variable speed only changes 2000/2001 cards
    const searchedSets = filters.showdown_set?.length ? filters.showdown_set : [effectiveShowdownSet];
    const isVariableSpeedAvailable = enableVariableSpeedToggle && hasVariableSpeedSet(searchedSets);
    // Nothing picked → the search uses the header's set, so show that set as the selection
    // (when it's one WOTC printed; Classic/Expanded fall back to the "(Default)" display).
    const wotcSetSelections = filters.showdown_set?.length
        ? filters.showdown_set
        : (userShowdownSet && WOTC_SET_VALUES.includes(userShowdownSet) ? [userShowdownSet] : []);
    const filtersWithoutSorting = { ...filters, sort_by: null, sort_direction: null };
    const filtersWithoutSortingForEditing = { ...filtersForEditing, sort_by: null, sort_direction: null };
    const defaultsWithoutSorting = { ...defaultFiltersForSource, sort_by: null, sort_direction: null };
    const hasCustomFiltersApplied = JSON.stringify(stripEmpty(filtersWithoutSorting)) !== JSON.stringify(stripEmpty(defaultsWithoutSorting));
    /** Whether a filter differs from this source's defaults (locked filters are fixed, so never "changed") */
    const isChanged = (key: keyof FilterSelections) =>
        !isFilterLocked(key) && comparableFilterValue(filtersForEditing[key]) !== comparableFilterValue(defaultFiltersForSource[key]);

    /** Header reset for a filter section: restores its unlocked filters to the source defaults.
     *  Undefined (no button) while nothing in the section has changed. */
    const sectionResetHandler = (section: FilterSectionId) => {
        const keys = FILTER_SECTION_KEYS[section];
        if (!keys.some(isChanged)) return undefined;
        return () => setFiltersForEditing(prev => {
            const next = { ...prev };
            for (const key of keys) {
                if (!isFilterLocked(key)) (next as Record<string, unknown>)[key] = defaultFiltersForSource[key];
            }
            return next;
        });
    };

    // Filter section open states, remembered between visits so "collapse all" sticks
    const [filterSectionStates, setFilterSectionStates] = useState<Partial<Record<FilterSectionId, boolean>>>(loadFilterSectionStates);
    const updateFilterSectionStates = (next: Partial<Record<FilterSectionId, boolean>>) => {
        setFilterSectionStates(next);
        try { localStorage.setItem(FILTER_SECTION_STATES_KEY, JSON.stringify(next)); } catch { /* storage unavailable */ }
    };
    const isFilterSectionOpen = (section: FilterSectionId) => filterSectionStates[section] ?? true;
    const anyFilterSectionOpen = FILTER_SECTION_IDS.some(isFilterSectionOpen);
    const setAllFilterSectionsOpen = (open: boolean) =>
        updateFilterSectionStates(Object.fromEntries(FILTER_SECTION_IDS.map(id => [id, open])));

    /** Chips for a collapsed section's changed filters, labeled like the chip row above the results */
    const filterSectionSummary = (section: FilterSectionId) => {
        const items: SelectOption[] = [];
        for (const key of FILTER_SECTION_KEYS[section]) {
            if (!isChanged(key)) continue;
            const value = filtersForEditing[key];
            let text: FilterChipText | undefined;
            if (comparableFilterValue(value) === undefined) {
                // Cleared a filter that has a default (e.g. Organization: MLB)
                text = { label: snakeToTitleCase(key), value: 'Any' };
            } else if (key === 'sort_by') {
                text = { label: 'Sort', value: sortOptions.find(option => option.value === value)?.label ?? String(value) };
            } else if (key === 'sort_direction') {
                text = { label: 'Direction', value: value === 'asc' ? 'Ascending' : 'Descending' };
            } else {
                text = filterDisplayText(key, value as FilterValue, filtersForEditing as Record<string, unknown>);
            }
            if (!text) continue;
            // Ranges read as "PTS >= 300"; everything else as "Hand: L"
            const isComparison = /^[<>]=/.test(text.value);
            items.push({ label: text.label, value: `${text.label}${isComparison ? ' ' : ': '}${text.value}` });
        }
        return formSectionSummary(items);
    };

    /** Open state, reset button and collapsed summary for a filter section */
    const filterSectionProps = (section: FilterSectionId) => ({
        isOpen: isFilterSectionOpen(section),
        childrenWhenClosed: filterSectionSummary(section),
        onOpenChange: (open: boolean) => updateFilterSectionStates({ ...filterSectionStates, [section]: open }),
        onReset: sectionResetHandler(section),
    });

    const bindRange = (minKey: keyof FilterSelections, maxKey: keyof FilterSelections) => ({
        minValue: filtersForEditing[minKey] as number | undefined,
        maxValue: filtersForEditing[maxKey] as number | undefined,
        onMinChange: (n?: number) => !isFilterLocked(minKey) && setFiltersForEditing(prev => ({ ...prev, [minKey]: n })),
        onMaxChange: (n?: number) => !isFilterLocked(maxKey) && setFiltersForEditing(prev => ({ ...prev, [maxKey]: n })),
        minDisabled: isFilterLocked(minKey),
        maxDisabled: isFilterLocked(maxKey),
        minChanged: isChanged(minKey),
        maxChanged: isChanged(maxKey),
    });

    // Team hierarchy data - loaded once (daily) and cached
    const [teamHierarchyData, setTeamHierarchyData] = useState<TeamHierarchyRecord[]>([]);
    const [isHierarchyDataLoaded, setIsHierarchyDataLoaded] = useState(false);
    const [isLoadingHierarchyData, setIsLoadingHierarchyData] = useState(false);

    // WOTC only printed 2000-2005 MLB sets, so limit its team options to MLB clubs active then
    // (e.g. MON, FLA, ANA) instead of every franchise/league in card_bot's hierarchy.
    const teamHierarchyForSource = useMemo(
        () => source === CardSource.WOTC
            ? teamHierarchyData.filter(t => t.organization === 'MLB' && t.min_year <= WOTC_MAX_STATS_YEAR && t.max_year >= WOTC_MIN_STATS_YEAR)
            : teamHierarchyData,
        [teamHierarchyData, source]
    );

    // Get sort options based on source and find selected option
    const sortOptions = getSortOptions(source);
    const selectedSortOption = sortOptions.find(option => option.value === filters.sort_by) || null;
    const selectedSortOptionForEditing = sortOptions.find(option => option.value === filtersForEditing.sort_by) || null;

    const sortOptionGroups = useMemo(() => {
        const groups: { label: string; options: SelectOption[] }[] = [];
        if (source === CardSource.WOTC) {
            groups.push({ label: 'WOTC', options: WOTC_SPECIFIC_SORT_OPTIONS });
        }
        if (source === CardSource.RELEASE) {
            groups.push({ label: 'Release', options: RELEASE_SPECIFIC_SORT_OPTIONS });
        }
        groups.push(
            { label: 'Basic', options: BASE_SORT_OPTIONS },
            { label: 'Trends', options: TREND_SORT_OPTIONS },
            { label: 'Defense', options: DEFENSE_SORT_OPTIONS },
            { label: 'Chart Values', options: CHART_VALUES_SORT_OPTIONS },
        );
        if (source === CardSource.BOT || source === CardSource.RELEASE) {
            groups.push({ label: 'Real Stats', options: REAL_STATS_SORT_OPTIONS });
        }
        return groups;
    }, [source]);

    const excludeSet = useMemo(
        () => (excludeIds && excludeIds.length > 0 ? new Set(excludeIds) : null),
        // eslint-disable-next-line react-hooks/exhaustive-deps
        [excludeIds?.join(',')]
    );
    const excludedPlayers = useMemo(
        () => (excludePlayerIds && excludePlayerIds.length > 0 ? new Set(excludePlayerIds) : null),
        // eslint-disable-next-line react-hooks/exhaustive-deps
        [excludePlayerIds?.join(',')]
    );
    // Later pages of a search leave out the same players as its first, so the paging doesn't shift under them
    const searchedWithoutPlayersRef = useRef<string[]>([]);
    const displayedCards = useMemo(
        // Roster slots key on `card_id` (the showdown card's own id), which is what callers pass
        // in `excludeIds`. Fall back to `id` (the archive row identity) for sources like CUSTOM
        // whose search rows don't carry a separate `card_id`.
        () => ((excludeSet || excludedPlayers) && showdownCards
            ? showdownCards.filter(c => !excludeSet?.has(c.card_id) && !excludeSet?.has(c.id) && !(c.bref_id && excludedPlayers?.has(c.bref_id)))
            : showdownCards),
        [showdownCards, excludeSet, excludedPlayers]
    );

    /** Release cards open on their stored edition image (as printed) rather than a freshly generated one */
    const releaseImageOverrides = (card: CardDatabaseRecord | null): CardStyleOverrides | undefined =>
        card?.release_image_path ? { storagePath: card.release_image_path } : undefined;
    const sidebarStyleOverrides = useMemo(() => releaseImageOverrides(selectedCardForSidebar), [selectedCardForSidebar]);
    const modalStyleOverrides = useMemo(() => releaseImageOverrides(selectedCardForModal), [selectedCardForModal]);

    /** A release card's edition, linking to the card in the Release Builder (`id` is the release card's own id). */
    const releaseSourceOf = (card: CardDatabaseRecord | null): CardReleaseSource | null =>
        card?.release_id && card.release_edition_slug && card.release_name && card.release_edition_name ? {
            releaseName: card.release_name,
            editionName: card.release_edition_name,
            path: `/release-builder/${card.release_id}/${card.release_edition_slug}/${card.id}`,
        } : null;
    const sidebarReleaseSource = useMemo(() => releaseSourceOf(selectedCardForSidebar), [selectedCardForSidebar]);
    const modalReleaseSource = useMemo(() => releaseSourceOf(selectedCardForModal), [selectedCardForModal]);

    /** Initial load with nothing to show yet: render card skeletons instead of the spinner overlay */
    const showSkeletons = isLoading && (!displayedCards || displayedCards.length === 0);

    // Ref for scrollable main content area
    const cardScrollParentRef = useRef<HTMLDivElement>(null);
    const sidebarContainerRef = useRef<HTMLDivElement>(null);
    const isSmallScreen = useIsSmallScreen();

    // Tracks the in-flight card fetch so a new search/filter change cancels the prior run
    // instead of waiting for it to finish. `cardsRequestIdRef` additionally guards against a
    // stale (aborted or slow) response landing after a newer one and clobbering it.
    const cardsAbortControllerRef = useRef<AbortController | null>(null);
    const cardsRequestIdRef = useRef(0);

    // Sidebar resize: dragged by its left edge, kept as a fraction of the container so it scales
    // with the window, and remembered once a drag finishes.
    const { size: sidebarSize, handleProps: sidebarResizeProps } = useResizablePanel({
        storageKey: SIDEBAR_WIDTH_STORAGE_KEY,
        containerRef: sidebarContainerRef,
        defaultSize: SIDEBAR_DEFAULT_WIDTH,
        minSize: SIDEBAR_MIN_WIDTH,
        maxSize: sidebarMaxWidth,
    });
    const sidebarWidth = sidebarSize ?? SIDEBAR_DEFAULT_WIDTH;

    // Auto-close sidebar when container shrinks below @2xl (672px)
    useEffect(() => {
        const el = sidebarContainerRef.current;
        if (!el) return;
        const observer = new ResizeObserver(([entry]) => {
            if (entry.contentRect.width < 672) {
                setShowPlayerDetailSidebar(false);
            }
        });
        observer.observe(el);
        return () => observer.disconnect();
    }, []);

    // Save filters whenever they change (kept separate so it doesn't run on search or set changes)
    useEffect(() => {
        if (!disableLocalStorage) {
            saveFilters(filters, source);
        }
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [filters, source]);

    // Clean filters when source changes to remove unavailable filters
    useEffect(() => {
        // A league's or team's limits stay, even ones there's no filter for here (AL cards only, in WOTC)
        const locked = Object.fromEntries(Object.entries(seededDefaultFilters).filter(([key]) => lockedFilterKeys.has(key)));
        const cleanedFilters = { ...cleanFiltersForSource(filters, source), ...locked };
        const cleanedForEditing = { ...cleanFiltersForSource(filtersForEditing, source), ...locked };
        
        // Only update if there are actual changes
        if (JSON.stringify(cleanedFilters) !== JSON.stringify(filters)) {
            setFilters(cleanedFilters);
        }
        if (JSON.stringify(cleanedForEditing) !== JSON.stringify(filtersForEditing)) {
            setFiltersForEditing(cleanedForEditing);
        }
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [source]);

    // Re-seed whenever the injected `defaultFilters` change. A key that was seeded before but
    // is gone from the new seed (e.g. the caller dismissed a "fill this position" flow) is
    // reset to the source default so it doesn't linger in the search.
    const prevSeedRef = useRef<Partial<FilterSelections>>(seededDefaultFilters);
    useEffect(() => {
        const removedKeys = Object.keys(prevSeedRef.current).filter(k => !(k in seededDefaultFilters));
        prevSeedRef.current = seededDefaultFilters;
        const reseed = (prev: FilterSelections): FilterSelections => {
            const cleared = { ...prev } as FilterSelections;
            for (const k of removedKeys) {
                cleared[k as keyof FilterSelections] = sourceDefaults[k as keyof FilterSelections] as never;
            }
            return applyLockedFilters(cleared);
        };
        setFilters(prev => {
            const next = reseed(prev);
            return JSON.stringify(next) === JSON.stringify(prev) ? prev : next;
        });
        setFiltersForEditing(prev => {
            const next = reseed(prev);
            return JSON.stringify(next) === JSON.stringify(prev) ? prev : next;
        });
    }, [applyLockedFilters, seededDefaultFilters, sourceDefaults]);

    // On initial load
    useEffect(() => {
        const loadHierarchyData = async () => {
            if (isHierarchyDataLoaded || isLoadingHierarchyData) return;
            
            setIsLoadingHierarchyData(true);
            try {
                const data = await fetchTeamHierarchy(); // This will use cache if available
                setTeamHierarchyData(data);
                setIsHierarchyDataLoaded(true);
            } catch (error) {
                console.error('Failed to load team hierarchy data:', error);
            } finally {
                setIsLoadingHierarchyData(false);
            }
        };

        loadHierarchyData();
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []); // Empty dependency array - only run once

    // Note: We don't clear selected card when showdown set changes anymore
    // Instead, we let getCardsData handle checking if the card exists in the new results

    // Reload cards when set or filters change
    useEffect(() => {

        setPage(1);
        setHasMore(true);
        setShowdownCards(null); // Clear existing cards immediately

        // Note: intentionally not guarding on `isLoading` — a filter/search change while a
        // previous load is still running should start a fresh fetch now (which aborts the
        // stale one in `getCardsData`), not wait for the old one to finish.
        if (!effectiveShowdownSet) return;

        const timeoutId = setTimeout(() => {
            getCardsData();
        }, 200); // Small delay to prevent rapid successive calls

        return () => clearTimeout(timeoutId);
    // Only My Customs' request depends on the session (sent as a bearer token, required to scope
    // the search) — `authToken` stays a stable `undefined` for other sources so a session
    // resolving/changing (e.g. restoring one from storage on refresh) doesn't refetch every tab.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [effectiveShowdownSet, filters, debouncedSearchText, authToken, scopeFiltersKey]);

    // Abort any in-flight card fetch on unmount
    useEffect(() => () => cardsAbortControllerRef.current?.abort(), []);

    // Debounce search text only
    useEffect(() => {
        if (searchText.length < 2) {
            setDebouncedSearchText('');
            return;
        }
        const timeoutId = setTimeout(() => {
            setDebouncedSearchText(searchText);
        }, 1000); // Delay 1 second

        return () => clearTimeout(timeoutId);
    }, [searchText]);

    // Create ref for intersection observer
    const observer = useRef<IntersectionObserver>(null);
    const lastCardElementRef = useCallback((node: HTMLDivElement) => {
        if (isLoading) return;
        if (observer.current) observer.current.disconnect();
        observer.current = new IntersectionObserver(entries => {
            if (entries[0].isIntersecting && hasMore && !isLoadingMore) {
                loadMoreCards();
            }
        }, {
            root: null
        });
        if (node) observer.current.observe(node);
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [isLoading, hasMore, isLoadingMore]);

    const getCardsData = async (pageNum: number = 1, append: boolean = false) => {

        // My Customs is scoped to the signed-in user — skip the request entirely rather than
        // asking the backend to resolve an empty result for an anonymous "custom card" search.
        if (source === CardSource.CUSTOM && !session) {
            setShowdownCards([]);
            setHasMore(false);
            setWarningMessage("Sign in to see your custom cards.");
            setIsLoading(false);
            setIsLoadingMore(false);
            return;
        }

        // Release cards are always scoped to picked editions — nothing to search until one is chosen.
        if (source === CardSource.RELEASE && !filters.release_edition_id?.length) {
            setShowdownCards([]);
            setHasMore(false);
            setWarningMessage("Pick a release edition to browse its cards.");
            setIsLoading(false);
            setIsLoadingMore(false);
            return;
        }

        // Cancel any in-flight request so a filter/search change doesn't have to wait for the
        // previous (possibly slow) fetch to finish before its results apply.
        cardsAbortControllerRef.current?.abort();
        const abortController = new AbortController();
        cardsAbortControllerRef.current = abortController;
        const requestId = ++cardsRequestIdRef.current;
        const isStale = () => requestId !== cardsRequestIdRef.current;

        // Loading indicators
        if (pageNum === 1) {
            setIsLoading(true);
        } else {
            setIsLoadingMore(true);
        }

        try {

            const pageLimit = 50;
            const searchFilters = debouncedSearchText ? { search: debouncedSearchText } : {};

            // Only include the effective set if filters.showdown_set is not already populated.
            // Release editions fix their own sets, so the header's set doesn't apply there.
            const showdownSetFilter = (filters.showdown_set && filters.showdown_set.length > 0) || source === CardSource.RELEASE
                ? {} 
                : { showdown_set: effectiveShowdownSet };

            if (pageNum === 1) searchedWithoutPlayersRef.current = excludePlayerIds ?? [];

            const combinedFilters = {
                ...filters,
                ...searchFilters,
                ...showdownSetFilter,
                ...scopeFilters,
                exclude_bref_ids: searchedWithoutPlayersRef.current,
                variable_speed: isVariableSpeedAvailable ? filters.variable_speed : undefined,
                two_way_cards: includeTwoWayCards && source === CardSource.BOT ? true : undefined,
                two_way_side_points: includeTwoWayCards && priceTwoWayBySide && source === CardSource.BOT ? true : undefined,
                page: pageNum,
                limit: pageLimit // Cards per page
            };

            // Remove filters with empty arrays or undefined values
            const cleanedFilters = Object.fromEntries(
                Object.entries(combinedFilters).filter(([, v]) => v !== undefined && v !== null && !((typeof v === 'string' || Array.isArray(v)) && v.length === 0))
            );
            const data = await fetchCardData(source, cleanedFilters, authToken, abortController.signal);

            // A newer request superseded this one — drop the response so it can't clobber it.
            if (isStale()) return;

            console.log("Fetched cards data:", { source, filters: cleanedFilters, data });

            let newCardData;
            if (append && showdownCards) {
                newCardData = [...showdownCards, ...data];
                setShowdownCards(newCardData);
            } else {
                newCardData = data;
                setShowdownCards(newCardData);
            }

            // Check if there is more data not loaded yet
            setHasMore(data.length === pageLimit); // If less than limit, no more data

            // Check for warning message using the new data instead of state
            if (newCardData.length === 0 && pageNum === 1) {
                setWarningMessage("No results found for the given filters/search.");
            } else {
                setWarningMessage(null);
            }

            // If we have a selected card and this is the first page (new data load),
            // check if the selected card still exists in the new results
            if (selectedCardForSidebar && pageNum === 1 && newCardData.length > 0) {
                const cardStillExists = newCardData.find(card => card.id === selectedCardForSidebar.id);
                if (cardStillExists) {
                    // Card exists in new results, update the selected card with new data
                    setSelectedCardForSidebar(cardStillExists);
                } else {
                    // Card no longer exists, clear selection
                    setSelectedCardForSidebar(null);
                    setShowPlayerDetailSidebar(false);
                }
            }

        } catch (error) {
            // An aborted request was intentionally cancelled by a newer run — not an error.
            if (error instanceof DOMException && error.name === 'AbortError') return;
            console.error("Error fetching showdown cards:", error);
        } finally {
            // Only the latest request owns the loading indicators; a stale run finishing later
            // must not flip them off while the newer fetch is still going.
            if (!isStale()) {
                setIsLoading(false);
                setIsLoadingMore(false);
            }
        }
    };

    // Load more cards function
    const loadMoreCards = async () => {
        if (!isLoadingMore && hasMore) {
            const nextPage = page + 1;
            setPage(nextPage);
            await getCardsData(nextPage, true); // append = true
        }
    };

    // Handle row selection
    const handleRowClick = (card: CardDatabaseRecord) => {

        const isLargeScreen = window.innerWidth >= 1000 && !compact; // 2xl breakpoint

        console.log("Card clicked:", card);
        if (card.id === selectedCard?.id) {
            // If clicking the same card, close the side menu (if applicable)
            if (isLargeScreen) {
                handleCloseSidebar();
            } else {
                handleCloseModal();
            }
            return;
        }
        if (isLargeScreen) {
            setSelectedCardForSidebar(card);
        } else {
            setSelectedCardForModal(card);
        }
        
        // Check screen size and show appropriate UI
        const isSidebarAlreadyOpen = showPlayerDetailSidebar;
        
        if (isLargeScreen) {
            setShowPlayerDetailSidebar(true);
            
            if (!isSidebarAlreadyOpen) {
                // The grid makes room for the sidebar in one step (no animated reflow), so the
                // selected card can be scrolled back into view on the next frame
                requestAnimationFrame(() => {
                    const selectedElement = document.querySelector(`[data-card-id="${card.id}"]`);
                    if (selectedElement) {
                        selectedElement.scrollIntoView({
                            behavior: smoothScrollBehavior(),
                            block: 'center',
                            inline: 'nearest'
                        });
                    }
                });
            }
        } else {
            setShowPlayerDetailModal(true);
        }
    };

    const handleCloseModal = () => {
        setShowPlayerDetailModal(false);
        setSelectedCardForModal(null);
    };

    // Keep selectedCardForSidebar so the panel doesn't empty out mid-slide; reopening shows it again
    const handleCloseSidebar = () => {
        setShowPlayerDetailSidebar(false);
    }

    // CardDetail puts the sidebar's close button in its own header row, beside the player's name.
    // The sidebar has no floating button of its own, so claiming is a no-op.
    const sidebarPanelClose = useMemo<PanelClose>(() => ({
        onClose: () => setShowPlayerDetailSidebar(false),
        claim: () => () => {},
    }), []);

    // Escape closes the sidebar (the modal handles its own)
    useEffect(() => {
        if (!showPlayerDetailSidebar) return;
        const onKeyDown = (e: KeyboardEvent) => {
            if (e.key === 'Escape') setShowPlayerDetailSidebar(false);
        };
        document.addEventListener('keydown', onKeyDown);
        return () => document.removeEventListener('keydown', onKeyDown);
    }, [showPlayerDetailSidebar]);

    const handleOpenFilters = () => {
        setFiltersForEditing(applyLockedFilters(filters));
        setShowFiltersModal(true);
    }

    const handleApplyQuickFilter = (rawFilters: Record<string, unknown>) => {
        const next = applyLockedFilters({
            ...sourceDefaults,
            ...(rawFilters as Partial<FilterSelections>),
        });
        setFilters(next);
        setFiltersForEditing(next);
    };

    const hasFiltersChanged = JSON.stringify(filters) !== JSON.stringify(filtersForEditing);

    // Remove the getCardsData call from handleFilterApply
    const handleFilterApply = () => {
        // Check if difference between filters and filtersForEditing
        const filtersChanged = JSON.stringify(filters) !== JSON.stringify(filtersForEditing);
        if (filtersChanged) {
            setFilters(applyLockedFilters(filtersForEditing));
        }
        setShowFiltersModal(false);
    }

    const resetFilters = (targets: string[]) => {
        if (targets.includes('filters')) {
            setFilters(defaultFiltersForSource);
        }
        if (targets.includes('editing')) {
            setFiltersForEditing(defaultFiltersForSource);
        }
    }

    // Let callers force a clean slate (e.g. after a pick completes) by bumping resetTrigger.
    useEffect(() => {
        if (resetTrigger === undefined) return;
        setSearchText('');
        resetFilters(['filters', 'editing']);
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [resetTrigger]);

    const makeRemoveFilter = (
        state: FilterSelections,
        setter: React.Dispatch<React.SetStateAction<FilterSelections>>,
    ) => (key: string) => {
        const correspondingKey = key.startsWith('min_')
            ? `max_${key.slice(4)}`
            : key.startsWith('max_')
            ? `min_${key.slice(4)}`
            : null;
        const currentValue = state[key as keyof FilterSelections];
        const correspondingValue = correspondingKey ? state[correspondingKey as keyof FilterSelections] : null;
        const isMatchingMinMax = correspondingKey && correspondingValue !== undefined && correspondingValue !== null && correspondingValue === currentValue;
        setter((prev) => {
            const next = { ...prev, [key]: undefined };
            if (isMatchingMinMax) {
                next[correspondingKey as keyof FilterSelections] = undefined;
            }
            return next;
        });
    };

    const removeFilter = makeRemoveFilter(filters, setFilters);
    const removeFilterForEditing = makeRemoveFilter(filtersForEditing, setFiltersForEditing);

    const filterDisplayText = (key: string, value: FilterValue, overallList: Record<string, unknown>): FilterChipText | undefined => {
        if (key.startsWith('min_chart_') || key.startsWith('max_chart_')) {
            const comparisonOperator = key.startsWith('min_') ? '>=' : '<=';
            const category = key.replace('min_chart_', '').replace('max_chart_', '').toUpperCase();
            const correspondingKey = key.startsWith('min_') ? key.replace('min_chart_', 'max_chart_') : key.replace('max_chart_', 'min_chart_');

            if (overallList[correspondingKey] === value) {
                return key.startsWith('min_') ? { label: `Chart ${category}`, value: String(value) } : undefined;
            }

            return { label: `Chart ${category}`, value: `${comparisonOperator} ${value}` };
        }

        if (key.startsWith('min_') || key.startsWith('max_')) {

            const comparisonOperator = key.startsWith('min_') ? '>=' : '<=';
            let shortKey = key.replace('min_', '').replace('max_', '');

            // Check if there's a max with the same value. If so just display the min and show as `= value` instead of `>= value`
            const correspondingKey = key.startsWith('min_') ? `max_${shortKey}` : `min_${shortKey}`;
            if (overallList[correspondingKey] === value) {
                return key.startsWith('min_') ? { label: snakeToTitleCase(shortKey), value: String(value) } : undefined; // Don't show the max if it's the same as min, it will be redundant. Just show the min as `= value`
            }

            if (shortKey.length == 2) {
                shortKey = shortKey.toUpperCase();
            } else {
                shortKey = snakeToTitleCase(shortKey);
            }

            if (shortKey === 'Real Ip') {
                shortKey = 'Real IP';
            }

            if (shortKey === 'Command') {
                shortKey = 'Control/Onbase';
            }

            return { label: shortKey, value: `${comparisonOperator} ${value}` };
        }

        if (key === 'include_small_sample_size') {
            const selected = value as string[];
            const finalValues = selected.length === 2 ? ['Yes', 'No'] : selected[0] === 'true' ? ['Yes'] : ['No'];
            const finalValue = finalValues.join(',');
            return { label: 'Small Samples?', value: finalValue };
        }

        // Shown by the speed toggle next to the sort instead of as a chip
        if (key === 'variable_speed') return undefined;

        if (key === 'is_hof' || key === 'is_two_way_card') {
            const selected = value as string[];
            const finalValues = selected.length === 2 ? ['Yes', 'No'] : selected[0] === 'true' ? ['Yes'] : ['No'];
            const finalValue = finalValues.join(',');
            return { label: key === 'is_hof' ? 'HOF?' : 'Two-Way?', value: finalValue };
        }

        // Shown by the edition picker in the search bar instead of as a chip
        if (key === 'release_edition_id') return undefined;

        if (key === 'set_expansion') return { label: 'Expansions', value: wotcReleaseLabels({ set_expansion: value as WotcSetExpansion[] }).join(', ') };

        if (key === 'year') return { label: 'Years', value: (value as string[]).join(', ') };

        if (key === 'showdown_set') {
            const finalValue = Array.isArray(value) ? value.map(s => s.toUpperCase()).join(', ') : String(value).toUpperCase();
            return { label: 'Set', value: finalValue };
        }

        const keysWithValuesToTitleCase = ['image_match_type']
        if (keysWithValuesToTitleCase.includes(key)) {
            const finalValue = Array.isArray(value) ? value.map(snakeToTitleCase).join(', ') : snakeToTitleCase(String(value));
            return { label: snakeToTitleCase(key), value: finalValue };
        }

        return { label: snakeToTitleCase(key), value: String(value) };
    }

    const renderLoadingIndicator = () => {
        return (
            <FaBaseballBall
                className="
                    text-3xl
                    animate-bounce
                "
                style={{
                    animationDuration: '0.7s',
                    animationIterationCount: 'infinite'
                }}
            />
        );
    };

    const renderResetButton = (targets: string[]) => {
        return (
            <button type="button" onClick={() => resetFilters(targets)} className={buttonClass('secondary', 'sm', 'mx-1')}>
                <FaArrowRotateRight />
                Reset
            </button>
        );
    };

    // Filter fields that appear both in "Popular" and their home section. Both copies bind to the
    // same `filtersForEditing` keys, so editing either one keeps the other in sync.
    const renderYearsFilter = () => (
        <YearsInput
            value={yearsStringFromFilters(filtersForEditing)}
            onChange={(value) => setFiltersForEditing(prev => ({
                ...prev,
                min_year: undefined,
                max_year: undefined,
                year: undefined,
                ...yearFiltersFromString(value),
            }))}
            openEndedRange
            hints={SEARCH_YEARS_HINTS}
            disabled={isFilterLocked('min_year') || isFilterLocked('max_year') || isFilterLocked('year')}
            isChanged={YEAR_FILTER_KEYS.some(isChanged)}
        />
    );

    const renderPositionsFilter = () => (
        // Same grouped dropdown as the chip row's Positions picker
        <div className="space-y-2">
            <label className={FIELD_LABEL_CLASS}>Positions</label>
            <SetMultiSelect
                variant="form"
                placeholder="Select…"
                options={POSITION_OPTIONS}
                selections={filtersForEditing.positions ?? []}
                onChange={(values) => setFiltersForEditing(prev => ({ ...prev, positions: values }))}
                disabled={isFilterLocked('positions')}
                isChanged={isChanged('positions')}
            />
        </div>
    );

    /** `teamsOnly` drops the Organization/League tiers (always the case where those aren't available, e.g. WOTC).
     *  `alignFirstWithHint` when the first selector sits beside the Years input. */
    const renderTeamFilters = (teamsOnly: boolean, alignFirstWithHint = false) => isFilterAvailable('team', source) && (
        <TeamHierarchy
            hierarchyData={teamHierarchyForSource}
            selectedOrganizations={filtersForEditing.organization}
            selectedLeagues={filtersForEditing.league}
            selectedTeams={filtersForEditing.team}
            onOrganizationChange={(values) => setFiltersForEditing(prev => ({ ...prev, organization: values }))}
            onLeagueChange={(values) => setFiltersForEditing(prev => ({ ...prev, league: values }))}
            onTeamChange={(values) => setFiltersForEditing(prev => ({ ...prev, team: values }))}
            disableOrganization={isFilterLocked('organization')}
            disableLeague={isFilterLocked('league')}
            disableTeam={isFilterLocked('team')}
            teamsOnly={teamsOnly || !isFilterAvailable('organization', source)}
            alignFirstWithHint={alignFirstWithHint}
            changed={{ organization: isChanged('organization'), league: isChanged('league'), team: isChanged('team') }}
        />
    );

    // MARK: Render
    return (
        <div
            style={{ ['--sidebar-offset' as string]: `calc(${verticalOffset} * 0.25rem)` }}
            className={`
                relative flex flex-col ${className}
                md:h-[calc(100vh-var(--sidebar-offset))]
                md:supports-[height:100dvh]:h-[calc(100dvh-var(--sidebar-offset))]
                md:overflow-y-auto
                md:min-h-0
            `}
        >

            {/* Search Bar and Filters */}
            <div
                className="@container sticky top-0 z-10 flex flex-col gap-2 w-full bg-(--background-secondary) py-3"
                style={{ width: `calc(100% - ${showPlayerDetailSidebar ? sidebarWidth : 0}px)` }}
            >

                <div className="flex items-center space-x-2 px-3">

                    <div className="flex flex-1 items-center gap-2 mx-auto">
                        {/* Search Input */}
                        <FormInput
                            label=""
                            type="text"
                            value={searchText || ''}
                            placeholder={isSmallScreen ? "Search" : "Search for a player…"}
                            onChange={(value) => setSearchText(value || '')}
                            className="w-full @2xl:w-1/3 font-bold"
                            isClearable={true}
                            isTitleCase={true}
                            showSearchIcon={true}
                        />

                        {/* Quick Filters */}
                        <QuickFiltersDropdown
                            source={source}
                            defaultPresets={DEFAULT_QUICK_FILTERS[source]}
                            currentFilters={filtersWithoutSorting as Record<string, unknown>}
                            onApply={handleApplyQuickFilter}
                            token={session?.access_token ?? null}
                        />

                        {/* Filters */}
                        <button
                            onClick={handleOpenFilters}
                            className={fieldClass('lg', 'flex items-center gap-2 cursor-pointer')}>
                            <FaFilter className="text-primary" />
                            <span className="hidden @2xl:inline">Filter</span>
                        </button>

                        {/* WOTC Set Multi-Select (replaces the set filter in the modal) */}
                        {isFilterAvailable('showdown_set', source) && !isFilterLocked('showdown_set') && (
                            <SetMultiSelect
                                className="shrink-0"
                                options={WOTC_SET_VALUES.map(set => ({ value: set, icon: <SetBadge set={set} /> }))}
                                selections={wotcSetSelections}
                                onChange={(values) => {
                                    setFilters(prev => ({ ...prev, showdown_set: values }));
                                    setFiltersForEditing(prev => ({ ...prev, showdown_set: values }));
                                }}
                                defaultIcon={<SetBadge set={userShowdownSet} />}
                            />
                        )}

                        {toolbarSlot}

                        {/* List / Thumbnail view toggle */}
                        {enableThumbnailView && (
                            <div className={`${FIELD_FRAME_CLASS} flex shrink-0 h-11 p-1 gap-1`}>
                                {([
                                    { mode: 'list', icon: <FaTableList />, label: 'Detailed view' },
                                    { mode: 'thumbnail', icon: <FaImage />, label: 'Image view' },
                                ] as const).map(({ mode, icon, label }) => (
                                    <button
                                        key={mode}
                                        type="button"
                                        aria-label={label}
                                        title={label}
                                        aria-pressed={viewMode === mode}
                                        onClick={() => handleViewModeChange(mode)}
                                        className={`
                                            px-2.5 rounded-plate flex items-center cursor-pointer transition-colors
                                            ${viewMode === mode
                                                ? 'bg-(--background-tertiary) text-(--text-primary)'
                                                : 'text-(--text-tertiary) hover:text-(--text-primary) hover:bg-(--background-tertiary)'}
                                        `}
                                    >
                                        {icon}
                                    </button>
                                ))}
                            </div>
                        )}

                        {/* Showdown Set Override. Small screens give it a fixed narrow size container so the
                            badge abbreviates ('05); elsewhere it hugs the full badge (the menu still sizes
                            itself to its options). */}
                        {showSetOverride && (
                            <div className={isSmallScreen ? '@container shrink-0 w-24' : 'shrink-0'}>
                                <CustomSelect
                                    className="shrink-0"
                                    size="lg"
                                    dropdownClassName="text-xs sm:text-sm"
                                    align="auto"
                                    labelClassName="hidden"
                                    value={showdownSetOverride ?? ''}
                                    onChange={(v) => setShowdownSetOverride(v === '' ? null : v)}
                                    options={[
                                        { ...setSelectOption(userShowdownSet, { label: ' (Default)', compact: true }), value: '' },
                                        ...showdownSets.map(set => setSelectOption(set.value, { compact: true })),
                                    ]}
                                    showDropdownArrow={true}
                                />
                            </div>
                        )}
                    </div>
                    

                    {/* If lg screen, show open button for side menu */}
                    {!compact && !showPlayerDetailSidebar && (
                        <button
                            type="button"
                            onClick={() => setShowPlayerDetailSidebar(true)}
                            aria-label="Open card detail"
                            className={fieldClass('lg', 'hidden @2xl:flex items-center gap-2 shrink-0 cursor-pointer')}>
                            <FaAddressCard className="text-(--text-secondary)" />
                            <span className="hidden @5xl:inline whitespace-nowrap">Card detail</span>
                        </button>
                    )}

                </div>

                {/* Show selected filters with X to remove */}
                <div className="relative flex flex-row gap-2">

                    <div className="flex flex-1 gap-2 overflow-x-scroll scrollbar-hide px-3">
                        {/* Sorting Summary */}
                        <SortButton
                            selectedOption={selectedSortOption}
                            sortDirection={filters.sort_direction ?? 'desc'}
                            sortOptionGroups={sortOptionGroups}
                            onSortByChange={(value) => setFilters(prev => ({ ...prev, sort_by: value }))}
                            onSortDirectionChange={(dir) => setFilters(prev => ({ ...prev, sort_direction: dir }))}
                            disableSortBy={isFilterLocked('sort_by')}
                            disableSortDirection={isFilterLocked('sort_direction')}
                        />

                        {/* Standard (10/15/20) vs variable speed for 2000/2001 cards */}
                        {isVariableSpeedAvailable && (
                            <FormEnabler
                                size="sm"
                                className="shrink-0"
                                label={<><span className="@2xl:hidden">Var SPD</span><span className="hidden @2xl:inline">Variable Speed</span></>}
                                title="Uncapped speed on 2000/2001 hitters instead of 10/15/20, with points to match"
                                isEnabled={!!filters.variable_speed}
                                isDisabled={isFilterLocked('variable_speed')}
                                onChange={(isEnabled) => {
                                    // Explicit false, so an unset key falls back to the variable speed default
                                    const variable_speed = !isEnabled;
                                    setFilters(prev => ({ ...prev, variable_speed }));
                                    setFiltersForEditing(prev => ({ ...prev, variable_speed }));
                                }}
                            />
                        )}

                        {/* Positions (always exposed; replaces the positions chip) */}
                        <SetMultiSelect
                            className="shrink-0"
                            variant="pill"
                            prefix={<><span className="@2xl:hidden">Pos</span><span className="hidden @2xl:inline">Positions</span></>}
                            placeholder="All"
                            options={POSITION_OPTIONS}
                            selections={filters.positions ?? []}
                            onChange={(values) => {
                                setFilters(prev => ({ ...prev, positions: values }));
                                setFiltersForEditing(prev => ({ ...prev, positions: values }));
                            }}
                            disabled={isFilterLocked('positions')}
                            isChanged={isChanged('positions')}
                        />

                        {/* Selected Filters — locked ones stay visible but can't be removed */}
                        {/* The last element should add lots of padding */}
                        {Object.entries(filtersWithoutSorting)
                            // Positions has its own always-visible dropdown in this row
                            .filter(([key]) => key !== 'positions')
                            .filter(([, value]) => !(value === undefined || value === null || (Array.isArray(value) && value.length === 0)))
                            .sort(([a], [b]) => Number(isFilterLocked(a as keyof FilterSelections)) - Number(isFilterLocked(b as keyof FilterSelections)))
                            .map(([key, value]) => {
                                const chipText = filterDisplayText(key, value as FilterValue, filtersWithoutSorting);
                                if (!chipText) return null;
                                return <FilterChip key={key} text={chipText} locked={isFilterLocked(key as keyof FilterSelections)} onRemove={() => removeFilter(key)} />;
                            }
                        )}

                        {/* Add Blank element with width of 32 */}
                        <div className="shrink-0 w-16"></div>
                    </div>

                    {/* Reset Button */}
                    {hasCustomFiltersApplied && (
                        <div className="absolute right-0 flex justify-end shadow-overlay">
                            {renderResetButton(['filters', 'editing'])}
                        </div>
                    )}
                </div>

            </div>

            {/* Flex between main content and side menu */}
            <div ref={sidebarContainerRef} className="@container flex flex-1">

                {/* Main Content Area */}
                <div
                    ref={cardScrollParentRef}
                    className="relative flex-1 min-w-0 md:overflow-y-auto"
                    style={{ marginRight: showPlayerDetailSidebar ? sidebarWidth : 0 }}
                >
                    {/* auto-fill (not auto-fit) keeps the empty tracks, so one or two results stay
                        column-width instead of stretching across the whole results area. */}
                    <div className={`py-2 px-3 grid gap-3 md:gap-4 ${isThumbnailView
                        ? 'grid-cols-[repeat(auto-fill,minmax(140px,1fr))] md:grid-cols-[repeat(auto-fill,minmax(170px,1fr))]'
                        : 'grid-cols-[repeat(auto-fill,minmax(300px,1fr))]'}`}
                    >
                        {/* Skeleton placeholders while loading with no cards yet */}
                        {showSkeletons && Array.from({ length: 30 }, (_, i) => (
                            isThumbnailView
                                ? <CardThumbnailSkeleton key={`skeleton-${i}`} />
                                : <CardItemSkeleton key={`skeleton-${i}`} />
                        ))}

                        {/* Iterate through showdownCards and display each card */}
                        {displayedCards?.map((cardRecord, index) => {
                            const resolvedAction: CardItemActionButton | undefined = actionButton
                                ? { ...actionButton, onClick: () => actionButton.onClick(cardRecord) }
                                : undefined;
                            const resolvedSecondary = secondaryAction?.(cardRecord);
                            return (
                                <div
                                    key={cardRecord.id}
                                    data-card-id={cardRecord.id}
                                    ref={displayedCards.length === (index + 1) ? lastCardElementRef : null}
                                >
                                    {isThumbnailView && (
                                        <CardThumbnailFromCardDatabaseRecord
                                            card={cardRecord}
                                            onClick={() => handleRowClick(cardRecord)}
                                            isSelected={selectedCard?.id === cardRecord.id}
                                            actionButton={resolvedAction}
                                            secondaryActionButton={resolvedSecondary}
                                        />
                                    )}
                                    {!isThumbnailView && source === CardSource.WOTC && (
                                        <CardItemFromCard
                                            card={cardRecord.card_data}
                                            onClick={() => handleRowClick(cardRecord)}
                                            isSelected={selectedCard?.id === cardRecord.id}
                                            actionButton={resolvedAction}
                                        />
                                    )}
                                    {!isThumbnailView && source === CardSource.CUSTOM && (
                                        <CardItemFromCard
                                            card={cardRecord.card_data}
                                            onClick={() => handleRowClick(cardRecord)}
                                            isSelected={selectedCard?.id === cardRecord.id}
                                            actionButton={resolvedAction}
                                            sourceOverride={CardSource.CUSTOM}
                                        />
                                    )}
                                    {/* Release edition cards are card_bot snapshots — same record shape as BOT */}
                                    {!isThumbnailView && (source === CardSource.BOT || source === CardSource.RELEASE) && (
                                        <CardItemFromCardDatabaseRecord
                                            card={cardRecord}
                                            onClick={() => handleRowClick(cardRecord)}
                                            isSelected={selectedCard?.id === cardRecord.id}
                                            actionButton={resolvedAction}
                                            secondaryActionButton={resolvedSecondary}
                                            ptsChangeField={filters.sort_by === 'points_change_yoy' ? 'points_change_yoy' : 'points_change'}
                                            onTwoWaySideChange={(side) => setTwoWaySideByRowId((sides) => ({ ...sides, [cardRecord.id]: side }))}
                                        />
                                    )}
                                    {!isThumbnailView && source === CardSource.WBC && (
                                        <CardItemFromCardDatabaseRecord
                                            card={cardRecord}
                                            onClick={() => handleRowClick(cardRecord)}
                                            isSelected={selectedCard?.id === cardRecord.id}
                                            actionButton={resolvedAction}
                                        />
                                    )}
                                </div>
                            );
                        })}
                    </div>

                    {/* No results found message */}
                    {warningMessage && (
                        <div className="flex justify-center p-6 text-secondary bg-(--primary)/10 rounded-card m-10">
                            <span className="text-sm">{warningMessage}</span>
                        </div>
                    )}

                    {/* Loading more indicator at bottom */}
                    {isLoadingMore && (
                        <div className="flex justify-center py-4">
                            {renderLoadingIndicator()}
                        </div>
                    )}

                    {/* No more results indicator */}
                    {!hasMore && displayedCards && displayedCards.length > 50 && (
                        <div className="flex justify-center p-6 text-secondary">
                            <span className="text-sm">No more cards to load</span>
                        </div>
                    )}

                </div>

                
                {/* Right Sidebar. Only the panel's transform animates: the grid and toolbar make room
                    in one step, so the card grid reflows once instead of on every frame. Opening
                    eases out on the side menu's curve, closing eases in and runs a little faster. */}
                <aside
                    aria-label="Card detail"
                    aria-hidden={!showPlayerDetailSidebar}
                    inert={!showPlayerDetailSidebar}
                    style={{ top: `calc(${verticalOffset} * 0.25rem)`, width: sidebarWidth }}
                    className={`
                    fixed right-0 bottom-0 z-30
                    bg-(--background-primary) border-l border-(--divider)
                    transition-transform will-change-transform
                    ${showPlayerDetailSidebar
                        ? 'translate-x-0 duration-300 ease-(--side-menu-ease)'
                        : 'translate-x-full duration-200 ease-[cubic-bezier(0.32,0,0.67,0)]'}
                    hidden @2xl:block
                `}>
                    <ResizeHandle {...sidebarResizeProps} label="Resize card detail" />

                    {/* Sidebar Content — CardDetail's header (name, actions, close) pins to the top */}
                    <div className="h-full flex flex-col">
                        <PinnedFooterScrollArea className="flex-1">
                            <PanelCloseContext.Provider value={sidebarPanelClose}>
                            <CardDetail
                                showdownBotCardData={{ card: selectedCardForSidebar?.card_data } as ShowdownBotCardAPIResponse}
                                cardId={selectedCardForSidebar?.card_id}
                                styleOverrides={sidebarStyleOverrides}
                                variableSpeed={!!selectedCardForSidebar?.is_variable_speed_00_01}
                                initialTwoWaySide={detailTwoWaySide(selectedCardForSidebar)}
                                enableTwoWayImageToggle
                                hideTrendGraphs={true}
                                context='explore'
                                parent="sidebar"
                                onDraft={actionButton && selectedCardForSidebar
                                    ? () => { actionButton.onClick(selectedCardForSidebar); handleCloseSidebar(); }
                                    : undefined}
                                draftDisabled={actionButton?.disabled}
                                draftLabel={actionButton?.detailLabel}
                                enableSetSwitcher={enableSetSwitcher}
                                localStyleDefaults={enableStyleEditor ? CARD_STYLE_DEFAULTS : undefined}
                                releaseSource={sidebarReleaseSource}
                            />
                            </PanelCloseContext.Provider>
                        </PinnedFooterScrollArea>
                    </div>
                </aside>
                

            </div>

            {/* Add Loading Indicator in the middle of the screen */}
            {isLoading && !showSkeletons && (
                <div className="
                    absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2
                    bg-(--background-secondary) border border-(--divider) shadow-overlay
                    p-4 rounded-card
                    flex items-center space-x-2
                    z-10
                ">
                    {renderLoadingIndicator()}
                </div>
            )}

            {/* Player Detail Modal */}
            <div className={showPlayerDetailModal && selectedCardForModal ? '' : 'hidden pointer-events-none'}>
                <Modal onClose={handleCloseModal} isVisible={showPlayerDetailModal && !!selectedCardForModal}>
                    <CardDetail
                        showdownBotCardData={selectedCardForModal ? { card: selectedCardForModal.card_data } as ShowdownBotCardAPIResponse : undefined}
                        cardId={selectedCardForModal?.card_id}
                        styleOverrides={modalStyleOverrides}
                        variableSpeed={!!selectedCardForModal?.is_variable_speed_00_01}
                        initialTwoWaySide={detailTwoWaySide(selectedCardForModal)}
                        enableTwoWayImageToggle
                        hideTrendGraphs={true}
                        context='explore'
                        parent="modal"
                        onDraft={actionButton && selectedCardForModal
                            ? () => { actionButton.onClick(selectedCardForModal); handleCloseModal(); }
                            : undefined}
                        draftDisabled={actionButton?.disabled}
                        draftLabel={actionButton?.detailLabel}
                        enableSetSwitcher={enableSetSwitcher}
                        localStyleDefaults={enableStyleEditor ? CARD_STYLE_DEFAULTS : undefined}
                        releaseSource={modalReleaseSource}
                    />
                </Modal>
            </div>

            {/* MARK: Filters Modal */}
            {showFiltersModal && (
                <Modal onClose={handleFilterApply} disableCloseButton={true}>

                    <div className="min-h-48 max-h-[80vh] md:min-h-128 md:max-h-[90vh]">

                        {/* Header */}
                        <div 
                            className="
                                sticky top-0 flex flex-col
                                gap-y-1 mb-4 px-4 pb-3 pt-4 z-10
                                border-b-2 border-form-element 
                                bg-(--background-secondary)
                            ">
                            
                            {/* Title and actions share a row (in flow, so they never cover the chips below) */}
                            <div className="flex flex-wrap items-center justify-between gap-2">
                                <Heading level="section">Filter Options</Heading>

                                <div className="flex items-center gap-2 text-sm text-(--background-primary)">
                                    {/* Collapse / expand every section */}
                                    <button
                                        type="button"
                                        onClick={() => setAllFilterSectionsOpen(!anyFilterSectionOpen)}
                                        className={buttonClass('secondary', 'sm')}
                                        title={anyFilterSectionOpen ? 'Collapse all sections' : 'Expand all sections'}
                                    >
                                        {anyFilterSectionOpen ? <FaAnglesUp /> : <FaAnglesDown />}
                                        <span className="hidden sm:inline">{anyFilterSectionOpen ? 'Collapse' : 'Expand'}</span>
                                    </button>

                                    {/* Reset button */}
                                    {renderResetButton(['editing'])}

                                    {/* Apply or Close Button */}
                                    {hasFiltersChanged ? (
                                        <button
                                            onClick={handleFilterApply}
                                            className="bg-(--success) rounded-control flex items-center px-2 gap-1 py-1 cursor-pointer"
                                        >
                                            <FaCheck />
                                            <span className="font-bold">Apply</span>
                                        </button>
                                    ) : (
                                        <button
                                            onClick={handleFilterApply}
                                            className="bg-(--warning) rounded-control flex items-center px-3 gap-1 py-1 cursor-pointer"
                                        >
                                            <FaXmark />
                                            <span className="font-bold">Exit</span>
                                        </button>
                                    )}
                                </div>
                            </div>

                            {/* Filters Summary */}
                            <div className="flex flex-1 gap-2 overflow-x-scroll scrollbar-hide">

                                {selectedSortOptionForEditing && (
                                    <button
                                        className="flex items-center bg-(--background-secondary) rounded-control px-2 py-1 text-sm text-nowrap cursor-pointer"
                                        disabled={isFilterLocked('sort_direction')}
                                        onClick={() => setFiltersForEditing((prev) => ({ ...prev, sort_direction: prev.sort_direction === 'asc' ? 'desc' : 'asc' }))} // Toggle direction
                                    >
                                        <div className="flex flex-row gap-1 items-center">
                                            Sort:
                                            {selectedSortOptionForEditing.icon && <span className="text-primary">{selectedSortOptionForEditing.icon}</span>}
                                            <span>
                                                {selectedSortOptionForEditing.label || "N/A"} {filtersForEditing.sort_direction === 'asc' ? '↑' : '↓'}
                                            </span>
                                        </div>
                                    </button>
                                )}

                                {Object.entries(filtersWithoutSortingForEditing)
                                    .filter(([, value]) => !(value === undefined || value === null || (Array.isArray(value) && value.length === 0)))
                                    .sort(([a], [b]) => Number(isFilterLocked(a as keyof FilterSelections)) - Number(isFilterLocked(b as keyof FilterSelections)))
                                    .map(([key, value]) => {
                                        const chipText = filterDisplayText(key, value as FilterValue, filtersWithoutSortingForEditing);
                                        if (!chipText) return null;
                                        return <FilterChip key={key} text={chipText} locked={isFilterLocked(key as keyof FilterSelections)} onRemove={() => removeFilterForEditing(key)} />;
                                    }
                                )}
                            </div>
                        </div>

                        {/* Filters */}
                        <div className="flex flex-col gap-4 pb-12 px-4">

                            {/* Popular - shortcuts to the most-used filters (duplicated from their sections below) */}
                            <FormSection title="Popular" icon={<FaStar />} {...filterSectionProps('popular')}>
                                {renderYearsFilter()}
                                <HintAligned>{renderPositionsFilter()}</HintAligned>
                                {renderTeamFilters(true)}
                            </FormSection>

                            {/* Sorting */}
                            <FormSection title="Sorting" icon={<FaSort />} {...filterSectionProps('sorting')}>

                                <FormDropdown
                                    label="Sort Category"
                                    options={sortOptions}
                                    selectedOption={filtersForEditing.sort_by || 'points'}
                                    onChange={(value) => setFiltersForEditing({ ...filtersForEditing, sort_by: value })}
                                    disabled={isFilterLocked('sort_by')}
                                    isChanged={isChanged('sort_by')}
                                />

                                <FormDropdown
                                    label="Sort Direction"
                                    options={[
                                        { value: 'asc', label: 'Ascending', icon: <FaArrowUp /> },
                                        { value: 'desc', label: 'Descending', icon: <FaArrowDown /> },
                                    ]}
                                    selectedOption={filtersForEditing.sort_direction || 'asc'}
                                    onChange={(value) => setFiltersForEditing({ ...filtersForEditing, sort_direction: value })}
                                    disabled={isFilterLocked('sort_direction')}
                                    isChanged={isChanged('sort_direction')}
                                />

                            </FormSection>

                            {/* Expansion and Edition */}
                            {isFilterAvailable('showdown_set', source) && (

                                <FormSection title="Expansion and Edition" icon={<FaLayerGroup />} {...filterSectionProps('expansion')}>

                                    {/* Expansion */}
                                    <MultiSelect
                                        label="Expansion"
                                        options={[
                                            { value: 'BS', label: 'BASE SET' },
                                            { value: 'TD', label: 'TRADING DEADLINE' },
                                            { value: 'PR', label: 'PENNANT RUN' },
                                            { value: 'PM', label: 'PROMO' },
                                            { value: 'ASG', label: 'ALL-STAR GAME' },
                                        ]}
                                        selections={filtersForEditing.expansion || []}
                                        onChange={(values) => setFiltersForEditing({ ...filtersForEditing, expansion: values })}
                                        disabled={isFilterLocked('expansion')}
                                        isChanged={isChanged('expansion')}
                                    />

                                    {/* Edition */}
                                    <MultiSelect
                                        label="Edition"
                                        options={[
                                            { value: 'NONE', label: 'None' },
                                            { value: 'CC', label: 'Cooperstown Collection' },
                                            { value: 'SS', label: 'Super Season' },
                                            { value: 'RS', label: 'Rookie Season' },
                                            { value: 'ASG', label: 'All-Star' },
                                        ]}
                                        selections={filtersForEditing.edition || []}
                                        onChange={(values) => setFiltersForEditing({ ...filtersForEditing, edition: values })}
                                        disabled={isFilterLocked('edition')}
                                        isChanged={isChanged('edition')}
                                    />
                                
                                </FormSection>
                            )}


                            <FormSection title="Seasons and Teams" icon={<FaCalendarAlt />} {...filterSectionProps('seasons')}>
                                {/* Filters options */}

                                {renderYearsFilter()}

                                {renderTeamFilters(false, true)}

                                {isFilterAvailable('is_multi_team', source) && (
                                    <MultiSelect
                                        label="Multi-Team Season?"
                                        options={[
                                            { value: 'true', label: 'Yes' },
                                            { value: 'false', label: 'No' },
                                        ]}
                                        selections={filtersForEditing.is_multi_team}
                                        onChange={(values) => setFiltersForEditing({ ...filtersForEditing, is_multi_team: values })}
                                        disabled={isFilterLocked('is_multi_team')}
                                        isChanged={isChanged('is_multi_team')}
                                    />
                                )}

                                {isFilterAvailable('wbc_team', source) && (
                                    <HintAligned>
                                        <MultiSelect
                                            label="WBC Team"
                                            options={[
                                                { value: 'AUS', label: 'AUS' },
                                                { value: 'BRA', label: 'BRA' },
                                                { value: 'CAN', label: 'CAN' },
                                                { value: 'COL', label: 'COL' },
                                                { value: 'CUB', label: 'CUB' },
                                                { value: 'CZE', label: 'CZE' },
                                                { value: 'DOM', label: 'DOM' },
                                                { value: 'GBR', label: 'GBR' },
                                                { value: 'ISR', label: 'ISR' },
                                                { value: 'ITA', label: 'ITA' },
                                                { value: 'JPN', label: 'JPN' },
                                                { value: 'KOR', label: 'KOR' },
                                                { value: 'MEX', label: 'MEX' },
                                                { value: 'NCA', label: 'NCA' },
                                                { value: 'NED', label: 'NED' },
                                                { value: 'PAN', label: 'PAN' },
                                                { value: 'PUR', label: 'PUR' },
                                                { value: 'TPE', label: 'TPE' },
                                                { value: 'USA', label: 'USA' },
                                                { value: 'VEN', label: 'VEN' },
                                            ]}
                                            selections={filtersForEditing.wbc_team || []}
                                            onChange={(values) => setFiltersForEditing({ ...filtersForEditing, wbc_team: values })}
                                            disabled={isFilterLocked('wbc_team')}
                                            isChanged={isChanged('wbc_team')}
                                        />
                                    </HintAligned>
                                )}

                                {isFilterAvailable('pro_league', source) && (
                                    <MultiSelect
                                        label="Pro League"
                                        options={[
                                            { value: 'MLB', label: 'MLB' },
                                            { value: 'NPB', label: 'NPB' },
                                            { value: 'KBO', label: 'KBO' },
                                            { value: 'MILB', label: 'MiLB' },
                                        ]}
                                        selections={filtersForEditing.pro_league || []}
                                        onChange={(values) => setFiltersForEditing({ ...filtersForEditing, pro_league: values })}
                                        disabled={isFilterLocked('pro_league')}
                                        isChanged={isChanged('pro_league')}
                                    />
                                )}

                            </FormSection>


                            <FormSection title="Positions and Hand" icon={<FaMitten />} {...filterSectionProps('positions')}>
                                <MultiSelect
                                    label="Player Type"
                                    options={[
                                        { value: 'HITTER', label: 'Hitter' },
                                        { value: 'PITCHER', label: 'Pitcher' },
                                    ]}
                                    selections={filtersForEditing.player_type}
                                    onChange={(values) => setFiltersForEditing({ ...filtersForEditing, player_type: values })}
                                    disabled={isFilterLocked('player_type')}
                                    isChanged={isChanged('player_type')}
                                />

                                {includeTwoWayCards && isFilterAvailable('is_two_way_card', source) && (
                                    <MultiSelect
                                        label="Two-Way?"
                                        options={[
                                            { value: 'true', label: 'Yes' },
                                            { value: 'false', label: 'No' },
                                        ]}
                                        selections={filtersForEditing.is_two_way_card || []}
                                        onChange={(values) => setFiltersForEditing({ ...filtersForEditing, is_two_way_card: values.length > 0 ? values : undefined })}
                                        disabled={isFilterLocked('is_two_way_card')}
                                        isChanged={isChanged('is_two_way_card')}
                                    />
                                )}

                                {renderPositionsFilter()}

                                <MultiSelect
                                    label="Hand"
                                    options={[
                                        { value: 'L', label: 'Left' },
                                        { value: 'R', label: 'Right' },
                                        { value: 'S', label: 'Switch' },
                                    ]}
                                    selections={filtersForEditing.hand || []}
                                    onChange={(values) => setFiltersForEditing({ ...filtersForEditing, hand: values })}
                                    disabled={isFilterLocked('hand')}
                                    isChanged={isChanged('hand')}
                                />
                            </FormSection>

                            {isFilterAvailable('min_pa', source) && (
                                <FormSection title="Real Stats and Awards" icon={<FaHashtag />} {...filterSectionProps('realStats')}>

                                    {REAL_RANGE_FILTERS.map(def => (
                                        <RangeFilter
                                            key={def.minKey as string}
                                            label={def.label}
                                            {...bindRange(def.minKey, def.maxKey)}
                                        />
                                    ))}

                                    {isFilterAvailable('include_small_sample_size', source) && (
                                        <MultiSelect
                                            label="Include Small Sample Sizes?"
                                            labelDescription="Defined as PA&lt;250 for Hitters, IP&lt;75 for Starters, IP&lt;30 for Relievers"
                                            options={[
                                                { value: 'true', label: 'Yes' },
                                                { value: 'false', label: 'No' },
                                            ]}
                                            selections={filtersForEditing.include_small_sample_size || []}
                                            onChange={(values) => setFiltersForEditing({ ...filtersForEditing, include_small_sample_size: values })}
                                            disabled={isFilterLocked('include_small_sample_size')}
                                            isChanged={isChanged('include_small_sample_size')}
                                        />
                                    )}

                                    {isFilterAvailable('awards', source) && (
                                        <MultiSelect
                                            label="Awards"
                                            options={[
                                                { value: 'MVP-1', label: 'MVP' },
                                                { value: 'CYA-1', label: 'Cy Young' },
                                                { value: 'ROY-1', label: 'Rookie of the Year' },
                                                { value: 'GG', label: 'Gold Glove' },
                                                { value: 'SS', label: 'Silver Slugger' },
                                                { value: 'AS', label: 'All-Star' },
                                                { value: 'MVP-*', label: 'MVP Votes' },
                                                { value: 'CYA-*', label: 'Cy Young Votes' },
                                                { value: 'ROY-*', label: 'Rookie of the Year Votes' },
                                            ]}
                                            selections={filtersForEditing.awards || []}
                                            onChange={(values) => setFiltersForEditing({ ...filtersForEditing, awards: values })}
                                            disabled={isFilterLocked('awards')}
                                            isChanged={isChanged('awards')}
                                        />
                                    )}

                                    {isFilterAvailable('is_hof', source) && (
                                        <MultiSelect
                                            label="HOF?"
                                            options={[
                                                { value: 'true', label: 'Yes' },
                                                { value: 'false', label: 'No' },
                                            ]}
                                            selections={filtersForEditing.is_hof ? filtersForEditing.is_hof.map(String) : []}
                                            onChange={(values) => setFiltersForEditing({ ...filtersForEditing, is_hof: values.length > 0 ? values : undefined })}
                                            disabled={isFilterLocked('is_hof')}
                                            isChanged={isChanged('is_hof')}
                                        />
                                    )}
                                </FormSection>
                            )}

                            <FormSection title="Showdown Attributes" icon={<FaAddressCard />} {...filterSectionProps('attributes')}>
                                {SHOWDOWN_METADATA_RANGE_FILTERS.map(def => (
                                    <RangeFilter
                                        key={def.minKey as string}
                                        label={def.label}
                                        {...bindRange(def.minKey, def.maxKey)}
                                    />
                                ))}

                                {SHOWDOWN_FIELDING_RANGE_FILTERS.map(def => (
                                    <RangeFilter
                                        key={def.minKey as string}
                                        label={def.label}
                                        {...bindRange(def.minKey, def.maxKey)}
                                    />
                                ))}

                                <MultiSelect
                                    label="Icons"
                                    options={[
                                            { value: 'V', label: 'V' },
                                            { value: 'S', label: 'S' },
                                            { value: 'G', label: 'G' },
                                            { value: 'HR', label: 'HR' },
                                            { value: 'SB', label: 'SB' },
                                            { value: 'CY', label: 'CY' },
                                            { value: '20', label: '20' },
                                            { value: 'K', label: 'K' },
                                            { value: 'RP', label: 'RP' },
                                            { value: 'R', label: 'R' },
                                            { value: 'RY', label: 'RY' }
                                    ]}
                                    selections={filtersForEditing.icons || []}
                                    onChange={(values) => setFiltersForEditing({ ...filtersForEditing, icons: values })}
                                    disabled={isFilterLocked('icons')}
                                    isChanged={isChanged('icons')}
                                />
                            </FormSection>

                            <FormSection title="Showdown Chart" icon={<FaTable />} {...filterSectionProps('chart')}>
                                {isFilterAvailable('is_errata', source) && (
                                    <MultiSelect
                                        label="Errata?"
                                        options={[
                                            { value: 'true', label: 'Yes' },
                                            { value: 'false', label: 'No' },
                                        ]}
                                        selections={filtersForEditing.is_errata ? filtersForEditing.is_errata.map(String) : []}
                                        onChange={(values) => setFiltersForEditing({ ...filtersForEditing, is_errata: values.length > 0 ? values : undefined })}
                                        disabled={isFilterLocked('is_errata')}
                                        isChanged={isChanged('is_errata')}
                                    />
                                )}

                                {SHOWDOWN_CHART_RANGE_FILTERS.map(def => (
                                    <RangeFilter
                                        key={def.minKey as string}
                                        label={def.label}
                                        {...bindRange(def.minKey, def.maxKey)}
                                    />
                                ))}

                                <p className="col-span-full text-xs text-secondary -mb-2">
                                    Chart Values: number of chart slots (out of 20) per category. Excludes 21+ overflow slots.
                                </p>

                                {SHOWDOWN_CHART_VALUES_RANGE_FILTERS.map(def => (
                                    <RangeFilter
                                        key={def.minKey as string}
                                        label={def.label}
                                        {...bindRange(def.minKey, def.maxKey)}
                                    />
                                ))}

                                {isFilterAvailable('is_chart_outlier', source) && (
                                    <MultiSelect
                                        label="Chart Outlier?"
                                        options={[
                                            { value: 'true', label: 'Yes' },
                                            { value: 'false', label: 'No' },
                                        ]}
                                        selections={filtersForEditing.is_chart_outlier ? filtersForEditing.is_chart_outlier.map(String) : []}
                                        onChange={(values) => setFiltersForEditing({ ...filtersForEditing, is_chart_outlier: values.length > 0 ? values : undefined })}
                                        disabled={isFilterLocked('is_chart_outlier')}
                                        isChanged={isChanged('is_chart_outlier')}
                                    />
                                )}

                            </FormSection>

                            {isFilterAvailable('image_match_type', source) && (
                                <FormSection title="Image Attributes" icon={<FaImage />} {...filterSectionProps('image')}>
                                    <MultiSelect
                                        label="Auto Image Classification"
                                        options={IMAGE_MATCH_TYPE_OPTIONS}
                                        selections={filtersForEditing.image_match_type}
                                        onChange={(values) => setFiltersForEditing({ ...filtersForEditing, image_match_type: values })}
                                        disabled={isFilterLocked('image_match_type')}
                                        isChanged={isChanged('image_match_type')}
                                    />
                                </FormSection>
                            )}

                        </div>


                    </div>
                </Modal>
            )}
        </div>
    );
}