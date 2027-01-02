import type { ReactNode } from 'react';
import { FaAward, FaCalendarDays, FaClipboardList, FaFilter, FaLayerGroup, FaUsers } from 'react-icons/fa6';
import FormInput from '../customs/FormInput';
import FormDropdown from '../customs/FormDropdown';
import FormEnabler from '../customs/FormEnabler';
import FormSection from '../customs/FormSection';
import { formSectionSummary } from '../customs/FormSectionSummary';
import { playerRestrictionsLabel } from '../team_builder/sim/challengeLabels';
import NumberInput from '../customs/NumberInput';
import SetMultiSelect from '../cards/SetMultiSelect';
import { ChoiceCards, type ChoiceCardOption } from '../shared/ChoiceCards';
import { ChoiceRow } from '../shared/ChoiceRow';
import { MultiChoiceRow } from '../shared/MultiChoiceRow';
import { PlayerRestrictionFields } from '../team_builder/PlayerRestrictionFields';
import { WotcReleaseFields } from '../team_builder/WotcReleaseFields';
import { setOptionsForSource } from '../../domain/teamSets';
import { keepWotcReleasesIn } from '../../domain/wotcReleases';
import { playerFiltersFor } from '../../domain/playerFilters';
import { SimulationRulesSection } from './SimulationRulesSection';
import type { ReleaseEditionOption } from '../../hooks/useReleaseEditionOptions';
import { DEFAULT_LEAGUE_AWARDS, DEFAULT_LEAGUE_SETTINGS, DEFAULT_LUXURY_TAX, LEAGUE_AWARDS, type LeagueCardTeamLimit, type LeaguePoolSource, type LeagueRosterMode, type LeagueRulesSnapshot, type LeagueScheduleSource, type LeagueSettings, type LeagueTeamOverlap, type LuxuryTax, type LuxuryTaxType } from '../../api/leagues';
import { CARD_TEAM_LIMIT_LABEL, LEAGUE_AWARD_LABEL, TEAM_OVERLAP_LABEL, isDraftLeague, isMlbScheduleLeague, leagueAwards, leaguePoolSources, setName as showdownSetName } from './leagueUi';
import { MLB_TEAMS, leagueSets, leagueSetsBySource, poolSourcesLabel, setNames, type LeagueRuleGroup } from './ruleHelpers';
import { FIELD_LABEL_CLASS } from '../shared/fieldStyles';

const MIN_TEAMS = 2;
const POOL_SOURCES: LeaguePoolSource[] = ['BOT', 'WOTC', 'RELEASE'];
const MAX_TEAMS = 30;
const SCHEDULE_OPTIONS: ChoiceCardOption<LeagueScheduleSource>[] = [
    { value: 'round_robin', label: 'Round robin', detail: 'Everyone plays everyone, for as many games as you like' },
    { value: 'mlb', label: 'MLB season', detail: "30 teams, each playing one club's real schedule in its division" },
];
/** MLB went to 30 clubs in 1998. */
const FIRST_SCHEDULE_YEAR = 1998;
const LATEST_SCHEDULE_YEAR = new Date().getFullYear();
const SCHEDULE_YEAR_OPTIONS = Array.from({ length: LATEST_SCHEDULE_YEAR - FIRST_SCHEDULE_YEAR + 1 }, (_, i) => ({ value: String(LATEST_SCHEDULE_YEAR - i), label: String(LATEST_SCHEDULE_YEAR - i) }));
const DIVISION_NAMES = ['East', 'West', 'Central', 'North', 'South', 'Atlantic', 'Pacific', 'Metro'];
const CARD_TEAM_LIMIT_HINT: Record<LeagueCardTeamLimit, string> = {
    none: 'Teams can use cards from any club.',
    club: "Each team can only use cards from its MLB club's franchise, old names included (Expos cards for the Nationals).",
    custom: 'You choose which clubs each team can use cards from, in Teams.',
};
const ROSTER_MODE_OPTIONS: ChoiceCardOption<LeagueRosterMode>[] = [
    { value: 'draft', label: 'Draft', detail: 'Take turns picking from one card pool' },
    { value: 'bring', label: 'Bring your own', detail: 'Everyone enters a Team Builder team that fits the rules' },
];
const BRING_POOL_OPTIONS: ChoiceCardOption<LeaguePoolSource>[] = [
    { value: 'BOT', label: 'Bot', detail: 'Any season, in one Showdown set' },
    { value: 'WOTC', label: 'WOTC', detail: 'The original cards, from any mix of sets' },
];
// Team Builder teams can't use release cards, so those need a draft
const DRAFT_POOL_OPTIONS: ChoiceCardOption<LeaguePoolSource>[] = [
    ...BRING_POOL_OPTIONS,
    { value: 'RELEASE', label: 'Releases', detail: 'Release Builder editions you pick' },
];
const TEAM_OVERLAP_OPTIONS = (Object.keys(TEAM_OVERLAP_LABEL) as LeagueTeamOverlap[]).map(id => ({ id, label: TEAM_OVERLAP_LABEL[id] }));
const TEAM_OVERLAP_HINT: Record<LeagueTeamOverlap, string> = {
    allowed: 'The same card can be on more than one team.',
    card: 'Two teams can have the same player, but not from the same season. First team entered keeps the card.',
    player: 'A player can be on one team only, whatever the season. First team entered keeps the player.',
};
const LUXURY_TAX_TYPE_OPTIONS = [
    { value: 'linear', label: 'Linear ($1 / 10 pts)' },
    { value: 'exponential', label: 'Exponential' },
];

