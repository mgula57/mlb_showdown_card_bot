/**
 * @fileoverview A live game's baserunning calls, as the tabletop plays them: the club at bat picks
 * which runners go (a steal before the pitch, a send after a ball in play), and when more than one
 * goes, the defense picks the one it throws at. The rest are safe. The game waits on a send or a
 * throw (`LiveRunnerCallPanel`); a steal is queued from the Manager panel (`StealPicker`).
 */
import { useState } from "react";

import type { LiveAction, LiveSide, PendingRoll, RunnerOption } from "../../../api/liveGame";
import { BASE_NAMES } from "../../games/plateAppearanceSteps";
import { buttonClass } from "../../shared/buttonStyles";
import { choiceClass } from "../../shared/choiceStyles";
import { InlineError } from "../../shared/InlineError";
import Plate from "../../shared/Plate";
import { RightPanel } from "../../shared/RightPanel";
import { blockedRunners, listNames, safeRolls } from "./liveGameState";

/** One runner as a choice: who, where he's going, and the rolls he's safe on. */
function RunnerChoice({ option, isPicked, onClick, disabled }: { option: RunnerOption; isPicked: boolean; onClick: () => void; disabled?: boolean }) {
    const safe = safeRolls(option);
    return (
        <button type="button" onClick={onClick} disabled={disabled} aria-pressed={isPicked} className={choiceClass(isPicked, "md", "w-full justify-between! text-left")}>
            <span className="flex min-w-0 flex-col">
                <span className="truncate text-(--text-primary)">{option.runner}</span>
                <span className="text-[11px] font-normal text-(--text-tertiary)">
                    {BASE_NAMES[option.base]} to {BASE_NAMES[option.base + 1]}
                </span>
            </span>
            <Plate size="sm" title={`Out when the throw's ${option.defense >= 0 ? "+" : ""}${option.defense} plus the roll beats ${option.target}`}>
                {safe === 0 ? "No chance" : safe === 20 ? "Safe" : `Safe 1–${safe}`}
            </Plate>
        </button>
    );
}

/** Pick any number of runners. A runner whose base ahead is taken can only go with the runner on it. */
function RunnerMultiPicker({ options, picked, onChange, disabled }: { options: RunnerOption[]; picked: Set<string>; onChange: (picked: Set<string>) => void; disabled?: boolean }) {
    const toggle = (id: string) => {
        const next = new Set(picked);
        if (next.has(id)) next.delete(id);
        else next.add(id);
        onChange(next);
    };
    const blocked = blockedRunners(options, picked);
    const names = (ids: (string | null | undefined)[]) => ids.map((id) => options.find((o) => o.runner_id === id)?.runner ?? "the runner ahead");
    return (
        <div className="flex flex-col gap-2">
            {options.map((option) => (
                <RunnerChoice key={option.runner_id} option={option} isPicked={picked.has(option.runner_id)} onClick={() => toggle(option.runner_id)} disabled={disabled} />
            ))}
            {blocked.length > 0 && (
                <InlineError>{listNames(blocked.map((o) => o.runner))} can only go if {listNames(names(blocked.map((o) => o.blocked_by)))} goes too.</InlineError>
            )}
        </div>
    );
}

const MULTI_RUNNER_NOTE = "If more than one goes, the defense throws at one of them and the rest are safe.";

