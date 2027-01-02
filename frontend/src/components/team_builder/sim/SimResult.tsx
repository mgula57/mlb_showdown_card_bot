import { useCallback, useMemo, useState, type ReactNode } from 'react';
import * as Tabs from '@radix-ui/react-tabs';
import {
    FaTrophy, FaChartLine, FaCalendarDays, FaBaseballBatBall,
    FaTableList, FaRankingStar, FaSitemap, FaRightLeft,
    FaDiceD20, FaFileSignature, FaPlay,
} from 'react-icons/fa6';
import type { SeasonSimSummary } from '../../../api/sim';
import { SimAwardsList } from './SimAwardsList';
import { SimBracket } from './SimBracket';
import { PostseasonReplayModal } from './PostseasonReplayModal';
import { buildReplayRounds } from './postseasonReplay';
import { SimResultHeader } from './SimResultHeader';
import { MlbSeasonSummary } from './summary/MlbSeasonSummary';
import { TeamSimSummary } from './summary/TeamSimSummary';
import type { SummaryContext } from './summary/tileContext';
import { SimStandingsTab } from './SimStandingsTab';
import { SimScheduleTab } from './SimScheduleTab';
import { SimTransactionsTab } from './SimTransactionsTab';
import { SimOffseasonMovesTab } from './SimOffseasonMovesTab';
import { SimStatsTable } from './SimStatsTable';
import { HITTER_COLUMNS, PITCHER_COLUMNS, buildLeagueStatsKpis } from './simStatColumns';
import { SimRealLifeComparison } from './SimRealLifeComparison';
import { SimRecordComparison } from './SimRecordComparison';
import { SimOutliers } from './SimOutliers';
import { SimTeamPerformanceTab } from './SimTeamPerformanceTab';
import { SectionCard } from './SectionCard';
import { KpiTile } from './KpiTile';
import type { SimManagers } from './simStandings';
import { isTakeoverSeason, useClubSeason } from './simClubSeason';
import { radixSubTabTriggerClass, radixTabTriggerClass } from '../../shared/tabStyles';
import { buttonClass } from '../../shared/buttonStyles';

const TAB_TRIGGER_CLASS = radixTabTriggerClass();

const SUB_TAB_TRIGGER_CLASS = radixSubTabTriggerClass();

type Props = {
    summary: SeasonSimSummary;
    /** Set only when this season was a Team Challenge attempt. */
    challengeResult?: 'passed' | 'failed' | null;
    /** The Summary tab of a season this can't tell apart by itself (a challenge run, a league's). A team's own sim
     *  or a whole MLB season by default. */
    renderSummary?: (context: SummaryContext) => ReactNode;
    onRunAgain?: () => void;
    /** Challenge runs only: back into the team editor (roster pre-loaded, challenge primed) to
     *  tweak and re-run. Takes precedence over `onRunAgain` when set. */
    onTryAgain?: () => void;
    /** Club the page is about. Only meaningful for an open sim or a league (no single team) - a
     *  takeover/challenge run always shows its own fixed team regardless of this prop. */
    focusAbbr?: string;
    /** Set when the viewer has no team of their own here: picking one in the Team Performance tab
     *  then moves the whole page to it. Without it, only that tab changes. */
    onFocusChange?: (abbr: string) => void;
    /** Schedule keys of the viewer's own teams, listed first in the Team Performance tab. */
    ownTeamKeys?: string[];
    /** Set while the season is still being played (a league season between sim chunks): shown in
     *  place of the final outcome ("Won the World Series", "Missed the playoffs"), which isn't
     *  known yet. */
    inProgressLabel?: string;
    /** `none` when the page around it already says whose season this is and how it's going, `slim`
     *  when it still needs a line on that (see `SimResultHeader`). `tabs` puts that line only on the tabs about
     *  one team, for a page that isn't about any. */
    header?: 'full' | 'slim' | 'tabs' | 'none';
    /** Fill the host's width instead of the centered page column, inside a detail page that stretches. */
    fullWidth?: boolean;
    /** These tabs are inside a page's own tab, so they're styled a step down from it. */
    isNested?: boolean;
    /** Ahead of nested tabs, like a pick of which season they're about. */
    tabsStart?: ReactNode;
    /** Shown beside each team in the standings and the league-wide stat tables. */
    managers?: SimManagers;
    /** False in a league: its teams only borrow clubs' names and schedules, so the clubs' real records say nothing about them. */
    hasRealClubs?: boolean;
    /** How many of each league's teams make the postseason, when that's a setting rather than the year's format. */
    playoffSpots?: number;
};