type LeagueRulesFormProps = {
    rules: LeagueRulesSnapshot;
    onChange: (rules: LeagueRulesSnapshot) => void;
    /** Just this group's sections, open. All of them, left out. */
    group?: LeagueRuleGroup;
    /** Null while they load. */
    editionOptions: ReleaseEditionOption[] | null;
    /** How teams are made and where cards come from are set for good once the league exists. */
    isSourceLocked?: boolean;
    /** Teams already in the league, which it can't go under. */
    minTeams?: number;
    /** How many teams the league has once its first season has started, when that can't change. */
    lockedTeams?: number | null;
    /** More to set about who's in the league, under the number of teams. */
    managers?: { fields: ReactNode; summary: (string | false)[] };
};

/** A league's rules - card pool, schedule, roster, points and simulation - for creating one and for changing them later. */
export function LeagueRulesForm({ rules, onChange, group, editionOptions, isSourceLocked = false, minTeams = MIN_TEAMS, lockedTeams = null, managers }: LeagueRulesFormProps) {
    const { settings, edition_ids: editionIds } = rules;
    const isShown = (sectionGroup: LeagueRuleGroup) => !group || group === sectionGroup;
    const isFocused = !!group;
    const update = (patch: Partial<LeagueSettings>) => onChange({ ...rules, settings: { ...settings, ...patch } });
    const updateTax = (patch: Partial<LuxuryTax>) => update({ luxury_tax: { ...(settings.luxury_tax ?? DEFAULT_LUXURY_TAX), ...patch } });
    const tax = settings.luxury_tax ?? null;
    const isDraft = isDraftLeague(settings);
    const poolSources = leaguePoolSources(settings);
    const isReleasePool = poolSources.includes('RELEASE');
    // Releases bring their own set, which the league takes on once it's saved
    const releaseSet = isReleasePool ? editionOptions?.find(option => editionIds.includes(option.value))?.showdownSet : null;
    const poolRules = { settings, showdown_set: releaseSet || rules.showdown_set };
    const sets = leagueSets(poolRules);
    const { BOT: botSets, WOTC: wotcSets } = leagueSetsBySource(poolRules);
    const isMlbSchedule = isMlbScheduleLeague(settings);
    const divisions = settings.divisions ?? [];
    const cardTeamLimit = settings.card_team_limit ?? 'none';
    const awards = leagueAwards(settings);
    const fewestTeams = Math.max(MIN_TEAMS, minTeams);
    const teamCountOptions = Array.from({ length: MAX_TEAMS - fewestTeams + 1 }, (_, i) => ({ value: String(fewestTeams + i), label: `${fewestTeams + i} teams` }));

    // The first source stands in for the rest wherever a league still reads just one. Each limit goes with the last source
    // that can answer it, and a mix names its WOTC sets
    const sourcesPatch = (sources: LeaguePoolSource[]): Partial<LeagueSettings> => {
        const pool_sources = POOL_SOURCES.filter(source => sources.includes(source));
        if (pool_sources.length === 0) pool_sources.push('BOT');
        const next = { ...settings, pool_source: pool_sources[0], pool_sources };
        return {
            pool_source: pool_sources[0],
            pool_sources,
            wotc_sets: leagueSetsBySource({ ...poolRules, settings: next }).WOTC ?? [],
            player_filters: Object.assign({}, ...pool_sources.map(source => playerFiltersFor(source, settings.player_filters))),
        };
    };

    // A brought team can't hold release cards, and the luxury tax and one card per player only apply to a draft
    const changeRosterMode = (roster_mode: LeagueRosterMode) => update(roster_mode === 'draft' ? {
        roster_mode,
        team_overlap: DEFAULT_LEAGUE_SETTINGS.team_overlap,
        one_version_per_player: false,
        card_team_limit: 'none',
        bench_pts_multiplier: DEFAULT_LEAGUE_SETTINGS.bench_pts_multiplier,
        two_way_pts_multiplier: DEFAULT_LEAGUE_SETTINGS.two_way_pts_multiplier,
    } : {
        roster_mode,
        ...sourcesPatch(poolSources.filter(source => source !== 'RELEASE')),
        luxury_tax: null,
        one_card_per_player: false,
    });

    // The real schedule has a place for exactly one team per club, and brings the clubs' divisions with it
    const changeSchedule = (schedule_source: LeagueScheduleSource) => update(schedule_source === 'mlb'
        ? { schedule_source, schedule_year: LATEST_SCHEDULE_YEAR, team_count: lockedTeams === null ? MLB_TEAMS : settings.team_count, divisions: [] }
        : { schedule_source, schedule_year: null, card_team_limit: cardTeamLimit === 'club' ? 'none' : cardTeamLimit });

    // The same player-season can come from more than one source, so a mixed draft starts with one card per player
    const togglePoolSource = (toggled: LeaguePoolSource) => {
        const sources = poolSources.includes(toggled) ? poolSources.filter(source => source !== toggled) : [...poolSources, toggled];
        if (sources.length === 0) return;
        update({ ...sourcesPatch(sources), ...(isDraft && poolSources.length === 1 && sources.length > 1 && { one_card_per_player: true }) });
    };
    const changeWotcSets = (wotc_sets: string[]) => {
        if (wotc_sets.length === 0) return;
        update({ wotc_sets, player_filters: keepWotcReleasesIn(wotc_sets, settings.player_filters ?? {}) });
    };

    // What each section holds, on its header while it's closed
    const chips = (...values: (string | false)[]) => values.filter(value => value !== false).map(value => ({ value, label: value }));
    const poolSummary = chips(
        poolSourcesLabel(settings),
        isReleasePool ? `${editionIds.length} edition${editionIds.length === 1 ? '' : 's'}` : setNames(sets),
        isReleasePool && poolSources.length > 1 && setNames(sets),
        !!settings.one_card_per_player && 'One card per player',
    );
    const scheduleSummary = chips(
        isMlbSchedule ? `${settings.schedule_year} MLB season` : 'Round robin',
        divisions.length > 0 && `${divisions.length} divisions`,
    );
    const rosterSummary = chips(
        `${settings.roster_size} cards`,
        `${settings.num_starters} starters`,
        settings.pts_cap === null ? 'No cap' : `${settings.pts_cap} pt cap`,
        tax !== null && 'Luxury tax',
    );

    return (
        <>
            {isShown('format') && <ChoiceCards label="How teams are made" options={ROSTER_MODE_OPTIONS} value={isDraft ? 'draft' : 'bring'} onChange={changeRosterMode} disabled={isSourceLocked} />}

            {isShown('card_pool') && (
                <FormSection
                    title="Card Pool"
                    icon={<FaLayerGroup />}
                    isOpenByDefault
                    childrenWhenClosed={formSectionSummary(poolSummary)}
                >
                    <div className="col-span-full flex flex-col gap-3">
                        <ChoiceCards
                            label="Card sources"
                            options={isDraft ? DRAFT_POOL_OPTIONS : BRING_POOL_OPTIONS}
                            value={poolSources}
                            onChange={togglePoolSource}
                            disabled={isSourceLocked}
                        />

                        {poolSources.length > 1 && <p className="text-[12px] text-(--text-secondary)">Cards from every source you pick are in one pool.</p>}
                        {botSets && (isReleasePool ? (
                            <p className="text-[12px] text-(--text-secondary)">Bot cards use the same Showdown set as your editions{releaseSet ? `: ${showdownSetName(releaseSet)}` : ''}.</p>
                        ) : (
                            <ChoiceRow
                                label={wotcSets ? 'Bot set' : 'Showdown set'}
                                options={setOptionsForSource('BOT').map(id => ({ id, label: showdownSetName(id) }))}
                                value={botSets[0]}
                                onChange={showdown_set => onChange({ ...rules, showdown_set })}
                                hint={isDraft ? 'Each card can be drafted once.' : undefined}
                            />
                        ))}
                        {wotcSets && (
                            <>
                                <MultiChoiceRow
                                    label={poolSources.length > 1 ? 'WOTC sets' : 'Showdown sets'}
                                    options={setOptionsForSource('WOTC').map(id => ({ id, label: showdownSetName(id) }))}
                                    values={wotcSets}
                                    onChange={changeWotcSets}
                                    hint={`Pick as many as you like.${isDraft ? ' Each card can be drafted once.' : ''}`}
                                />
                                <WotcReleaseFields sets={wotcSets} filters={settings.player_filters ?? {}} onChange={player_filters => update({ player_filters })} />
                            </>
                        )}
                        {isReleasePool && (
                            <div className="flex flex-col gap-1">
                                <label className={FIELD_LABEL_CLASS}>Editions</label>
                                {editionOptions === null ? (
                                    <div aria-hidden className="h-10 w-full rounded-control bg-(--background-tertiary) animate-pulse" />
                                ) : (
                                    <SetMultiSelect
                                        variant="form"
                                        options={editionOptions}
                                        selections={editionIds}
                                        onChange={edition_ids => onChange({ ...rules, edition_ids })}
                                        placeholder={editionOptions.length === 0 ? 'No editions available' : 'Pick editions'}
                                        disabled={editionOptions.length === 0}
                                    />
                                )}
                                <span className="text-[11px] text-(--text-tertiary)">
                                    Every card in these Release Builder editions is up for grabs, one copy each. All editions must use the same Showdown set.
                                </span>
                            </div>
                        )}
                        {isDraft && (
                            <FormEnabler
                                label="One card per player"
                                description="Once any of a player's cards is drafted, the rest are off the board, whatever the year."
                                isEnabled={!!settings.one_card_per_player}
                                onChange={wasEnabled => update({ one_card_per_player: !wasEnabled })}
                            />
                        )}
                        {!isDraft && (
                            <>
                                <ChoiceRow
                                    label="Shared between teams"
                                    options={TEAM_OVERLAP_OPTIONS}
                                    value={settings.team_overlap ?? 'allowed'}
                                    onChange={team_overlap => update({ team_overlap })}
                                    hint={TEAM_OVERLAP_HINT[settings.team_overlap ?? 'allowed']}
                                />
                                <FormEnabler
                                    label="One season per player"
                                    description="A team can't have two versions of a player, like a 1998 and a 2001."
                                    isEnabled={!!settings.one_version_per_player}
                                    onChange={wasEnabled => update({ one_version_per_player: !wasEnabled })}
                                />
                                <ChoiceRow
                                    label="Cards from"
                                    options={(Object.keys(CARD_TEAM_LIMIT_LABEL) as LeagueCardTeamLimit[])
                                        .filter(id => id !== 'club' || isMlbSchedule)
                                        .map(id => ({ id, label: CARD_TEAM_LIMIT_LABEL[id] }))}
                                    value={cardTeamLimit}
                                    onChange={card_team_limit => update({ card_team_limit })}
                                    hint={`${CARD_TEAM_LIMIT_HINT[cardTeamLimit]}${isMlbSchedule ? '' : ' With an MLB season schedule, you can also limit each team to its own franchise.'}`}
                                />
                            </>
                        )}
                    </div>
                </FormSection>
            )}

            {isShown('card_pool') && (
                <FormSection
                    title="Player Restrictions"
                    isOpenByDefault={isFocused}
                    icon={<FaFilter />}
                    childrenWhenClosed={<span className="line-clamp-2 text-left text-xs text-(--text-secondary)">{playerRestrictionsLabel(settings.player_filters) ?? 'Any player in the card pool'}</span>}
                >
                    <PlayerRestrictionFields filters={settings.player_filters ?? {}} onChange={player_filters => update({ player_filters })} hasSampleSizes={poolSources.some(source => source !== 'WOTC')} />
                </FormSection>
            )}

            {isShown('format') && (
                <FormSection
                    title="Schedule"
                    isOpenByDefault={isFocused}
                    icon={<FaCalendarDays />}
                    childrenWhenClosed={formSectionSummary(scheduleSummary)}
                >
                    <div className="col-span-full flex flex-col gap-3">
                        <ChoiceCards label="Games" options={SCHEDULE_OPTIONS} value={isMlbSchedule ? 'mlb' : 'round_robin'} onChange={changeSchedule} />
                        {isMlbSchedule ? (
                            <>
                                <FormDropdown
                                    label="Season"
                                    selectedOption={String(settings.schedule_year)}
                                    options={SCHEDULE_YEAR_OPTIONS}
                                    onChange={v => update({ schedule_year: Number(v) })}
                                />
                                <span className="text-[11px] text-(--text-tertiary)">
                                    Managers pick a club once they join. The postseason is MLB's: three division winners and three wild cards per league.
                                </span>
                            </>
                        ) : (
                            <>
                                <ChoiceRow
                                    label="Divisions"
                                    options={[0, 2, 3, 4, 5, 6, 8].map(count => ({ id: count, label: count === 0 ? 'None' : String(count) }))}
                                    value={divisions.length}
                                    onChange={count => update({ divisions: DIVISION_NAMES.slice(0, count).map((name, i) => divisions[i] ?? name) })}
                                    hint={divisions.length > 0 ? 'Put teams in them from the Teams tab. Any left over are spread evenly when the season starts.' : undefined}
                                />
                                {divisions.length > 0 && (
                                    <div className="grid grid-cols-2 gap-3">
                                        {divisions.map((name, i) => (
                                            <FormInput
                                                key={i}
                                                label={`Division ${i + 1}`}
                                                value={name}
                                                onChange={v => update({ divisions: divisions.map((other, j) => (j === i ? (v ?? '').slice(0, 20) : other)) })}
                                            />
                                        ))}
                                    </div>
                                )}
                            </>
                        )}
                    </div>
                </FormSection>
            )}

            {isShown('format') && lockedTeams === null && (
                <FormSection
                    isOpenByDefault={isFocused}
                    title={managers ? 'Managers' : 'Teams'}
                    icon={<FaUsers />}
                    childrenWhenClosed={formSectionSummary(chips(`${settings.team_count} teams`, ...(managers?.summary ?? [])))}
                >
                    <div className="col-span-full flex flex-col gap-3">
                        <FormDropdown
                            label="Teams"
                            selectedOption={String(settings.team_count)}
                            options={teamCountOptions}
                            onChange={v => update({ team_count: Number(v) })}
                            disabled={isMlbSchedule}
                        />
                        {managers?.fields}
                    </div>
                </FormSection>
            )}

            {isShown('roster') && (
                <FormSection
                    title="Roster & Points"
                    isOpenByDefault={isFocused}
                    icon={<FaClipboardList />}
                    childrenWhenClosed={formSectionSummary(rosterSummary)}
                >
                    <NumberInput label="Roster size" value={settings.roster_size} onChange={v => update({ roster_size: v })} />
                    <NumberInput label="Starting pitchers" value={settings.num_starters} onChange={v => update({ num_starters: v })} />
                    <NumberInput label="Min bench" value={settings.min_bench} onChange={v => update({ min_bench: v })} />
                    <NumberInput label="Min bullpen" value={settings.min_bullpen} onChange={v => update({ min_bullpen: v })} />
                    {!isDraft && (
                        <>
                            <NumberInput label="Bench pts multiplier" step="0.1" value={settings.bench_pts_multiplier ?? 0.2} onChange={v => update({ bench_pts_multiplier: v })} />
                            <NumberInput label="Two-way pitching multiplier" step="0.1" value={settings.two_way_pts_multiplier ?? 0.5} onChange={v => update({ two_way_pts_multiplier: v })} />
                        </>
                    )}
                    <div className="col-span-full flex flex-col gap-3">
                        <FormEnabler
                            label="Points cap"
                            isEnabled={settings.pts_cap !== null}
                            onChange={wasEnabled => update(wasEnabled ? { pts_cap: null, luxury_tax: null } : { pts_cap: 5000 })}
                        />
                        {settings.pts_cap !== null && (
                            <>
                                <NumberInput label="Max points per roster" value={settings.pts_cap} onChange={v => update({ pts_cap: v })} />
                                {isDraft && (
                                    <FormEnabler
                                        label="Luxury tax (soft cap)"
                                        isEnabled={tax !== null}
                                        onChange={wasEnabled => update({ luxury_tax: wasEnabled ? null : DEFAULT_LUXURY_TAX })}
                                    />
                                )}
                                {tax !== null && (
                                    <>
                                        <div className="grid grid-cols-2 gap-3">
                                            <NumberInput label="Buy-in ($)" value={tax.buy_in} onChange={v => updateTax({ buy_in: v })} />
                                            <FormDropdown
                                                label="Tax curve"
                                                selectedOption={tax.type}
                                                options={LUXURY_TAX_TYPE_OPTIONS}
                                                onChange={v => updateTax({ type: v as LuxuryTaxType })}
                                            />
                                        </div>
                                        <span className="text-[11px] text-(--text-tertiary)">
                                            Teams can draft over the cap. Every team pays the buy-in, and teams that finish over the cap pay a tax on top.
                                        </span>
                                    </>
                                )}
                            </>
                        )}
                    </div>
                </FormSection>
            )}

            {isShown('format') && (
                <FormSection
                    title="Awards"
                    isOpenByDefault={isFocused}
                    icon={<FaAward />}
                    childrenWhenClosed={formSectionSummary(chips(...(awards.length > 0 ? awards.map(award => LEAGUE_AWARD_LABEL[award]) : ['None'])))}
                >
                    <FormEnabler
                        className="col-span-full"
                        label="Give out awards"
                        description="Winners are announced once the whole season is over, postseason included."
                        isEnabled={awards.length > 0}
                        onChange={wasEnabled => update({ awards: wasEnabled ? [] : DEFAULT_LEAGUE_AWARDS })}
                    />
                    {awards.length > 0 && LEAGUE_AWARDS.map(award => (
                        <FormEnabler
                            key={award}
                            label={LEAGUE_AWARD_LABEL[award]}
                            isEnabled={awards.includes(award)}
                            onChange={wasEnabled => update({ awards: LEAGUE_AWARDS.filter(other => (other === award ? !wasEnabled : awards.includes(other))) })}
                        />
                    ))}
                </FormSection>
            )}

            {!isFocused && <SimulationRulesSection settings={settings} sets={sets} onChange={game_rules => update({ game_rules })} />}
        </>
    );
}
