import type { LeagueSettings } from '../../api/leagues';
import { StatTile } from '../shared/StatTile';

/** A league's roster and points rules as stat tiles. `className` sets the grid's columns. */
export function LeagueRules({ settings, className }: { settings: LeagueSettings; className: string }) {
    const { roster_size, num_starters, min_bench, min_bullpen, pts_cap, luxury_tax } = settings;
    const rules = [
        ['Roster', `${roster_size} cards`],
        ['Rotation', `${num_starters} starters`],
        ['Bench / bullpen', `${min_bench}+ / ${min_bullpen}+`],
        ['Points cap', pts_cap ? `${pts_cap} pts${luxury_tax ? ' (soft)' : ''}` : 'None'],
        ['Luxury tax', luxury_tax ? `$${luxury_tax.buy_in} + ${luxury_tax.type}` : 'None'],
    ];
    return (
        <div className={`grid gap-2 ${className}`}>
            {rules.map(([label, value]) => <StatTile key={label} label={label} value={value} />)}
        </div>
    );
}
