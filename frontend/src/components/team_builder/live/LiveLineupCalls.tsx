/**
 * @fileoverview A live game's lineup calls, as the tabletop plays them:
 *  - after the other club changes pitchers, the club at bat may pinch hit again, or let the batter hit
 *    (`answer_change`);
 *  - a club taking the field without a legal defense (after a pinch hitter or runner) sets one,
 *    starting from the sim's suggestion (`set_defense`).
 * The game waits on both (`LiveLineupCallPanel`). The same `DefenseEditor` queues a defensive change
 * from the Manager panel, which goes in when the club next takes the field or changes pitchers.
 */
import { useState } from "react";

import { LINEUP_SLOTS, type DefenseAssignment, type LiveAction, type LiveSideState, type PendingRoll } from "../../../api/liveGame";
import type { ShowdownBotCardAPIResponse } from "../../../api/showdownBotCard";
import { CardItemFromCard, CardItemSkeleton } from "../../cards/CardItem";
import { buttonClass } from "../../shared/buttonStyles";
import CustomSelect from "../../shared/CustomSelect";
import { EmptyState } from "../../shared/EmptyState";
import { InlineError } from "../../shared/InlineError";
import Plate from "../../shared/Plate";
import { RightPanel } from "../../shared/RightPanel";
import { BACKUP_INNING, defenseProblems } from "./liveGameState";

type CardMap = Record<string, ShowdownBotCardAPIResponse>;

/** Players to pick from, as cards. */
export function PlayerList({ ids, cardMap, onPick }: { ids: string[]; cardMap: CardMap; onPick: (id: string) => void }) {
    return (
        <div className="@container flex flex-col gap-2">
            {ids.map((id) => {
                const card = cardMap[id]?.card;
                return card
                    ? <CardItemFromCard key={id} card={card} className="w-full" onClick={() => onPick(id)} />
                    : <CardItemSkeleton key={id} className="w-full" />;
            })}
        </div>
    );
}

type EditorProps = {
    mine: LiveSideState;
    names: Record<string, string>;
    /** Where the rows start: the lineup as it stands, or the sim's suggestion. */
    initial: DefenseAssignment[];
    submitLabel: string;
    /** A queued change has to change something; a defense set to take the field can stand as suggested. */
    requireChange?: boolean;
    isSubmitting: boolean;
    onSubmit: (defense: DefenseAssignment[]) => void;
};

/** Each batting slot's player (its own, or a bench player coming in) and spot, checked as it's set. */
export function DefenseEditor({ mine, names, initial, submitLabel, requireChange = false, isSubmitting, onSubmit }: EditorProps) {
    const [rows, setRows] = useState(initial);
    const problems = defenseProblems(rows, mine, names);
    const backups = new Set(mine.backup_ids ?? []);
    const isChanged = rows.some((row, i) => row.player_id !== initial[i]?.player_id || row.position !== initial[i]?.position);
    const eligible = (id: string) => mine.eligible_positions?.[id] ?? [];

    const setPlayer = (index: number, playerId: string) => setRows(rows.map((row, i) => i !== index ? row : {
        ...row,
        player_id: playerId,
        position: eligible(playerId).includes(row.position) ? row.position : eligible(playerId)[0] ?? row.position,
    }));
    const setPosition = (index: number, position: string) =>
        setRows(rows.map((row, i) => (i === index ? { ...row, position: position as DefenseAssignment["position"] } : row)));

    return (
        <div className="flex flex-col gap-3">
            <div className="flex flex-col gap-1.5">
                {rows.map((row, index) => {
                    const takenElsewhere = new Set(rows.filter((_, i) => i !== index).map((r) => r.player_id));
                    const playerOptions = [
                        { value: row.for_player_id, label: names[row.for_player_id] ?? "Player" },
                        ...mine.bench_ids.filter((id) => !takenElsewhere.has(id)).map((id) => ({
                            value: id,
                            label: names[id] ?? "Player",
                            group: "Bench",
                            trailing: backups.has(id) ? <Plate size="sm" variant="outline">Backup</Plate> : undefined,
                        })),
                    ];
                    // Spots he can play, and the one he's at if he can't, so the field shows it
                    const slots = LINEUP_SLOTS.filter((slot) => eligible(row.player_id).includes(slot) || slot === row.position);
                    return (
                        <div key={row.for_player_id} className="flex items-center gap-2">
                            <span className="w-4 shrink-0 text-right text-[11px] tabular-nums text-(--text-tertiary)">{index + 1}</span>
                            <CustomSelect size="sm" className="min-w-0 flex-1" value={row.player_id} options={playerOptions} onChange={(id) => setPlayer(index, id)} disabled={isSubmitting} />
                            <CustomSelect size="sm" className="w-20 shrink-0" value={row.position} options={slots.map((slot) => ({ value: slot, label: slot }))} onChange={(slot) => setPosition(index, slot)} disabled={isSubmitting} />
                        </div>
                    );
                })}
            </div>
            {problems.length > 0 && (
                <div className="flex flex-col gap-1">
                    {problems.map((problem) => <InlineError key={problem}>{problem}</InlineError>)}
                </div>
            )}
            <div className="flex flex-wrap gap-2">
                <button
                    type="button"
                    disabled={problems.length > 0 || (requireChange && !isChanged) || isSubmitting}
                    onClick={() => onSubmit(rows)}
                    className={buttonClass("primary", "md")}
                >
                    {submitLabel}
                </button>
                {isChanged && (
                    <button type="button" disabled={isSubmitting} onClick={() => setRows(initial)} className={buttonClass("ghost", "md")}>
                        Reset
                    </button>
                )}
            </div>
        </div>
    );
}

