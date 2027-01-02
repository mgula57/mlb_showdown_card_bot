import { FaSpinner } from 'react-icons/fa6';
import { choiceClass } from './choiceStyles';
import { FIELD_LABEL_CLASS } from './fieldStyles';

export type ChoiceCardOption<T extends string> = { value: T; label: string; detail: string };

type ChoiceCardsProps<T extends string> = {
    label: string;
    options: ChoiceCardOption<T>[];
    /** What's picked, or a list when any number of them can be. */
    value: T | T[];
    /** Gets the option that was pressed. With a list, that's the one to add or take off. */
    onChange: (value: T) => void;
    /** The option being saved, which shows a spinner. */
    savingValue?: T | null;
    disabled?: boolean;
};

/** Pick one of a few options that each need a line of explanation, side by side: who can find a
 *  release, who can join a league, how far to sim. Options that explain themselves use plain `choiceClass` chips. */
export function ChoiceCards<T extends string>({ label, options, value, onChange, savingValue, disabled = false }: ChoiceCardsProps<T>) {
    const isMulti = Array.isArray(value);
    const isPicked = (option: T) => (isMulti ? value.includes(option) : value === option);
    return (
        <div className="flex flex-col gap-1.5">
            <span className={FIELD_LABEL_CLASS}>{label}</span>
            <div className={`grid gap-2 ${options.length === 2 ? 'grid-cols-2' : options.length === 3 ? 'grid-cols-3' : 'grid-cols-2 sm:grid-cols-3'}`} role={isMulti ? 'group' : 'radiogroup'} aria-label={label}>
                {options.map(option => (
                    <button
                        key={option.value}
                        type="button"
                        role={isMulti ? 'checkbox' : 'radio'}
                        aria-checked={isPicked(option.value)}
                        onClick={() => onChange(option.value)}
                        disabled={disabled}
                        className={choiceClass(isPicked(option.value), 'md', 'flex-col items-start! justify-start! text-left h-auto min-w-0 py-2 whitespace-normal!')}
                    >
                        <span className="flex items-center gap-1.5">
                            {savingValue === option.value && <FaSpinner className="animate-spin text-[10px]" />}
                            {option.label}
                        </span>
                        <span className="text-[11px] font-normal text-(--text-tertiary)">{option.detail}</span>
                    </button>
                ))}
            </div>
        </div>
    );
}
