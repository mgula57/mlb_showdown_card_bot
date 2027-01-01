import { useEffect, useState } from 'react';
import { FaChartSimple, FaClockRotateLeft, FaListOl, FaUsers, FaCalendarDays, FaArrowRightToBracket, FaPalette, FaRightToBracket } from 'react-icons/fa6';
import BackButton from '../shared/BackButton';
import { Tabs, type TabItem } from '../shared/Tabs';
import { fetchLeague, type LeagueState } from '../../api/leagues';
import { useLeagueRecaps } from '../../hooks/useLeagueRecaps';
import { usePostseasonReplay } from '../../hooks/usePostseasonReplay';
import { usePolling } from '../../hooks/usePolling';
import { leagueInSeason } from './ruleHelpers';
import { currentRound } from '../team_builder/sim/postseasonProgress';
import { PostseasonReplayModal } from '../team_builder/sim/PostseasonReplayModal';
import { LEAGUE_PAGE_CLASS, SEASON_STATUS_LABEL, hasLeagueLook, isDraftLeague, waitingLabel } from './leagueUi';
import { Heading } from '../shared/Heading';
import { InlineError } from '../shared/InlineError';
import { buttonClass } from '../shared/buttonStyles';
import { EditLookModal } from './EditLookModal';
import { JoinLeaguePanel } from './JoinLeaguePanel';
import { LeagueColorRule, LeagueMark } from './LeagueLook';
import { LeagueMembersTab } from './LeagueMembersTab';
import { LeagueHistoryTab } from './LeagueHistoryTab';
import { LeagueDraftScreen } from './draft/LeagueDraftScreen';
import { LeagueRecapModal } from './season/LeagueRecapModal';
import { LeagueSeasonTab } from './season/LeagueSeasonTab';
import { LeaguePlayerPage } from './reports/LeaguePlayerPage';
import { LeagueTeamReportTab } from './reports/LeagueTeamReportTab';
import { ReportSkeleton } from './reports/ReportSkeleton';

const POLL_MS = 10000;

export type LeagueTab = 'members' | 'season' | 'report' | 'history';

type Props = {
    leagueId: string;
    /** Tab from the URL, or null for the default for the league's current status. */
    tab: LeagueTab | null;
    /** A past season opened from History (`/leagues/:id/seasons/:n`). */
    pastSeasonNumber: number | null;
    /** One card's page (`/leagues/:id/players/:card`). */
    cardId: string | null;
    /** What's open inside the tab, from the rest of the URL. */
    tabPath: string[];
    /** The full-screen draft room is open (`/leagues/:id/draft`). */
    isDraftOpen: boolean;
    token: string;
    userId?: string;
    onNavigate: (path: string, replace?: boolean) => void;
    onLeavePlayer: () => void;
    onBack: () => void;
};

/** One league: header, then Season / Team report / History / Members tabs (just Members before the first season). The draft opens as its own
 *  full-screen page, joined from the header once the commissioner starts it. Someone who isn't in a
 *  public league sees the same page read-only, with a Join button while it has seats. */
