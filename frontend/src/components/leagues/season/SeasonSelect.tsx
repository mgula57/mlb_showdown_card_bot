import type { LeagueState } from '../../../api/leagues';
import CustomSelect from '../../shared/CustomSelect';
import { seasonName } from '../leagueUi';
import { TestSeasonPlate } from './SeasonLabel';

type Props = {
    /** Oldest first. */
    seasons: LeagueState['seasons'];
    /** The open season's number. */
    value: number;
    onChange: (seasonNumber: number) => void;
};

/** Which of a league's seasons the Season tab shows, newest first. Nothing until there's more than one. */
export function SeasonSelect({ seasons, value, onChange }: Props) {
    if (seasons.length < 2) return null;
    return (
        <CustomSelect
            size="sm"
            className="w-fit max-w-44 shrink-0"
            labelClassName="truncate"
            // Its size includes the gap before it
            dropdownArrowSize={16}
            value={String(value)}
            onChange={next => onChange(Number(next))}
            options={[...seasons].reverse().map(season => ({
                value: String(season.season_number),
                label: seasonName(season),
                trailing: season.is_test ? <TestSeasonPlate /> : undefined,
            }))}
        />
    );
}
