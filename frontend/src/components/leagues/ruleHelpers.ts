import { LEAGUE_AWARDS, leagueGameRules, type League, type LeagueRuleUpdate, type LeagueRulesSnapshot, type LeagueSeason, type LeagueVisibility, type LeaguePoolSource, type LeagueSettings } from '../../api/leagues';
import { chosenRuleValue, ruleValueLabel, type RuleDescriptor, type RulePart } from '../../api/gameRules';
import { cleanPlayerFilters } from '../../domain/playerFilters';
import { setHasIcons, setOptionsForSource } from '../../domain/teamSets';
import type { ReleaseEditionOption } from '../../hooks/useReleaseEditionOptions';
import { showdownSets } from '../../functions/showdownSets';
import { playerRestrictionsLabel } from '../team_builder/sim/challengeLabels';
import { CARD_TEAM_LIMIT_LABEL, LEAGUE_AWARD_LABEL, POOL_SOURCE_LABEL, TEAM_OVERLAP_LABEL, isDraftLeague, isMlbScheduleLeague, leagueAwards, leaguePoolSources, setName } from './leagueUi';

export const LINEUP_SPOTS = 9;
/** The real schedule has a place for exactly one team per club. */
export const MLB_TEAMS = 30;

export const leagueRulesOf = ({ settings, showdown_set, edition_ids }: League): LeagueRulesSnapshot => ({ settings, showdown_set, edition_ids });

/** The league as a season plays it, by the copy of the rules that season started with. */
export const leagueInSeason = (league: League, season: Pick<LeagueSeason, 'rules'>): League => ({ ...league, ...season.rules });

/** The Showdown sets each of a league's card sources uses. Only WOTC mixes them, and Bot cards share the releases'. Falls
 *  back to a set the source has, since WOTC never made every set Bot has. */
export function leagueSetsBySource({ settings, showdown_set: showdownSet }: Pick<LeagueRulesSnapshot, 'settings' | 'showdown_set'>): Partial<Record<LeaguePoolSource, string[]>> {
    const sources = leaguePoolSources(settings);
    return Object.fromEntries(sources.map(source => {
        if (source === 'WOTC' && settings.wotc_sets?.length) return [source, settings.wotc_sets];
        const options = setOptionsForSource(source);
        return [source, [source === 'RELEASE' || options.includes(showdownSet) ? showdownSet : options[0]]];
    }));
}

/** Every set a league's cards are from, in site order. */
export function leagueSets(rules: Pick<LeagueRulesSnapshot, 'settings' | 'showdown_set'>): string[] {
    const sets = Object.values(leagueSetsBySource(rules)).flat();
    return showdownSets.map(set => set.value).filter(set => sets.includes(set));
}

/** What the API needs to save a league's card pool, with its other settings. */
export function cardPoolPayload(rules: LeagueRulesSnapshot, settings: Partial<LeagueSettings> = rules.settings) {
    const { BOT: botSets, WOTC: wotcSets, RELEASE: releaseSets } = leagueSetsBySource(rules);
    return {
        settings: { ...settings, wotc_sets: wotcSets ?? [] },
        ...(releaseSets ? { edition_ids: rules.edition_ids } : { showdown_set: botSets?.[0] ?? wotcSets?.at(-1) }),
    };
}

/** "Bot", or "Bot + WOTC". */
export const poolSourcesLabel = (settings: LeagueSettings): string => leaguePoolSources(settings).map(source => POOL_SOURCE_LABEL[source]).join(' + ');

/** "2003", or "2003, 2004". */
export const setNames = (sets: string[]): string => sets.map(setName).join(', ');

/** The sets each source uses, like "Bot 2005 · WOTC 2003, 2004". Just the sets when there's one source. */
function setsBySourceLabel(rules: Pick<LeagueRulesSnapshot, 'settings' | 'showdown_set'>): string {
    const setsBySource = leagueSetsBySource(rules);
    const sources = leaguePoolSources(rules.settings);
    return sources.length === 1 ? setNames(leagueSets(rules)) : sources.map(source => `${POOL_SOURCE_LABEL[source]} ${setNames(setsBySource[source]!)}`).join(' · ');
}

/** What stops a league from having these rules, one line each. `lockedTeams` is how many teams it has once
 *  its first season has started, when that can't change. */
