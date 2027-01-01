import type { LeagueRuleUpdate, LeagueRulesSnapshot } from '../../api/leagues';
import { relativeTime } from '../../functions/formatters';
import { useLeagueGameRules } from '../../hooks/useLeagueGameRules';
import { Eyebrow } from '../shared/Eyebrow';
import { InlineError } from '../shared/InlineError';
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

/** A league's card pool, roster, points and simulation rules as stat tiles, under recent changes and above any player limits. */
export function LeagueRules({ rules, updates = [], isGrouped = false, className }: LeagueRulesProps) {
    const { catalog: simCatalog, error } = useLeagueGameRules();
    const isLoadingSim = !simCatalog && !error;
    const rows = leagueRuleRows(rules, simCatalog);
    const groups = RULE_GROUPS.map(group => ({ group, groupRows: rows.filter(row => row.group === group) }));
    return (
        <div className={`flex flex-col ${isGrouped ? 'gap-5' : 'gap-2'}`}>
            {leagueRuleUpdates(rules, updates, simCatalog).map(({ changed_at, changes }) => (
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
            {isLoadingSim && <SimulationSkeleton isGrouped={isGrouped} className={className} />}
            {error && <InlineError>{`${error}.`}</InlineError>}
        </div>
    );
}

const SIMULATION: LeagueRuleRow['group'] = 'Simulation';
const SIMULATION_RULES = 5;

/** Holds the simulation settings' place while their labels load. */
function SimulationSkeleton({ isGrouped, className }: { isGrouped: boolean; className: string }) {
    return (
        <div className="flex flex-col gap-2" aria-label="Loading simulation settings">
            {isGrouped && <Eyebrow>{SIMULATION}</Eyebrow>}
            <div className={`grid gap-2 animate-pulse ${className}`}>
                {Array.from({ length: SIMULATION_RULES }, (_, i) => <div key={i} className="h-24 rounded-card bg-(--background-tertiary)" />)}
            </div>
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
                {rows.filter(row => !row.isDetail).map(({ label, value, summary }) => <StatTile key={label} label={label} value={value} hint={summary} />)}
            </div>
            {players && (
                <p className="text-[13px] text-(--text-secondary)">
                    <span className="font-bold text-(--text-primary)">{PLAYERS_ALLOWED}:</span> {players.value}
                </p>
            )}
        </>
    );
}