export function SimResult({ summary, challengeResult, renderSummary, onRunAgain, onTryAgain, focusAbbr, onFocusChange, ownTeamKeys, inProgressLabel, header = 'full', fullWidth = false, isNested = false, tabsStart, managers, hasRealClubs = true, playoffSpots }: Props) {
    const clubAbbr = focusAbbr ?? summary.team?.replaced_abbr ?? Object.keys(summary.identities)[0] ?? '';
    const { team, games } = useClubSeason(summary, clubAbbr);
    const teamKey = team?.replaced_abbr ?? clubAbbr;

    // THE TEAM PERFORMANCE TAB'S PICK, UNTIL THE PAGE ITSELF MOVES TO ANOTHER TEAM
    const [picked, setPicked] = useState<{ from: string; teamKey: string } | null>(null);
    const performanceKey = picked?.from === teamKey ? picked.teamKey : teamKey;
    const selectTeam = onFocusChange ?? ((abbr: string) => setPicked({ from: teamKey, teamKey: abbr }));

    const leagueStatsKpis = useMemo(() => buildLeagueStatsKpis(summary.league_totals), [summary.league_totals]);
    const canReplayPostseason = useMemo(() => buildReplayRounds(summary).length > 0, [summary]);
    const [isReplayOpen, setIsReplayOpen] = useState(false);

    // A tile lower down the Summary can open another tab, so its tab row comes back into view
    const [tab, setTab] = useState('summary');
    const [tabList, setTabList] = useState<HTMLDivElement | null>(null);
    const openTab = useCallback((next: string) => {
        setTab(next);
        tabList?.scrollIntoView({ block: 'nearest' });
    }, [tabList]);
    // Only a summary with every club's games has every club's players
    const hasEveryTeam = (summary.season_games?.length ?? 0) > 0;
    const openTeam = (abbr: string) => {
        selectTeam(abbr);
        openTab('team_performance');
    };
    const openReplay = useCallback(() => setIsReplayOpen(true), []);

    const hasAwards = useMemo(() => {
        const awards = summary.awards;
        return !!awards && (awards.mvp.length + awards.cy_young.length + awards.rookie_of_year.length + awards.silver_sluggers.length + (awards.series_mvps?.length ?? 0)) > 0;
    }, [summary.awards]);

    const hasTransactions = (summary.deadline_trades?.length ?? 0) > 0 || (summary.transactions?.length ?? 0) > 0;
    const hasOffseasonMoves = (summary.offseason_moves?.length ?? 0) > 0;

    // GUARD AFTER EVERY HOOK CALL ABOVE, NEVER BEFORE - team CAN ONLY BE NULL IF clubAbbr DOESN'T
    // MATCH ANY STANDINGS ROW, WHICH SHOULDN'T HAPPEN IN PRACTICE, BUT AN EARLY RETURN AMONG HOOK
    // CALLS WOULD BREAK THE RULES OF HOOKS THE MOMENT IT DID.
    if (!team) return null;

    const tabs = [
        { value: 'summary', label: 'Summary', Icon: FaChartLine },
        { value: 'schedule', label: 'Schedule', Icon: FaCalendarDays },
        ...(summary.postseason.length > 0 ? [{ value: 'postseason', label: 'Postseason', Icon: FaSitemap }] : []),
        ...(hasAwards ? [{ value: 'awards', label: 'Awards', Icon: FaTrophy }] : []),
        { value: 'team_performance', label: 'Team Performance', Icon: FaBaseballBatBall },
        { value: 'standings', label: 'Standings', Icon: FaTableList },
        { value: 'leaders', label: 'League Leaders', Icon: FaRankingStar },
        { value: 'league_stats', label: 'League Stats', Icon: FaDiceD20 },
        ...(hasTransactions ? [{ value: 'transactions', label: 'Transactions', Icon: FaRightLeft }] : []),
        ...(hasOffseasonMoves ? [{ value: 'offseason_moves', label: 'Offseason Moves', Icon: FaFileSignature }] : []),
    ];

    const summaryContext: SummaryContext = { summary, teamKey, onOpenTab: openTab, onWatchPostseason: canReplayPostseason ? openReplay : undefined };
    const teamLine = header === 'tabs' && (
        <div className="-mx-4 mb-3">
            <SimResultHeader summary={summary} team={team} variant="slim" manager={managers?.[teamKey]} inProgressLabel={inProgressLabel} />
        </div>
    );

    return (
        <div className={`flex flex-col gap-3 w-full md:px-4 ${header === 'none' || header === 'tabs' ? 'pb-4' : 'py-4'} ${fullWidth ? '' : 'max-w-4xl lg:max-w-7xl mx-auto'}`}>
            {(header === 'full' || header === 'slim') && (
                <SimResultHeader
                    summary={summary}
                    team={team}
                    variant={header}
                    manager={managers?.[teamKey]}
                    inProgressLabel={inProgressLabel}
                    challengeResult={challengeResult}
                    action={onTryAgain ? { label: 'Edit and try again', onClick: onTryAgain } : onRunAgain && { label: 'Run again', onClick: onRunAgain }}
                />
            )}

            <Tabs.Root value={tab} onValueChange={setTab} className="flex flex-col">
                <div className={isNested ? 'flex items-center gap-3 px-4' : ''}>
                    {tabsStart}
                    <Tabs.List
                        ref={setTabList}
                        className={`flex gap-x-1 overflow-x-auto scrollbar-hide ${isNested ? 'flex-1 min-w-0' : 'px-3 py-1 border-b border-(--divider)'}`}
                    >
                        {tabs.map(({ value, label: tabLabel, Icon }) => (
                            <Tabs.Trigger key={value} value={value} className={isNested ? SUB_TAB_TRIGGER_CLASS : TAB_TRIGGER_CLASS}>
                                {!isNested && <Icon className="text-[12px]" />}{tabLabel}
                            </Tabs.Trigger>
                        ))}
                    </Tabs.List>
                </div>

                {/* Summary */}
                <Tabs.Content value="summary" className="focus:outline-none px-4 pt-3">
                    {renderSummary ? renderSummary(summaryContext)
                        : isTakeoverSeason(summary) ? <TeamSimSummary {...summaryContext} />
                        : <MlbSeasonSummary {...summaryContext} />}
                </Tabs.Content>

                {/* Schedule */}
                <Tabs.Content value="schedule" className="focus:outline-none px-4 pt-3">
                    {teamLine}
                    <SimScheduleTab key={teamKey} summary={summary} teamKey={teamKey} games={games} />
                </Tabs.Content>

                {/* Team Performance */}
                <Tabs.Content value="team_performance" className="focus:outline-none px-4 pt-3">
                    <SimTeamPerformanceTab summary={summary} teamKey={performanceKey} onSelectTeam={selectTeam} ownTeamKeys={ownTeamKeys} managers={managers} />
                </Tabs.Content>

                {/* League Stats */}
                <Tabs.Content value="league_stats" className="focus:outline-none px-4 pt-3 flex flex-col gap-4">
                    {leagueStatsKpis.length > 0 ? (
                        <SectionCard title="Showdown Roll Stats">
                            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                                {leagueStatsKpis.map(kpi => <KpiTile key={kpi.label} label={kpi.label} value={kpi.value} />)}
                            </div>
                        </SectionCard>
                    ) : (
                        <p className="text-[12px] text-(--text-tertiary)">No league stats to show.</p>
                    )}
                    <SimRealLifeComparison leagueTotals={summary.league_totals} realLeagueAverages={summary.real_league_averages} />
                    {hasRealClubs && <SimRecordComparison summary={summary} focusAbbr={teamKey} />}
                    <SimOutliers outliers={summary.outliers ?? {}} identities={summary.identities} managers={managers} />
                </Tabs.Content>

                {/* Standings */}
                <Tabs.Content value="standings" className="focus:outline-none px-4 pt-3">
                    <SimStandingsTab summary={summary} teamKey={teamKey} managers={managers} playoffSpots={playoffSpots} onSelectTeam={hasEveryTeam ? openTeam : undefined} />
                </Tabs.Content>

                {/* League leaders */}
                <Tabs.Content value="leaders" className="focus:outline-none px-4 pt-3 flex flex-col gap-4">
                    <div className="flex flex-col gap-2 min-w-0">
                        <p className="text-[12px] font-bold text-(--text-primary)">Top Hitters (OPS)</p>
                        <SimStatsTable rows={summary.top_players?.position_player ?? []} columns={HITTER_COLUMNS} emptyLabel="No qualified hitters." cardsEnabled identities={summary.identities} managers={managers} />
                    </div>
                    <div className="flex flex-col gap-2 min-w-0">
                        <p className="text-[12px] font-bold text-(--text-primary)">Top Starting Pitchers (ERA)</p>
                        <SimStatsTable rows={summary.top_players?.starting_pitcher ?? []} columns={PITCHER_COLUMNS} emptyLabel="No qualified starters." cardsEnabled identities={summary.identities} managers={managers} />
                    </div>
                    <div className="flex flex-col gap-2 min-w-0">
                        <p className="text-[12px] font-bold text-(--text-primary)">Top Relief Pitchers (ERA)</p>
                        <SimStatsTable rows={summary.top_players?.relief_pitcher ?? []} columns={PITCHER_COLUMNS} emptyLabel="No qualified relievers." cardsEnabled identities={summary.identities} managers={managers} />
                    </div>
                </Tabs.Content>

                {/* Transactions */}
                {hasTransactions && (
                    <Tabs.Content value="transactions" className="focus:outline-none px-4 pt-3">
                        {teamLine}
                        <SimTransactionsTab summary={summary} teamKey={teamKey} />
                    </Tabs.Content>
                )}

                {/* Offseason Moves */}
                {hasOffseasonMoves && (
                    <Tabs.Content value="offseason_moves" className="focus:outline-none px-4 pt-3">
                        {teamLine}
                        <SimOffseasonMovesTab summary={summary} teamKey={teamKey} />
                    </Tabs.Content>
                )}

                {/* Awards */}
                {hasAwards && summary.awards && (
                    <Tabs.Content value="awards" className="focus:outline-none px-4 pt-3">
                        <SimAwardsList awards={summary.awards} identities={summary.identities} managers={managers} highlightAbbr={teamKey} />
                    </Tabs.Content>
                )}

                {/* Postseason */}
                {summary.postseason.length > 0 && (
                    <Tabs.Content value="postseason" className="focus:outline-none px-4 pt-3">
                        <SimBracket
                            summary={summary}
                            highlightAbbr={teamKey}
                            managers={managers}
                            action={canReplayPostseason && (
                                <button type="button" onClick={openReplay} className={buttonClass('primary', 'sm')}>
                                    <FaPlay className="text-[10px]" /> Watch the postseason
                                </button>
                            )}
                        />
                    </Tabs.Content>
                )}
            </Tabs.Root>
            {isReplayOpen && <PostseasonReplayModal summary={summary} highlightKeys={[teamKey]} onClose={() => setIsReplayOpen(false)} />}
        </div>
    );
}

