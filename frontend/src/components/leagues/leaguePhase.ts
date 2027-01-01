import type { LeagueSeason, LeagueState } from '../../api/leagues';
import { currentRound } from '../team_builder/sim/postseasonProgress';
import { SEASON_STATUS_LABEL, isDraftLeague, readyCount, waitingLabel } from './leagueUi';
import { gamesPlayed } from './season/seasonProgress';

export type LeaguePhase = {
    title: string;
    /** Happening right now: a draft or a sim. */
    isLive?: boolean;
    /** Done and total: seats or teams in, teams ready, games simmed, or games of the regular season. */
    progress?: [number, number];
    /** The postseason round being played. */
    round?: string;
};

/** Where a league is in its year, from filling up to the offseason, as far as `shown` can go without spoiling a replay. */
export function leaguePhase({ league, slots, entries, season, teams }: LeagueState, shown: LeagueSeason | null): LeaguePhase {
    if (!season) {
        const { team_count: seats } = league.settings;
        // Once the seats are gone, it's the teams that are still to come
        const isEntering = !isDraftLeague(league.settings) && slots.length >= seats;
        return { title: waitingLabel(league.settings), progress: isEntering ? [entries.length, slots.length] : [slots.length, seats] };
    }
    if (season.job_status === 'running') return { title: 'Simulating', isLive: true, progress: [season.job_progress, season.job_total] };
    if (!shown) return { title: 'New results' };
    if (shown.status === 'complete') return { title: 'Offseason' };

    const title = SEASON_STATUS_LABEL[shown.status];
    if (shown.status === 'drafting') return { title, isLive: true };
    if (shown.status === 'postseason') return { title, round: currentRound(shown.summary)?.label };
    if (shown.status === 'setup') return { title, progress: readyCount(teams) };
    const total = shown.config.games_per_team;
    return { title, progress: total ? [gamesPlayed(shown.summary), total] : undefined };
}

/** Whole percent done, rounded down so it only reads 100 at the end. */
export const progressPercent = ([done, total]: [number, number]): number => (total ? Math.min(100, Math.floor((done / total) * 100)) : 0);
