import type { SimStatLine } from '../../../api/sim';
import type { CardDatabaseRecord } from '../../../api/card_db/cardDatabase';
import type { CardItemStatBadge } from '../../cards/CardItemCompact';

// Column sets mirror HITTER_CATEGORIES / PITCHER_CATEGORIES in reporting.py so the web tables
// and the CLI tables never drift. Keys are StatCategory values.
export const HITTER_COLUMNS = ['g', 'pa', 'ba', 'obp', 'slg', 'ops', 'ops+', '2b', '3b', 'hr', 'rbi', 'bb', 'so', 'sb', 'r', 'wRC+', 'advantage_pct', 'own_chart_out_pct'];
export const PITCHER_COLUMNS = ['g', 'wins', 'losses', 'sv', 'bs', 'era', 'whip', 'ip', 'er', 'hr', 'hr_own_chart', 'so9', 'gidp', 'advantage_pct', 'own_chart_out_pct'];
// The League Stats "SIM vs. REAL" comparison table's column sets - `HITTER_COLUMNS`/
// `PITCHER_COLUMNS` minus whatever `SeasonReport.print_real_life_comparison`'s `stats_to_ignore`
// drops for having no real-life league-average counterpart (W/L/SV/BS, own-chart HR, and G itself),
// plus ADV%/OCHO% - the CLI keeps those, but they're dropped here too since they're engine-roll
// concepts with no real-life meaning to compare against, not just a missing baseline number.
const COMPARISON_IGNORE = ['advantage_pct', 'own_chart_out_pct', 'wOBA', 'wRC+', 'ops+'];
export const HITTER_COMPARISON_COLUMNS = HITTER_COLUMNS.filter(key => key !== 'g' && !COMPARISON_IGNORE.includes(key));
export const PITCHER_COMPARISON_COLUMNS = PITCHER_COLUMNS.filter(key => !['g', 'wins', 'losses', 'sv', 'bs', 'hr_own_chart', ...COMPARISON_IGNORE].includes(key));
const RATE_KEYS = new Set(['ba', 'obp', 'slg', 'ops', 'wOBA', 'real_ops', 'ops_diff']);
const PERCENT_KEYS = new Set(['advantage_pct', 'own_chart_out_pct']);
// SHORT HEADERS FOR KEYS WHOSE UPPERCASED VALUE WOULDN'T FIT A COLUMN - MIRRORS StatCategory.abbreviation.
export const COLUMN_LABELS: Record<string, string> = { advantage_pct: 'ADV%', own_chart_out_pct: 'OCHO%', wins: 'W', losses: 'L', hr_own_chart: 'HR-OC', gidp: 'GDP', real_ops: 'OPS (REAL)', ops_diff: 'DIFF' };

// Shown on `CardDetail`'s tooltip banner wherever a card is opened with `simStats` set, so it's
// clear the SIM column/highlights reflect this simulated season, not the card's real one.
export const SIM_STATS_TOOLTIP = "Stats highlighted in red reflect this simulated season, not the player's real-life season.";

export function formatStat(key: string, value: number | undefined): string {
    if (value === undefined) return '—';
    if (PERCENT_KEYS.has(key)) return `${(value * 100).toFixed(1)}%`;
    if (RATE_KEYS.has(key)) return value.toFixed(3).replace(/^0\./, '.');
    if (key === 'era' || key === 'whip') return value.toFixed(2);
    if (key === 'ip' || key === 'so9') return value.toFixed(1);
    return String(Math.round(value));
}

// A CLASSIC-style highlight category, mirroring `StatHighlightsCategory` in
// mlb_showdown_bot/core/card/stats/stat_highlights.py: `multiplier` alone is the sort rank for a
// category with no `cutoff` (it always shows, regardless of value); a category WITH a cutoff is
// ranked by how the player's value compares to a 650-PA-pace cutoff, and is dropped entirely at 0
// (a zero-value counting stat can never clear a positive cutoff there either).
type HighlightCategory = { key: string; label: string; multiplier: number; cutoff?: number; isPaMetric?: boolean };

