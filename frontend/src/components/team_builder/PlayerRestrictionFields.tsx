import { useEffect, useState } from 'react';
import { fetchTeamHierarchy, type TeamHierarchyRecord } from '../../api/card_db/cardDatabase';
import { TeamHierarchy } from '../cards/TeamHierarchy';
import FormEnabler from '../customs/FormEnabler';
import RangeFilter from '../customs/RangeFilter';
import { choiceClass } from '../shared/choiceStyles';
import { FIELD_LABEL_CLASS } from '../shared/fieldStyles';
import { HAND_OPTIONS, cleanPlayerFilters, type PlayerFilters } from '../../domain/playerFilters';

type PlayerRestrictionFieldsProps = {
    filters: PlayerFilters;
    /** Gets the whole set of restrictions, with empty ones left out. */
    onChange: (filters: PlayerFilters) => void;
    /** Off for cards without real stats behind them (WOTC). */
    hasSampleSizes?: boolean;
};

/** Which players may be used: years, organization, league, team, batting hand and sample size. For a team's settings
 *  and a league's card pool. Lays out in the two-column grid of whatever holds it. */
export function PlayerRestrictionFields({ filters, onChange, hasSampleSizes = true }: PlayerRestrictionFieldsProps) {
    const [hierarchyData, setHierarchyData] = useState<TeamHierarchyRecord[]>([]);
    useEffect(() => {
        fetchTeamHierarchy().then(setHierarchyData).catch(() => {});
    }, []);

    const update = (patch: PlayerFilters) => onChange(cleanPlayerFilters({ ...filters, ...patch }));
    const hands = filters.hand ?? [];
    const excludesSmallSamples = filters.include_small_sample_size?.[0] === 'false';

    return (
        <>
            <RangeFilter
                label="Year"
                minValue={filters.min_year}
                maxValue={filters.max_year}
                onMinChange={min_year => update({ min_year })}
                onMaxChange={max_year => update({ max_year })}
            />
            <TeamHierarchy
                hierarchyData={hierarchyData}
                selectedOrganizations={filters.organization}
                selectedLeagues={filters.league}
                selectedTeams={filters.team}
                onOrganizationChange={organization => update({ organization })}
                onLeagueChange={league => update({ league })}
                onTeamChange={team => update({ team })}
            />
            <div className="flex flex-wrap gap-2 col-span-full">
                <div className={`w-full ${FIELD_LABEL_CLASS}`}>Bats</div>
                {HAND_OPTIONS.map(({ value, label }) => {
                    const isActive = hands.includes(value);
                    return (
                        <button
                            key={value}
                            type="button"
                            aria-pressed={isActive}
                            onClick={() => update({ hand: isActive ? hands.filter(hand => hand !== value) : [...hands, value] })}
                            className={choiceClass(isActive, 'sm')}
                        >
                            {label}
                        </button>
                    );
                })}
            </div>
            {hasSampleSizes && (
                <FormEnabler
                    className="col-span-full"
                    label="No small sample sizes"
                    description="Leaves out seasons with too little playing time, like the filter in Explore."
                    isEnabled={excludesSmallSamples}
                    onChange={wasEnabled => update({ include_small_sample_size: wasEnabled ? undefined : ['false'] })}
                />
            )}
        </>
    );
}
