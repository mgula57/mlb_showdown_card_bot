import { useState } from 'react';
import { FaSpinner } from 'react-icons/fa6';
import { updateSeason, type LeagueSeason } from '../../../api/leagues';
import FormEnabler from '../../customs/FormEnabler';
import { InlineError } from '../../shared/InlineError';
import { Modal } from '../../shared/Modal';
import { SoftNotice } from '../../shared/SoftNotice';
import { buttonClass } from '../../shared/buttonStyles';
import { FIELD_LABEL_CLASS, fieldClass } from '../../shared/fieldStyles';
import { errorMessage } from '../leagueUi';

/** As the API allows. */
const NAME_MAX = 40;

type Props = {
    leagueId: string;
    season: Pick<LeagueSeason, 'season_number' | 'name' | 'is_test' | 'status'>;
    token: string;
    /** Refetches whatever shows the season. */
    onChange: () => Promise<void> | void;
    onClose: () => void;
};

/** The commissioner names a season, or marks it as a test. Works on any season, at any time. */
export function EditSeasonModal({ leagueId, season, token, onChange, onClose }: Props) {
    const [name, setName] = useState(season.name ?? '');
    const [isTest, setIsTest] = useState(season.is_test);
    const [isSaving, setIsSaving] = useState(false);
    const [error, setError] = useState<string | null>(null);

    async function save() {
        setIsSaving(true);
        setError(null);
        try {
            await updateSeason(token, leagueId, season.season_number, { name: name.trim() || null, is_test: isTest });
            await onChange();
            onClose();
        } catch (err) {
            setError(errorMessage(err));
            setIsSaving(false);
        }
    }

    const footer = (
        <div className="flex w-full items-center justify-end gap-2">
            <button type="button" onClick={onClose} className={buttonClass('secondary', 'sm')}>Cancel</button>
            <button type="button" onClick={save} disabled={isSaving} className={buttonClass('primary', 'sm')}>
                {isSaving && <FaSpinner className="animate-spin" />} Save
            </button>
        </div>
    );

    return (
        <Modal title={`Edit season ${season.season_number}`} onClose={onClose} footer={footer} size="sm">
            <div className="flex flex-col gap-3 p-4">
                <label className="flex flex-col gap-1">
                    <span className={FIELD_LABEL_CLASS}>Name</span>
                    <input
                        type="text" value={name} maxLength={NAME_MAX} placeholder={`Season ${season.season_number}`}
                        onChange={event => setName(event.target.value)} className={fieldClass('md', 'w-full')}
                    />
                </label>
                <FormEnabler
                    label="Test season"
                    description="Plays like any other, but doesn't count toward all-time standings, titles, leaders or records."
                    isEnabled={isTest}
                    onChange={wasTest => setIsTest(!wasTest)}
                />
                {isTest && !season.is_test && season.status === 'complete' && (
                    <SoftNotice>This season is over, so its title, awards and records come out of the league's history. Turn this off to put them back.</SoftNotice>
                )}
                {error && <InlineError size="md">{error}</InlineError>}
            </div>
        </Modal>
    );
}
