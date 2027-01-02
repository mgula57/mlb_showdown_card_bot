import { useMemo } from 'react';
import type { LeagueSeasonStatus } from '../../../api/leagues';
import type { SeasonSimSummary, SimGameLine, SimStatLine, SimTeamRecord } from '../../../api/sim';
import { missedPostseason } from '../../team_builder/sim/postseasonReplay';
import { currentRound } from '../../team_builder/sim/postseasonProgress';
import { roundLabel } from '../../team_builder/sim/roundLabel';
import { SectionCard } from '../../team_builder/sim/SectionCard';
import { buildGames, longestStreaks, useClubSeason } from '../../team_builder/sim/simClubSeason';
import { computePtsEfficiency, type SimManagers } from '../../team_builder/sim/simStandings';
import { formatStat } from '../../team_builder/sim/simStatColumns';
import { AwardsTile, AwardWinnersTile } from '../../team_builder/sim/summary/AwardsTile';
import { FactList, type Fact } from '../../team_builder/sim/summary/FactList';
import { LeadTile } from '../../team_builder/sim/summary/LeadTile';
import { teamNumberTiles } from '../../team_builder/sim/summary/teamNumberTiles';
import { regularHitters, regularPitchers } from '../../team_builder/sim/summary/playerLeaders';
import { LastRoundsTile, PostseasonTile } from '../../team_builder/sim/summary/PostseasonTile';
import { rosterTiles } from '../../team_builder/sim/summary/rosterTiles';
import { finalSeries } from '../../team_builder/sim/summary/seasonFinal';
import { SimTeamTag } from '../../team_builder/sim/summary/SimTeamTag';
import { DivisionLeadersTile, StandingsTile } from '../../team_builder/sim/summary/StandingsTile';
import { SummaryTileGrid, type SummaryTile } from '../../team_builder/sim/summary/SummaryTileGrid';
import { divisionRecords, tileActions, type SummaryContext } from '../../team_builder/sim/summary/tileContext';
import { TopPerformersTile } from '../../team_builder/sim/summary/TopPerformersTile';
import { WinPctTile } from '../../team_builder/sim/summary/WinPctTile';
import { GamesOverEvenChart } from './GamesOverEvenChart';
import { allRecords, leagueRace, teamRace } from './leagueRace';
import { RECENT_GAMES } from './powerRankings';
import { PowerRankingsTile } from './PowerRankingsTile';
import { TeamRanksTile } from './TeamRanksTile';
import { postseasonRun } from './seasonProgress';

const RACE_TEAMS = 4;
const OPPONENTS_SHOWN = 8;
/** How a league names a seat the CPU runs (`managersByTeam`). */
const CPU_MANAGER = 'CPU';

const recordIn = (games: SimGameLine[]) => {
    const wins = games.filter(game => game.is_win).length;
    return `${wins}-${games.length - wins}`;
};

type LeadProps = {
    summary: SeasonSimSummary;
    /** Null for someone without a team this season. */
    mine: string | null;
    managers: SimManagers;
    status: LeagueSeasonStatus;
    playoffTeams: number;
    isByLeague: boolean;
};

