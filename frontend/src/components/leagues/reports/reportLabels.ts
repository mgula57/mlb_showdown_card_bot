import type { LeagueFinish, ReportVerdict } from '../../../api/leagues';
import type { PlateVariant } from '../../shared/Plate';

export const SPOT_LABEL: Record<string, string> = {
    CA: 'Catcher', '1B': 'First base', '2B': 'Second base', '3B': 'Third base', SS: 'Shortstop',
    LF: 'Left field', CF: 'Center field', RF: 'Right field', DH: 'DH', SP: 'Rotation', RP: 'Bullpen',
};

export const FINISH_LABEL: Record<NonNullable<LeagueFinish>, string> = {
    WC: 'Wild Card', DIV: 'Division Series', CS: 'Championship Series', WS: 'Lost final', CHAMPION: 'Champion',
};

export const VERDICT: Record<ReportVerdict, { label: string; variant: PlateVariant }> = {
    good_card: { label: 'Strong card', variant: 'success' },
    good_luck: { label: 'Good luck', variant: 'outline' },
    even: { label: 'Average', variant: 'ink' },
    bad_luck: { label: 'Bad luck', variant: 'outline' },
    bad_card: { label: 'Weak card', variant: 'red' },
};

/** "+12.4", "-3.0" */
export const signedRuns = (runs: number): string => `${runs > 0 ? '+' : ''}${runs.toFixed(1)}`;

/** "+150", "-30" */
export const signedPoints = (points: number): string => `${points > 0 ? '+' : ''}${points}`;

export const runsColor = (runs: number): string => (runs > 0 ? 'text-(--success)' : runs < 0 ? 'text-(--error)' : 'text-(--text-tertiary)');

export const winLoss = ({ wins, losses }: { wins: number; losses: number }): string => `${wins}-${losses}`;

/** A player with the card's year, since they can have more than one card in a league: "Juan Soto '18". */
export function playerCardName({ name, card_year: year }: { name: string; card_year: string | null }): string {
    if (!year) return name;
    return /^\d{4}$/.test(year) ? `${name} '${year.slice(-2)}` : `${name} (${year})`;
}
