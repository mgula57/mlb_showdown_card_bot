import { FaComments } from 'react-icons/fa6';
import { buttonClass } from '../../shared/buttonStyles';
import { CornerCount } from '../../shared/CornerCount';
import { FullScreenPage } from '../../shared/FullScreenPage';
import { Heading } from '../../shared/Heading';
import { SetBadgeRow } from '../../shared/SetBadge';
import type { LeagueState } from '../../../api/leagues';
import { SEASON_STATUS_LABEL, seasonName } from '../leagueUi';
import { leagueSets } from '../ruleHelpers';
import { LeagueChatPanel } from '../chat/LeagueChatPanel';
import { DraftTopBar } from './DraftHeader';
import { LeagueDraftRoom } from './LeagueDraftRoom';

type Props = {
    state: LeagueState;
    token: string;
    userId?: string;
    onChatRead: () => void;
    isChatOpen: boolean;
    onChatOpenChange: (isOpen: boolean) => void;
    onClose: () => void;
    onOpenBigBoard: () => void;
    /** The draft just finished. */
    onComplete: () => void;
};

/**
 * The draft room as its own full-screen page (`/leagues/:id/draft`), so the board gets the whole window.
 */
export function LeagueDraftScreen({ state, token, userId, onChatRead, isChatOpen, onChatOpenChange, onClose, onOpenBigBoard, onComplete }: Props) {
    const { league, season, is_commissioner: isCommissioner, my_slot_ids: mySlotIds } = state;

    const topBarLeading = (
        <>
            <Heading level="panel" as="h1" fit>{`${league.name} Draft`}</Heading>
            <div className="flex items-center gap-2 text-[11px] text-(--text-secondary)">
                <SetBadgeRow sets={leagueSets(league)} className="flex shrink-0" />
                {season && <span className="truncate">{seasonName(season)} · {SEASON_STATUS_LABEL[season.status]}</span>}
            </div>
        </>
    );

    // For the league's members
    const chatButton = mySlotIds.length > 0 && (
        <button
            type="button"
            onClick={() => onChatOpenChange(!isChatOpen)}
            aria-label="Chat"
            aria-expanded={isChatOpen}
            className={buttonClass('secondary', 'sm', 'relative')}
        >
            <FaComments /> <span className="hidden lg:inline">Chat</span>
            {!isChatOpen && <CornerCount count={state.chat_unread_count} />}
        </button>
    );

    return (
        <FullScreenPage>
            {season ? (
                <LeagueDraftRoom
                    key={season.season_number}
                    league={league}
                    seasonNumber={season.season_number}
                    token={token}
                    mySlotIds={mySlotIds}
                    isCommissioner={isCommissioner}
                    topBarLeading={topBarLeading}
                    topBarActions={chatButton}
                    onClose={onClose}
                    onOpenBigBoard={onOpenBigBoard}
                    onComplete={onComplete}
                />
            ) : <DraftTopBar leading={topBarLeading} onClose={onClose} />}
            {mySlotIds.length > 0 && (
                <LeagueChatPanel isOpen={isChatOpen} onClose={() => onChatOpenChange(false)} topClass="top-14" state={state} token={token} userId={userId} onRead={onChatRead} />
            )}
        </FullScreenPage>
    );
}
