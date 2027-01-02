import { useCallback, useMemo } from 'react';
import { fetchChallengeInstance, fetchTeamSimSeasons } from '../../../../api/sim';
import type { ChallengeInstance, ChallengeStanding, SeasonSimSummary, SimSeasonDetail, SimSeasonListItem, SimStatLine, SimTeamSeason } from '../../../../api/sim';
import { ordinal } from '../../../../functions/formatters';
import { useAsyncData } from '../../../../hooks/useAsyncData';
import { challengeGoalLabel } from '../challengeLabels';
import { describePostseasonExit } from '../postseasonExit';
import { SectionCard, type SectionAction } from '../SectionCard';
import { useClubSeason } from '../simClubSeason';
import { groupGamesByMonth } from '../simMonths';
import { formatStat } from '../simStatColumns';
import { teamNumberTiles } from './teamNumberTiles';
import { AwardsTile } from './AwardsTile';
import { BarList } from './BarList';
import { FactList, type Fact } from './FactList';
import { LeadBar, LeadTile, LeadTileSkeleton } from './LeadTile';
import { NumberTile } from './NumberTile';
import { regularHitters, regularPitchers, valueExtremes } from './playerLeaders';
import { PostseasonTile } from './PostseasonTile';
import { rosterTiles } from './rosterTiles';
import { StandingsTile } from './StandingsTile';
import { SummaryTileGrid, type SummaryTile } from './SummaryTileGrid';
import { divisionRecords, tileActions, type SummaryContext } from './tileContext';
import { TopPerformersTile } from './TopPerformersTile';
import { WinPctTile } from './WinPctTile';

/** The most a team's list of past sims can go back. */
const ATTEMPTS_FETCHED = 50;
const ATTEMPTS_SHOWN = 6;

/** Wins it takes to pass, when the goal is a number of them. */
function winsNeeded(challenge: ChallengeInstance | null | undefined): number | null {
    if (challenge?.goal_type === 'min_wins') return challenge.goal_value?.min_wins ?? null;
    // Matching the club's record isn't beating it
    if (challenge?.goal_type === 'beat_team_record') return challenge.beat_team_record ? challenge.beat_team_record.wins + 1 : null;
    return null;
}

/** What decided it, short enough for a headline. */
function verdict(summary: SeasonSimSummary, team: SimTeamSeason, isPassed: boolean, needed: number | null, challenge: ChallengeInstance | null | undefined): string {
    const wins = (count: number) => `${count} ${count === 1 ? 'win' : 'wins'}`;
    if (needed != null) {
        if (!isPassed) return `${wins(Math.max(needed - team.wins, 0))} short`;
        return team.wins === needed ? 'Right on the number' : `${wins(team.wins - needed)} to spare`;
    }
    if (team.is_champion) return 'Won the World Series';
    if (challenge?.goal_type === 'win_division' && !isPassed && team.games_back) return `${team.games_back} games short`;
    if (challenge?.goal_type === 'win_division' && isPassed) return `Won the ${team.division ?? 'division'}`;
    const exit = describePostseasonExit(summary, team.replaced_abbr ?? '');
    if (isPassed) return challenge?.goal_type === 'win_pennant' ? 'Won the pennant' : 'Made the playoffs';
    return exit ? `Lost the ${exit.roundLabel} to ${exit.opponentAbbr}` : 'Missed the playoffs';
}

type LeadProps = { summary: SeasonSimSummary; team: SimTeamSeason; isPassed: boolean; challenge: ChallengeInstance | null | undefined };

function ChallengeLead({ summary, team, isPassed, challenge }: LeadProps) {
    const needed = winsNeeded(challenge);
    const limit = challenge?.pts_limit;
    return (
        <LeadTile
            title={`${challenge ? `${challenge.title}: ` : ''}${isPassed ? 'Challenge passed' : 'Challenge failed'}`}
            tone={isPassed ? 'navy' : 'red'}
            headline={verdict(summary, team, isPassed, needed, challenge)}
            description={`${challenge ? `Goal: ${challengeGoalLabel(challenge)}${limit ? ` with ${limit} points` : ''}. ` : ''}Finished ${team.wins}-${team.losses}.`}
        >
            {needed != null && <LeadBar label="Wins" value={team.wins} max={needed} display={`${team.wins} of ${needed}`} />}
        </LeadTile>
    );
}

