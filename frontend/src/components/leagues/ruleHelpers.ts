import type { League, LeagueRulesSnapshot, LeagueSeason, LeagueSettings, LeagueVisibility } from '../../api/leagues';
import { cleanPlayerFilters } from '../../domain/playerFilters';
import { setOptionsForSource } from '../../domain/teamSets';
import type { ReleaseEditionOption } from '../../hooks/useReleaseEditionOptions';
import { playerRestrictionsLabel } from '../team_builder/sim/challengeLabels';
import { CARD_TEAM_LIMIT_LABEL, POOL_SOURCE_LABEL, TEAM_OVERLAP_LABEL, isDraftLeague, isMlbScheduleLeague, leaguePoolSource, setName } from './leagueUi';

export const LINEUP_SPOTS = 9;
/** The real schedule has a place for exactly one team per club. */
export const MLB_TEAMS = 30;

export const leagueRulesOf = ({ settings, showdown_set, edition_ids }: League): LeagueRulesSnapshot => ({ settings, showdown_set, edition_ids });

/** The league as a season plays it, by the copy of the rules that season started with. */
export const leagueInSeason = (league: League, season: Pick<LeagueSeason, 'rules'>): League => ({ ...league, ...season.rules });

/** A set the card source has: WOTC never made every set Bot has. */
export function availableSet(settings: LeagueSettings, showdownSet: string): string {
    const source = leaguePoolSource(settings);
    if (source === 'RELEASE') return showdownSet;
    const options = setOptionsForSource(source);
    return options.includes(showdownSet) ? showdownSet : options[0];
}

/** What stops a league from having these rules, one line each. `lockedTeams` is how many teams it has once
 *  its first season has started, when that can't change. */
export function leagueRulesProblems(
    { settings, edition_ids: editionIds }: LeagueRulesSnapshot,
    { visibility, editionOptions, lockedTeams = null }: { visibility: LeagueVisibility; editionOptions: ReleaseEditionOption[] | null; lockedTeams?: number | null },
): string[] {
    const isReleasePool = leaguePoolSource(settings) === 'RELEASE';
    const { min_year: minYear, max_year: maxYear } = settings.player_filters ?? {};
    const divisions = settings.divisions ?? [];
    const divisionKeys = divisions.map(name => name.trim().toLowerCase());
    const requiredSlots = LINEUP_SPOTS + settings.num_starters + settings.min_bench + settings.min_bullpen;
    // A public league shows its cards to anyone, so it can't draw on a private release
    const privateEditions = isReleasePool && visibility === 'public'
        ? (editionOptions ?? []).filter(option => editionIds.includes(option.value) && !option.isShared)
        : [];
    return [
        !!minYear && !!maxYear && minYear > maxYear && "The first year can't be after the last year.",
        privateEditions.length > 0 && `A public league can't use private or unpublished releases: ${privateEditions.map(option => `${option.group} · ${option.label}`).join(', ')}.`,
        isMlbScheduleLeague(settings) && lockedTeams !== null && lockedTeams !== MLB_TEAMS && `An MLB season needs ${MLB_TEAMS} teams, and this league has ${lockedTeams}.`,
        divisions.length * 2 > settings.team_count && 'Every division needs at least 2 teams.',
        (divisionKeys.includes('') || new Set(divisionKeys).size < divisionKeys.length) && 'Give every division its own name.',
        settings.roster_size < requiredSlots && `A roster needs at least ${requiredSlots} cards: ${LINEUP_SPOTS} lineup spots, ${settings.num_starters} starters, ${settings.min_bench} bench, ${settings.min_bullpen} bullpen.`,
    ].filter(problem => problem !== false);
}

export type LeagueRuleRow = {
    label: string;
    value: string;
    /** What to compare when two sets of rules can read the same. */
    key?: string;
    /** Left out of the rule tiles, since the page already says it elsewhere. */
    isDetail?: boolean;
};

