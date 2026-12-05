/**
 * @fileoverview The Manager panel: a live game's club moves, in a `RightPanel` so the board stays
 * in view. Autopilot, how the pitcher is holding up, what's queued and what the other club has
 * announced sit on top; under them, tabs for a pitching change (a reliever), a pinch hitter (a bench
 * player and the batter he hits for), and while at bat a pinch runner and a steal, a defensive
 * change, and calls (an intentional walk on this club's pitch, a sacrifice bunt, icons for the next
 * roll). Picking queues the move; it takes effect at the next point it can (see
 * `core/simulation/live_game.py`). A walk is the exception: it's this club's pitch turn, so it plays
 * at once.
 */
import { useState } from "react";
import { FaRobot } from "react-icons/fa6";

import type { IconCode, LiveAction, LiveSide, LiveSideState, PendingRoll } from "../../../api/liveGame";
import type { ShowdownBotCardAPIResponse } from "../../../api/showdownBotCard";
import { buttonClass } from "../../shared/buttonStyles";
import { choiceClass } from "../../shared/choiceStyles";
import { EmptyState } from "../../shared/EmptyState";
import { CAPS_LABEL_CLASS } from "../../shared/fieldStyles";
import { RightPanel } from "../../shared/RightPanel";
import { Tabs } from "../../shared/Tabs";
import { BACKUP_INNING, backupNote, currentDefense, describeQueued, iconsLeftLabel } from "./liveGameState";
import { RollIconPicker } from "./LiveIconCalls";
import { DefenseEditor, PlayerList } from "./LiveLineupCalls";
import { StealPicker } from "./LiveRunnerCalls";
import type { SubPickerMode } from "./LiveTurnControls";

const MODE_TABS: { id: SubPickerMode; label: string; shortLabel?: string; isAtBatOnly?: boolean }[] = [
    { id: "pitcher", label: "Pitching change", shortLabel: "Pitcher" },
    { id: "pinch", label: "Pinch hit" },
    { id: "run", label: "Pinch run", isAtBatOnly: true },
    { id: "steal", label: "Steal", isAtBatOnly: true },
    { id: "defense", label: "Defense" },
    { id: "calls", label: "Calls" },
];

const SUBTITLE: Record<SubPickerMode, string> = {
    pitcher: "",
    pinch: "He bats when that spot comes up.",
    run: "He goes in before the next pitch.",
    steal: "Runners go on the next pitch.",
    defense: "Goes in when you next take the field or change pitchers.",
    calls: "Walks, bunts and icons.",
};

type Props = {
    /** Null keeps the panel closed. */
    mode: SubPickerMode | null;
    onModeChange: (mode: SubPickerMode) => void;
    side: LiveSide;
    mine: LiveSideState;
    /** The other club, for the moves it has announced. */
    theirs: LiveSideState;
    names: Record<string, string>;
    cardMap: Record<string, ShowdownBotCardAPIResponse>;
    /** This club is in the field, so its pitcher's fatigue is worth a note. */
    isFielding: boolean;
    isSubmitting: boolean;
    /** The turn the game waits on, for the calls this club can make on it. */
    pending: PendingRoll | null;
    /** Icons to call with this club's next roll, and setting them. */
    armedIcons: IconCode[];
    onArmIcons: (icons: IconCode[]) => void;
    onPick: (action: LiveAction) => void;
    onToggleAutopilot: (enabled: boolean) => void;
    onClose: () => void;
};

/** The batter a pinch hitter goes in for by default: the one due up, unless he's already at the
 *  plate, in which case the one after him. */
function defaultTarget(mine: LiveSideState): string | undefined {
    if (mine.at_bat_id !== mine.due_up_id) return mine.due_up_id;
    const index = mine.lineup_ids.indexOf(mine.due_up_id);
    return mine.lineup_ids[(index + 1) % mine.lineup_ids.length];
}

/** Pick one name from a row of them. */
function NamePicker({ label, ids, value, names, isDisabled, onPick }: {
    label: string; ids: string[]; value?: string; names: Record<string, string>;
    isDisabled?: (id: string) => string | undefined; onPick: (id: string) => void;
}) {
    return (
        <div className="flex flex-col gap-2">
            <span className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>{label}</span>
            <div className="flex flex-wrap gap-1.5">
                {ids.map((id) => {
                    const why = isDisabled?.(id);
                    return (
                        <button key={id} type="button" disabled={!!why} title={why} onClick={() => onPick(id)} className={choiceClass(id === value, "sm")}>
                            {names[id] ?? "Player"}
                        </button>
                    );
                })}
            </div>
        </div>
    );
}