/** What a run's roster spent on each part of the team. */
function pointsByPart(players: SimStatLine[]) {
    const sum = (isIn: (player: SimStatLine) => boolean) => players.filter(isIn).reduce((total, player) => total + player.points, 0);
    const isPitcher = (player: SimStatLine) => player.player_type === 'Pitcher';
    const isStarter = (player: SimStatLine) => isPitcher(player) && player.position === 'STARTER';
    return [
        { label: 'Hitters', value: sum(player => !isPitcher(player)), tone: 'red' as const },
        { label: 'Starters', value: sum(isStarter), tone: 'navy' as const },
        { label: 'Bullpen', value: sum(player => isPitcher(player) && !isStarter(player)), tone: 'gray' as const },
    ];
}

function valueFacts(players: SimStatLine[]): Fact[] {
    const hitters = valueExtremes(regularHitters(players));
    const pitchers = valueExtremes(regularPitchers(players));
    const fact = (key: string, player: SimStatLine | undefined, statKey: 'ops' | 'era', isBest: boolean): Fact[] => (player ? [{
        key, label: player.name, detail: `${formatStat(statKey, player.stats[statKey])} ${statKey.toUpperCase()}`,
        value: `${player.points} PT.`, tone: isBest ? 'good' : 'bad',
    }] : []);
    return [
        ...fact('best_hitter', hitters?.best, 'ops', true), ...fact('best_pitcher', pitchers?.best, 'era', true),
        ...fact('worst_hitter', hitters?.worst, 'ops', false), ...fact('worst_pitcher', pitchers?.worst, 'era', false),
    ];
}

function AttemptsTile({ attempts, jobId, needed }: { attempts: SimSeasonListItem[]; jobId: string | null; needed: number | null }) {
    const isBest = attempts.every(attempt => attempt.wins <= (attempts.find(({ job_id }) => job_id === jobId)?.wins ?? 0));
    const bars = attempts.map((attempt, i) => ({
        key: attempt.job_id ?? String(i), label: attempt.job_id === jobId ? 'This run' : `Attempt ${i + 1}`,
        value: attempt.wins, display: `${attempt.wins}-${attempt.losses}`, tone: attempt.job_id === jobId ? 'navy' as const : 'gray' as const,
    })).filter((bar, i) => i >= attempts.length - ATTEMPTS_SHOWN || bar.label === 'This run');
    const notes = [needed != null && `The red line is ${needed} wins.`, attempts.length > 1 && isBest && 'This is the best one.'].filter(Boolean);
    return (
        <SectionCard title="Attempts" count={attempts.length}>
            <BarList bars={bars} max={Math.max(needed ?? 0, ...attempts.map(({ wins, losses }) => wins + losses)) * 0.75} mark={needed ?? undefined} />
            {notes.length > 0 && <p className="text-[12px] text-(--text-tertiary)">{notes.join(' ')}</p>}
        </SectionCard>
    );
}

function standingTiles(standing: ChallengeStanding, challenge: ChallengeInstance | null | undefined, onOpenLeaderboard?: () => void): SummaryTile[] {
    const { rank, entrants, roster_points: points, pts_limit: limit } = standing;
    const left = limit != null && points != null ? limit - points : null;
    const passes = challenge?.passes;
    const action: SectionAction | undefined = onOpenLeaderboard && { label: 'Open', onClick: onOpenLeaderboard };
    return [
        {
            id: 'leaderboard', title: 'Leaderboard', width: 3,
            content: <NumberTile title="Leaderboard" value={rank != null ? ordinal(rank) : '—'} action={action} note={`of ${entrants} ${entrants === 1 ? 'team' : 'teams'}${passes != null ? `. ${passes} passed` : ''}`} />,
        },
        {
            id: 'budget', title: 'Budget', width: 3,
            content: (
                <NumberTile
                    title="Budget" value={points != null ? String(points) : '—'}
                    note={limit == null ? 'points, with no limit' : left == null ? `limit of ${limit} points` : `of ${limit} points. ${Math.abs(left)} ${left >= 0 ? 'unspent' : 'over'}`}
                />
            ),
        },
    ];
}

type Props = SummaryContext & {
    season: SimSeasonDetail;
    token?: string;
    onOpenLeaderboard?: () => void;
};

