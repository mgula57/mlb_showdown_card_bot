/** Mirrors PostseasonRound in models.py, oldest to newest. */
export const ROUND_ORDER = ['WC', 'DIV', 'CS', 'WS'];

/** A round's name, or one league's half of it ("NLCS"). The World Series is the one round with no league. */
export function roundLabel(round: string, league: string | null): string {
    switch (round) {
        case 'WC': return league ? `${league} Wild Card` : 'Wild Card';
        case 'DIV': return league ? `${league}DS` : 'Division Series';
        case 'CS': return league ? `${league}CS` : 'Championship Series';
        case 'WS': return 'World Series';
        default: return round;
    }
}
