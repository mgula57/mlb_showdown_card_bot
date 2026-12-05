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
    random_roll_adjustments: boolean;
    platoon_roll_adjustment: number;
    /** The first inning a backup can take the field or pinch hit in. */
    backup_inning: number;
};

export type RuleValue = GameRules[keyof GameRules];

/** The rules players choose, as a ruleset keeps them. Keyed by the catalog's `key`s. */
export type RuleChoices = Record<string, RuleValue>;

/** A rule players choose, as the editor shows it (`RuleDescriptor`). */
export type RuleDescriptor = {
    key: string;
    label: string;
    description: string;
    /** `toggle` is on/off; `choice` picks one of `options`. */
    kind: "toggle" | "choice";
    options: { value: RuleValue; label: string }[];
    /** What a game gets when nobody chose. */
    default: RuleValue;
};

/** A saved ruleset. Each user has one today, the one their new games start from. */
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