export default function LiveSubPanel({ mode, onModeChange, side, mine, theirs, names, cardMap, isFielding, isSubmitting, pending, armedIcons, onArmIcons, onPick, onToggleAutopilot, onClose }: Props) {
    const [target, setTarget] = useState<string | undefined>(undefined);
    const [runFor, setRunFor] = useState<string | undefined>(undefined);
    const queued = new Set(mine.queued.flatMap((action) => [action.player_id, ...(action.defense ?? []).filter((a) => a.player_id !== a.for_player_id).map((a) => a.player_id)]));
    const unbatted = new Set(mine.unbatted_ids ?? []);
    const canBatFor = (id: string) => mine.lineup_ids.includes(id) && id !== mine.at_bat_id && !unbatted.has(id);
    const forId = target && canBatFor(target) ? target : [defaultTarget(mine)].find((id) => id && canBatFor(id));
    const runners = mine.runner_ids ?? [];
    const runnerId = runFor && runners.includes(runFor) ? runFor : runners[runners.length - 1];

    const close = () => { setTarget(undefined); setRunFor(undefined); onClose(); };
    const pick = (action: LiveAction) => { onPick(action); close(); };

    const relievers = mine.available_reliever_ids.filter((id) => !queued.has(id));
    const stealOptions = mine.steal_options ?? [];
    const bench = mine.bench_ids.filter((id) => !queued.has(id));
    const backups = new Set(mine.backup_ids ?? []);
    const pinchHitters = bench.filter((id) => mine.backups_can_pinch_hit || !backups.has(id));
    const waitingBackups = bench.length - pinchHitters.length;
    const tabs = MODE_TABS.filter((tab) => !tab.isAtBatOnly || !isFielding);
    const announced = theirs.queued.filter((action) => action.kind === "pinch_hit" || action.kind === "pinch_run");
    const pitcherName = names[mine.pitcher_id] ?? "Your pitcher";
    const isMyRoll = !!pending?.roll && pending.side === side && !mine.autopilot;
    const canWalk = isMyRoll && pending?.roll === "pitch";
    const rollIcons = isMyRoll ? pending?.icon_options ?? [] : [];
    const iconsLeft = Object.entries(mine.icons_left ?? {});
    const hasBuntOrSteal = mine.queued.some((action) => action.kind === "bunt" || action.kind === "steal");
    const batter = names[theirs.due_up_id] ?? "the batter";
    const fatigueNote = isFielding && (mine.pitcher_fatigue > 0
        ? `${pitcherName} is tired: −${mine.pitcher_fatigue} on every pitch`
        : mine.pitcher_is_tired ? `${pitcherName} is tiring` : null);

    return (
        <RightPanel
            isOpen={mode !== null}
            onClose={close}
            title="Manager"
            subtitle={mode && mode !== "pitcher" ? SUBTITLE[mode] : `Replaces ${pitcherName} before your next pitch.`}
        >
            <div className="flex flex-col gap-4">
                <div className="flex flex-col gap-2">
                    <button
                        type="button"
                        onClick={() => onToggleAutopilot(!mine.autopilot)}
                        disabled={isSubmitting}
                        aria-pressed={mine.autopilot}
                        title="Let the sim's manager roll and decide for your club until you switch it off"
                        className={choiceClass(mine.autopilot, "sm", "self-start")}
                    >
                        <FaRobot /> Autopilot {mine.autopilot ? "on" : "off"}
                    </button>
                    {fatigueNote && <p className="text-[12px] text-(--text-secondary)">{fatigueNote}</p>}
                    {mine.queued.length > 0 && (
                        <ul className="space-y-0.5 text-[12px] text-(--text-secondary)">
                            {mine.queued.map((action, i) => <li key={i}>Up next: {describeQueued(action, names)}</li>)}
                        </ul>
                    )}
                    {announced.length > 0 && (
                        <ul className="space-y-0.5 text-[12px] text-(--text-secondary)">
                            {announced.map((action, i) => <li key={i}>They've announced: {describeQueued(action, names)}</li>)}
                        </ul>
                    )}
                </div>

                {mode && <Tabs tabs={tabs} value={mode} onChange={onModeChange} fullWidth size="sm" />}

                {mode === "steal" && (
                    mine.queued.some((action) => action.kind === "steal")
                        ? <EmptyState size="inline">The steal is on for the next pitch.</EmptyState>
                        : stealOptions.length === 0
                            ? <EmptyState size="inline">No one can steal right now. Runners can go on 1st or 2nd while the other club is about to pitch.</EmptyState>
                            // Keyed on the runners, so a new set of them starts from the lead runner again
                            : <StealPicker
                                key={stealOptions.map((o) => o.runner_id).join()}
                                side={side}
                                options={stealOptions}
                                sbRunnerIds={new Set(stealOptions.filter((o) => mine.icons_left?.[o.runner_id]?.includes("SB")).map((o) => o.runner_id))}
                                isSubmitting={isSubmitting}
                                onPick={pick}
                            />
                )}

                {mode === "pitcher" && (
                    relievers.length === 0
                        ? <EmptyState size="inline">No one left in the bullpen.</EmptyState>
                        : <PlayerList ids={relievers} cardMap={cardMap} onPick={(id) => pick({ side, kind: "pitching_change", player_id: id })} />
                )}
                {mode === "pinch" && (
                    <div className="flex flex-col gap-4">
                        <NamePicker
                            label="Bat for"
                            ids={mine.lineup_ids}
                            value={forId}
                            names={names}
                            isDisabled={(id) => id === mine.at_bat_id ? "He's at the plate" : unbatted.has(id) ? "A starter bats once before anyone hits for him" : undefined}
                            onPick={setTarget}
                        />
                        {unbatted.size > 0 && <p className="text-[12px] text-(--text-tertiary)">A starter has to bat once before anyone hits for him.</p>}
                        {waitingBackups > 0 && <p className="text-[12px] text-(--text-tertiary)">{backupNote(waitingBackups, "pinch hit", `the ${BACKUP_INNING}th (the bottom of the 6th at home)`)}</p>}
                        {pinchHitters.length === 0
                            ? <EmptyState size="inline">No one on the bench can pinch hit now.</EmptyState>
                            : <PlayerList ids={pinchHitters} cardMap={cardMap} onPick={(id) => forId && pick({ side, kind: "pinch_hit", player_id: id, for_player_id: forId })} />}
                    </div>
                )}
                {mode === "run" && (
                    runners.length === 0
                        ? <EmptyState size="inline">No one to run for. A pinch runner goes in for a runner on base while the other club is about to pitch.</EmptyState>
                        : (
                            <div className="flex flex-col gap-4">
                                <NamePicker
                                    label="Run for"
                                    ids={runners}
                                    value={runnerId}
                                    names={names}
                                    isDisabled={(id) => mine.queued.some((a) => a.kind === "pinch_run" && a.for_player_id === id) ? "A pinch runner is already set for him" : undefined}
                                    onPick={setRunFor}
                                />
                                {bench.length === 0
                                    ? <EmptyState size="inline">No one left on the bench.</EmptyState>
                                    : <PlayerList ids={bench} cardMap={cardMap} onPick={(id) => runnerId && pick({ side, kind: "pinch_run", player_id: id, for_player_id: runnerId })} />}
                            </div>
                        )
                )}
                {mode === "calls" && (
                    <div className="flex flex-col gap-4">
                        {canWalk && (
                            <div className="flex flex-col gap-2">
                                <p className="text-[12px] text-(--text-secondary)">Put {batter} on 1st instead of pitching to him. Runners move up only if forced.</p>
                                <button type="button" disabled={isSubmitting} onClick={() => pick({ side, kind: "intentional_walk" })} className={buttonClass("secondary", "md", "self-start")}>
                                    Walk {batter}
                                </button>
                            </div>
                        )}
                        {mine.can_bunt && (
                            <div className="flex flex-col gap-2">
                                <p className="text-[12px] text-(--text-secondary)">
                                    No pitch: the swing is read off the pitcher's chart. On a PU he pops out and the runners hold; on anything else he's out and every runner moves up. A walk calls it off.
                                </p>
                                <button type="button" disabled={isSubmitting || hasBuntOrSteal} onClick={() => pick({ side, kind: "bunt" })} className={buttonClass("secondary", "md", "self-start")}>
                                    {mine.queued.some((action) => action.kind === "bunt") ? "Bunt is on" : "Sacrifice bunt"}
                                </button>
                            </div>
                        )}
                        {rollIcons.length > 0 && <RollIconPicker options={rollIcons} armed={armedIcons} onChange={onArmIcons} />}
                        {iconsLeft.length > 0 && (
                            <div className="flex flex-col gap-1">
                                <span className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>Icons left</span>
                                <ul className="space-y-0.5 text-[12px] text-(--text-secondary)">
                                    {iconsLeft.map(([id, icons]) => <li key={id}>{names[id] ?? "Player"}: {iconsLeftLabel(icons)}</li>)}
                                </ul>
                            </div>
                        )}
                        {!canWalk && !mine.can_bunt && rollIcons.length === 0 && iconsLeft.length === 0 && (
                            <EmptyState size="inline">No calls right now. Walk a batter on your pitch, or bunt with runners on and nobody on 3rd while the other club is about to pitch.</EmptyState>
                        )}
                    </div>
                )}
                {mode === "defense" && (
                    mine.queued.some((action) => action.kind === "defense")
                        ? <EmptyState size="inline">Your defensive change goes in when you next take the field or change pitchers.</EmptyState>
                        : (
                            <div className="flex flex-col gap-3">
                                {!mine.backups_can_field && backups.size > 0 && (
                                    <p className="text-[12px] text-(--text-tertiary)">{backupNote(backups.size, "take the field", `the ${BACKUP_INNING}th`)}</p>
                                )}
                                <DefenseEditor
                                    // Starts again from the lineup whenever it changes
                                    key={`${mine.lineup_ids.join()}:${Object.values(mine.positions ?? {}).join()}`}
                                    mine={{ ...mine, bench_ids: bench }}
                                    names={names}
                                    initial={currentDefense(mine)}
                                    submitLabel="Make the change"
                                    requireChange
                                    isSubmitting={isSubmitting}
                                    onSubmit={(defense) => pick({ side, kind: "defense", defense })}
                                />
                            </div>
                        )
                )}
            </div>
        </RightPanel>
    );
}
