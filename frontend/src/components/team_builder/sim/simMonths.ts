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

/** A game's date at local midnight, so it never slips a day. */
export const parseGameDate = (iso: string): Date => new Date(`${iso}T00:00:00`);

/** "Fri, Oct 3" */
export const formatGameDate = (iso: string) => parseGameDate(iso).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });

/** A team's games by month, in order, with its record in each. */
export function groupGamesByMonth(games: SimGameLine[]): MonthGroup[] {
    const groups: MonthGroup[] = [];
    for (const game of games) {
        const d = parseGameDate(game.date);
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

export type CalendarDay = { key: string; date: Date; games: SimGameLine[]; isInRange: boolean };

/** The Sunday-to-Saturday weeks a month's games cover. Days of the months next to it are out of range, since their
 *  games are on another page and they'd read as days off. */
export function calendarWeeks(games: SimGameLine[]): CalendarDay[][] {
    if (games.length === 0) return [];
    const byDay = new Map<string, SimGameLine[]>();
    for (const game of games) {
        const key = parseGameDate(game.date).toDateString();
        byDay.set(key, [...(byDay.get(key) ?? []), game]);
    }
    const first = parseGameDate(games[0].date);
    const last = parseGameDate(games[games.length - 1].date);
    const from = new Date(first.getFullYear(), first.getMonth(), 1);
    const until = new Date(last.getFullYear(), last.getMonth() + 1, 0);

    const weeks: CalendarDay[][] = [];
    const day = new Date(first);
    day.setDate(day.getDate() - day.getDay());
    while (day <= last) {
        const week: CalendarDay[] = [];
        for (let i = 0; i < 7; i++) {
            const key = day.toDateString();
            week.push({ key, date: new Date(day), games: byDay.get(key) ?? [], isInRange: day >= from && day <= until });
            day.setDate(day.getDate() + 1);
        }
        weeks.push(week);
    }
    return weeks;
}
