import type { SeasonSimSummary, SimTeamSeason } from '../../../../api/sim';

/** What every season summary gets from the page around it (`SimResult`). */
export type SummaryContext = {
    summary: SeasonSimSummary;
    /** Schedule key of the team the page is about. */
    teamKey: string;
    onOpenTab: (tab: string) => void;
    /** Plays the postseason back. Left out when there's nothing to play. */
    onWatchPostseason?: () => void;
};

/** The tile links that lead to another tab or the replay. */
export function tileActions({ onOpenTab, onWatchPostseason }: Pick<SummaryContext, 'onOpenTab' | 'onWatchPostseason'>) {
    const open = (label: string, tab: string) => ({ label, onClick: () => onOpenTab(tab) });
    return {
        watch: onWatchPostseason && { label: 'Watch it back', onClick: onWatchPostseason },
        standings: open('All standings', 'standings'),
        performance: open('Team performance', 'team_performance'),
        awards: open('All awards', 'awards'),
        leaders: open('All leaders', 'leaders'),
        leagueStats: open('League stats', 'league_stats'),
        schedule: open('Schedule', 'schedule'),
        postseason: open('Full bracket', 'postseason'),
    };
}

export const divisionRecords = (summary: SeasonSimSummary, team: SimTeamSeason) => (team.division && summary.standings.divisions[team.division]) || [];
