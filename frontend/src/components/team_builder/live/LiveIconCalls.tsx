/**
 * @fileoverview Calling card icons in a live game played with them (`core/simulation/icons.py`):
 *  - with a roll (20 or RP on the pitch, G on a throw), picked ahead of it in the Manager panel's
 *    Calls tab (`RollIconPicker`) and sent with the roll;
 *  - on the swing's result (V, HR, S for the batter, K for the pitcher), a call the game waits on
 *    (`LiveIconCallPanel`).
 */
import type { IconCode, LiveAction, PendingRoll } from "../../../api/liveGame";
import { buttonClass } from "../../shared/buttonStyles";
import { choiceClass } from "../../shared/choiceStyles";
import { CAPS_LABEL_CLASS } from "../../shared/fieldStyles";
import Plate from "../../shared/Plate";
import { RightPanel } from "../../shared/RightPanel";
import { ICON_EFFECT } from "./liveGameState";

/** The engine's result codes, in words, for the result an icon would change. */
const RESULT_NAMES: Record<string, string> = {
    pu: "Pop out", so: "Strikeout", gb: "Groundout", fb: "Flyout", bb: "Walk",
    "1b": "Single", "1b+": "Single+", "2b": "Double", "3b": "Triple", hr: "Home run",
};

/** Icons to call with this player's next roll, toggled on ahead of it. */
export function RollIconPicker({ options, armed, onChange }: { options: IconCode[]; armed: IconCode[]; onChange: (armed: IconCode[]) => void }) {
    return (
        <div className="flex flex-col gap-2">
            <span className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>Call with your roll</span>
            <div className="flex flex-wrap gap-1.5">
                {options.map((icon) => {
                    const isOn = armed.includes(icon);
                    return (
                        <button
                            key={icon}
                            type="button"
                            aria-pressed={isOn}
                            onClick={() => onChange(isOn ? armed.filter((i) => i !== icon) : [...armed, icon])}
                            className={choiceClass(isOn, "sm")}
                        >
                            <Plate size="sm">{icon}</Plate> {ICON_EFFECT[icon]}
                        </button>
                    );
                })}
            </div>
        </div>
    );
}

type CallPanelProps = {
    pending: PendingRoll | null;
    names: Record<string, string>;
    isOpen: boolean;
    isSubmitting: boolean;
    onClose: () => void;
    onSubmit: (action: LiveAction) => void;
};

/** The icon call the game waits on from this player, on the swing's result. */
export function LiveIconCallPanel({ pending, names, isOpen, isSubmitting, onClose, onSubmit }: CallPanelProps) {
    const isIcon = pending?.decision === "icon";
    const submit = (action: LiveAction) => { onSubmit(action); onClose(); };
    const player = (pending?.icon_player_id && names[pending.icon_player_id]) || "Your player";
    const result = RESULT_NAMES[pending?.swing_result ?? ""] ?? "The result";

    return (
        <RightPanel isOpen={isOpen && isIcon} onClose={onClose} title="Use an icon?" subtitle={`${result} on the swing. ${player} can change it.`}>
            {pending && isIcon && (
                <div className="flex flex-col gap-2">
                    {(pending.icon_options ?? []).map((icon) => (
                        <button
                            key={icon}
                            type="button"
                            disabled={isSubmitting}
                            onClick={() => submit({ side: pending.side, kind: "icon", icons: [icon] })}
                            className={buttonClass("primary", "md", "justify-start!")}
                        >
                            <Plate size="sm" variant="outline">{icon}</Plate> {ICON_EFFECT[icon]}
                        </button>
                    ))}
                    <button type="button" disabled={isSubmitting} onClick={() => submit({ side: pending.side, kind: "icon", icons: [] })} className={buttonClass("secondary", "md", "self-start")}>
                        Keep the {result.toLowerCase()}
                    </button>
                </div>
            )}
        </RightPanel>
    );
}
