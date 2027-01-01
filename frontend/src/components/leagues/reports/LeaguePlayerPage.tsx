import { useMemo, useState } from 'react';
import type { ColumnDef } from '@tanstack/react-table';
import { FaAward } from 'react-icons/fa6';
import { fetchLeaguePlayer, fetchPlayerGames, type LeaguePlayer, type LeaguePlayerGame, type LeaguePlayerSeason } from '../../../api/leagues';
import { formatShortDate } from '../../../functions/formatters';
import { usePolling } from '../../../hooks/usePolling';
import { CardThumbnailSkeleton } from '../../cards/CardThumbnail';
import { BasicDataTable } from '../../shared/BasicDataTable';
import { choiceClass } from '../../shared/choiceStyles';
import { EmptyState } from '../../shared/EmptyState';
import { FullScreenPage, FullScreenTopBar } from '../../shared/FullScreenPage';
import { Heading } from '../../shared/Heading';
import { InlineError } from '../../shared/InlineError';
import { Plate } from '../../shared/Plate';
import { StatTile } from '../../shared/StatTile';
import { TeamChip } from '../../shared/TeamChip';
import { ManagerName } from '../../shared/ManagerName';
import { COLUMN_LABELS, formatStat } from '../../team_builder/sim/simStatColumns';
import { ROUND_ORDER, roundLabel } from '../../team_builder/sim/roundLabel';
import { leagueTeamIdentity, seasonName } from '../leagueUi';
import { SeasonLabel } from '../season/SeasonLabel';
import { LeagueCardImage } from './LeagueCardImage';
import { ReportSkeleton } from './ReportSkeleton';
import { playerCardName } from './reportLabels';

type PlayerType = LeaguePlayer['player_type'];
type Stage = 'regular' | 'postseason';

const HEADLINE_STATS: Record<PlayerType, string[]> = {
    Hitter: ['g', 'ba', 'ops', 'hr', 'rbi', 'sb'],
    Pitcher: ['g', 'wins', 'losses', 'era', 'whip', 'so'],
};
const TABLE_STATS: Record<PlayerType, string[]> = {
    Hitter: ['g', 'pa', 'ba', 'obp', 'slg', 'ops', 'ops+', 'h', '2b', '3b', 'hr', 'r', 'rbi', 'bb', 'so', 'sb', 'wRC+'],
    Pitcher: ['g', 'wins', 'losses', 'sv', 'era', 'whip', 'ip', 'er', 'hr', 'so', 'so9'],
};
/** Need the season's league totals, which postseason and combined lines don't have. */
const LEAGUE_RELATIVE_STATS = ['ops+', 'wRC+'];

const statLabel = (key: string) => COLUMN_LABELS[key] ?? key.toUpperCase();
const seasonKey = (season: LeaguePlayerSeason) => `${season.season_number}:${season.slot_id}`;

const labelled = ({ season_number, season_name, is_test }: LeaguePlayerSeason) => ({ season_number, name: season_name, is_test });

type Props = {
    leagueId: string;
    leagueName: string;
    cardId: string;
    token: string;
    /** Results are waiting for their replay, so only placeholders show. */
    hidesResults: boolean;
    onExit: () => void;
};

/** One card's whole time in a league, whichever teams it was with. Full screen, over the page it was opened from. */
export function LeaguePlayerPage({ leagueId, leagueName, cardId, token, hidesResults, onExit }: Props) {
    const { data, error } = usePolling<LeaguePlayer>(() => fetchLeaguePlayer(token, leagueId, cardId), null, [leagueId, cardId]);
    const card = hidesResults ? null : data;
    return (
        <FullScreenPage>
            <FullScreenTopBar onClose={onExit} closeLabel="Close player">
                <span className="min-w-0 flex-1 truncate text-[13px] text-(--text-secondary)">{leagueName}</span>
            </FullScreenTopBar>
            <div className="mx-auto w-full max-w-screen-2xl px-4 pt-6 pb-16 sm:px-6">
                {error ? <InlineError size="md">{error}</InlineError> : (
                    <div className="grid gap-6 lg:grid-cols-[18rem_minmax(0,1fr)] items-start">
                        {/* Sticky traps the card's modal in this column's stacking context, so lift it over the tables' pinned cells. */}
                        <div className="w-full max-w-72 max-lg:mx-auto lg:sticky lg:top-20 lg:z-40">
                            {card ? <LeagueCardImage card={card} leagueId={leagueId} token={token} /> : <CardThumbnailSkeleton />}
                        </div>
                        {card ? <CardCareer card={card} leagueId={leagueId} token={token} /> : <ReportSkeleton tiles={6} />}
                    </div>
                )}
            </div>
        </FullScreenPage>
    );
}