export function leagueRulesProblems(
    { settings, edition_ids: editionIds }: LeagueRulesSnapshot,
    { visibility, editionOptions, lockedTeams = null }: { visibility: LeagueVisibility; editionOptions: ReleaseEditionOption[] | null; lockedTeams?: number | null },
): string[] {
    const isReleasePool = leaguePoolSources(settings).includes('RELEASE');
    const { min_year: minYear, max_year: maxYear } = settings.player_filters ?? {};
    const divisions = settings.divisions ?? [];
    const divisionKeys = divisions.map(name => name.trim().toLowerCase());
    const requiredSlots = LINEUP_SPOTS + settings.num_starters + settings.min_bench + settings.min_bullpen;
    // A league anyone can view shows them its cards, and managers who bring teams have to open the editions to build one
    const isDraft = isDraftLeague(settings);
    const privateEditions = isReleasePool && (visibility !== 'invite' || !isDraft)
        ? (editionOptions ?? []).filter(option => editionIds.includes(option.value) && !option.isShared)
        : [];
    return [
        !!minYear && !!maxYear && minYear > maxYear && "The first year can't be after the last year.",
        privateEditions.length > 0 && `${isDraft ? 'A league anyone can view' : 'A league where managers bring teams'} can't use private or unpublished releases: ${privateEditions.map(option => `${option.group} · ${option.label}`).join(', ')}.`,
        isMlbScheduleLeague(settings) && lockedTeams !== null && lockedTeams !== MLB_TEAMS && `An MLB season needs ${MLB_TEAMS} teams, and this league has ${lockedTeams}.`,
        divisions.length * 2 > settings.team_count && 'Every division needs at least 2 teams.',
        (divisionKeys.includes('') || new Set(divisionKeys).size < divisionKeys.length) && 'Give every division its own name.',
        settings.roster_size < requiredSlots && `A roster needs at least ${requiredSlots} cards: ${LINEUP_SPOTS} lineup spots, ${settings.num_starters} starters, ${settings.min_bench} bench, ${settings.min_bullpen} bullpen.`,
    ].filter(problem => problem !== false);
}

/** The Rules tab's own tabs, each edited by itself. The last three are the simulation settings, by part. */
export type LeagueRuleGroup = 'format' | 'card_pool' | 'roster' | RulePart['key'];
export const RULE_GROUPS: { id: LeagueRuleGroup; label: string }[] = [
    { id: 'format', label: 'Format' },
    { id: 'card_pool', label: 'Card Pool' },
    { id: 'roster', label: 'Roster & Points' },
    { id: 'in_game', label: 'In a Game' },
    { id: 'between_games', label: 'Between Games' },
    { id: 'sim_only', label: 'Sim Only' },
];
export const ruleGroupLabel = (group: LeagueRuleGroup): string => RULE_GROUPS.find(({ id }) => id === group)!.label;
export const isSimulationGroup = (group: LeagueRuleGroup): group is RulePart['key'] => group === 'in_game' || group === 'between_games' || group === 'sim_only';

export type LeagueRuleRow = {
    group: LeagueRuleGroup;
    label: string;
    value: string;
    /** What to compare when two sets of rules can read the same. */
    key?: string;
    /** How it reads in a list of changes, when `value` leaves too much out. */
    changeValue?: string;
    /** What the rule does, in a few words, for its tile. */
    summary?: string;
    /** Its heading within the group ("Bullpen Rest"). */
    section?: string;
    /** Left out of a list of every rule, since the page already says it elsewhere. The Rules tab shows it. */
    isDetail?: boolean;
    /** Does nothing with the rest of the league's rules, so it's never shown. */
    isUnused?: boolean;
};

export const PLAYERS_ALLOWED = 'Players allowed';
const EDITIONS = 'Editions';

/** Simulation settings about the cards' icons. */
const ICON_RULES = ['icons', 'pitcher_v'];

/** Whether a simulation setting does anything with cards from these sets: icons need a set that has them. */
export const isSimRuleInSet = (rule: RuleDescriptor, sets: string[]): boolean => !ICON_RULES.includes(rule.key) || sets.some(setHasIcons);

/** Every rule as a label and its value, in the order they're shown. `simCatalog` is `useLeagueGameRules`'; the
 *  simulation settings are left out until it loads. */
