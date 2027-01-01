import type { SimGameLine } from '../../../api/sim';

export type MonthGroup = { key: string; label: string; games: SimGameLine[]; wins: number; losses: number; winPct: number; temp: 'hot' | 'cold' | null };

// Fold a short leading/trailing month (spring-training tail in March, Game 163 / early
// October) into its neighbor so the schedule isn't broken up by a two-game "month".
const MIN_MONTH_GAMES = 15;

function merge(into: MonthGroup, other: MonthGroup, prepend: boolean) {
    into.games = prepend ? [...other.games, ...into.games] : [...into.games, ...other.games];
    into.wins += other.wins;
    into.losses += other.losses;
    into.label = prepend ? `${other.label} / ${into.label}` : `${into.label} / ${other.label}`;
}

/** A team's games by month, in order, with its record in each. */
export function groupGamesByMonth(games: SimGameLine[]): MonthGroup[] {
    const groups: MonthGroup[] = [];
    for (const game of games) {
        const d = new Date(`${game.date}T00:00:00`);
        const key = `${d.getFullYear()}-${d.getMonth()}`;
        let group = groups.at(-1);
        if (group?.key !== key) {
            group = { key, label: d.toLocaleDateString(undefined, { month: 'long' }), games: [], wins: 0, losses: 0, winPct: 0.5, temp: null };
            groups.push(group);
        }
        group.games.push(game);
        if (game.is_win) group.wins += 1;
        else group.losses += 1;
    }

    if (groups.length > 1 && groups[0].games.length < MIN_MONTH_GAMES) {
        merge(groups[1], groups[0], true);
        groups.shift();
    }
    if (groups.length > 1 && groups[groups.length - 1].games.length < MIN_MONTH_GAMES) {
        merge(groups[groups.length - 2], groups[groups.length - 1], false);
        groups.pop();
    }

    // Flag a month hot/cold once its win% clears ~.575 / .425 — near-.500 months stay unmarked.
    for (const group of groups) {
        group.winPct = group.wins / (group.wins + group.losses);
        group.temp = group.winPct >= 0.575 ? 'hot' : group.winPct <= 0.425 ? 'cold' : null;
    }
    return groups;
}
