import { useState } from 'react';
import { FaSpinner } from 'react-icons/fa6';
import { setSlotManagerPreference, type LeagueSlot } from '../../api/leagues';
import { isNeutralManager, NEUTRAL_MANAGER } from '../../api/manager';
import ManagerStyleFields from '../simulate/ManagerStyleFields';
import { InlineError } from '../shared/InlineError';
import { Modal } from '../shared/Modal';
import { buttonClass } from '../shared/buttonStyles';
import { errorMessage } from './leagueUi';

type Props = {
    /** One of the viewer's own. */
    slot: LeagueSlot;
    teamName: string;
    /** Games are being simmed, which a change is too late for. */
    isSimming: boolean;
    token: string;
    /** Refetches the league. */
    onChange: () => Promise<void>;
    onClose: () => void;
};

/** A manager sets how the sim runs their team: stealing, baserunning, the starter, the bullpen and the closer. Open to them at any
 *  point in a league, and kept from season to season. */
export function ManagerStyleModal({ slot, teamName, isSimming, token, onChange, onClose }: Props) {
    const [manager, setManager] = useState({ ...NEUTRAL_MANAGER, ...slot.manager_preference });
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState<string | null>(null);

    async function save() {
        setSaving(true);
        setError(null);
        try {
            await setSlotManagerPreference(token, slot.league_id, slot.slot_id, manager);
            await onChange();
            onClose();
        } catch (err) {
            setError(errorMessage(err));
            setSaving(false);
        }
    }

    const footer = (
        <div className="flex w-full items-center justify-end gap-2">
            {!isNeutralManager(manager) && (
                <button type="button" onClick={() => setManager(NEUTRAL_MANAGER)} disabled={saving} className={buttonClass('ghost', 'sm', 'mr-auto')}>Reset</button>
            )}
            <button type="button" onClick={onClose} className={buttonClass('secondary', 'sm')}>Cancel</button>
            <button type="button" onClick={save} disabled={saving} className={buttonClass('primary', 'sm')}>
                {saving && <FaSpinner className="animate-spin" />} Save
            </button>
        </div>
    );

    return (
        <Modal title="Manager style" onClose={onClose} footer={footer} size="md">
            <div className="flex flex-col gap-3 p-4">
                <ManagerStyleFields
                    title={teamName}
                    description="How your team plays its games. You can change this at any time, and only you can see it."
                    value={manager}
                    onChange={setManager}
                    disabled={saving}
                />
                <p className="text-[12px] text-(--text-secondary)">
                    {isSimming ? 'Games are being simmed right now, so changes start with the next sim.' : 'Changes start with the next sim run.'}
                </p>
                {error && <InlineError size="md">{error}</InlineError>}
            </div>
        </Modal>
    );
}
