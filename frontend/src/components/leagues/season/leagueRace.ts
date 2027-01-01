import type { SeasonSimSummary, SimTeamRecord } from '../../../api/sim';
import { ordinal } from '../../../functions/formatters';
import { gamesAhead } from '../../team_builder/sim/summary/recordGap';

const byRecord = (a: SimTeamRecord, b: SimTeamRecord) => b.win_pct - a.win_pct || b.wins - a.wins;
const plural = (count: number) => `${count} ${count === 1 ? 'game' : 'games'}`;
const nameOf = (record: SimTeamRecord) => record.identity?.name ?? record.name;

export const allRecords = (summary: SeasonSimSummary) => Object.values(summary.standings.divisions).flat().sort(byRecord);

/** Teams playing for the same playoff spots, division winners first, the way the bracket seeds them. */
function playoffOrder(summary: SeasonSimSummary, league: string | null): SimTeamRecord[] {
    const isIn = (record: SimTeamRecord) => league === null || record.league === league;
    const divisions = Object.values(summary.standings.divisions).map(records => records.filter(isIn)).filter(records => records.length > 0);
    const winners = divisions.map(records => [...records].sort(byRecord)[0]).sort(byRecord);
    return [...winners, ...divisions.flat().filter(record => !winners.includes(record)).sort(byRecord)];
}

export type RaceStatus = { headline: string; detail: string };

/**
 * Where a team stands in the race for the postseason. `spots` is how many make it, split between the leagues when
 * `isByLeague`. Null for a team not in the standings.
 */
export function teamRace(summary: SeasonSimSummary, teamKey: string, spots: number, isByLeague: boolean): RaceStatus | null {
    const mine = allRecords(summary).find(record => record.name === teamKey);
    if (!mine) return null;
    const division = [...(Object.values(summary.standings.divisions).find(records => records.includes(mine)) ?? [])].sort(byRecord);
    const order = playoffOrder(summary, isByLeague ? mine.league : null);
    const open = isByLeague ? spots / 2 : spots;
    const place = order.indexOf(mine) + 1;
    const isLeading = division[0] === mine;

    const firstOut = order[open];
    const lastIn = order[Math.min(open, order.length) - 1];
    const isHolding = place <= open;
    const cushion = firstOut ? gamesAhead(mine, firstOut) : null;
    const detail = open === 0 ? 'This league has no postseason, so the best record wins.'
        : isHolding ? `You hold playoff spot ${place} of ${Math.min(open, order.length)}${cushion && cushion > 0 ? `, ${plural(cushion)} clear of ${nameOf(firstOut)}` : ''}.`
        : `The top ${open}${isByLeague && mine.league ? ` in the ${mine.league}` : ''} make the postseason. The last spot belongs to ${nameOf(lastIn)}.`;

    if (!isHolding && open > 0) {
        const behind = Math.max(gamesAhead(lastIn, mine), 0);
        return { headline: behind === 0 ? 'Level with the last playoff spot' : `${plural(behind)} out of the playoffs`, detail };
    }
    const rival = isLeading ? division[1] : division[0];
    if (!rival) return { headline: `${ordinal(place)} place`, detail };
    const gap = Math.abs(gamesAhead(mine, rival));
    if (gap === 0) return { headline: `Tied with ${nameOf(rival)}`, detail };
    return { headline: isLeading ? `${plural(gap)} up on ${nameOf(rival)}` : `${plural(gap)} back of ${nameOf(rival)}`, detail };
}

/** Who's ahead of everyone, for someone without a team to follow. */
export function leagueRace(summary: SeasonSimSummary): RaceStatus {
    const [first, second] = allRecords(summary);
    if (!first) return { headline: 'No games yet', detail: '' };
    const gap = second ? gamesAhead(first, second) : 0;
    const record = `${first.wins}-${first.losses}`;
    if (!second || gap === 0) return { headline: `${nameOf(first)} out front`, detail: second ? `${record}, level with ${nameOf(second)}.` : record };
    return { headline: `${nameOf(first)} up by ${gap}`, detail: `${record}, the best record in the league. Next is ${nameOf(second)} at ${second.wins}-${second.losses}.` };
}
