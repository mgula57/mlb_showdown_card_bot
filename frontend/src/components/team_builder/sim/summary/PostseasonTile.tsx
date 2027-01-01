import { useMemo } from 'react';
import type { SeasonSimSummary, SimSeriesLine } from '../../../../api/sim';
import { roundLabel } from '../roundLabel';
import { SectionCard, type SectionAction } from '../SectionCard';
import type { SimManagers } from '../simStandings';
import { SimTeamTag } from './SimTeamTag';

type SeriesBoxProps = {
    series: SimSeriesLine;
    /** Whose side the result is told from. */
    teamKey: string;
    summary: SeasonSimSummary;
    managers?: SimManagers;
    /** Names both teams, for a series the page's own team isn't in. */
    showsBoth?: boolean;
};

function seriesResult(wins: number, losses: number, isDecided: boolean, isWon: boolean): string {
    if (isDecided) return `${isWon ? 'Won' : 'Lost'} ${wins}-${losses}`;
    if (wins + losses === 0) return 'Up next';
    return `${wins === losses ? 'Tied' : wins > losses ? 'Up' : 'Down'} ${wins}-${losses}`;
}

function SeriesBox({ series, teamKey, summary, managers, showsBoth = false }: SeriesBoxProps) {
    const isHome = series.home_team === teamKey;
    const opponent = isHome ? series.away_team : series.home_team;
    const [wins, losses] = isHome ? [series.home_team_wins, series.away_team_wins] : [series.away_team_wins, series.home_team_wins];
    const isWon = series.winner === teamKey;
    return (
        <div className={`flex flex-col gap-1 min-w-0 rounded-card border px-3 py-2 ${isWon ? 'border-(--showdown-blue)' : 'border-(--divider)'}`}>
            <span className="text-[11px] text-(--text-tertiary)">{roundLabel(series.round, series.league)}</span>
            {showsBoth && <SimTeamTag identities={summary.identities} teamKey={teamKey} managers={managers} />}
            <span className={`font-display-upright text-xl leading-6 tabular-nums ${isWon ? 'text-(--showdown-blue)' : 'text-(--text-primary)'}`}>
                {seriesResult(wins, losses, !!series.winner, isWon)}
            </span>
            <span className="flex items-center gap-1.5 min-w-0 text-[11px] text-(--text-tertiary)">
                {showsBoth && series.winner ? 'over' : 'vs'} <SimTeamTag identities={summary.identities} teamKey={opponent} managers={managers} />
            </span>
        </div>
    );
}

const SERIES_GRID_CLASS = 'grid grid-cols-[repeat(auto-fit,minmax(7.5rem,1fr))] gap-2';

type Props = {
    summary: SeasonSimSummary;
    teamKey: string;
    managers?: SimManagers;
    action?: SectionAction;
};

/** Each postseason series a team played, first to last. */
export function PostseasonTile({ summary, teamKey, managers, action }: Props) {
    const series = useMemo(
        () => summary.postseason.filter(line => line.home_team === teamKey || line.away_team === teamKey),
        [summary.postseason, teamKey],
    );
    return (
        <SectionCard title="Postseason" action={series.length > 0 ? action : undefined}>
            {series.length > 0 ? (
                <div className={SERIES_GRID_CLASS}>
                    {series.map(line => <SeriesBox key={line.round} series={line} teamKey={teamKey} summary={summary} managers={managers} />)}
                </div>
            ) : (
                <p className="text-[13px] text-(--text-tertiary) py-2">Didn't make the postseason.</p>
            )}
        </SectionCard>
    );
}

/** The last series of a postseason so far, whoever's in them: the final and what led to it, or the round being played. */
export function LastRoundsTile({ summary, managers, action }: Omit<Props, 'teamKey'>) {
    const series = useMemo(() => {
        const isSet = (line: SimSeriesLine) => !!summary.identities[line.home_team] && !!summary.identities[line.away_team];
        const ready = summary.postseason.filter(isSet);
        const current = ready.filter(line => !line.winner);
        return current.length > 0 ? current : ready.slice(-3);
    }, [summary.postseason, summary.identities]);
    return (
        <SectionCard title={series.some(line => !line.winner) ? 'Playing Now' : 'How It Ended'} action={action}>
            <div className={SERIES_GRID_CLASS}>
                {series.map(line => (
                    <SeriesBox key={`${line.round}-${line.home_team}`} series={line} teamKey={line.winner ?? line.home_team} summary={summary} managers={managers} showsBoth />
                ))}
            </div>
        </SectionCard>
    );
}
