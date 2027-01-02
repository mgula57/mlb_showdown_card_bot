import { useMemo, type ReactNode } from 'react';
import type { ColumnDef } from '@tanstack/react-table';
import { fetchTeamReport, type LeagueSeason, type LeagueState, type LeagueTeamReport, type ReportCard } from '../../../api/leagues';
import { ordinal } from '../../../functions/formatters';
import { usePolling } from '../../../hooks/usePolling';
import { BasicDataTable } from '../../shared/BasicDataTable';
import CustomSelect from '../../shared/CustomSelect';
import { EmptyState } from '../../shared/EmptyState';
import { Heading } from '../../shared/Heading';
import { InlineError } from '../../shared/InlineError';
import { Plate } from '../../shared/Plate';
import { StatTile } from '../../shared/StatTile';
import { Tabs } from '../../shared/Tabs';
import { TeamChip } from '../../shared/TeamChip';
import { ManagerName } from '../../shared/ManagerName';
import { formatStat } from '../../team_builder/sim/simStatColumns';
import { ViewTeamButton } from '../LeagueTeamLink';
import { leagueTeamIdentity, seasonName } from '../leagueUi';
import { TestSeasonPlate } from '../season/SeasonLabel';
import { signed, signedColor } from '../../team_builder/sim/summary/recordGap';
import { FINISH_LABEL, VERDICT, signedRuns, winLoss } from './reportLabels';
import { playerColumn } from './playerColumn';
import { ReportSkeleton } from './ReportSkeleton';
import { CardTotals } from './CardTotals';
import { DefenseRuns } from './DefenseRuns';
import { EstimatesExplainer } from './EstimatesExplainer';
import { MonthlyRecord } from './MonthlyRecord';
import { SpotRuns } from './SpotRuns';
import { TeamUsageTables } from './TeamUsageTables';

const VIEWS = [
    { id: 'performance', label: 'Performance' },
    { id: 'cards', label: 'Cards' },
    { id: 'usage', label: 'Usage' },
] as const;
type ReportView = typeof VIEWS[number]['id'];

type Props = {
    state: LeagueState;
    season: LeagueSeason;
    token: string;
    /** From the URL. Null for the latest season played. */
    seasonNumber: number | null;
    /** From the URL. Null for my first team. */
    slotId: string | null;
    /** From the URL. Anything unknown shows performance. */
    view: string | undefined;
    onSelect: (seasonNumber: number, slotId: string, view: ReportView) => void;
    onOpenPlayer: (cardId: string) => void;
};

/** The Scouting tab: how one team's season went and why. Anyone who can see the league can read any team's. */
export function LeagueTeamReportTab({ state, season, token, seasonNumber, slotId, view, onSelect, onOpenPlayer }: Props) {
    const { league, teams, my_slot_ids: mySlotIds } = state;
    const latestPlayed = season.last_day > 0 ? season.season_number : season.season_number - 1;
    const shownSeason = seasonNumber !== null && seasonNumber <= latestPlayed ? seasonNumber : latestPlayed;
    const shownSlot = teams.find(team => team.slot_id === slotId)?.slot_id ?? mySlotIds.find(id => teams.some(team => team.slot_id === id)) ?? teams[0]?.slot_id;
    const activeView = VIEWS.find(({ id }) => id === view)?.id ?? 'performance';
    const canLoad = latestPlayed > 0 && !!shownSlot;

    const { data: report, error } = usePolling<LeagueTeamReport | null>(
        () => (canLoad ? fetchTeamReport(token, league.league_id, shownSeason, shownSlot) : Promise.resolve(null)),
        null,
        // The season being played changes with every sim
        [league.league_id, shownSeason, shownSlot, shownSeason === season.season_number ? season.last_day : null],
    );

    if (!canLoad) {
        return <EmptyState size="panel" title="No games yet.">Every team gets a scouting report here once the first games are played.</EmptyState>;
    }

    return (
        <div className="flex flex-col gap-6">
            <div className="flex flex-wrap gap-2">
                <CustomSelect
                    size="sm"
                    className="w-60 max-sm:flex-1"
                    value={shownSlot}
                    onChange={id => onSelect(shownSeason, id, activeView)}
                    options={teams.map(team => ({ value: team.slot_id, label: team.name }))}
                />
                <CustomSelect
                    size="sm"
                    className="w-44"
                    value={String(shownSeason)}
                    onChange={value => onSelect(Number(value), shownSlot, activeView)}
                    options={state.seasons.filter(option => option.season_number <= latestPlayed).reverse().map(option => ({
                        value: String(option.season_number), label: seasonName(option), trailing: option.is_test && <TestSeasonPlate />,
                    }))}
                />
            </div>
            {error ? <InlineError size="md">{error}</InlineError> : report ? (
                <Report
                    leagueId={league.league_id}
                    report={report}
                    view={activeView}
                    onViewChange={next => onSelect(shownSeason, shownSlot, next)}
                    onOpenPlayer={onOpenPlayer}
                />
            ) : <ReportSkeleton tiles={8} />}
        </div>
    );
}

