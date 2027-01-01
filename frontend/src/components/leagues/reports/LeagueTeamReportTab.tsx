import { useMemo } from 'react';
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
import { TeamChip } from '../../shared/TeamChip';
import { formatStat } from '../../team_builder/sim/simStatColumns';
import { ViewTeamButton } from '../LeagueTeamLink';
import { leagueTeamIdentity, managerLabel } from '../leagueUi';
import { FINISH_LABEL, VERDICT, runsColor, signedPoints, signedRuns, winLoss } from './reportLabels';
import { playerColumn } from './playerColumn';
import { ReportSkeleton } from './ReportSkeleton';
import { CardTotals } from './CardTotals';
import { DefenseRuns } from './DefenseRuns';
import { EstimatesExplainer } from './EstimatesExplainer';
import { SpotRuns } from './SpotRuns';
import { TeamUsageTables } from './TeamUsageTables';

type Props = {
    state: LeagueState;
    season: LeagueSeason;
    token: string;
    /** From the URL. Null for the latest season played. */
    seasonNumber: number | null;
    /** From the URL. Null for my first team. */
    slotId: string | null;
    onSelect: (seasonNumber: number, slotId: string) => void;
    onOpenPlayer: (cardId: string) => void;
};

/** How one team's season went and why. Anyone who can see the league can read any team's. */
export function LeagueTeamReportTab({ state, season, token, seasonNumber, slotId, onSelect, onOpenPlayer }: Props) {
    const { league, teams, my_slot_ids: mySlotIds } = state;
    const latestPlayed = season.last_day > 0 ? season.season_number : season.season_number - 1;
    const shownSeason = seasonNumber !== null && seasonNumber <= latestPlayed ? seasonNumber : latestPlayed;
    const shownSlot = teams.find(team => team.slot_id === slotId)?.slot_id ?? mySlotIds.find(id => teams.some(team => team.slot_id === id)) ?? teams[0]?.slot_id;
    const canLoad = latestPlayed > 0 && !!shownSlot;

    const { data: report, error } = usePolling<LeagueTeamReport | null>(
        () => (canLoad ? fetchTeamReport(token, league.league_id, shownSeason, shownSlot) : Promise.resolve(null)),
        null,
        // The season being played changes with every sim
        [league.league_id, shownSeason, shownSlot, shownSeason === season.season_number ? season.last_day : null],
    );

    if (!canLoad) {
        return <EmptyState size="panel" title="No games yet.">Every team gets a report here once the first games are played.</EmptyState>;
    }

    return (
        <div className="flex flex-col gap-6">
            <div className="flex flex-wrap gap-2">
                <CustomSelect
                    size="sm"
                    className="w-60 max-sm:flex-1"
                    value={shownSlot}
                    onChange={id => onSelect(shownSeason, id)}
                    options={teams.map(team => ({ value: team.slot_id, label: team.name }))}
                />
                <CustomSelect
                    size="sm"
                    className="w-36"
                    value={String(shownSeason)}
                    onChange={value => onSelect(Number(value), shownSlot)}
                    options={Array.from({ length: latestPlayed }, (_, i) => ({ value: String(latestPlayed - i), label: `Season ${latestPlayed - i}` }))}
                />
            </div>
            {error ? <InlineError size="md">{error}</InlineError> : report ? <Report leagueId={league.league_id} report={report} onOpenPlayer={onOpenPlayer} /> : <ReportSkeleton tiles={8} />}
        </div>
    );
}

