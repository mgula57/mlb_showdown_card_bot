/**
 * @fileoverview Leagues page - the user's leagues, creating and joining one, and each league's
 * page. URL shape:
 *   /leagues                         list
 *   /leagues/join/:code              list + the join panel, prefilled (an invite link)
 *   /leagues/:id[/members|season|rosters|report|history|commissioner]
 *   /leagues/:id/rosters/:slot       one team's roster, editable when it's mine
 *   /leagues/:id/report/:n/:slot/:view  one team's report for a season: performance, cards or usage
 *   /leagues/:id/history/:view       seasons and all-time standings, leaders or records
 *   /leagues/:id/players/:card       one card's seasons in the league, full screen over the page it was opened from
 *   /leagues/:id/teams/:team         one team's roster, read-only
 *   /leagues/:id/draft               the full-screen draft room
 *   /leagues/:id/seasons/:n          a past season's results
 *   /leagues/:id/board               the TV Big Board for the current draft
 */

import { useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { FaPlus, FaRightToBracket, FaTrophy } from 'react-icons/fa6';
import { useAuth } from '../auth/AuthContext';
import { SignInPrompt } from '../shared/SignInPrompt';
import { fetchMyLeagues, fetchOpenLeagues, type LeagueListItem, type LeagueState } from '../../api/leagues';
import { usePolling } from '../../hooks/usePolling';
import { Heading } from '../shared/Heading';
import { InlineError } from '../shared/InlineError';
import { RetryableError } from '../shared/RetryableError';
import { EmptyState } from '../shared/EmptyState';
import { PinstripeBackdrop } from '../shared/PinstripeBackdrop';
import { buttonClass } from '../shared/buttonStyles';
import { LeagueDetail, type LeagueTab } from './LeagueDetail';
import { LeagueItem, LeagueItemSkeleton } from './LeagueItem';
import { LeagueTeamPage } from './LeagueTeamPage';
import { NewLeagueModal } from './NewLeagueModal';
import { JoinLeaguePanel } from './JoinLeaguePanel';
import { DraftBigBoard } from './draft/DraftBigBoard';

const LEAGUE_TABS: LeagueTab[] = ['members', 'rules', 'season', 'rosters', 'report', 'history', 'commissioner'];
const px = 'px-4 sm:px-8';
const GRID = 'grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3';
const TOUCH_TARGET = 'max-sm:min-h-11';

type Route =
    | { kind: 'list'; joinCode: string | null }
    | { kind: 'league'; leagueId: string; tab: LeagueTab | null; pastSeasonNumber: number | null; cardId: string | null; tabPath: string[]; isDraftOpen: boolean }
    | { kind: 'team'; leagueId: string; teamId: string }
    | { kind: 'board'; leagueId: string };

function parseRoute(pathname: string): Route {
    const [, root, first, second, third, fourth, fifth] = pathname.split('/');
    if (root !== 'leagues' || !first) return { kind: 'list', joinCode: null };
    if (first === 'join') return { kind: 'list', joinCode: second ?? null };
    if (second === 'board') return { kind: 'board', leagueId: first };
    if (second === 'teams' && third) return { kind: 'team', leagueId: first, teamId: third };
    const league = { kind: 'league' as const, leagueId: first, tab: null, pastSeasonNumber: null, cardId: null, tabPath: [], isDraftOpen: false };
    if (second === 'seasons' && third && /^\d+$/.test(third)) return { ...league, pastSeasonNumber: Number(third) };
    if (second === 'players' && third) return { ...league, cardId: decodeURIComponent(third) };
    const tab = LEAGUE_TABS.includes(second as LeagueTab) ? second as LeagueTab : null;
    return { ...league, tab, tabPath: [third, fourth, fifth].filter(Boolean), isDraftOpen: second === 'draft' };
}

export default function Leagues() {
    const { session, loading: authLoading } = useAuth();
    const token = session?.access_token;
    const userId = session?.user?.id;
    const location = useLocation();
    const navigate = useNavigate();
    const isPageActive = location.pathname.startsWith('/leagues');
    const route = isPageActive ? parseRoute(location.pathname) : { kind: 'list' as const, joinCode: null };
    const [showCreate, setShowCreate] = useState(false);
    // The join panel: closed, asking for a code, or showing a public league
    const [joining, setJoining] = useState<'code' | { leagueId: string } | null>(null);

    const onList = route.kind === 'list';
    const { data: leagues, error, refresh } = usePolling<LeagueListItem[]>(
        () => (token ? fetchMyLeagues(token) : Promise.resolve([])),
        null,
        [!!token, onList],
    );

    const { data: openLeagues, error: openError, refresh: refreshOpen } = usePolling<LeagueListItem[]>(
        () => (token ? fetchOpenLeagues(token) : Promise.resolve([])),
        null,
        [!!token, onList],
    );

    function openLeague(state: LeagueState) {
        setShowCreate(false);
        setJoining(null);
        refresh();
        refreshOpen();
        navigate(`/leagues/${state.league.league_id}`);
    }

    // Back to wherever a page was opened from, unless its link was opened directly
    const goBackOr = (path: string) => (location.key === 'default' ? navigate(path, { replace: true }) : navigate(-1));

    if (authLoading) return null;
    if (!token) {
        return (
            <div className={`py-10 ${px}`}>
                <SignInPrompt icon={<FaTrophy />} title="Start a league with friends." message="Draft teams from a shared card pool or bring your own, then play out seasons together." />
            </div>
        );
    }

    if (route.kind === 'board') {
        return <DraftBigBoard leagueId={route.leagueId} token={token} onExit={() => navigate(`/leagues/${route.leagueId}/draft`)} />;
    }

    if (route.kind === 'team') {
        return (
            <LeagueTeamPage
                key={route.teamId}
                leagueId={route.leagueId}
                teamId={route.teamId}
                token={token}
                onBack={() => goBackOr(`/leagues/${route.leagueId}/members`)}
            />
        );
    }

    if (route.kind === 'league') {
        // A player covers the page it was opened from, which stays as it was, or the league's home from a direct link
        const openedFrom: string | undefined = route.cardId !== null ? location.state?.openedFrom : undefined;
        const fromRoute = openedFrom ? parseRoute(openedFrom) : null;
        const under = fromRoute?.kind === 'league' ? fromRoute : route;
        return (
            <LeagueDetail
                key={route.leagueId}
                leagueId={route.leagueId}
                tab={under.tab}
                pastSeasonNumber={under.pastSeasonNumber}
                cardId={route.cardId}
                tabPath={under.tabPath}
                isDraftOpen={route.isDraftOpen}
                token={token}
                userId={userId}
                onNavigate={(path, replace) => navigate(path, { replace })}
                onOpenPlayer={cardId => navigate(`/leagues/${route.leagueId}/players/${encodeURIComponent(cardId)}`, { state: { openedFrom: location.pathname } })}
                onLeavePlayer={() => (openedFrom ? navigate(-1) : navigate(`/leagues/${route.leagueId}`, { replace: true }))}
                onBack={() => navigate('/leagues')}
            />
        );
    }

    const joinCode = route.joinCode;
    return (
        <>
        <div className="@container w-full relative isolate">
            <PinstripeBackdrop heightClass="h-72" />
            <div className="flex flex-col gap-6 py-4 max-w-4xl lg:max-w-7xl mx-auto w-full">
                <div className={`flex items-center justify-between gap-3 ${px}`}>
                    <div className="min-w-0">
                        <Heading level="page">Leagues</Heading>
                        <p className="text-[13px] text-(--text-secondary)">Draft a team or bring your own, then play out seasons against friends or the CPU</p>
                    </div>
                    <div className="flex gap-2 shrink-0">
                        <button type="button" onClick={() => setJoining('code')} className={buttonClass('secondary', 'sm', TOUCH_TARGET)}>
                            <FaRightToBracket className="text-[11px]" /> Join
                        </button>
                        <button type="button" onClick={() => setShowCreate(true)} className={buttonClass('primary', 'sm', TOUCH_TARGET)}>
                            <FaPlus className="text-[10px]" /> <span>New<span className="hidden sm:inline"> league</span></span>
                        </button>
                    </div>
                </div>

                {error && <div className={px}><InlineError size="md">{error}</InlineError></div>}

                <section className={px}>
                    <Heading level="section" as="h2" className="mb-3">My Leagues</Heading>
                    {!leagues ? (
                        <div className={GRID}>
                            {Array.from({ length: 3 }, (_, i) => <LeagueItemSkeleton key={i} />)}
                        </div>
                    ) : leagues.length === 0 ? (
                        <EmptyState
                            size="panel"
                            title="No leagues yet."
                            action={
                                <button type="button" onClick={() => setShowCreate(true)} className={buttonClass('primary', 'md')}>
                                    <FaPlus className="text-[10px]" /> New league
                                </button>
                            }
                        >
                            Start one with friends or just CPU teams, join with a code, or take a seat in an open league below.
                        </EmptyState>
                    ) : (
                        <div className={GRID}>
                            {leagues.map(league => (
                                <LeagueItem key={league.league_id} league={league} userId={userId} onClick={() => navigate(`/leagues/${league.league_id}`)} />
                            ))}
                        </div>
                    )}
                </section>

                <section className={px}>
                    <Heading level="section" as="h2">Open Leagues</Heading>
                    <p className="mb-3 text-[13px] text-(--text-secondary)">Public leagues with a seat left. Look one over before you join.</p>
                    {openError ? (
                        <RetryableError onRetry={refreshOpen}>{openError}</RetryableError>
                    ) : !openLeagues ? (
                        <div className={GRID}>
                            {Array.from({ length: 3 }, (_, i) => <LeagueItemSkeleton key={i} />)}
                        </div>
                    ) : openLeagues.length === 0 ? (
                        <EmptyState size="inline">No open leagues right now. Start one and make it public to fill the seats.</EmptyState>
                    ) : (
                        <div className={GRID}>
                            {openLeagues.map(league => (
                                <LeagueItem key={league.league_id} league={league} userId={userId} isJoinable onClick={() => setJoining({ leagueId: league.league_id })} />
                            ))}
                        </div>
                    )}
                </section>
            </div>
        </div>

        {/* Outside the @container above: it can become the containing block for fixed children,
            which cuts an overlay off where a short page ends */}
        {showCreate && <NewLeagueModal token={token} onCreated={openLeague} onClose={() => setShowCreate(false)} />}
        <JoinLeaguePanel
            // Pages stay mounted when hidden, so leaving this one has to close the panel
            isOpen={isPageActive && (joining !== null || !!joinCode)}
            token={token}
            leagueId={joining && joining !== 'code' ? joining.leagueId : null}
            initialCode={joinCode ?? ''}
            onJoined={openLeague}
            onRequestChange={refreshOpen}
            onClose={() => { setJoining(null); if (joinCode) navigate('/leagues', { replace: true }); }}
        />
        </>
    );
}
