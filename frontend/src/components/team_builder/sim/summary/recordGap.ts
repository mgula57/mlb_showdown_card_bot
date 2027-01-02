import { formatSlashlineValue } from '../../../../functions/formatters';

type WinLoss = { wins: number; losses: number };

/** Seasons within this many games of each other compare by wins. Otherwise (a shortened sim, or a real season
 *  still going) it's by win %. */
const SAME_LENGTH_GAMES = 3;

const winPct = ({ wins, losses }: WinLoss) => wins / Math.max(wins + losses, 1);

/** How far ahead of one record another is, in wins when they're about as long. Null if either has no games. */
export function compareRecords(record: WinLoss, other: WinLoss): { diff: number; isWins: boolean; isEven: boolean } | null {
    const games = record.wins + record.losses;
    const otherGames = other.wins + other.losses;
    if (games === 0 || otherGames === 0) return null;
    const isWins = Math.abs(games - otherGames) <= SAME_LENGTH_GAMES;
    const diff = isWins ? record.wins - other.wins : winPct(record) - winPct(other);
    return { diff, isWins, isEven: Math.abs(diff) < 0.0005 };
}

/** "+6 wins", "-.045 win %". */
export function gapLabel({ diff, isWins, isEven }: { diff: number; isWins: boolean; isEven: boolean }): string {
    if (isEven) return 'Even';
    const sign = diff > 0 ? '+' : '-';
    const size = Math.abs(diff);
    return isWins ? `${sign}${size} ${size === 1 ? 'win' : 'wins'}` : `${sign}${formatSlashlineValue(size)} win %`;
}

/** "+12", "-3" */
export const signed = (value: number): string => `${value > 0 ? '+' : ''}${value}`;

export const signedColor = (value: number): string => (value > 0 ? 'text-(--success)' : value < 0 ? 'text-(--error)' : 'text-(--text-tertiary)');

/** Games one team is ahead of another in the standings. */
export const gamesAhead = (team: WinLoss, other: WinLoss) => ((team.wins - other.wins) + (other.losses - team.losses)) / 2;
