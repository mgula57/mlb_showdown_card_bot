import { useState, useEffect, useRef, useMemo, useCallback, memo } from 'react';
import * as Tabs from '@radix-ui/react-tabs';

import type { Team, TeamUpdatePayload, LineupSlot, PitcherAssignment, TeamRosterSlot, AutofillStrategy, AutofillResult, PickSource, GuidedOption, GuidedFillOrder } from '../../api/userTeams';
import { fetchTeam, autofillTeam, isTeamDrafting, isTeamSetupValid, uploadTeamLogo, deleteTeamLogo, adminDeleteTeam, validateTeamLogoFile, recordTeamView, ROTATION_ROLES, BULLPEN_ROLES, MAX_STARTERS, DEFAULT_LINEUP_NAME } from '../../api/userTeams';
import { useAuth } from '../auth/AuthContext';
import { CommentsPanel } from '../shared/comments/CommentsPanel';
import { PublishToFeaturedModal } from './PublishToFeaturedModal';
import { AutofillPanel } from './AutofillPanel';
import { GuidedDraftPanel, GUIDED_DOCK_HEIGHT_CLASS } from './GuidedDraftPanel';
import { NewBadge } from '../shared/NewBadge';
import { DraftModeChooser, DraftModeBannerToggle } from './DraftModeChooser';
import { ModeBannerButton } from '../shared/ModeBanner';
import type { DraftMode, DraftStartChoice } from './DraftModeChooser';
import { useGuidedDraft } from '../../hooks/useGuidedDraft';
import { TeamLogo } from './TeamLogo';
import { fetchCardData, type CardDatabaseRecord } from '../../api/card_db/cardDatabase';
import type { CardSource as CardSourceType } from '../../types/cardSource';
import { CardSource } from '../../types/cardSource';
import { useCardMap } from '../../hooks/useCardMap';
import { SHORT_SCREEN_QUERY, useMediaQuery } from '../../hooks/useMediaQuery';
import { bannerTokens, getContrastTextColor } from "../../functions/colors";
import { FieldView, FIELD_POSITIONS } from './FieldView';
import type { FieldViewRosterData } from './FieldView';
import { DepthChartPanel } from './DepthChartPanel';
import { LineupPanel } from './LineupPanel';
import { ProgressRing } from './ProgressRing';
import { TeamSettingsForm } from './TeamSettingsForm';
import { searchPositionsFor } from '../shared/DefenseUtils';
import { SlideOver } from '../shared/SlideOver';
import { SearchFrame } from '../shared/SearchFrame';
import { tabButtonClass, radixTabTriggerClass } from '../shared/tabStyles';
import ShowdownCardSearch, { type FilterSelections } from '../cards/ShowdownCardSearch';
import {
    FaSpinner, FaArrowLeft, FaPlus, FaXmark, FaCircleCheck, FaWandMagicSparkles,
    FaShuffle, FaPenToSquare, FaStar, FaRegStar, FaRegComment, FaGear, FaUsers,
    FaList, FaRing, FaClipboardList, FaListOl, FaCodeFork, FaPlay, FaChartLine,
    FaRobot, FaBaseball, FaBaseballBatBall, FaHatWizard, FaMagnifyingGlass, FaArrowRight, FaTrash,
    FaHandPointer, FaFileImport, FaHeart, FaRegHeart, FaEye, FaGaugeHigh, FaCompass
} from 'react-icons/fa6';
import type { IconType } from 'react-icons';
import { useNavigate } from 'react-router-dom';
import { fetchTeamSimSeasons, cancelSimJob, fetchActiveSimJob, type SimSeasonListItem, type ActiveSimJob, type ChallengeInstance } from '../../api/sim';
import { PlayModal } from './sim/PlayModal';
import { FaceoffModal } from './faceoff/FaceoffModal';
import { FaceoffRow } from './faceoff/FaceoffRow';
import { FACEOFFS_ENABLED, fetchTeamFaceoffs, type FaceoffSummary } from '../../api/faceoff';
import { SimSeasonRow } from './sim/SimSeasonRow';
import { CardItemFromCardDatabaseRecord } from '../cards/CardItem';
import PointsEstimateComparison from '../cards/card_elements/PointsEstimateComparison';
import { CardItemCompactFromCardDatabaseRecord } from '../cards/CardItemCompact';
import { SetBadge } from '../shared/SetBadge';
import { TEAM_CARD_SOURCES, activeSources, allowedSetsForSource } from '../../domain/teamSets';
import { effectiveBenchBullpenMinimums, benchBullpenSlotCounts } from '../../domain/roster';
import { ToastMessage } from '../shared/ToastMessage';
import { Modal } from '../shared/Modal';
import { TWO_WAY_CARD_ID, rosterSlotCost, singleRoleCardIds, twoWayBlockedCardIds, twoWayCardCost, twoWayDiscountLabel, twoWayDiscountPoints, twoWayPlacements, twoWayRecordSidePoints, oneWaySide, SKIP_SIDE, type CompleteTwoWayPlacement, type TwoWayPlacement } from '../../domain/twoWay';
import { TwoWayPlacementPicker } from './TwoWayPlacementPicker';
import { Plate } from '../shared/Plate';
import { buttonClass } from '../shared/buttonStyles';

import { Heading } from '../shared/Heading';
import { Eyebrow } from '../shared/Eyebrow';
import FormEnabler from '../customs/FormEnabler';
import { CAPS_LABEL_CLASS } from '../shared/fieldStyles';
/** Cheapest PTS a real showdown card can be — matches the floor of the lowest price band the
 *  server-side autofill pool queries against (`_CANDIDATE_PRICE_BANDS` in autofill.py). Used to
 *  reserve budget for a draft pick's still-empty roster slots. */
const MIN_CARD_POINTS = 10;

/** Visual treatment for how a roster slot was filled — hand-picked, autofilled, or carried
 *  over from a forked/imported team. Kept together so the draft history badge stays consistent. */
const PICK_SOURCE_META: Record<PickSource, { label: string; icon: IconType; className: string }> = {
    MANUAL:   { label: 'Manual',   icon: FaHandPointer,       className: 'bg-(--showdown-blue)/15 text-(--showdown-blue)' },
    AUTOFILL: { label: 'Autofill', icon: FaWandMagicSparkles, className: 'bg-(--plate) text-(--text-secondary)' },
    IMPORTED: { label: 'Imported', icon: FaFileImport,        className: 'bg-(--green)/15 text-(--green)' },
    GUIDED:   { label: 'Guided',   icon: FaCompass,           className: 'bg-(--gold)/15 text-(--gold)' },
};

/** Draft panel tab value for Guided Draft — sits alongside the card-source tabs (BOT/WOTC/...). */
const GUIDED_TAB = 'GUIDED';

function PickSourceBadge({ source }: { source: PickSource }) {
    const meta = PICK_SOURCE_META[source] ?? PICK_SOURCE_META.MANUAL;
    const Icon = meta.icon;
    return (
        <div className={`flex items-center gap-1 rounded-plate px-1.5 py-0.5 font-semibold ${meta.className}`}>
            <Icon className="text-[9px] shrink-0" />
            {meta.label}
        </div>
    );
}

/** Compact checklist toggle shown alongside the draft search tabs — caps results to cards that both
 *  fit the remaining budget and still fill an open roster need. Small enough to sit in a tab
 *  strip on mobile or desktop. */
function FitsMyRosterToggle({ enabled, onToggle }: { enabled: boolean; onToggle: () => void }) {
    return (
        <FormEnabler
            size="sm"
            label={<span className="flex items-center gap-1.5 whitespace-nowrap"><FaGaugeHigh className="text-[10px]" />Fits my roster</span>}
            isEnabled={enabled}
            onChange={onToggle}
            title="Only show cards you can afford, and that still fill an open roster need"
            className="shrink-0"
        />
    );
}

/** "Filling <slot>" status shown in the draft tab strips while a roster slot is waiting on a
 *  pick, with an optional dismiss. */
function PendingFillPill({ label, onDismiss }: { label: string; onDismiss?: () => void }) {
    return (
        <span className="flex items-center gap-1.5 shrink-0 rounded-control border border-(--gold) bg-(--gold)/10 px-2 py-1 text-[11px] font-bold whitespace-nowrap text-(--gold)">
            <span className="w-1.5 h-1.5 rounded-full bg-(--gold) animate-pulse motion-reduce:animate-none" />
            {label}
            {onDismiss && (
                <button
                    type="button"
                    onClick={onDismiss}
                    className="hover:opacity-70 cursor-pointer"
                    aria-label="Cancel filling"
                >
                    <FaXmark className="text-[10px]" />
                </button>
            )}
        </span>
    );
}

/** Tone presets for the header toolbar. Every action shares one shape and one weight so the
 *  strip reads as a single control group — tone only ever shifts the fill/ink pair, never the
 *  geometry. Each tone rests on a soft tint of its color rather than sitting flat, so the row
 *  doesn't read as one undifferentiated block of ghost buttons. */
const HEADER_ACTION_TONES = {
    neutral: 'bg-(--background-tertiary) text-(--text-secondary) hover:bg-(--background-quaternary) hover:text-(--text-primary)',
    starred: 'bg-(--gold)/15 text-(--gold) hover:bg-(--gold)/25',
    curate:  'bg-(--showdown-blue)/15 text-(--showdown-blue) hover:bg-(--showdown-blue)/25',
    danger:  'bg-(--red)/15 text-(--red) hover:bg-(--red)/25',
    liked:   'bg-(--showdown-red)/15 text-(--showdown-red) hover:bg-(--showdown-red)/25',
} as const;

type HeaderActionProps = {
    icon: IconType;
    label: string;
    onClick: () => void;
    tone?: keyof typeof HEADER_ACTION_TONES;
    /** Swaps the icon for a spinner and blocks re-entry while an async action is in flight. */
    busy?: boolean;
    title?: string;
    /** Trailing count badge, e.g. a like or fork count. Omitted (not zero) hides the badge. */
    count?: number;
};

/** One secondary action in the team header. Sized for a comfortable thumb target on mobile —
 *  the label always shows, it never shrinks down to an icon-only tap target. */
function HeaderAction({ icon: Icon, label, onClick, tone = 'neutral', busy = false, title, count }: HeaderActionProps) {
    return (
        <button
            type="button"
            onClick={onClick}
            disabled={busy}
            title={title ?? label}
            aria-label={label}
            className={`flex flex-1 md:flex-none items-center justify-center md:min-w-24 gap-2 h-10 split:short:h-8 px-4 rounded-control text-[13px] font-semibold whitespace-nowrap transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed ${HEADER_ACTION_TONES[tone]}`}
        >
            {busy ? <FaSpinner className="h-4 w-4 shrink-0 animate-spin" /> : <Icon className="h-4 w-4 shrink-0" />}
            {label}
            {count != null && count > 0 && (
                <span className="text-[11px] font-bold opacity-75">{count}</span>
            )}
        </button>
    );
}

type PendingSlot =
    | { kind: 'field'; position: string; current: LineupSlot | null }
    | { kind: 'rotation'; role: string; current: PitcherAssignment | null }
    | { kind: 'bench'; current: { card_id: string } | null }
    | { kind: 'bullpen'; current: { card_id: string } | null }
    | { kind: 'roster' };

type TeamDetailProps = {
    team: Team;
    onSave: (updates: TeamUpdatePayload) => Promise<void>;
    onBack?: () => void;
    onReload?: () => void;
    token?: string;
    readOnly?: boolean;
    /** When true, don't cap the root to the viewport height — let the page scroll instead of an inner region. Used when embedding a read-only team view inside another screen. */
    embedded?: boolean;
    isStarred?: boolean;
    onToggleStar?: () => void;
    /** When provided, shows a "Make a copy" button that forks this team into the user's own. */
    onFork?: () => void | Promise<void>;
    /** Toggle the current user's like on this team. Only offered when signed in and the team
     *  is reachable from Browse (is_public || source === 'official'). */
    onToggleLike?: () => void | Promise<void>;
    /** Set when this team page was reached from a Team Challenge card - offers "Play Challenge"
     *  in place of the plain "Play" action. Not stored on the team itself: a refresh drops back
     *  to the normal action, and the team can still be freely reused for other challenges/sims. */
    challenge?: ChallengeInstance;
    /** True when the user just created this team (no pre-creation modal anymore) — starts them
     *  on the "Team Settings" setup step instead of straight into the draft. */
    isNewTeam?: boolean;
    /** True when this team page was just reached via the "Copy" fork action — shows a one-time
     *  "Added to My Teams" toast on mount. Routed through router state (like `isNewTeam`) because
     *  the fork navigates to a new team URL, which unmounts/remounts this component. */
    justCopied?: boolean;
    /** Archive (hide) or unarchive this team. When provided, the settings form shows the toggle;
     *  archiving navigates back to the list, unarchiving stays put. */
    onArchive?: (archived: boolean) => void | Promise<void>;
};


function getSearchFiltersForSlot(slot: PendingSlot | null): Partial<FilterSelections> {
    if (!slot) return {};
    if (slot.kind === 'field') {
        if (slot.position === 'SP') return { positions: ['STARTER'] };
        return { positions: searchPositionsFor(slot.position), player_type: ['HITTER'] };
    }
    if (slot.kind === 'rotation') {
        if (slot.role.startsWith('SP')) return { positions: ['STARTER'] };
        return { positions: ['RELIEVER', 'CLOSER'] };
    }
    if (slot.kind === 'bullpen') {
        return { positions: ['RELIEVER', 'CLOSER'] };
    }
    if (slot.kind === 'bench') {
        return { player_type: ['HITTER'] };
    }
    return {};
}

function getSettingsChanges(original: Team, pending: TeamUpdatePayload): string[] {
    const lines: string[] = [];
    if ('name' in pending && pending.name !== original.name)
        lines.push(`Name: ${original.name || 'Untitled Team'} → ${pending.name || 'Untitled Team'}`);
    if ('abbreviation' in pending && pending.abbreviation !== original.abbreviation)
        lines.push(`Abbreviation: ${original.abbreviation || 'none'} → ${pending.abbreviation || 'none'}`);
    if ('is_public' in pending && pending.is_public !== original.is_public)
        lines.push(`Visibility: ${original.is_public ? 'Public' : 'Private'} → ${pending.is_public ? 'Public' : 'Private'}`);
    if ('primary_color' in pending && pending.primary_color !== original.primary_color)
        lines.push(`Primary color: ${original.primary_color} → ${pending.primary_color}`);
    if ('secondary_color' in pending && pending.secondary_color !== original.secondary_color)
        lines.push(`Secondary color: ${original.secondary_color} → ${pending.secondary_color}`);
    if ('pts_limit' in pending && pending.pts_limit !== original.pts_limit)
        lines.push(`PTS limit: ${original.pts_limit ?? 'none'} → ${pending.pts_limit ?? 'none'}`);
    if ('roster_size' in pending && pending.roster_size !== original.roster_size)
        lines.push(`Roster size: ${original.roster_size} → ${pending.roster_size}`);
    if ('num_starters' in pending && pending.num_starters !== original.num_starters)
        lines.push(`Starting pitchers: ${original.num_starters} → ${pending.num_starters}`);
    if ('min_bullpen' in pending && pending.min_bullpen !== original.min_bullpen)
        lines.push(`Min bullpen: ${original.min_bullpen} → ${pending.min_bullpen}`);
    if ('min_bench' in pending && pending.min_bench !== original.min_bench)
        lines.push(`Min bench: ${original.min_bench} → ${pending.min_bench}`);
    if ('bench_pts_multiplier' in pending && pending.bench_pts_multiplier !== original.bench_pts_multiplier)
        lines.push(`Bench PTS multiplier: ${original.bench_pts_multiplier}× → ${pending.bench_pts_multiplier}×`);
    if ('two_way_discount_mode' in pending || 'two_way_discount_value' in pending) {
        const before = twoWayDiscountLabel(original);
        const after = twoWayDiscountLabel({ ...original, ...pending });
        if (before !== after) lines.push(`Two-way discount: ${before} → ${after}`);
    }
    if ('allowed_sets' in pending || 'allowed_sets_by_source' in pending) {
        // Sets are per source, so report each source's list separately.
        const merged = { ...original, ...pending };
        for (const { value, label } of TEAM_CARD_SOURCES) {
            const orig = allowedSetsForSource(original, value).slice().sort().join(', ') || 'all';
            const next = allowedSetsForSource(merged, value).slice().sort().join(', ') || 'all';
            if (orig !== next) lines.push(`${label} sets: ${orig} → ${next}`);
        }
    }
    if ('allowed_card_sources' in pending) {
        const orig = (original.allowed_card_sources ?? []).sort().join(', ') || 'all';
        const next = (pending.allowed_card_sources ?? []).sort().join(', ') || 'all';
        if (orig !== next) lines.push(`Card sources: ${orig} → ${next}`);
    }
    if ('player_filters' in pending)
        lines.push('Player filters updated');
    return lines;
}