/** The Summary tab of a challenge run: whether it passed, and where the next one could do better. */
export function ChallengeSummary({ summary, teamKey, onOpenTab, onWatchPostseason, season, token, onOpenLeaderboard }: Props) {
    const { job_id: jobId, team_id: teamId, challenge_instance_id: instanceId, challenge_standing: standing } = season;
    const { team, games, players } = useClubSeason(summary, teamKey);

    const loadChallenge = useMemo(() => (instanceId ? () => fetchChallengeInstance(instanceId, token) : null), [instanceId, token]);
    const { data: challenge, isLoading } = useAsyncData(loadChallenge);
    const loadAttempts = useCallback(async () => {
        if (!teamId) return [];
        const seasons = await fetchTeamSimSeasons(teamId, token, ATTEMPTS_FETCHED);
        return seasons.filter(season => season.challenge_instance_id === instanceId).sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at));
    }, [teamId, instanceId, token]);
    const { data: attempts } = useAsyncData(loadAttempts);

    const tiles = useMemo((): SummaryTile[] => {
        if (!team) return [];
        const actions = tileActions({ onOpenTab, onWatchPostseason });
        const needed = winsNeeded(challenge);
        const facts = valueFacts(players);
        const numbers = teamNumberTiles(summary, team, games);
        const spent = pointsByPart(players);
        const months = groupGamesByMonth(games).map(({ key, label, wins, losses, temp }): Fact => (
            { key, label, value: `${wins}-${losses}`, tone: temp === 'hot' ? 'good' : temp === 'cold' ? 'bad' : 'plain' }
        ));
        return [
            ...(attempts && attempts.length > 0 ? [{ id: 'attempts', title: 'Attempts', width: 5 as const, content: <AttemptsTile attempts={attempts} jobId={jobId} needed={needed} /> }] : []),
            ...(standing ? standingTiles(standing, challenge, onOpenLeaderboard) : []),
            ...numbers.filter(({ id }) => id === 'value' || id === 'one_run'),
            {
                id: 'points', title: 'Where the Points Went', width: 4,
                content: (
                    <SectionCard title="Where the Points Went" info="Full card points. Bench players count for less than that toward a budget.">
                        <BarList bars={spent.map(part => ({ key: part.label, label: part.label, value: part.value, display: String(part.value), tone: part.tone }))} max={Math.max(...spent.map(part => part.value))} />
                    </SectionCard>
                ),
            },
            ...(facts.length > 0 ? [{
                id: 'best_worst', title: 'Best and Worst Value', width: 4 as const,
                content: (
                    <SectionCard title="Best and Worst Value" info="Who ranked furthest above and below his points among the regulars, by OPS or ERA." action={actions.performance}>
                        <FactList facts={facts} />
                    </SectionCard>
                ),
            }] : []),
            { id: 'months', title: 'By Month', width: 4, content: <SectionCard title="By Month" action={actions.schedule}><FactList facts={months} /></SectionCard> },
            {
                id: 'win_pct', title: 'Win % Over Time', width: 7,
                content: <WinPctTile summary={summary} team={team} teamKey={teamKey} games={games} cutline={needed != null && games.length > 0 ? { winPct: needed / games.length, label: `${needed}-win pace` } : undefined} />,
            },
            {
                id: 'standings', title: 'Standings', width: 5,
                content: <StandingsTile title={team.division ? `${team.division} Standings` : undefined} summary={summary} records={divisionRecords(summary, team)} teamKey={teamKey} action={actions.standings} />,
            },
            { id: 'postseason', title: 'Postseason', width: 5, startsHidden: !team.made_playoffs, content: <PostseasonTile summary={summary} teamKey={teamKey} action={actions.watch} /> },
            { id: 'top_performers', title: 'Top Performers', width: 7, content: <TopPerformersTile players={players} action={actions.performance} /> },
            ...rosterTiles({ summary, teamKey, players, action: actions.performance }),
            ...(summary.awards ? [{ id: 'awards', title: 'Awards', width: 4 as const, startsHidden: true, content: <AwardsTile awards={summary.awards} players={players} action={actions.awards} /> }] : []),
            ...numbers.filter(({ id }) => id !== 'value' && id !== 'one_run').map(tile => ({ ...tile, startsHidden: true })),
        ];
    }, [summary, team, games, players, teamKey, challenge, attempts, standing, jobId, onOpenTab, onWatchPostseason, onOpenLeaderboard]);

    if (!team) return null;
    const lead = isLoading ? <LeadTileSkeleton /> : <ChallengeLead summary={summary} team={team} isPassed={season.challenge_result === 'passed'} challenge={challenge} />;
    return <SummaryTileGrid kind="challenge" lead={lead} tiles={tiles} />;
}
