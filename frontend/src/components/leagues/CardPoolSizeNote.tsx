import type { CardPoolSize } from '../../api/leagues';
import type { useCardPoolSize } from '../../hooks/useCardPoolSize';
import { InlineError } from '../shared/InlineError';
import { SoftNotice } from '../shared/SoftNotice';

const count = (n: number) => n.toLocaleString();

function sizeLabel({ available, needed, team_count: teamCount, counts_players: countsPlayers, thinnest }: CardPoolSize): string {
    const total = `${count(available)} ${countsPlayers ? 'players' : 'cards'} in the pool, ${count(needed)} needed for ${teamCount === 1 ? 'a team' : `${teamCount} teams`}.`;
    return thinnest ? `${total} Thinnest: ${count(thinnest.available)} ${thinnest.spots}, ${count(thinnest.needed)} needed.` : total;
}

/** How a league's card pool measures up to its rosters, as its rules are set. Says so louder as it gets tight. */
export function CardPoolSizeNote({ size, isCounting, hasFailed, problem }: ReturnType<typeof useCardPoolSize>) {
    if (problem) return <InlineError icon>{problem}</InlineError>;
    if (hasFailed) return <p className="text-[11px] text-(--text-tertiary)">Couldn't count the card pool. It's checked again when you save.</p>;
    if (!size) return isCounting ? <div aria-hidden className="h-4 w-2/3 rounded-plate bg-(--background-tertiary) animate-pulse" /> : null;
    const fade = isCounting ? 'opacity-50' : '';
    // A problem the rules may have just fixed isn't repeated while they're counted again
    return size.thinnest?.is_thin && !size.problem
        ? <SoftNotice className={fade}>{sizeLabel(size)}</SoftNotice>
        : <p aria-live="polite" className={`text-[11px] text-(--text-secondary) ${fade}`}>{sizeLabel(size)}</p>;
}
