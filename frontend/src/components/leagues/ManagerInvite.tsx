import { useState } from 'react';
import { FaSpinner } from 'react-icons/fa6';
import { cancelSlotInvite, createSlotInvite } from '../../api/leagues';
import { usePolling } from '../../hooks/usePolling';
import { InlineError } from '../shared/InlineError';
import { RetryableError } from '../shared/RetryableError';
import { FIELD_LABEL_CLASS } from '../shared/fieldStyles';
import { buttonClass } from '../shared/buttonStyles';
import { InviteByUsername } from './InviteByUsername';
import { LeagueInvite } from './LeagueInvite';
import { errorMessage } from './leagueUi';

type Props = {
    leagueId: string;
    slotId: string;
    token: string;
    /** What happens when someone uses it. */
    note: string;
    /** The link no longer works. */
    onCancelled: () => void;
};

/** One team's invite, sent to a username or shared as a link. It lets whoever opens it, in the league or not, take
 *  the team over. The same one comes back each time until it's used or cancelled. */
export function ManagerInvite({ leagueId, slotId, token, note, onCancelled }: Props) {
    const { data: invite, error, refresh } = usePolling(() => createSlotInvite(token, leagueId, slotId), null, [leagueId, slotId]);
    const [isCancelling, setIsCancelling] = useState(false);
    const [cancelError, setCancelError] = useState<string | null>(null);

    async function cancel() {
        setIsCancelling(true);
        setCancelError(null);
        try {
            await cancelSlotInvite(token, leagueId, slotId);
            onCancelled();
        } catch (err) {
            setCancelError(errorMessage(err));
            setIsCancelling(false);
        }
    }

    if (error) return <RetryableError onRetry={refresh}>{error}</RetryableError>;
    return (
        <div className="flex flex-col items-start gap-3">
            <InviteByUsername leagueId={leagueId} slotId={slotId} token={token} />
            <div className="w-full flex flex-col gap-1.5">
                <span className={FIELD_LABEL_CLASS}>Or share a link</span>
                {invite ? <LeagueInvite joinCode={invite.code} /> : <div aria-hidden className="h-10 w-72 max-w-full rounded-card bg-(--background-tertiary) animate-pulse" />}
            </div>
            <p className="text-[12px] text-(--text-secondary)">{note}</p>
            <button type="button" onClick={cancel} disabled={!invite || isCancelling} className={buttonClass('secondary', 'sm')}>
                {isCancelling && <FaSpinner className="animate-spin" />} Cancel invite
            </button>
            {cancelError && <InlineError size="md">{cancelError}</InlineError>}
        </div>
    );
}