function Report({ leagueId, report, onOpenPlayer }: { leagueId: string; report: LeagueTeamReport; onOpenPlayer: (cardId: string) => void }) {
    const { team, record, spots, defense, cards, usage, team_count: teamCount } = report;
    const barScale = Math.max(...[...spots, ...(defense ?? [])].map(({ runs }) => Math.abs(runs)), 1);
    return (
        <>
            <section className="flex flex-col gap-3">
                <div className="flex flex-wrap items-center gap-2 min-w-0">
                    <TeamChip team={leagueTeamIdentity(team)} />
                    <Heading level="section" as="h2">{team.name}</Heading>
                    {team.finish && <Plate size="sm" variant={team.finish === 'CHAMPION' ? 'navy' : 'outline'}>{FINISH_LABEL[team.finish]}</Plate>}
                    <span className="text-[12px] text-(--text-tertiary)">{managerLabel(team)}</span>
                    <div className="ml-auto"><ViewTeamButton leagueId={leagueId} team={team} /></div>
                </div>
                <p className="text-[13px] text-(--text-secondary)">{recordSummary(report)}</p>
                <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2">
                    <StatTile label="Record" value={winLoss(team)} />
                    <StatTile label={`Runs for, ${ordinal(record.runs_scored_rank)}`} value={team.runs_scored} />
                    <StatTile label={`Against, ${ordinal(record.runs_allowed_rank)}`} value={team.runs_allowed} />
                    <StatTile label="Expected wins" value={record.expected_wins} />
                    <StatTile label="One-run games" value={winLoss(record.splits.one_run)} />
                    <StatTile label="Vs winning teams" value={winLoss(record.splits.winning_teams)} />
                    <StatTile label="Home" value={winLoss(record.splits.home)} />
                    <StatTile label="Road" value={winLoss(record.splits.road)} />
                </div>
                {record.months.length > 1 && (
                    <div className="flex gap-x-5 gap-y-2 flex-wrap justify-center rounded-card border border-(--divider) bg-(--background-secondary) px-3 py-2">
                        {record.months.map(({ month, ...split }) => (
                            <StatTile key={month} size="inline" label={new Date(2000, month - 1, 1).toLocaleDateString(undefined, { month: 'short' })} value={winLoss(split)} />
                        ))}
                    </div>
                )}
            </section>

            <EstimatesExplainer report={report} />

            <section className="flex flex-col gap-2">
                <Heading level="panel" as="h3">Where runs were won and lost</Heading>
                <p className="text-[13px] text-(--text-secondary)">
                    Runs against the league's average at each position, worst first. The tag says whether the cards or the dice had more to do with it.
                    {defense && " Hitters' runs include their defense, and pitchers' leave out the defense behind them."}
                </p>
                <SpotRuns spots={spots} teamCount={teamCount} scale={barScale} />
            </section>

            <section className="flex flex-col gap-2">
                <Heading level="panel" as="h3">Defense</Heading>
                {defense ? (
                    <>
                        <p className="text-[13px] text-(--text-secondary)">
                            Runs saved on steals, double plays and extra bases, against the league's average for as many chances. Luck includes how fast the runners were.
                            Each fielder's own number is in Card by card. The luck stays with the team, since the dice don't say who made the play.
                        </p>
                        <DefenseRuns defense={defense} teamCount={teamCount} scale={barScale} />
                    </>
                ) : <EmptyState size="inline">Defense wasn't tracked when this season was played.</EmptyState>}
            </section>

            <section className="flex flex-col gap-2">
                <Heading level="panel" as="h3">Card by card</Heading>
                <p className="text-[13px] text-(--text-secondary)">
                    Chart OPS is what the card should have hit, or allowed, against the teams in this league. Card and luck add up to its runs.
                    {cards.some(card => card.sim_points !== null) && (
                        <> Sim PTS is what the card cost, plus or minus its luck at the league's going rate for a run.</>
                    )}
                </p>
                <CardTotals cards={cards} />
                <ReportCards cards={cards} team={team} onOpenPlayer={onOpenPlayer} />
            </section>

            <TeamUsageTables usage={usage} team={team} onOpenPlayer={onOpenPlayer} />
        </>
    );
}

/** One line on whether the record matches how the team played. */
function recordSummary({ team, record }: LeagueTeamReport): string {
    const gap = team.wins - record.expected_wins;
    const pointed = `The runs they scored and allowed point to ${record.expected_wins} wins`;
    if (Math.abs(gap) <= Math.max(1, Math.round((team.wins + team.losses) / 54))) return `${pointed}, about what they got.`;
    return gap > 0 ? `${pointed}. They won ${gap} more than that, so some of the record was luck.`
        : `${pointed}. They won ${-gap} fewer than that, so they were better than their record.`;
}

function ReportCards({ cards, team, onOpenPlayer }: { cards: ReportCard[]; team: LeagueTeamReport['team']; onOpenPlayer: (cardId: string) => void }) {
    const columns = useMemo<ColumnDef<ReportCard, unknown>[]>(() => {
        const number = 'text-right tabular-nums';
        const runs = (key: 'runs' | 'card_runs' | 'luck_runs', header: string): ColumnDef<ReportCard, unknown> => ({
            accessorKey: key, header, meta: { className: number },
            cell: ({ row }) => <span className={key === 'runs' ? `font-bold ${runsColor(row.original.runs)}` : ''}>{signedRuns(row.original[key])}</span>,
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
    return <>{worth} <span className={`text-[11px] ${runsColor(gap)}`}>{signedPoints(gap)}</span></>;
}

function statLine({ player_type, stats }: ReportCard): string {
    return player_type === 'Pitcher'
        ? `${formatStat('ip', stats.ip)} IP, ${formatStat('era', stats.era)} ERA, ${formatStat('so', stats.so)} SO`
        : `${formatStat('pa', stats.pa)} PA, ${formatStat('ba', stats.ba)}, ${formatStat('hr', stats.hr)} HR`;
}
