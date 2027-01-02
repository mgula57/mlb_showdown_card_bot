import { useMemo } from 'react';
import type { ColumnDef } from '@tanstack/react-table';
import { FaTrophy } from 'react-icons/fa6';
import type { LeagueAllTimeTeam } from '../../../api/leagues';
import { BasicDataTable } from '../../shared/BasicDataTable';
import { EmptyState } from '../../shared/EmptyState';
import { Heading } from '../../shared/Heading';
import { TeamChip } from '../../shared/TeamChip';
import { ManagerName } from '../../shared/ManagerName';
import { formatStat } from '../../team_builder/sim/simStatColumns';
import { leagueTeamIdentity, seasonName } from '../leagueUi';
import { signed, signedColor } from '../../team_builder/sim/summary/recordGap';
import { FINISH_LABEL, winLoss } from './reportLabels';

const NUMBER = 'text-right tabular-nums whitespace-nowrap';

/** Every team's seasons added up, then laid out side by side. */
export function AllTimeStandings({ teams }: { teams: LeagueAllTimeTeam[] }) {
    const totals = useMemo<ColumnDef<LeagueAllTimeTeam, unknown>[]>(() => {
        const count = (key: 'championships' | 'pennants' | 'division_titles' | 'playoff_trips' | 'runs_scored' | 'runs_allowed', header: string): ColumnDef<LeagueAllTimeTeam, unknown> =>
            ({ accessorKey: key, header, meta: { className: NUMBER } });
        const wins = (team: LeagueAllTimeTeam) => finished(team).map(season => season.wins);
        const seasonWins = (id: string, header: string, value: (wins: number[]) => number): ColumnDef<LeagueAllTimeTeam, unknown> => ({
            id, header, meta: { className: NUMBER },
            accessorFn: team => (finished(team).length > 0 ? value(wins(team)) : undefined),
            cell: ({ getValue }) => { const amount = getValue() as number | undefined; return amount === undefined ? '—' : Math.round(amount); },
        });
        return [
            TEAM_COLUMN,
            { id: 'record', accessorFn: team => team.wins, header: 'W-L', meta: { className: NUMBER }, cell: ({ row }) => winLoss(row.original) },
            { accessorKey: 'win_pct', header: 'Pct', meta: { className: NUMBER }, cell: ({ row }) => formatStat('ba', row.original.win_pct) },
            count('championships', 'Titles'),
            count('pennants', 'Pennants'),
            // Only a league that splits into divisions has them to win
            ...(teams.some(team => team.division_titles > 0) ? [count('division_titles', 'Division')] : []),
            count('playoff_trips', 'Playoffs'),
            seasonWins('average', 'Avg wins', all => all.reduce((sum, value) => sum + value, 0) / all.length),
            seasonWins('best', 'Best', all => Math.max(...all)),
            seasonWins('worst', 'Worst', all => Math.min(...all)),
            count('runs_scored', 'Runs for'),
            count('runs_allowed', 'Against'),
            {
                id: 'run_diff', header: '+/-', meta: { className: NUMBER },
                accessorFn: team => team.runs_scored - team.runs_allowed,
                cell: ({ getValue }) => { const diff = getValue() as number; return <span className={signedColor(diff)}>{signed(diff)}</span>; },
            },
        ];
    }, [teams]);

    const bySeason = useMemo<ColumnDef<LeagueAllTimeTeam, unknown>[]>(() => {
        const names = new Map(teams.flatMap(team => team.seasons.map(season => [season.season_number, season.season_name] as const)));
        const seasons = [...names].sort(([a], [b]) => b - a);
        return [TEAM_COLUMN, ...seasons.map<ColumnDef<LeagueAllTimeTeam, unknown>>(([number, name]) => ({
            id: `s${number}`, header: seasonName({ season_number: number, name }), meta: { className: 'whitespace-nowrap' },
            accessorFn: team => team.seasons.find(season => season.season_number === number)?.wins,
            cell: ({ row }) => {
                const season = row.original.seasons.find(({ season_number }) => season_number === number);
                return season && (
                    <div>
                        <div className="flex items-center gap-1.5 font-semibold tabular-nums text-(--text-primary)">
                            {winLoss(season)}
                            {season.finish === 'CHAMPION' && <FaTrophy role="img" aria-label="Champion" className="text-[11px] text-(--gold)" />}
                        </div>
                        <div className="text-[11px] text-(--text-tertiary)">{season.finish ? FINISH_LABEL[season.finish] : season.status === 'complete' ? 'Missed playoffs' : 'In progress'}</div>
                        <div className="flex"><ManagerName manager={season.manager} /></div>
                    </div>
                );
            },
        }))];
    }, [teams]);

    if (teams.length === 0) return <EmptyState size="inline">No standings yet. Test seasons don't count here.</EmptyState>;
    return (
        <div className="flex flex-col gap-6">
            <section className="flex flex-col gap-2">
                <Heading level="panel" as="h3">All-time standings</Heading>
                <BasicDataTable data={teams} columns={totals} initialColumnPinning={{ left: ['team'] }} />
            </section>
            <section className="flex flex-col gap-2">
                <Heading level="panel" as="h3">Season by season</Heading>
                <BasicDataTable data={teams} columns={bySeason} initialColumnPinning={{ left: ['team'] }} />
            </section>
        </div>
    );
}

const finished = (team: LeagueAllTimeTeam) => team.seasons.filter(season => season.status === 'complete');

const TEAM_COLUMN: ColumnDef<LeagueAllTimeTeam, unknown> = {
    id: 'team', accessorFn: team => team.latest.name, header: 'Team', meta: { className: 'whitespace-nowrap' },
    cell: ({ row: { original: { latest } } }) => (
        <div className="flex items-center gap-2">
            <TeamChip size="sm" team={leagueTeamIdentity(latest)} />
            <span className="hidden sm:block max-w-44 truncate font-semibold text-(--text-primary)">{latest.name}</span>
            <ManagerName manager={latest.manager} className="max-w-32" />
        </div>
    ),
};
