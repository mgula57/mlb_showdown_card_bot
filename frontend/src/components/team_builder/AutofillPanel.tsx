import { useState, useMemo } from 'react';
import { FaWandMagicSparkles, FaSpinner } from 'react-icons/fa6';
import { buttonClass } from '../shared/buttonStyles';

import type { AutofillStrategy, PtsDistribution, TeamDefenseBounds } from '../../api/userTeams';
import {
    AUTOFILL_PRESETS,
    PITCHING_STRATEGY_OPTIONS,
    HITTING_STRATEGY_OPTIONS,
    DEFENSE_STRATEGY_OPTIONS,
    CATCHER_DEFENSE_STRATEGY_OPTIONS,
    DEFAULT_PTS_DISTRIBUTION,
} from '../../api/userTeams';

import FormEnabler from '../customs/FormEnabler';
import { FIELD_LABEL_CLASS, CAPS_LABEL_CLASS, fieldClass } from '../shared/fieldStyles';
import { choiceClass } from '../shared/choiceStyles';
import { Modal } from '../shared/Modal';
import { InlineError } from '../shared/InlineError';
type BucketSizes = {
    offense: number;   // always 9
    rotation: number;  // num_starters
    bench: number;     // min_bench
    bullpen: number;   // min_bullpen
};

type BucketPts = Record<keyof PtsDistribution, number>;

type Props = {
    /** null when the team has no points cap — the user picks a one-off target instead. */
    ptsLimit: number | null;
    bucketSizes: BucketSizes;
    /** Points already spent per bucket from manual draft picks — acts as a floor for each slider. */
    existingPts: BucketPts;
    /** Number of players already on the roster. Non-zero enables the "replace existing" toggle. */
    existingPickCount: number;
    /** A challenge's own lineup defense minimums, shown as the floor of the Min fields. */
    challengeDefenseMins?: Partial<Record<DefenseGroup, number>>;
    onConfirm: (strategy: AutofillStrategy) => Promise<void>;
    onClose: () => void;
};

type DefenseGroup = 'if' | 'of';
type DefenseInputs = Record<DefenseGroup, { min: string; max: string }>;

const DEFENSE_GROUPS: { key: DefenseGroup; label: string; positions: string }[] = [
    { key: 'if', label: 'Infield', positions: '1B · 2B · 3B · SS' },
    { key: 'of', label: 'Outfield', positions: 'LF · CF · RF' },
];

/** Parses a defense bound field: blank means no bound. */
function parseBound(raw: string): number | null {
    const trimmed = raw.trim();
    if (trimmed === '') return null;
    const n = Number(trimmed);
    return Number.isInteger(n) ? n : null;
}

const ZERO_PTS: BucketPts = { offense: 0, rotation: 0, bullpen: 0, bench: 0 };

const BUCKET_LABELS: { key: keyof PtsDistribution; label: string }[] = [
    { key: 'offense', label: 'Lineup' },
    { key: 'rotation', label: 'Rotation' },
    { key: 'bullpen', label: 'Bullpen' },
    { key: 'bench', label: 'Bench' },
];

function distributionFromPts(pts: BucketPts, ptsLimit: number): PtsDistribution {
    const total = ptsLimit || 1;
    return {
        offense:  pts.offense  / total,
        rotation: pts.rotation / total,
        bullpen:  pts.bullpen  / total,
        bench:    pts.bench    / total,
    };
}

function defaultBucketPts(ptsLimit: number, dist: PtsDistribution, floors: BucketPts): BucketPts {
    return {
        offense:  Math.max(floors.offense,  Math.round(ptsLimit * dist.offense)),
        rotation: Math.max(floors.rotation, Math.round(ptsLimit * dist.rotation)),
        bullpen:  Math.max(floors.bullpen,  Math.round(ptsLimit * dist.bullpen)),
        bench:    Math.max(floors.bench,    Math.round(ptsLimit * dist.bench)),
    };
}

function StrategyPill({ label, active, onClick }: { label: string; active: boolean; onClick: () => void }) {
    return (
        <button
            type="button"
            onClick={onClick}
            className={choiceClass(active, 'sm')}
        >
            {label}
        </button>
    );
}

