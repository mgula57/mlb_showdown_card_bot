import { useMemo, useState } from 'react';
import * as Tabs from '@radix-ui/react-tabs';
import {
    FaTrophy, FaChartLine, FaCalendarDays, FaBaseballBatBall,
    FaTableList, FaRankingStar, FaSitemap, FaRightLeft, FaFire, FaSnowflake,
    FaDiceD20, FaFileSignature, FaPlay,
} from 'react-icons/fa6';
import type { ChallengeStanding, SeasonSimSummary } from '../../../api/sim';
import Standings from '../../seasons/Standings';
import { SimAwardsList } from './SimAwardsList';
import { SimBracket } from './SimBracket';
import { PostseasonReplayModal } from './PostseasonReplayModal';
import { buildReplayRounds } from './postseasonReplay';
import { SimResultHeader } from './SimResultHeader';
import { SimSummaryTab } from './SimSummaryTab';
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
import { useClubSeason } from './simClubSeason';
import { radixTabTriggerClass } from '../../shared/tabStyles';
import { buttonClass } from '../../shared/buttonStyles';

const TAB_TRIGGER_CLASS = radixTabTriggerClass();

const TAB_ICON_CLASS = 'text-[12px]';

type Props = {
    summary: SeasonSimSummary;
    /** Set only when this season was a Team Challenge attempt. */
    challengeResult?: 'passed' | 'failed' | null;
    /** Where this run lands on the challenge's leaderboard - drives the callout under the
     *  headline. Present only on a challenge run. */
    challengeStanding?: ChallengeStanding | null;
    /** Challenge runs only: open the challenge's own page + scoped leaderboard. When set, the
     *  "Leaderboard" standing tile becomes a link to it. */
    onOpenChallengeLeaderboard?: () => void;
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
     *  when it still needs a line on that (see `SimResultHeader`). */
    header?: 'full' | 'slim' | 'none';
    /** Fill the host's width instead of the centered page column, inside a detail page that stretches. */
    fullWidth?: boolean;
    /** Shown beside each team in the standings and the league-wide stat tables. */
    managers?: SimManagers;
};

