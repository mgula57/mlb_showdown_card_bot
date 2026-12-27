import { useEffect, useState } from 'react';
import { FaClockRotateLeft, FaListOl, FaUsers, FaCalendarDays, FaArrowRightToBracket, FaRightToBracket } from 'react-icons/fa6';
import BackButton from '../shared/BackButton';
import { Tabs, type TabItem } from '../shared/Tabs';
import { fetchLeague, type LeagueState } from '../../api/leagues';
import { usePolling } from '../../hooks/usePolling';
import { SEASON_STATUS_LABEL, isDraftLeague, waitingLabel } from './leagueUi';
import { Heading } from '../shared/Heading';
import { InlineError } from '../shared/InlineError';
import { buttonClass } from '../shared/buttonStyles';
import { JoinLeaguePanel } from './JoinLeaguePanel';
import { LeagueMembersTab } from './LeagueMembersTab';
import { LeagueHistoryTab } from './LeagueHistoryTab';
import { LeagueDraftScreen } from './draft/LeagueDraftScreen';
import { LeagueSeasonTab } from './season/LeagueSeasonTab';

const POLL_MS = 10000;

export type LeagueTab = 'members' | 'season' | 'history';

type Props = {
    leagueId: string;
    /** Tab from the URL, or null for the default for the league's current status. */
    tab: LeagueTab | null;
    /** A past season opened from History (`/leagues/:id/seasons/:n`). */
    pastSeasonNumber: number | null;
    /** The full-screen draft room is open (`/leagues/:id/draft`). */
    isDraftOpen: boolean;
    token: string;
    userId?: string;
    onNavigate: (path: string, replace?: boolean) => void;
    onBack: () => void;
};

/** One league: header, then Members / Season / History tabs. The draft opens as its own
 *  full-screen page, joined from the header once the commissioner starts it. Someone who isn't in a
 *  public league sees the same page read-only, with a Join button while it has seats. */
export function LeagueDetail({ leagueId, tab, pastSeasonNumber, isDraftOpen, token, userId, onNavigate, onBack }: Props) {
    const { data: state, setData, error, refresh } = usePolling<LeagueState>(() => fetchLeague(token, leagueId), POLL_MS, [leagueId]);
    const base = `/leagues/${leagueId}`;
    const season = state?.season ?? null;
    const [isJoinOpen, setIsJoinOpen] = useState(false);

    // No draft to show until the commissioner starts one, or ever in a league of brought teams
    const hasNoDraft = isDraftOpen && !!state && (!season || !isDraftLeague(state.league.settings));
    useEffect(() => {
        if (hasNoDraft) onNavigate(base, true);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [hasNoDraft]);

    if (!state) {
        return (
            <div className="flex flex-col gap-4 py-4 px-4 sm:px-8 max-w-4xl lg:max-w-7xl mx-auto w-full">
                <BackButton onBack={onBack} label="Leagues" className="self-start" />
                {error ? <InlineError size="md">{error}</InlineError> : <LeagueDetailSkeleton />}
            </div>
        );
    }

    const { league, is_commissioner: isCommissioner, my_member_id: myMemberId, members } = state;
    const isVisitor = !myMemberId;
    const canJoin = isVisitor && league.status === 'open' && members.length < league.settings.team_count;

    const isDraft = isDraftLeague(league.settings);

    if (isDraftOpen && season && isDraft) {
        return (
            <LeagueDraftScreen
                state={state}
                token={token}
                onBack={() => onNavigate(base)}
                onOpenBigBoard={() => onNavigate(`${base}/board`)}
                onComplete={refresh}
            />
        );
    }

    const isDrafting = season?.status === 'drafting';
    const tabs: TabItem<LeagueTab>[] = [
        { id: 'members', label: 'Members', icon: <FaUsers /> },
        ...(season ? [
            { id: 'season' as const, label: 'Season', icon: <FaCalendarDays /> },
            { id: 'history' as const, label: 'History', icon: <FaClockRotateLeft /> },
        ] : []),
    ];
    const defaultTab: LeagueTab = !season || isDrafting ? 'members' : 'season';
    const activeTab = tab && tabs.some(t => t.id === tab) ? tab : defaultTab;

    return (
        <>
        <div className="flex flex-col gap-4 py-4 px-4 sm:px-8 max-w-4xl lg:max-w-7xl mx-auto w-full">
            <div className="flex items-start gap-3">
                <BackButton onBack={onBack} label="" />
                <div className="flex-1 min-w-0">
                    <Heading level="page" fit>{league.name}</Heading>
                    <p className="text-[12px] text-(--text-secondary)">
                        Set {league.showdown_set}
                        {season ? ` · Season ${season.season_number} · ${SEASON_STATUS_LABEL[season.status]}` : ` · ${waitingLabel(league.settings)}`}
                        {isCommissioner ? ' · You run this league' : isVisitor ? " · You're looking in on a public league" : ''}
                    </p>
                </div>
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

            {pastSeasonNumber !== null ? (
                <>
                    <BackButton onBack={() => onNavigate(`${base}/history`)} label="History" className="self-start" />
                    <LeagueSeasonTab
                        key={pastSeasonNumber}
                        league={league}
                        seasonNumber={pastSeasonNumber}
                        token={token}
                        myMemberId={myMemberId}
                        isCommissioner={isCommissioner}
                        readOnly={!season || pastSeasonNumber !== season.season_number}
                        onLeagueChange={refresh}
                    />
                </>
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
                            myMemberId={myMemberId}
                            isCommissioner={isCommissioner}
                            onLeagueChange={refresh}
                        />
                    )}
                    {activeTab === 'history' && (
                        <LeagueHistoryTab leagueId={leagueId} token={token} onOpenSeason={n => onNavigate(`${base}/seasons/${n}`)} />
                    )}
                </>
            )}
        </div>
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
