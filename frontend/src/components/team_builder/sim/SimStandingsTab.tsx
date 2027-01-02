import { useMemo } from 'react';
import type { SeasonSimSummary, SimTeamRecord } from '../../../api/sim';
import { EmptyState } from '../../shared/EmptyState';
import { Heading } from '../../shared/Heading';
import { SectionCard } from './SectionCard';
import { SimStandingsTable } from './SimStandingsTable';
import { RECENT_GAMES, buildGames, recordIn } from './simClubSeason';
import { buildStandings, type SimManagers, type StandingsTable } from './simStandings';
import { formatStat } from './simStatColumns';
import { GAMES_BACK_COLUMN, POINTS_COLUMN, WIN_LOSS_COLUMN, type StandingsColumn } from './standingsColumns';
import { gamesAhead, signed, signedColor } from './summary/recordGap';

const WIN_PCT_COLUMN: StandingsColumn = { label: 'Pct', title: 'Win %', isWideOnly: true, value: record => formatStat('ba', record.win_pct) };

/** How each team has played, for a summary with every team's games. A takeover or challenge run only has its own. */
function formColumns(summary: SeasonSimSummary): StandingsColumn[] {
    if ((summary.season_games?.length ?? 0) === 0) return [];
    const form = new Map(Object.values(summary.standings.divisions).flat().map(({ name }) => {
        const games = buildGames(summary, name);
        const last = games.at(-1);
        const streakStart = games.map(game => game.is_win).lastIndexOf(!last?.is_win) + 1;
        return [name, {
            recent: games.length > 0 ? recordIn(games.slice(-RECENT_GAMES)) : '-',
            streak: last ? `${last.is_win ? 'W' : 'L'}${games.length - streakStart}` : '-',
            runDiff: games.reduce((sum, game) => sum + game.runs_scored - game.runs_allowed, 0),
        }];
    }));
    // A sim that picks up a real season only has the games it played, so its run totals wouldn't match the records
    const isWholeSeason = Object.keys(summary.seeded_records ?? {}).length === 0;
    return [
        { label: 'L10', title: `Last ${RECENT_GAMES} games`, isWideOnly: true, value: record => form.get(record.name)?.recent },
        { label: 'Strk', title: 'Current streak', isWideOnly: true, value: record => form.get(record.name)?.streak },
        ...(isWholeSeason ? [{
            label: 'Diff', title: 'Runs scored minus runs allowed',
            value: (record: SimTeamRecord) => {
                const diff = form.get(record.name)?.runDiff ?? 0;
                return <span className={signedColor(diff)}>{signed(diff)}</span>;
            },
        }] : []),
    ];
}

/** Games back of the last playoff spot, with a + for the teams ahead of it. */
function wildCardGamesBack({ records, cutAfter = 1 }: StandingsTable): StandingsColumn {
    const lastIn = records[cutAfter - 1];
    return {
        ...GAMES_BACK_COLUMN, title: 'Games back of the last playoff spot',
        value: record => {
            const ahead = gamesAhead(record, lastIn);
            return ahead === 0 ? '-' : ahead > 0 ? `+${ahead}` : -ahead;
        },
    };
}

/** The divisions stacked beside the much longer wild card table, or side by side without one. */
function toColumns(tables: StandingsTable[]): StandingsTable[][] {
    const wildCard = tables.filter(table => table.isWildCard);
    return wildCard.length > 0 ? [tables.filter(table => !table.isWildCard), wildCard] : tables.map(table => [table]);
}

type Props = {
    summary: SeasonSimSummary;
    teamKey?: string;
    managers?: SimManagers;
    /** How many of each league's teams make the postseason, when that's a setting. */
    playoffSpots?: number;
    onSelectTeam?: (teamKey: string) => void;
};

/** Every team's place in the season, by league: its divisions, then its wild card race. */
export function SimStandingsTab({ summary, teamKey, managers, playoffSpots, onSelectTeam }: Props) {
    const groups = useMemo(() => buildStandings(summary, playoffSpots), [summary, playoffSpots]);
    const form = useMemo(() => formColumns(summary), [summary]);

    if (groups.every(group => group.tables.length === 0)) return <EmptyState size="inline">No standings to show.</EmptyState>;
    return (
        <div className="flex flex-col gap-6">
            {groups.map(({ title, tables }) => (
                <section key={title} className="flex flex-col gap-2">
                    {groups.length > 1 && <Heading level="panel" as="h2">{title}</Heading>}
                    <div className={`grid gap-4 items-start ${tables.length > 1 ? 'lg:grid-cols-2' : ''}`}>
                        {toColumns(tables).map(column => (
                            <div key={column[0].title} className="@container flex flex-col gap-4 min-w-0">
                                {column.map(table => (
                                    <SectionCard key={table.title} title={table.title}>
                                        <SimStandingsTable
                                            summary={summary}
                                            records={table.records}
                                            columns={[WIN_LOSS_COLUMN, WIN_PCT_COLUMN, table.isWildCard ? wildCardGamesBack(table) : GAMES_BACK_COLUMN, ...form, POINTS_COLUMN]}
                                            teamKey={teamKey}
                                            managers={managers}
                                            cutAfter={table.cutAfter}
                                            onSelectTeam={onSelectTeam}
                                        />
                                    </SectionCard>
                                ))}
                            </div>
                        ))}
                    </div>
                </section>
            ))}
        </div>
    );
}
