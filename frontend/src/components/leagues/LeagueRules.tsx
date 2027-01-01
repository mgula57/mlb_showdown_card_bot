import type { LeagueRuleUpdate, LeagueRulesSnapshot } from '../../api/leagues';
import { relativeTime } from '../../functions/formatters';
import { Eyebrow } from '../shared/Eyebrow';
import { StatTile } from '../shared/StatTile';
import { RuleChangeList } from './RuleChangeList';
import { PLAYERS_ALLOWED, RULE_GROUPS, leagueRuleRows, leagueRuleUpdates, type LeagueRuleRow } from './ruleHelpers';

type LeagueRulesProps = {
    rules: LeagueRulesSnapshot;
    /** Rules these replaced, oldest first, to show what changed. */
    updates?: LeagueRuleUpdate[];
    /** Puts the tiles under a label for each kind of rule, where there's room for it. */
    isGrouped?: boolean;
    /** Sets the tile grid's columns. */
    className: string;
};

/** A league's card pool, roster and points rules as stat tiles, under recent changes and above any player limits. */
export function LeagueRules({ rules, updates = [], isGrouped = false, className }: LeagueRulesProps) {
    const rows = leagueRuleRows(rules);
    const groups = RULE_GROUPS.map(group => ({ group, groupRows: rows.filter(row => row.group === group) }));
    return (
        <div className={`flex flex-col ${isGrouped ? 'gap-5' : 'gap-2'}`}>
            {leagueRuleUpdates(rules, updates).map(({ changed_at, changes }) => (
                <div key={changed_at} className="flex flex-col gap-1 border-b border-(--divider) pb-2">
                    <span className="text-[11px] text-(--text-tertiary)">Changed {relativeTime(changed_at)}</span>
                    <RuleChangeList changes={changes} />
                </div>
            ))}
            {isGrouped ? groups.filter(({ groupRows }) => groupRows.some(isShown)).map(({ group, groupRows }) => (
                <div key={group} className="flex flex-col gap-2">
                    <Eyebrow>{group}</Eyebrow>
                    <RuleTiles rows={groupRows} className={className} />
                </div>
            )) : <RuleTiles rows={rows} className={className} />}
        </div>
    );
}

const hasPlayerLimits = (row: LeagueRuleRow) => row.label === PLAYERS_ALLOWED && row.value !== 'Anyone';
const isShown = (row: LeagueRuleRow) => !row.isDetail || hasPlayerLimits(row);

/** Rules as tiles, with who can be used (too long for one) as a line below. */
function RuleTiles({ rows, className }: { rows: LeagueRuleRow[]; className: string }) {
    const players = rows.find(hasPlayerLimits);
    return (
        <>
            <div className={`grid gap-2 ${className}`}>
                {rows.filter(row => !row.isDetail).map(({ label, value }) => <StatTile key={label} label={label} value={value} />)}
            </div>
            {players && (
                <p className="text-[13px] text-(--text-secondary)">
                    <span className="font-bold text-(--text-primary)">{PLAYERS_ALLOWED}:</span> {players.value}
                </p>
            )}
        </>
    );
}
