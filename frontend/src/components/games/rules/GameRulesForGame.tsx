/**
 * @fileoverview The rules one game is played under, in a setup modal (Play Live, Faceoff, a game sim), with
 * `useGameRulesForGame` holding them. It starts from the user's saved rules (Account page) and
 * sums them up by section, naming the ones that are changed; "Change for this game" opens the editor without touching what's saved. With
 * `isExpanded` (a rules modal of its own) the editor's sections show from the start, no plates.
 */
import { Fragment, useState } from "react";
import { Link } from "react-router-dom";

import { isRuleChanged, ruleValueLabel, rulesBySection, type RuleChoices, type RuleDescriptor } from "../../../api/gameRules";
import { CAPS_LABEL_CLASS, FIELD_LABEL_CLASS } from "../../shared/fieldStyles";
import { InlineError } from "../../shared/InlineError";
import { GameRulesFields, GameRulesFieldsSkeleton } from "./GameRulesFields";

const GAME_RULES_SETTINGS_PATH = "/account#game-rules";

type Props = {
    catalog: RuleDescriptor[] | null;
    choices: RuleChoices | null;
    onChange: (choices: RuleChoices) => void;
    /** The user has saved rules of their own, so the game starts from them. */
    isSaved: boolean;
    error: string | null;
    /** Always show the editor, with no summary or toggle: for a panel that is only the rules. */
    isExpanded?: boolean;
};

export function GameRulesForGame({ catalog, choices, onChange, isSaved, error, isExpanded = false }: Props) {
    const [isEditingToggle, setIsEditing] = useState(false);
    const isEditing = isExpanded || isEditingToggle;
    if (error) return <InlineError>{`${error}. This game will use the standard rules.`}</InlineError>;
    if (!catalog || !choices) {
        if (isExpanded) return <GameRulesFieldsSkeleton />;
        return (
            <div className="flex flex-col gap-2 animate-pulse" aria-label="Loading game rules">
                <div className="h-4 w-16 rounded-plate bg-(--background-tertiary)" />
                <div className="h-36 rounded-plate bg-(--background-tertiary)" />
            </div>
        );
    }
    return (
        <section className="flex flex-col gap-2">
            {!isExpanded && <div className="flex items-center justify-between gap-3">
                <span className={FIELD_LABEL_CLASS}>Rules</span>
                <button
                    type="button"
                    onClick={() => setIsEditing((open) => !open)}
                    className="text-[12px] text-(--text-secondary) hover:text-(--text-primary) hover:underline cursor-pointer"
                >
                    {isEditing ? "Done" : "Change for this game"}
                </button>
            </div>}
            {isEditing ? (
                <GameRulesFields catalog={catalog} value={choices} onChange={onChange} />
            ) : (
                <dl className="grid grid-cols-[auto_1fr] items-baseline gap-x-4 gap-y-1.5">
                    {rulesBySection(catalog).map((section) => {
                        const changed = section.rules.filter((rule) => isRuleChanged(rule, choices));
                        return (
                            <Fragment key={section.key}>
                                <dt className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>{section.label}</dt>
                                <dd className="min-w-0 text-[12px] text-(--text-secondary)">
                                    {changed.length === 0 ? "Standard" : changed.map((rule) => (
                                        <div key={rule.key}>
                                            {rule.label}: <span className="font-bold text-(--text-primary)">{ruleValueLabel(rule, choices[rule.key])}</span>
                                        </div>
                                    ))}
                                </dd>
                            </Fragment>
                        );
                    })}
                </dl>
            )}
            <p className="text-[12px] text-(--text-secondary)">
                {isSaved ? "Starts from your saved rules." : "The standard rules."}{" "}
                <Link to={GAME_RULES_SETTINGS_PATH} className="underline hover:text-(--text-primary) cursor-pointer">
                    {isSaved ? "Edit them" : "Save your own"}
                </Link>{" "}
                on your Account page.
            </p>
        </section>
    );
}
