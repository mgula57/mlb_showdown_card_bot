/**
 * @fileoverview Manager preference — per-run, team-wide manager tendencies for the club a user
 * takes over. Mirrors `ManagerPreference` in `mlb_showdown_bot/core/simulation/models.py`: every
 * field is a 1–5 level, neutral at its `NEUTRAL_MANAGER` value, and a neutral profile is a no-op the engine skips.
 * Chosen in a sim setup form and never saved to the team, except in a league, where each seat keeps its manager's.
 */

import type { GameKind } from './gameRules';

export type ManagerPreference = {
    /** 1 = rarely runs, 5 = runs constantly. */
    steal_aggression: number;
    /** 1 = station to station, 5 = always taking the extra base. */
    baserunning_aggression: number;
    /** 1 = quick hook, 5 = slow hook. */
    bullpen_hook: number;
    /** 1 = closer in save situations only, 5 = closer earlier / in non-save spots. */
    closer_usage: number;
    /** Runs a starter can give up: 1 = out at the first trouble, 5 = pitches through it. */
    starter_leash: number;
    /** 1 = everyone takes his turn, 5 = the ace as often as he can go, on short rest. */
    ace_usage: number;
    /** 1 = runs the same whatever the score, 5 = only when it matters. */
    score_awareness: number;
    /** 1 = ignores hands, 5 = plays every matchup. */
    platoon_use: number;
    /** 1 = regulars play every day, 5 = rested often. */
    rest_regulars: number;
    /** 1 = sticks with his starters, 5 = goes to the bench. */
    bench_use: number;
    /** Bunts and intentional walks: 1 = hardly ever, 5 = often. */
    small_ball: number;
};

/** What the sim's manager does by default. Two habits start at 1: he has neither until he's given it. */
export const NEUTRAL_MANAGER: ManagerPreference = {
    steal_aggression: 3,
    baserunning_aggression: 3,
    bullpen_hook: 3,
    closer_usage: 3,
    starter_leash: 3,
    ace_usage: 3,
    score_awareness: 1,
    platoon_use: 1,
    rest_regulars: 3,
    bench_use: 3,
    small_ball: 3,
};

export function isNeutralManager(m: ManagerPreference): boolean {
    return (Object.keys(NEUTRAL_MANAGER) as (keyof ManagerPreference)[]).every(key => m[key] === NEUTRAL_MANAGER[key]);
}

/** Sent only when non-neutral, so a plain run carries nothing extra. */
export function managerPayload(m: ManagerPreference): ManagerPreference | undefined {
    return isNeutralManager(m) ? undefined : m;
}

/** Season sims, and single games the sim plays for both clubs. */
const SIM_MANAGED: GameKind[] = ['season', 'simulated'];

export type ManagerField = {
    key: keyof ManagerPreference;
    label: string;
    /** The kinds of game it changes anything in. Every kind when left out. */
    gameKinds?: GameKind[];
    /** The game rule it does nothing without, by its name in the rules editor. */
    needsRule?: string;
    options: { value: string; label: string }[];
};

