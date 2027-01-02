/**
 * @fileoverview The rules editor: one field per rule in the server's catalog (`GameRules.catalog()`),
 * so a rule added on the server shows up here on its own. Each section is a `FormSection`, closed to
 * start (unless it's the only one) with how many of its rules are changed (and a reset when any are), under a heading for the part
 * it's in (one game, between games, sim only). A toggle is a `FormEnabler`; a choice is a row of chips, or a dropdown when it has too many options for a row.
 */
import type { ReactNode } from "react";
import { FaArrowsRotate, FaBaseball, FaBed, FaCalendarDays, FaDiceD20, FaLayerGroup, FaPersonRunning, FaRightLeft, FaUserTie } from "react-icons/fa6";

import { chosenRuleValue, isRuleChanged, ruleScopeLabel, sectionsByPart, type RuleChoices, type RuleDescriptor, type RuleSection, type RuleSectionKey, type RuleValue } from "../../../api/gameRules";
import FormEnabler from "../../customs/FormEnabler";
import FormSection from "../../customs/FormSection";
import { formSectionSummary } from "../../customs/FormSectionSummary";
import { ChoiceRow } from "../../shared/ChoiceRow";
import CustomSelect from "../../shared/CustomSelect";
import { Eyebrow } from "../../shared/Eyebrow";
import { FIELD_LABEL_CLASS } from "../../shared/fieldStyles";

/** More options than this and a choice is a dropdown (the inning a backup comes in, a reliever's innings limit). */
const MAX_CHIPS = 4;

const HINT_CLASS = "text-[12px] text-(--text-secondary)";

const SECTION_ICONS: Record<RuleSectionKey, ReactNode> = {
    cards: <FaLayerGroup />,
    pitching: <FaBaseball />,
    bases: <FaPersonRunning />,
    substitutions: <FaRightLeft />,
    rotation: <FaArrowsRotate />,
    bullpen_rest: <FaBed />,
    days_off: <FaCalendarDays />,
    managing: <FaUserTie />,
    dice: <FaDiceD20 />,
};

type Props = {
    catalog: RuleDescriptor[];
    value: RuleChoices;
    onChange: (value: RuleChoices) => void;
    /** Marks a rule only some kinds of game use ("season sims only"), for an editor covering them all. */
    showScope?: boolean;
};

type SectionProps = Required<Omit<Props, "catalog">> & { section: RuleSection; isOpenByDefault: boolean };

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

/** A section's rules, a field each. */
function RuleSectionFields({ section, value, onChange, showScope, isOpenByDefault }: SectionProps) {
    const changedCount = section.rules.filter((rule) => isRuleChanged(rule, value)).length;
    return (
        <FormSection
            title={section.label}
            icon={SECTION_ICONS[section.key]}
            isOpenByDefault={isOpenByDefault}
            childrenWhenClosed={formSectionSummary([{ value: changedCount > 0 ? `${changedCount} changed` : "Standard" }])}
            onReset={changedCount > 0
                ? () => onChange({ ...value, ...Object.fromEntries(section.rules.map((rule) => [rule.key, rule.default])) })
                : undefined}
        >
            {section.rules.map((rule) => (
                <div key={rule.key} className="col-span-full">
                    <RuleField
                        rule={rule}
                        value={chosenRuleValue(rule, value)}
                        onChange={(next) => onChange({ ...value, [rule.key]: next })}
                        showScope={showScope}
                    />
                </div>
            ))}
        </FormSection>
    );
}

export function GameRulesFields({ catalog, value, onChange, showScope = false }: Props) {
    const parts = sectionsByPart(catalog);
    return (
        <div className="flex flex-col gap-5">
            {parts.map(({ part, sections }) => {
                // A part only some games use says so once, not on each rule
                const scopes = new Set(sections.flatMap((section) => section.rules.map(ruleScopeLabel)));
                const partScope = showScope && scopes.size === 1 ? [...scopes][0] : null;
                return (
                    <div key={part.key} className="flex flex-col gap-3">
                        {parts.length > 1 && (
                            <div className="flex flex-wrap items-baseline gap-x-2">
                                <Eyebrow>{part.label}</Eyebrow>
                                {partScope && <span className={HINT_CLASS}>({partScope})</span>}
                            </div>
                        )}
                        {sections.map((section) => (
                            <RuleSectionFields key={section.key} section={section} value={value} onChange={onChange} showScope={showScope && !partScope} isOpenByDefault={parts.length === 1 && sections.length === 1} />
                        ))}
                    </div>
                );
            })}
        </div>
    );
}

/** One game's sections, which every editor has. */
const SKELETON_SECTIONS = 5;

/** Stands in for `GameRulesFields` while the catalog loads: its closed sections. */
export function GameRulesFieldsSkeleton() {
    return (
        <div className="flex flex-col gap-3 animate-pulse" aria-label="Loading game rules">
            {Array.from({ length: SKELETON_SECTIONS }, (_, index) => (
                <div key={index} className="flex items-center px-3 py-2.5 h-12 border border-form-element rounded-card bg-secondary">
                    <div className="h-4 w-28 rounded-plate bg-(--background-tertiary)" />
                </div>
            ))}
        </div>
    );
}

export default GameRulesFields;
