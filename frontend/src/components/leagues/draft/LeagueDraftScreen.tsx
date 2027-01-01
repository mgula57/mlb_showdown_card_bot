import BackButton from '../../shared/BackButton';
import { FullScreenPage } from '../../shared/FullScreenPage';
import { Heading } from '../../shared/Heading';
import { SetBadge } from '../../shared/SetBadge';
import type { LeagueState } from '../../../api/leagues';
import { SEASON_STATUS_LABEL } from '../leagueUi';
import { DraftTopBar } from './DraftHeader';
import { LeagueDraftRoom } from './LeagueDraftRoom';

type Props = {
    state: LeagueState;
    token: string;
    onBack: () => void;
    onOpenBigBoard: () => void;
    /** The draft just finished. */
    onComplete: () => void;
};

/**
 * The draft room as its own full-screen page (`/leagues/:id/draft`), so the board gets the whole window.
 */
export function LeagueDraftScreen({ state, token, onBack, onOpenBigBoard, onComplete }: Props) {
    const { league, season, is_commissioner: isCommissioner, my_slot_ids: mySlotIds } = state;

    // The live draft status shares this bar - on phones it gets the room the title would take
    const topBarLeading = (
        <>
            <BackButton onBack={onBack} label="" />
            <div className="hidden sm:block min-w-0">
                <Heading level="panel" as="h1" fit>{`${league.name} Draft`}</Heading>
                <p className="flex items-center gap-2 text-[11px] text-(--text-secondary)">
                    <SetBadge set={league.showdown_set} size="sm" />
                    {season && <span className="truncate">Season {season.season_number} · {SEASON_STATUS_LABEL[season.status]}</span>}
                </p>
            </div>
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
                    onOpenBigBoard={onOpenBigBoard}
                    onComplete={onComplete}
                />
            ) : <DraftTopBar leading={topBarLeading} />}
        </FullScreenPage>
    );
}