export function LeagueDetail({ leagueId, tab, pastSeasonNumber, cardId, tabPath, isDraftOpen, token, userId, onNavigate, onLeavePlayer, onBack }: Props) {
    const { data: state, setData, error, refresh } = usePolling<LeagueState>(() => fetchLeague(token, leagueId), POLL_MS, [leagueId]);
    const base = `/leagues/${leagueId}`;
    const season = state?.season ?? null;
    const openPlayer = (id: string) => onNavigate(`${base}/players/${encodeURIComponent(id)}`);
    const [isJoinOpen, setIsJoinOpen] = useState(false);
    const [isEditingLook, setIsEditingLook] = useState(false);
    const { recaps, markSeen: markRecapsWatched, close: closeRecaps, revealedDay: recapDay, isBehind } = useLeagueRecaps(state, token);
    const { replay, close: closeReplay, revealedDay } = usePostseasonReplay(season, recapDay, isBehind);

    // No draft to show until the commissioner starts one, or ever in a league of brought teams
    const hasNoDraft = isDraftOpen && !!state && (!season || !isDraftLeague(state.league.settings));
    useEffect(() => {
        if (hasNoDraft) onNavigate(base, true);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [hasNoDraft]);

    if (!state) {
        return (
            <div className={LEAGUE_PAGE_CLASS}>
                <BackButton onBack={onBack} label="Leagues" className="self-start" />
                {error ? <InlineError size="md">{error}</InlineError> : <LeagueDetailSkeleton />}
            </div>
        );
    }

    const { league, is_commissioner: isCommissioner, my_slot_ids: mySlotIds, slots } = state;
    const isVisitor = mySlotIds.length === 0;
    const canJoin = isVisitor && league.status === 'open' && slots.length < league.settings.team_count;

    const isDraft = isDraftLeague(league.settings);

    if (isDraftOpen && season && isDraft) {
        return (
            <LeagueDraftScreen
                state={{ ...state, league: leagueInSeason(league, season) }}
                token={token}
                onBack={() => onNavigate(base)}
                onOpenBigBoard={() => onNavigate(`${base}/board`)}
                onComplete={refresh}
            />
        );
    }

    const isDrafting = season?.status === 'drafting';
    // New results wait for their replay. The season tab holds back its own
    const hidesResults = !!season && season.last_day > revealedDay;
    const roundName = season?.status === 'postseason' ? currentRound(season.summary)?.label : null;
    const tabs: TabItem<LeagueTab>[] = [
        ...(season ? [
            { id: 'season' as const, label: 'Season', icon: <FaCalendarDays /> },
            { id: 'report' as const, label: 'Team report', shortLabel: 'Report', icon: <FaChartSimple /> },
            { id: 'history' as const, label: 'History', icon: <FaClockRotateLeft /> },
        ] : []),
        { id: 'members', label: 'Members', icon: <FaUsers /> },
    ];
    const defaultTab: LeagueTab = !season || isDrafting ? 'members' : 'season';
    const activeTab = tab && tabs.some(t => t.id === tab) ? tab : defaultTab;

    return (
        <>
        <div className={LEAGUE_PAGE_CLASS}>
            <div className="flex items-start gap-3">
                <BackButton onBack={onBack} label="" />
                <LeagueMark league={league} />
                <div className="flex-1 min-w-0">
                    <Heading level="page" fit>{league.name}</Heading>
                    <p className="text-[12px] text-(--text-secondary)">
                        Set {league.showdown_set}
                        {season ? ` · Season ${season.season_number}${hidesResults ? '' : ` · ${roundName ?? SEASON_STATUS_LABEL[season.status]}`}` : ` · ${waitingLabel(league.settings)}`}
                        {isCommissioner ? ' · You run this league' : isVisitor ? " · You're looking in on a public league" : ''}
                    </p>
                </div>
                {isCommissioner && (
                    <button type="button" onClick={() => setIsEditingLook(true)} className={buttonClass('secondary', 'sm')} title="Edit look" aria-label="Edit look">
                        <FaPalette className="text-[11px]" /> <span className="hidden sm:inline">Edit look</span>
                    </button>
                )}
                {canJoin && (
                    <button type="button" onClick={() => setIsJoinOpen(true)} className={buttonClass('primary', 'sm')}>
                        <FaRightToBracket className="text-[11px]" /> Join
                    </button>
                )}
                {/* Joinable once the commissioner starts the draft; the finished board stays viewable */}
                {isDrafting ? (
                    <button type="button" onClick={() => onNavigate(`${base}/draft`)} className={buttonClass('primary', 'sm')}>
                        <FaArrowRightToBracket className="text-[11px]" /> {isVisitor ? 'Watch draft' : 'Join draft'}
                    </button>
                ) : season && isDraft && (
                    <button type="button" onClick={() => onNavigate(`${base}/draft`)} className={buttonClass('secondary', 'sm')}>
                        <FaListOl className="text-[11px]" /> <span><span className="hidden sm:inline">Draft </span>results</span>
                    </button>
                )}
            </div>
            {hasLeagueLook(league) && <LeagueColorRule league={league} />}

            {cardId !== null ? (hidesResults ? <ReportSkeleton tiles={6} /> :
                <LeaguePlayerPage key={cardId} leagueId={leagueId} cardId={cardId} token={token} onBack={onLeavePlayer} />
            ) : pastSeasonNumber !== null ? (
                <LeagueSeasonTab
                    key={pastSeasonNumber}
                    league={league}
                    seasonNumber={pastSeasonNumber}
                    token={token}
                    mySlotIds={mySlotIds}
                    isCommissioner={isCommissioner}
                    readOnly={!season || pastSeasonNumber !== season.season_number}
                    revealedDay={pastSeasonNumber === season?.season_number ? revealedDay : undefined}
                    onLeagueChange={refresh}
                    onBack={() => onNavigate(`${base}/history`)}
                />
            ) : (
                <>
                    <Tabs<LeagueTab> tabs={tabs} value={activeTab} onChange={id => onNavigate(`${base}/${id}`, true)} />

                    {activeTab === 'members' && (
                        <LeagueMembersTab
                            state={state}
                            token={token}
                            userId={userId}
                            onStateChange={setData}
                            onStarted={async () => { await refresh(); onNavigate(`${base}/${isDraft ? 'draft' : 'season'}`, !isDraft); }}
                            onLeft={onBack}
                        />
                    )}
                    {activeTab === 'season' && season && (
                        <LeagueSeasonTab
                            key={season.season_number}
                            league={league}
                            seasonNumber={season.season_number}
                            token={token}
                            mySlotIds={mySlotIds}
                            isCommissioner={isCommissioner}
                            revealedDay={revealedDay}
                            onLeagueChange={refresh}
                        />
                    )}
                    {hidesResults && (activeTab === 'report' || activeTab === 'history') && <ReportSkeleton tiles={8} />}
                    {activeTab === 'report' && season && !hidesResults && (
                        <LeagueTeamReportTab
                            state={state}
                            season={season}
                            token={token}
                            seasonNumber={Number(tabPath[0]) || null}
                            slotId={tabPath[1] ?? null}
                            onSelect={(n, slotId) => onNavigate(`${base}/report/${n}/${slotId}`, true)}
                            onOpenPlayer={openPlayer}
                        />
                    )}
                    {activeTab === 'history' && !hidesResults && (
                        <LeagueHistoryTab
                            leagueId={leagueId}
                            token={token}
                            view={tabPath[0]}
                            onViewChange={view => onNavigate(`${base}/history/${view}`, true)}
                            onOpenSeason={n => onNavigate(`${base}/seasons/${n}`)}
                            onOpenPlayer={openPlayer}
                        />
                    )}
                </>
            )}
        </div>
        {recaps && <LeagueRecapModal recaps={recaps} summary={season?.summary ?? null} onFinished={markRecapsWatched} onClose={closeRecaps} />}
        {!recaps && replay && (
            <PostseasonReplayModal
                key={replay.fromGame}
                summary={replay.summary}
                fromGame={replay.fromGame}
                highlightKeys={state.teams.filter(team => mySlotIds.includes(team.slot_id)).map(team => team.abbreviation)}
                onClose={closeReplay}
            />
        )}
        {isEditingLook && <EditLookModal league={league} token={token} onSaved={setData} onClose={() => setIsEditingLook(false)} />}
        {isVisitor && (
            <JoinLeaguePanel
                isOpen={isJoinOpen}
                token={token}
                leagueId={leagueId}
                onJoined={next => { setIsJoinOpen(false); setData(next); }}
                onClose={() => setIsJoinOpen(false)}
            />
        )}
        </>
    );
}

function LeagueDetailSkeleton() {
    return (
        <div aria-hidden className="flex flex-col gap-4 animate-pulse">
            <div className="h-7 w-64 rounded-plate bg-(--background-tertiary)" />
            <div className="h-4 w-48 rounded-plate bg-(--background-tertiary)" />
            <div className="h-10 w-full rounded-plate bg-(--background-tertiary)" />
            <div className="h-64 w-full rounded-card bg-(--background-tertiary)" />
        </div>
    );
}
