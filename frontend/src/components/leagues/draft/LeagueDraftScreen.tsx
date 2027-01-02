import { FullScreenPage } from '../../shared/FullScreenPage';
import { Heading } from '../../shared/Heading';
import { SetBadge } from '../../shared/SetBadge';
import type { LeagueState } from '../../../api/leagues';
import { SEASON_STATUS_LABEL, seasonName } from '../leagueUi';
import { LeagueChat } from '../chat/LeagueChat';
import { DraftTopBar } from './DraftHeader';
import { LeagueDraftRoom } from './LeagueDraftRoom';

type Props = {
    state: LeagueState;
    token: string;
    userId?: string;
    onChatRead: () => void;
    onClose: () => void;
    onOpenBigBoard: () => void;
    /** The draft just finished. */
    onComplete: () => void;
};

/**
 * The draft room as its own full-screen page (`/leagues/:id/draft`), so the board gets the whole window.
 */
export function LeagueDraftScreen({ state, token, userId, onChatRead, onClose, onOpenBigBoard, onComplete }: Props) {
    const { league, season, is_commissioner: isCommissioner, my_slot_ids: mySlotIds } = state;

    const topBarLeading = (
        <>
            <Heading level="panel" as="h1" fit>{`${league.name} Draft`}</Heading>
            <p className="flex items-center gap-2 text-[11px] text-(--text-secondary)">
                <SetBadge set={league.showdown_set} size="sm" />
                {season && <span className="truncate">{seasonName(season)} · {SEASON_STATUS_LABEL[season.status]}</span>}
            </p>
        </>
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
                    chatUnreadCount={state.chat_unread_count}
                    renderChat={isActive => <LeagueChat state={state} token={token} userId={userId} isActive={isActive} onRead={onChatRead} />}
                    onClose={onClose}
                    onOpenBigBoard={onOpenBigBoard}
                    onComplete={onComplete}
                />
            ) : <DraftTopBar leading={topBarLeading} onClose={onClose} />}
        </FullScreenPage>
    );
}