export function SimResult({ summary, challengeResult, challengeStanding, onOpenChallengeLeaderboard, onRunAgain, onTryAgain, focusAbbr, onFocusChange, ownTeamKeys, inProgressLabel, header = 'full', fullWidth = false, managers }: Props) {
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

    const gamesByMonth = useMemo(() => {
        type MonthGroup = { key: string; label: string; games: typeof games; wins: number; losses: number; temp: 'hot' | 'cold' | null };
        const groups: MonthGroup[] = [];
        for (const game of games) {
            const d = new Date(`${game.date}T00:00:00`);
            const key = `${d.getFullYear()}-${d.getMonth()}`;
            let group = groups.length > 0 && groups[groups.length - 1].key === key ? groups[groups.length - 1] : null;
            if (!group) {
                group = { key, label: d.toLocaleDateString(undefined, { month: 'long' }), games: [], wins: 0, losses: 0, temp: null };
                groups.push(group);
            }
            group.games.push(game);
            if (game.is_win) group.wins += 1;
            else group.losses += 1;
        }

        // Fold a short leading/trailing month (spring-training tail in March, Game 163 / early
        // October) into its neighbor so the schedule isn't broken up by a two-game "month".
        const MIN_MONTH_GAMES = 15;
        const merge = (into: MonthGroup, other: MonthGroup, prepend: boolean) => {
            into.games = prepend ? [...other.games, ...into.games] : [...into.games, ...other.games];
            into.wins += other.wins;
            into.losses += other.losses;
            into.label = prepend ? `${other.label} / ${into.label}` : `${into.label} / ${other.label}`;
        };
        if (groups.length > 1 && groups[0].games.length < MIN_MONTH_GAMES) {
            merge(groups[1], groups[0], true);
            groups.shift();
        }
        if (groups.length > 1 && groups[groups.length - 1].games.length < MIN_MONTH_GAMES) {
            merge(groups[groups.length - 2], groups[groups.length - 1], false);
            groups.pop();
        }

        // Flag a month hot/cold once its win% clears ~.575 / .425 — near-.500 months stay unmarked.
        for (const group of groups) {
            const total = group.wins + group.losses;
            const pct = total > 0 ? group.wins / total : 0.5;
            group.temp = pct >= 0.575 ? 'hot' : pct <= 0.425 ? 'cold' : null;
        }
        return groups;
    }, [games]);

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

    return (
        <div className={`flex flex-col gap-3 w-full md:px-4 ${header === 'none' ? 'pb-4' : 'py-4'} ${fullWidth ? '' : 'max-w-4xl lg:max-w-7xl mx-auto'}`}>
            {header !== 'none' && (
                <SimResultHeader
                    summary={summary}
                    team={team}
                    variant={header}
                    manager={managers?.[teamKey]}
                    inProgressLabel={inProgressLabel}
                    challengeResult={challengeResult}
                    challengeStanding={challengeStanding}
                    onOpenChallengeLeaderboard={onOpenChallengeLeaderboard}
                    action={onTryAgain ? { label: 'Edit and try again', onClick: onTryAgain } : onRunAgain && { label: 'Run again', onClick: onRunAgain }}
                />
            )}

            <Tabs.Root defaultValue="summary" className="flex flex-col">
                <Tabs.List className="flex px-3 border-b border-(--divider) gap-x-1 py-1 overflow-x-auto scrollbar-hide">
                    <Tabs.Trigger value="summary" className={TAB_TRIGGER_CLASS}><FaChartLine className={TAB_ICON_CLASS} />Summary</Tabs.Trigger>
                    <Tabs.Trigger value="schedule" className={TAB_TRIGGER_CLASS}><FaCalendarDays className={TAB_ICON_CLASS} />Schedule</Tabs.Trigger>
                    {summary.postseason.length > 0 && (
                        <Tabs.Trigger value="postseason" className={TAB_TRIGGER_CLASS}><FaSitemap className={TAB_ICON_CLASS} />Postseason</Tabs.Trigger>
                    )}
                    {hasAwards && (
                        <Tabs.Trigger value="awards" className={TAB_TRIGGER_CLASS}><FaTrophy className={TAB_ICON_CLASS} />Awards</Tabs.Trigger>
                    )}
                    <Tabs.Trigger value="team_performance" className={TAB_TRIGGER_CLASS}><FaBaseballBatBall className={TAB_ICON_CLASS} />Team Performance</Tabs.Trigger>
                    <Tabs.Trigger value="standings" className={TAB_TRIGGER_CLASS}><FaTableList className={TAB_ICON_CLASS} />Standings</Tabs.Trigger>
                    <Tabs.Trigger value="leaders" className={TAB_TRIGGER_CLASS}><FaRankingStar className={TAB_ICON_CLASS} />League Leaders</Tabs.Trigger>
                    <Tabs.Trigger value="league_stats" className={TAB_TRIGGER_CLASS}><FaDiceD20 className={TAB_ICON_CLASS} />League Stats</Tabs.Trigger>
                    {hasTransactions && (
                        <Tabs.Trigger value="transactions" className={TAB_TRIGGER_CLASS}><FaRightLeft className={TAB_ICON_CLASS} />Transactions</Tabs.Trigger>
                    )}
                    {hasOffseasonMoves && (
                        <Tabs.Trigger value="offseason_moves" className={TAB_TRIGGER_CLASS}><FaFileSignature className={TAB_ICON_CLASS} />Offseason Moves</Tabs.Trigger>
                    )}

                </Tabs.List>

                {/* Summary */}
                <Tabs.Content value="summary" className="focus:outline-none px-4 pt-3">
                    <SimSummaryTab summary={summary} teamKey={teamKey} hasKpisAbove={header === 'full'} managers={managers} />
                </Tabs.Content>

                {/* Schedule */}
                <Tabs.Content value="schedule" className="focus:outline-none px-4 pt-3">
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
                    <SimRecordComparison summary={summary} focusAbbr={teamKey} />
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
                        <SimTransactionsTab summary={summary} teamKey={teamKey} />
                    </Tabs.Content>
                )}

                {/* Offseason Moves */}
                {hasOffseasonMoves && (
                    <Tabs.Content value="offseason_moves" className="focus:outline-none px-4 pt-3">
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

/** Placeholder shaped like `SimResult` (header, two panels) while a finished
 *  sim's summary loads, shared by the team and season sim views. */
export function SimResultSkeleton() {
    return (
        <div aria-label="Loading results" className="flex flex-col gap-4 py-4 max-w-4xl lg:max-w-7xl mx-auto w-full md:px-4 animate-pulse">
            <div className="@container px-4">
                <div className="flex items-center justify-between gap-5">
                    <div className="space-y-2 @5xl:w-60">
                        <div className="h-3 w-40 rounded-plate bg-(--background-tertiary)" />
                        <div className="h-5 w-48 rounded-plate bg-(--background-tertiary)" />
                        <div className="h-7 w-24 rounded-plate bg-(--background-tertiary)" />
                    </div>
                    <div className="hidden @5xl:grid flex-1 grid-cols-6 gap-2">
                        {Array.from({ length: 6 }, (_, i) => <div key={i} className="h-16 rounded-card bg-(--background-tertiary)" />)}
                    </div>
                    <div className="h-16 w-36 rounded-card bg-(--background-tertiary)" />
                </div>
            </div>
            <div className="px-4 grid md:grid-cols-2 gap-3">
                <div className="h-64 rounded-card bg-(--background-tertiary)" />
                <div className="h-64 rounded-card bg-(--background-tertiary)" />
            </div>
        </div>
    );
}