export function AutofillPanel({ ptsLimit, bucketSizes, existingPts, existingPickCount, challengeDefenseMins, onConfirm, onClose }: Props) {
    const hasCap = ptsLimit != null;

    // When "replace existing" is on the server wipes the roster first, so manual picks no
    // longer act as per-bucket floors — the whole budget is free to allocate.
    const [replaceExisting, setReplaceExisting] = useState(false);
    const floors = replaceExisting ? ZERO_PTS : existingPts;
    const totalFloors = floors.offense + floors.rotation + floors.bullpen + floors.bench;

    // When the team has no points cap, the user picks a one-off target budget first.
    const [customTarget, setCustomTarget] = useState<number>(Math.max(1000, totalFloors));
    const [targetConfirmed, setTargetConfirmed] = useState(hasCap);
    const effectiveLimit = hasCap ? ptsLimit : customTarget;

    const [bucketPts, setBucketPts] = useState<BucketPts>(
        () => defaultBucketPts(effectiveLimit, DEFAULT_PTS_DISTRIBUTION, floors)
    );
    const [activePreset, setActivePreset] = useState<string>('Balanced');
    const [pitchingStrategy, setPitchingStrategy] = useState<string | null>(null);
    const [hittingStrategy, setHittingStrategy] = useState<string | null>(null);
    const [defenseStrategy, setDefenseStrategy] = useState<string | null>(null);
    const [catcherDefenseStrategy, setCatcherDefenseStrategy] = useState<string | null>(null);
    const [defenseInputs, setDefenseInputs] = useState<DefenseInputs>(() => ({
        if: { min: challengeDefenseMins?.if != null ? String(challengeDefenseMins.if) : '', max: '' },
        of: { min: challengeDefenseMins?.of != null ? String(challengeDefenseMins.of) : '', max: '' },
    }));
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const totalAllocated = useMemo(
        () => bucketPts.offense + bucketPts.rotation + bucketPts.bullpen + bucketPts.bench,
        [bucketPts]
    );

    const overBudget = totalFloors > effectiveLimit;

    // Bounds actually sent: a Min under the challenge's own minimum is raised to it (the server
    // does the same), and a Max under the effective Min is an error the user has to fix.
    const { teamDefense, defenseError } = useMemo(() => {
        const bounds: TeamDefenseBounds = {};
        const errors: string[] = [];
        for (const { key, label } of DEFENSE_GROUPS) {
            const floor = challengeDefenseMins?.[key] ?? null;
            const rawMin = parseBound(defenseInputs[key].min);
            const min = floor != null ? Math.max(floor, rawMin ?? floor) : rawMin;
            const max = parseBound(defenseInputs[key].max);
            if (min != null) bounds[`min_team_defense_${key}`] = min;
            if (max != null) bounds[`max_team_defense_${key}`] = max;
            if (min != null && max != null && max < min) errors.push(`${label} max of ${max} is under the min of ${min}.`);
        }
        return { teamDefense: bounds, defenseError: errors.join(' ') || null };
    }, [defenseInputs, challengeDefenseMins]);

    function updateDefenseInput(group: DefenseGroup, bound: 'min' | 'max', value: string) {
        setDefenseInputs(prev => ({ ...prev, [group]: { ...prev[group], [bound]: value } }));
    }

    // Highest a bucket can go without pushing the total past effectiveLimit, given the other buckets' floors
    function bucketMax(key: keyof PtsDistribution): number {
        const otherFloorsTotal = totalFloors - floors[key];
        return Math.max(floors[key], effectiveLimit - otherFloorsTotal);
    }

    function applyPreset(label: string, dist: PtsDistribution) {
        setBucketPts(defaultBucketPts(effectiveLimit, dist, floors));
        setActivePreset(label);
    }

    function toggleReplaceExisting() {
        const next = !replaceExisting;
        setReplaceExisting(next);
        // Re-seed the sliders against the new floors (zero when wiping, manual-pick pts otherwise).
        const dist = AUTOFILL_PRESETS.find(p => p.label === activePreset)?.distribution ?? DEFAULT_PTS_DISTRIBUTION;
        setBucketPts(defaultBucketPts(effectiveLimit, dist, next ? ZERO_PTS : existingPts));
        if (activePreset === 'Custom') setActivePreset('Balanced');
    }

    function confirmTarget() {
        setBucketPts(defaultBucketPts(customTarget, DEFAULT_PTS_DISTRIBUTION, floors));
        setActivePreset('Balanced');
        setTargetConfirmed(true);
    }

    function updateBucket(changedKey: keyof PtsDistribution, rawNewPts: number) {
        setBucketPts(prev => {
            const newPts = Math.min(Math.max(rawNewPts, floors[changedKey]), bucketMax(changedKey));
            const otherKeys = (Object.keys(prev) as (keyof PtsDistribution)[]).filter(k => k !== changedKey);
            const remaining = effectiveLimit - newPts;
            const otherFloorsTotal = otherKeys.reduce((sum, k) => sum + floors[k], 0);
            // Points left to freely distribute among the other buckets, above their floors
            const distributable = Math.max(0, remaining - otherFloorsTotal);
            const otherAboveFloorTotal = otherKeys.reduce((sum, k) => sum + Math.max(0, prev[k] - floors[k]), 0);
            const updated = { ...prev, [changedKey]: newPts };
            const lastKey = otherKeys[otherKeys.length - 1];

            if (otherAboveFloorTotal === 0) {
                const share = Math.round(distributable / otherKeys.length / 10) * 10;
                otherKeys.forEach(k => { updated[k] = floors[k] + share; });
                updated[lastKey] = floors[lastKey] + (distributable - share * (otherKeys.length - 1));
            } else {
                let distributed = 0;
                for (const k of otherKeys.slice(0, -1)) {
                    const share = Math.round((prev[k] - floors[k]) / otherAboveFloorTotal * distributable / 10) * 10;
                    updated[k] = floors[k] + share;
                    distributed += share;
                }
                // Last bucket absorbs remainder — may not be a multiple of 10 but stays exact
                updated[lastKey] = floors[lastKey] + (distributable - distributed);
            }

            return updated;
        });
        setActivePreset('Custom');
    }

    async function handleConfirm() {
        setError(null);
        setLoading(true);
        try {
            await onConfirm({
                pts_distribution: distributionFromPts(bucketPts, effectiveLimit),
                pitching_strategy: pitchingStrategy,
                hitting_strategy: hittingStrategy,
                defense_strategy: defenseStrategy,
                catcher_defense_strategy: catcherDefenseStrategy,
                replace_existing: replaceExisting,
                team_defense: teamDefense,
                ...(hasCap ? {} : { pts_target: effectiveLimit }),
            });
            onClose();
        } catch (e: unknown) {
            setError(e instanceof Error ? e.message : 'Autofill failed');
        } finally {
            setLoading(false);
        }
    }

    const sliderStep = 10;

    const footer = (
        <>
                    {error && (
                        <div className="bg-(--red)/10 border border-(--red)/30 rounded-control px-3 py-2.5 space-y-2">
                            <div className="text-[12px] font-semibold text-(--red)">
                                Autofill couldn't complete
                            </div>
                            <p className="text-[11px] text-(--red) leading-snug">
                                {error}
                            </p>
                        </div>
                    )}
                    {!targetConfirmed ? (
                        <button
                            type="button"
                            onClick={confirmTarget}
                            disabled={customTarget < totalFloors}
                            className={buttonClass('primary', 'md', 'w-full py-2.5!')}
                        >
                            Continue
                        </button>
                    ) : (
                        <button
                            type="button"
                            onClick={handleConfirm}
                            disabled={loading || overBudget || totalAllocated > effectiveLimit || defenseError != null}
                            className={buttonClass('primary', 'md', 'w-full transform-gpu py-2.5!')}
                        >
                            {loading ? (
                                <span key="loading" className="flex items-center gap-2">
                                    <FaSpinner className="animate-spin" />
                                    Filling…
                                </span>
                            ) : (
                                <span key="idle" className="flex items-center gap-2">
                                    <FaWandMagicSparkles />
                                    Fill Roster
                                </span>
                            )}
                        </button>
                    )}
        </>
    );

    return (
        <Modal
            size="sm"
            onClose={onClose}
            title={
                <span className="flex items-center gap-1.5">
                    <FaWandMagicSparkles className="text-(--showdown-red) text-base" />
                    Autofill Roster
                </span>
            }
            subtitle={targetConfirmed
                ? `Budget: ${effectiveLimit.toLocaleString()} pts`
                : 'This team has no points cap — pick a target to autofill against'}
            footer={footer}
        >
                {existingPickCount > 0 && (
                    <div className="px-4 pt-3">
                        <FormEnabler
                            label="Replace existing roster"
                            description={replaceExisting
                                ? `All ${existingPickCount} current player${existingPickCount !== 1 ? 's' : ''} will be cleared and re-drafted.`
                                : `Currently keeping the ${existingPickCount} current player${existingPickCount !== 1 ? 's' : ''}, fill the rest.`}
                            isEnabled={replaceExisting}
                            onChange={toggleReplaceExisting}
                            className="w-full"
                        />
                    </div>
                )}

                {!targetConfirmed ? (
                    <div className="px-4 py-4 space-y-3">
                        <p className="text-[12px] text-(--text-secondary)">
                            Set a one-off points target for this autofill. It won't change the team's settings.
                        </p>
                        <div>
                            <label className={`${FIELD_LABEL_CLASS} mb-1`}>
                                Target Points
                            </label>
                            <input
                                type="number"
                                min={totalFloors}
                                step={50}
                                value={customTarget}
                                onChange={e => setCustomTarget(Math.max(0, Number(e.target.value)))}
                                className={fieldClass('md', 'w-full font-bold tabular-nums focus:outline-none')}
                            />
                            {totalFloors > 0 && (
                                <div className="text-[10px] text-(--text-tertiary) mt-1">
                                    {totalFloors.toLocaleString()} pts already drafted — target must be at least that much
                                </div>
                            )}
                        </div>
                    </div>
                ) : (
                <div className="px-4 py-3 space-y-4 max-h-[60vh] overflow-y-auto">
                    {/* Layer 1: Points Distribution */}
                    <section>
                        <div className={`mb-2 ${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>
                            Points Distribution
                        </div>

                        {/* Preset pills */}
                        <div className="flex flex-wrap gap-1.5 mb-3">
                            {AUTOFILL_PRESETS.map(p => (
                                <StrategyPill
                                    key={p.label}
                                    label={p.label}
                                    active={activePreset === p.label}
                                    onClick={() => applyPreset(p.label, p.distribution)}
                                />
                            ))}
                            <StrategyPill
                                label="Custom"
                                active={activePreset === 'Custom'}
                                onClick={() => {}}
                            />
                        </div>

                        {/* Sliders */}
                        <div className="space-y-3">
                            {BUCKET_LABELS.map(({ key, label }) => {
                                const pts = bucketPts[key];
                                const slots = bucketSizes[key];
                                const avg = slots > 0 ? Math.round(pts / slots) : 0;
                                const floor = floors[key];
                                return (
                                    <div key={key}>
                                        <div className="flex items-baseline justify-between mb-1">
                                            <span className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>
                                                {label}
                                            </span>
                                            <div className="flex items-baseline gap-2">
                                                <span className="text-[13px] font-bold tabular-nums text-(--text-primary)">
                                                    {pts.toLocaleString()} pts
                                                </span>
                                                <span className="text-[10px] text-(--text-tertiary)">
                                                    ~{avg}/player · {slots} slots
                                                </span>
                                            </div>
                                        </div>
                                        <input
                                            type="range"
                                            min={floor}
                                            max={bucketMax(key)}
                                            step={sliderStep}
                                            value={pts}
                                            onChange={e => updateBucket(key, Number(e.target.value))}
                                            className="w-full accent-(--showdown-red)"
                                        />
                                        {floor > 0 && (
                                            <div className="text-[10px] text-(--text-tertiary) mt-0.5">
                                                {floor.toLocaleString()} pts already drafted
                                            </div>
                                        )}
                                    </div>
                                );
                            })}
                        </div>

                        {/* Budget summary */}
                        <div className={[
                            'flex items-center justify-between mt-2 rounded-control px-3 py-1.5 text-[11px] font-semibold',
                            totalAllocated > effectiveLimit
                                ? 'bg-(--red)/10 text-(--red)'
                                : 'bg-(--background-secondary) text-(--text-secondary)',
                        ].join(' ')}>
                            <span>Total allocated</span>
                            <span>{totalAllocated.toLocaleString()} / {effectiveLimit.toLocaleString()} pts</span>
                        </div>
                        {overBudget && (
                            <p className="text-[11px] text-(--red) bg-(--red)/10 rounded-control px-3 py-2 mt-2">
                                Manually drafted picks already total {totalFloors.toLocaleString()} pts, over the {effectiveLimit.toLocaleString()} pt budget. {hasCap ? 'Raise the pts limit or remove picks before autofilling.' : 'Pick a higher target or remove picks before autofilling.'}
                            </p>
                        )}
                    </section>

                    {/* Layer 2: Pitching Strategy */}
                    <section>
                        <div className={`mb-2 ${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>
                            Pitching Focus
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                            {PITCHING_STRATEGY_OPTIONS.map(opt => (
                                <StrategyPill
                                    key={String(opt.value)}
                                    label={opt.label}
                                    active={pitchingStrategy === opt.value}
                                    onClick={() => setPitchingStrategy(opt.value)}
                                />
                            ))}
                        </div>
                    </section>

                    {/* Layer 3: Hitting Strategy */}
                    <section>
                        <div className={`mb-2 ${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>
                            Hitting Focus
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                            {HITTING_STRATEGY_OPTIONS.map(opt => (
                                <StrategyPill
                                    key={String(opt.value)}
                                    label={opt.label}
                                    active={hittingStrategy === opt.value}
                                    onClick={() => setHittingStrategy(opt.value)}
                                />
                            ))}
                        </div>
                    </section>

                    {/* Layer 4: Defense Strategy */}
                    <section>
                        <div className={`mb-2 ${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>
                            Defense Priority
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                            {DEFENSE_STRATEGY_OPTIONS.map(opt => (
                                <StrategyPill
                                    key={String(opt.value)}
                                    label={opt.label}
                                    active={defenseStrategy === opt.value}
                                    onClick={() => setDefenseStrategy(opt.value)}
                                />
                            ))}
                        </div>
                    </section>

                    {/* Layer 5: Catcher Defense Strategy */}
                    <section>
                        <div className={`mb-2 ${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>
                            Catcher Defense Priority
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                            {CATCHER_DEFENSE_STRATEGY_OPTIONS.map(opt => (
                                <StrategyPill
                                    key={String(opt.value)}
                                    label={opt.label}
                                    active={catcherDefenseStrategy === opt.value}
                                    onClick={() => setCatcherDefenseStrategy(opt.value)}
                                />
                            ))}
                        </div>
                    </section>

                    {/* Layer 6: Lineup defense bounds */}
                    <section>
                        <div className={`mb-1 ${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>
                            Lineup Defense
                        </div>
                        <p className="text-[11px] text-(--text-secondary) mb-2">
                            Total fielding of the starters in each group. Leave a field blank for no limit.
                        </p>
                        <div className="space-y-2">
                            {DEFENSE_GROUPS.map(({ key, label, positions }) => {
                                const floor = challengeDefenseMins?.[key];
                                return (
                                    <div key={key} className="flex items-center gap-2">
                                        <div className="w-24 shrink-0">
                                            <div className={`${CAPS_LABEL_CLASS} text-(--text-primary)`}>{label}</div>
                                            <div className="text-[10px] text-(--text-tertiary)">{positions}</div>
                                        </div>
                                        <input
                                            type="number"
                                            inputMode="numeric"
                                            aria-label={`${label} defense minimum`}
                                            placeholder="Min"
                                            min={floor ?? 0}
                                            step={1}
                                            value={defenseInputs[key].min}
                                            onChange={e => updateDefenseInput(key, 'min', e.target.value)}
                                            className={fieldClass('sm', 'w-full min-w-0 tabular-nums focus:outline-none')}
                                        />
                                        <span className="text-[11px] text-(--text-tertiary)">to</span>
                                        <input
                                            type="number"
                                            inputMode="numeric"
                                            aria-label={`${label} defense maximum`}
                                            placeholder="Max"
                                            min={0}
                                            step={1}
                                            value={defenseInputs[key].max}
                                            onChange={e => updateDefenseInput(key, 'max', e.target.value)}
                                            className={fieldClass('sm', 'w-full min-w-0 tabular-nums focus:outline-none')}
                                        />
                                    </div>
                                );
                            })}
                        </div>
                        {(challengeDefenseMins?.if != null || challengeDefenseMins?.of != null) && (
                            <div className="text-[10px] text-(--text-tertiary) mt-1.5">
                                This challenge requires {DEFENSE_GROUPS
                                    .filter(g => challengeDefenseMins?.[g.key] != null)
                                    .map(g => `${g.label.toLowerCase()} ${challengeDefenseMins?.[g.key]}+`)
                                    .join(' and ')}, so the Min can't go lower.
                            </div>
                        )}
                        {defenseError && <InlineError size="sm" className="mt-2">{defenseError}</InlineError>}
                    </section>

                </div>
                )}

        </Modal>
    );
}