/** A card's showdown positions as roster/lineup slot keys */
function expandCardPositions(positions: string[]): string[] {
    return positions.flatMap(pos => {
        if (pos === 'CA') return ['C'];  // showdown notation → roster/lineup slot key
        if (pos === 'LF/RF') return ['LF', 'RF'];
        if (pos === 'IF') return ['1B', '2B', '3B', 'SS'];
        if (pos === 'OF') return ['LF', 'CF', 'RF'];
        return [pos];
    });
}

const activeRotationRoles = (numStarters: number): string[] => ROTATION_ROLES.slice(0, Math.min(numStarters, MAX_STARTERS));

function getEligiblePositions(card: CardDatabaseRecord, numStarters: number): string[] {
    if (card.is_pitcher) {
        if ('STARTER' in card.positions_and_defense) return activeRotationRoles(numStarters);
        // The bullpen is free-form — every reliever is a generic 'RP', no closer slot.
        return ['RP'];
    }
    return [...new Set([...expandCardPositions(Object.keys(card.positions_and_defense)), 'DH', 'BE'])];
}

/** A two-way card fills two roster slots, and neither side stays without the other: whenever a side
 *  leaves the roster (dropped, or replaced by another pick) its partner goes too, out of the lineups
 *  and rotation as well. The save enforces the same rule (`Team.two_way_roster_errors`). */
function withTwoWayPairsIntact(team: Team): Team {
    const rosterIds = new Set(team.roster.map(s => s.card_id));
    const orphans = new Set(team.roster
        .filter(s => { const partner = TWO_WAY_CARD_ID.partnerId(s.card_id); return partner != null && !rosterIds.has(partner); })
        .map(s => s.card_id));
    if (orphans.size === 0) return team;
    return {
        ...team,
        roster: team.roster.filter(s => !orphans.has(s.card_id)),
        lineups: team.lineups.map(ln => ({ ...ln, slots: ln.slots.filter(s => !orphans.has(s.card_id)) })),
        rotation: team.rotation.filter(r => !orphans.has(r.card_id)),
    };
}

// Viewport width where the field view sits beside the tabs / draft panel instead of tabbing with
// them. Mirrors `--breakpoint-split` in index.css, which drives the matching `split:` classes.
const SPLIT_SCREEN_QUERY = '(min-width: 48rem)';

