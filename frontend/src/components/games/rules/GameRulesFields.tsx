/**
 * @fileoverview The rules editor: one field per rule in the server's catalog (`GameRules.catalog()`),
 * so a rule added on the server shows up here on its own. A toggle is a `FormEnabler`; a choice is a
 * row of chips, or a dropdown when it has too many options for a row.
 */
import type { RuleChoices, RuleDescriptor, RuleValue } from "../../../api/gameRules";
import FormEnabler from "../../customs/FormEnabler";
import { ChoiceRow } from "../../shared/ChoiceRow";
import CustomSelect from "../../shared/CustomSelect";
import { FIELD_LABEL_CLASS } from "../../shared/fieldStyles";

/** More options than this and a choice is a dropdown (the inning a backup comes in). */
const MAX_CHIPS = 4;

const HINT_CLASS = "text-[12px] text-(--text-secondary)";

type Props = {
    catalog: RuleDescriptor[];
    value: RuleChoices;
    onChange: (value: RuleChoices) => void;
};

function RuleField({ rule, value, onChange }: { rule: RuleDescriptor; value: RuleValue; onChange: (value: RuleValue) => void }) {
    const isChanged = value !== rule.default;
    if (rule.kind === "toggle") {
        return (
            <FormEnabler
                label={rule.label}
                description={rule.description}
                isEnabled={Boolean(value)}
                isChanged={isChanged}
                onChange={(isEnabled) => onChange(!isEnabled)}
            />
        );
    }
    if (rule.options.length <= MAX_CHIPS) {
        return (
            <ChoiceRow
                label={rule.label}
                options={rule.options.map((option) => ({ id: option.value, label: option.label }))}
                value={value}
                onChange={onChange}
                hint={rule.description}
            />
        );
    }
    return (
        <div className="flex flex-col gap-2">
            <span className={FIELD_LABEL_CLASS}>{rule.label}</span>
            <CustomSelect
                className="w-32"
                size="md"
                value={String(value)}
                onChange={(picked) => onChange(rule.options.find((option) => String(option.value) === picked)?.value ?? rule.default)}
                options={rule.options.map((option) => ({ value: String(option.value), label: option.label }))}
                isChanged={isChanged}
            />
            <p className={HINT_CLASS}>{rule.description}</p>
        </div>
    );
}

export function GameRulesFields({ catalog, value, onChange }: Props) {
    return (
        <div className="flex flex-col gap-5">
            {catalog.map((rule) => (
                <RuleField
                    key={rule.key}
                    rule={rule}
                    value={value[rule.key] ?? rule.default}
                    onChange={(next) => onChange({ ...value, [rule.key]: next })}
                />
            ))}
        </div>
    );
}

/** Stands in for `GameRulesFields` while the catalog loads: one field and its help line per rule. */
export function GameRulesFieldsSkeleton({ rows = 3 }: { rows?: number }) {
    return (
        <div className="flex flex-col gap-5 animate-pulse" aria-label="Loading game rules">
            {Array.from({ length: rows }, (_, index) => (
                <div key={index} className="flex flex-col gap-2">
                    <div className="h-4 w-28 rounded-plate bg-(--background-tertiary)" />
                    <div className="h-8 w-64 rounded-plate bg-(--background-tertiary)" />
                    <div className="h-3 w-full max-w-md rounded-plate bg-(--background-tertiary)" />
                </div>
            ))}
        </div>
    );
}

export default GameRulesFields;
