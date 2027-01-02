import { useCallback, useMemo, useState, type ReactNode } from 'react';
import * as Tabs from '@radix-ui/react-tabs';
import {
    FaTrophy, FaChartLine, FaCalendarDays, FaBaseballBatBall,
    FaTableList, FaRankingStar, FaSitemap, FaRightLeft, FaFire, FaSnowflake,
    FaDiceD20, FaFileSignature, FaPlay,
} from 'react-icons/fa6';
import type { SeasonSimSummary } from '../../../api/sim';
import Standings from '../../seasons/Standings';
import { SimAwardsList } from './SimAwardsList';
import { SimBracket } from './SimBracket';
import { PostseasonReplayModal } from './PostseasonReplayModal';
import { buildReplayRounds } from './postseasonReplay';
import { SimResultHeader } from './SimResultHeader';
import { MlbSeasonSummary } from './summary/MlbSeasonSummary';
import { TeamSimSummary } from './summary/TeamSimSummary';
import type { SummaryContext } from './summary/tileContext';
import { groupGamesByMonth } from './simMonths';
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
import { useStandingsEntries, useIdentity, hashId, label, type SimManagers } from './simStandings';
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
};

export function SimResult({ summary, challengeResult, renderSummary, onRunAgain, onTryAgain, focusAbbr, onFocusChange, ownTeamKeys, inProgressLabel, header = 'full', fullWidth = false, isNested = false, tabsStart, managers, hasRealClubs = true }: Props) {
    const identityFor = useIdentity(summary);
    const clubAbbr = focusAbbr ?? summary.team?.replaced_abbr ?? Object.keys(summary.identities)[0] ?? '';
    const { team, games } = useClubSeason(summary, clubAbbr);
    const teamKey = team?.replaced_abbr ?? clubAbbr;

    // THE TEAM PERFORMANCE TAB'S PICK, UNTIL THE PAGE ITSELF MOVES TO ANOTHER TEAM
    const [picked, setPicked] = useState<{ from: string; teamKey: string } | null>(null);
    const performanceKey = picked?.from === teamKey ? picked.teamKey : teamKey;
    const selectTeam = onFocusChange ?? ((abbr: string) => setPicked({ from: teamKey, teamKey: abbr }));

    const leagueStatsKpis = useMemo(() => buildLeagueStatsKpis(summary.league_totals), [summary.league_totals]);
    const standingsEntries = useStandingsEntries(summary, managers);
    const canReplayPostseason = useMemo(() => buildReplayRounds(summary).length > 0, [summary]);
    const [isReplayOpen, setIsReplayOpen] = useState(false);

    // A tile lower down the Summary can open another tab, so its tab row comes back into view
    const [tab, setTab] = useState('summary');
    const [tabList, setTabList] = useState<HTMLDivElement | null>(null);
    const openTab = useCallback((next: string) => {
        setTab(next);
        tabList?.scrollIntoView({ block: 'nearest' });
    }, [tabList]);
    const openReplay = useCallback(() => setIsReplayOpen(true), []);

    const gamesByMonth = useMemo(() => groupGamesByMonth(games), [games]);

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
                    <div className="flex flex-wrap gap-1 mb-4">
                        {games.map((game, i) => (
                            <div
                                key={i}
                                title={`${game.date} ${game.is_home ? 'vs' : '@'} ${label(identityFor(game.opponent), game.opponent)} — ${game.runs_scored}-${game.runs_allowed}`}
                                className={`h-4 w-4 rounded-control ${game.is_win ? 'bg-(--showdown-blue-fill)' : 'bg-(--background-quaternary)'}`}
                            />
                        ))}
                    </div>
                    <div className="overflow-x-auto scrollbar-hide border border-(--divider) rounded-card">
                        <table className="w-full text-[12px] whitespace-nowrap">
                            <thead>
                                <tr className="text-(--text-tertiary) border-b border-(--divider)">
                                    <th className="text-left font-semibold py-2 px-3">Date</th>
                                    <th className="text-left font-semibold py-2 pr-3">Opponent</th>
                                    <th className="text-right font-semibold py-2 px-2">Score</th>
                                    <th className="text-right font-semibold py-2 px-2">Result</th>
                                    <th className="text-right font-semibold py-2 px-2">Record</th>
                                </tr>
                            </thead>
                            {gamesByMonth.map(month => (
                                <tbody key={month.key}>
                                    <tr className="bg-(--background-tertiary) border-y border-(--divider)">
                                        <td colSpan={5} className="py-1.5 px-2 font-bold text-(--text-primary)">
                                            {month.label} 
                                            <span className="ml-2 font-semibold tabular-nums text-(--text-tertiary)">{month.wins}-{month.losses}</span>
                                            {month.temp === 'hot' && <FaFire className="inline ml-2 -mt-0.5 text-(--error)" title="Hot month" />}
                                            {month.temp === 'cold' && <FaSnowflake className="inline ml-2 -mt-0.5 text-(--showdown-blue)" title="Cold month" />}
                                        </td>
                                    </tr>
                                    {month.games.map((game, i) => (
                                        <tr key={`${month.key}-${i}`} className="border-b border-(--divider)/50">
                                            <td className="py-1.5 pl-4 pr-3 text-(--text-tertiary)">{game.date}</td>
                                            <td className="py-1.5 pr-3 text-(--text-primary)">
                                                {game.is_home ? 'vs ' : '@ '}
                                                {label(identityFor(game.opponent), game.opponent)}
                                            </td>
                                            <td className="text-right py-1.5 px-2 tabular-nums text-(--text-secondary)">
                                                {game.runs_scored}–{game.runs_allowed}
                                            </td>
                                            <td className={`text-right py-1.5 px-2 font-bold ${game.is_win ? 'text-(--showdown-blue)' : 'text-(--text-tertiary)'}`}>
                                                {game.is_win ? 'W' : 'L'}
                                            </td>
                                            <td className="text-right py-1.5 px-2 tabular-nums text-(--text-tertiary)">
                                                {game.wins}–{game.losses}
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                            ))}
                        </table>
                    </div>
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
                    <Standings
                        standingsEntries={standingsEntries}
                        selectedTeamId={teamKey ? hashId(teamKey) : null}
                    />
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
                    <Tabs.Content value="awards" className="focus:outline-none px-2 pt-3">
                        <SimAwardsList awards={summary.awards} identities={summary.identities} />
                    </Tabs.Content>
                )}

                {/* Postseason */}
                {summary.postseason.length > 0 && (
                    <Tabs.Content value="postseason" className="focus:outline-none px-4 pt-3 flex flex-col gap-2">
                        {canReplayPostseason && (
                            <button type="button" onClick={() => setIsReplayOpen(true)} className={buttonClass('primary', 'sm', 'self-center')}>
                                <FaPlay className="text-[10px]" /> Watch the postseason
                            </button>
                        )}
                        <SimBracket summary={summary} highlightAbbr={teamKey} managers={managers} showGameResults />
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