/** The Manager panel's Steal tab: the runners who can go on the coming pitch. */
export function StealPicker({ side, options, sbRunnerIds, onPick, isSubmitting }: {
    side: LiveSide; options: RunnerOption[];
    /** Runners with their SB icon left (a game with icons): one going alone can take the base without a throw. */
    sbRunnerIds?: Set<string>;
    onPick: (action: LiveAction) => void; isSubmitting: boolean;
}) {
    // The lead runner by default: the one who can always go on his own.
    const [picked, setPicked] = useState<Set<string>>(() => {
        const lead = options.reduce<RunnerOption | undefined>((best, o) => (!best || o.base > best.base ? o : best), undefined);
        return new Set(lead ? [lead.runner_id] : []);
    });
    const valid = new Set([...picked].filter((id) => options.some((o) => o.runner_id === id)));
    const canSteal = valid.size > 0 && blockedRunners(options, valid).length === 0;
    const [useSb, setUseSb] = useState(false);
    const sbRunner = valid.size === 1 ? [...valid].find((id) => sbRunnerIds?.has(id)) : undefined;
    const isSb = useSb && !!sbRunner;
    return (
        <div className="flex flex-col gap-3">
            <p className="text-[12px] text-(--text-secondary)">They run on the next pitch, and the catcher throws. {MULTI_RUNNER_NOTE}</p>
            <RunnerMultiPicker options={options} picked={valid} onChange={setPicked} disabled={isSubmitting} />
            {sbRunner && (
                <button type="button" aria-pressed={isSb} onClick={() => setUseSb(!useSb)} className={choiceClass(isSb, "sm", "self-start")}>
                    <Plate size="sm">SB</Plate> Use his SB icon: no throw
                </button>
            )}
            <button
                type="button"
                disabled={!canSteal || isSubmitting}
                onClick={() => onPick({ side, kind: "steal", player_ids: [...valid], icons: isSb ? ["SB"] : undefined })}
                className={buttonClass("primary", "md", "self-start")}
            >
                Steal
            </button>
        </div>
    );
}

type CallPanelProps = {
    pending: PendingRoll | null;
    isOpen: boolean;
    isSubmitting: boolean;
    onClose: () => void;
    onSubmit: (action: LiveAction) => void;
};

/** The call the game waits on from this player: send runners after a ball in play, or pick the
 *  throw when more than one runner goes. */
export function LiveRunnerCallPanel({ pending, isOpen, isSubmitting, onClose, onSubmit }: CallPanelProps) {
    const options = pending?.options ?? [];
    // Everyone who can go is picked to start; unpicking is the usual change.
    // A new call starts from everyone again. Keyed on the call, not the state object, so another
    // club's queued move arriving mid-call leaves the picks alone.
    const callKey = pending?.decision ? `${pending.decision}:${pending.hitter_id}:${pending.swing_roll}:${options.map((o) => o.runner_id).join()}` : "";
    const [picked, setPicked] = useState<Set<string>>(() => new Set(options.map((o) => o.runner_id)));
    const [pickedFor, setPickedFor] = useState(callKey);
    if (callKey !== pickedFor) {
        setPickedFor(callKey);
        setPicked(new Set(options.map((o) => o.runner_id)));
    }

    const isSend = pending?.decision === "send";
    const isThrow = pending?.decision === "throw_at";
    const canSend = picked.size > 0 && blockedRunners(options, picked).length === 0;
    const submit = (action: LiveAction) => { onSubmit(action); onClose(); };
    const verb = pending?.throw_kind === "steal" ? "stealing" : "running";

    return (
        <RightPanel
            isOpen={isOpen && (isSend || isThrow)}
            onClose={onClose}
            title={isSend ? "Send runners" : "Pick your throw"}
            subtitle={isSend ? "Pick who tries for an extra base." : "Throw at one runner. The others are safe."}
        >
            {pending && isSend && (
                <div className="flex flex-col gap-3">
                    <p className="text-[12px] text-(--text-secondary)">The outfield throws on a runner who goes. {MULTI_RUNNER_NOTE}</p>
                    <RunnerMultiPicker options={options} picked={picked} onChange={setPicked} disabled={isSubmitting} />
                    <div className="flex flex-wrap gap-2">
                        <button type="button" disabled={!canSend || isSubmitting} onClick={() => submit({ side: pending.side, kind: "send", player_ids: [...picked] })} className={buttonClass("primary", "md")}>
                            Send
                        </button>
                        <button type="button" disabled={isSubmitting} onClick={() => submit({ side: pending.side, kind: "send", player_ids: [] })} className={buttonClass("secondary", "md")}>
                            Hold everyone
                        </button>
                    </div>
                </div>
            )}
            {pending && isThrow && (
                <div className="flex flex-col gap-3">
                    <p className="text-[12px] text-(--text-secondary)">{listNames(options.map((o) => o.runner))} are {verb}. The roll shown is what each one is safe on.</p>
                    {options.map((option) => (
                        <RunnerChoice
                            key={option.runner_id}
                            option={option}
                            isPicked={false}
                            disabled={isSubmitting}
                            onClick={() => submit({ side: pending.side, kind: "throw_at", player_id: option.runner_id })}
                        />
                    ))}
                </div>
            )}
        </RightPanel>
    );
}
