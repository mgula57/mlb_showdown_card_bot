import { useEffect, useMemo, useState } from 'react';
import { FaChartSimple, FaClockRotateLeft, FaGear, FaScroll, FaTrophy, FaUsers, FaCalendarDays } from 'react-icons/fa6';
import BackButton from '../shared/BackButton';
import { SignInPrompt } from '../shared/SignInPrompt';
import { Tabs, type TabItem } from '../shared/Tabs';
import { LoginModal } from '../auth/LoginModal';
import { fetchLeague, LeagueRequestError, type LeagueEntry, type LeagueSeason, type LeagueState, type LeagueTeam } from '../../api/leagues';
import { useLeagueAccolades } from '../../hooks/useLeagueAccolades';
import { useLeagueRecaps } from '../../hooks/useLeagueRecaps';
import { usePostseasonReplay } from '../../hooks/usePostseasonReplay';
import { usePolling } from '../../hooks/usePolling';
import { useRevealedSeason } from '../../hooks/useRevealedSeason';
import { leagueInSeason } from './ruleHelpers';
import { PostseasonReplayModal } from '../team_builder/sim/PostseasonReplayModal';
import { LEAGUE_PAGE_CLASS, MY_TEAM, isDraftLeague, leagueTeamPath, leagueTeamsPath } from './leagueUi';
import { InlineError } from '../shared/InlineError';
import { JoinLeaguePanel } from './JoinLeaguePanel';
import { LeagueHeader, LeagueHeaderSkeleton } from './LeagueHeader';
import { LeagueCommissionerTab } from './LeagueCommissionerTab';
import { LeagueTeamRoster } from './LeagueTeamRoster';
import { LeagueTeamsTab } from './LeagueTeamsTab';
import { LeagueRulesTab } from './LeagueRulesTab';
import { LeagueHistoryTab } from './LeagueHistoryTab';
import { LeagueChatPanel } from './chat/LeagueChatPanel';
import { LeagueDraftScreen } from './draft/LeagueDraftScreen';
import { LeagueRecapModal } from './season/LeagueRecapModal';
import { LeagueSeasonTab } from './season/LeagueSeasonTab';
import { SimSeasonModal } from './season/SimSeasonModal';
import { SeasonSelect } from './season/SeasonSelect';
import { PastSeason } from './season/PastSeason';
import { LeaguePlayerPage } from './reports/LeaguePlayerPage';
import { LeagueTeamReportTab } from './reports/LeagueTeamReportTab';
import { ReportSkeleton } from './reports/ReportSkeleton';

const POLL_MS = 10000;
/** While games are being simmed, to keep the header's progress moving. */
const RUNNING_POLL_MS = 3000;

export type LeagueTab = 'teams' | 'rules' | 'season' | 'report' | 'history' | 'commissioner';

type Props = {
    leagueId: string;
    /** Tab from the URL, or null for the default for the league's current status. */
    tab: LeagueTab | null;
    /** A season picked in the Season tab or opened from History (`/leagues/:id/seasons/:n`). */
    pastSeasonNumber: number | null;
    /** One card's full-screen page (`/leagues/:id/players/:card`), over the tab it was opened from. */
    cardId: string | null;
    /** What's open inside the tab, from the rest of the URL. */
    tabPath: string[];
    /** The full-screen draft room is open (`/leagues/:id/draft`). */
    isDraftOpen: boolean;
    /** The URL asks for the chat (`/leagues/:id/chat`), which opens over the league's own page. */
    isChatLinked: boolean;
    /** Empty for a signed-out visitor, who can read a league that's open to view. */
    token: string;
    userId?: string;
    onNavigate: (path: string, replace?: boolean) => void;
    onOpenPlayer: (cardId: string) => void;
    onLeavePlayer: () => void;
    onBack: () => void;
    /** Back to wherever this was opened from, or to `path` from a direct link. */
    onBackOr: (path: string) => void;
};

/** A team by its id, or its seat's (old links): this season's, or the one entered for the next. */
function findTeam({ teams, entries }: LeagueState, key: string | undefined): LeagueTeam | LeagueEntry | undefined {
    return [...teams, ...entries].find(team => team.team_id === key || team.slot_id === key);
}

/** One league: its header (the viewer's team, the league's status and its actions), then Season / Teams / Scouting /
 *  History / Rules tabs, and Commissioner for whoever runs it. Members' chat is a panel beside all of it, opened from the header. The draft opens as its own full-screen page, joined from the header once the commissioner starts it. Someone who isn't in a
 *  league that's open to view sees the same page read-only, signed in or not, with a Join button while it has seats and
 *  doesn't need an invite. */
