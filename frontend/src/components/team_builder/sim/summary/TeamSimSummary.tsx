import { useMemo } from 'react';
import { useClubSeason } from '../simClubSeason';
import { AwardsTile } from './AwardsTile';
import { teamNumberTiles } from './teamNumberTiles';
import { PostseasonTile } from './PostseasonTile';
import { RealClubTile } from './RealClubTile';
import { rosterTiles } from './rosterTiles';
import { StandingsTile } from './StandingsTile';
import { SummaryTileGrid, type SummaryTile } from './SummaryTileGrid';
import { divisionRecords, tileActions, type SummaryContext } from './tileContext';
import { TopPerformersTile } from './TopPerformersTile';
import { WinPctTile } from './WinPctTile';

/** The Summary tab of a team's own season: one of the user's teams in a real club's place. */
export function TeamSimSummary({ summary, teamKey, onOpenTab, onWatchPostseason }: SummaryContext) {
    const { team, games, players } = useClubSeason(summary, teamKey);

    const tiles = useMemo((): SummaryTile[] => {
        if (!team) return [];
        const actions = tileActions({ onOpenTab, onWatchPostseason });
        return [
            { id: 'postseason', title: 'Postseason', width: 5, content: <PostseasonTile summary={summary} teamKey={teamKey} action={actions.watch} /> },
            ...teamNumberTiles(summary, team, games),
            { id: 'win_pct', title: 'Win % Over Time', width: 7, content: <WinPctTile summary={summary} team={team} teamKey={teamKey} games={games} /> },
            {
                id: 'standings', title: 'Standings', width: 5,
                content: <StandingsTile title={team.division ? `${team.division} Standings` : undefined} summary={summary} records={divisionRecords(summary, team)} teamKey={teamKey} action={actions.standings} />,
            },
            { id: 'top_performers', title: 'Top Performers', width: 8, content: <TopPerformersTile players={players} action={actions.performance} /> },
            ...(summary.awards ? [{ id: 'awards', title: 'Awards', width: 4 as const, content: <AwardsTile awards={summary.awards} players={players} action={actions.awards} /> }] : []),
            ...rosterTiles({ summary, teamKey, players, action: actions.performance }),
        ];
    }, [summary, team, games, players, teamKey, onOpenTab, onWatchPostseason]);

    if (!team) return null;
    return <SummaryTileGrid kind="team" lead={<RealClubTile summary={summary} team={team} />} tiles={tiles} />;
}
