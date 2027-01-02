import type { LeagueRuleUpdate, LeagueRulesSnapshot } from '../../api/leagues';
import { relativeTime } from '../../functions/formatters';
import { useLeagueGameRules } from '../../hooks/useLeagueGameRules';
import { CAPS_LABEL_CLASS } from '../shared/fieldStyles';
import { InlineError } from '../shared/InlineError';
import { StatTile } from '../shared/StatTile';
import { RuleChangeList } from './RuleChangeList';
import { PLAYERS_ALLOWED, isSimulationGroup, leagueRuleRows, leagueRuleUpdates, ruleGroupLabel, type LeagueRuleGroup, type LeagueRuleRow } from './ruleHelpers';

type LeagueRulesProps = {
    rules: LeagueRulesSnapshot;
    /** Sets the tile grid's columns. */
    className: string;
};

/** All of a league's rules as stat tiles, the simulation settings split by part (in a game, between games, sim only). */
export function LeagueRules({ rules, className }: LeagueRulesProps) {
    const { catalog: simCatalog, error } = useLeagueGameRules();
    const rows = leagueRuleRows(rules, simCatalog);
    return (
        <div className="flex flex-col gap-2">
            <RuleTiles
                rows={rows.filter(row => !row.isDetail)}
                headingFor={({ group }) => (isSimulationGroup(group) ? ruleGroupLabel(group) : undefined)}
                className={className}
            />
            <PlayersAllowed rows={rows} />
            {!simCatalog && !error && <SimulationSkeleton className={className} />}
            {error && <InlineError>{`${error}.`}</InlineError>}
        </div>
    );
}

/** One group of a league's rules, under its headings (Rotation, Bullpen Rest). */
export function LeagueRuleGroupTiles({ rules, group, className }: LeagueRulesProps & { group: LeagueRuleGroup }) {
    const { catalog: simCatalog, error } = useLeagueGameRules();
    const rows = leagueRuleRows(rules, simCatalog).filter(row => row.group === group);
    if (isSimulationGroup(group) && !simCatalog) return error ? <InlineError>{`${error}.`}</InlineError> : <SimulationSkeleton className={className} />;
    return (
        <div className="flex flex-col gap-4">
            <RuleTiles rows={rows} headingFor={row => row.section} className={className} />
            <PlayersAllowed rows={rows} />
        </div>
    );
}

/** What changed each time the rules did. `updates` are the rules that were replaced, oldest first. */
export function LeagueRuleUpdates({ rules, updates }: { rules: LeagueRulesSnapshot; updates: LeagueRuleUpdate[] }) {
    const { catalog: simCatalog } = useLeagueGameRules();
    return leagueRuleUpdates(rules, updates, simCatalog).map(({ changed_at, changes }) => (
        <div key={changed_at} className="flex flex-col gap-1 border-b border-(--divider) pb-2">
            <span className="text-[11px] text-(--text-tertiary)">Changed {relativeTime(changed_at)}</span>
            <RuleChangeList changes={changes} />
        </div>
    ));
}

const SIMULATION_RULES = 5;

/** Holds the simulation settings' place while their labels load. */
function SimulationSkeleton({ className }: { className: string }) {
    return (
        <div className={`grid gap-2 animate-pulse ${className}`} aria-label="Loading simulation settings">
            {Array.from({ length: SIMULATION_RULES }, (_, i) => <div key={i} className="h-24 rounded-card bg-(--background-tertiary)" />)}
        </div>
    );
}

/** Rules as tiles, under a heading for each run that has one. */
function RuleTiles({ rows, headingFor, className }: { rows: LeagueRuleRow[]; headingFor: (row: LeagueRuleRow) => string | undefined; className: string }) {
    const tiles = rows.filter(row => !row.isUnused && row.label !== PLAYERS_ALLOWED);
    return [...new Set(tiles.map(headingFor))].map(heading => (
        <div key={heading ?? ''} className="flex flex-col gap-1.5">
            {heading && <span className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>{heading}</span>}
            <div className={`grid gap-2 ${className}`}>
                {tiles.filter(row => headingFor(row) === heading).map(({ label, value, summary }) => <StatTile key={label} label={label} value={value} hint={summary} />)}
            </div>
        </div>
    ));
}

/** Who can be used, too long for a tile. Nothing when anyone can. */
function PlayersAllowed({ rows }: { rows: LeagueRuleRow[] }) {
    const players = rows.find(row => row.label === PLAYERS_ALLOWED && row.value !== 'Anyone');
    return players && (
        <p className="text-[13px] text-(--text-secondary)">
            <span className="font-bold text-(--text-primary)">{PLAYERS_ALLOWED}:</span> {players.value}
        </p>
    );
}
