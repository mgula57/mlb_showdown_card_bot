import type { LeagueAccess, LeagueVisibility } from '../../api/leagues';
import { VISIBILITY_LABEL } from './leagueUi';
import FormEnabler from '../customs/FormEnabler';
import { ChoiceCards, type ChoiceCardOption } from '../shared/ChoiceCards';

const JOIN_OPTIONS: ChoiceCardOption<LeagueVisibility>[] = [
    { value: 'invite', label: VISIBILITY_LABEL.invite, detail: 'Your code or link to join, and only members can view it' },
    { value: 'viewable', label: VISIBILITY_LABEL.viewable, detail: 'Your code or link to join, but anyone with the link can view it' },
    { value: 'public', label: VISIBILITY_LABEL.public, detail: 'Listed in Open Leagues for anyone to join or view' },
];
/** Once the seats are set, the two anyone can view come to the same thing. */
const VIEW_OPTIONS: ChoiceCardOption<LeagueVisibility>[] = [
    { value: 'invite', label: 'Members only', detail: 'Nobody else can open it' },
    { value: 'viewable', label: 'Anyone', detail: 'Anyone with the link can look, but not join' },
];

type LeagueAccessFieldsProps = {
    access: LeagueAccess;
    onChange: (patch: Partial<LeagueAccess>) => void;
    /** The value being saved, where changes save right away. */
    saving?: Partial<LeagueAccess> | null;
    /** Off once the league has drafted: nobody can join by then. */
    showApproval?: boolean;
};

/** Who can find and join a league, and whether it's in Public Leagues, for the New league form and the Commissioner tab. */
export function LeagueAccessFields({ access, onChange, saving = null, showApproval = true }: LeagueAccessFieldsProps) {
    const shown = (visibility: LeagueVisibility) => (!showApproval && visibility === 'public' ? 'viewable' : visibility);
    return (
        <div className="flex flex-col gap-2">
            <ChoiceCards
                label={showApproval ? 'Who can join' : 'Who can view it'}
                options={showApproval ? JOIN_OPTIONS : VIEW_OPTIONS}
                value={shown(access.visibility)}
                onChange={visibility => onChange({ visibility })}
                savingValue={saving?.visibility}
                disabled={saving !== null}
            />
            {access.visibility !== 'invite' && (
                <FormEnabler
                    label="Show in Public Leagues"
                    description="Puts it on the Leagues page, where anyone can follow along."
                    isEnabled={access.is_listed}
                    onChange={enabled => onChange({ is_listed: !enabled })}
                    isDisabled={saving !== null}
                />
            )}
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
