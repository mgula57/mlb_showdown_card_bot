/**
 * @fileoverview The rules one game is played under, in a setup modal (Play Live, Faceoff, a game sim), with
 * `useGameRulesForGame` holding them. It starts from the user's saved rules (Account page) and
 * shows them as plates; "Change for this game" opens the editor without touching what's saved. With
 * `isExpanded` (a rules modal of its own) the editor's sections show from the start, no plates.
 */
import { useState } from "react";
import { Link } from "react-router-dom";

import { changedRuleKeys, ruleValueLabel, type RuleChoices, type RuleDescriptor } from "../../../api/gameRules";
import { FIELD_LABEL_CLASS } from "../../shared/fieldStyles";
import { InlineError } from "../../shared/InlineError";
import { Plate } from "../../shared/Plate";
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
        if (isExpanded) return <GameRulesFieldsSkeleton rows={3} />;
        return (
            <div className="flex flex-col gap-2 animate-pulse" aria-label="Loading game rules">
                <div className="h-4 w-16 rounded-plate bg-(--background-tertiary)" />
                <div className="h-6 w-80 max-w-full rounded-plate bg-(--background-tertiary)" />
            </div>
        );
    }
    const changed = new Set(changedRuleKeys(catalog, choices));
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
                <div className="flex flex-wrap gap-1.5">
                    {catalog.map((rule) => (
                        <Plate key={rule.key} size="sm" variant={changed.has(rule.key) ? "navy" : "ink"}>
                            {rule.label} {ruleValueLabel(rule, choices[rule.key] ?? rule.default)}
                        </Plate>
                    ))}
                </div>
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
