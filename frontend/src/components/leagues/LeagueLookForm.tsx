import { useState } from 'react';
import { FaCheck, FaSpinner } from 'react-icons/fa6';
import type { League, LeagueState } from '../../api/leagues';
import { useLeagueLookDraft } from '../../hooks/useLeagueLookDraft';
import { InlineError } from '../shared/InlineError';
import { buttonClass } from '../shared/buttonStyles';
import { LeagueLookFields } from './LeagueLookFields';
import { errorMessage } from './leagueUi';

type LeagueLookFormProps = {
    league: League;
    token: string;
    onSaved: (state: LeagueState) => void;
};

/** The commissioner changes the league's logo and colors, at any point in a season. Mount with a `key` of the saved
 *  look, so it starts over from what was saved. */
export function LeagueLookForm({ league, token, onSaved }: LeagueLookFormProps) {
    const look = useLeagueLookDraft(league);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState<string | null>(null);

    async function save() {
        setSaving(true);
        setError(null);
        try {
            const next = await look.save(token, league.league_id);
            if (next) onSaved(next);
        } catch (err) {
            setError(errorMessage(err));
        } finally {
            setSaving(false);
        }
    }

    return (
        <div className="flex flex-col items-start gap-3">
            <LeagueLookFields draft={look} name={league.name} disabled={saving} />
            {error && <InlineError size="md">{error}</InlineError>}
            <button type="button" onClick={save} disabled={!look.hasChanges || saving} className={buttonClass('primary', 'sm')}>
                {saving ? <FaSpinner className="animate-spin" /> : <FaCheck className="text-[10px]" />}
                Save look
            </button>
        </div>
    );
}
