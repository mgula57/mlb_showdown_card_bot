import type { SeasonSimSummary } from '../../../../api/sim';

/** The series that decided the season. Null until it has. */
export function finalSeries(summary: SeasonSimSummary) {
    const final = summary.postseason.find(line => line.winner != null && line.winner === summary.champion && line.round === 'WS');
    if (!final) return null;
    const isHome = final.winner === final.home_team;
    return {
        winner: isHome ? final.home_team : final.away_team,
        loser: isHome ? final.away_team : final.home_team,
        winnerWins: isHome ? final.home_team_wins : final.away_team_wins,
        loserWins: isHome ? final.away_team_wins : final.home_team_wins,
    };
}
