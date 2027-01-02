import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { FaBookmark, FaHandPointer, FaListOl, FaMagnifyingGlass, FaRegBookmark, FaSpinner, FaTableCells } from 'react-icons/fa6';
import ShowdownCardSearch, { type FilterSelections } from '../../cards/ShowdownCardSearch';
import { SlideOver } from '../../shared/SlideOver';
import { Tabs } from '../../shared/Tabs';
import { DraftPositionModal, type DraftPositionOption } from '../../team_builder/DraftPositionModal';
import { type PendingSlot, getSearchFiltersForSlot, pendingSlotHighlight, pendingSlotLabel } from '../../team_builder/draftSlot';
import { PendingSlotChip } from '../../team_builder/PendingSlotChip';
import type { CardDatabaseRecord } from '../../../api/card_db/cardDatabase';
import { makeDraftPick, moveRosterPlayer, setSlotCpuControl, type League } from '../../../api/leagues';
import { rosterCardId, type RosterMove } from '../../../domain/roster';
import { useResumeStalledDraft } from '../../../hooks/useResumeStalledDraft';
import { useLeagueDraft } from '../../../hooks/useLeagueDraft';
import { useCardMap } from '../../../hooks/useCardMap';
import { useDraftQueue } from '../../../hooks/useDraftQueue';
import { useMediaQuery } from '../../../hooks/useMediaQuery';
import { POOL_SOURCE_LABEL, errorMessage, leaguePoolSources } from '../leagueUi';
import { InlineError } from '../../shared/InlineError';
import { SoftNotice } from '../../shared/SoftNotice';
import { buttonClass } from '../../shared/buttonStyles';
import { DraftBoard, DraftBoardSkeleton } from './DraftBoard';
import { DraftClock, DraftClockSkeleton, DraftPickStrip, DraftPickStripSkeleton, DraftTopBar } from './DraftHeader';
import { DraftHistory } from './DraftHistory';
import { DraftQueuePanel } from './DraftQueuePanel';
import { DraftTeamBanner, DraftTeamBannerSkeleton } from './DraftTeamBanner';
import { DraftTeamPanel } from './DraftTeamPanel';
import { StepAwayButton } from './StepAwayButton';
import { cardPoolFilters, draftView, legalDraftSlots, pickCardRef, rosterPoints } from './draftView';

// The pool leads with the best cards, not a release's card-number order
const POOL_DEFAULT_SORT = { sort_by: 'points', sort_direction: 'desc' };
const CONTENT_CLASS = 'flex-1 w-full max-w-450 mx-auto flex flex-col gap-3';
// No vertical padding on the content: the tabs sit right under the phone's team banner, and desktop's team column
// runs flush top to bottom.
// Side gutter, applied per element so the team's field view can run to the screen edge
const GUTTER_CLASS = 'px-4 sm:px-6';
// The tabs and pool run edge to edge. The search has its own 12px inset, which the queue, picks and board match.
const LIST_GUTTER_CLASS = 'px-3';

// One "picks" view everywhere: the grid on desktop (it needs the width), the newest-first list on phones.
// Phones keep the teams in a sheet opened from a banner above the tabs rather than a tab.
type MainTab = 'pool' | 'queue' | 'board';
type MobileTab = 'pool' | 'queue' | 'picks';

type Props = {
    league: League;
    seasonNumber: number;
    token: string;
    /** The teams I manage. Empty for a spectator. */
    mySlotIds: string[];
    isCommissioner: boolean;
    /** Title the page puts at the start of the top bar, ahead of the draft status. */
    topBarLeading: ReactNode;
    /** At the end of the top bar, before the X. */
    topBarActions?: ReactNode;
    onClose: () => void;
    onOpenBigBoard: () => void;
    /** The draft just finished, or was cancelled - the league page catches up. */
    onComplete: () => void;
};

/**
 * The live draft: the top bar (who's on the clock, actions) and a strip of past / upcoming picks
 * over the room. On desktop the
 * main 2/3 toggles Player Pool / Draft Board with the drafter's team pinned beside it, so a slot
 * clicked on the team filters the pool right next to it. On phones Pool / Queue / Picks are tabs,
 * with picks as a list since the grid is too wide for a phone, and the teams slide up in a sheet
 * from a banner pinned above the tabs so they can be checked without leaving the pool.
 */
