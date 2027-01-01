import { useState } from 'react';
import { FaSpinner } from 'react-icons/fa6';
import CustomSelect from '../shared/CustomSelect';
import { buttonClass } from '../shared/buttonStyles';

type ManagerPickerProps = {
    /** User id -> name, for everyone who can be picked. */
    people: Map<string, string>;
    confirmLabel: string;
    /** What picking someone does, under the field. */
    note: string;
    isBusy: boolean;
    onConfirm: (userId: string) => void;
    onCancel: () => void;
};

/** Picks someone already in the league to run a team. */
export function ManagerPicker({ people, confirmLabel, note, isBusy, onConfirm, onCancel }: ManagerPickerProps) {
    const [userId, setUserId] = useState('');
    return (
        <div className="flex flex-col gap-1">
            <div className="flex flex-wrap items-center gap-2">
                <CustomSelect
                    value={userId}
                    onChange={setUserId}
                    options={[...people].map(([value, label]) => ({ value, label }))}
                    placeholder="Pick a manager"
                    size="sm"
                    className="w-52"
                />
                <button type="button" onClick={() => onConfirm(userId)} disabled={!userId || isBusy} className={buttonClass('primary', 'sm')}>
                    {isBusy && <FaSpinner className="animate-spin" />} {confirmLabel}
                </button>
                <button type="button" onClick={onCancel} disabled={isBusy} className={buttonClass('secondary', 'sm')}>Cancel</button>
            </div>
            <span className="text-[11px] text-(--text-tertiary)">{note}</span>
        </div>
    );
}