/** Placeholder shaped like `SimResult` (header, then the Summary's tiles) while a finished
 *  sim's summary loads, shared by the team and season sim views. */
export function SimResultSkeleton() {
    return (
        <div aria-label="Loading results" className="flex flex-col gap-4 py-4 max-w-4xl lg:max-w-7xl mx-auto w-full md:px-4 animate-pulse">
            <div className="px-4 flex items-center justify-between gap-5">
                <div className="space-y-2">
                    <div className="h-3 w-40 rounded-plate bg-(--background-tertiary)" />
                    <div className="h-5 w-48 rounded-plate bg-(--background-tertiary)" />
                    <div className="h-7 w-24 rounded-plate bg-(--background-tertiary)" />
                </div>
                <div className="h-16 w-36 rounded-card bg-(--background-tertiary)" />
            </div>
            <div className="px-4 grid grid-cols-2 lg:grid-cols-12 gap-3">
                <div className="col-span-2 lg:col-span-7 h-44 rounded-card bg-(--background-tertiary)" />
                <div className="col-span-2 lg:col-span-5 h-44 rounded-card bg-(--background-tertiary)" />
                {Array.from({ length: 4 }, (_, i) => <div key={i} className="lg:col-span-3 h-28 rounded-card bg-(--background-tertiary)" />)}
                <div className="col-span-2 lg:col-span-7 h-72 rounded-card bg-(--background-tertiary)" />
                <div className="col-span-2 lg:col-span-5 h-72 rounded-card bg-(--background-tertiary)" />
            </div>
        </div>
    );
}
