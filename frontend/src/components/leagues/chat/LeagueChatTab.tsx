import { useState, type ComponentProps } from 'react';
import { buttonClass } from '../../shared/buttonStyles';
import { EmptyState } from '../../shared/EmptyState';
import { LeagueChat } from './LeagueChat';

type Props = Omit<ComponentProps<typeof LeagueChat>, 'isActive'> & {
    /** There are results the viewer hasn't watched yet, which a message could give away. */
    hidesResults: boolean;
};

/** The league page's Chat tab. */
export function LeagueChatTab({ hidesResults, ...chat }: Props) {
    const [isShownAnyway, setIsShownAnyway] = useState(false);

    const isHeldBack = hidesResults && !isShownAnyway;

    return (
        <>
            {isHeldBack && (
                <EmptyState
                    title="Results ahead."
                    action={<button type="button" onClick={() => setIsShownAnyway(true)} className={buttonClass('secondary', 'md')}>Show chat anyway</button>}
                >
                    There are games you haven't watched yet, and the chat could give them away.
                </EmptyState>
            )}
            {/* Kept while it's held back, so games simmed mid-message don't lose what was being typed */}
            <div className={`w-full max-w-3xl mx-auto h-[70dvh] min-h-80 rounded-card border border-(--divider) bg-(--background-primary) overflow-hidden ${isHeldBack ? 'hidden' : ''}`}>
                <LeagueChat {...chat} isActive={!isHeldBack} />
            </div>
        </>
    );
}
