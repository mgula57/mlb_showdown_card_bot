import { useMemo } from 'react';
import { useReleaseEditionOptions, type ReleaseEditionOption } from '../../hooks/useReleaseEditionOptions';
import SetMultiSelect from '../cards/SetMultiSelect';
import { useAuth } from '../auth/AuthContext';
import { FIELD_LABEL_CLASS } from '../shared/fieldStyles';

type TeamEditionFieldsProps = {
    editionIds: string[];
    /** Anyone can see the team, so private releases are left out. */
    isPublicTeam: boolean;
    onChange: (editionIds: string[]) => void;
};

/** The Release Builder editions a team can take cards from. None picked means any the manager can open. */
export function TeamEditionFields({ editionIds, isPublicTeam, onChange }: TeamEditionFieldsProps) {
    const { session } = useAuth();
    const options = useReleaseEditionOptions(session?.access_token);

    // What's picked always stays listed, like a league's editions from a release that only opens by link
    const offered = useMemo<Pick<ReleaseEditionOption, 'value' | 'label' | 'group'>[]>(() => {
        const known = (options ?? []).filter(option => editionIds.includes(option.value) || (isPublicTeam ? option.isShared : option.isPublished));
        const unknown = editionIds.filter(id => !known.some(option => option.value === id));
        return [...known, ...unknown.map(value => ({ value, label: 'Unlisted edition', group: 'Other releases' }))];
    }, [options, editionIds, isPublicTeam]);

    return (
        <div className="col-span-full flex flex-col gap-1">
            <label className={FIELD_LABEL_CLASS}>Release Editions</label>
            {options === null ? (
                <div aria-hidden className="h-10 w-full rounded-control bg-(--background-tertiary) animate-pulse" />
            ) : (
                <SetMultiSelect
                    variant="form"
                    options={offered}
                    selections={editionIds}
                    onChange={onChange}
                    placeholder={offered.length === 0 ? 'No published editions' : 'Any edition'}
                    disabled={offered.length === 0}
                />
            )}
            <span className="text-[11px] text-(--text-tertiary)">
                Only cards from these editions can be added. Autofill and Guided only use release cards when you pick at least one.
            </span>
        </div>
    );
}