const HITTER_HIGHLIGHT_CATEGORIES: HighlightCategory[] = [
    { key: 'g', label: 'G', multiplier: 10.0 },
    { key: 'hr', label: 'HR', multiplier: 1.0, cutoff: 20, isPaMetric: true },
    { key: 'sb', label: 'SB', multiplier: 1.0, cutoff: 17, isPaMetric: true },
    { key: 'rbi', label: 'RBI', multiplier: 0.85, cutoff: 85, isPaMetric: true },
    { key: '2b', label: '2B', multiplier: 1.0, cutoff: 30, isPaMetric: true },
    { key: '3b', label: '3B', multiplier: 1.0, cutoff: 6, isPaMetric: true },
    { key: 'h', label: 'H', multiplier: 1.0, cutoff: 170, isPaMetric: true },
];

// CLASSIC proper ranks pitchers on W / SV / ERA / WHIP / IP; the sim now tracks W and SV per
// pitcher (see `Game._award_pitcher_decisions`), so both are here. K/9 stays on as an extra
// "how dominant" signal CLASSIC itself doesn't use.
const PITCHER_HIGHLIGHT_CATEGORIES: HighlightCategory[] = [
    { key: 'g', label: 'G', multiplier: 10.0 },
    { key: 'wins', label: 'W', multiplier: 1.0, cutoff: 15 },
    { key: 'sv', label: 'SV', multiplier: 1.0, cutoff: 30 },
    { key: 'era', label: 'ERA', multiplier: 5.0 },
    { key: 'whip', label: 'WHIP', multiplier: 3.0 },
    { key: 'ip', label: 'IP', multiplier: 2.0 },
    { key: 'so9', label: 'K/9', multiplier: 1.0, cutoff: 8.5 },
];

function highlightRank(category: HighlightCategory, value: number, pa: number | undefined): number {
    if (category.cutoff === undefined) return category.multiplier;
    const denominator = category.isPaMetric && pa ? pa / 650 : 1;
    const perPace = denominator > 0 ? value / denominator : value;
    return (perPace / category.cutoff) * category.multiplier;
}

/**
 * A highlight ribbon built from a sim statline — the simulated-season equivalent of
 * `CardDatabaseRecord.stat_highlights_list` (the card's own real-life highlights), for sim result
 * screens that should show what a player did in THIS simulated season, not their real one. Mirrors
 * `ShowdownPlayerCard._generate_stat_highlights_list`'s CLASSIC category set and sort/skip rules
 * as closely as the stats available on a `SimStatLine` allow.
 */
export function buildSimStatHighlights(row: SimStatLine): string[] {
    const s = row.stats;
    const isPitcher = row.player_type === 'Pitcher';
    const pa = s['pa'];

    const entries: { label: string; rank: number }[] = [];
    for (const category of (isPitcher ? PITCHER_HIGHLIGHT_CATEGORIES : HITTER_HIGHLIGHT_CATEGORIES)) {
        const value = s[category.key];
        if (value === undefined) continue;
        if (category.cutoff !== undefined && value === 0) continue;
        entries.push({ label: `${formatStat(category.key, value)} ${category.label}`, rank: highlightRank(category, value, pa) });
    }

    // SLASHLINE HAS NO SINGLE STAT KEY, SO IT ISN'T PART OF THE CATEGORY LOOP ABOVE - SAME RANK AS ERA (5.0).
    if (!isPitcher && s['ba'] !== undefined && s['obp'] !== undefined && s['slg'] !== undefined) {
        entries.push({ label: `${formatStat('ba', s['ba'])}/${formatStat('obp', s['obp'])}/${formatStat('slg', s['slg'])}`, rank: 5.0 });
    }

    entries.sort((a, b) => b.rank - a.rank);
    return entries.map(e => e.label);
}

export type KpiComparison = { direction: 'up' | 'down' | 'flat'; isGood: boolean; label: string };
export type TeamKpi = { label: string; value: string; comparison?: KpiComparison };

// ERA/WHIP are the only stats where a lower rate is the favorable direction - everything else
// (AVG/OBP/SLG/OPS/HR/RBI, K/9, IP) is better when it's higher.
export const LOWER_IS_BETTER_KEYS = new Set(['era', 'whip']);

