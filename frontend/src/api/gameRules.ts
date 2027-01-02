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
    /** A pitcher's V icon rerolls a hit or a walk. Needs `icons`. */
    pitcher_v: boolean;
    /** Who pays for a pitcher left in past his IP: a club a person manages, every club, or none. */
    fatigue: "managed" | "always" | "off";
    /** What the sim goes by to pull a starter who's giving up runs: the situation, or the runs alone. */
    starter_hook: "situation" | "runs";
    /** Who starts: strictly the next man up, or the best one who's rested. */
    rotation: "turn" | "rest";
    /** Control a pitcher loses for each inning past his IP. `rising` is 1, then 2 for each one after. */
    tired_control_loss: "one" | "rising" | "two" | "three";
    /** Runs, and walks, that each cost a pitcher 1 IP for the game. 0 is never. */
    runs_per_ip: number;
    walks_per_ip: number;
    /** Innings over the last `reliever_innings_days` days that sit a reliever. 0 is no limit. */
    reliever_innings_limit: number;
    reliever_innings_days: number;
    /** Days pitched in a row that sit a reliever. 0 is no limit. */
    reliever_days_in_a_row: number;
    /** Days a reliever sits after throwing more innings than his IP. 0 is none. */
    reliever_over_ip_rest: number;
    /** Whether a reliever who needs rest sits out, or can pitch at IP 0. */
    tired_relievers: "sit" | "pitch";
    /** How much recent innings count against a reliever when the sim picks who comes in. */
    reliever_fresh_arms: "off" | "standard" | "strong";
    /** How often the sim's runners steal. */
    steal_rate: "era" | "flat" | "cards";
    /** How many runners the sim sends for an extra base on one hit. */
    runners_sent: "one" | "all";
    /** The sim bunts and walks hitters on purpose late in close games. */
    bunts_and_walks: boolean;
    /** Every half-inning from the 10th starts with a runner on 2nd. */
    extra_inning_runner: "off" | "on" | "era";
    random_roll_adjustments: boolean;
    platoon_roll_adjustment: number;
    /** The sim pinch hits, pinch runs and brings in gloves late in close games. */
    sim_substitutions: boolean;
    /** The first inning a backup can take the field or pinch hit in. */
    backup_inning: number;
    /** How often a built team's regulars sit for the bench, as a percent of the usual. */
    bench_usage: number;
    /** A built team's regulars start as often as they really played. */
    real_playing_time: boolean;
};

export type RuleValue = GameRules[keyof GameRules];

/** The kinds of game a player sets rules for (`GameKind`): season sims, single games the sim plays
 *  (Faceoffs and MLB game sims), and live games. */
export type GameKind = "season" | "simulated" | "tabletop";

const GAME_KIND_LABELS: Record<GameKind, string> = {
    season: "season sims",
    simulated: "Faceoffs and game sims",
    tabletop: "live games",
};

/** The rules players choose, as a ruleset keeps them. Keyed by the catalog's `key`s. */
export type RuleChoices = Record<string, RuleValue>;

/** The groups an editor shows the rules in (`RuleSection`). */
export type RuleSectionKey = "cards" | "pitching" | "bases" | "substitutions" | "rotation" | "bullpen_rest" | "days_off" | "managing" | "dice";

/** What an editor puts a section under (`RulePart`): one game's rules, what carries between games, and
 *  how the sim manages and rolls. */
export type RulePart = { key: "in_game" | "between_games" | "sim_only"; label: string };

export type RuleSection = { key: RuleSectionKey; label: string; part: RulePart; rules: RuleDescriptor[] };

/** A rule players choose, as the editor shows it (`RuleDescriptor`). The catalog comes sorted by
 *  section. */
export type RuleDescriptor = {
    key: string;
    section: Omit<RuleSection, "rules">;
    label: string;
    description: string;
    /** What it does in a few words, for a tile showing its value. */
    summary: string;
    /** `toggle` is on/off; `choice` picks one of `options`. */
    kind: "toggle" | "choice";
    options: { value: RuleValue; label: string; game_kinds: GameKind[] }[];
    /** The kinds of game it's chosen for; the others play their own default. */
    game_kinds: GameKind[];
    /** What each kind of game gets when nobody chose. */
    defaults: Partial<Record<GameKind, RuleValue>>;
    /** The one a saved ruleset, which covers every kind, starts from. */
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

/** A rule's value in `choices`, or its default when it has none or one that isn't offered here: a saved
 *  ruleset covers every kind of game, and some options are only for one (`rulesForKinds`). */
export function chosenRuleValue(rule: RuleDescriptor, choices: RuleChoices): RuleValue {
    const value = choices[rule.key] ?? rule.default;
    return rule.kind === "toggle" || rule.options.some((option) => option.value === value) ? value : rule.default;
}

export const isRuleChanged = (rule: RuleDescriptor, choices: RuleChoices): boolean => chosenRuleValue(rule, choices) !== rule.default;

/** The keys in `choices` that differ from their default. */
export const changedRuleKeys = (catalog: RuleDescriptor[], choices: RuleChoices): string[] =>
    catalog.filter((rule) => isRuleChanged(rule, choices)).map((rule) => rule.key);

/** The catalog's rules grouped by section, in the catalog's order. */
export function rulesBySection(catalog: RuleDescriptor[]): RuleSection[] {
    const sections: RuleSection[] = [];
    for (const rule of catalog) {
        const last = sections[sections.length - 1];
        if (last?.key === rule.section.key) last.rules.push(rule);
        else sections.push({ ...rule.section, rules: [rule] });
    }
    return sections;
}

/** The catalog's sections by the part they're in. */
export function sectionsByPart(catalog: RuleDescriptor[]): { part: RulePart; sections: RuleSection[] }[] {
    const parts: { part: RulePart; sections: RuleSection[] }[] = [];
    for (const section of rulesBySection(catalog)) {
        const last = parts[parts.length - 1];
        if (last?.part.key === section.part.key) last.sections.push(section);
        else parts.push({ part: section.part, sections: [section] });
    }
    return parts;
}

/** The rules chosen for any of `gameKinds`, with only the options those games offer. */
export function rulesForKinds(catalog: RuleDescriptor[], gameKinds: GameKind[]): RuleDescriptor[] {
    return catalog.flatMap((rule) => {
        const kinds = gameKinds.filter((kind) => rule.game_kinds.includes(kind));
        if (kinds.length === 0) return [];
        return [{
            ...rule,
            options: rule.options.filter((option) => option.game_kinds.some((kind) => kinds.includes(kind))),
            default: kinds.includes("tabletop") ? rule.default : rule.defaults[kinds[0]] ?? rule.default,
        }];
    });
}

/** The rules a league chooses: a season's, with fatigue on by default. Matches `GameRules.league()`. */
export const leagueRuleCatalog = (catalog: RuleDescriptor[]): RuleDescriptor[] =>
    rulesForKinds(catalog, ["season"]).map((rule) => (rule.key === "fatigue" ? { ...rule, default: "always" } : rule));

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