type ReportProps = { leagueId: string; report: LeagueTeamReport; view: ReportView; onViewChange: (view: ReportView) => void; onOpenPlayer: (cardId: string) => void };

/** The team's name over the report's own tabs, then the one that's open. */
function Report({ leagueId, report, view, onViewChange, onOpenPlayer }: ReportProps) {
    const { team, usage } = report;
    return (
        <div className="flex flex-col gap-5">
            <header className="flex flex-col gap-3">
                <div className="flex flex-wrap items-center gap-2 min-w-0">
                    <TeamChip team={leagueTeamIdentity(team)} />
                    <Heading level="section" as="h2">{team.name}</Heading>
                    {team.finish && <Plate size="sm" variant={team.finish === 'CHAMPION' ? 'navy' : 'outline'}>{FINISH_LABEL[team.finish]}</Plate>}
                    <ManagerName manager={team.manager} />
                    <div className="ml-auto"><ViewTeamButton leagueId={leagueId} team={team} /></div>
                </div>
                <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-1 border-b border-(--divider)">
                    <Tabs<ReportView> tabs={[...VIEWS]} value={view} onChange={onViewChange} size="sm" hideBorder />
                    {view !== 'usage' && <EstimatesExplainer report={report} />}
                </div>
            </header>
            {view === 'performance' && (
                <>
                    <SeasonRecord report={report} />
                    <Runs report={report} onOpenPlayer={onOpenPlayer} />
                </>
            )}
            {view === 'cards' && <Cards report={report} onOpenPlayer={onOpenPlayer} />}
            {view === 'usage' && <TeamUsageTables usage={usage} team={team} onOpenPlayer={onOpenPlayer} />}
        </div>
    );
}

function SeasonRecord({ report }: { report: LeagueTeamReport }) {
    const { team, record } = report;
    const hasMonths = record.months.length > 1;
    return (
        <div className="flex flex-col gap-3">
            <p className="text-[13px] text-(--text-secondary)">{recordSummary(report)}</p>
            <div className={`grid gap-3 ${hasMonths ? 'xl:grid-cols-2' : ''}`}>
                <div className={`grid grid-cols-2 sm:grid-cols-4 gap-2 ${hasMonths ? '' : 'lg:grid-cols-8'}`}>
                    <StatTile label="Record" value={winLoss(team)} />
                    <StatTile label={`Runs for, ${ordinal(record.runs_scored_rank)}`} value={team.runs_scored} />
                    <StatTile label={`Against, ${ordinal(record.runs_allowed_rank)}`} value={team.runs_allowed} />
                    <StatTile label="Expected wins" value={record.expected_wins} />
                    <StatTile label="One-run games" value={winLoss(record.splits.one_run)} />
                    <StatTile label="Vs winning teams" value={winLoss(record.splits.winning_teams)} />
                    <StatTile label="Home" value={winLoss(record.splits.home)} />
                    <StatTile label="Road" value={winLoss(record.splits.road)} />
                </div>
                {hasMonths && <MonthlyRecord months={record.months} />}
            </div>
        </div>
    );
}

type ViewProps = { report: LeagueTeamReport; onOpenPlayer: (cardId: string) => void };

