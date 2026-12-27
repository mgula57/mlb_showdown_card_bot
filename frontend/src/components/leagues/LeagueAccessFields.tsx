import type { LeagueAccess } from '../../api/leagues';
import FormEnabler from '../customs/FormEnabler';
import { ChoiceCards, type ChoiceCardOption } from '../shared/ChoiceCards';

const VISIBILITY_OPTIONS: ChoiceCardOption<LeagueAccess['visibility']>[] = [
    { value: 'invite', label: 'Invite only', detail: 'Needs your code or link' },
    { value: 'public', label: 'Public', detail: 'Listed in Open Leagues, and anyone can view results' },
];

type LeagueAccessFieldsProps = {
    access: LeagueAccess;
    onChange: (patch: Partial<LeagueAccess>) => void;
    /** The value being saved, where changes save right away. */
    saving?: Partial<LeagueAccess> | null;
    /** Off once the league has drafted: nobody can join by then. */
    showApproval?: boolean;
};

/** Who can find and join a league, for the New league form and the commissioner's Members tab. */
export function LeagueAccessFields({ access, onChange, saving = null, showApproval = true }: LeagueAccessFieldsProps) {
    return (
        <div className="flex flex-col gap-2">
            <ChoiceCards
                label={showApproval ? 'Who can join' : 'Who can view it'}
                options={VISIBILITY_OPTIONS}
                value={access.visibility}
                onChange={visibility => onChange({ visibility })}
                savingValue={saving?.visibility}
                disabled={saving !== null}
            />
            {showApproval && (
                <FormEnabler
                    label="Approve managers first"
                    description="You say yes to each person before they get a seat, even with the code."
                    isEnabled={access.requires_approval}
                    onChange={enabled => onChange({ requires_approval: !enabled })}
                    isDisabled={saving !== null}
                />
            )}
        </div>
    );
}
