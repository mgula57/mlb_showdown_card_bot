import { FaTrophy } from 'react-icons/fa6';
import type { SeasonSimSummary, SimPostseasonGameLine, SimSeriesLine } from '../../../api/sim';
import { fallbackIdentity, fromSimTeamIdentity } from '../../../domain/adapters/fromSim';
import { EmptyState } from '../../shared/EmptyState';
import { TeamChip } from '../../shared/TeamChip';
import { seriesMvp } from './postseasonSeries';
import { roundLabel } from './roundLabel';
import { SectionCard } from './SectionCard';
import { formatGameDate } from './simMonths';
import { label, useIdentity, type SimManagers } from './simStandings';
import { StarterChip } from './StarterChip';
import { SimTeamTag } from './summary/SimTeamTag';
import type { useCardLinks } from './useCardLinks';

type Props = {
    summary: SeasonSimSummary;
    series: SimSeriesLine;
    /** Named in full here, since the bracket may have to cut them short. */
    managers?: SimManagers;
    /** Opens the players' cards. The page renders the modal, outside its `@container`. */
    links: ReturnType<typeof useCardLinks>;
};

/** One postseason series: how it stands, its MVP, and a tile per game. Belongs in a `@container`. */
export function SeriesDetail({ summary, series, managers, links }: Props) {
    const identityFor = useIdentity(summary);
    const abbr = (key: string) => label(identityFor(key), key);
    const mvp = seriesMvp(summary, series);
    const games = series.games ?? [];
    // Games behind the wins but not saved: real ones a sim picked up after, or any from before they were kept
    const unsaved = Math.max(0, series.home_team_wins + series.away_team_wins - games.length);

    return (
        <SectionCard title={roundLabel(series.round, series.league)}>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                <span className="font-display-upright uppercase text-xl leading-6 tabular-nums text-(--text-primary)">{standing(series, abbr)}</span>
                {mvp && (
                    <span className="flex items-center gap-1.5 text-[12px] text-(--text-tertiary)">
                        <FaTrophy className="text-[10px] text-(--gold)" />
                        Series MVP
                        <button
                            type="button"
                            onClick={() => links.open(mvp.player.id, mvp.player.card_source ?? 'BOT')}
                            className={`font-semibold text-(--text-primary) hover:underline cursor-pointer ${links.isFetching(mvp.player.id) ? 'opacity-50' : ''}`}
                        >
                            {mvp.player.name}
                        </button>
                        {mvp.value_label}
                    </span>
                )}
            </div>
            {managers && (
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                    {[series.home_team, series.away_team].map(key => <SimTeamTag key={key} identities={summary.identities} teamKey={key} managers={managers} />)}
                </div>
            )}
            {unsaved > 0 && games.length > 0 && (
                <p className="text-[12px] text-(--text-tertiary)">No scores saved for {unsaved === 1 ? 'game 1' : `games 1–${unsaved}`}.</p>
            )}
            {games.length > 0 ? (
                <ol className="grid grid-cols-1 @xl:grid-cols-2 @4xl:grid-cols-3 @6xl:grid-cols-4 gap-2">
                    {games.map((game, i) => (
                        <GameTile key={i} number={unsaved + i + 1} game={game} teams={[series.home_team, series.away_team]} summary={summary} links={links} />
                    ))}
                </ol>
            ) : (
                <EmptyState size="inline">{unsaved > 0 ? 'No scores saved for this series.' : 'No games played yet.'}</EmptyState>
            )}
        </SectionCard>
    );
}

/** "LAD beat NYY 4-2", or who's ahead. */
function standing(series: SimSeriesLine, abbr: (key: string) => string): string {
    const sides = [{ key: series.home_team, wins: series.home_team_wins }, { key: series.away_team, wins: series.away_team_wins }];
    const [ahead, behind] = sides.sort((a, b) => (series.winner ? Number(b.key === series.winner) - Number(a.key === series.winner) : b.wins - a.wins));
    const score = `${ahead.wins}-${behind.wins}`;
    if (series.winner) return `${abbr(ahead.key)} beat ${abbr(behind.key)} ${score}`;
    if (ahead.wins === 0) return `${abbr(series.away_team)} at ${abbr(series.home_team)}`;
    return ahead.wins === behind.wins ? `Tied ${score}` : `${abbr(ahead.key)} leads ${score}`;
}

/** A game's score with each side's starter. Teams keep the same order all series, whoever's at home. */
function GameTile({ number, game, teams, summary, links }: {
    number: number;
    game: SimPostseasonGameLine;
    teams: string[];
    summary: SeasonSimSummary;
    links: Props['links'];
}) {
    const identityFor = useIdentity(summary);
    const hasStarters = !!game.home_starting_pitcher || !!game.away_starting_pitcher;
    return (
        <li className="flex flex-col gap-1.5 min-w-0 rounded-control border border-(--divider) px-3 py-2">
            <div className="flex items-baseline justify-between gap-2 text-[11px] text-(--text-tertiary)">
                <span><span className="font-semibold text-(--text-secondary)">Game {number}</span> at {label(identityFor(game.home_team), game.home_team)}</span>
                <span className="whitespace-nowrap">{formatGameDate(game.date)}</span>
            </div>
            {teams.map(key => {
                const isHome = game.home_team === key;
                const starter = isHome ? game.home_starting_pitcher : game.away_starting_pitcher;
                const identity = identityFor(key);
                const isWinner = game.winner === key;
                return (
                    <div key={key} className="flex items-center gap-2 min-h-7">
                        <TeamChip team={identity ? fromSimTeamIdentity(identity) : fallbackIdentity(key)} size="sm" className="w-12 shrink-0" />
                        <div className="flex-1 min-w-0 overflow-hidden">
                            {hasStarters && (
                                <StarterChip
                                    starter={starter}
                                    identity={identity}
                                    onOpen={({ id, card_source }) => links.open(id, card_source ?? 'BOT')}
                                    isFetching={!!starter && links.isFetching(starter.id)}
                                />
                            )}
                        </div>
                        <span className={`font-display-upright text-xl leading-none tabular-nums ${isWinner ? 'text-(--text-primary)' : 'text-(--text-tertiary)'}`}>
                            {isHome ? game.home_score : game.away_score}
                        </span>
                    </div>
                );
            })}
        </li>
    );
}