export function TeamDetail({ team, onSave, onBack, onReload, token, readOnly = false, embedded = false, isStarred = false, onToggleStar, onFork, onToggleLike, challenge, isNewTeam = false, justCopied = false, onArchive }: TeamDetailProps) {
    const [draft, setDraft] = useState<Team>(team);
    const [forking, setForking] = useState(false);
    const [liking, setLiking] = useState(false);
    const [archiving, setArchiving] = useState(false);
    const { isAdmin, user } = useAuth();
    const [showPublishModal, setShowPublishModal] = useState(false);
    const [unpublishing, setUnpublishing] = useState(false);
    const [showComments, setShowComments] = useState(false);
    // Kept here, since saves replace `team` with a copy that has no count. Reset for a different team
    const [commentCount, setCommentCount] = useState(team.comment_count ?? 0);
    const [commentCountTeamId, setCommentCountTeamId] = useState(team.team_id);
    if (commentCountTeamId !== team.team_id) {
        setCommentCountTeamId(team.team_id);
        setCommentCount(team.comment_count ?? 0);
        setShowComments(false);
    }
    // Setup flow: a freshly created (or still-empty) team opens on the "Team Settings" step;
    // otherwise straight into "Drafting". Steps are freely navigable via the banner chips.
    // Challenge-created teams skip Settings entirely — the challenge already supplied every
    // team setting (budget, roster size, player filters), so there's nothing to configure.
    const [setupStep, setSetupStep] = useState<'settings' | 'draft'>(
        () => challenge ? 'draft' : (isNewTeam || team.roster.length === 0) ? 'settings' : 'draft',
    );

    const [pendingSlot, setPendingSlot] = useState<PendingSlot | null>(null);
    const [confirmCard, setConfirmCard] = useState<CardDatabaseRecord | null>(null);
    // A two-way pick's two slots, chosen in the confirm modal
    const [twoWayPlacement, setTwoWayPlacement] = useState<TwoWayPlacement>({ hitting: null, pitching: null });
    // A one-way pick of a two-way card loading the player's regular card, or why it couldn't
    const [oneWayPick, setOneWayPick] = useState<{ loading: boolean; error: string | null }>({ loading: false, error: null });
    // Roster slot the user is about to drop from the draft history — drives the confirm modal.
    const [dropCandidate, setDropCandidate] = useState<TeamRosterSlot | null>(null);
    // Bumped after each successful draft pick to clear the mobile search's leftover text/filters.
    const [draftSearchResetKey, setDraftSearchResetKey] = useState(0);
    const [dirty, setDirty] = useState(false);
    const [saveStatus, setSaveStatus] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');
    const [stale, setStale] = useState(false);
    const [draftSource, setDraftSource] = useState<CardSourceType>(CardSource.BOT);
    // Search the card pool (one of the source tabs) or draft round-by-round via the Guided tab.
    const [draftMode, setDraftMode] = useState<DraftMode>('search');
    // Set once the drafter answers (or dismisses) the "how do you want to draft?" chooser, so it
    // only greets an empty roster once per visit.
    const [draftModeChosen, setDraftModeChosen] = useState(false);
    // One-off budget a Guided Draft paces against when the team has no pts_limit.
    const [guidedTarget, setGuidedTarget] = useState<number | undefined>(undefined);
    // Whether Fill rounds walk the roster in order or target a random open slot each round.
    const [guidedOrder, setGuidedOrder] = useState<GuidedFillOrder>('random');
    const [draftToast, setDraftToast] = useState<{ name: string; position: string } | null>(
        () => justCopied ? { name: 'Team Copied', position: 'Added to My Teams' } : null
    );
    const [draftToastExiting, setDraftToastExiting] = useState(false);
    const [showAutofill, setShowAutofill] = useState(false);
    const [lastAutofillStrategy, setLastAutofillStrategy] = useState<AutofillStrategy | null>(null);
    const [reshuffling, setReshuffling] = useState(false);
    // Field positions / rotation roles the user just drafted into. The roster has the pick
    // immediately, but the lineup/rotation are only re-derived server-side on the next save,
    // so until that round-trips these slots still show their old occupant — a spinner overlay
    // (via FieldView / DepthChartPanel) keeps the pick from looking like it did nothing.
    const [pendingPickPositions, setPendingPickPositions] = useState<ReadonlySet<string>>(() => new Set());
    // Staged autofill result, shown as a preview (with a reshuffle option) before it's
    // committed to the draft and picked up by the auto-save effect.
    const [autofillPreview, setAutofillPreview] = useState<{ strategy: AutofillStrategy; result: AutofillResult } | null>(null);

    const rosterSlots = useMemo(() => {
        const base = draft.roster.map(s => ({ card_id: s.card_id, card_source: s.card_source }));
        if (!autofillPreview) return base;
        const seen = new Set(base.map(s => s.card_id));
        const previewOnly = autofillPreview.result.roster
            .filter(s => !seen.has(s.card_id))
            .map(s => ({ card_id: s.card_id, card_source: s.card_source }));
        return [...base, ...previewOnly];
    }, [draft.roster, autofillPreview]);
    const { cardMap, loading: isLoadingCards, addCard } = useCardMap(rosterSlots, token);
    const [editMode, setEditMode] = useState(false);
    const [pendingSettings, setPendingSettings] = useState<TeamUpdatePayload | null>(null);
    const [showSettingsModal, setShowSettingsModal] = useState(false);
    const [showPlayModal, setShowPlayModal] = useState(false);
    const [showFaceoffModal, setShowFaceoffModal] = useState(false);
    const [teamFaceoffs, setTeamFaceoffs] = useState<FaceoffSummary[]>([]);
    const [logoUploading, setLogoUploading] = useState(false);
    const [logoError, setLogoError] = useState<string | null>(null);
    // null = not loaded yet. The Sims tab only appears once this comes back non-empty, so a
    // team that's never been played shows no dead tab.
    const [teamSeasons, setTeamSeasons] = useState<SimSeasonListItem[] | null>(null);
    // The signed-in user's own in-flight job, if any - shown (and cancellable) in the Sims tab
    // only when it belongs to *this* team, so a job started elsewhere doesn't show up here.
    const [activeJob, setActiveJob] = useState<ActiveSimJob | null>(null);
    const [cancellingJob, setCancellingJob] = useState(false);
    const navigate = useNavigate();
    const [hoveredCardId, setHoveredCardId] = useState<string | null>(null);
    const saveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
    // Set by a change that should save right away instead of after the usual debounce — a
    // Guided Draft pick, whose next round is planned server-side from the saved roster.
    const saveImmediatelyRef = useRef(false);
    const toastTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
    const isSplit = useMediaQuery(SPLIT_SCREEN_QUERY);
    // Wide but short (foldable inner screen, phone in landscape): the header compacts to match `split:short:`.
    const isShortSplit = useMediaQuery(`${SPLIT_SCREEN_QUERY} and ${SHORT_SCREEN_QUERY}`);

    // Crossing down into the mobile SlideOver layout: clear any pending slot left over
    // from the desktop panel so the slideover doesn't spring open immediately.
    useEffect(() => {
        if (!isSplit) setPendingSlot(null);
    }, [isSplit]);

    // Reset draft source if the current one becomes disallowed
    useEffect(() => {
        const allowed = draft.allowed_card_sources ?? [];
        if (allowed.length > 0 && !allowed.includes(draftSource)) {
            setDraftSource(allowed[0] as CardSourceType);
        }
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [draft.allowed_card_sources]);

    useEffect(() => { setDraft(team); setDirty(false); setSaveStatus('idle'); setPendingPickPositions(new Set()); }, [team]);

    // Editing-session UI state (edit mode, the settings modal) is only torn down when the
    // underlying team actually changes — never on the same-team prop churn from an auto-save
    // round-trip, which would otherwise kick the user out of edit mode after every change.
    useEffect(() => {
        setEditMode(false);
        setPendingSettings(null);
        setShowSettingsModal(false);
    }, [team.team_id]);

    // Safety net: never leave a "saving" spinner stuck on a slot if a save fails or the team
    // prop somehow doesn't refresh. The normal clear is the [team] effect above, on the
    // server's re-derived roster coming back.
    useEffect(() => {
        if (pendingPickPositions.size === 0) return;
        const t = setTimeout(() => setPendingPickPositions(new Set()), 10000);
        return () => clearTimeout(t);
    }, [pendingPickPositions]);

    // Re-pick the setup step only when the underlying team actually changes (e.g. forking into a
    // different team), never on the same-team prop churn from an auto-save round-trip — that
    // would kick the user back to Settings mid-edit.
    useEffect(() => {
        setSetupStep(challenge ? 'draft' : (isNewTeam || team.roster.length === 0) ? 'settings' : 'draft');
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [team.team_id]);

    useEffect(() => {
        if (!draftToast) return;
        if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
        toastTimerRef.current = setTimeout(() => {
            setDraftToastExiting(true);
            toastTimerRef.current = setTimeout(() => {
                setDraftToast(null);
                setDraftToastExiting(false);
            }, 300);
        }, 2500);
        return () => { if (toastTimerRef.current) clearTimeout(toastTimerRef.current); };
    }, [draftToast]);

    // Stale check: on mount, compare local updated_at against server
    useEffect(() => {
        if (!team.team_id || !team.updated_at) return;
        fetchTeam(team.team_id, token).then(serverTeam => {
            if (serverTeam.updated_at && team.updated_at && serverTeam.updated_at > team.updated_at) {
                setStale(true);
            }
            console.log('Team Loaded:', serverTeam);
        }).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    // Record a view of this team, once per genuine open (this effect, like the stale check
    // above, runs once per mount — TeamBuilder unmounts/remounts TeamDetail on every distinct
    // team navigation via its intermediate loading state, so `[]` deps won't miss a team
    // switch or double-count an in-place `team` prop update from autosave).
    useEffect(() => {
        if (!readOnly) return; // owner's own view never counts
        if (team.source !== 'user' && team.source !== 'official') return; // no DB row to record against
        if (!team.team_id) return;
        recordTeamView(team.team_id, token).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    // Recent simulations played with this team, across every user — a public team can be
    // simulated by anyone, not just its owner, so this isn't limited to the viewer's own runs.
    // Synthetic (MLB/ASG) teams have no real team_id and simply never fetch, which is fine:
    // `teamSeasons` staying null already means the Sims tab doesn't render.
    useEffect(() => {
        if (!team.team_id) return;
        if (team.source !== 'user') return;
        let stale = false;
        fetchTeamSimSeasons(team.team_id, token)
            .then(seasons => { if (!stale) setTeamSeasons(seasons); })
            .catch(() => { if (!stale) setTeamSeasons([]); });
        return () => { stale = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [team.team_id, token]);

    // Faceoffs this team has played against other users' teams. Only saved teams can play one.
    useEffect(() => {
        if (!FACEOFFS_ENABLED || !team.team_id || (team.source !== 'user' && team.source !== 'official')) return;
        let stale = false;
        fetchTeamFaceoffs(team.team_id, token)
            .then(faceoffs => { if (!stale) setTeamFaceoffs(faceoffs); })
            .catch(() => { if (!stale) setTeamFaceoffs([]); });
        return () => { stale = true; };
    }, [team.team_id, team.source, token]);

    // The user's own in-flight job (at most one can exist) - lets the Sims tab surface it, so a
    // stuck run can be found and cancelled without having to trigger the blocked-start 429 first.
    useEffect(() => {
        if (!team.team_id || !token) return;
        let stale = false;
        fetchActiveSimJob(token)
            .then(job => { if (!stale) setActiveJob(job); })
            .catch(() => { if (!stale) setActiveJob(null); });
        return () => { stale = true; };
    }, [team.team_id, token]);

    // Auto-save: debounce 1.5s after any dirty change (or save right away when flagged)
    useEffect(() => {
        if (!dirty || readOnly) return;
        if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
        const delay = saveImmediatelyRef.current ? 0 : 1500;
        saveImmediatelyRef.current = false;
        saveTimerRef.current = setTimeout(async () => {
            setSaveStatus('saving');
            try {
                // eslint-disable-next-line @typescript-eslint/no-unused-vars
                const { team_id, user_id, created_at, updated_at, total_points, ...payload } = draft;
                await onSave(payload);
                setDirty(false);
                setSaveStatus('saved');
                setTimeout(() => setSaveStatus(s => s === 'saved' ? 'idle' : s), 2000);
            } catch {
                setSaveStatus('error');
                setPendingPickPositions(new Set());
            }
        }, delay);
        return () => { if (saveTimerRef.current) clearTimeout(saveTimerRef.current); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [draft, dirty]);

    /** Saves a change still waiting on the auto-save debounce, for anything that's about to read
     *  the team from the server. Rejects if the save fails. */
    async function flushPendingSave() {
        if (!dirty || readOnly) return;
        if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
        // eslint-disable-next-line @typescript-eslint/no-unused-vars
        const { team_id, user_id, created_at, updated_at, total_points, ...payload } = draft;
        await onSave(payload);
        setDirty(false);
    }

    // Flush before navigating away, so a change made in the last 1.5s isn't lost — and, for a
    // just-created team, so the abandon-cleanup on the parent sees the real roster rather than
    // deleting a team that does have picks.
    async function saveThenLeave(leave: () => void) {
        try {
            await flushPendingSave();
        } catch { /* leaving anyway */ }
        leave();
    }
    const handleBack = () => saveThenLeave(() => onBack?.());


    // Set restrictions are per card source, so the draft panel's filters follow the active tab.
    const { allowed_sets, allowed_sets_by_source, player_filters } = draft;
    // Team-settings player restrictions + allowed sets — locked, the drafter can't clear these.
    // Player restrictions (team/bats/etc.) only make sense against Showdown Bot's generated
    // pool — WOTC's card pool is fixed and historical, so those filters don't apply to it.
    const teamRestrictionFilters = useMemo(() => {
        const sets = allowedSetsForSource({ allowed_sets, allowed_sets_by_source }, draftSource);
        return {
            ...(draftSource === CardSource.BOT ? (player_filters ?? {}) : {}),
            ...(sets.length ? { showdown_set: sets } : {}),
        };
    }, [draftSource, allowed_sets, allowed_sets_by_source, player_filters]);
    // Position/type constraints for the slot being filled — seeded but still clearable.
    const slotFilters = useMemo(() => getSearchFiltersForSlot(pendingSlot), [pendingSlot]);
    // "Fits my roster" draft toggle — only meaningful once a points budget is in play, so it
    // defaults off and there's nothing to reset it against a specific team (TeamDetail remounts
    // on team switch, so this state can't leak across teams anyway).
    const [fitsRosterEnabled, setFitsRosterEnabled] = useState(false);

    function update(updates: TeamUpdatePayload, { immediate = false }: { immediate?: boolean } = {}) {
        if (immediate) saveImmediatelyRef.current = true;
        setDraft(prev => withTwoWayPairsIntact({ ...prev, ...updates } as Team));
        setDirty(true);
    }

    /** Runs autofill and stages the result as a preview rather than committing it straight to
     *  the draft — the user reviews it (and can reshuffle for a different result) before it's
     *  applied and picked up by the auto-save effect. */
    async function generateAutofillPreview(strategy: AutofillStrategy) {
        if (!token || !draft.team_id || reshuffling) return;
        setReshuffling(true);
        try {
            // Sets are left to the server: it queries one source at a time and applies that
            // source's own allowed sets, which a single flat filter here couldn't express.
            const result = await autofillTeam(draft.team_id, strategy, token, {});
            setAutofillPreview({ strategy, result });
        } finally {
            setReshuffling(false);
        }
    }

    function acceptAutofillPreview() {
        if (!autofillPreview) return;
        const { strategy, result } = autofillPreview;
        update({
            roster: result.roster, lineups: result.lineups, rotation: result.rotation,
            // A rebuilt roster has no order the owner chose.
            ...(strategy.replace_existing ? { bullpen_order_custom: false } : {}),
        });
        setLastAutofillStrategy(strategy);
        if (strategy.replace_existing) {
            const n = result.roster.length;
            setDraftToast({ name: 'Roster Replaced', position: `${n} player${n !== 1 ? 's' : ''} drafted` });
        } else {
            const added = result.roster.length - draft.roster.length;
            setDraftToast({ name: 'Roster Autofilled', position: `${added} player${added !== 1 ? 's' : ''} added` });
        }
        setAutofillPreview(null);
    }

    function handleReshuffle() {
        if (lastAutofillStrategy) generateAutofillPreview(lastAutofillStrategy);
    }

    async function handleLogoUpload(file: File) {
        if (!token || !draft.team_id || logoUploading) return;
        const validationError = validateTeamLogoFile(file);
        if (validationError) {
            setLogoError(validationError);
            return;
        }
        setLogoError(null);
        setLogoUploading(true);
        try {
            const updated = await uploadTeamLogo(draft.team_id, file, token);
            setDraft(prev => ({ ...prev, logo_url: updated.logo_url }));
        } catch (err) {
            console.error('Failed to upload team logo', err);
            setLogoError(err instanceof Error ? err.message : 'Failed to upload logo');
        } finally {
            setLogoUploading(false);
        }
    }

    async function handleLogoRemove() {
        if (!token || !draft.team_id || logoUploading) return;
        setLogoError(null);
        setLogoUploading(true);
        try {
            const updated = await deleteTeamLogo(draft.team_id, token);
            setDraft(prev => ({ ...prev, logo_url: updated.logo_url }));
        } catch (err) {
            console.error('Failed to remove team logo', err);
        } finally {
            setLogoUploading(false);
        }
    }

    const handleCardPicked = useCallback((card: CardDatabaseRecord) => {
        // A two-way card always picks both its slots, starting from the one being filled
        if (card.is_two_way_card) {
            setTwoWayPlacement({
                hitting: pendingSlot?.kind === 'field' ? pendingSlot.position : pendingSlot?.kind === 'bench' ? 'BE' : null,
                // A bench slot takes him as a hitter only
                pitching: pendingSlot?.kind === 'rotation' ? pendingSlot.role : pendingSlot?.kind === 'bullpen' ? 'RP' : pendingSlot?.kind === 'bench' ? SKIP_SIDE : null,
            });
            setOneWayPick({ loading: false, error: null });
            setConfirmCard(card);
            return;
        }
        if (pendingSlot?.kind === 'bench') {
            addGenericSlot('BE', card, pendingSlot.current);
            return;
        }
        if (pendingSlot?.kind === 'bullpen') {
            addGenericSlot('RP', card, pendingSlot.current);
            return;
        }
        setConfirmCard(card);
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [pendingSlot]);

    function nextDraftOrder(): number {
        return Math.max(0, ...draft.roster.map(s => s.draft_order ?? 0)) + 1;
    }

    /** The (card_id, card_source) a drafted slot must key on. Both come from the picked record
     *  itself, never from `draftSource`: the pick handlers are memoized on `pendingSlot` and can
     *  fire with a `draftSource` that has since drifted to a different tab, which historically
     *  saved WOTC cards under `card_source: 'BOT'` (and vice versa) — leaving them unresolvable
     *  by `useCardMap` and silently dropped from sims. `card_id` prefers the showdown card's own
     *  id but falls back to `id` for sources whose search rows don't carry a separate `card_id`. */
    function slotRefForCard(card: CardDatabaseRecord): { card_id: string; card_source: CardSourceType } {
        return { card_id: card.card_id || card.id, card_source: card.source ?? draftSource };
    }

    /** Bench and bullpen are drafted free-form: the pick is appended with a generic
     *  roster_position ('BE' / 'RP'), and — when replacing an existing row — the new card takes
     *  the old one's place in the roster, keeping a custom bullpen order and a closer's role, and
     *  the old card is pruned from any lineup/rotation slot. The server re-derives the rotation
     *  (points-ordered) on save; we mirror the bullpen change locally so it shows immediately. */
    function addGenericSlot(position: 'BE' | 'RP', card: CardDatabaseRecord, replacing: { card_id: string } | null, pickSource: PickSource = 'MANUAL') {
        addCard(card);
        const replacedSlot = replacing ? draft.roster.find(s => s.card_id === replacing.card_id) : undefined;
        const rosterSlot: TeamRosterSlot = {
            ...slotRefForCard(card),
            roster_position: replacedSlot?.roster_position === 'CL' ? 'CL' : position,
            draft_order: nextDraftOrder(),
            pick_source: pickSource,
        };
        const roster = replacedSlot
            ? draft.roster.map(s => (s === replacedSlot ? rosterSlot : s))
            : [...draft.roster, rosterSlot];
        const lineups = replacing
            ? draft.lineups.map(ln => ({ ...ln, slots: ln.slots.filter(s => s.card_id !== replacing.card_id) }))
            : draft.lineups;
        let rotation = replacing ? draft.rotation.filter(r => r.card_id !== replacing.card_id) : draft.rotation;
        if (position === 'RP') {
            rotation = [...rotation, { ...slotRefForCard(card), role: 'RP' }];
        }
        update({ roster, lineups, rotation }, { immediate: pickSource === 'GUIDED' });
        setDraftToast({ name: card.name, position: position === 'BE' ? 'Bench' : 'Bullpen' });
        finishPick(pickSource);
    }

    /** Shared post-pick cleanup. A guided pick leaves `pendingSlot` alone so the mobile draft
     *  SlideOver stays open on the next round instead of closing after every pick. */
    function finishPick(pickSource: PickSource) {
        setConfirmCard(null);
        if (pickSource !== 'GUIDED') setPendingSlot(null);
        setDraftSearchResetKey(k => k + 1);
    }

    /** Drafts a two-way card into its two slots: the hitting side at a lineup position, the pitching
     *  side in a rotation spot or the bullpen. Lineup positions and rotation spots each own one slot,
     *  so whoever holds them is replaced (a replaced two-way card leaves whole, see
     *  `withTwoWayPairsIntact`); the bullpen appends. Mirrors `handleConfirmPosition`. */
    function handleConfirmTwoWay(hittingPosition: string, pitchingPosition: string, card: CardDatabaseRecord = confirmCard!) {
        if (!card) return;
        addCard(card);
        const { card_id, card_source } = slotRefForCard(card);
        const hittingId = TWO_WAY_CARD_ID.sideId(card_id, 'hitting');
        const pitchingId = TWO_WAY_CARD_ID.sideId(card_id, 'pitching');
        const draftOrder = nextDraftOrder();
        const isBullpen = pitchingPosition === 'RP';
        const replacedPositions = new Set([hittingPosition, ...(isBullpen ? [] : [pitchingPosition])]);
        const replacedHitter = draft.roster.find(s => s.roster_position === hittingPosition);

        const roster: TeamRosterSlot[] = [
            ...draft.roster.filter(s => !replacedPositions.has(s.roster_position)),
            { card_id: hittingId, card_source, roster_position: hittingPosition, draft_order: draftOrder, pick_source: 'MANUAL' },
            { card_id: pitchingId, card_source, roster_position: pitchingPosition, draft_order: draftOrder + 1, pick_source: 'MANUAL' },
        ];
        // User-created lineups are stored by card_id: the hitting side inherits the replaced batting spot
        const lineups = replacedHitter
            ? draft.lineups.map(ln => ({
                ...ln,
                slots: ln.slots.map(s => s.card_id === replacedHitter.card_id
                    ? { ...s, card_id: hittingId, card_source, field_position: hittingPosition }
                    : s),
            }))
            : draft.lineups;
        const rotation = isBullpen ? [...draft.rotation, { card_id: pitchingId, card_source, role: 'RP' }] : draft.rotation;
        update({ roster, lineups, rotation });
        setPendingPickPositions(prev => new Set([...prev, ...replacedPositions]));
        setDraftToast({ name: card.name, position: `${hittingPosition} + ${isBullpen ? 'Bullpen' : pitchingPosition}` });
        finishPick('MANUAL');
    }

    /** Confirms the two-way picker. Both sides draft the two-way card; skipping one drafts the player
     *  one way, as his regular hitter or pitcher card (same player season and set) at the other side's
     *  slot, so the roster holds an ordinary single-role card. */
    async function handleConfirmTwoWayPlacement(placement: CompleteTwoWayPlacement) {
        const card = confirmCard;
        if (!card) return;
        const side = oneWaySide(placement);
        if (!side) {
            handleConfirmTwoWay(placement.hitting, placement.pitching, card);
            return;
        }
        const cardIds = singleRoleCardIds(slotRefForCard(card).card_id, side);
        const label = side === 'hitting' ? 'hitter' : 'pitcher';
        setOneWayPick({ loading: true, error: null });
        try {
            const [regularCard] = cardIds.length ? await fetchCardData(CardSource.BOT, { card_id: cardIds, limit: 1 }, token) : [];
            if (!regularCard) {
                setOneWayPick({ loading: false, error: `His regular ${label} card isn't available.` });
                return;
            }
            setOneWayPick({ loading: false, error: null });
            handleConfirmPosition(side === 'hitting' ? placement.hitting : placement.pitching, regularCard);
        } catch {
            setOneWayPick({ loading: false, error: `Couldn't load his regular ${label} card. Try again.` });
        }
    }

    function handleConfirmPosition(position: string, card: CardDatabaseRecord = confirmCard!, pickSource: PickSource = 'MANUAL') {
        if (!card) return;

        if (position === 'BE' || position === 'RP') {
            addGenericSlot(position, card, null, pickSource);
            return;
        }

        addCard(card);

        const rosterSlot: TeamRosterSlot = {
            ...slotRefForCard(card),
            roster_position: position,
            draft_order: nextDraftOrder(),
            pick_source: pickSource,
        };

        // SP1..SPn and field positions each own a single slot — replace whoever holds it.
        // The Default lineup and rotation are re-derived from the roster on save, but
        // user-created lineups are stored by card_id, so the new pick inherits the replaced
        // player's batting spot there (otherwise the lineup would reference a dropped card).
        const replaced = draft.roster.find(s => s.roster_position === position);
        const roster = [...draft.roster.filter(s => s.roster_position !== position), rosterSlot];
        const lineups = replaced
            ? draft.lineups.map(ln => ({
                ...ln,
                slots: ln.slots.map(s => s.card_id === replaced.card_id
                    ? { ...s, ...slotRefForCard(card), field_position: position }
                    : s),
            }))
            : draft.lineups;
        update({ roster, lineups }, { immediate: pickSource === 'GUIDED' });
        // The lineup/rotation slot for this position won't reflect the pick until the save
        // round-trips — flag it so FieldView/DepthChartPanel can show a spinner there meanwhile.
        setPendingPickPositions(prev => new Set(prev).add(position));

        setDraftToast({ name: card.name, position });
        finishPick(pickSource);
    }

    /** Remove a drafted player entirely — off the roster and out of any lineup/rotation slot
     *  that references it. Lineups/rotation are re-derived from the roster on save, but we prune
     *  them here too so the UI updates immediately. */
    function handleDropCard(slot: TeamRosterSlot) {
        const roster = draft.roster.filter(s => s.card_id !== slot.card_id);
        const lineups = draft.lineups.map(ln => ({ ...ln, slots: ln.slots.filter(s => s.card_id !== slot.card_id) }));
        const rotation = draft.rotation.filter(r => r.card_id !== slot.card_id);
        update({ roster, lineups, rotation });
        setDraftToast({ name: cardMap[slot.card_id]?.name ?? 'Player', position: 'Dropped' });
        setDropCandidate(null);
    }

    const isDrafting = isTeamDrafting(draft);
    // Blocks a second pick from firing while the last one is still local-only or mid-save —
    // the roster the search excludes/filters against (`draftedCardIds`, budget/position needs)
    // is only trustworthy once the in-flight save round-trips, so rapid-fire picks could
    // otherwise race each other against a stale view of the roster.
    const draftActionDisabled = dirty || saveStatus === 'saving';
    const isMyOwnTeam = team.source === 'user' && team.user_id === user?.id;
    // The Lineup tab is only meaningful once every roster spot is filled — hide it while the
    // roster is still being built out.
    const rosterFull = draft.roster.length >= draft.roster_size;
    const teamMode: 'drafting' | 'editing' | 'complete' = readOnly ? 'complete' : isDrafting ? 'drafting' : editMode ? 'editing' : 'complete';
    const showEditControls = !readOnly && teamMode !== 'complete';
    // Real MLB/WBC rosters are synthesized read-only from the card archive — there's no draft history or editable settings to show
    const isMlbTeam = team.source === 'mlb';
    // A season needs a complete roster and a signed-in owner (the sim endpoint is authenticated).
    // Synthetic MLB/ASG teams aren't saved, so there is no team_id for the job to reference.
    // Only the team's own owner can start a sim with it — someone browsing another user's team
    // shouldn't see a Sim action they're not allowed to use.
    const canSimulate = !!token && !isMlbTeam && !isDrafting && team.source === 'user' && !!team.team_id && isMyOwnTeam;
    // Unlike a season, a Faceoff can start from someone else's team: their public team is the opponent.
    const canFaceoff = FACEOFFS_ENABLED && !!token && !isDrafting && !!team.team_id
        && (team.source === 'user' || team.source === 'official') && (isMyOwnTeam || team.is_public);
    const hasFaceoffs = teamFaceoffs.length > 0;
    // Scoped to this team so a job started from a different team's page doesn't show up here.
    const activeJobForTeam = activeJob && activeJob.team_id === team.team_id ? activeJob : null;
    const hasSims = (!!teamSeasons && teamSeasons.length > 0) || !!activeJobForTeam;
    // Admin curation: publish a working copy into a Featured collection, or unpublish an
    // already-official team. `team_id` + a complete roster are required for both.
    const isOfficialTeam = team.source === 'official';
    const adminCanCurate = isAdmin && !!token && !!team.team_id && !isDrafting && !isMlbTeam;
    // Publishing a draft into Featured is restricted to the admin's own team; unpublishing an
    // already-official team isn't (an official team has no "owner" in the isMyOwnTeam sense —
    // its source is 'official', not 'user' — so that curation action stays admin-gated only).
    const canPublish = adminCanCurate && isMyOwnTeam;
    // Views/likes are only meaningful for teams reachable from Browse.
    const showSocialStats = (team.is_public || isOfficialTeam) && !isMyOwnTeam;
    // Comments go on saved teams reachable from Browse, the owner's own included. Synthetic MLB rosters
    // have no saved id to hang them on (the server's `TeamCommentSubject` is the source of truth)
    const hasComments = !!team.team_id && !embedded && ((team.source === 'user' && team.is_public) || isOfficialTeam);
    /** What kind of team this is, above the name (like a release's Official / Community line). */
    const headerEyebrow = teamMode === 'drafting' ? 'Drafting'
        : isOfficialTeam ? 'Featured team'
        : isMlbTeam ? 'MLB roster'
        : team.source === 'asg' ? 'All-Star roster'
        : isMyOwnTeam ? 'Your team'
        : 'Community team';

    async function handleUnpublish() {
        if (!token || !team.team_id || unpublishing) return;
        if (!window.confirm('Remove this team from its Featured collection? This deletes the published copy.')) return;
        setUnpublishing(true);
        try {
            await adminDeleteTeam(token, team.team_id);
            (onBack ?? (() => navigate('/teams')))();
        } catch (err) {
            console.error('Failed to unpublish team', err);
            setUnpublishing(false);
        }
    }

    // Archive/unarchive runs through the immediate save path (not the debounced draft), then —
    // when archiving — drops back to the team list, since the team is now hidden from it.
    async function handleArchiveToggle() {
        if (!onArchive || archiving) return;
        const next = !draft.is_archived;
        if (next && !window.confirm('Archive this team? It will be hidden from your team list and from Browse. You can unarchive it any time from “Show all”.')) return;
        setArchiving(true);
        try {
            await onArchive(next);
            if (next) (onBack ?? (() => navigate('/teams')))();
        } catch (err) {
            console.error('Failed to archive team', err);
        } finally {
            setArchiving(false);
        }
    }

    const settingsDraft = useMemo(
        () => pendingSettings ? { ...draft, ...pendingSettings } as Team : draft,
        [draft, pendingSettings],
    );

    const defaultLineup = useMemo(
        () => draft.lineups[0] ?? { name: 'Default', slots: [] },
        [draft.lineups],
    );
    const primary = draft.primary_color || 'rgb(0,0,0)';

    // The mode banner is a flat fill in the team's primary color (see ModeBanner); one set of
    // contrast-aware ink tokens covers its message, progress and controls.
    const bannerInk = bannerTokens(primary);
    const bannerStyle = { backgroundColor: primary };

    const effectiveBucketMins = useMemo(() => effectiveBenchBullpenMinimums(draft), [draft]);

    const rosterProgress = useMemo(() => {
        const { bench: benchTarget, bullpen: bullpenTarget } = effectiveBucketMins;
        const filledLineup = (draft.lineups[0]?.slots ?? []).filter(s => s.field_position !== 'SP').length;
        const filledStarters = draft.rotation.filter(r => (ROTATION_ROLES as readonly string[]).includes(r.role)).length;
        const filledBench = draft.roster.filter(s => s.roster_position === 'BE').length;
        const filledBullpen = draft.rotation.filter(r => !(ROTATION_ROLES as readonly string[]).includes(r.role)).length;
        // Slack slots beyond the hard minimums can land in bench OR bullpen (drafter's call),
        // so they count toward progress from whichever bucket ran over — not against each
        // bucket's effective target individually.
        const extra = Math.max(0, draft.roster_size - (9 + draft.num_starters + draft.min_bench + draft.min_bullpen));
        const filledExtra = Math.min(extra,
            Math.max(0, filledBench - draft.min_bench) + Math.max(0, filledBullpen - draft.min_bullpen));
        const filled = filledLineup
            + Math.min(filledStarters, draft.num_starters)
            + Math.min(filledBench, draft.min_bench)
            + Math.min(filledBullpen, draft.min_bullpen)
            + filledExtra;
        const total = 9 + draft.num_starters + draft.min_bench + draft.min_bullpen + extra;
        // Per-bucket fill. Lineup is a hard 9; rotation/bench/bullpen have no fixed cap, so the
        // target is the minimum plus this bucket's share of the leftover roster slots — exactly
        // what `effectiveBenchBullpenMinimums` already worked out for bench/bullpen.
        const buckets = {
            lineup:   { filled: filledLineup,   target: 9 },
            bench:    { filled: filledBench,     target: benchTarget },
            rotation: { filled: filledStarters,  target: draft.num_starters },
            bullpen:  { filled: filledBullpen,   target: bullpenTarget },
        };
        return { filled, total, buckets };
    }, [draft, effectiveBucketMins]);

    const guidedActive = draftMode === 'guided' && showEditControls && setupStep === 'draft' && !!token && !!draft.team_id;
    const guided = useGuidedDraft({
        enabled: guidedActive,
        teamId: draft.team_id,
        token,
        roster: draft.roster,
        saved: !dirty && saveStatus !== 'saving',
        ptsTarget: draft.pts_limit == null ? guidedTarget : undefined,
        hasBudget: draft.pts_limit != null || guidedTarget != null,
        order: guidedOrder,
    });
    // Mobile has no side-by-side draft panel, so guided mode docks a short strip to the bottom
    // of the screen, under the field view, instead of living in the search SlideOver.
    const guidedDocked = guidedActive && !isSplit;
    // The slot the current guided round fills — highlighted on the field/depth chart like a
    // manually-selected slot. The star round has no single slot (it varies per option).
    const guidedPosition = guidedActive ? guided.round?.round.position ?? null : null;

    /** Drop every pick so the guided draft re-plans from the first Cornerstone round. */
    function handleGuidedRestart() {
        if (!window.confirm(`Start the guided draft over? This removes all ${draft.roster.length} drafted players.`)) return;
        update({ roster: [], lineups: draft.lineups.map(ln => ({ ...ln, slots: [] })), rotation: [] }, { immediate: true });
        setDraftToast({ name: 'Guided Draft', position: 'Restarted' });
    }

    function handleGuidedPick(option: GuidedOption) {
        handleConfirmPosition(option.roster_position, option.card, 'GUIDED');
    }

    const activeFieldPosition = guidedPosition && (FIELD_POSITIONS as readonly string[]).includes(guidedPosition) ? guidedPosition
        : pendingSlot?.kind === 'field' ? pendingSlot.position : null;
    const activeRole = guidedPosition && !(FIELD_POSITIONS as readonly string[]).includes(guidedPosition) ? guidedPosition
        : pendingSlot?.kind === 'rotation' ? pendingSlot.role
        : pendingSlot?.kind === 'bullpen' ? 'RP'
        : pendingSlot?.kind === 'bench' ? 'BE'
        : null;

    const pointsBreakdown = useMemo(() => {
        const breakdown = (pts: (id: string) => number) => {
            // Exclude the starting pitcher's synthetic "batting" slot (field_position: 'SP') —
            // he's already counted under `rotation` below, so including him here double-counts him.
            const lineup = defaultLineup.slots
                .filter(s => s.field_position !== 'SP')
                .reduce((sum, s) => sum + pts(s.card_id), 0);
            const bench  = draft.roster
                .filter(s => s.roster_position === 'BE')
                .reduce((sum, s) => sum + Math.round(pts(s.card_id) * draft.bench_pts_multiplier), 0);
            const rotation = draft.rotation
                .filter(r => (ROTATION_ROLES as readonly string[]).includes(r.role))
                .reduce((sum, r) => sum + pts(r.card_id), 0);
            const bullpen  = draft.rotation
                .filter(r => !(ROTATION_ROLES as readonly string[]).includes(r.role))
                .reduce((sum, r) => sum + pts(r.card_id), 0);
            // A two-way card's sides are priced at their own points above; its discount comes off once
            const twoWayDiscount = Math.round(twoWayDiscountPoints(draft, pts));
            const fullPrice = lineup + bench + rotation + bullpen;
            // `fullPrice` skips the two-way discount: what a challenge checks its points limit against
            return { lineup, bench, rotation, bullpen, twoWayDiscount, fullPrice, total: fullPrice - twoWayDiscount };
        };
        const actual = breakdown(id => cardMap[id]?.points ?? 0);
        // Cards without an estimate (non-WOTC) fall back to their actual points, so they don't skew the diff.
        const estimatedTotal = breakdown(id => cardMap[id]?.points_estimated ?? cardMap[id]?.points ?? 0).total;
        return { ...actual, estimatedTotal };
    }, [draft, cardMap, defaultLineup]);
    const hasWotcCards = draft.roster.some(s => s.card_source === CardSource.WOTC);

    // Pace indicator shown in the drafting banner: how many points are left under the
    // budget and, spread across the remaining empty roster slots, roughly how much that
    // leaves per pick — a quick read on whether the current draft pace is affordable.
    // Only meaningful when the team has a points budget at all.
    const runRate = useMemo(() => {
        if (draft.pts_limit == null) return null;
        const remaining = draft.pts_limit - pointsBreakdown.total;
        const slotsRemaining = Math.max(0, draft.roster_size - draft.roster.length);
        return { remaining, slotsRemaining, perSlot: slotsRemaining > 0 ? remaining / slotsRemaining : null };
    }, [draft.pts_limit, draft.roster_size, draft.roster.length, pointsBreakdown.total]);

    // Highest raw card PTS the "Fits my roster" toggle should let through for the pick in
    // progress. Reserves MIN_CARD_POINTS for each *other* still-empty roster slot so this single
    // pick can't spend the whole remaining budget and strand the rest of the draft with nothing
    // left to spend — a reserve slot that lands on the bench costs `bench_pts_multiplier` times
    // as much against the budget, so it's reserved at that scaled rate. Bench picks' own cap is
    // likewise scaled down since their PTS count against the budget at `bench_pts_multiplier`.
    const budgetMaxPoints = useMemo(() => {
        if (!runRate || runRate.slotsRemaining <= 0) return null;

        const isCurrentSlotBench = pendingSlot?.kind === 'bench';
        const remainingInBucket = (bucket: { filled: number; target: number }) => Math.max(0, bucket.target - bucket.filled);
        const benchRemaining = remainingInBucket(rosterProgress.buckets.bench);
        const nonBenchRemaining = remainingInBucket(rosterProgress.buckets.lineup)
            + remainingInBucket(rosterProgress.buckets.rotation)
            + remainingInBucket(rosterProgress.buckets.bullpen);

        // Exclude the slot this pick itself will fill — its cost is what we're solving for, not
        // something to hold budget back for. A slot we can't attribute to a bucket (no pendingSlot,
        // i.e. the desktop panel's free-form "add to roster") is assumed non-bench, matching the
        // multiplier assumption below.
        const otherBenchRemaining = Math.max(0, benchRemaining - (isCurrentSlotBench ? 1 : 0));
        const otherNonBenchRemaining = Math.max(0, nonBenchRemaining - (isCurrentSlotBench ? 0 : 1));

        const reserveForOtherSlots = otherNonBenchRemaining * MIN_CARD_POINTS
            + otherBenchRemaining * MIN_CARD_POINTS * draft.bench_pts_multiplier;
        const cap = runRate.remaining - reserveForOtherSlots;

        const multiplier = isCurrentSlotBench ? draft.bench_pts_multiplier : 1;
        if (multiplier <= 0) return null;
        return Math.max(0, Math.floor(cap / multiplier));
    }, [runRate, pendingSlot, draft.bench_pts_multiplier, rosterProgress.buckets]);
    const budgetSubfilterActive = fitsRosterEnabled && budgetMaxPoints != null;

    // Search-vocabulary position values the "Fits my roster" toggle should still let through —
    // only the roster's genuinely open needs. Bench/bullpen take *any* hitter/pitcher, so while
    // either bucket still has room that whole side (hitter or pitcher) stays unrestricted; the
    // filter only narrows to specific missing positions once its flexible bucket is also spoken
    // for. Mirrors the same bucket targets `budgetMaxPoints` reserves against.
    const openRosterPositions = useMemo((): string[] => {
        const remaining = (bucket: { filled: number; target: number }) => Math.max(0, bucket.target - bucket.filled);
        const { lineup, bench, rotation, bullpen } = rosterProgress.buckets;

        const filledFieldPositions = new Set(defaultLineup.slots.map(s => s.field_position));
        const openFieldPositions = remaining(lineup) > 0
            ? FIELD_POSITIONS.filter(pos => !filledFieldPositions.has(pos))
            : [];
        const hitterPositions: readonly string[] = remaining(bench) > 0 ? FIELD_POSITIONS : openFieldPositions;
        const hitterFilterValues = [...new Set(hitterPositions.flatMap(searchPositionsFor))];

        const pitcherFilterValues: string[] = [];
        if (remaining(bullpen) > 0) pitcherFilterValues.push('RELIEVER', 'CLOSER');
        if (remaining(rotation) > 0) pitcherFilterValues.push('STARTER');

        return [...hitterFilterValues, ...pitcherFilterValues];
    }, [rosterProgress.buckets, defaultLineup.slots]);
    // Bench/bullpen picks are deliberately position-agnostic, and a specific field/rotation slot
    // already locks `positions` via `slotFilters` — only the free-form "add to roster" flow needs
    // this extra narrowing.
    const positionNeedFilterActive = fitsRosterEnabled
        && pendingSlot?.kind !== 'bench' && pendingSlot?.kind !== 'bullpen'
        && !('positions' in slotFilters);

    const searchFilters = useMemo((): Partial<FilterSelections> => ({
        ...teamRestrictionFilters,
        ...slotFilters,
        ...(budgetSubfilterActive ? { max_points: budgetMaxPoints! } : {}),
        ...(positionNeedFilterActive ? { positions: openRosterPositions } : {}),
    }), [teamRestrictionFilters, slotFilters, budgetSubfilterActive, budgetMaxPoints, positionNeedFilterActive, openRosterPositions]);
    const lockedFilterKeys = useMemo(() => {
        const keys = Object.keys(teamRestrictionFilters).filter(k => !(k in slotFilters));
        return [
            ...keys,
            ...(budgetSubfilterActive ? ['max_points'] : []),
            ...(positionNeedFilterActive ? ['positions'] : []),
        ];
    }, [teamRestrictionFilters, slotFilters, budgetSubfilterActive, positionNeedFilterActive]);

    /** Points the team stops paying when the cards in `cardIds` leave field / rotation slots (never the
     *  bench): a two-way card leaves whole, at its discounted cost (`twoWayCardCost`). */
    const costOfRemoving = (cardIds: string[]): number => {
        const counted = new Set<string>();
        let cost = 0;
        for (const cardId of cardIds) {
            if (counted.has(cardId)) continue;
            counted.add(cardId);
            const partner = TWO_WAY_CARD_ID.partnerId(cardId);
            if (partner) {
                counted.add(partner);
                cost += twoWayCardCost(draft, (cardMap[cardId]?.points ?? 0) + (cardMap[partner]?.points ?? 0));
            } else {
                cost += cardMap[cardId]?.points ?? 0;
            }
        }
        return Math.round(cost);
    };

    // Points effect of dropping `dropCandidate` — bench slots count at the bench multiplier, a
    // two-way card drops both its slots at its discounted cost, everything else at face value,
    // mirroring `pointsBreakdown`.
    const dropPointsEffect = (() => {
        if (!dropCandidate) return null;
        const cardPts = cardMap[dropCandidate.card_id]?.points ?? 0;
        const removed = dropCandidate.roster_position === 'BE'
            ? Math.round(cardPts * draft.bench_pts_multiplier)
            : costOfRemoving([dropCandidate.card_id]);
        return { current: pointsBreakdown.total, projected: pointsBreakdown.total - removed, removed };
    })();

    const draftHistory = useMemo(() =>
        [...draft.roster]
            .filter(s => s.draft_order !== null)
            .sort((a, b) => (a.draft_order ?? 0) - (b.draft_order ?? 0)),
        [draft.roster]
    );

    // How many bench / bullpen rows the draft UI should render (filled + trailing empty
    // "add" placeholders). Only meaningful while editing — a complete/read-only view just
    // shows the filled cards.
    const draftSlotCounts = useMemo(() => benchBullpenSlotCounts({
        rosterSize: draft.roster_size,
        rosterCount: draft.roster.length,
        lineup: rosterProgress.buckets.lineup,
        rotation: rosterProgress.buckets.rotation,
        bench: rosterProgress.buckets.bench,
        bullpen: rosterProgress.buckets.bullpen,
        benchMin: draft.min_bench,
        bullpenMin: draft.min_bullpen,
    }), [draft.roster_size, draft.roster.length, draft.min_bench, draft.min_bullpen, rosterProgress.buckets]);

    const twoWayDiscountSetting = useMemo(
        () => ({ two_way_discount_mode: draft.two_way_discount_mode, two_way_discount_value: draft.two_way_discount_value, creation_source: draft.creation_source }),
        [draft.two_way_discount_mode, draft.two_way_discount_value, draft.creation_source],
    );
    const rosterData: FieldViewRosterData = useMemo(() => ({
        roster: draft.roster,
        rotation: draft.rotation,
        benchPtsMultiplier: draft.bench_pts_multiplier,
        twoWayDiscount: twoWayDiscountSetting,
        bullpenOrderCustom: draft.bullpen_order_custom,
        minBench: effectiveBucketMins.bench,
        minBullpen: effectiveBucketMins.bullpen,
        maxRotation: draft.num_starters,
        draftSlots: showEditControls ? draftSlotCounts : undefined,
    }), [draft.roster, draft.rotation, draft.bench_pts_multiplier, twoWayDiscountSetting, draft.bullpen_order_custom, effectiveBucketMins, draft.num_starters, showEditControls, draftSlotCounts]);

    const previewRosterData: FieldViewRosterData | null = useMemo(() => {
        if (!autofillPreview) return null;
        return {
            roster: autofillPreview.result.roster,
            rotation: autofillPreview.result.rotation,
            benchPtsMultiplier: draft.bench_pts_multiplier,
            twoWayDiscount: twoWayDiscountSetting,
            minBench: effectiveBucketMins.bench,
            minBullpen: effectiveBucketMins.bullpen,
            maxRotation: draft.num_starters,
        };
    }, [autofillPreview, draft.bench_pts_multiplier, twoWayDiscountSetting, effectiveBucketMins, draft.num_starters]);
    const previewLineup = autofillPreview?.result.lineups[0] ?? { name: 'Default', index: 0, slots: [] };

    const draftedCardIds = useMemo(() => {
        const ids = new Set<string>();
        draft.roster.forEach(s => ids.add(s.card_id));
        draft.lineups.forEach(ln => ln.slots.forEach(s => ids.add(s.card_id)));
        draft.rotation.forEach(r => ids.add(r.card_id));
        // One card per player season once a two-way card is involved
        twoWayBlockedCardIds(draft.roster.filter(s => s.card_source === CardSource.BOT).map(s => s.card_id)).forEach(id => ids.add(id));
        return [...ids];
    }, [draft.roster, draft.lineups, draft.rotation]);

    const pendingLabel = pendingSlot
        ? pendingSlot.kind === 'field'    ? `Filling: ${pendingSlot.position}`
        : pendingSlot.kind === 'rotation' ? `Filling: ${pendingSlot.role}`
        : pendingSlot.kind === 'bullpen'  ? (pendingSlot.current ? 'Replacing bullpen arm' : 'Adding to Bullpen')
        : pendingSlot.kind === 'bench'    ? (pendingSlot.current ? 'Replacing bench player' : 'Adding to Bench')
        : 'Adding to roster'
        : null;

    const allowedSources = useMemo(
        () => activeSources({ allowed_card_sources: draft.allowed_card_sources })
            .map(value => ({ key: value, label: TEAM_CARD_SOURCES.find(s => s.value === value)!.label })),
        [draft.allowed_card_sources],
    );

    const renderGuidedPanel = (variant: 'full' | 'docked') => (
        <GuidedDraftPanel
            variant={variant}
            state={guided}
            buckets={rosterProgress.buckets}
            rosterCount={draft.roster.length}
            rosterSize={draft.roster_size}
            currentPts={pointsBreakdown.total}
            budget={draft.pts_limit ?? guidedTarget ?? null}
            benchPtsMultiplier={draft.bench_pts_multiplier}
            needsTarget={draft.pts_limit == null && guidedTarget == null}
            order={guidedOrder}
            onOrderChange={setGuidedOrder}
            onSetTarget={setGuidedTarget}
            onPick={handleGuidedPick}
            pickDisabled={draftActionDisabled}
            saveFailed={saveStatus === 'error'}
            onExit={() => setDraftMode('search')}
            onRestart={handleGuidedRestart}
        />
    );

    // Picking a source tab drops back to search; the Guided tab switches modes.
    function handleDraftTabChange(value: string) {
        if (value === GUIDED_TAB) {
            setDraftMode('guided');
            // Rounds pick their own slot; on mobile this also closes the search SlideOver so the
            // docked guided strip takes over.
            setPendingSlot(null);
            return;
        }
        setDraftMode('search');
        setDraftSource(value as CardSourceType);
    }

    function handleDraftModeChange(mode: DraftMode) {
        handleDraftTabChange(mode === 'guided' ? GUIDED_TAB : draftSource);
    }

    function handleDraftStartChoice(choice: DraftStartChoice) {
        setDraftModeChosen(true);
        if (choice === 'autofill') {
            setShowAutofill(true);
            return;
        }
        handleDraftModeChange(choice);
    }

    const showDraftModeChooser = teamMode === 'drafting' && setupStep === 'draft' && !!token
        && draft.roster.length === 0 && !draftModeChosen;

    const draftPanel = (
        <DraftPanel
            draftSource={draftSource}
            draftMode={draftMode}
            onTabChange={handleDraftTabChange}
            guidedPanel={renderGuidedPanel('full')}
            allowedSources={allowedSources}
            pendingLabel={pendingLabel}
            searchFilters={searchFilters}
            lockedFilterKeys={lockedFilterKeys}
            draftedCardIds={draftedCardIds}
            onCardPicked={handleCardPicked}
            onDismissPending={() => setPendingSlot(null)}
            fitsRosterToggle={runRate ? { enabled: fitsRosterEnabled, onToggle: () => setFitsRosterEnabled(v => !v) } : null}
            actionDisabled={draftActionDisabled}
        />
    );

    // Bot/WOTC/WBC source selector rendered in the SlideOver's fixed header so it stays
    // reachable alongside the search results. stopPropagation avoids interfering with
    // taps elsewhere in the header.
    const draftSourceTabs = (
        <div
            className="flex items-center w-full justify-start gap-x-1 px-3 overflow-x-auto scrollbar-hide"
            onMouseDown={e => e.stopPropagation()}
            onTouchStart={e => e.stopPropagation()}
        >
            {allowedSources.map(s => (
                <button
                    key={s.key}
                    type="button"
                    onClick={() => handleDraftTabChange(s.key)}
                    className={tabButtonClass(draftMode === 'search' && draftSource === s.key)}
                >
                    {s.label}
                </button>
            ))}
            <div className="ml-auto flex items-center gap-2 shrink-0">
                {runRate && draftMode === 'search' && (
                    <FitsMyRosterToggle enabled={fitsRosterEnabled} onToggle={() => setFitsRosterEnabled(v => !v)} />
                )}
                {pendingLabel && draftMode === 'search' && (
                    <PendingFillPill label={pendingLabel} onDismiss={() => setPendingSlot(null)} />
                )}
            </div>
        </div>
    );

    /** Start filling a specific slot by searching for it — leaves guided mode, since the drafter
     *  just asked for something other than the current round's need. */
    function openSlot(slot: PendingSlot) {
        if (!showEditControls) return;
        setDraftMode('search');
        setPendingSlot(slot);
    }

    const fieldViewContent = (
        <FieldView
            lineup={defaultLineup}
            cardMap={cardMap}
            onSlotClick={(pos, slot) => openSlot({ kind: 'field', position: pos, current: slot })}
            onBenchClick={current => openSlot({ kind: 'bench', current })}
            onBullpenClick={current => openSlot({ kind: 'bullpen', current })}
            onRoleClick={(role, current) => openSlot({ kind: 'rotation', role, current })}
            // Guided Draft chooses each round's slot, so slots can't be picked to search for.
            readOnly={!showEditControls || guidedActive}
            activePosition={activeFieldPosition}
            activeRole={activeRole}
            rosterData={rosterData}
            hoveredCardId={hoveredCardId}
            onCardHover={setHoveredCardId}
            isLoadingCards={isLoadingCards}
            pendingPositions={pendingPickPositions}
            scrollTarget={guidedPosition && guided.round ? { position: guidedPosition, key: guided.round.round.index } : null}
        />
    );

    const depthChartContent = (
        <DepthChartPanel
            team={draft}
            cardMap={cardMap}
            onSlotClick={(pos, slot) => openSlot({ kind: 'field', position: pos, current: slot })}
            onRoleClick={(role, current) => openSlot({ kind: 'rotation', role, current })}
            onBullpenClick={current => openSlot({ kind: 'bullpen', current })}
            onBenchClick={current => openSlot({ kind: 'bench', current })}
            onReorder={showEditControls ? updates => update(updates) : undefined}
            readOnly={!showEditControls}
            slotPickingDisabled={guidedActive}
            activePosition={activeFieldPosition}
            activeRole={activeRole}
            hoveredCardId={hoveredCardId}
            onCardHover={setHoveredCardId}
            isLoadingCards={isLoadingCards}
            pendingPositions={pendingPickPositions}
        />
    );

    const lineupPanelContent = (
        <LineupPanel
            lineups={draft.lineups}
            cardMap={cardMap}
            onLineupsChange={userLineups => {
                // Merge user-created lineups back with the computed Default (index 0)
                const defaultLn = draft.lineups.find(ln => ln.name === DEFAULT_LINEUP_NAME);
                const next = [...(defaultLn ? [defaultLn] : []), ...userLineups];
                update({ lineups: next });
            }}
            readOnly={readOnly}
        />
    );

    const draftHistoryContent = (
        <div className="flex flex-col gap-0.5 p-4">
            {draftHistory.length === 0 ? (
                <p className="text-[12px] text-(--text-tertiary) py-4 text-center">No draft history yet.</p>
            ) : draftHistory.map((slot, i) => {
                const card = cardMap[slot.card_id];
                return (
                    <div key={i} className="flex items-center gap-3 min-h-9">
                        {/* Sequential position in the draft, not the raw `draft_order` — replaced
                            picks leave gaps in that counter, so a surviving row's stored value
                            (e.g. 42) is meaningless once earlier picks were dropped. `draftHistory`
                            is already sorted by `draft_order`, so the list index is the true order. */}
                        <span className="text-[11px] font-bold w-6 shrink-0 text-right text-(--text-tertiary)">
                            {i + 1}
                        </span>
                        <div className="flex-1 min-w-0">
                            {card
                                ? <div className="relative">
                                    <CardItemCompactFromCardDatabaseRecord card={card} />
                                    <div className="absolute right-3 top-3 text-[11px] text-(--text-tertiary)">
                                        <div className="flex flex-col items-end gap-1" >
                                            <span className="text-[11px] text-(--text-tertiary)">{slot.roster_position ?? 'N/A'}</span>
                                            <PickSourceBadge source={slot.pick_source} />
                                        </div>
                                    </div>
                                </div>
                                : <span className="text-[11px] text-(--text-tertiary)">{slot.card_id}</span>
                            }
                        </div>
                        {showEditControls && (
                            <button
                                type="button"
                                onClick={() => setDropCandidate(slot)}
                                className="shrink-0 p-1.5 rounded-control text-(--text-tertiary) hover:text-(--red) hover:bg-(--red)/10 cursor-pointer transition-colors"
                                aria-label={`Drop ${card?.name ?? 'player'}`}
                                title="Drop from roster"
                            >
                                <FaTrash className="text-[11px]" />
                            </button>
                        )}
                    </div>
                );
            })}
        </div>
    );

    async function handleCancelActiveJob() {
        if (!token || !activeJobForTeam) return;
        setCancellingJob(true);
        try {
            await cancelSimJob(activeJobForTeam.job_id, token);
            setActiveJob(null);
        } catch {
            // Leave the banner in place - the user can retry, or open it to see what happened.
        } finally {
            setCancellingJob(false);
        }
    }

    const faceoffsContent = (
        <div className="grid grid-cols-1 @lg:grid-cols-2 gap-1.5 p-4">
            {teamFaceoffs.map(faceoff => (
                <FaceoffRow key={faceoff.faceoff_id} faceoff={faceoff} onOpen={() => navigate(`/teams/faceoffs/${faceoff.faceoff_id}`)} />
            ))}
        </div>
    );

    const simsContent = (
        <div className="flex flex-col gap-1.5 p-4">
            {activeJobForTeam && (
                <div className="flex items-center gap-3 px-3 py-2.5 rounded-card bg-(--background-tertiary) ring-1 ring-(--showdown-blue)/40">
                    <FaSpinner className="animate-spin text-(--text-tertiary) text-[13px] shrink-0" />
                    <div className="min-w-0 flex-1">
                        <div className="text-[12px] font-bold text-(--text-primary) truncate">
                            {activeJobForTeam.phase ?? 'Starting simulation'}
                        </div>
                        {activeJobForTeam.games_total > 0 && (
                            <div className="text-[11px] text-(--text-tertiary)">
                                {activeJobForTeam.games_completed.toLocaleString()} / {activeJobForTeam.games_total.toLocaleString()} games
                            </div>
                        )}
                    </div>
                    <button
                        type="button"
                        onClick={() => navigate(`/teams/${team.team_id}/sim/${activeJobForTeam.job_id}`)}
                        className={buttonClass('secondary', 'sm', 'text-[11px]! px-2!')}
                    >
                        View
                    </button>
                    <button
                        type="button"
                        onClick={handleCancelActiveJob}
                        disabled={cancellingJob}
                        className={buttonClass('ghost', 'sm', 'text-[11px]! px-2! text-(--red)!')}
                    >
                        Cancel
                    </button>
                </div>
            )}
            {(teamSeasons ?? []).map(entry => (
                <SimSeasonRow
                    key={entry.entry_id}
                    entry={entry}
                    showTime
                    onOpen={() => entry.job_id && navigate(`/teams/${team.team_id}/sim/${entry.job_id}`)}
                />
            ))}
        </div>
    );

    const settingsChanges = pendingSettings ? getSettingsChanges(draft, pendingSettings) : [];
    const settingsValid = isTeamSetupValid(settingsDraft);

    function closeSettingsModal() {
        setPendingSettings(null);
        setShowSettingsModal(false);
    }

    /** Team total PTS if `confirmCard` were dropped into `position` — mirrors the roster
     *  mutation in handleConfirmPosition: 'BE' / 'RP' append (bench is multiplied); every
     *  other slot replaces whatever currently holds that roster_position. */
    const projectedTotalForPosition = (position: string, cardPoints: number | undefined = confirmCard?.points): number => {
        if (cardPoints == null) return pointsBreakdown.total;
        const appends = position === 'BE' || position === 'RP';
        const addedPts = position === 'BE'
            ? Math.round(cardPoints * draft.bench_pts_multiplier)
            : cardPoints;
        const removedPts = appends
            ? 0
            : costOfRemoving(draft.roster.filter(s => s.roster_position === position).map(s => s.card_id));
        return pointsBreakdown.total + addedPts - removedPts;
    };

    /** Team total PTS if the two-way `confirmCard` were drafted into its two chosen slots, or one way
     *  (its regular card for that side, which costs that side's points) */
    const projectedTotalForTwoWay = (placement: CompleteTwoWayPlacement): number => {
        if (!confirmCard) return pointsBreakdown.total;
        const side = oneWaySide(placement);
        if (side) {
            return projectedTotalForPosition(side === 'hitting' ? placement.hitting : placement.pitching, twoWayRecordSidePoints(confirmCard, side));
        }
        const replaced = draft.roster
            .filter(s => s.roster_position === placement.hitting || (placement.pitching !== 'RP' && s.roster_position === placement.pitching))
            .map(s => s.card_id);
        return pointsBreakdown.total + Math.round(twoWayCardCost(draft, confirmCard.points)) - costOfRemoving(replaced);
    };
    const confirmTwoWayPlacements = confirmCard?.is_two_way_card
        ? twoWayPlacements(confirmCard, activeRotationRoles(draft.num_starters), expandCardPositions)
        : null;

    // Eligible positions split into groups for the confirmation modal
    const confirmPositions = confirmCard ? getEligiblePositions(confirmCard, draft.num_starters) : [];
    const confirmFieldPositions   = confirmPositions.filter(p => !([...ROTATION_ROLES, ...BULLPEN_ROLES] as string[]).includes(p));
    const confirmRotationPositions = confirmPositions.filter(p => (ROTATION_ROLES as readonly string[]).includes(p));
    const confirmBullpenPositions  = confirmPositions.filter(p => (BULLPEN_ROLES as readonly string[]).includes(p));

    /** Name of the player currently holding `position`, if the pick would replace someone.
     *  Mirrors handleConfirmPosition: 'BE' appends (no replacement); every other slot
     *  swaps out whatever roster entry currently holds that roster_position. */
    const replacedPlayerName = (position: string): string | null => {
        if (position === 'BE' || position === 'RP') return null;
        const slot = draft.roster.find(s => s.roster_position === position);
        const name = slot ? cardMap[slot.card_id]?.name ?? null : null;
        // Replacing either side of a two-way card drops the whole card
        return name && slot && TWO_WAY_CARD_ID.side(slot.card_id) ? `${name} (both slots)` : name;
    };

    const renderPositionButton = (pos: string) => {
        const projected = projectedTotalForPosition(pos);
        return (
            <PositionButton
                key={pos}
                label={pos}
                onClick={() => handleConfirmPosition(pos)}
                currentPts={pointsBreakdown.total}
                projectedPts={projected}
                overLimit={draft.pts_limit != null && projected > draft.pts_limit}
                replacingName={replacedPlayerName(pos)}
            />
        );
    };

    // Height-locked (header pinned, panes scroll inside) only on split screens tall enough for it.
    // Split but short (e.g. a foldable's inner screen): the page scrolls so the header and banner
    // move away, and the roster area below takes the full viewport with its own pane scrolling.
    return (
        <div className={`flex flex-col ${embedded ? '' : 'split:tall:h-[calc(100dvh-2.5rem)] split:tall:overflow-hidden'}`}>
            
            {/* Header: the release header's pinstripe band, with a team-color rule along the top. Info on the
                left (eyebrow, crest + name, meta, points plates), the actions bottom-right; below md the
                actions wrap under the info at full width. */}
            <header className="@container relative isolate shrink-0 border-b border-(--divider) bg-(--background-secondary)">
                <div aria-hidden className="absolute inset-0 -z-10 bg-pinstripe" />
                <div aria-hidden className="absolute inset-x-0 top-0 h-0.75" style={{ backgroundColor: primary }} />
                <div className="flex flex-wrap md:flex-nowrap items-stretch">
                <div className="flex flex-col gap-2 split:short:gap-1 basis-full md:basis-auto md:flex-1 min-w-0 px-4 pt-3.5 pb-3 md:pb-3.5 split:short:py-2">
                    <div className="flex items-center gap-3 min-w-0">
                        {onBack && (
                            <button type="button" onClick={handleBack} aria-label="Back" className="text-(--text-tertiary) opacity-70 hover:text-(--text-primary) transition-colors shrink-0 cursor-pointer">
                                <FaArrowLeft />
                            </button>
                        )}
                        <Eyebrow className="truncate">{headerEyebrow}</Eyebrow>
                        {!!team.tags?.length && (
                            <div className="flex items-center gap-1.5 min-w-0 overflow-x-auto scrollbar-hide">
                                {team.tags.map(tag => {
                                    const section = team.tag_sections?.find(s => s.tag === tag);
                                    return section ? (
                                        <button
                                            key={tag}
                                            type="button"
                                            onClick={() => saveThenLeave(() => navigate(`/teams/collections/${section.slug}`))}
                                            title={`See all ${section.title} teams`}
                                            className="flex shrink-0 hover:brightness-110 cursor-pointer"
                                        >
                                            <Plate size="sm">{tag}</Plate>
                                        </button>
                                    ) : <Plate key={tag} size="sm">{tag}</Plate>;
                                })}
                            </div>
                        )}
                        {!readOnly && (
                            <div className="ml-auto flex items-center gap-2 text-[12px] font-semibold shrink-0">
                                {saveStatus === 'saving' && (
                                    <span className="flex items-center gap-1 text-(--text-tertiary)">
                                        <FaSpinner className="animate-spin text-[10px]" /> Saving
                                    </span>
                                )}
                                {saveStatus === 'saved' && <span className="text-(--green)">Saved</span>}
                                {saveStatus === 'error' && <span className="text-(--red)">Error</span>}
                                {saveStatus === 'idle' && dirty && <span className="text-(--text-tertiary) opacity-60">Unsaved</span>}
                            </div>
                        )}
                    </div>

                    <div className="flex items-center gap-3 md:gap-4 min-w-0">
                        <TeamLogo
                            logoUrl={draft.logo_url}
                            abbreviation={draft.abbreviation}
                            primaryColor={primary}
                            editable={!readOnly && !isMlbTeam && !!token && !!draft.team_id}
                            uploading={logoUploading}
                            onUpload={handleLogoUpload}
                            onRemove={handleLogoRemove}
                            size={isShortSplit ? 'md' : 'lg'}
                        />

                        <div className="flex flex-col gap-1.5 split:short:gap-1 flex-1 min-w-0">
                            <div className="flex items-center gap-2 min-w-0">
                                <Heading level="page" as="h1" fit>{draft.name || 'Untitled Team'}</Heading>
                                <div className="flex items-center gap-0.5 shrink-0">
                                    {(draft.allowed_sets ?? [])
                                        .sort((a, b) => a.localeCompare(b))
                                        .map(s => <SetBadge key={s} set={s} />)
                                    }
                                </div>
                            </div>

                            {(draft.subtitle || draft.credit || (showSocialStats && team.view_count > 0) || draft.roster.length === draft.roster_size) && (
                                <div className="flex split:short:hidden flex-wrap items-center gap-x-1.5 text-[13px] text-(--text-secondary) min-w-0">
                                    {[
                                        draft.subtitle && <span key="subtitle" className="font-semibold text-(--text-primary)">{draft.subtitle}</span>,
                                        draft.credit && <span key="credit">{draft.credit}</span>,
                                        draft.roster.length === draft.roster_size && (
                                            <span key="roster" className="flex items-center gap-1 tabular-nums"><FaUsers className="text-[11px]" /> {draft.roster.length} players</span>
                                        ),
                                        showSocialStats && team.view_count > 0 && (
                                            <span key="views" className="flex items-center gap-1 tabular-nums" title={`${team.view_count} views`}><FaEye className="text-[11px]" /> {team.view_count}</span>
                                        ),
                                    ].filter(Boolean).flatMap((item, i) => i === 0 ? [item] : [<span key={`dot-${i}`} aria-hidden className="text-(--text-tertiary)">·</span>, item])}
                                </div>
                            )}

                            {logoError && (
                                <button
                                    type="button"
                                    onClick={() => setLogoError(null)}
                                    className="block text-left text-[11px] text-(--red) px-2 py-1 rounded-control border border-(--red)/30 bg-(--red)/5 cursor-pointer"
                                >
                                    {logoError}
                                </button>
                            )}

                            {/* PTS breakdown */}
                            <div className="flex items-center gap-x-1.5 gap-y-1 overflow-x-scroll scrollbar-hide">
                                <Plate variant="custom" size="sm" className="text-[12px] lg:text-[13px] font-bold" style={{ backgroundColor: primary, color: getContrastTextColor(primary) }}>
                                    {`${pointsBreakdown.total}${draft.pts_limit != null ? `/${draft.pts_limit}` : ''} PTS`}
                                </Plate>
                                {hasWotcCards && (
                                    <PointsEstimateComparison
                                        estimated={pointsBreakdown.estimatedTotal}
                                        diff={pointsBreakdown.estimatedTotal - pointsBreakdown.total}
                                        className="shrink-0 text-nowrap text-[11px] lg:text-[12px] font-bold text-(--text-secondary)"
                                        diffClassName="text-[10px] lg:text-[11px]"
                                    />
                                )}
                                <div className="hidden @[350px]:flex gap-1.5 items-center text-nowrap">
                                    {([
                                        { label: 'LINEUP', value: pointsBreakdown.lineup, bucket: rosterProgress.buckets.lineup },
                                        { label: 'BENCH', value: pointsBreakdown.bench, bucket: rosterProgress.buckets.bench },
                                        { label: 'ROTATION', value: pointsBreakdown.rotation, bucket: rosterProgress.buckets.rotation },
                                        { label: 'BULLPEN', value: pointsBreakdown.bullpen, bucket: rosterProgress.buckets.bullpen },
                                    ] as const).map(({ label, value, bucket }) => {
                                        const bucketComplete = bucket.filled >= bucket.target;
                                        return (
                                            <Plate
                                                key={label}
                                                variant="custom"
                                                size="sm"
                                                className="text-[10px] lg:text-[11px] font-bold"
                                                style={{ backgroundColor: team.secondary_color, color: getContrastTextColor(team.secondary_color) }}
                                                title={teamMode !== 'complete' ? `${label}: ${bucket.filled}/${bucket.target} slots filled` : undefined}
                                            >
                                                {teamMode !== 'complete' && (
                                                    bucketComplete
                                                        ? <FaCircleCheck className="shrink-0 text-[11px] text-(--success)" />
                                                        : <ProgressRing filled={bucket.filled} target={bucket.target} />
                                                )}
                                                {label} <span className="font-semibold opacity-75">{value}</span>
                                            </Plate>
                                        );
                                    })}
                                </div>
                            </div>
                        </div>
                    </div>
                </div>

                {/* Action toolbar: one filled Sim CTA plus a uniform strip of tinted actions. Sized for a
                    thumb on mobile, wrapping onto a second line rather than shrinking. */}
                {((onToggleStar || onFork || onToggleLike || !readOnly || canSimulate || canFaceoff || adminCanCurate || hasComments) && teamMode === 'complete') && (
                    <div className="flex flex-wrap items-center gap-2 basis-full md:basis-auto shrink-0 self-end split:short:self-center px-4 pb-3.5 split:short:pb-0">

                        {onToggleStar && (
                            <HeaderAction
                                icon={isStarred ? FaStar : FaRegStar}
                                tone={isStarred ? 'starred' : 'neutral'}
                                label={isStarred ? 'Starred' : 'Star'}
                                onClick={onToggleStar}
                                title={isStarred ? `Unstar ${draft.name}` : `Star ${draft.name}`}
                            />
                        )}
                        {onToggleLike && token && showSocialStats && (
                            <HeaderAction
                                icon={team.liked_by_me ? FaHeart : FaRegHeart}
                                tone={team.liked_by_me ? 'liked' : 'neutral'}
                                label={team.liked_by_me ? 'Liked' : 'Like'}
                                count={team.like_count}
                                busy={liking}
                                onClick={async () => {
                                    setLiking(true);
                                    try {
                                        await onToggleLike();
                                    } finally {
                                        setLiking(false);
                                    }
                                }}
                                title={team.liked_by_me ? `Unlike ${draft.name}` : `Like ${draft.name}`}
                            />
                        )}
                        {hasComments && (
                            <HeaderAction
                                icon={FaRegComment}
                                label="Comments"
                                count={commentCount}
                                onClick={() => setShowComments(open => !open)}
                                title={`Comments on ${draft.name}`}
                            />
                        )}
                        {!readOnly && teamMode === 'complete' && (
                            <HeaderAction
                                icon={FaPenToSquare}
                                label="Edit"
                                onClick={() => setEditMode(true)}
                                title={`Edit ${draft.name}`}
                            />
                        )}
                        {onFork && (
                            <HeaderAction
                                icon={FaCodeFork}
                                label="Copy"
                                count={showSocialStats ? team.fork_count : undefined}
                                busy={forking}
                                onClick={async () => {
                                    setForking(true);
                                    try {
                                        // The toast itself is shown by the newly-mounted TeamDetail
                                        // for the forked team, via the `justCopied` prop — this
                                        // instance is about to unmount when onFork() navigates.
                                        await onFork();
                                    } finally {
                                        setForking(false);
                                    }
                                }}
                                title="Make an editable copy of this team"
                            />
                        )}
                        {adminCanCurate && isOfficialTeam && teamMode === 'complete' && (
                            <HeaderAction
                                icon={FaTrash}
                                tone="danger"
                                label="Unpublish"
                                busy={unpublishing}
                                onClick={handleUnpublish}
                                title="Remove this team from its Featured collection"
                            />
                        )}
                        {canPublish && !isOfficialTeam && teamMode === 'complete' && (
                            <HeaderAction
                                icon={FaStar}
                                tone="curate"
                                label="Publish"
                                onClick={() => setShowPublishModal(true)}
                                title="Publish this roster into a Featured collection"
                            />
                        )}

                        {canFaceoff && teamMode === 'complete' && (
                            <HeaderAction
                                icon={FaBaseballBatBall}
                                label="Faceoff"
                                onClick={() => setShowFaceoffModal(true)}
                                title={isMyOwnTeam ? `Play ${draft.name} against another team` : `Play one of your teams against ${draft.name}`}
                            />
                        )}

                        {canSimulate && teamMode === 'complete' && (
                            <>
                                <button
                                    type="button"
                                    onClick={() => setShowPlayModal(true)}
                                    className="flex flex-1 md:flex-none items-center justify-center md:justify-start gap-2 h-10 split:short:h-8 px-4 rounded-control shadow-raised text-[13px] font-bold whitespace-nowrap hover:brightness-110 active:translate-y-px active:shadow-none cursor-pointer transition"
                                    style={{
                                        backgroundColor: draft.primary_color,
                                        color: getContrastTextColor(draft.primary_color),
                                    }}
                                    aria-label={`Play a season with ${draft.name}`}
                                    title="Take over a real club for a full season, or take on a live Team Challenge"
                                >
                                    <FaPlay className="h-3.5 w-3.5 shrink-0" /> Sim
                                </button>
                            </>
                        )}
                    </div>
                )}
                </div>
            </header>

            {stale && (
                <div className="flex items-center gap-2 px-4 py-2 border-b border-(--gold)/30 bg-(--gold)/10 text-[12px] shrink-0">
                    <span className="flex-1 text-(--gold)">This team was updated on another device.</span>
                    {onReload && (
                        <button type="button" onClick={onReload} className="font-bold text-(--gold) underline underline-offset-2 cursor-pointer">
                            Reload
                        </button>
                    )}
                </div>
            )}

            {teamMode !== 'complete' && (
                // Wraps the controls onto a second row (right-aligned) rather than letting the
                // step chips squeeze under them on narrow screens.
                <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 px-2 py-2.5 split:short:py-1.5 shrink-0" style={bannerStyle}>
                    <div className="flex items-center gap-1 min-w-0">
                        <span className={`hidden md:block w-2 h-2 rounded-full shrink-0 ${teamMode === 'drafting' ? 'animate-pulse' : ''}`} style={{ backgroundColor: bannerInk.dot }} />
                        <span className="text-[10px] md:text-[11px] font-bold flex items-center gap-2 min-w-0" style={{ color: bannerInk.fill }}>
                            {teamMode === 'drafting'
                                ? <>
                                    <SetupStepChips
                                        step={setupStep}
                                        onStep={setSetupStep}
                                        settingsDone={draft.roster.length > 0}
                                        color={bannerInk.fill}
                                    />
                                    {guidedActive && (
                                        <span className="hidden md:flex items-center gap-1 px-2 py-1 rounded-control bg-black/20 font-bold tabular-nums whitespace-nowrap" title="Guided Draft round">
                                            <FaCompass className="text-[10px]" />
                                            ROUND {Math.min(draft.roster.length + 1, draft.roster_size)}/{draft.roster_size}
                                        </span>
                                    )}
                                  </>
                                : <>EDITING<span className="hidden md:inline"> — changes are saved automatically</span></>}
                        </span>
                    </div>
                    {/* Fills the dead space between the step chips and the progress/controls on
                        wide screens with a draft pace readout — points left under budget and
                        roughly what that leaves per remaining pick. */}
                    <div className="hidden sm:flex items-center gap-x-1.5 gap-y-0.5 text-[11px] font-bold" style={{ color: bannerInk.fill }}>
                        {/* Guided Draft shows its own round progress and points left, so the banner drops both. */}
                        {teamMode === 'drafting' && setupStep === 'draft' && !guidedActive && runRate && (
                            runRate.remaining < 0 ? (
                                <span className="flex items-center gap-1.5 text-(--field-live)">
                                    <FaGaugeHigh className="text-[12px]" />
                                    {Math.abs(runRate.remaining)} PTS OVER BUDGET
                                </span>
                            ) : (
                                <>
                                    <div className="flex items-center gap-x-1">
                                        <FaGaugeHigh className="opacity-70" />
                                        <span>{runRate.remaining} PTS LEFT</span>
                                    </div>
                                    {runRate.perSlot != null && (
                                        <span className="hidden lg:inline opacity-70 text-[10px] sm:text-[11px] font-semibold">
                                            ~{Math.round(runRate.perSlot).toLocaleString()} PTS/PICK
                                        </span>
                                    )}
                                </>
                            )
                        )}
                    </div>
                    <div className="flex items-center gap-2 shrink-0 ml-auto">
                        {teamMode === 'drafting' && setupStep === 'draft' && !guidedActive && (
                            <div className="flex flex-col gap-0">
                                <div className="flex items-center gap-2">
                                    <div className="w-14 xs:w-20 sm:w-20 md:w-28 h-1.5 rounded-full overflow-hidden" style={{ backgroundColor: bannerInk.track }}>
                                        <div
                                            className="h-full rounded-full transition-all"
                                            style={{ width: `${draft.roster_size > 0 ? Math.min(100, (draft.roster.length / draft.roster_size) * 100) : 0}%`, backgroundColor: bannerInk.fill }}
                                        />
                                    </div>
                                    <span className="text-[11px] font-bold" style={{ color: bannerInk.fill }}>
                                        {draft.roster.length}/{draft.roster_size}
                                    </span>
                                </div>
                                {runRate && (
                                    <span
                                        className="sm:hidden self-end text-[9px] font-bold whitespace-nowrap"
                                        style={{ color: runRate.remaining < 0 ? 'var(--field-live)' : bannerInk.fill }}
                                    >
                                        {runRate.remaining < 0
                                            ? `${Math.abs(runRate.remaining)} PTS OVER BUDGET`
                                            : `${runRate.remaining} PTS LEFT`}
                                    </span>
                                )}
                            </div>
                        )}
                        {token && (setupStep === 'draft' || teamMode === 'editing') && (
                            <>
                                {teamMode === 'editing' && (
                                    <>
                                        {!isMlbTeam && editMode && (
                                            <ModeBannerButton
                                                onClick={() => setShowSettingsModal(true)}
                                                title="Team settings"
                                                tokens={bannerInk}
                                            >
                                                <FaGear /> Settings
                                            </ModeBannerButton>
                                        )}
                                    </>
                                )}
                                {teamMode === 'drafting' && (
                                    <DraftModeBannerToggle
                                        mode={draftMode}
                                        onChange={handleDraftModeChange}
                                        btnClass={bannerInk.btnClass}
                                        // Guided hides the banner's progress / PTS readouts, freeing room for the labels.
                                        alwaysShowLabels={guidedActive}
                                    />
                                )}
                                {lastAutofillStrategy && (
                                    <ModeBannerButton
                                        onClick={handleReshuffle}
                                        disabled={reshuffling}
                                        title="Reshuffle with same strategy"
                                        tokens={bannerInk}
                                    >
                                        <FaShuffle className={reshuffling ? 'animate-spin' : ''} />
                                    </ModeBannerButton>
                                )}
                                <ModeBannerButton
                                    onClick={() => setShowAutofill(true)}
                                    title="Autofill"
                                    tokens={bannerInk}
                                >
                                    <FaWandMagicSparkles className="text-[9px]" /> <span className="hidden sm:inline">Autofill</span>
                                </ModeBannerButton>
                            </>
                        )}
                        {teamMode === 'editing' && (
                            <>
                                <ModeBannerButton
                                    onClick={() => setEditMode(false)}
                                    tokens={bannerInk}
                                >
                                    <FaCircleCheck className="text-[9px]" /> Done
                                </ModeBannerButton>
                            </>
                        )}
                    </div>
                </div>
            )}

            {/* Team Roster Content */}
            <div className={`flex flex-1 ${embedded ? '' : 'split:min-h-0 split:overflow-hidden split:short:flex-none split:short:h-[calc(100dvh-2.5rem)]'}`}>
                {showEditControls && setupStep === 'settings' ? (
                    /* Setup step 1: team settings, edited inline (auto-saved) before drafting */
                    <div className="flex flex-col flex-1 min-w-0 split:min-h-0 split:overflow-y-auto scrollbar-hide">
                        <div className="flex-1">
                            <TeamSettingsForm
                                team={draft}
                                onChange={updates => update(updates)}
                                onArchive={onArchive ? handleArchiveToggle : undefined}
                                archiving={archiving}
                            />
                        </div>
                        {/* Spacer so the last form fields clear the fixed action bar on mobile,
                            where the page (not this panel) is the scroll container. */}
                        <div className="h-20 shrink-0 split:hidden" />
                        <div className="fixed inset-x-0 bottom-0 z-40 split:sticky split:inset-x-auto split:z-auto flex items-center justify-end gap-3 px-4 py-3 border-t border-(--divider) bg-(--background-primary)">
                            {!isTeamSetupValid(draft) && (
                                <span className="text-[11px] text-(--text-tertiary) mr-auto">Resolve the highlighted settings to continue.</span>
                            )}
                            <button
                                type="button"
                                onClick={() => setSetupStep('draft')}
                                disabled={!isTeamSetupValid(draft)}
                                className={buttonClass('primary', 'md')}
                            >
                                Continue to draft <FaArrowRight className="text-[11px]" />
                            </button>
                        </div>
                    </div>
                ) : isSplit && teamMode === 'complete' ? (
                    /* Filled + large screen: FieldView fixed on left, Depth/Draft/Settings tabs on right */
                    <>
                        <div className="flex flex-col shrink-0 overflow-y-auto scrollbar-hide w-96 lg:w-124 xl:w-148 2xl:w-164 3xl:w-184 border-r border-(--divider)" onClick={() => setPendingSlot(null)}>
                            {fieldViewContent}
                        </div>
                        <Tabs.Root
                            defaultValue="depth"
                            className={`flex flex-col flex-1 min-w-0 overflow-x-scroll ${embedded ? '' : 'min-h-0 overflow-hidden'}`}
                        >
                            {!isMlbTeam && (
                                <Tabs.List className="flex px-3 border-b border-(--divider) gap-x-1 py-1 shrink-0 overflow-x-auto scrollbar-hide">
                                    <Tabs.Trigger value="depth"    className={TAB_TRIGGER_CLASS}><FaClipboardList className="inline mr-1" /><span>Depth <span className="hidden sm:inline"> Chart</span></span></Tabs.Trigger>
                                    {rosterFull && <Tabs.Trigger value="lineup"   className={TAB_TRIGGER_CLASS}><FaListOl className="inline mr-1" /> Lineup</Tabs.Trigger>}
                                    <Tabs.Trigger value="draft"    className={TAB_TRIGGER_CLASS}><FaList className="inline mr-1" /> Draft</Tabs.Trigger>
                                    {hasSims && <Tabs.Trigger value="sims" className={TAB_TRIGGER_CLASS}><FaChartLine className="inline mr-1" /> Sims</Tabs.Trigger>}
                                    {hasFaceoffs && <Tabs.Trigger value="faceoffs" className={TAB_TRIGGER_CLASS}><FaBaseballBatBall className="inline mr-1" /> Faceoffs</Tabs.Trigger>}
                                </Tabs.List>
                            )}
                            <Tabs.Content value="depth" className="focus:outline-none flex-1 overflow-y-auto scrollbar-hide" onClick={() => setPendingSlot(null)}>
                                {depthChartContent}
                            </Tabs.Content>
                            {rosterFull && (
                                <Tabs.Content value="lineup" className="focus:outline-none flex-1 overflow-y-auto scrollbar-hide" onClick={() => setPendingSlot(null)}>
                                    {lineupPanelContent}
                                </Tabs.Content>
                            )}
                            {!isMlbTeam && (
                                <Tabs.Content value="draft" className="focus:outline-none flex-1 overflow-y-auto scrollbar-hide">
                                    {draftHistoryContent}
                                </Tabs.Content>
                            )}
                            {hasSims && (
                                <Tabs.Content value="sims" className="focus:outline-none flex-1 overflow-y-auto scrollbar-hide">
                                    {simsContent}
                                </Tabs.Content>
                            )}
                            {hasFaceoffs && (
                                <Tabs.Content value="faceoffs" className="focus:outline-none flex-1 overflow-y-auto scrollbar-hide">
                                    {faceoffsContent}
                                </Tabs.Content>
                            )}
                        </Tabs.Root>
                    </>
                ) : (
                    /* Drafting or small screen: tabbed left panel + DraftPanel on right (large screen) */
                    <>
                        <Tabs.Root
                            defaultValue="field"
                            className="
                                @container
                                flex flex-col shrink-0
                                overflow-y-auto scrollbar-hide
                                w-full split:w-96 lg:w-124 2xl:w-148 3xl:w-190 4xl:w-256
                            "
                        >
                            <Tabs.List className="flex px-3 border-b border-(--divider) gap-x-1 py-1 sticky top-0 z-10 bg-(--background-primary) shrink-0 overflow-x-auto scrollbar-hide">
                                <Tabs.Trigger value="field"    className={TAB_TRIGGER_CLASS}><FaRing className="inline mr-1" /> <span>Field<span className="hidden sm:inline ml-1">View</span></span></Tabs.Trigger>
                                <Tabs.Trigger value="depth"    className={TAB_TRIGGER_CLASS}><FaClipboardList className="inline mr-1" /> <span>Depth<span className="hidden sm:inline ml-1">Chart</span></span></Tabs.Trigger>
                                {rosterFull && <Tabs.Trigger value="lineup"   className={TAB_TRIGGER_CLASS}><FaListOl className="inline mr-1" /> Lineup</Tabs.Trigger>}
                                {!isMlbTeam && <Tabs.Trigger value="draft"    className={TAB_TRIGGER_CLASS}><FaList className="inline mr-1" />Draft</Tabs.Trigger>}
                                {hasSims && <Tabs.Trigger value="sims" className={TAB_TRIGGER_CLASS}><FaChartLine className="inline mr-1" />Sims</Tabs.Trigger>}
                                {hasFaceoffs && <Tabs.Trigger value="faceoffs" className={TAB_TRIGGER_CLASS}><FaBaseballBatBall className="inline mr-1" />Faceoffs</Tabs.Trigger>}
                            </Tabs.List>

                            <Tabs.Content value="field" className="focus:outline-none" onClick={() => setPendingSlot(null)}>
                                {fieldViewContent}
                            </Tabs.Content>

                            <Tabs.Content value="depth" className="focus:outline-none" onClick={() => setPendingSlot(null)}>
                                {depthChartContent}
                                {showEditControls && !isSplit && <div className="h-48" />}
                            </Tabs.Content>

                            {rosterFull && (
                                <Tabs.Content value="lineup" className="focus:outline-none" onClick={() => setPendingSlot(null)}>
                                    {lineupPanelContent}
                                    {showEditControls && !isSplit && <div className="h-48" />}
                                </Tabs.Content>
                            )}

                            {!isMlbTeam && (
                                <Tabs.Content value="draft" className="focus:outline-none">
                                    {draftHistoryContent}
                                    {showEditControls && !isSplit && <div className="h-48" />}
                                </Tabs.Content>
                            )}

                            {hasSims && (
                                <Tabs.Content value="sims" className="focus:outline-none">
                                    {simsContent}
                                    {showEditControls && !isSplit && <div className="h-48" />}
                                </Tabs.Content>
                            )}

                            {hasFaceoffs && (
                                <Tabs.Content value="faceoffs" className="focus:outline-none">
                                    {faceoffsContent}
                                    {showEditControls && !isSplit && <div className="h-48" />}
                                </Tabs.Content>
                            )}
                        </Tabs.Root>

                        {showEditControls && isSplit && (
                            <div className="hidden md:flex flex-col flex-1 min-w-0 min-h-0 border-l border-(--divider)">
                                {draftPanel}
                            </div>
                        )}
                    </>
                )}
            </div>

            {showEditControls && !isSplit && setupStep === 'draft' && (
                <>
                    {/* Search FAB — hidden while the slideover is open, since the slideover's
                        own dismiss button occupies the same corner. The overlay shadow keeps it
                        legible over busy content (same treatment as SlideOver's dismiss button). */}
                    {!pendingSlot && !guidedDocked && (
                        <div className="split:hidden fixed bottom-0 right-0 z-50 w-24 h-24 flex items-center justify-center pointer-events-none">
                            <SearchFrame rounded="rounded-full" className="pointer-events-auto shadow-overlay">
                                <button
                                    type="button"
                                    onClick={() => setPendingSlot({ kind: 'roster' })}
                                    aria-label="Search cards"
                                    className="
                                        w-12 h-12 rounded-full flex items-center justify-center
                                        bg-primary text-primary
                                        cursor-pointer hover:opacity-90 transition-opacity
                                    "
                                >
                                    <FaMagnifyingGlass className="text-[16px]" />
                                </button>
                            </SearchFrame>
                        </div>
                    )}

                    {guidedDocked && (
                        <>
                            {/* Clears the docked strip so the bottom of the field view stays reachable. */}
                            <div className={`${GUIDED_DOCK_HEIGHT_CLASS} shrink-0`} />
                            <div className="split:hidden fixed inset-x-0 md:left-(--side-menu-width) bottom-0 z-40 transition-[left] duration-300 border-t border-(--divider) shadow-sheet pb-[env(safe-area-inset-bottom)] bg-(--background-primary)">
                                {renderGuidedPanel('docked')}
                            </div>
                        </>
                    )}

                    <SlideOver
                        isOpen={pendingSlot !== null}
                        onClose={() => setPendingSlot(null)}
                        handleContent={draftSourceTabs}
                    >
                        <DraftPanel
                            draftSource={draftSource}
                            draftMode={draftMode}
                            onTabChange={handleDraftTabChange}
                            guidedPanel={renderGuidedPanel('full')}
                            allowedSources={allowedSources}
                            pendingLabel={pendingLabel}
                            searchFilters={searchFilters}
                            lockedFilterKeys={lockedFilterKeys}
                            draftedCardIds={draftedCardIds}
                            onCardPicked={handleCardPicked}
                            resetTrigger={draftSearchResetKey}
                            hideSourceTabs
                            actionDisabled={draftActionDisabled}
                        />
                    </SlideOver>
                </>
            )}

            <ToastMessage
                loadingStatus={draftToast ? {
                    message: draftToast.name,
                    subMessage: draftToast.position,
                    icon: <FaCircleCheck />,
                    tone: 'success',
                } : null}
                isExiting={draftToastExiting}
            />

            {/* Confirmation modal: choose which position to assign the picked card */}
            {confirmCard && (
                <Modal
                    size="sm"
                    onClose={() => setConfirmCard(null)}
                    title="Choose a position"
                    subtitle="Where should this card be placed?"
                >
                    {/* Card preview */}
                    <div className="px-4 py-3 border-b border-(--divider)">
                        <CardItemFromCardDatabaseRecord card={confirmCard} />
                    </div>

                    {/* A two-way card picks both its slots */}
                    {confirmTwoWayPlacements ? (
                        <TwoWayPlacementPicker
                            placements={confirmTwoWayPlacements}
                            value={twoWayPlacement}
                            onChange={setTwoWayPlacement}
                            replacedPlayerName={replacedPlayerName}
                            currentPts={pointsBreakdown.total}
                            projectedPts={projectedTotalForTwoWay}
                            ptsLimit={draft.pts_limit}
                            onConfirm={handleConfirmTwoWayPlacement}
                            isConfirming={oneWayPick.loading}
                            error={oneWayPick.error}
                        />
                    ) : (
                    <div className="px-4 py-3 flex flex-col gap-2">
                        {confirmFieldPositions.length > 0 && (
                            <div className="grid grid-cols-2 lg:grid-cols-3 gap-1.5">
                                {confirmFieldPositions.map(renderPositionButton)}
                            </div>
                        )}
                        {confirmRotationPositions.length > 0 && (
                            <>
                                <div className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>Rotation</div>
                                <div className="grid grid-cols-2 lg:grid-cols-3 gap-1.5">
                                    {confirmRotationPositions.map(renderPositionButton)}
                                </div>
                            </>
                        )}
                        {confirmBullpenPositions.length > 0 && (
                            <>
                                <div className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>Bullpen</div>
                                <div className="flex flex-wrap gap-1.5">
                                    {confirmBullpenPositions.map(renderPositionButton)}
                                </div>
                            </>
                        )}
                    </div>
                    )}
                </Modal>
            )}

            {hasComments && (
                <CommentsPanel
                    isOpen={showComments}
                    onClose={() => setShowComments(false)}
                    subtitle={draft.name}
                    subject={{ type: 'team', id: team.team_id }}
                    token={token}
                    viewerId={user?.id}
                    ownerId={team.user_id}
                    isAdmin={isAdmin}
                    onTotalChange={setCommentCount}
                />
            )}
            {showPublishModal && token && (
                <PublishToFeaturedModal
                    token={token}
                    team={draft}
                    onClose={() => setShowPublishModal(false)}
                    onPublished={published => {
                        setShowPublishModal(false);
                        navigate(`/teams/${published.team_id}`);
                    }}
                />
            )}

            {showFaceoffModal && token && (
                <FaceoffModal
                    team={draft}
                    isOwnTeam={isMyOwnTeam}
                    token={token}
                    onBeforeStart={flushPendingSave}
                    onClose={() => setShowFaceoffModal(false)}
                    onStarted={faceoffId => {
                        setShowFaceoffModal(false);
                        navigate(`/teams/faceoffs/${faceoffId}`);
                    }}
                />
            )}

            {/* One entry point for both ways to play — an open takeover or a live challenge. */}
            {showPlayModal && token && (
                <PlayModal
                    teamId={team.team_id}
                    teamName={draft.name || 'Untitled Team'}
                    showdownSet={draft.allowed_sets?.[0] ?? '2000'}
                    // Challenges price two-way cards in full, whatever the team's discount
                    teamPoints={pointsBreakdown.fullPrice}
                    rosterCount={draft.roster.length}
                    hasWotcCards={hasWotcCards}
                    token={token}
                    presetChallenge={challenge}
                    onCancel={() => setShowPlayModal(false)}
                    onStarted={jobId => {
                        setShowPlayModal(false);
                        navigate(`/teams/${team.team_id}/sim/${jobId}`);
                    }}
                    onViewExisting={(jobId, jobTeamId) => {
                        setShowPlayModal(false);
                        navigate(`/teams/${jobTeamId ?? team.team_id}/sim/${jobId}`);
                    }}
                />
            )}

            {showSettingsModal && (
                <Modal
                    title="Team Settings"
                    onClose={closeSettingsModal}
                    size="sm"
                    footer={
                        <>
                            {pendingSettings && settingsChanges.length > 0 && (
                                <ul className="flex flex-col gap-0.5">
                                    {settingsChanges.map(line => (
                                        <li key={line} className="text-[11px] text-(--text-secondary) flex items-start gap-1.5">
                                            <span className="text-(--gold) mt-px shrink-0">→</span>
                                            {line}
                                        </li>
                                    ))}
                                </ul>
                            )}
                            {!settingsValid && (
                                <span className="text-[11px] text-(--red)">Resolve the highlighted settings to apply changes.</span>
                            )}
                            <div className="flex gap-2">
                                <button
                                    type="button"
                                    onClick={() => {
                                        if (pendingSettings) update(pendingSettings);
                                        setPendingSettings(null);
                                        setShowSettingsModal(false);
                                    }}
                                    disabled={!pendingSettings || settingsChanges.length === 0 || !settingsValid}
                                    className={buttonClass('primary', 'md', 'flex-1')}
                                >
                                    Apply changes
                                </button>
                                <button
                                    type="button"
                                    onClick={closeSettingsModal}
                                    className={buttonClass('secondary', 'md')}
                                >
                                    {pendingSettings && settingsChanges.length > 0 ? 'Discard' : 'Close'}
                                </button>
                            </div>
                        </>
                    }
                >
                    <TeamSettingsForm
                        team={settingsDraft}
                        onChange={updates => setPendingSettings(prev => ({ ...(prev ?? {}), ...updates }))}
                        onArchive={onArchive ? handleArchiveToggle : undefined}
                        archiving={archiving}
                    />
                </Modal>
            )}

            {showDraftModeChooser && (
                <DraftModeChooser onChoose={handleDraftStartChoice} onClose={() => setDraftModeChosen(true)} />
            )}

            {showAutofill && (
                <AutofillPanel
                    ptsLimit={draft.pts_limit}
                    bucketSizes={{
                        offense: 9,
                        rotation: draft.num_starters,
                        bench: effectiveBucketMins.bench,
                        bullpen: effectiveBucketMins.bullpen,
                    }}
                    existingPts={{
                        offense: pointsBreakdown.lineup,
                        rotation: pointsBreakdown.rotation,
                        bench: pointsBreakdown.bench,
                        bullpen: pointsBreakdown.bullpen,
                    }}
                    existingPickCount={draft.roster.length}
                    challengeDefenseMins={challenge?.player_filters ? {
                        if: challenge.player_filters.min_team_defense_if as number | undefined,
                        of: challenge.player_filters.min_team_defense_of as number | undefined,
                    } : undefined}
                    onConfirm={generateAutofillPreview}
                    onClose={() => setShowAutofill(false)}
                />
            )}

            {/* Autofill result preview: reshuffle for a different result, or accept to commit
                it to the draft (which then flows through the normal auto-save). */}
            {autofillPreview && previewRosterData && (
                <Modal
                    title="Autofill Preview"
                    subtitle="Reshuffle for a different result, or use this roster as-is."
                    onClose={() => setAutofillPreview(null)}
                    size="md"
                    footer={
                        <div className="flex gap-2">
                            <button
                                type="button"
                                onClick={() => setAutofillPreview(null)}
                                className={buttonClass('secondary', 'md', 'py-2.5!')}
                            >
                                Discard
                            </button>
                            <button
                                type="button"
                                onClick={() => generateAutofillPreview(autofillPreview.strategy)}
                                disabled={reshuffling}
                                className={buttonClass('secondary', 'md', 'py-2.5!')}
                            >
                                <FaShuffle className={reshuffling ? 'animate-spin' : ''} /> Reshuffle
                            </button>
                            <button
                                type="button"
                                onClick={acceptAutofillPreview}
                                disabled={reshuffling}
                                className={buttonClass('primary', 'md', 'flex-1 py-2.5!')}
                            >
                                <FaCircleCheck className="text-[11px]" /> Use this roster
                            </button>
                        </div>
                    }
                >
                    {/* Field Value */}
                    <FieldView
                        lineup={previewLineup}
                        cardMap={cardMap}
                        onSlotClick={() => {}}
                        readOnly
                        rosterData={previewRosterData}
                        isLoadingCards={isLoadingCards}
                        showTotalPoints={true}
                    />
                </Modal>
            )}

            {/* Drop confirmation: remove a drafted player, with the PTS effect spelled out. */}
            {dropCandidate && dropPointsEffect && (
                <Modal
                    title="Drop player"
                    subtitle="This removes the player from your roster and any lineup or rotation slot."
                    onClose={() => setDropCandidate(null)}
                    size="sm"
                    footer={
                        <div className="flex gap-2">
                            <button
                                type="button"
                                onClick={() => setDropCandidate(null)}
                                className={buttonClass('secondary', 'md', 'flex-1 py-2.5!')}
                            >
                                Cancel
                            </button>
                            <button
                                type="button"
                                onClick={() => handleDropCard(dropCandidate)}
                                className={buttonClass('danger', 'md', 'flex-1 py-2.5!')}
                            >
                                <FaTrash className="text-[11px]" /> Drop
                            </button>
                        </div>
                    }
                >
                    <div className="flex flex-col gap-3 p-3">
                        <CardItemCompactFromCardDatabaseRecord
                            card={cardMap[dropCandidate.card_id] ?? undefined}
                            isLoading={!(dropCandidate.card_id in cardMap)}
                            fieldPosition={dropCandidate.roster_position}
                            ptsCost={cardMap[dropCandidate.card_id] ? rosterSlotCost(draft, dropCandidate, cardMap[dropCandidate.card_id]!.points) : undefined}
                        />
                        <div className="flex items-center justify-between text-[12px] px-3 py-2 ">
                            <span className="font-semibold text-(--text-secondary)">Team PTS</span>
                            <span className="tabular-nums font-bold text-(--text-primary)">
                                {dropPointsEffect.current}
                                <span className="mx-1.5 text-(--text-tertiary)">→</span>
                                {dropPointsEffect.projected}
                                <span className="ml-2 text-(--red)">−{dropPointsEffect.removed}</span>
                            </span>
                        </div>
                    </div>
                </Modal>
            )}
        </div>
    );
}

const TAB_TRIGGER_CLASS = radixTabTriggerClass();

type DraftPanelProps = {
    draftSource: CardSourceType;
    draftMode: DraftMode;
    /** A source key (BOT/WOTC/...) or GUIDED_TAB. */
    onTabChange: (value: string) => void;
    /** Rendered under the Guided tab, next to the source tabs. */
    guidedPanel: React.ReactNode;
    allowedSources: readonly { key: CardSourceType; label: string }[];
    pendingLabel: string | null;
    searchFilters: Partial<FilterSelections>;
    /** Keys within `searchFilters` the drafter can't clear (team-settings restrictions). */
    lockedFilterKeys: string[];
    draftedCardIds: string[];
    onCardPicked: (card: CardDatabaseRecord) => void;
    /** When true, hides the internal Bot/WOTC/WBC tab list — used when the tabs are
     *  rendered elsewhere (e.g. the SlideOver header) while source is controlled externally. */
    hideSourceTabs?: boolean;
    /** Clears the pending slot — shown as an X on the "Filling" badge. */
    onDismissPending?: () => void;
    /** Forwarded to ShowdownCardSearch — bump to clear search text/filters after a pick completes. */
    resetTrigger?: unknown;
    /** "Fits my roster" switch state, or null to hide it (e.g. no points budget on this team).
     *  Omitted entirely when `hideSourceTabs` is set — the caller renders it in its own header. */
    fitsRosterToggle?: { enabled: boolean; onToggle: () => void } | null;
    /** Greys out the draft/select action (grid button, sidebar and modal "Draft" button) — set
     *  while the last pick is still being saved, to prevent rapid-fire drafting. */
    actionDisabled?: boolean;
};

const DraftPanel = memo(function DraftPanel({ draftSource, draftMode, onTabChange, guidedPanel, allowedSources, pendingLabel, searchFilters, lockedFilterKeys, draftedCardIds, onCardPicked, hideSourceTabs = false, onDismissPending, resetTrigger, fitsRosterToggle, actionDisabled = false }: DraftPanelProps) {
    const isGuided = draftMode === 'guided';
    return (
        <Tabs.Root
            value={isGuided ? GUIDED_TAB : draftSource}
            onValueChange={onTabChange}
            className="flex flex-col gap-0 h-full min-h-0"
        >
            {!hideSourceTabs && (
                <Tabs.List className="flex items-center px-3 border-b border-(--divider) gap-x-1 py-1 shrink-0 overflow-x-auto scrollbar-hide">
                    {allowedSources.map(s => (
                        <Tabs.Trigger key={s.key} value={s.key} className={TAB_TRIGGER_CLASS}>
                            {s.key === 'BOT' && <FaRobot className="inline-block" />}
                            {s.key === 'WOTC' && <FaHatWizard className="inline-block" />}
                            {s.key === 'WBC' && <FaBaseball className="inline-block" />}
                            {s.label}
                        </Tabs.Trigger>
                    ))}
                    <Tabs.Trigger value={GUIDED_TAB} className={TAB_TRIGGER_CLASS}>
                        <FaCompass className="inline-block" />
                        Guided
                        <NewBadge />
                    </Tabs.Trigger>
                    <div className="ml-auto flex items-center gap-2 shrink-0">
                        {fitsRosterToggle && !isGuided && (
                            <FitsMyRosterToggle enabled={fitsRosterToggle.enabled} onToggle={fitsRosterToggle.onToggle} />
                        )}
                        {pendingLabel && !isGuided && (
                            <PendingFillPill label={pendingLabel} onDismiss={onDismissPending} />
                        )}
                    </div>
                </Tabs.List>
            )}
            {allowedSources.map(s => (
                <Tabs.Content key={s.key} value={s.key} className="flex-1 min-h-0 flex flex-col focus:outline-none">
                    <ShowdownCardSearch
                        source={s.key}
                        compact={true}
                        disableLocalStorage={true}
                        verticalOffset="36"
                        defaultFilters={searchFilters}
                        lockedFilters={lockedFilterKeys}
                        excludeIds={draftedCardIds}
                        resetTrigger={resetTrigger}
                        includeTwoWayCards={s.key === CardSource.BOT}
                        // "Fits my roster" lets a two-way card through when one side fits the budget
                        priceTwoWayBySide
                        actionButton={{
                            icon: <FaPlus />,
                            label: 'Select',
                            emphasis: 'primary',
                            onClick: onCardPicked,
                            disabled: actionDisabled,
                        }}
                    />
                </Tabs.Content>
            ))}
            <Tabs.Content value={GUIDED_TAB} className="flex-1 min-h-0 flex flex-col focus:outline-none">
                {guidedPanel}
            </Tabs.Content>
        </Tabs.Root>
    );
});

/** The two-step "Team Settings → Drafting" indicator shown in the drafting banner. Both steps
 *  are always clickable — the marks (check / number) are just progress hints. */
function SetupStepChips({ step, onStep, settingsDone, color }: {
    step: 'settings' | 'draft';
    onStep: (s: 'settings' | 'draft') => void;
    settingsDone: boolean;
    color: string;
}) {
    const chip = (id: 'settings' | 'draft', label: string, trailing: string | null, done: boolean) => (
        <button
            type="button"
            onClick={() => onStep(id)}
            className={`flex items-center gap-1 px-1 py-1 rounded-control cursor-pointer transition-opacity ${step === id ? 'bg-black/20' : 'opacity-65 hover:opacity-100'}`}
            style={{ color }}
        >
            <span className="w-4 h-4 rounded-full border flex items-center justify-center text-[8px] shrink-0" style={{ borderColor: color }}>
                {done ? <FaCircleCheck /> : id === 'settings' ? '1' : '2'}
            </span>
            <span className="inline">{label}</span>
            {trailing && <span className="font-bold tabular-nums">{trailing}</span>}
        </button>
    );
    return (
        <span className="flex items-center gap-0.5">
            {chip('settings', 'Settings', null, settingsDone)}
            <FaArrowRight className="text-[9px] opacity-40 shrink-0" style={{ color }} />
            {chip('draft', 'Drafting', null, false)}
        </span>
    );
}

function PositionButton({ label, onClick, currentPts, projectedPts, overLimit, replacingName }: {
    label: string;
    onClick: () => void;
    currentPts?: number;
    projectedPts?: number;
    overLimit?: boolean;
    /** When set, this pick replaces an existing player — shown under the label. */
    replacingName?: string | null;
}) {
    return (
        <button
            type="button"
            onClick={onClick}
            className="flex flex-col items-center justify-between gap-0.5 px-3 py-2 rounded-control text-[12px] font-bold
                bg-(--background-secondary) border border-(--divider)
                text-(--text-primary) hover:border-(--rule-strong)
                transition-colors cursor-pointer"
        >
            {label}
            {replacingName && (
                <span className="text-[9px] font-semibold text-(--text-tertiary) normal-case">
                    Replaces {replacingName}
                </span>
            )}
            {currentPts != null && projectedPts != null && (
                <span className={`text-[10px] font-semibold tabular-nums ${overLimit ? 'text-(--red)' : 'text-(--text-tertiary)'}`}>
                    {currentPts} → {projectedPts}
                </span>
            )}
        </button>
    );
}

/** Placeholder shaped like the team page (title row, then the field and roster) while a team opens. */
export function TeamDetailSkeleton() {
    return (
        <div aria-label="Loading team" className="flex flex-col gap-4 p-4 animate-pulse">
            <div className="flex items-center gap-3">
                <div className="h-4 w-4 rounded-plate bg-(--background-tertiary)" />
                <div className="h-8 w-56 rounded-plate bg-(--background-tertiary)" />
                <div className="h-5 w-16 rounded-plate bg-(--background-tertiary)" />
            </div>
            <div className="grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] gap-4">
                <div className="aspect-703/369 rounded-card bg-(--background-tertiary)" />
                <div className="flex flex-col gap-1.5">
                    {Array.from({ length: 9 }, (_, i) => <div key={i} className="h-12 rounded-card bg-(--background-tertiary)" />)}
                </div>
            </div>
        </div>
    );
}