function CardCareer({ card, leagueId, token }: { card: LeaguePlayer; leagueId: string; token: string }) {
    const { player_type: playerType, seasons, awards } = card;
    const headline = card.regular ?? card.postseason;
    return (
        <div className="flex flex-col gap-6 min-w-0">
            <section className="flex flex-col gap-3">
                <div>
                    <Heading level="section" as="h2">{playerCardName(card)}</Heading>
                    <p className="text-[13px] text-(--text-secondary)">{[card.card_year, card.card_team, `${card.points} pts`].filter(Boolean).join(' · ')}</p>
                </div>
                {awards.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                        {awards.map(({ season_number, label }, i) => (
                            <Plate key={i} size="sm" variant="outline"><FaAward aria-hidden /> S{season_number} {label}</Plate>
                        ))}
                    </div>
                )}
                {headline && (
                    <div className="grid grid-cols-3 sm:grid-cols-6 gap-2">
                        {HEADLINE_STATS[playerType].map(key => <StatTile key={key} label={statLabel(key)} value={formatStat(key, headline[key])} />)}
                    </div>
                )}
            </section>
            {(['regular', 'postseason'] as const).map(stage => (
                <SeasonLines key={stage} stage={stage} playerType={playerType} seasons={seasons} total={card[stage]} />
            ))}
            <GameLog leagueId={leagueId} cardId={card.card_id} seasons={seasons} token={token} />
        </div>
    );
}

type StatRow = { key: string; stats: Record<string, number>; season: LeaguePlayerSeason };

const statColumns = (keys: string[]): ColumnDef<StatRow, unknown>[] => keys.map(key => ({
    id: key, accessorFn: row => row.stats[key], header: statLabel(key), meta: { className: 'text-right tabular-nums' },
    cell: ({ row }) => formatStat(key, row.original.stats[key]),
}));

/** A line for each season and team, then the total. */
function SeasonLines({ stage, playerType, seasons, total }: { stage: Stage; playerType: PlayerType; seasons: LeaguePlayerSeason[]; total: Record<string, number> | null }) {
    const rows = useMemo<StatRow[]>(() => seasons.flatMap(season => {
        const stats = season[stage];
        return stats ? [{ key: seasonKey(season), stats, season }] : [];
    }), [seasons, stage]);
    const columns = useMemo<ColumnDef<StatRow, unknown>[]>(() => [
        { id: 'season', accessorFn: row => row.season.season_number, header: 'Season', meta: { className: 'tabular-nums whitespace-nowrap max-w-48' }, cell: ({ row: { original: { season } } }) => <SeasonLabel season={labelled(season)} /> },
        { id: 'team', accessorFn: row => row.season.team.abbreviation, header: 'Team', meta: { className: 'whitespace-nowrap' }, cell: ({ row: { original: { season } } }) => (
            <span className="flex items-center gap-1.5"><TeamChip size="sm" team={leagueTeamIdentity(season.team)} /><ManagerName manager={season.manager} className="max-w-32" /></span>
        ) },
        ...statColumns(TABLE_STATS[playerType].filter(key => stage === 'regular' || !LEAGUE_RELATIVE_STATS.includes(key))),
    ], [playerType, stage]);
    if (rows.length === 0) return null;
    return (
        <div className="flex flex-col gap-1.5 min-w-0">
            <div className="flex flex-wrap items-baseline gap-x-3 text-[12px]">
                <span className="font-bold text-(--text-primary)">{stage === 'regular' ? 'Regular season' : 'Postseason'}</span>
                {total && rows.length > 1 && <span className="tabular-nums text-(--text-secondary)">Total: {totalLine(playerType, total)}</span>}
            </div>
            <BasicDataTable data={rows} columns={columns} initialColumnPinning={{ left: ['season'] }} />
        </div>
    );
}