export type StatDiffDirection = 'up' | 'down' | 'flat';

export type StatDiff = { magnitude: number; direction: StatDiffDirection; isGood: boolean };

/** Direction + magnitude for a sim-vs-real (or any two-value) comparison, colored by whether that
 * direction is favorable. `lowerIsBetter` defaults to false (up is good) - pass `true` for a stat
 * where a lower value wins (ERA/WHIP, or OPS-against on a pitcher's outlier row, where the "good"
 * direction depends on context `LOWER_IS_BETTER_KEYS` can't capture from the key alone).
 * `flatThreshold` avoids a noisy arrow on a value that's effectively tied. Feeds `DiffBadge`
 * (`DiffIndicator.tsx`). */
export function computeDiff(delta: number, opts: { lowerIsBetter?: boolean; flatThreshold?: number } = {}): StatDiff {
    const { lowerIsBetter = false, flatThreshold = 0 } = opts;
    if (Math.abs(delta) <= flatThreshold) return { magnitude: delta, direction: 'flat', isGood: true };
    const direction: StatDiffDirection = delta > 0 ? 'up' : 'down';
    const isGood = lowerIsBetter ? direction === 'down' : direction === 'up';
    return { magnitude: delta, direction, isGood };
}

/** BI-style "vs. league average" delta for a team KPI tile. Flat inside +/-1% avoids a noisy
 * arrow on a value that's effectively tied with the league average. */
function compareToLeague(key: string, teamValue: number, leagueValue: number | undefined): KpiComparison | undefined {
    if (leagueValue === undefined) return undefined;
    const denominator = leagueValue > 0 ? leagueValue : 1;
    const pctDiff = ((teamValue - leagueValue) / denominator) * 100;
    if (Math.abs(pctDiff) < 1) return { direction: 'flat', isGood: true, label: 'lg avg' };
    const direction: KpiComparison['direction'] = pctDiff > 0 ? 'up' : 'down';
    const isGood = LOWER_IS_BETTER_KEYS.has(key) ? direction === 'down' : direction === 'up';
    return { direction, isGood, label: `${pctDiff > 0 ? '+' : ''}${pctDiff.toFixed(1)}% vs lg avg` };
}

/** `league` carries LEAGUE TOTALS, not per-team averages - fine as-is for rate stats (already a
 * league-wide rate), but a counting stat needs dividing by team count first. */
function perTeamAvg(total: number | undefined, teamCount: number | undefined): number | undefined {
    return total !== undefined && teamCount ? total / teamCount : undefined;
}

export function sumStat(rows: SimStatLine[], key: string): number {
    return rows.reduce((sum, row) => sum + (row.stats[key] ?? 0), 0);
}

/** Rate stats (BA, ERA, …) are already computed per-player server-side, so a team total weights
 * each row by its opportunity count rather than re-deriving the rate from raw components the
 * frontend doesn't have. This is exact for anything defined per unit of the weight (WHIP/SO9 per
 * IP), and a close approximation for anything defined per AB rather than PA (BA/SLG). */
export function weightedAvgStat(rows: SimStatLine[], key: string, weightKey: string): number {
    let weightedSum = 0;
    let totalWeight = 0;
    for (const row of rows) {
        const weight = row.stats[weightKey] ?? 0;
        const value = row.stats[key];
        if (value === undefined || weight <= 0) continue;
        weightedSum += value * weight;
        totalWeight += weight;
    }
    return totalWeight > 0 ? weightedSum / totalWeight : 0;
}

/** Team-level KPI tiles for the batting tab — counting stats summed, rate stats PA-weighted.
 * `league`/`teamCount` (league-wide hitter totals + number of clubs in the league) are optional so
 * this still works wherever a league baseline isn't available; when given, each tile gets a
 * `comparison` against the league average for that stat. */
