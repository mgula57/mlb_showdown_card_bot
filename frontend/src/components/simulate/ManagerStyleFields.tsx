import FormDropdown from '../customs/FormDropdown';
import type { GameKind } from '../../api/gameRules';
import { managerSectionsFor, type ManagerPreference } from '../../api/manager';
import { Eyebrow } from '../shared/Eyebrow';
import { Heading } from '../shared/Heading';

type Props = {
    value: ManagerPreference;
    onChange: (next: ManagerPreference) => void;
    /** Heading above the dropdowns. Defaults to "Manager style"; the single-game modal
     *  passes "Away manager" / "Home manager" to tell the two sides apart. */
    title?: string;
    /** Line under the heading. Defaults to the single-club wording; a form managing both clubs
     *  should pass its own. */
    description?: string;
    /** The kind of game being set up, which decides the tendencies shown. */
    gameKind?: GameKind;
    disabled?: boolean;
    /** Extra classes on the wrapper — pass `col-span-full` when dropped into a `FormSection` grid. */
    className?: string;
};

/**
 * 1–5 dropdowns (`MANAGER_SECTIONS`) that set the team-wide tendencies for one club. The defaults
 * (`NEUTRAL_MANAGER`) are neutral and a no-op in the engine. Only the club being taken over is affected — every other team plays its
 * default style.
 */
export default function ManagerStyleFields({
    value, onChange, title = 'Manager style', description = 'Sets how this club manages — Only the club you control is affected.', gameKind = 'season', disabled, className = '',
}: Props) {
    return (
        <div className={`flex flex-col gap-2 ${className}`}>
            <Heading level="panel" as="div">{title}</Heading>
            <p className="text-[11px] text-(--text-tertiary)">{description}</p>
            {managerSectionsFor(gameKind).map(section => (
                <div key={section.title} className="flex flex-col gap-2">
                    <Eyebrow>{section.title}</Eyebrow>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        {section.fields.map(field => (
                            <div key={field.key} className="flex flex-col gap-1">
                                <FormDropdown
                                    label={field.label}
                                    options={field.options}
                                    selectedOption={String(value[field.key])}
                                    onChange={next => onChange({ ...value, [field.key]: Number(next) })}
                                    disabled={disabled}
                                />
                                {field.needsRule && (
                                    <p className="text-[11px] text-(--text-tertiary)">Needs the {field.needsRule} rule.</p>
                                )}
                            </div>
                        ))}
                    </div>
                </div>
            ))}
        </div>
    );
}