/** What to know first: the race while it's on, a team's run in the postseason, then who won. */
function LeagueLead({ summary, mine, managers, status, playoffTeams, isByLeague }: LeadProps) {
    const nameOf = (key: string) => summary.identities[key]?.name ?? key;

    if (status === 'complete') {
        const records = allRecords(summary);
        const winner = records.find(record => record.name === summary.champion) ?? records[0];
        if (!winner) return <LeadTile title="Season over" headline="No games played" description="" />;
        const final = finalSeries(summary);
        const record = `${winner.wins}-${winner.losses}`;
        const isMine = winner.name === mine;
        const beat = final && `${final.winnerWins}-${final.loserWins} in the World Series`;
        return (
            <LeadTile
                title={summary.champion ? `League champion${managers[winner.name] ? ` · ${managers[winner.name]}` : ''}` : 'Best record'}
                headline={isMine ? 'You won it all' : nameOf(winner.name)}
                description={!final ? `Finished ${record}.`
                    : final.loser === mine ? `Beat you ${beat} after going ${record}.`
                    : `${isMine ? `${nameOf(winner.name)} beat` : 'Beat'} ${nameOf(final.loser)} ${beat} after going ${record}.`}
            />
        );
    }

    if (status === 'postseason') {
        const round = currentRound(summary);
        const alive = new Set(summary.postseason.filter(line => !line.winner).flatMap(line => [line.home_team, line.away_team]).filter(key => summary.identities[key]));
        const left = `${alive.size} ${alive.size === 1 ? 'team is' : 'teams are'} still playing.`;
        const run = mine ? postseasonRun(summary, mine) : null;
        if (mine && run) return <LeadTile title={run.isOut ? 'Your season is over' : 'Your postseason'} headline={run.label} description={left} />;
        if (mine && missedPostseason(summary, mine)) return <LeadTile title="Your season is over" headline="Missed the postseason" description={left} />;
        if (mine && alive.size > 0) return <LeadTile title="Your postseason" headline="Waiting on your next series" description={left} />;
        return <LeadTile title="The postseason" headline={round ? `${round.label} ${round.gamesPlayed > 0 ? 'in progress' : 'up next'}` : 'Postseason'} description={left} />;
    }

    const race = (mine && teamRace(summary, mine, playoffTeams, isByLeague)) || leagueRace(summary);
    return <LeadTile title="The race" headline={race.headline} description={race.detail} />;
}

/** The team's last ten games, oldest first. */
function RecentGamesTile({ games, action }: { games: SimGameLine[]; action: { label: string; onClick: () => void } }) {
    const recent = games.slice(-RECENT_GAMES);
    return (
        <SectionCard title={`Last ${recent.length} Games · ${recordIn(recent)}`} action={action}>
            <ol className="flex flex-wrap gap-1.5">
                {recent.map((game, i) => (
                    <li
                        key={i}
                        title={`${game.is_home ? 'vs' : '@'} ${game.opponent}, ${game.runs_scored}-${game.runs_allowed}`}
                        className={`flex-1 min-w-7 max-w-12 h-11 flex items-center justify-center rounded-control text-[13px] font-bold ${game.is_win ? 'bg-(--showdown-blue-fill) text-white' : 'bg-(--background-quaternary) text-(--text-primary)'}`}
                    >
                        {game.is_win ? 'W' : 'L'}
                    </li>
                ))}
            </ol>
        </SectionCard>
    );
}

/** A team's record against everyone it played, real managers first. */
function opponentFacts(summary: SeasonSimSummary, games: SimGameLine[], managers: SimManagers): Fact[] {
    const byOpponent = new Map<string, SimGameLine[]>();
    for (const game of games) byOpponent.set(game.opponent, [...(byOpponent.get(game.opponent) ?? []), game]);
    const isCpu = (key: string) => Number(!managers[key] || managers[key] === CPU_MANAGER);
    return [...byOpponent]
        .sort(([a, aGames], [b, bGames]) => isCpu(a) - isCpu(b) || bGames.length - aGames.length)
        .slice(0, OPPONENTS_SHOWN)
        .map(([key, played]) => {
            const wins = played.filter(game => game.is_win).length;
            const losses = played.length - wins;
            return {
                key, label: <SimTeamTag identities={summary.identities} teamKey={key} managers={managers} />, value: `${wins}-${losses}`,
                tone: wins > losses ? 'good' : wins < losses ? 'bad' : 'plain',
            };
        });
}

/** Who's first in the stats people argue about. */
function leaderFacts(summary: SeasonSimSummary, mine: string | null, managers: SimManagers): Fact[] {
    const { players } = summary;
    const most = (key: string) => players.reduce<SimStatLine | undefined>((top, player) => ((player.stats[key] ?? 0) > (top?.stats[key] ?? 0) ? player : top), undefined);
    // The server's own leaders, which ask for enough playing time, over the looser list a single team uses
    const leaders: [string, SimStatLine | undefined, string][] = [
        ['ops', summary.top_players?.position_player?.[0] ?? regularHitters(players)[0], 'OPS'],
        ['hr', most('hr'), 'HR'],
        ['era', summary.top_players?.starting_pitcher?.[0] ?? regularPitchers(players)[0], 'ERA'],
        ['wins', most('wins'), 'W'],
        ['sv', most('sv'), 'SV'],
    ];
    return leaders.flatMap(([key, player, label]) => (player ? [{
        key, label: player.name, value: `${formatStat(key, player.stats[key])} ${label}`, isMine: !!mine && player.team === mine,
        detail: player.team && <SimTeamTag identities={summary.identities} teamKey={player.team} managers={managers} />,
    }] : []));
}

