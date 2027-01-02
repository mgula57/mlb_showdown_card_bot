import { useMemo } from 'react';
import type { OutlierEntry, SeasonSimSummary, SimTeamSeason, TakeoverClub } from '../../../../api/sim';
import { formatSlashlineValue, ordinal } from '../../../../functions/formatters';
import { describePostseasonExit } from '../postseasonExit';
import { SectionCard, type SectionAction } from '../SectionCard';
import { useClubSeason } from '../simClubSeason';
import { computePtsEfficiency, useRealClubs } from '../simStandings';
import { AwardWinnersTile } from './AwardsTile';
import { FactList, type Fact } from './FactList';
import { LeadTile, LeadTileSkeleton } from './LeadTile';
import { teamNumberTiles } from './teamNumberTiles';
import { LastRoundsTile, PostseasonTile } from './PostseasonTile';
import { rosterTiles } from './rosterTiles';
import { compareRecords, gapLabel } from './recordGap';
import { finalSeries } from './seasonFinal';
import { SimTeamTag } from './SimTeamTag';
import { DivisionLeadersTile, StandingsTile } from './StandingsTile';
import { SummaryTileGrid, type SummaryTile } from './SummaryTileGrid';
import { divisionRecords, tileActions, type SummaryContext } from './tileContext';
import { TopPerformersTile } from './TopPerformersTile';
import { WinPctTile } from './WinPctTile';

const SURPRISE_COUNT = 3;

/** The clubs furthest from their real record each way, best first. Empty for a season that hasn't been played. */
function surprises(summary: SeasonSimSummary, clubs: TakeoverClub[]): Fact[] {
    const gaps = Object.values(summary.standings.divisions).flat().flatMap(record => {
        const real = summary.takeover_abbrs?.includes(record.name) ? undefined : clubs.find(club => club.abbreviation === record.name);
        const gap = real && compareRecords(record, real);
        return real && gap && !gap.isEven ? [{ record, real, gap }] : [];
    }).sort((a, b) => b.gap.diff - a.gap.diff);
    const shown = [
        ...gaps.filter(({ gap }) => gap.diff > 0).slice(0, SURPRISE_COUNT),
        ...gaps.filter(({ gap }) => gap.diff < 0).slice(-SURPRISE_COUNT),
    ];
    return shown.map(({ record, real, gap }) => ({
        key: record.name,
        label: <SimTeamTag identities={summary.identities} teamKey={record.name} />,
        detail: `${record.wins}-${record.losses}, really ${real.wins}-${real.losses}`,
        value: gapLabel(gap),
        tone: gap.diff > 0 ? 'good' : 'bad',
    }));
}

/** The players furthest from their real season each way. A pitcher's OPS is what he allowed, so lower is better. */
function outlierFacts(summary: SeasonSimSummary): Fact[] {
    const fact = (entry: OutlierEntry | undefined, label: string, tone: Fact['tone']): Fact[] => (entry ? [{
        key: label, label: entry.name, tone,
        detail: <>{entry.team && <SimTeamTag identities={summary.identities} teamKey={entry.team} />}{label}</>,
        value: `${entry.diff > 0 ? '+' : ''}${formatSlashlineValue(entry.diff)}`,
    }] : []);
    const { Hitter: hitters, Pitcher: pitchers } = summary.outliers ?? {};
    return [
        ...fact(hitters?.positive[0], 'OPS', 'good'),
        ...fact(hitters?.negative[0], 'OPS, cold', 'bad'),
        ...fact(pitchers?.positive[0], 'OPS against', 'good'),
        ...fact(pitchers?.negative[0], 'OPS against, hit hard', 'bad'),
    ];
}

function ClubTile({ summary, team, clubs, action }: { summary: SeasonSimSummary; team: SimTeamSeason; clubs: TakeoverClub[]; action: SectionAction }) {
    const key = team.replaced_abbr ?? '';
    const real = clubs.find(club => club.abbreviation === key);
    const gap = real && compareRecords(team, real);
    const exit = describePostseasonExit(summary, key);
    const ptsPlus = computePtsEfficiency(summary, team);
    const facts: Fact[] = [
        ...(team.division && team.division_rank ? [{ key: 'place', label: team.division, value: ordinal(team.division_rank) }] : []),
        ...(real && gap ? [
            { key: 'real', label: 'Real record', value: `${real.wins}-${real.losses}` },
            { key: 'gap', label: 'Difference', value: gapLabel(gap), tone: gap.isEven ? 'plain' as const : gap.diff > 0 ? 'good' as const : 'bad' as const },
        ] : []),
        { key: 'finish', label: 'Finish', value: team.is_champion ? 'Champions' : exit ? `Lost ${exit.roundLabel}` : team.made_playoffs ? 'Playoffs' : 'Missed playoffs' },
        ...(ptsPlus != null ? [{ key: 'pts_plus', label: 'PTS+', value: String(ptsPlus) }] : []),
    ];
    return (
        <SectionCard title="Your Club" action={action}>
            <div className="flex items-center gap-2">
                <SimTeamTag identities={summary.identities} teamKey={key} />
                <span className="font-display-upright text-[28px] leading-none tabular-nums text-(--text-primary)">{team.wins}-{team.losses}</span>
            </div>
            <FactList facts={facts} />
        </SectionCard>
    );
}

