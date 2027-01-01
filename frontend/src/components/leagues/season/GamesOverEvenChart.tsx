import { useMemo } from 'react';
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { SeasonSimSummary } from '../../../api/sim';
import { buildGames } from '../../team_builder/sim/simClubSeason';
import type { SimManagers } from '../../team_builder/sim/simStandings';
import { SimTeamTag } from '../../team_builder/sim/summary/SimTeamTag';

const SERIES_COLORS = ['var(--series-1)', 'var(--series-2)', 'var(--series-3)', 'var(--series-4)'];

const signed = (value: number) => (value > 0 ? `+${value}` : String(value));

type Props = {
    summary: SeasonSimSummary;
    /** Up to four, the viewer's own first if it's one of them. */
    teamKeys: string[];
    mine?: string;
    managers?: SimManagers;
};

/** How many games over .500 a few teams were after each game, with the viewer's drawn heaviest. */
export function GamesOverEvenChart({ summary, teamKeys, mine, managers }: Props) {
    const { points, latest } = useMemo(() => {
        const runs = teamKeys.map(key => [0, ...buildGames(summary, key).map(game => game.wins - game.losses)]);
        const length = Math.max(...runs.map(run => run.length));
        return {
            points: Array.from({ length }, (_, game) => ({ game, ...Object.fromEntries(teamKeys.map((key, i) => [key, runs[i][game]])) })),
            latest: runs.map(run => run[run.length - 1]),
        };
    }, [summary, teamKeys]);

    return (
        <div className="flex flex-col gap-2">
            <div className="h-56">
                <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={points} margin={{ top: 8, right: 12, left: 0, bottom: 4 }}>
                        <CartesianGrid strokeDasharray="3 3" stroke="var(--divider)" vertical={false} />
                        <XAxis dataKey="game" type="number" domain={[0, 'dataMax']} tickLine={false} axisLine={{ stroke: 'var(--divider)' }} tick={{ fill: 'var(--tertiary)', fontSize: 10 }} tickMargin={6} />
                        <YAxis tickFormatter={signed} tickLine={false} axisLine={false} tick={{ fill: 'var(--tertiary)', fontSize: 10 }} width={34} />
                        <ReferenceLine y={0} stroke="var(--tertiary)" strokeDasharray="4 4" />
                        <Tooltip
                            formatter={(value, key) => [signed(Number(value)), summary.identities[String(key)]?.abbreviation ?? String(key)]}
                            labelFormatter={game => `Game ${game}`}
                            contentStyle={{ background: 'var(--background-secondary)', border: '1px solid var(--divider)', borderRadius: 5, fontSize: 11 }}
                        />
                        {teamKeys.map((key, i) => (
                            <Line key={key} type="monotone" dataKey={key} stroke={SERIES_COLORS[i]} strokeWidth={key === mine ? 3 : 1.5} dot={false} isAnimationActive={false} />
                        ))}
                    </LineChart>
                </ResponsiveContainer>
            </div>
            <ul className="flex flex-wrap gap-x-4 gap-y-1.5">
                {teamKeys.map((key, i) => (
                    <li key={key} className="flex items-center gap-1.5 text-[12px] font-semibold tabular-nums text-(--text-primary)">
                        <span aria-hidden className="h-0.75 w-4 rounded-plate" style={{ backgroundColor: SERIES_COLORS[i] }} />
                        <SimTeamTag identities={summary.identities} teamKey={key} managers={managers} />
                        {signed(latest[i])}
                    </li>
                ))}
            </ul>
        </div>
    );
}
