/**
 * @fileoverview Game rules: what a game allows, and the ruleset a user saves for their own games.
 * Mirrors `core/simulation/rules.py` (`GameRules`) and the `/rulesets` routes in
 * `mlb_showdown_bot/api/game_rules.py`, so field names are snake_case.
 *
 * The editor draws itself from the server's catalog, so a rule added there shows up here with no
 * UI change.
 */
import { authHeaders, request } from "./http";

/** What a game allows (`GameRules`). Sent as a partial over the tabletop's rules; every field comes
 *  back filled in. */
export type GameRules = {
    /** The cards' icons are in play. */
    icons: boolean;
    /** Who pays for a pitcher left in past his IP: a club a person manages, every club, or none. */
    fatigue: "managed" | "always" | "off";
    /** What the sim goes by to pull a starter who's giving up runs: the situation, or the runs alone. */
    starter_hook: "situation" | "runs";
    random_roll_adjustments: boolean;
    platoon_roll_adjustment: number;
    /** The first inning a backup can take the field or pinch hit in. */
    backup_inning: number;
    /** How often a built team's regulars sit for the bench, as a percent of the usual. */
    bench_usage: number;
    /** A built team's regulars start as often as they really played. */
    real_playing_time: boolean;
};

export type RuleValue = GameRules[keyof GameRules];

/** The kinds of game a player sets rules for (`GameKind`): season sims, and live games and
 *  Faceoffs, whose dice are shown. */
export type GameKind = "season" | "tabletop";

const GAME_KIND_LABELS: Record<GameKind, string> = {
    season: "season sims",
    tabletop: "live games and Faceoffs",
};

/** The rules players choose, as a ruleset keeps them. Keyed by the catalog's `key`s. */
export type RuleChoices = Record<string, RuleValue>;

/** The groups an editor shows the rules in (`RuleSection`). */
export type RuleSectionKey = "cards" | "pitching" | "dice" | "substitutions";

/** A rule players choose, as the editor shows it (`RuleDescriptor`). The catalog comes sorted by
 *  section. */
export type RuleDescriptor = {
    key: string;
    section: { key: RuleSectionKey; label: string };
    label: string;
    description: string;
    /** What it does in a few words, for a tile showing its value. */
    summary: string;
    /** `toggle` is on/off; `choice` picks one of `options`. */
    kind: "toggle" | "choice";
    options: { value: RuleValue; label: string }[];
    /** The kinds of game it's chosen for; the others play their own default. */
    game_kinds: GameKind[];
    /** What a game gets when nobody chose. */
    default: RuleValue;
};

/** A saved ruleset. Each user has one today, the one their new games start from. It holds every
 *  rule, for every kind of game; each game takes the ones for its kind. */
export type Ruleset = {
    id: string;
    name: string;
    description: string | null;
    rules: RuleChoices;
    is_default: boolean;
    created_at: string;
    updated_at: string;
};

/** Every rule's default, from the catalog. */
export const defaultChoices = (catalog: RuleDescriptor[]): RuleChoices =>
    Object.fromEntries(catalog.map((rule) => [rule.key, rule.default]));

/** The keys in `choices` that differ from their default. */
export const changedRuleKeys = (catalog: RuleDescriptor[], choices: RuleChoices): string[] =>
    catalog.filter((rule) => choices[rule.key] !== rule.default).map((rule) => rule.key);

/** The catalog's rules grouped by section, in the catalog's order. */
export function rulesBySection(catalog: RuleDescriptor[]): { key: RuleSectionKey; label: string; rules: RuleDescriptor[] }[] {
    const sections: { key: RuleSectionKey; label: string; rules: RuleDescriptor[] }[] = [];
    for (const rule of catalog) {
        const last = sections[sections.length - 1];
        if (last?.key === rule.section.key) last.rules.push(rule);
        else sections.push({ ...rule.section, rules: [rule] });
    }
    return sections;
}

/** The rules chosen for one kind of game. */
export const rulesForKind = (catalog: RuleDescriptor[], gameKind: GameKind): RuleDescriptor[] =>
    catalog.filter((rule) => rule.game_kinds.includes(gameKind));

/** The rules a league chooses: a season's, except that the sim runs every club, so fatigue is on for all of
 *  them or off. Matches `GameRules.league()`. */
export const leagueRuleCatalog = (catalog: RuleDescriptor[]): RuleDescriptor[] =>
    rulesForKind(catalog, "season").map((rule) => (rule.key === "fatigue"
        ? { ...rule, default: "always", options: rule.options.filter((option) => option.value !== "managed") }
        : rule));

/** "season sims only" for a rule some kinds of game don't use; null when every kind does. */
export function ruleScopeLabel(rule: RuleDescriptor): string | null {
    const allKinds = Object.keys(GAME_KIND_LABELS) as GameKind[];
    if (allKinds.every((kind) => rule.game_kinds.includes(kind))) return null;
    return `${rule.game_kinds.map((kind) => GAME_KIND_LABELS[kind]).join(" and ")} only`;
}

/** How a rule's value reads ("On", "Every club", "7th"). */
export function ruleValueLabel(rule: RuleDescriptor, value: RuleValue): string {
    if (rule.kind === "toggle") return value ? "On" : "Off";
    return rule.options.find((option) => option.value === value)?.label ?? String(value);
}

let catalogRequest: Promise<RuleDescriptor[]> | null = null;

/** The rules players choose. Fetched once per session. */
export function fetchRuleCatalog(): Promise<RuleDescriptor[]> {
    catalogRequest ??= request<{ rules: RuleDescriptor[] }>("/rulesets/catalog", {}, "Failed to load the game rules")
        .then(({ rules }) => rules)
        .catch((err) => {
            catalogRequest = null;
            throw err;
        });
    return catalogRequest;
}

/** The user's saved ruleset, or null while they've never saved one. */
export async function fetchMyRuleset(token: string): Promise<Ruleset | null> {
    return (await request<{ ruleset: Ruleset | null }>("/rulesets/mine", { headers: authHeaders(token) }, "Failed to load your game rules")).ruleset;
}

export async function saveMyRuleset(rules: RuleChoices, token: string): Promise<Ruleset> {
    const { ruleset } = await request<{ ruleset: Ruleset }>("/rulesets/mine", {
        method: "PUT",
        headers: { "Content-Type": "application/json", ...authHeaders(token) },
        body: JSON.stringify({ rules }),
    }, "Failed to save your game rules");
    return ruleset;
}

/** Back to the stock rules. */
export async function resetMyRuleset(token: string): Promise<void> {
    await request("/rulesets/mine", { method: "DELETE", headers: authHeaders(token) }, "Failed to reset your game rules");
}
