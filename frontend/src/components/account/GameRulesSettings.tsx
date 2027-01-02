/**
 * @fileoverview The user's saved game rules, on the Account page. New games and season sims start
 * from them, and each game's setup can still change them for that game.
 */
import { useState } from "react";
import { FaDiceD20 } from "react-icons/fa6";

import { changedRuleKeys, defaultChoices, rulesForKinds, type GameKind, type RuleChoices } from "../../api/gameRules";
import { useFeature } from "../../hooks/useFeature";
import { useGameRules } from "../../hooks/useGameRules";
import { useAuth } from "../auth/AuthContext";
import { GameRulesFields, GameRulesFieldsSkeleton } from "../games/rules/GameRulesFields";
import { buttonClass } from "../shared/buttonStyles";
import { InlineError } from "../shared/InlineError";
import { RetryableError } from "../shared/RetryableError";
import AccountSection from "./AccountSection";

const sameChoices = (a: RuleChoices, b: RuleChoices) =>
    Object.keys({ ...a, ...b }).every((key) => a[key] === b[key]);

export default function GameRulesSettings() {
    const { session } = useAuth();
    const [reloadKey, setReloadKey] = useState(0);
    const { catalog, savedChoices, ruleset, error, save, reset } = useGameRules(session?.access_token, reloadKey);
    // Unsaved edits over what's saved; null when there are none.
    const [edited, setEdited] = useState<RuleChoices | null>(null);
    const hasLiveGames = useFeature("live_games");
    const hasFaceoffs = useFeature("faceoffs");
    // Live games have rules of their own, which mean nothing to someone who can't play them.
    const gameKinds: GameKind[] = hasLiveGames ? ["season", "simulated", "tabletop"] : ["season", "simulated"];
    const gameNames = [hasLiveGames && "live games", hasFaceoffs && "Faceoffs", "game sims", "season sims"].filter((name) => name !== false);
    const draft = edited ?? savedChoices;
    const [status, setStatus] = useState<"idle" | "saving" | "saved">("idle");
    const [saveError, setSaveError] = useState<string | null>(null);

    const isDirty = !!draft && !!savedChoices && !sameChoices(draft, savedChoices);
    const isStock = !!catalog && !!draft && changedRuleKeys(catalog, draft).length === 0;

    async function run(action: () => Promise<void>) {
        setStatus("saving");
        setSaveError(null);
        try {
            await action();
            setEdited(null);
            setStatus("saved");
        } catch (err) {
            setSaveError(err instanceof Error ? err.message : "Couldn't save your game rules. Try again.");
            setStatus("idle");
        }
    }

    return (
        <AccountSection
            id="game-rules"
            title="Game Rules"
            icon={<FaDiceD20 />}
            description={`The rules your ${new Intl.ListFormat("en").format(gameNames)} start with. You can still change them when you set one up.`}
        >
            {error ? (
                <RetryableError onRetry={() => setReloadKey((key) => key + 1)}>{error}</RetryableError>
            ) : !catalog || !draft ? (
                <GameRulesFieldsSkeleton rows={5} />
            ) : (
                <div className="flex flex-col gap-5">
                    <GameRulesFields showScope catalog={rulesForKinds(catalog, gameKinds)} value={draft} onChange={(next) => { setEdited(next); setStatus("idle"); }} />
                    {saveError && <InlineError>{saveError}</InlineError>}
                    <div className="flex flex-wrap items-center gap-2">
                        <button
                            type="button"
                            onClick={() => run(() => save(draft))}
                            disabled={!isDirty || status === "saving"}
                            className={buttonClass("primary", "sm")}
                        >
                            {status === "saving" ? "Saving…" : "Save rules"}
                        </button>
                        {isDirty && (
                            <button type="button" onClick={() => setEdited(null)} className={buttonClass("secondary", "sm")}>
                                Discard changes
                            </button>
                        )}
                        {(ruleset || !isStock) && (
                            <button
                                type="button"
                                onClick={() => (ruleset ? run(reset) : setEdited(defaultChoices(catalog)))}
                                disabled={status === "saving"}
                                className={buttonClass("ghost", "sm")}
                            >
                                Reset to standard rules
                            </button>
                        )}
                        {status === "saved" && !isDirty && <span className="text-[12px] text-(--text-tertiary)">Rules saved</span>}
                    </div>
                </div>
            )}
        </AccountSection>
    );
}
