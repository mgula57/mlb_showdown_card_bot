import { useMemo, type ReactNode } from 'react';
import type { ColumnDef } from '@tanstack/react-table';
import type { BenchUsage, BullpenUsage, LeagueTeamReport, ReportCardIdentity, StarterUsage, TeamUsage } from '../../../api/leagues';
import { ordinal } from '../../../functions/formatters';
import { BasicDataTable } from '../../shared/BasicDataTable';
import { Eyebrow } from '../../shared/Eyebrow';
import { Heading } from '../../shared/Heading';
import { formatStat } from '../../team_builder/sim/simStatColumns';
import { playerColumn } from './playerColumn';
import { winLoss } from './reportLabels';

type Team = LeagueTeamReport['team'];
type Props = { usage: TeamUsage; team: Team; onOpenPlayer: (cardId: string) => void };

const NUMBER = 'text-right tabular-nums whitespace-nowrap';

/** How often the starters, bullpen and bench were used, and when. */
export function TeamUsageTables({ usage, team, onOpenPlayer }: Props) {
    const starters = useMemo(() => starterColumns(team), [team]);
    const bullpen = useMemo(() => bullpenColumns(team), [team]);
    const bench = useMemo(() => benchColumns(team), [team]);
    return (
        <section className="flex flex-col gap-4">
            <Heading level="panel" as="h3">Usage</Heading>
            <UsageTable title="Starting pitchers" rows={usage.starters} columns={starters} onOpenPlayer={onOpenPlayer}>
                Short starts ended before the IP on the card, and long ones went past it. A starter comes out an inning sooner for every three runs
                he gives up, and right away once he's given up five.
            </UsageTable>
            <UsageTable title="Bullpen" rows={usage.bullpen} columns={bullpen} onOpenPlayer={onOpenPlayer}>
                Ahead, tied and behind are the score when he came in, and close games are within three runs. The sim turns to its closer first
                when tied or ahead in the ninth. Otherwise it leans toward better relievers in close, late games, but rest and an even workload count too,
                so everyone gets used.
                {usage.is_entry_score_estimated && ' For relievers who came in mid-inning this season, the score is from the start of that inning.'}
            </UsageTable>
            <UsageTable title="Bench" rows={usage.bench} columns={bench} onOpenPlayer={onOpenPlayer}>
                The sim never pinch hits, so every bench game is a start on a regular's day off. Cheaper regulars and catchers get more of them, unless the league goes by real-life games played.
            </UsageTable>
        </section>
    );
}

function UsageTable<Row extends ReportCardIdentity>({ title, rows, columns, onOpenPlayer, children }: {
    title: string; rows: Row[]; columns: ColumnDef<Row, unknown>[]; onOpenPlayer: (cardId: string) => void; children: ReactNode;
}) {
    if (rows.length === 0) return null;
    return (
        <div className="flex flex-col gap-2">
            <Eyebrow>{title}</Eyebrow>
            <p className="text-[13px] text-(--text-secondary)">{children}</p>
            <BasicDataTable data={rows} columns={columns} initialColumnPinning={{ left: ['name'] }} onRowClick={card => onOpenPlayer(card.card_id)} />
        </div>
    );
}

/** A right-aligned number that sorts by its value. One that isn't known shows a dash and sorts last. */
function numberColumn<Row>(id: string, header: string, value: (row: Row) => number | null, format: (value: number, row: Row) => ReactNode = String): ColumnDef<Row, unknown> {
    return {
        id, header, accessorFn: row => value(row) ?? undefined, sortUndefined: 'last', meta: { className: NUMBER },
        cell: ({ row: { original } }) => {
            const shown = value(original);
            return shown === null ? '—' : format(shown, original);
        },
    };
}

const percent = (share: number): string => `${Math.round(share * 100)}%`;

function starterColumns(team: Team): ColumnDef<StarterUsage, unknown>[] {
    return [
        playerColumn(team),
        numberColumn('games', 'Starts', row => row.games),
        numberColumn('innings', 'IP', row => row.innings, value => formatStat('ip', value)),
        numberColumn('innings_per_game', 'IP/start', row => row.innings_per_game, value => value.toFixed(1)),
        numberColumn('card_ip', 'Card IP', row => row.card_ip),
        numberColumn('short_starts', 'Short', row => row.short_starts),
        numberColumn('long_starts', 'Long', row => row.long_starts),
        numberColumn('wins', 'W-L', row => row.wins, (_, row) => winLoss(row)),
        numberColumn('era', 'ERA', row => row.era, value => formatStat('era', value)),
    ];
}

function bullpenColumns(team: Team): ColumnDef<BullpenUsage, unknown>[] {
    return [
        playerColumn(team),
        numberColumn('games', 'G', row => row.games),
        numberColumn('innings', 'IP', row => row.innings, value => formatStat('ip', value)),
        numberColumn('innings_share', '% of pen IP', row => row.innings_share, percent),
        numberColumn('innings_per_game', 'IP/G', row => row.innings_per_game, value => value.toFixed(1)),
        numberColumn('entered', 'Usually enters', row => row.entered[0] ?? null, (_, { entered: [first, last] }) => (first === last ? ordinal(first) : `${ordinal(first)} to ${ordinal(last)}`)),
        numberColumn('ahead', 'Ahead', row => row.ahead),
        numberColumn('tied', 'Tied', row => row.tied),
        numberColumn('behind', 'Behind', row => row.behind),
        numberColumn('close', 'Close', row => row.close),
        numberColumn('back_to_back', 'Back-to-back', row => row.back_to_back),
        numberColumn('wins', 'W-L', row => row.wins, (_, row) => winLoss(row)),
        numberColumn('saves', 'SV', row => row.saves),
        numberColumn('blown_saves', 'BS', row => row.blown_saves),
        numberColumn('era', 'ERA', row => row.era, value => formatStat('era', value)),
    ];
}

function benchColumns(team: Team): ColumnDef<BenchUsage, unknown>[] {
    return [
        playerColumn(team),
        numberColumn('games', 'Starts', row => row.games),
        numberColumn('games_share', '% of games', row => row.games_share, percent),
        numberColumn('pa', 'PA', row => row.pa),
        numberColumn('ops', 'OPS', row => row.ops, value => formatStat('ops', value)),
        { id: 'positions', header: 'Started at', enableSorting: false, cell: ({ row }) => counts(row.original.positions.map(({ position, games }) => [position, games])) },
        { id: 'filled_in_for', header: 'Filled in for', enableSorting: false, cell: ({ row }) => counts(row.original.filled_in_for.map(({ name, games }) => [name, games])) },
    ];
}

/** "CA 39, DH 5" */
function counts(parts: [string, number][]): ReactNode {
    return <span className="whitespace-nowrap tabular-nums">{parts.map(([label, games]) => `${label} ${games}`).join(', ') || '—'}</span>;
}