/** The season's bests by team. */
function braggingRights(summary: SeasonSimSummary, mine: string | null, managers: SimManagers): Fact[] {
    const records = allRecords(summary);
    const top = (score: (record: SimTeamRecord) => number) => records
        .map(record => ({ key: record.name, score: score(record) }))
        .reduce((best, other) => (other.score > best.score ? other : best), { key: '', score: -Infinity });
    const streak = top(record => longestStreaks(buildGames(summary, record.name))[0]);
    const value = top(record => computePtsEfficiency(summary, record) ?? -Infinity);
    const runs = (summary.season_games ?? [])
        .flatMap(game => [{ key: game.home_team, score: game.home_score }, { key: game.away_team, score: game.away_score }])
        .reduce((best, other) => (other.score > best.score ? other : best), { key: '', score: 0 });
    const fact = (label: string, key: string, display: string): Fact[] => (key ? [{
        key: label, label, value: display, isMine: key === mine, detail: <SimTeamTag identities={summary.identities} teamKey={key} managers={managers} />,
    }] : []);
    return [
        ...(records[0] ? fact('Best record', records[0].name, `${records[0].wins}-${records[0].losses}`) : []),
        ...fact('Longest win streak', streak.key, String(streak.score)),
        ...fact('Most runs in a game', runs.key, String(runs.score)),
        ...fact('Best value (PTS+)', value.key, String(value.score)),
    ];
}

/** How each team's season ended, for the last column of the final standings. */
function finish(summary: SeasonSimSummary, key: string): string {
    if (summary.champion === key) return 'Champion';
    const run = postseasonRun(summary, key);
    if (!run) return 'Missed';
    const lost = summary.postseason.find(line => line.winner && line.winner !== key && (line.home_team === key || line.away_team === key));
    return lost ? `Lost ${roundLabel(lost.round, lost.league)}` : 'Playoffs';
}

type Props = SummaryContext & Omit<LeadProps, 'mine'> & {
    /** The viewer has a team this season, and it's `teamKey`. Without one, every tile is about the league. */
    hasTeam: boolean;
};