export function buildHitterTeamKpis(rows: SimStatLine[], league?: SimStatLine, teamCount?: number): TeamKpi[] {
    if (rows.length === 0) return [];
    const l = league?.stats;
    const ba = weightedAvgStat(rows, 'ba', 'pa');
    const obp = weightedAvgStat(rows, 'obp', 'pa');
    const slg = weightedAvgStat(rows, 'slg', 'pa');
    const ops = weightedAvgStat(rows, 'ops', 'pa');
    const hr = sumStat(rows, 'hr');
    const rbi = sumStat(rows, 'rbi');
    return [
        { label: 'AVG', value: formatStat('ba', ba), comparison: compareToLeague('ba', ba, l?.['ba']) },
        { label: 'OBP', value: formatStat('obp', obp), comparison: compareToLeague('obp', obp, l?.['obp']) },
        { label: 'SLG', value: formatStat('slg', slg), comparison: compareToLeague('slg', slg, l?.['slg']) },
        { label: 'OPS', value: formatStat('ops', ops), comparison: compareToLeague('ops', ops, l?.['ops']) },
        { label: 'HR', value: formatStat('hr', hr), comparison: compareToLeague('hr', hr, perTeamAvg(l?.['hr'], teamCount)) },
        { label: 'RBI', value: formatStat('rbi', rbi), comparison: compareToLeague('rbi', rbi, perTeamAvg(l?.['rbi'], teamCount)) },
    ];
}

/** Team-level KPI tiles for the pitching tab — counting stats summed, rate stats IP-weighted.
 * See `buildHitterTeamKpis` for the `league`/`teamCount` comparison params. */
export function buildPitcherTeamKpis(rows: SimStatLine[], league?: SimStatLine, teamCount?: number): TeamKpi[] {
    if (rows.length === 0) return [];
    const l = league?.stats;
    const era = weightedAvgStat(rows, 'era', 'ip');
    const whip = weightedAvgStat(rows, 'whip', 'ip');
    const so9 = weightedAvgStat(rows, 'so9', 'ip');
    const ip = sumStat(rows, 'ip');
    return [
        { label: 'ERA', value: formatStat('era', era), comparison: compareToLeague('era', era, l?.['era']) },
        { label: 'WHIP', value: formatStat('whip', whip), comparison: compareToLeague('whip', whip, l?.['whip']) },
        { label: 'K/9', value: formatStat('so9', so9), comparison: compareToLeague('so9', so9, l?.['so9']) },
        { label: 'IP', value: formatStat('ip', ip), comparison: compareToLeague('ip', ip, perTeamAvg(l?.['ip'], teamCount)) },
    ];
}

function pct(numerator: number, denominator: number): number {
    return denominator > 0 ? numerator / denominator : 0;
}

/** KPI tiles for the "League Stats" tab — the board game's own dice-roll outcomes (advantage
 * rolls, own-chart results, double play / extra-base / steal rolls), distinct from regular
 * baseball stats. These describe the simulation engine itself (how the dice broke this season),
 * not any one club, so they're pulled from `summary.league_totals` — already summed across every
 * plate appearance in the season — rather than one team's roster. Sourcing from a single club's
 * hitters/pitchers would pool two disjoint, unrelated PA samples (the club's own plate appearances
 * vs. the plate appearances its pitching staff faced, against dozens of different opponents)
 * under one club's name, which is misleading — e.g. Hitter/Pitcher Advantage% only sum to 100%
 * when both sides are drawn from the same PA pool, as they are here. */