export function leagueRuleRows(rules: LeagueRulesSnapshot, simCatalog: RuleDescriptor[] | null): LeagueRuleRow[] {
    const { settings, edition_ids: editionIds } = rules;
    const sets = leagueSets(rules);
    const { roster_size, num_starters, min_bench, min_bullpen, pts_cap, luxury_tax, divisions = [] } = settings;
    const isDraft = isDraftLeague(settings);
    const filters = cleanPlayerFilters(settings.player_filters);
    const awards = leagueAwards(settings);
    return [
        { group: 'format', label: 'Teams', value: isDraft ? 'Drafted' : 'Bring your own' },
        { group: 'format', label: 'Number of teams', value: String(settings.team_count), isDetail: true },
        { group: 'card_pool', label: 'Card pool', value: poolSourcesLabel(settings) },
        { group: 'card_pool', label: 'Showdown sets', value: setsBySourceLabel(rules), isDetail: true },
        { group: 'card_pool', label: EDITIONS, value: String(editionIds.length), key: [...editionIds].sort().join(), isDetail: true, isUnused: !leaguePoolSources(settings).includes('RELEASE') },
        { group: 'format', label: 'Schedule', value: isMlbScheduleLeague(settings) ? `${settings.schedule_year} MLB` : 'Round robin' },
        ...(divisions.length > 0 ? [{ group: 'format', label: 'Divisions', value: String(divisions.length), key: divisions.join() }] satisfies LeagueRuleRow[] : []),
        { group: 'roster', section: 'Roster', label: 'Roster', value: `${roster_size} cards` },
        { group: 'roster', section: 'Roster', label: 'Rotation', value: `${num_starters} starters` },
        { group: 'roster', section: 'Roster', label: 'Bench / bullpen', value: `${min_bench}+ / ${min_bullpen}+` },
        { group: 'roster', section: 'Points', label: 'Points cap', value: pts_cap ? `${pts_cap} pts${luxury_tax ? ' (soft)' : ''}` : 'None' },
        // The luxury tax and drafted cards per player only apply to a draft, the rest only to brought teams
        ...(isDraft ? [
            { group: 'roster', section: 'Points', label: 'Luxury tax', value: luxury_tax ? `$${luxury_tax.buy_in} + ${luxury_tax.type}` : 'None' },
            { group: 'card_pool', label: 'Cards per player', value: settings.one_card_per_player ? 'One' : 'Any' },
        ] satisfies LeagueRuleRow[] : [
            { group: 'card_pool', label: 'Shared between teams', value: TEAM_OVERLAP_LABEL[settings.team_overlap ?? 'allowed'] },
            { group: 'card_pool', label: 'Cards from', value: CARD_TEAM_LIMIT_LABEL[settings.card_team_limit ?? 'none'] },
            { group: 'card_pool', label: 'Seasons per player', value: settings.one_version_per_player ? 'One' : 'Any' },
            { group: 'roster', section: 'Points', label: 'Bench / two-way cost', value: `${settings.bench_pts_multiplier ?? 0.2}x / ${settings.two_way_pts_multiplier ?? 0.5}x` },
        ] satisfies LeagueRuleRow[]),
        {
            group: 'format',
            label: 'Awards',
            value: awards.length === 0 ? 'None' : `${awards.length} of ${LEAGUE_AWARDS.length}`,
            changeValue: awards.map(award => LEAGUE_AWARD_LABEL[award]).join(', ') || 'None',
        },
        {
            group: 'card_pool',
            label: PLAYERS_ALLOWED,
            value: playerRestrictionsLabel(filters) ?? 'Anyone',
            key: JSON.stringify(Object.entries(filters).sort(([a], [b]) => a.localeCompare(b))),
            isDetail: true,
        },
        ...(simCatalog ?? []).map((rule): LeagueRuleRow => {
            const isInSet = isSimRuleInSet(rule, sets);
            const value = isInSet ? chosenRuleValue(rule, leagueGameRules(settings)) : rule.default;
            return { group: rule.section.part.key, label: rule.label, value: ruleValueLabel(rule, value), summary: rule.summary, section: rule.section.label, isUnused: !isInSet };
        }),
    ];
}

export type LeagueRuleChange = { label: string; from: string; to: string };

/** What's different between two sets of rules. */
export function leagueRuleChanges(before: LeagueRulesSnapshot, after: LeagueRulesSnapshot, simCatalog: RuleDescriptor[] | null): LeagueRuleChange[] {
    const [old, current] = [before, after].map(rules => new Map(leagueRuleRows(rules, simCatalog).map(row => [row.label, row])));
    return [...new Set([...old.keys(), ...current.keys()])].flatMap(label => {
        const [from, to] = [old.get(label), current.get(label)];
        const [fromValue, toValue] = [from, to].map(row => row?.changeValue ?? row?.value ?? 'None');
        if ((from?.key ?? fromValue) === (to?.key ?? toValue)) return [];
        const change = { label, from: fromValue, to: toValue };
        if (change.from !== change.to) return [change];
        // The same number of them, but not the same ones
        return [label === 'Divisions' ? { label, from: before.settings.divisions?.join(', ') ?? '', to: after.settings.divisions?.join(', ') ?? '' }
            : { ...change, to: `${change.to} different` }];
    });
}

/** Each time the rules changed and what was different, newest first. `updates` are the rules that were replaced, oldest first. */
export function leagueRuleUpdates(
    rules: LeagueRulesSnapshot, updates: LeagueRuleUpdate[], simCatalog: RuleDescriptor[] | null,
): { changed_at: string; changes: LeagueRuleChange[] }[] {
    return updates
        .map(({ changed_at, rules: before }, i) => ({ changed_at, changes: leagueRuleChanges(before, updates[i + 1]?.rules ?? rules, simCatalog) }))
        .filter(({ changes }) => changes.length > 0)
        .reverse();
}

/** The rules a brought team has to fit, in one line. */
export function teamRulesSummary(rules: LeagueRulesSnapshot): string {
    const { settings } = rules;
    const sets = leagueSets(rules);
    const { roster_size, pts_cap, one_version_per_player, team_overlap = 'allowed', card_team_limit = 'none' } = settings;
    return [
        `${setNames(sets)} set${sets.length === 1 ? '' : 's'}`,
        `${roster_size} cards`,
        pts_cap ? `${pts_cap} pts` : 'No points cap',
        one_version_per_player && 'One season per player',
        team_overlap !== 'allowed' && `${TEAM_OVERLAP_LABEL[team_overlap]} between teams`,
        card_team_limit !== 'none' && `Cards from: ${CARD_TEAM_LIMIT_LABEL[card_team_limit].toLowerCase()}`,
        playerRestrictionsLabel(cleanPlayerFilters(settings.player_filters)),
    ].filter(Boolean).join(' · ');
}