type CallPanelProps = {
    pending: PendingRoll | null;
    mine: LiveSideState | null;
    names: Record<string, string>;
    cardMap: CardMap;
    pitcherName: string;
    isOpen: boolean;
    isSubmitting: boolean;
    onClose: () => void;
    onSubmit: (action: LiveAction) => void;
};

/** The lineup call the game waits on from this player: answer a pitching change, or set a legal defense. */
export function LiveLineupCallPanel({ pending, mine, names, cardMap, pitcherName, isOpen, isSubmitting, onClose, onSubmit }: CallPanelProps) {
    const isAnswer = pending?.decision === "answer_change";
    const isDefense = pending?.decision === "set_defense";
    const submit = (action: LiveAction) => { onSubmit(action); onClose(); };
    const batter = (pending?.hitter_id && names[pending.hitter_id]) || "The batter";
    const backups = new Set(mine?.backup_ids ?? []);
    const pinchHitters = (mine?.bench_ids ?? []).filter((id) => mine?.backups_can_pinch_hit || !backups.has(id));

    return (
        <RightPanel
            isOpen={isOpen && (isAnswer || isDefense)}
            onClose={onClose}
            title={isAnswer ? "Pitching change" : "Set your defense"}
            subtitle={isAnswer ? `${pitcherName} is coming in. Pinch hit for ${batter}, or let him hit.` : "Your lineup can't take the field as it stands."}
        >
            {pending && mine && isAnswer && (
                <div className="flex flex-col gap-3">
                    <button type="button" disabled={isSubmitting} onClick={() => submit({ side: pending.side, kind: "answer_change" })} className={buttonClass("secondary", "md", "self-start")}>
                        Let {batter} hit
                    </button>
                    {pinchHitters.length === 0
                        ? <EmptyState size="inline">No one on the bench can pinch hit now.</EmptyState>
                        : <PlayerList ids={pinchHitters} cardMap={cardMap} onPick={(id) => submit({ side: pending.side, kind: "answer_change", player_id: id })} />}
                </div>
            )}
            {pending && mine && isDefense && (
                <div className="flex flex-col gap-3">
                    <p className="text-[12px] text-(--text-secondary)">
                        {(pending.problems ?? []).join(" ")} This is the sim's fix; change anything you like.
                        {!mine.backups_can_field && (mine.backup_ids?.length ?? 0) > 0 && ` Backups can't take the field before the ${BACKUP_INNING}th.`}
                    </p>
                    <DefenseEditor
                        // A new call starts from its own suggestion
                        key={`${pending.side}:${mine.lineup_ids.join()}`}
                        mine={mine}
                        names={names}
                        initial={pending.suggested_defense ?? []}
                        submitLabel="Take the field"
                        isSubmitting={isSubmitting}
                        onSubmit={(defense) => submit({ side: pending.side, kind: "set_defense", defense })}
                    />
                </div>
            )}
        </RightPanel>
    );
}