export const PLAYERS_ALLOWED = 'Players allowed';
const EDITIONS = 'Editions';

/** Every rule as a label and its value, in the order they're shown. */
export function leagueRuleRows({ settings, showdown_set: showdownSet, edition_ids: editionIds }: LeagueRulesSnapshot): LeagueRuleRow[] {
    const { roster_size, num_starters, min_bench, min_bullpen, pts_cap, luxury_tax, divisions = [] } = settings;
    const isDraft = isDraftLeague(settings);
    const filters = cleanPlayerFilters(settings.player_filters);
    return [
        { label: 'Teams', value: isDraft ? 'Drafted' : 'Bring your own' },
        { label: 'Number of teams', value: String(settings.team_count), isDetail: true },
        { label: 'Card pool', value: POOL_SOURCE_LABEL[leaguePoolSource(settings)] },
        { label: 'Showdown set', value: setName(showdownSet), isDetail: true },
        { label: EDITIONS, value: String(editionIds.length), key: [...editionIds].sort().join(), isDetail: true },
        { label: 'Schedule', value: isMlbScheduleLeague(settings) ? `${settings.schedule_year} MLB` : 'Round robin' },
        ...(divisions.length > 0 ? [{ label: 'Divisions', value: String(divisions.length), key: divisions.join() }] : []),
        { label: 'Roster', value: `${roster_size} cards` },
        { label: 'Rotation', value: `${num_starters} starters` },
        { label: 'Bench / bullpen', value: `${min_bench}+ / ${min_bullpen}+` },
        { label: 'Points cap', value: pts_cap ? `${pts_cap} pts${luxury_tax ? ' (soft)' : ''}` : 'None' },
        // The luxury tax and drafted cards per player only apply to a draft, the rest only to brought teams
        ...(isDraft ? [
            { label: 'Luxury tax', value: luxury_tax ? `$${luxury_tax.buy_in} + ${luxury_tax.type}` : 'None' },
            { label: 'Cards per player', value: settings.one_card_per_player ? 'One' : 'Any' },
        ] : [
            { label: 'Shared between teams', value: TEAM_OVERLAP_LABEL[settings.team_overlap ?? 'allowed'] },
            { label: 'Cards from', value: CARD_TEAM_LIMIT_LABEL[settings.card_team_limit ?? 'none'] },
            { label: 'Seasons per player', value: settings.one_version_per_player ? 'One' : 'Any' },
            { label: 'Bench / two-way cost', value: `${settings.bench_pts_multiplier ?? 0.2}x / ${settings.two_way_pts_multiplier ?? 0.5}x` },
        ]),
        {
            label: PLAYERS_ALLOWED,
            value: playerRestrictionsLabel(filters) ?? 'Anyone',
            key: JSON.stringify(Object.entries(filters).sort(([a], [b]) => a.localeCompare(b))),
            isDetail: true,
        },
    ];
}

export type LeagueRuleChange = { label: string; from: string; to: string };

/** What's different between two sets of rules. */
export function leagueRuleChanges(before: LeagueRulesSnapshot, after: LeagueRulesSnapshot): LeagueRuleChange[] {
    const [old, current] = [before, after].map(rules => new Map(leagueRuleRows(rules).map(row => [row.label, row])));
    return [...new Set([...old.keys(), ...current.keys()])].flatMap(label => {
        const [from, to] = [old.get(label), current.get(label)];
        if ((from?.key ?? from?.value) === (to?.key ?? to?.value)) return [];
        const change = { label, from: from?.value ?? 'None', to: to?.value ?? 'None' };
        if (change.from !== change.to) return [change];
        // The same number of them, but not the same ones
        return [label === 'Divisions' ? { label, from: before.settings.divisions?.join(', ') ?? '', to: after.settings.divisions?.join(', ') ?? '' }
            : { ...change, to: `${change.to} different` }];
    });
}
