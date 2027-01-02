import { useCallback, useMemo } from 'react';
import { useAsyncData } from '../../../hooks/useAsyncData';
import { fetchSimSeasonTeams } from '../../../api/sim';
import type { SeasonSimSummary, SimTeamIdentity, SimTeamRecord, SimTeamSeason, TakeoverClub } from '../../../api/sim';

/** Schedule key -> who runs that team, as shown. Only a league has them. */
export type SimManagers = Record<string, string>;

/** Best record first, the way the sim seeds the postseason. Level teams go by the seed they were given. */
const byRecord = (a: SimTeamRecord, b: SimTeamRecord) =>
    b.win_pct - a.win_pct || b.wins - a.wins || (a.playoff_seeding ?? Infinity) - (b.playoff_seeding ?? Infinity) || 0;

/** Every team, best record first. */
export const allRecords = (summary: SeasonSimSummary) => Object.values(summary.standings.divisions).flat().sort(byRecord);

/** Teams playing for the same playoff spots: each division's winner, then everyone else, best first in both. */
export function playoffRace(divisions: SimTeamRecord[][]): { winners: SimTeamRecord[]; others: SimTeamRecord[] } {
    const winners = divisions.filter(records => records.length > 0).map(records => [...records].sort(byRecord)[0]).sort(byRecord);
    return { winners, others: divisions.flat().filter(record => !winners.includes(record)).sort(byRecord) };
}

/** Everyone who made the postseason, empty before it's set. Season sims saved without seeds still have its series. */
export function playoffRecords(summary: SeasonSimSummary): SimTeamRecord[] {
    const inSeries = new Set(summary.postseason.flatMap(series => [series.home_team, series.away_team]));
    return allRecords(summary).filter(record => record.playoff_seeding != null || inSeries.has(record.name));
}

/** Non-division-winner playoff spots per league for a sim year, mirroring `PostseasonFormat.year_range`
 *  in `core/simulation/models.py`. Only for a season with no postseason to read them from. */
function wildCardSpotsForYear(year: number): number {
    if (year >= 2022) return 3; // WILDCARD_3
    if (year >= 2012) return 2; // WILDCARD_2 (incl. 2020's simplification)
    if (year >= 1995) return 1; // WILDCARD_1
    return 0;                    // CHAMPIONSHIP_SERIES / WORLD_SERIES eras — no wild card
}

export type StandingsTable = {
    title: string;
    /** Best first. */
    records: SimTeamRecord[];
    /** Playoff spots this table decides. The line goes under that many teams. */
    cutAfter?: number;
    /** Games back of the last of those spots, rather than of first place. */
    isWildCard?: boolean;
};

/** Tables shown together, under a title when there's more than one group. */
export type StandingsGroup = { title: string; tables: StandingsTable[] };

const REGIONS = ['EAST', 'CENTRAL', 'WEST'];

/** East, Central, West. Any other division stays where it was. */
function byRegion([a]: [string, unknown], [b]: [string, unknown]): number {
    const [first, second] = [a, b].map(name => REGIONS.indexOf(name.split(' ').pop()?.toUpperCase() ?? ''));
    return first === -1 || second === -1 ? 0 : first - second;
}

/**
 * The standings as tables: each league's divisions, then its wild card race when the postseason has room for teams
 * that didn't win one. `playoffSpots` is how many of a league's teams make it, when that's a setting (0 for none).
 */
export function buildStandings(summary: SeasonSimSummary, playoffSpots?: number): StandingsGroup[] {
    const leagues = new Map<string, [string, SimTeamRecord[]][]>();
    for (const [division, records] of Object.entries(summary.standings.divisions)) {
        if (records.length === 0) continue;
        const league = records[0].league ?? division;
        leagues.set(league, [...(leagues.get(league) ?? []), [division, [...records].sort(byRecord)]]);
    }
    const made = new Set(playoffRecords(summary).map(record => record.name));
    const isIn = (record: SimTeamRecord) => made.has(record.name);

    const groups = [...leagues].sort(([a], [b]) => a.localeCompare(b)).map(([league, divisions]): StandingsGroup => {
        divisions.sort(byRegion);
        const tables = divisions.map(([title, records]): StandingsTable => ({ title, records }));
        if (tables.length === 1) {
            const [table] = tables;
            return { title: league, tables: [{ ...table, cutAfter: made.size > 0 ? table.records.filter(isIn).length : playoffSpots }] };
        }
        const { winners, others } = playoffRace(divisions.map(([, records]) => records));
        const spots = made.size > 0 ? others.filter(isIn).length
            : playoffSpots !== undefined ? Math.max(playoffSpots - winners.length, 0)
            : wildCardSpotsForYear(summary.year);
        const cutAfter = Math.min(spots, others.length);
        if (cutAfter > 0) tables.push({ title: leagues.size > 1 ? `${league} Wild Card` : 'Wild Card', records: others, cutAfter, isWildCard: true });
        return { title: league, tables };
    });

    // Leagues with just a table each sit side by side
    return groups.every(group => group.tables.length === 1) ? [{ title: '', tables: groups.flatMap(group => group.tables) }] : groups;
}

