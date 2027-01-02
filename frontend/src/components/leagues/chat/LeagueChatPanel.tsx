import { useState, type ComponentProps } from 'react';
import { buttonClass } from '../../shared/buttonStyles';
import { EmptyState } from '../../shared/EmptyState';
import { RightPanel } from '../../shared/RightPanel';
import { LeagueChat } from './LeagueChat';

type Props = Omit<ComponentProps<typeof LeagueChat>, 'isActive'> & {
    isOpen: boolean;
    onClose: () => void;
    /** There are results the viewer hasn't watched yet, which a message could give away. */
    hidesResults?: boolean;
    /** See `RightPanel`. */
    topClass?: string;
};

/** A league's chat beside whatever's open: the league page, or the draft room. */
export function LeagueChatPanel({ isOpen, onClose, hidesResults = false, topClass, ...chat }: Props) {
    const [isShownAnyway, setIsShownAnyway] = useState(false);
    // Asks again for the next games
    if (isShownAnyway && !hidesResults) setIsShownAnyway(false);
    const isHeldBack = hidesResults && !isShownAnyway;

    return (
        <RightPanel isOpen={isOpen} onClose={onClose} title="League Chat" topClass={topClass} fillsHeight>
            {isHeldBack && (
                <EmptyState
                    size="panel"
                    title="Results ahead."
                    className="py-14"
                    action={<button type="button" onClick={() => setIsShownAnyway(true)} className={buttonClass('secondary', 'md')}>Show chat anyway</button>}
                >
                    There are games you haven't watched yet, and the chat could give them away.
                </EmptyState>
            )}
            {/* Kept while it's held back, so games simmed mid-message don't lose what was being typed */}
            <div className={`h-full ${isHeldBack ? 'hidden' : ''}`}>
                <LeagueChat {...chat} isActive={isOpen && !isHeldBack} />
            </div>
        </RightPanel>
    );
}