export function LeagueDetail({ leagueId, tab, pastSeasonNumber, cardId, tabPath, isDraftOpen, isChatLinked, token, userId, onNavigate, onOpenPlayer, onLeavePlayer, onBack, onBackOr }: Props) {
    const [isRunning, setIsRunning] = useState(false);
    // Signed out, and the league is for its members
    const [needsSignIn, setNeedsSignIn] = useState(false);
    const { data: loaded, setData, error, refresh } = usePolling<LeagueState>(() => fetchLeague(token, leagueId).catch(err => {
        setNeedsSignIn(!token && err instanceof LeagueRequestError && err.status === 401);
        throw err;
    }), isRunning ? RUNNING_POLL_MS : POLL_MS, [leagueId]);
    const running = loaded?.season?.job_status === 'running';
    if (running !== isRunning) setIsRunning(running);
    // Which of my teams I'm looking at, when I have several. Opening one in Teams picks it too
    const [pickedSlotId, setPickedSlotId] = useState<string | null>(null);
    const openedTeamKey = tab === 'teams' && pastSeasonNumber === null ? tabPath[0] : undefined;
    const openedTeam = openedTeamKey && loaded ? findTeam(loaded, openedTeamKey) : undefined;
    if (openedTeam && openedTeam.slot_id !== pickedSlotId && loaded?.my_slot_ids.includes(openedTeam.slot_id)) setPickedSlotId(openedTeam.slot_id);
    const [isJoinOpen, setIsJoinOpen] = useState(false);
    // Stays open from tab to tab, and into the draft room
    const [isChatOpen, setIsChatOpen] = useState(false);
    useEffect(() => {
        if (!isChatLinked) return;
        setIsChatOpen(true);
        onNavigate(`/leagues/${leagueId}`, true);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [isChatLinked]);
    // By season, so it's not still open when the next one starts. Stays open behind a replay, which takes its place
    const [simSeasonId, setSimSeasonId] = useState<string | null>(null);
    // The picked team comes first, which every tab takes as the one to start on
    const state = useMemo(() => loaded && {
        ...loaded, my_slot_ids: [...loaded.my_slot_ids].sort((a, b) => Number(b === pickedSlotId) - Number(a === pickedSlotId)),
    }, [loaded, pickedSlotId]);
    const base = `/leagues/${leagueId}`;
    const season = state?.season ?? null;
    const { recaps, markSeen: markRecapsWatched, close: closeRecaps, revealedDay: recapDay, isBehind } = useLeagueRecaps(state, token);
    const { replay, close: closeReplay, revealedDay } = usePostseasonReplay(season, recapDay, isBehind);
    // New results wait for their replay
    const { shown, hidesResults } = useRevealedSeason(season, revealedDay);
    const accoladesFor = useLeagueAccolades(state, shown, token);

    // No draft to show until the commissioner starts one, or ever in a league of brought teams
    const hasNoDraft = isDraftOpen && !!state && (!season || !isDraftLeague(state.league.settings));
    useEffect(() => {
        if (hasNoDraft) onNavigate(base, true);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [hasNoDraft]);

    if (!state) {
        return (
            <div className={LEAGUE_PAGE_CLASS}>
                {error ? (
                    <>
                        <BackButton onBack={onBack} label="Leagues" className="self-start" />
                        {needsSignIn
                            ? <SignInPrompt icon={<FaTrophy />} title="Sign in to see this league." message="Its commissioner has it set to members only." className="py-10" />
                            : <InlineError size="md">{error}</InlineError>}
                    </>
                ) : <LeagueDetailSkeleton onBack={onBack} />}
            </div>
        );
    }

    const { league, is_commissioner: isCommissioner, my_slot_ids: mySlotIds, slots } = state;
    const isVisitor = mySlotIds.length === 0;
    const canJoin = isVisitor && league.visibility === 'public' && league.status === 'open' && slots.length < league.settings.team_count;

    const isDraft = isDraftLeague(league.settings);
    const markChatRead = () => setData(current => current && { ...current, chat_unread_count: 0 });

    if (isDraftOpen && season && isDraft) {
        return (
            <LeagueDraftScreen
                state={{ ...state, league: leagueInSeason(league, season) }}
                token={token}
                userId={userId}
                onChatRead={markChatRead}
                isChatOpen={isChatOpen}
                onChatOpenChange={setIsChatOpen}
                onClose={() => onNavigate(base)}
                onOpenBigBoard={() => onNavigate(`${base}/board`)}
                onComplete={refresh}
            />
        );
    }

    const isSimOpen = !!season && simSeasonId === season.season_id;
    const isSimmable = season?.status === 'regular' || season?.status === 'postseason' || running || hidesResults;
    const isDrafting = season?.status === 'drafting';
    // Requests to join the commissioner hasn't answered
    const waitingCount = league.status === 'open' ? state.join_requests.filter(request => request.status !== 'declined').length : 0;
    const tabs: TabItem<LeagueTab>[] = [
        ...(season ? [
            { id: 'season' as const, label: 'Season', icon: <FaCalendarDays /> },
        ] : []),
        { id: 'teams', label: 'Teams', icon: <FaUsers /> },
        ...(season ? [
            { id: 'report' as const, label: 'Scouting', icon: <FaChartSimple /> },
            { id: 'history' as const, label: 'History', icon: <FaClockRotateLeft /> },
        ] : []),
        { id: 'rules', label: 'Rules', icon: <FaScroll /> },
        ...(isCommissioner ? [{ id: 'commissioner' as const, label: waitingCount > 0 ? `Commissioner (${waitingCount})` : 'Commissioner', icon: <FaGear /> }] : []),
    ];
    const defaultTab: LeagueTab = !season || isDrafting ? 'teams' : 'season';
    const activeTab = pastSeasonNumber !== null ? 'season' : tab && tabs.some(t => t.id === tab) ? tab : defaultTab;

    // 'mine' is whichever of my teams I'm looking at. Without one there's only the league's teams to show. Any other
    // team that isn't found is a past season's
    const myTeam = findTeam(state, mySlotIds[0]);
    const openedTeamId = openedTeamKey === MY_TEAM ? myTeam?.team_id : openedTeam?.team_id ?? openedTeamKey;

    const seasonSelect = season && (
        <SeasonSelect
            seasons={state.seasons}
            value={pastSeasonNumber ?? season.season_number}
            onChange={n => onNavigate(n === season.season_number ? `${base}/season` : `${base}/seasons/${n}`, true)}
        />
    );

    /** The season tab shows the same season the header does, so both move together. */
    const currentSeason = (current: LeagueSeason) => ({
        league, season: current, teams: state.teams, shown, hidesResults, token, mySlotIds, canManage: isCommissioner, onChange: refresh, seasonSelect,
    });

    function pickTeam(slotId: string) {
        setPickedSlotId(slotId);
        if (pastSeasonNumber !== null) return;
        if (activeTab === 'teams' && openedTeamId) {
            // Stays on the teams entered for the next season when that's what's open
            const isEntry = !state?.teams.some(team => team.team_id === openedTeamId) && state?.entries.some(entry => entry.team_id === openedTeamId);
            const picked = (isEntry && state?.entries.find(entry => entry.slot_id === slotId)) || (state && findTeam(state, slotId));
            onNavigate(picked ? leagueTeamPath(leagueId, picked.team_id) : leagueTeamsPath(leagueId), true);
        }
        // Drops the team the report's URL names
        else if (activeTab === 'report') onNavigate(`${base}/report`, true);
    }

    return (
        <>
        <div className={LEAGUE_PAGE_CLASS}>
            <LeagueHeader
                state={state}
                shown={shown}
                accoladesFor={accoladesFor}
                onJoin={canJoin ? () => setIsJoinOpen(true) : undefined}
                onPickTeam={pickTeam}
                token={token}
                onChange={refresh}
                onStarted={async () => { await refresh(); onNavigate(`${base}/${isDraft ? 'draft' : 'season'}`, !isDraft); }}
                onOpenDraft={() => onNavigate(`${base}/draft`)}
                onOpenSim={() => setSimSeasonId(season?.season_id ?? null)}
                onBack={onBack}
                chat={isVisitor ? undefined : { isOpen: isChatOpen, unreadCount: state.chat_unread_count, onToggle: () => setIsChatOpen(!isChatOpen) }}
            >
                <Tabs<LeagueTab> tabs={tabs} value={activeTab} onChange={id => onNavigate(`${base}/${id}`, true)} hideBorder className="px-4 sm:px-8" />
            </LeagueHeader>

            {pastSeasonNumber !== null && season && pastSeasonNumber === season.season_number ? (
                <LeagueSeasonTab key={season.season_number} {...currentSeason(season)} />
            ) : pastSeasonNumber !== null ? (
                <PastSeason key={pastSeasonNumber} league={league} seasonNumber={pastSeasonNumber} token={token} mySlotIds={mySlotIds} seasonSelect={seasonSelect} />
            ) : (
                <>
                    {activeTab === 'teams' && (openedTeamId ? (
                        <LeagueTeamRoster
                            state={state}
                            token={token}
                            userId={userId}
                            teamId={openedTeamId}
                            accoladesFor={accoladesFor}
                            onSelect={teamId => onNavigate(leagueTeamPath(leagueId, teamId), true)}
                            onShowAll={() => onNavigate(leagueTeamsPath(leagueId))}
                            onBack={() => onBackOr(leagueTeamsPath(leagueId))}
                            onSaved={refresh}
                        />
                    ) : (
                        <LeagueTeamsTab
                            state={state}
                            token={token}
                            userId={userId}
                            accoladesFor={accoladesFor}
                            onStateChange={setData}
                            onLeft={onBack}
                        />
                    ))}
                    {activeTab === 'rules' && <LeagueRulesTab state={state} token={token} onStateChange={setData} view={tabPath[0]} onViewChange={view => onNavigate(`${base}/rules/${view}`, true)} />}
                    {activeTab === 'season' && season && (
                        <LeagueSeasonTab key={season.season_number} {...currentSeason(season)} />
                    )}
                    {activeTab === 'commissioner' && <LeagueCommissionerTab state={state} token={token} userId={userId} onStateChange={setData} />}
                    {hidesResults && (activeTab === 'report' || activeTab === 'history') && <ReportSkeleton tiles={8} />}
                    {activeTab === 'report' && season && !hidesResults && (
                        <LeagueTeamReportTab
                            state={state}
                            season={season}
                            token={token}
                            seasonNumber={Number(tabPath[0]) || null}
                            slotId={tabPath[1] ?? null}
                            view={tabPath[2]}
                            onSelect={(n, slotId, view) => onNavigate(`${base}/report/${n}/${slotId}/${view}`, true)}
                            onOpenPlayer={onOpenPlayer}
                        />
                    )}
                    {activeTab === 'history' && !hidesResults && (
                        <LeagueHistoryTab
                            leagueId={leagueId}
                            token={token}
                            canEdit={isCommissioner}
                            onChange={refresh}
                            view={tabPath[0]}
                            onViewChange={view => onNavigate(`${base}/history/${view}`, true)}
                            onOpenSeason={n => onNavigate(`${base}/seasons/${n}`)}
                            onOpenPlayer={onOpenPlayer}
                        />
                    )}
                </>
            )}
        </div>
        {!isVisitor && (
            <LeagueChatPanel isOpen={isChatOpen} onClose={() => setIsChatOpen(false)} hidesResults={hidesResults} state={state} token={token} userId={userId} onRead={markChatRead} />
        )}
        {/* A replay takes its place until it's watched, since the page would cover it */}
        {cardId !== null && !recaps && !replay && (
            <LeaguePlayerPage
                key={cardId} leagueId={leagueId} leagueName={league.name} cardId={cardId} token={token}
                hidesResults={hidesResults} onExit={onLeavePlayer}
            />
        )}
        {recaps && (
            <LeagueRecapModal
                recaps={recaps}
                isJustSimmed={isSimOpen}
                summary={season?.summary ?? null}
                onFinished={markRecapsWatched}
                onClose={() => { closeRecaps(); setSimSeasonId(null); }}
            />
        )}
        {!recaps && replay && (
            <PostseasonReplayModal
                key={replay.fromGame}
                summary={replay.summary}
                fromGame={replay.fromGame}
                waitsForPlay
                highlightKeys={state.teams.filter(team => mySlotIds.includes(team.slot_id)).map(team => team.abbreviation)}
                onClose={() => { closeReplay(); setSimSeasonId(null); }}
            />
        )}
        {!recaps && !replay && isSimOpen && isSimmable && (
            <SimSeasonModal
                state={state}
                season={season}
                shown={shown}
                isWaitingForReplay={hidesResults}
                token={token}
                onChange={refresh}
                onClose={() => setSimSeasonId(null)}
            />
        )}
        {/* Joining needs an account. The page loads again once they're signed in, still on this league */}
        {!token && isJoinOpen && <LoginModal onClose={() => setIsJoinOpen(false)} />}
        {isVisitor && token && (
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

function LeagueDetailSkeleton({ onBack }: { onBack: () => void }) {
    return (
        <div className="flex flex-col gap-4">
            <LeagueHeaderSkeleton onBack={onBack} />
            <div aria-hidden className="animate-pulse h-64 w-full rounded-card bg-(--background-tertiary)" />
        </div>
    );
}
