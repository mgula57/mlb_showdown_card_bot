import { MultiChoiceRow } from '../shared/MultiChoiceRow';
import { cleanPlayerFilters, type PlayerFilters } from '../../domain/playerFilters';
import { WOTC_EDITION_LABEL, WOTC_EXPANSION_LABEL, allowedExpansions, withAllowedExpansions, wotcEditionsIn, wotcExpansionsOf } from '../../domain/wotcReleases';

type WotcReleaseFieldsProps = {
    /** The WOTC sets in play, which decide what there is to pick from. */
    sets: string[];
    filters: PlayerFilters;
    /** Gets the whole set of restrictions, with empty ones left out. */
    onChange: (filters: PlayerFilters) => void;
};

/** Which expansions of each WOTC set, and which editions, may be used. For a team's settings and a league's card pool. */
export function WotcReleaseFields({ sets, filters, onChange }: WotcReleaseFieldsProps) {
    const editions = wotcEditionsIn(sets);
    const update = (patch: PlayerFilters) => onChange(cleanPlayerFilters({ ...filters, ...patch }));
    return (
        <>
            {sets.map((set, i) => (
                <MultiChoiceRow
                    key={set}
                    className="col-span-full"
                    label={`${set} expansions`}
                    options={wotcExpansionsOf(set).map(id => ({ id, label: WOTC_EXPANSION_LABEL[id] }))}
                    values={allowedExpansions(set, filters)}
                    // A set with nothing allowed is a set to take off instead
                    onChange={allowed => allowed.length > 0 && update({ set_expansion: withAllowedExpansions(set, allowed, filters) })}
                    hint={i === sets.length - 1 ? 'Turn off the ones to leave out. Each set keeps at least one.' : undefined}
                />
            ))}
            {/* The early sets only have regular cards */}
            {editions.length > 1 && (
                <MultiChoiceRow
                    className="col-span-full"
                    label="Editions"
                    options={editions.map(id => ({ id, label: WOTC_EDITION_LABEL[id] }))}
                    values={filters.edition ?? []}
                    onChange={edition => update({ edition })}
                    hint={filters.edition?.length ? 'Applies to every set. Cards also have to be in an expansion that\'s on.' : 'None picked allows them all.'}
                />
            )}
        </>
    );
}
