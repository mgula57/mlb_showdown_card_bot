import type { LeagueSettings } from '../../api/leagues';
import { cleanPlayerFilters } from '../../domain/playerFilters';
import { StatTile } from '../shared/StatTile';
import { playerRestrictionsLabel } from '../team_builder/sim/challengeLabels';
import { POOL_SOURCE_LABEL, isDraftLeague, leaguePoolSource } from './leagueUi';

/** A league's card pool, roster and points rules as stat tiles, with any player limits under them.
 *  `className` sets the grid's columns. */
export function LeagueRules({ settings, className }: { settings: LeagueSettings; className: string }) {
    const { roster_size, num_starters, min_bench, min_bullpen, pts_cap, luxury_tax } = settings;
    const isDraft = isDraftLeague(settings);
    const restrictions = playerRestrictionsLabel(cleanPlayerFilters(settings.player_filters));
    const rules = [
        ['Teams', isDraft ? 'Drafted' : 'Bring your own'],
        ['Card pool', POOL_SOURCE_LABEL[leaguePoolSource(settings)]],
        ['Roster', `${roster_size} cards`],
        ['Rotation', `${num_starters} starters`],
        ['Bench / bullpen', `${min_bench}+ / ${min_bullpen}+`],
        ['Points cap', pts_cap ? `${pts_cap} pts${luxury_tax ? ' (soft)' : ''}` : 'None'],
        // Both only apply to a draft
        ...(isDraft ? [
            ['Luxury tax', luxury_tax ? `$${luxury_tax.buy_in} + ${luxury_tax.type}` : 'None'],
            ['Cards per player', settings.one_card_per_player ? 'One' : 'Any'],
        ] : []),
    ];
    return (
        <div className="flex flex-col gap-2">
            <div className={`grid gap-2 ${className}`}>
                {rules.map(([label, value]) => <StatTile key={label} label={label} value={value} />)}
            </div>
            {restrictions && (
                <p className="text-[13px] text-(--text-secondary)">
                    <span className="font-bold text-(--text-primary)">Players allowed:</span> {restrictions}
                </p>
            )}
        </div>
    );
}
