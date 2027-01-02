import type { SeasonSimSummary, SeriesMVP, SimSeriesLine } from '../../../api/sim';
import { ROUND_ORDER } from './roundLabel';

/** Whether a spot in the bracket is still waiting on an earlier round. 'TBD' is also Tampa Bay's real code in
 *  older seasons, so a club by that name counts as a team. */
export const isOpenSpot = (summary: SeasonSimSummary, teamKey: string) => teamKey === 'TBD' && !summary.identities[teamKey];

/** Whether both of a series' teams are known. */
export const isSeriesSet = (summary: SeasonSimSummary, series: SimSeriesLine) => (
    !isOpenSpot(summary, series.home_team) && !isOpenSpot(summary, series.away_team)
);

export const isInSeries = (series: SimSeriesLine, teamKey: string | null | undefined) => (
    !!teamKey && (series.home_team === teamKey || series.away_team === teamKey)
);

/** The MVP of a series, which only the last two rounds have. */
export function seriesMvp(summary: SeasonSimSummary, series: SimSeriesLine): SeriesMVP | undefined {
    return summary.awards?.series_mvps?.find(mvp => (
        mvp.round === series.round && (mvp.league ?? null) === (series.league ?? null) && mvp.team === series.winner
    ));
}

/** The series to open on: one being played, the viewer's own first, or else the last one with its teams set. */
export function featuredSeries(summary: SeasonSimSummary, teamKey?: string | null): SimSeriesLine | null {
    const ready = summary.postseason.filter(series => isSeriesSet(summary, series));
    const playing = ready.filter(series => !series.winner);
    return playing.find(series => isInSeries(series, teamKey)) ?? playing[0] ?? ready.at(-1) ?? null;
}

/** A series and the ones whose winners play in it. A team with a bye has no series feeding it. */
export type BracketNode = { series: SimSeriesLine; feeders: BracketNode[] };

/**
 * The postseason as a tree, from the World Series back. A series feeds the one its winner went on to play in. Until
 * it has one its place in the list decides, since a league lists its series in bracket order. Null when the series
 * don't make a bracket, like a round robin's.
 */
export function buildBracketTree(postseason: SimSeriesLine[]): BracketNode | null {
    const rounds = ROUND_ORDER.map(round => postseason.filter(series => series.round === round)).filter(list => list.length > 0);
    const final = rounds.at(-1);
    if (final?.length !== 1 || final[0].round !== 'WS') return null;

    const parentOf = new Map<SimSeriesLine, SimSeriesLine>();
    rounds.slice(0, -1).forEach((list, i) => {
        for (const series of list) {
            const parents = rounds[i + 1].filter(next => next.league === series.league || next.league === null);
            const siblings = list.filter(other => other.league === series.league || parents.some(next => next.league === null));
            const parent = parents.find(next => isInSeries(next, series.winner))
                ?? parents[Math.floor(siblings.indexOf(series) * parents.length / siblings.length)];
            if (parent) parentOf.set(series, parent);
        }
    });

    let placed = 0;
    let isBracket = true;
    const nodeFor = (series: SimSeriesLine): BracketNode => {
        const feeders = postseason.filter(other => parentOf.get(other) === series);
        placed += 1;
        if (feeders.length > 2) isBracket = false;
        return { series, feeders: feeders.map(nodeFor) };
    };
    const root = nodeFor(final[0]);
    return isBracket && placed === postseason.length ? root : null;
}

/** The postseason by round, first to last, with any the bracket doesn't know in the order they were played. */
export function seriesByRound(postseason: SimSeriesLine[]): [string, SimSeriesLine[]][] {
    const names = [...new Set(postseason.map(series => series.round))];
    const order = (round: string) => ROUND_ORDER.indexOf(round);
    return names.sort((a, b) => order(a) - order(b)).map(round => [round, postseason.filter(series => series.round === round)]);
}