/** Resolve a schedule key to its branding. The takeover team's key is the club it replaced. */
export function useIdentity(summary: SeasonSimSummary) {
    return (abbr: string | null): SimTeamIdentity | null => (abbr ? summary.identities[abbr] ?? null : null);
}

export function label(identity: SimTeamIdentity | null, fallback: string): string {
    return identity?.abbreviation ?? fallback;
}

/**
 * A team's wins-per-roster-point indexed against the league average for the season, in the same
 * "100 = average" style as OPS+/ERA+: 100 means the team won at the league's typical rate for
 * what it spent, >100 means it won more per point than average (spent wisely), <100 means it took
 * more points per win than average. Every division's `TeamRecord.points` already carries the
 * built roster's point cost (bench-multiplier-adjusted), so the league baseline needs no extra
 * data beyond what the standings already report. Null when there's no meaningful baseline (e.g.
 * a season with no roster point costs at all).
 *
 * Takes the resolved focus team explicitly rather than reading `summary.team` - that field is
 * null for an open sim, where the caller resolves a team via `useClubSeason` first.
 */
export function computePtsEfficiency(summary: SeasonSimSummary, team: Pick<SimTeamSeason, 'wins' | 'points'> | null): number | null {
    if (!team || team.points <= 0) return null;

    let leagueWins = 0;
    let leaguePoints = 0;
    for (const records of Object.values(summary.standings.divisions)) {
        for (const record of records) {
            leagueWins += record.wins;
            leaguePoints += record.points;
        }
    }
    if (leaguePoints <= 0) return null;

    const leagueRate = leagueWins / leaguePoints;
    if (leagueRate <= 0) return null;

    const teamRate = team.wins / team.points;
    return Math.round((teamRate / leagueRate) * 100);
}

export type RecordComparisonEntry = {
    abbr: string;
    identity: SimTeamIdentity | null;
    simWins: number;
    simLosses: number;
    realWins: number;
    realLosses: number;
    /** Sim win% minus real win% - positive means the sim team won more than it actually did that year. */
    diff: number;
};

const RECORD_COMPARISON_LIMIT = 5;

function realWinPct(club: TakeoverClub): number {
    const games = club.wins + club.losses;
    return games > 0 ? club.wins / games : 0;
}

/** Every real club's record in `year`. Null while loading, empty when there are none to compare with. */
export function useRealClubs(year: number): TakeoverClub[] | null {
    const load = useCallback(() => fetchSimSeasonTeams(year).then(({ teams }) => teams), [year]);
    const { data, isLoading } = useAsyncData(load);
    return isLoading ? null : data ?? [];
}

/**
 * Joins each division's sim standings against that year's real MLB records - fetched the same way
 * the pre-sim club picker does, via `fetchSimSeasonTeams` - to surface the clubs whose simulated
 * record diverged most from what actually happened. The team-level counterpart to
 * `summary.outliers`'s player-level OPS surprises. `SimTeamRecord.name` and
 * `TakeoverClub.abbreviation` are both built from the backend's `normalized_team_abbr` helper, so
 * a plain string join is safe.
 */
export function useRecordComparison(summary: SeasonSimSummary): { overperformers: RecordComparisonEntry[]; underperformers: RecordComparisonEntry[]; loading: boolean } {
    const clubs = useRealClubs(summary.year);

    return useMemo(() => {
        if (clubs === null) return { overperformers: [], underperformers: [], loading: true };
        if (clubs.length === 0) return { overperformers: [], underperformers: [], loading: false };

        const realByAbbr = new Map(clubs.map(club => [club.abbreviation, club]));
        const takeoverAbbrs = new Set(summary.takeover_abbrs ?? []);
        const entries: RecordComparisonEntry[] = [];
        for (const records of Object.values(summary.standings.divisions)) {
            for (const record of records) {
                if (takeoverAbbrs.has(record.name)) continue;
                const real = realByAbbr.get(record.name);
                // Nothing to compare with before a season's first game
                if (!real || real.wins + real.losses === 0) continue;
                entries.push({
                    abbr: record.name,
                    identity: record.identity,
                    simWins: record.wins,
                    simLosses: record.losses,
                    realWins: real.wins,
                    realLosses: real.losses,
                    diff: record.win_pct - realWinPct(real),
                });
            }
        }

        const overperformers = entries.filter(e => e.diff > 0).sort((a, b) => b.diff - a.diff).slice(0, RECORD_COMPARISON_LIMIT);
        const underperformers = entries.filter(e => e.diff < 0).sort((a, b) => a.diff - b.diff).slice(0, RECORD_COMPARISON_LIMIT);
        return { overperformers, underperformers, loading: false };
    }, [summary.standings.divisions, summary.takeover_abbrs, clubs]);
}
