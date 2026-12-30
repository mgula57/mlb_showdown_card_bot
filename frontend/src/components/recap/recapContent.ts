/** The recap's year, end date and wording. */
import type { BuilderTypeKey, UserRecap } from '../../api/recap';

export const RECAP_YEAR = 2026;
export const RECAP_TITLE = `${RECAP_YEAR} Showdown Recap`;

/** Home links to the recap from this moment. Build the prod recap before then (`build_yearly_recap`). */
const RECAP_PROMO_FROM = new Date('2026-12-29T00:00:00');

/** The page and its Home promo close at this moment, so January 7 is the last full day. After that, delete `components/recap/`, `api/recap.ts`, `public/images/recap/`,
 *  the route in App.tsx and the promo in Home.tsx. */
export const RECAP_UNTIL = new Date('2027-01-08T00:00:00');

/** Whether Home shows the promo. In development it shows ahead of launch too. */
export function isRecapPromoted(): boolean {
    const now = new Date();
    return now < RECAP_UNTIL && (import.meta.env.DEV || now >= RECAP_PROMO_FROM);
}

/** Cards for the community slides, rendered by the site: never users' own images, which can hold their uploads.
 *  A slide only shows one that matches its top player or set. In cover order. */
export const COMMUNITY_CARDS: { player: string; season: string; set: string; src: string }[] = [
    { player: 'Aaron Judge', season: '2025', set: '2005', src: '/images/recap/aaron-judge-2005.jpg' },
    { player: 'Shohei Ohtani', season: '2026', set: 'EXPANDED', src: '/images/recap/shohei-ohtani-expanded.jpg' },
    { player: 'Barry Bonds', season: '2001', set: '2001', src: '/images/recap/barry-bonds-2001.jpg' },
];

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

export const monthName = (month: number) => MONTHS[month - 1];

/** "2026-06-15" → "June 15", read as a plain date so the timezone can't shift it */
export function formatDay(day: string): string {
    const [, month, date] = day.split('-').map(Number);
    return `${monthName(month)} ${date}`;
}

export const formatPeriod = (since: string, through: string) => `${formatDay(since)} to ${formatDay(through)}`;

/** "1 card", "1,204 cards" */
export const count = (value: number, noun: string) => `${value.toLocaleString()} ${noun}${value === 1 ? '' : 's'}`;

export const percent = (part: number, whole: number) => (whole ? Math.round((100 * part) / whole) : 0);

/** A share as text, so a small one reads "<1%" instead of "0%" */
export const percentLabel = (part: number, whole: number) => (part > 0 && percent(part, whole) === 0 ? '<1%' : `${percent(part, whole)}%`);

/** Each builder type's name, what it means (`brief` for the community list) and why the user got it; `value` is the number that earned it (see `BuilderType` on the server). */
export const BUILDER_TYPES: Record<BuilderTypeKey, { name: string; brief: string; meaning: string; reason: (value: number) => string }> = {
    superfan: { name: 'Superfan', brief: "Keeps coming back to one player", meaning: "Superfans have one favorite player and keep coming back to them.", reason: value => `${value}% of your cards were of one player.` },
    homer: { name: 'Homer', brief: "Sticks with one club", meaning: "Homers stick with their club, whoever is on the roster.", reason: value => `${value}% of your cards came from one club.` },
    time_traveler: { name: 'Time Traveler', brief: "Builds from baseball's past", meaning: "Time Travelers skip today's stars and build from baseball's past.", reason: value => `${value}% of your cards came from before 1990.` },
    perfectionist: { name: 'Perfectionist', brief: "Rebuilds a card until it's right", meaning: "Perfectionists rebuild the same card until it looks just right.", reason: value => `You built each card ${value} times on average to get it right.` },
    completionist: { name: 'Completionist', brief: "Tries nearly every set", meaning: "Completionists don't settle on one set. They try nearly all of them.", reason: value => `You built cards in ${value} of the 8 sets.` },
    season_ticket_holder: { name: 'Season Ticket Holder', brief: "Follows the current season", meaning: "Season Ticket Holders follow the current season and build it as it happens.", reason: value => `${value}% of your cards came from the ${RECAP_YEAR} season.` },
    set_purist: { name: 'Set Purist', brief: "Found one set and stays with it", meaning: "Set Purists found the set they love and stay with it.", reason: value => `${value}% of your cards were in one set.` },
    all_rounder: { name: 'All-Rounder', brief: "Mixes players, clubs, seasons and sets", meaning: "All-Rounders mix players, clubs, seasons and sets, with no single habit taking over.", reason: value => `You built a bit of everything, across ${count(value, 'set')}.` },
};

export const builderTypeName = (recap: UserRecap) => recap.builder_type && BUILDER_TYPES[recap.builder_type.key].name;
