import { useState } from 'react';
import { FaCheck, FaSpinner } from 'react-icons/fa6';
import type { League, LeagueState } from '../../api/leagues';
import { useLeagueLookDraft } from '../../hooks/useLeagueLookDraft';
import { InlineError } from '../shared/InlineError';
import { Modal } from '../shared/Modal';
import { buttonClass } from '../shared/buttonStyles';
import { LeagueLookFields } from './LeagueLookFields';
import { errorMessage } from './leagueUi';

type EditLookModalProps = {
    league: League;
    token: string;
    onSaved: (state: LeagueState) => void;
    onClose: () => void;
};

/** The commissioner changes the league's logo and colors, at any point in a season. */
export function EditLookModal({ league, token, onSaved, onClose }: EditLookModalProps) {
    const look = useLeagueLookDraft(league);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState<string | null>(null);

    async function save() {
        setSaving(true);
        setError(null);
        try {
            const next = await look.save(token, league.league_id);
            if (next) onSaved(next);
            onClose();
        } catch (err) {
            setError(errorMessage(err));
            setSaving(false);
        }
    }

    const footer = (
        <div className="flex flex-col gap-2 w-full">
            {error && <InlineError size="md">{error}</InlineError>}
            <div className="flex justify-end gap-2">
                <button type="button" onClick={onClose} className={buttonClass('secondary', 'sm')}>Cancel</button>
                <button type="button" onClick={save} disabled={!look.hasChanges || saving} className={buttonClass('primary', 'sm')}>
                    {saving ? <FaSpinner className="animate-spin" /> : <FaCheck className="text-[10px]" />}
                    Save look
                </button>
            </div>
        </div>
    );

    return (
        <Modal title="Edit look" subtitle="The league's own logo and colors" onClose={onClose} footer={footer} size="sm">
            <div className="p-4">
                <LeagueLookFields draft={look} name={league.name} disabled={saving} />
            </div>
        </Modal>
    );
}
