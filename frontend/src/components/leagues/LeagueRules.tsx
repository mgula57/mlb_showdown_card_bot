import type { LeagueRuleUpdate, LeagueRulesSnapshot } from '../../api/leagues';
import { relativeTime } from '../../functions/formatters';
import { StatTile } from '../shared/StatTile';
import { RuleChangeList } from './RuleChangeList';
import { PLAYERS_ALLOWED, leagueRuleChanges, leagueRuleRows } from './ruleHelpers';

type LeagueRulesProps = {
    rules: LeagueRulesSnapshot;
    /** Rules these replaced, oldest first, to show what changed. */
    updates?: LeagueRuleUpdate[];
    /** Sets the tile grid's columns. */
    className: string;
};

/** A league's card pool, roster and points rules as stat tiles, under recent changes and above any player limits. */
export function LeagueRules({ rules, updates = [], className }: LeagueRulesProps) {
    const rows = leagueRuleRows(rules);
    const players = rows.find(row => row.label === PLAYERS_ALLOWED);
    const changed = updates
        .map(({ changed_at, rules: before }, i) => ({ changed_at, changes: leagueRuleChanges(before, updates[i + 1]?.rules ?? rules) }))
        .filter(({ changes }) => changes.length > 0)
        .reverse();
    return (
        <div className="flex flex-col gap-2">
            {changed.map(({ changed_at, changes }) => (
                <div key={changed_at} className="flex flex-col gap-1 border-b border-(--divider) pb-2">
                    <span className="text-[11px] text-(--text-tertiary)">Changed {relativeTime(changed_at)}</span>
                    <RuleChangeList changes={changes} />
                </div>
            ))}
            <div className={`grid gap-2 ${className}`}>
                {rows.filter(row => !row.isDetail).map(({ label, value }) => <StatTile key={label} label={label} value={value} />)}
            </div>
            {players && players.value !== 'Anyone' && (
                <p className="text-[13px] text-(--text-secondary)">
                    <span className="font-bold text-(--text-primary)">{PLAYERS_ALLOWED}:</span> {players.value}
                </p>
            )}
        </div>
    );
}
