import { useState } from 'react';
import { FaSpinner } from 'react-icons/fa6';
import { cancelDraft, type LeagueSeason } from '../../../api/leagues';
import { InlineError } from '../../shared/InlineError';
import { Modal } from '../../shared/Modal';
import { buttonClass } from '../../shared/buttonStyles';
import { errorMessage } from '../leagueUi';

type Props = {
    season: LeagueSeason;
    token: string;
    /** Refetches the league. */
    onChange: () => Promise<void>;
    onClose: () => void;
};

/** Confirms calling off a draft, which can't be undone. */
export function CancelDraftModal({ season, token, onChange, onClose }: Props) {
    const [isCancelling, setIsCancelling] = useState(false);
    const [error, setError] = useState<string | null>(null);

    async function cancel() {
        setIsCancelling(true);
        setError(null);
        try {
            await cancelDraft(token, season.league_id, season.season_number);
            await onChange();
            onClose();
        } catch (err) {
            setError(errorMessage(err));
            setIsCancelling(false);
        }
    }

    const footer = (
        <div className="flex w-full items-center justify-end gap-2">
            <button type="button" onClick={onClose} disabled={isCancelling} className={buttonClass('secondary', 'sm')}>Keep drafting</button>
            <button type="button" onClick={cancel} disabled={isCancelling} className={buttonClass('danger', 'sm')}>
                {isCancelling && <FaSpinner className="animate-spin" />} Cancel draft
            </button>
        </div>
    );

    return (
        <Modal title="Cancel this draft?" size="sm" onClose={onClose} footer={footer}>
            <div className="px-4 py-4 flex flex-col gap-2 text-[13px] text-(--text-secondary)">
                <p>Every pick so far is thrown away, for every team. This can't be undone.</p>
                <p>
                    {season.season_number === 1
                        ? 'Managers keep their seats, and the league opens again so you can change the rules or let more people join before starting over.'
                        : 'Managers keep their teams in the league, and you can change the rules before starting over.'}
                </p>
                {error && <InlineError size="md">{error}</InlineError>}
            </div>
        </Modal>
    );
}