/** The 1–5 options for each tendency, for a `FormDropdown`, by the part of the game they're about. */
export const MANAGER_SECTIONS: { title: string; fields: ManagerField[] }[] = [
    {
        title: 'Running',
        fields: [
            {
                key: 'steal_aggression',
                label: 'Steal aggression',
                options: [
                    { value: '1', label: 'Rarely runs' },
                    { value: '2', label: 'Conservative' },
                    { value: '3', label: 'Balanced' },
                    { value: '4', label: 'Aggressive' },
                    { value: '5', label: 'Always running' },
                ],
            },
            {
                key: 'baserunning_aggression',
                label: 'Extra-base aggression',
                options: [
                    { value: '1', label: 'Station to station' },
                    { value: '2', label: 'Conservative' },
                    { value: '3', label: 'Balanced' },
                    { value: '4', label: 'Aggressive' },
                    { value: '5', label: 'Takes every base' },
                ],
            },
            {
                key: 'score_awareness',
                label: 'Running by the score',
                options: [
                    { value: '1', label: 'Ignores the score' },
                    { value: '2', label: 'Eases off a little' },
                    { value: '3', label: 'Eases off in blowouts' },
                    { value: '4', label: 'Mostly close games' },
                    { value: '5', label: 'Only when it matters' },
                ],
            },
            {
                key: 'small_ball',
                label: 'Small ball',
                gameKinds: SIM_MANAGED,
                needsRule: 'Bunts and intentional walks',
                options: [
                    { value: '1', label: 'Hardly ever' },
                    { value: '2', label: 'Rarely' },
                    { value: '3', label: 'Balanced' },
                    { value: '4', label: 'Often' },
                    { value: '5', label: 'Any chance he gets' },
                ],
            },
        ],
    },
    {
        title: 'Pitching',
        fields: [
            {
                key: 'ace_usage',
                label: 'Ace usage',
                gameKinds: ['season'],
                options: [
                    { value: '1', label: 'Everyone takes his turn' },
                    { value: '2', label: 'Mostly in turn' },
                    { value: '3', label: 'Balanced' },
                    { value: '4', label: 'Skips the back end' },
                    { value: '5', label: 'Ace on short rest' },
                ],
            },
            {
                key: 'starter_leash',
                label: 'Starter leash',
                options: [
                    { value: '1', label: 'Out at first trouble' },
                    { value: '2', label: 'Short leash' },
                    { value: '3', label: 'Balanced' },
                    { value: '4', label: 'Long leash' },
                    { value: '5', label: 'Pitches through it' },
                ],
            },
            {
                key: 'bullpen_hook',
                label: 'Bullpen hook',
                options: [
                    { value: '1', label: 'Very quick hook' },
                    { value: '2', label: 'Quick hook' },
                    { value: '3', label: 'Balanced' },
                    { value: '4', label: 'Slow hook' },
                    { value: '5', label: 'Very slow hook' },
                ],
            },
            {
                key: 'closer_usage',
                label: 'Closer usage',
                options: [
                    { value: '1', label: 'Save situations only' },
                    { value: '2', label: 'Mostly saves' },
                    { value: '3', label: 'Balanced' },
                    { value: '4', label: 'High-leverage spots' },
                    { value: '5', label: "Whenever it's close" },
                ],
            },
        ],
    },
    {
        title: 'Lineup',
        fields: [
            {
                key: 'platoon_use',
                label: 'Platooning',
                gameKinds: ['season'],
                needsRule: 'Handedness',
                options: [
                    { value: '1', label: 'Ignores hands' },
                    { value: '2', label: 'Now and then' },
                    { value: '3', label: 'Some matchups' },
                    { value: '4', label: 'Most matchups' },
                    { value: '5', label: 'Every matchup' },
                ],
            },
            {
                key: 'rest_regulars',
                label: 'Resting regulars',
                gameKinds: ['season'],
                options: [
                    { value: '1', label: 'Plays them every day' },
                    { value: '2', label: 'Rarely' },
                    { value: '3', label: 'Balanced' },
                    { value: '4', label: 'Often' },
                    { value: '5', label: 'Very often' },
                ],
            },
            {
                key: 'bench_use',
                label: 'Bench use',
                gameKinds: SIM_MANAGED,
                needsRule: 'In-game substitutions',
                options: [
                    { value: '1', label: 'Sticks with starters' },
                    { value: '2', label: 'Rarely' },
                    { value: '3', label: 'Balanced' },
                    { value: '4', label: 'Often' },
                    { value: '5', label: 'First chance he gets' },
                ],
            },
        ],
    },
];

/** The sections with something to set in this kind of game. */
export function managerSectionsFor(gameKind: GameKind) {
    return MANAGER_SECTIONS
        .map(section => ({ ...section, fields: section.fields.filter(field => !field.gameKinds || field.gameKinds.includes(gameKind)) }))
        .filter(section => section.fields.length > 0);
}
