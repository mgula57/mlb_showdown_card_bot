import type { ReactNode } from "react";
import { choiceClass } from "./choiceStyles";
import { FIELD_LABEL_CLASS } from "./fieldStyles";

type ChoiceRowProps<T> = {
    label: ReactNode;
    options: { id: T; label: string }[];
    value: T;
    onChange: (value: T) => void;
    /** A line under the chips, about the choice or what's picked. */
    hint?: ReactNode;
};

/** A field label over a row of choice chips, one of them picked. */
export function ChoiceRow<T extends string | number | boolean | null>({ label, options, value, onChange, hint }: ChoiceRowProps<T>) {
    return (
        <div className="flex flex-col gap-2">
            <span className={FIELD_LABEL_CLASS}>{label}</span>
            <div className="flex flex-wrap gap-1.5">
                {options.map((option) => (
                    <button key={String(option.id)} type="button" onClick={() => onChange(option.id)} className={choiceClass(value === option.id, "sm")}>
                        {option.label}
                    </button>
                ))}
            </div>
            {hint && <p className="text-[12px] text-(--text-secondary)">{hint}</p>}
        </div>
    );
}

export default ChoiceRow;
