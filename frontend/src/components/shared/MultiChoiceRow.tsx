import type { ReactNode } from "react";
import { choiceClass } from "./choiceStyles";
import { FIELD_LABEL_CLASS } from "./fieldStyles";

type MultiChoiceRowProps<T> = {
    label: ReactNode;
    options: { id: T; label: ReactNode }[];
    values: T[];
    /** Gets every picked option, in the order they're listed. */
    onChange: (values: T[]) => void;
    /** A line under the chips, about the choice or what's picked. */
    hint?: ReactNode;
    className?: string;
};

/** A field label over a row of choice chips, any number of them picked. `ChoiceRow` is for picking one. */
export function MultiChoiceRow<T extends string | number>({ label, options, values, onChange, hint, className = "" }: MultiChoiceRowProps<T>) {
    const toggle = (id: T) => onChange(options.map((option) => option.id).filter((other) => (other === id) !== values.includes(other)));
    return (
        <div className={`flex flex-col gap-2 ${className}`}>
            <span className={FIELD_LABEL_CLASS}>{label}</span>
            <div className="flex flex-wrap gap-1.5">
                {options.map((option) => (
                    <button key={option.id} type="button" aria-pressed={values.includes(option.id)} onClick={() => toggle(option.id)} className={choiceClass(values.includes(option.id), "sm")}>
                        {option.label}
                    </button>
                ))}
            </div>
            {hint && <p className="text-[12px] text-(--text-secondary)">{hint}</p>}
        </div>
    );
}
