/**
 * @fileoverview Dev-only shortcut into a live game: two random clubs from history, no saved team or
 * second account needed. "Both sides" seats you on each side (hot seat); "Vs sim" gives the sim the
 * home side. "Rules" opens the game-rules picker in a modal (starting from the user's saved rules);
 * either test game is played under them. Never rendered in a production build.
 */
import { useState } from "react";
import { FaGear, FaSpinner } from "react-icons/fa6";

import { changedRuleKeys } from "../../../api/gameRules";
import { createLiveGame, type OpponentController } from "../../../api/liveGame";
import { useGameRulesForGame } from "../../../hooks/useGameRules";
import { GameRulesForGame } from "../../games/rules/GameRulesForGame";
import { buttonClass } from "../../shared/buttonStyles";
import { InlineError } from "../../shared/InlineError";
import { Modal } from "../../shared/Modal";
import { useSiteSettings } from "../../shared/SiteSettingsContext";

const MODES: { controller: OpponentController; label: string }[] = [
    { controller: "me", label: "Test game: both sides" },
    { controller: "sim", label: "Test game: vs sim" },
];

export function DevQuickLiveGame({ token, onOpenGame }: { token: string; onOpenGame: (liveGameId: string) => void }) {
    const { userShowdownSet } = useSiteSettings();
    const [starting, setStarting] = useState<OpponentController | null>(null);
    const [error, setError] = useState<string | null>(null);
    const rules = useGameRulesForGame(token, "tabletop");
    const [isRulesOpen, setIsRulesOpen] = useState(false);
    const changedCount = rules.catalog && rules.choices ? changedRuleKeys(rules.catalog, rules.choices).length : 0;

    const start = async (controller: OpponentController) => {
        setStarting(controller);
        setError(null);
        try {
            const { live_game_id } = await createLiveGame({
                team: { kind: "random_historical" },
                my_side: "away",
                opponent: { controller, team: { kind: "random_historical" } },
                idle_autopilot_minutes: null,
                rules: rules.choices ?? undefined,
                showdown_set: userShowdownSet,
            }, token);
            onOpenGame(live_game_id);
        } catch (err) {
            setError(err instanceof Error ? err.message : "Couldn't start a test game.");
            setStarting(null);
        }
    };

    return (
        <div className="flex flex-wrap items-center gap-2">
            {MODES.map(({ controller, label }) => (
                <button key={controller} type="button" disabled={starting !== null || !rules.isReady} onClick={() => start(controller)} className={buttonClass("secondary", "sm")}>
                    {starting === controller && <FaSpinner className="animate-spin" />}
                    {label}
                </button>
            ))}
            <button type="button" onClick={() => setIsRulesOpen(true)} className={buttonClass("ghost", "sm")}>
                <FaGear /> Rules{changedCount > 0 && ` (${changedCount} changed)`}
            </button>
            {error && <InlineError>{error}</InlineError>}
            {isRulesOpen && (
                <Modal
                    title="Test Game Rules"
                    subtitle="Both test games are played under these."
                    size="md"
                    onClose={() => setIsRulesOpen(false)}
                    footer={
                        <div className="p-3">
                            <button type="button" onClick={() => setIsRulesOpen(false)} className={buttonClass("primary", "md", "w-full")}>Done</button>
                        </div>
                    }
                >
                    <div className="p-4 pb-24">
                        <GameRulesForGame catalog={rules.catalog} choices={rules.choices} onChange={rules.setChoices} isSaved={rules.isSaved} error={rules.error} isExpanded />
                    </div>
                </Modal>
            )}
        </div>
    );
}