function Runs({ report: { spots, defense, team_count: teamCount }, onOpenPlayer }: ViewProps) {
    const barScale = Math.max(...[...spots, ...(defense ?? [])].map(({ runs }) => Math.abs(runs)), 1);
    return (
        <>
            <ReportSection title="Where runs were won and lost" description={<>
                Runs against the league's average at each position, worst first. The tag says whether the cards or the dice had more to do with it.
                {defense && " Hitters' runs include their defense, and pitchers' leave out the defense behind them."}
            </>}>
                <SpotRuns spots={spots} teamCount={teamCount} scale={barScale} onOpenPlayer={onOpenPlayer} />
            </ReportSection>
            <ReportSection title="Defense" description={defense && <>
                Runs saved on steals, double plays and extra bases, against the league's average for as many chances. Runners who stay put count too, so a strong arm gets credit for the steals nobody tries. Luck includes how fast the runners were.
                The names are the regulars, and each fielder's own number is in the Cards tab. The luck stays with the team, since the dice don't say who made the play.
            </>}>
                {defense
                    ? <DefenseRuns defense={defense} spots={spots} teamCount={teamCount} scale={barScale} onOpenPlayer={onOpenPlayer} />
                    : <EmptyState size="inline">Defense wasn't tracked when this season was played.</EmptyState>}
            </ReportSection>
        </>
    );
}

function Cards({ report: { cards, team }, onOpenPlayer }: ViewProps) {
    return (
        <ReportSection title="Card by card" description={<>
            Chart OPS is what the card should have hit, or allowed, against the teams in this league. Card and luck add up to its runs.
            {cards.some(card => card.sim_points !== null) && (
                <> Sim PTS is what the card cost, plus or minus its luck at the league's going rate for a run.</>
            )}
        </>}>
            <CardTotals cards={cards} />
            <ReportCards cards={cards} team={team} onOpenPlayer={onOpenPlayer} />
        </ReportSection>
    );
}

function ReportSection({ title, description, children }: { title: string; description?: ReactNode; children: ReactNode }) {
    return (
        <section className="flex flex-col gap-2">
            <Heading level="panel" as="h3">{title}</Heading>
            {description && <p className="max-w-5xl text-[13px] text-(--text-secondary)">{description}</p>}
            {children}
        </section>
    );
}

/** One line on whether the record matches how the team played. */
function recordSummary({ team, record }: LeagueTeamReport): string {
    const gap = team.wins - record.expected_wins;
    const pointed = `Runs scored and allowed point to ${record.expected_wins} wins`;
    if (Math.abs(gap) <= Math.max(1, Math.round((team.wins + team.losses) / 54))) return `${pointed}, about what actually happened.`;
    return gap > 0 ? `${pointed}. The team won ${gap} more than that, so some of the record was luck.`
        : `${pointed}. The team won ${-gap} fewer than that, so they were better than their record.`;
}

function ReportCards({ cards, team, onOpenPlayer }: { cards: ReportCard[]; team: LeagueTeamReport['team']; onOpenPlayer: (cardId: string) => void }) {
    const columns = useMemo<ColumnDef<ReportCard, unknown>[]>(() => {
        const number = 'text-right tabular-nums';
        const runs = (key: 'runs' | 'card_runs' | 'luck_runs', header: string): ColumnDef<ReportCard, unknown> => ({
            accessorKey: key, header, meta: { className: number },
            cell: ({ row }) => <span className={key === 'runs' ? `font-bold ${signedColor(row.original.runs)}` : ''}>{signedRuns(row.original[key])}</span>,
        });
        return [
            playerColumn<ReportCard>(team),
            { id: 'spots', accessorFn: card => card.spots.join(', '), header: 'Played' },
            { id: 'line', accessorFn: card => card.stats.pa, header: 'Line', cell: ({ row }) => <span className="whitespace-nowrap tabular-nums">{statLine(row.original)}</span> },
            { accessorKey: 'ops', header: 'OPS', meta: { className: number }, cell: ({ row }) => formatStat('ops', row.original.ops) },
            { id: 'expected_ops', accessorFn: card => card.expected_ops ?? undefined, header: 'Chart OPS', meta: { className: `${number} whitespace-nowrap` }, cell: ({ row }) => formatStat('ops', row.original.expected_ops ?? undefined) },
            runs('runs', 'Runs'),
            runs('card_runs', 'Card'),
            runs('luck_runs', 'Luck'),
            ...(cards.some(card => card.fielding_runs !== null) ? [{
                id: 'fielding_runs', accessorFn: card => card.fielding_runs ?? undefined, header: 'Defense', sortUndefined: 'last', meta: { className: number },
                cell: ({ row }) => (row.original.fielding_runs === null ? '—' : signedRuns(row.original.fielding_runs)),
            } satisfies ColumnDef<ReportCard, unknown>] : []),
            ...(cards.some(card => card.sim_points !== null) ? [
                { accessorKey: 'points', header: 'PTS', meta: { className: number } } satisfies ColumnDef<ReportCard, unknown>,
                {
                    id: 'sim_points', accessorFn: card => card.sim_points ?? undefined, header: 'Sim PTS', sortUndefined: 'last', meta: { className: `${number} whitespace-nowrap` },
                    cell: ({ row: { original: card } }) => <PointsWorth points={card.points} worth={card.sim_points} />,
                } satisfies ColumnDef<ReportCard, unknown>,
            ] : []),
            { accessorKey: 'verdict', header: '', enableSorting: false, cell: ({ row }) => <Plate size="sm" variant={VERDICT[row.original.verdict].variant}>{VERDICT[row.original.verdict].label}</Plate> },
        ];
    }, [cards, team]);
    return <BasicDataTable data={cards} columns={columns} initialColumnPinning={{ left: ['name'] }} onRowClick={card => onOpenPlayer(card.card_id)} />;
}

/** Points earned, and how far that is from the card's own. */
function PointsWorth({ points, worth }: { points: number; worth: number | null }) {
    if (worth === null) return <span title="Not enough playing time">—</span>;
    const gap = worth - points;
    return <>{worth} <span className={`text-[11px] ${signedColor(gap)}`}>{signed(gap)}</span></>;
}

function statLine({ player_type, stats }: ReportCard): string {
    return player_type === 'Pitcher'
        ? `${formatStat('ip', stats.ip)} IP, ${formatStat('era', stats.era)} ERA, ${formatStat('so', stats.so)} SO`
        : `${formatStat('pa', stats.pa)} PA, ${formatStat('ba', stats.ba)}, ${formatStat('hr', stats.hr)} HR`;
}
