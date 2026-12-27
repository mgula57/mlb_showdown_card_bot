/**
 * @fileoverview The game board's settings, opened from its top bar: how long the animations hold at
 * each stage of a plate appearance (`useGamePacing`). A preset sets them all, and each stage can be
 * tuned on its own. Changes apply right away and are remembered on this device.
 */
import { MAX_STAGE_MS, PACING_PRESETS, PACING_STAGES, presetOf, setGamePacing, useGamePacing, type PacingPreset } from "../../hooks/useGamePacing";
import ChoiceRow from "../shared/ChoiceRow";
import { Modal } from "../shared/Modal";

const PRESET_OPTIONS: { id: PacingPreset; label: string }[] = [
    { id: "quick", label: "Quick" },
    { id: "standard", label: "Standard" },
    { id: "relaxed", label: "Relaxed" },
];

export default function GameSettingsModal({ onClose }: { onClose: () => void }) {
    const pacing = useGamePacing();
    const preset = presetOf(pacing);

    return (
        <Modal title="Game settings" size="sm" onClose={onClose}>
            <div className="flex flex-col gap-5 p-4">
                <ChoiceRow
                    label="Animation pace"
                    options={PRESET_OPTIONS}
                    value={preset}
                    onChange={(next) => next && setGamePacing(PACING_PRESETS[next])}
                    hint={preset ? "How long each step stays up before the next one." : "Custom. Pick a pace to go back to its timings."}
                />
                <div className="flex flex-col gap-4 border-t border-(--divider) pt-4">
                    {PACING_STAGES.map(({ id, label, hint }) => (
                        <label key={id} className="flex flex-col gap-1">
                            <span className="flex items-baseline justify-between gap-2 text-[13px] font-semibold text-(--text-primary)">
                                {label}
                                <span className="tabular-nums">{(pacing[id] / 1000).toFixed(1)}s</span>
                            </span>
                            <input
                                type="range"
                                min={0}
                                max={MAX_STAGE_MS}
                                step={100}
                                value={pacing[id]}
                                aria-label={label}
                                aria-valuetext={`${(pacing[id] / 1000).toFixed(1)} seconds`}
                                onChange={(e) => setGamePacing({ ...pacing, [id]: Number(e.target.value) })}
                                className="w-full cursor-pointer accent-(--showdown-blue)"
                            />
                            <span className="text-[12px] text-(--text-secondary)">{hint}</span>
                        </label>
                    ))}
                </div>
            </div>
        </Modal>
    );
}
