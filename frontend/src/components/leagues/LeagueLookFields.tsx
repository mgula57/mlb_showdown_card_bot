import type { LeagueLookDraft } from '../../hooks/useLeagueLookDraft';
import ColorPicker from '../shared/ColorPicker';
import { InlineError } from '../shared/InlineError';
import { FIELD_LABEL_CLASS } from '../shared/fieldStyles';
import { TeamLogo } from '../team_builder/TeamLogo';
import { leagueInitials } from './leagueUi';

type LeagueLookFieldsProps = {
    draft: LeagueLookDraft;
    /** The league's name, for the initials that stand in for a logo. */
    name: string;
    disabled?: boolean;
};

/** A league's logo and colors, for the New league form and the commissioner's Edit look. */
export function LeagueLookFields({ draft, name, disabled = false }: LeagueLookFieldsProps) {
    return (
        <fieldset disabled={disabled} className="flex flex-col gap-2 min-w-0">
            <div className="flex items-start gap-6">
                <div className="flex flex-col gap-1">
                    <span className={FIELD_LABEL_CLASS}>Logo</span>
                    <TeamLogo
                        logoUrl={draft.logoUrl}
                        abbreviation={leagueInitials(name)}
                        primaryColor={draft.colors.primary_color}
                        size="lg"
                        editable={!disabled}
                        onUpload={draft.setLogo}
                        onRemove={draft.removeLogo}
                    />
                </div>
                <div className="flex flex-wrap gap-x-6 gap-y-2 min-w-0">
                    <ColorPicker label="Primary color" value={draft.colors.primary_color} onChange={primary_color => draft.setColors({ primary_color })} />
                    <ColorPicker label="Secondary color" value={draft.colors.secondary_color} onChange={secondary_color => draft.setColors({ secondary_color })} />
                </div>
            </div>
            <p className="text-[12px] text-(--text-tertiary)">Shown on the league's page and tile. The logo can be a JPG or PNG, and teams keep their own colors.</p>
            {draft.logoError && <InlineError>{draft.logoError}</InlineError>}
        </fieldset>
    );
}