export function LeagueDraftRoom({ league, seasonNumber, token, mySlotIds, isCommissioner, topBarLeading, topBarActions, onClose, onOpenBigBoard, onComplete }: Props) {
    const isDesktop = useMediaQuery('(min-width: 768px)');
    const [mobileTab, setMobileTab] = useState<MobileTab>('pool');
    const [isTeamSheetOpen, setIsTeamSheetOpen] = useState(false);
    const [mainTab, setMainTab] = useState<MainTab>('pool');
    const [confirmCard, setConfirmCard] = useState<CardDatabaseRecord | null>(null);
    // The empty slot the drafter clicked, and the team of theirs it's on
    const [clickedSlot, setClickedSlot] = useState<{ teamSlotId: string | null; slot: PendingSlot } | null>(null);
    // The roster position being drafted into (or 'auto' / 'any' for an auto-pick / unslotted pick)
    const [picking, setPicking] = useState<string | null>(null);
    const [pickError, setPickError] = useState<string | null>(null);
    const [stuckReason, setStuckReason] = useState<string | null>(null);
    const [isLive, setIsLive] = useState(true);
    const [savingCpu, setSavingCpu] = useState(false);

    const { data, setData, error, refresh } = useLeagueDraft(token, league.league_id, seasonNumber, isLive);
    const draft = data?.draft ?? null;
    const view = useMemo(() => (draft ? draftView(draft, mySlotIds, league.showdown_set) : null), [draft, mySlotIds, league.showdown_set]);
    const isMember = mySlotIds.length > 0;
    const activeSlotId = view?.activeSlotId ?? null;
    // Narrows the player pool to cards that fit it, until another of my teams is up
    const pendingSlot = clickedSlot && clickedSlot.teamSlotId === activeSlotId ? clickedSlot.slot : null;
    const pickSlots = useMemo(
        () => (draft?.picks ?? []).map(pick => pickCardRef(pick, league.settings)),
        [draft?.picks, league.settings],
    );
    const { cardMap, loading: cardsLoading } = useCardMap(pickSlots, token);
    // Only members can restart it
    useResumeStalledDraft(token, league.league_id, seasonNumber, isMember && view?.isCpuUp ? draft?.next_pick ?? null : null, setData, setStuckReason);
    // With one card per player, a pick takes the rest of that player's cards too
    const takenPlayerIds = useMemo(
        () => (league.settings.one_card_per_player ? (draft?.picks ?? []).flatMap(pick => pick.bref_id ?? []) : []),
        [draft?.picks, league.settings.one_card_per_player],
    );
    const isTaken = useMemo(() => {
        const draftedIds = new Set(view?.draftedIds);
        const players = new Set(takenPlayerIds);
        return (card: CardDatabaseRecord) => draftedIds.has(card.id) || draftedIds.has(card.card_id) || (!!card.bref_id && players.has(card.bref_id));
    }, [view?.draftedIds, takenPlayerIds]);
    const queue = useDraftQueue(league.league_id, seasonNumber, isTaken);

    // Stop refreshing once the draft is done, and hand off to season setup
    const isComplete = !!view?.isComplete;
    useEffect(() => {
        if (!isComplete) return;
        setIsLive(false);
        // Nothing left to draft - lead with the results
        setMainTab('board');
        setMobileTab('picks');
        onComplete();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [isComplete]);

    // A board that loaded before but can't now was probably cancelled - the league page knows
    const isBoardGone = !!error && !!draft;
    useEffect(() => {
        if (isBoardGone) onComplete();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [isBoardGone]);

    // A pool that mixes sources is searched one at a time
    const poolSources = leaguePoolSources(league.settings);
    const [searchedSource, setSearchedSource] = useState(poolSources[0]);
    const poolSource = poolSources.includes(searchedSource) ? searchedSource : poolSources[0];

    // Polling hands over a new `league` each time, so the filters are keyed on what's in them
    const leagueFiltersKey = JSON.stringify(cardPoolFilters(league, poolSource));
    const leagueFilters = useMemo<Partial<FilterSelections>>(() => JSON.parse(leagueFiltersKey), [leagueFiltersKey]);
    const lockedFilters = useMemo(() => Object.keys(leagueFilters).filter(key => leagueFilters[key as keyof FilterSelections]?.toString()), [leagueFilters]);
    const poolFilters = useMemo<Partial<FilterSelections>>(
        () => ({ ...leagueFilters, ...getSearchFiltersForSlot(pendingSlot) }),
        [leagueFilters, pendingSlot],
    );

    /** A click on an empty slot of my active team: open the player pool filtered to what fits it. */
    function fillSlot(slot: PendingSlot) {
        setClickedSlot({ teamSlotId: activeSlotId, slot });
        setMainTab('pool');
        setMobileTab('pool');
        setIsTeamSheetOpen(false);
    }

    /** Draft `releaseCardId` into `rosterPosition` (null: the first open spot it fits), or
     *  auto-pick when `releaseCardId` is null. */
    async function pick(releaseCardId: string | null, rosterPosition: string | null = null) {
        setPicking(releaseCardId ? rosterPosition ?? 'any' : 'auto');
        setPickError(null);
        try {
            setData(await makeDraftPick(token, league.league_id, seasonNumber, releaseCardId, rosterPosition));
            setConfirmCard(null);
            setClickedSlot(null);
        } catch (err) {
            setPickError(errorMessage(err));
            // A 409 means the board moved - the Realtime ping for that pick brings it up to date
        } finally {
            setPicking(null);
        }
    }

    /** Hand one of my teams' picks to the CPU, or take them back. */
    async function setCpuPicking(slotId: string, enabled: boolean) {
        setSavingCpu(true);
        setPickError(null);
        try {
            await setSlotCpuControl(token, league.league_id, slotId, enabled);
            await refresh();
        } catch (err) {
            setPickError(errorMessage(err));
        } finally {
            setSavingCpu(false);
        }
    }

    /** From the teams sheet, which closes to show the notice with Take over (or what went wrong). */
    async function stepAway(slotId: string) {
        await setCpuPicking(slotId, true);
        setIsTeamSheetOpen(false);
    }

    /** Move one of my players to another spot (or swap two) - allowed whoever is on the clock. */
    async function movePlayer(move: RosterMove) {
        setData(await moveRosterPlayer(token, league.league_id, seasonNumber, move));
    }

    if (!draft || !view) {
        return (
            <>
                <DraftTopBar leading={topBarLeading} actions={topBarActions} onClose={onClose}>{!error && <DraftClockSkeleton />}</DraftTopBar>
                {!error && <DraftPickStripSkeleton />}
                {!error && !isDesktop && <DraftTeamBannerSkeleton />}
                <div className={CONTENT_CLASS}>
                    <div className={`${GUTTER_CLASS} py-3`}>
                        {error ? <InlineError size="md">{error}</InlineError> : <DraftBoardSkeleton />}
                    </div>
                </div>
            </>
        );
    }

    // Where the card picked from the pool can go, with its points impact - the clicked slot first
    const myRoster = activeSlotId ? draft.my_rosters[activeSlotId] ?? null : null;
    const myPicks = draft.picks.filter(pick => pick.slot_id === activeSlotId);
    const currentPts = rosterPoints(myPicks);
    const { activePosition, activeRole } = pendingSlotHighlight(pendingSlot);
    const targetPosition = activePosition ?? activeRole;
    const confirmOptions: DraftPositionOption[] = confirmCard && myRoster
        ? legalDraftSlots(confirmCard, myRoster, league.settings)
            .sort((a, b) => Number(b === targetPosition) - Number(a === targetPosition))
            .map(position => {
            const projected = rosterPoints([...myPicks, { ...confirmCard, roster_position: position }]);
            return {
                position,
                currentPts,
                projectedPts: projected,
                overLimit: !!league.settings.pts_cap && projected > league.settings.pts_cap,
            };
        })
        : [];

    const canPick = view.isMyTurn && !view.isComplete && picking === null;
    const fitsRoster = (card: CardDatabaseRecord) => !!myRoster && legalDraftSlots(card, myRoster, league.settings).length > 0;
    // Spectators (not in the league) and finished drafts have nothing to queue
    const showQueue = isMember && !view.isComplete;
    const queueIsPrimary = showQueue && !view.isMyTurn;
    const queueTabLabel = queue.queue.length ? `Queue ${queue.queue.length}` : 'Queue';
    const queuePanel = (
        <div className={`pt-4 ${LIST_GUTTER_CLASS}`}>
            <DraftQueuePanel
                queue={queue.queue}
                onMove={queue.move}
                onRemove={queue.remove}
                onDraft={setConfirmCard}
                canDraft={canPick}
                fitsRoster={fitsRoster}
            />
        </div>
    );

    const poolPanel = (
        <div className="min-h-[60vh] overflow-hidden">
            {poolSources.length > 1 && (
                <Tabs tabs={poolSources.map(source => ({ id: source, label: POOL_SOURCE_LABEL[source] }))} value={poolSource} onChange={setSearchedSource} size="sm" />
            )}
            <ShowdownCardSearch
                key={poolSource}
                source={poolSource}
                defaultFilters={poolFilters}
                lockedFilters={lockedFilters}
                defaultSort={POOL_DEFAULT_SORT}
                excludeIds={view.draftedIds}
                excludePlayerIds={takenPlayerIds}
                disableLocalStorage
                enableThumbnailView
                compact
                toolbarSlot={pendingSlot && (
                    <PendingSlotChip label={pendingSlotLabel(pendingSlot)!} onDismiss={() => setClickedSlot(null)} />
                )}
                // One main action per card: Draft while I'm up, otherwise Queue (spectators keep the disabled Draft)
                actionButton={queueIsPrimary ? undefined : {
                    icon: <FaHandPointer />,
                    label: 'Draft',
                    variant: 'prominent',
                    onClick: card => setConfirmCard(card),
                    disabled: !canPick,
                    disabledLabel: view.isComplete ? 'The draft is over' : !view.isMyTurn ? 'Not your pick' : undefined,
                }}
                secondaryAction={queueIsPrimary ? card => {
                    const isQueued = queue.isQueued(card.id);
                    return {
                        icon: isQueued ? <FaBookmark /> : <FaRegBookmark />,
                        label: isQueued ? 'Queued' : 'Queue',
                        variant: 'prominent',
                        tone: isQueued ? 'gold' : 'secondary',
                        onClick: () => queue.toggle(card),
                    };
                } : undefined}
            />
        </div>
    );

    const teamPanel = (
        <div className="pt-4">
            <DraftTeamPanel
                headerClassName={GUTTER_CLASS}
                draft={draft}
                view={view}
                settings={league.settings}
                cards={cardMap}
                isLoadingCards={cardsLoading}
                pendingSlot={pendingSlot}
                onFillSlot={view.isComplete ? undefined : fillSlot}
                onMove={isMember ? movePlayer : undefined}
            />
        </div>
    );

    const draftBoardPanel = (
        <div className={`min-h-[60vh] overflow-hidden ${LIST_GUTTER_CLASS}`}>
            <DraftBoard draft={draft} view={view} cards={cardMap} />
        </div>
    );

    return (
        <>
            <DraftTopBar leading={topBarLeading} actions={topBarActions} onClose={onClose}>
                <DraftClock
                    draft={draft}
                    view={view}
                    isCommissioner={isCommissioner}
                    autoPicking={picking === 'auto'}
                    onAutoPick={() => pick(null)}
                    onHandToCpu={activeSlotId ? () => setCpuPicking(activeSlotId, true) : undefined}
                    handingToCpu={savingCpu}
                    onOpenBigBoard={onOpenBigBoard}
                />
            </DraftTopBar>
            <DraftPickStrip draft={draft} view={view} />
            {!isDesktop && (
                <DraftTeamBanner
                    draft={draft}
                    view={view}
                    settings={league.settings}
                    isOpen={isTeamSheetOpen}
                    onClick={() => setIsTeamSheetOpen(true)}
                />
            )}
            <div className={CONTENT_CLASS}>
                {pickError && !confirmCard && <div className={`${GUTTER_CLASS} pt-3`}><InlineError size="md">{pickError}</InlineError></div>}

                {stuckReason && (
                    <div className={`${GUTTER_CLASS} pt-3`}>
                        <InlineError size="md">
                            {`The draft is stuck. ${stuckReason} ${isCommissioner ? 'You can cancel the draft from the league page.' : 'The commissioner can cancel the draft from the league page.'}`}
                        </InlineError>
                    </div>
                )}

                {!view.isComplete && view.myCpuTeams.map(team => (
                    <div key={team.slot_id} className={`${GUTTER_CLASS} pt-3`}>
                        <SoftNotice>
                            <div className="flex items-center justify-between gap-3">
                                <span>The CPU is making {mySlotIds.length > 1 ? `${team.name}'s` : 'your'} picks. It goes by its own judgment, not your queue.</span>
                                <button type="button" onClick={() => setCpuPicking(team.slot_id, false)} disabled={savingCpu} className={buttonClass('primary', 'sm', 'shrink-0')}>
                                    {savingCpu && <FaSpinner className="animate-spin" />} Take over
                                </button>
                            </div>
                        </SoftNotice>
                    </div>
                ))}

                {isDesktop ? (
                    <div className="grid grid-cols-3 items-start">
                        <div className={`col-span-2 flex flex-col min-w-0 gap-x-2 ${mainTab === 'board' ? 'gap-y-4' : ''}`}>
                            <Tabs<MainTab>
                                tabs={[
                                    { id: 'pool', label: 'Player Pool', icon: <FaMagnifyingGlass /> },
                                    ...(showQueue ? [{ id: 'queue' as const, label: queueTabLabel, icon: <FaBookmark /> }] : []),
                                    { id: 'board', label: 'Draft Board', icon: <FaTableCells /> },
                                ]}
                                value={mainTab}
                                onChange={setMainTab}
                                fullWidth
                                size="sm"
                            />
                            {mainTab === 'pool' ? poolPanel
                                : mainTab === 'queue' && showQueue ? queuePanel
                                : draftBoardPanel}
                        </div>
                        {/* Pinned while the pool / board scrolls, so the team stays in view beside the search.
                            Its own surface + divider sets it apart from the main column; full viewport height so the panel doesn't end mid-page. */}
                        <div className="sticky top-14 h-[calc(100dvh-3.5rem)] overflow-y-auto scrollbar-hide min-w-0 border-l border-(--divider) bg-(--background-secondary)">
                            {teamPanel}
                        </div>
                    </div>
                ) : (
                    <div className="flex flex-col gap-x-3">
                        <Tabs<MobileTab>
                            tabs={[
                                { id: 'pool', label: 'Pool', icon: <FaMagnifyingGlass /> },
                                ...(showQueue ? [{ id: 'queue' as const, label: queueTabLabel, icon: <FaBookmark /> }] : []),
                                { id: 'picks', label: 'Picks', icon: <FaListOl /> },
                            ]}
                            value={mobileTab}
                            onChange={setMobileTab}
                            fullWidth
                        />
                        {mobileTab === 'pool' ? poolPanel
                            : mobileTab === 'queue' && showQueue ? queuePanel
                            : <div className={LIST_GUTTER_CLASS}><DraftHistory draft={draft} view={view} /></div>}
                        <SlideOver isOpen={isTeamSheetOpen} onClose={() => setIsTeamSheetOpen(false)}>
                            <div className="pb-24">
                                {activeSlotId && !view.isComplete && !view.isCpuPickingForMe && (
                                    <div className={`flex items-center justify-between gap-3 pt-4 ${GUTTER_CLASS}`}>
                                        <span className="text-[12px] text-(--text-secondary)">
                                            Need a break? The CPU can make {mySlotIds.length > 1 ? `${view.teamsBySlot.get(activeSlotId)?.name}'s` : 'your'} picks.
                                        </span>
                                        <StepAwayButton onClick={() => stepAway(activeSlotId)} isSaving={savingCpu} disabled={picking === 'auto'} className="shrink-0" />
                                    </div>
                                )}
                                {teamPanel}
                            </div>
                        </SlideOver>
                    </div>
                )}

                {confirmCard && (
                    <DraftPositionModal
                        card={confirmCard}
                        options={confirmOptions}
                        onSelect={position => pick(rosterCardId(confirmCard), position)}
                        onClose={() => { setConfirmCard(null); setPickError(null); }}
                        savingPosition={picking}
                        disabled={!view.isMyTurn}
                    >
                        {!view.isMyTurn ? (
                            <p className="text-[12px] text-(--text-secondary)">It's no longer your pick.</p>
                        ) : confirmOptions.length === 0 && (
                            // Nothing fits - the server only allows this when no card left in the pool fits either
                            <div className="flex flex-col items-start gap-2">
                                <p className="text-[12px] text-(--text-secondary)">No open spot on your roster fits this card. If nothing left in the pool fits either, it can be drafted out of position.</p>
                                <button type="button" onClick={() => pick(rosterCardId(confirmCard))} disabled={picking !== null} className={buttonClass('primary', 'sm')}>
                                    {picking === 'any' ? <FaSpinner className="animate-spin" /> : <FaHandPointer />}
                                    Draft anyway
                                </button>
                            </div>
                        )}
                        {pickError && <InlineError size="md">{pickError}</InlineError>}
                    </DraftPositionModal>
                )}
            </div>
        </>
    );
}