const totalLine = (playerType: PlayerType, stats: Record<string, number>): string => (playerType === 'Pitcher'
    ? `${formatStat('wins', stats.wins)}-${formatStat('losses', stats.losses)}, ${formatStat('era', stats.era)} ERA, ${formatStat('ip', stats.ip)} IP, ${formatStat('so', stats.so)} SO`
    : `${formatStat('g', stats.g)} G, ${formatStat('ba', stats.ba)}/${formatStat('obp', stats.obp)}/${formatStat('slg', stats.slg)}, ${formatStat('hr', stats.hr)} HR, ${formatStat('rbi', stats.rbi)} RBI`);

const GAME_COLUMNS: ColumnDef<LeaguePlayerGame & { isHome: boolean; isWin: boolean }, unknown>[] = [
    { accessorKey: 'game_index', header: 'Date', meta: { className: 'whitespace-nowrap' }, cell: ({ row }) => formatShortDate(`${row.original.date}T00:00:00`) },
    { id: 'opponent', accessorFn: game => (game.isHome ? game.away_key : game.home_key), header: 'Opponent', meta: { className: 'whitespace-nowrap' }, cell: ({ row: { original: game } }) => (game.isHome ? `vs ${game.away_key}` : `at ${game.home_key}`) },
    {
        id: 'result', accessorFn: game => (game.isWin ? 1 : 0), header: 'Result', meta: { className: 'tabular-nums whitespace-nowrap' },
        cell: ({ row: { original: game } }) => (
            <>
                <span className={`font-bold ${game.isWin ? 'text-(--success)' : 'text-(--error)'}`}>{game.isWin ? 'W' : 'L'}</span>{' '}
                {Math.max(game.home_score ?? 0, game.away_score ?? 0)}-{Math.min(game.home_score ?? 0, game.away_score ?? 0)}
            </>
        ),
    },
    {
        id: 'round', accessorFn: game => ROUND_ORDER.indexOf(game.round), header: 'Round', meta: { className: 'whitespace-nowrap' },
        cell: ({ row: { original: { round } } }) => (round === 'REG'
            ? <span className="text-(--text-tertiary)">Regular season</span>
            : <Plate size="sm" variant="navy" title="Playoff game">{roundLabel(round, null)}</Plate>),
    },
    { id: 'line', accessorFn: game => game.line.stats.summary ?? '', header: 'Line', enableSorting: false, meta: { className: 'w-full' } },
];

/** Every game of one season, latest first. */
function GameLog({ leagueId, cardId, seasons, token }: { leagueId: string; cardId: string; seasons: LeaguePlayerSeason[]; token: string }) {
    const [selectedKey, setSelectedKey] = useState(() => seasonKey(seasons[0]));
    const season = seasons.find(option => seasonKey(option) === selectedKey) ?? seasons[0];
    const { data: games, error } = usePolling<LeaguePlayerGame[]>(() => fetchPlayerGames(token, leagueId, cardId, season), null, [leagueId, cardId, seasonKey(season)]);
    const rows = useMemo(() => games?.map(game => {
        const isHome = game.home_key === season.team.abbreviation;
        return { ...game, isHome, isWin: ((game.home_score ?? 0) > (game.away_score ?? 0)) === isHome };
    }), [games, season]);
    const isSplit = (option: LeaguePlayerSeason) => seasons.filter(other => other.season_number === option.season_number).length > 1;
    return (
        <section className="flex flex-col gap-3">
            <Heading level="panel" as="h3">Game log</Heading>
            <div className="flex flex-wrap gap-1.5">
                {seasons.map(option => (
                    <button key={seasonKey(option)} type="button" onClick={() => setSelectedKey(seasonKey(option))} className={choiceClass(option === season, 'sm')}>
                        {seasonName(labelled(option))}{isSplit(option) && ` · ${option.team.abbreviation}`}
                    </button>
                ))}
            </div>
            {error ? <InlineError size="md">{error}</InlineError> : !rows ? <ReportSkeleton tiles={0} /> : (
                <BasicDataTable
                    key={seasonKey(season)} data={rows} columns={GAME_COLUMNS} className="max-h-112"
                    initialSorting={[{ id: 'game_index', desc: true }]} emptyState={<EmptyState size="inline">No games played.</EmptyState>}
                />
            )}
        </section>
    );
}