export function buildLeagueStatsKpis(leagueTotals: Record<string, SimStatLine>): TeamKpi[] {
    const hitter = leagueTotals['Hitter']?.stats;
    const pitcher = leagueTotals['Pitcher']?.stats;
    if (!hitter || !pitcher) return [];
    const sb = hitter['sb'] ?? 0;
    const cs = hitter['cs'] ?? 0;
    // Denominator is advantage rolls actually made (hadv + padv), not raw PA count — a PA can end
    // (e.g. a runner thrown out stealing for the third out) before the advantage die is ever
    // rolled, and `pa` includes those, which would otherwise pull both percentages under 100%.
    // Both percentages share this one league-wide total (a hitter statline never accumulates padv
    // and a pitcher statline never accumulates hadv, so summing within one side just collapses
    // back to that side's own numerator and divides it by itself).
    const advRolls = (hitter['hadv'] ?? 0) + (pitcher['padv'] ?? 0);
    return [
        { label: 'Hitter Advantage%', value: formatStat('advantage_pct', pct(hitter['hadv'] ?? 0, advRolls)) },
        { label: 'Pitcher Advantage%', value: formatStat('advantage_pct', pct(pitcher['padv'] ?? 0, advRolls)) },
        { label: 'Own Chart Out% (Hit)', value: formatStat('own_chart_out_pct', pct(hitter['own_chart_out'] ?? 0, hitter['hadv'] ?? 0)) },
        { label: 'Own Chart Out% (Pit)', value: formatStat('own_chart_out_pct', pct(pitcher['own_chart_out'] ?? 0, pitcher['padv'] ?? 0)) },
        { label: 'DP Success%', value: formatStat('advantage_pct', pct(pitcher['gidp'] ?? 0, pitcher['gidpa'] ?? 0)) },
        { label: 'Extra Base Success%', value: formatStat('advantage_pct', pct(hitter['xb'] ?? 0, hitter['xba'] ?? 0)) },
        { label: 'SB Success%', value: formatStat('advantage_pct', pct(sb, sb + cs)) },
        { label: 'Pitcher Chart HR', value: formatStat('hr', pitcher['hr_own_chart'] ?? 0) },
        { label: '21+ Swing Rolls', value: formatStat('hr', (hitter['swing21'] ?? 0) + (pitcher['swing21'] ?? 0)) },
    ];
}

/** A finite number, or undefined - for stat values that may arrive as strings or nulls. */
function toNumber(value: unknown): number | undefined {
    if (value === null || value === undefined || value === '') return undefined;
    const num = Number(value);
    return Number.isFinite(num) ? num : undefined;
}

// A SIM-VS-REAL GAP INSIDE THESE COUNTS AS EVEN (GREY DASH) RATHER THAN A NOISY ARROW.
const SIM_VS_REAL_FLAT_THRESHOLD = { ops: 0.010, era: 0.10 };

export type SimVsReal = {
    /** 'ops' for a hitter, 'era' for a pitcher. */
    key: 'ops' | 'era';
    simValue: number | undefined;
    /** Undefined when the card has no real-life stat (e.g. some custom cards) - then no `diff`. */
    diff: StatDiff | undefined;
    /** "Sim OPS .784 vs. real .812", or just "Sim OPS" with no real value to compare. */
    title: string;
};

/** A player's headline sim stat (OPS / ERA) against their card's real-life season - drives the
 * green/red arrows on the Team Performance roster cards and the Batting/Pitching tables. */
export function simVsReal(line: SimStatLine, card: CardDatabaseRecord | null | undefined): SimVsReal {
    const key = line.player_type === 'Pitcher' ? 'era' : 'ops';
    const label = key.toUpperCase();
    const simValue = toNumber(line.stats[key]);
    // THE ARCHIVE'S NUMERIC COLUMNS CAN ARRIVE AS STRINGS (POSTGRES NUMERIC -> JSON), SO COERCE.
    const realValue = toNumber(key === 'era' ? card?.real_earned_run_avg : card?.real_onbase_plus_slugging);
    if (simValue === undefined || realValue === undefined) {
        return { key, simValue, diff: undefined, title: `Sim ${label}` };
    }
    return {
        key, simValue,
        diff: computeDiff(simValue - realValue, { lowerIsBetter: key === 'era', flatThreshold: SIM_VS_REAL_FLAT_THRESHOLD[key] }),
        title: `Sim ${label} ${formatStat(key, simValue)} vs. real ${formatStat(key, realValue)}`,
    };
}

/** The headline stat for a player's season, in the card's bottom-left corner: OPS for a hitter,
 *  ERA for a pitcher, with a green/red caret against the card's real-life season when it's known. */
export function seasonBadge(line: SimStatLine, card: CardDatabaseRecord | null | undefined): CardItemStatBadge {
    const { key, simValue, diff, title } = simVsReal(line, card);
    return { label: key.toUpperCase(), value: formatStat(key, simValue), placement: 'corner', trend: diff, title };
}
