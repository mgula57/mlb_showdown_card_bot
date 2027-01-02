/**
 * @fileoverview The rules editor: one field per rule in the server's catalog (`GameRules.catalog()`),
 * so a rule added on the server shows up here on its own. Rules are grouped in a `FormSection` per
 * section (open to start, with a reset when any of its rules is changed). A toggle is a
 * `FormEnabler`; a choice is a row of chips, or a dropdown when it has too many options for a row.
 */
import type { ReactNode } from "react";
import { FaBaseball, FaBed, FaDiceD20, FaLayerGroup, FaPersonRunning, FaRightLeft } from "react-icons/fa6";

import { chosenRuleValue, isRuleChanged, ruleScopeLabel, rulesBySection, type RuleChoices, type RuleDescriptor, type RuleSectionKey, type RuleValue } from "../../../api/gameRules";
import FormEnabler from "../../customs/FormEnabler";
import FormSection from "../../customs/FormSection";
import { ChoiceRow } from "../../shared/ChoiceRow";
import CustomSelect from "../../shared/CustomSelect";
import { FIELD_LABEL_CLASS } from "../../shared/fieldStyles";

/** More options than this and a choice is a dropdown (the inning a backup comes in, a reliever's innings limit). */
const MAX_CHIPS = 4;

const HINT_CLASS = "text-[12px] text-(--text-secondary)";

const SECTION_ICONS: Record<RuleSectionKey, ReactNode> = {
    cards: <FaLayerGroup />,
    pitching: <FaBaseball />,
    bullpen: <FaBed />,
    bases: <FaPersonRunning />,
    dice: <FaDiceD20 />,
    substitutions: <FaRightLeft />,
};

type Props = {
    catalog: RuleDescriptor[];
    value: RuleChoices;
    onChange: (value: RuleChoices) => void;
    /** Marks a rule only some kinds of game use ("season sims only"), for an editor covering them all. */
    showScope?: boolean;
};

type RuleListProps = Omit<Props, "catalog"> & { rules: RuleDescriptor[] };

type RuleFieldProps = { rule: RuleDescriptor; value: RuleValue; onChange: (value: RuleValue) => void; showScope: boolean };

function RuleField({ rule, value, onChange, showScope }: RuleFieldProps) {
    const isChanged = value !== rule.default;
    const scope = showScope ? ruleScopeLabel(rule) : null;
    const label = scope
        ? <>{rule.label} <span className="normal-case font-normal">({scope})</span></>
        : rule.label;
    if (rule.kind === "toggle") {
        return (
            <FormEnabler
                label={label}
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
                label={label}
                options={rule.options.map((option) => ({ id: option.value, label: option.label }))}
                value={value}
                onChange={onChange}
                hint={rule.description}
            />
        );
    }
    return (
        <div className="flex flex-col gap-2">
            <span className={FIELD_LABEL_CLASS}>{label}</span>
            <CustomSelect
                className="w-36"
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

/** A field per rule, for a `FormSection` to hold. */
export function GameRuleList({ rules, value, onChange, showScope = false }: RuleListProps) {
    return rules.map((rule) => (
        <div key={rule.key} className="col-span-full">
            <RuleField
                rule={rule}
                value={chosenRuleValue(rule, value)}
                onChange={(next) => onChange({ ...value, [rule.key]: next })}
                showScope={showScope}
            />
        </div>
    ));
}

export function GameRulesFields({ catalog, value, onChange, showScope = false }: Props) {
    return (
        <div className="flex flex-col gap-3">
            {rulesBySection(catalog).map((section) => {
                const isChanged = section.rules.some((rule) => isRuleChanged(rule, value));
                return (
                    <FormSection
                        key={section.key}
                        title={section.label}
                        icon={SECTION_ICONS[section.key]}
                        isOpenByDefault
                        onReset={isChanged
                            ? () => onChange({ ...value, ...Object.fromEntries(section.rules.map((rule) => [rule.key, rule.default])) })
                            : undefined}
                    >
                        <GameRuleList rules={section.rules} value={value} onChange={onChange} showScope={showScope} />
                    </FormSection>
                );
            })}
        </div>
    );
}

/** Stands in for `GameRulesFields` while the catalog loads: one field and its help line per rule. */
export function GameRulesFieldsSkeleton({ rows = 3 }: { rows?: number }) {
    return (
        <div className="flex flex-col gap-3 animate-pulse" aria-label="Loading game rules">
            {Array.from({ length: rows }, (_, index) => (
                <div key={index} className="flex flex-col gap-2 px-3 py-2.5 border border-form-element rounded-card bg-secondary">
                    <div className="h-4 w-28 rounded-plate bg-(--background-tertiary)" />
                    <div className="h-8 w-64 rounded-plate bg-(--background-tertiary)" />
                    <div className="h-3 w-full max-w-md rounded-plate bg-(--background-tertiary)" />
                </div>
            ))}
        </div>
    );
}

export default GameRulesFields;
