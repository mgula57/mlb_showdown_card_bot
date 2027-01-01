import { useState } from 'react';
import { FaSpinner } from 'react-icons/fa6';
import { setReadyBy, type LeagueSeason } from '../../api/leagues';
import { InlineError } from '../shared/InlineError';
import { Modal } from '../shared/Modal';
import { buttonClass } from '../shared/buttonStyles';
import { FIELD_LABEL_CLASS, fieldClass } from '../shared/fieldStyles';
import { errorMessage } from './leagueUi';

/** A time as a `datetime-local` field holds it: the viewer's own clock, to the minute. */
function toFieldValue(date: Date): string {
    const pad = (n: number) => String(n).padStart(2, '0');
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/** The same time tomorrow, on the hour. */
function suggestedDeadline(): Date {
    const date = new Date();
    date.setDate(date.getDate() + 1);
    date.setMinutes(0, 0, 0);
    return date;
}

type Props = {
    season: LeagueSeason;
    token: string;
    /** Refetches the league. */
    onChange: () => Promise<void>;
    onClose: () => void;
};

/** The commissioner sets when every team counts as ready, or takes the deadline off. */
export function RosterDeadlineModal({ season, token, onChange, onClose }: Props) {
    const [value, setValue] = useState(() => toFieldValue(season.ready_by ? new Date(season.ready_by) : suggestedDeadline()));
    const [busy, setBusy] = useState<'save' | 'clear' | null>(null);
    const [error, setError] = useState<string | null>(null);

    async function save(key: 'save' | 'clear', readyBy: string | null) {
        setBusy(key);
        setError(null);
        try {
            await setReadyBy(token, season.league_id, season.season_number, readyBy);
            await onChange();
            onClose();
        } catch (err) {
            setError(errorMessage(err));
            setBusy(null);
        }
    }

    const footer = (
        <div className="flex w-full items-center justify-end gap-2">
            {season.ready_by && (
                <button type="button" onClick={() => save('clear', null)} disabled={busy !== null} className={buttonClass('ghost', 'sm', 'mr-auto')}>
                    {busy === 'clear' && <FaSpinner className="animate-spin" />} Remove deadline
                </button>
            )}
            <button type="button" onClick={onClose} className={buttonClass('secondary', 'sm')}>Cancel</button>
            <button type="button" onClick={() => save('save', new Date(value).toISOString())} disabled={busy !== null || !value} className={buttonClass('primary', 'sm')}>
                {busy === 'save' && <FaSpinner className="animate-spin" />} Save
            </button>
        </div>
    );

    return (
        <Modal title="Roster deadline" onClose={onClose} footer={footer} size="sm">
            <div className="flex flex-col gap-3 p-4">
                <label className="flex flex-col gap-1">
                    <span className={FIELD_LABEL_CLASS}>Rosters due</span>
                    <input type="datetime-local" value={value} min={toFieldValue(new Date())} onChange={event => setValue(event.target.value)} className={fieldClass('md', 'w-full')} />
                </label>
                <p className="text-[12px] text-(--text-secondary)">
                    Every team counts as ready after this, in your time zone. The season still starts when you start it, and managers can change their lineups until then.
                </p>
                {error && <InlineError size="md">{error}</InlineError>}
            </div>
        </Modal>
    );
}