/** The Summary tab of a league season: a manager's own season inside it, or the whole league's for anyone else. */
export function LeagueSummary({ summary, teamKey, onOpenTab, onWatchPostseason, hasTeam, managers, status, playoffTeams, isByLeague }: Props) {
    const { team, games, players } = useClubSeason(summary, teamKey);
    const mine = hasTeam ? teamKey : null;
    const isComplete = status === 'complete';

    const tiles = useMemo((): SummaryTile[] => {
        if (!team) return [];
        const actions = tileActions({ onOpenTab, onWatchPostseason });
        const divisions = Object.entries(summary.standings.divisions);
        const isOneTable = divisions.length === 1;
        const isInPostseason = !!mine && summary.postseason.length > 0 && !missedPostseason(summary, mine);
        const opponents = opponentFacts(summary, games, managers);
        const leaders = leaderFacts(summary, mine, managers);

        // My own division, or the whole table. Someone without a team gets every division's leader instead
        const records = isOneTable ? divisions[0][1] : divisionRecords(summary, team);
        const hasFinish = isComplete && playoffTeams > 0;
        const standings = isOneTable || mine ? (
            <StandingsTile
                title={isOneTable ? 'Standings' : `${team.division} Standings`}
                summary={summary} records={records} teamKey={mine ?? undefined} managers={managers} action={actions.standings}
                cutAfter={isOneTable ? playoffTeams : undefined}
                extra={hasFinish
                    ? { label: 'Finish', value: record => finish(summary, record.name) }
                    : { label: 'Last 10', value: record => recordIn(buildGames(summary, record.name).slice(-RECENT_GAMES)) }}
            />
        ) : <DivisionLeadersTile title={isComplete ? 'Division Winners' : 'Division Leaders'} summary={summary} managers={managers} action={actions.standings} />;

        const rivals = (mine && !isOneTable ? records : allRecords(summary)).map(record => record.name).filter(key => key !== mine);
        const raceKeys = [...(mine ? [mine] : []), ...rivals].slice(0, RACE_TEAMS);

        return [
            ...(mine && isInPostseason ? [{ id: 'postseason', title: 'Your Postseason', width: 5 as const, content: <PostseasonTile summary={summary} teamKey={mine} managers={managers} action={actions.watch} /> }] : []),
            ...(!isInPostseason && summary.postseason.length > 0 ? [{ id: 'last_rounds', title: 'Postseason', width: 5 as const, content: <LastRoundsTile summary={summary} managers={managers} action={actions.postseason} /> }] : []),
            ...(mine && games.length > 0 ? [{ id: 'recent', title: 'Last 10 Games', width: 5 as const, startsHidden: status !== 'regular', content: <RecentGamesTile games={games} action={actions.schedule} /> }] : []),
            ...(mine ? [{ id: 'top_performers', title: 'Your Top Performers', width: 12 as const, content: <TopPerformersTile title="Your Top Performers" players={players} action={actions.performance} /> }] : []),
            { id: 'standings', title: 'Standings', width: 6, content: standings },
            ...(isComplete && summary.awards ? [{ id: 'award_winners', title: 'Award Winners', width: 6 as const, content: <AwardWinnersTile summary={summary} awards={summary.awards} managers={managers} action={actions.awards} /> }] : []),
            {
                id: 'race', title: 'Games Over .500', width: 6, startsHidden: isComplete,
                content: <SectionCard title="Games Over .500"><GamesOverEvenChart summary={summary} teamKeys={raceKeys} mine={mine ?? undefined} managers={managers} /></SectionCard>,
            },
            ...(mine && games.length > 0 ? [{ id: 'team_ranks', title: 'Your Team Ranks', width: 6 as const, content: <TeamRanksTile summary={summary} teamKey={mine} action={actions.performance} /> }] : []),
            // Once there's a champion, how teams were playing is beside the point
            ...(games.length > 0 ? [{ id: 'power_rankings', title: 'Power Rankings', width: 6 as const, startsHidden: isComplete, content: <PowerRankingsTile summary={summary} mine={mine} managers={managers} action={actions.standings} /> }] : []),
            ...(mine ? rosterTiles({ summary, teamKey: mine, players, owner: 'Your', action: actions.performance }) : []),
            ...(mine && opponents.length > 0 ? [{ id: 'opponents', title: 'You Against Each Manager', width: 4 as const, content: <SectionCard title="You Against Each Manager"><FactList facts={opponents} /></SectionCard> }] : []),
            ...(leaders.length > 0 ? [{ id: 'leaders', title: 'League Leaders', width: 4 as const, content: <SectionCard title="League Leaders" action={actions.leaders}><FactList facts={leaders} /></SectionCard> }] : []),
            { id: 'bragging_rights', title: 'Bragging Rights', width: 4, startsHidden: !isComplete, content: <SectionCard title="Bragging Rights"><FactList facts={braggingRights(summary, mine, managers)} /></SectionCard> },
            ...(mine ? [
                ...(summary.awards ? [{ id: 'awards', title: 'Your Awards', width: 4 as const, startsHidden: true, content: <AwardsTile awards={summary.awards} players={players} action={actions.awards} /> }] : []),
                { id: 'win_pct', title: 'Win % Over Time', width: 7 as const, startsHidden: true, content: <WinPctTile summary={summary} team={team} teamKey={mine} games={games} /> },
                ...teamNumberTiles(summary, team, games).map(tile => ({ ...tile, startsHidden: true })),
            ] : []),
        ];
    }, [summary, team, games, players, mine, managers, status, isComplete, playoffTeams, onOpenTab, onWatchPostseason]);

    if (!team) return null;
    return (
        <SummaryTileGrid
            kind="league"
            lead={<LeagueLead summary={summary} mine={mine} managers={managers} status={status} playoffTeams={playoffTeams} isByLeague={isByLeague} />}
            tiles={tiles}
        />
    );
}