/** The season's champion, or its best record when it had no postseason. */
function SeasonWinnerTile({ summary, clubs }: { summary: SeasonSimSummary; clubs: TakeoverClub[] }) {
    const records = Object.values(summary.standings.divisions).flat();
    const best = records.reduce((top, record) => (!top || record.win_pct > top.win_pct ? record : top), records.at(0));
    const winner = records.find(record => record.name === summary.champion) ?? best;
    if (!winner) return <LeadTile title="Season" headline={String(summary.year)} description="No games played." />;
    const nameOf = (key: string) => {
        const identity = summary.identities[key];
        const isTakeover = summary.takeover_abbrs?.includes(key);
        return (!isTakeover && clubs.find(club => club.abbreviation === key)?.name) || identity?.name || key;
    };
    const final = finalSeries(summary);
    return (
        <LeadTile
            title={summary.champion ? 'World Series champion' : 'Best record'}
            headline={nameOf(winner.name)}
            description={final
                ? `Beat the ${nameOf(final.loser)} ${final.winnerWins}-${final.loserWins} in the World Series after going ${winner.wins}-${winner.losses}.`
                : `Finished ${winner.wins}-${winner.losses}.`}
        />
    );
}

/** The Summary tab of a whole MLB season, with one club followed through it. */
export function MlbSeasonSummary({ summary, teamKey, onOpenTab, onWatchPostseason }: SummaryContext) {
    const { team, games, players } = useClubSeason(summary, teamKey);
    const clubs = useRealClubs(summary.year);

    const tiles = useMemo((): SummaryTile[] => {
        if (!team) return [];
        const actions = tileActions({ onOpenTab, onWatchPostseason });
        const clubGaps = surprises(summary, clubs ?? []);
        const outliers = outlierFacts(summary);
        return [
            ...(summary.postseason.length > 0 ? [{ id: 'last_rounds', title: 'How It Ended', width: 5 as const, content: <LastRoundsTile summary={summary} action={actions.watch} /> }] : []),
            { id: 'club', title: 'Your Club', width: 4, content: <ClubTile summary={summary} team={team} clubs={clubs ?? []} action={actions.performance} /> },
            { id: 'division_winners', title: 'Division Winners', width: 4, content: <DivisionLeadersTile title="Division Winners" summary={summary} teamKey={teamKey} action={actions.standings} /> },
            ...(clubGaps.length > 0 ? [{ id: 'surprises', title: 'Biggest Surprises', width: 4 as const, content: <SectionCard title="Biggest Surprises" action={actions.leagueStats}><FactList facts={clubGaps} /></SectionCard> }] : []),
            ...(summary.awards ? [{ id: 'award_winners', title: 'Award Winners', width: 7 as const, content: <AwardWinnersTile summary={summary} awards={summary.awards} action={actions.awards} /> }] : []),
            ...(outliers.length > 0 ? [{
                id: 'outliers', title: 'Far From Real Life', width: 5 as const,
                content: <SectionCard title="Far From Real Life" info="The players whose simulated OPS, or OPS allowed, was furthest from their real season." action={actions.leagueStats}><FactList facts={outliers} /></SectionCard>,
            }] : []),
            { id: 'top_performers', title: 'Top Performers', width: 8, startsHidden: true, content: <TopPerformersTile players={players} action={actions.performance} /> },
            ...rosterTiles({ summary, teamKey, players, action: actions.performance }).map(tile => ({ ...tile, startsHidden: true })),
            { id: 'win_pct', title: 'Win % Over Time', width: 7, startsHidden: true, content: <WinPctTile summary={summary} team={team} teamKey={teamKey} games={games} /> },
            {
                id: 'standings', title: 'Standings', width: 5, startsHidden: true,
                content: <StandingsTile title={team.division ? `${team.division} Standings` : undefined} summary={summary} records={divisionRecords(summary, team)} teamKey={teamKey} action={actions.standings} />,
            },
            { id: 'postseason', title: 'Your Club’s Postseason', width: 5, startsHidden: true, content: <PostseasonTile summary={summary} teamKey={teamKey} action={actions.watch} /> },
            ...teamNumberTiles(summary, team, games).map(tile => ({ ...tile, startsHidden: true })),
        ];
    }, [summary, team, games, players, clubs, teamKey, onOpenTab, onWatchPostseason]);

    if (!team) return null;
    return <SummaryTileGrid kind="mlb" lead={clubs ? <SeasonWinnerTile summary={summary} clubs={clubs} /> : <LeadTileSkeleton />} tiles={tiles} />;
}
