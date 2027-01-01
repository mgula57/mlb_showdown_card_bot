import { useMemo, useState } from 'react';
import { FaSort, FaSortUp, FaSortDown } from 'react-icons/fa6';
import type { SimStatLine, SimTeamIdentity } from '../../../api/sim';
import CardIdentityCell from '../../cards/card_elements/CardIdentityCell';
import { CardDetail } from '../../cards/CardDetail';
import { Modal } from '../../shared/Modal';
import { DiffBadge } from './DiffIndicator';
import { COLUMN_LABELS, computeDiff, formatStat, simVsReal, SIM_STATS_TOOLTIP } from './simStatColumns';
import { StatBadgeTrend } from '../../cards/CardItemCompact';
import { useCardLinks } from './useCardLinks';
import type { SimManagers } from './simStandings';
import { ManagerName } from '../../shared/ManagerName';

// Columns ending in "_diff" (currently just SimOutliers' `ops_diff`) render as a colored up/down
// arrow via DiffBadge instead of a plain signed number - see `computeDiff`.
function isDiffColumn(key: string): boolean {
    return key.endsWith('_diff');
}

// `ops_diff` is OPS for a hitter (higher sim OPS than real is good) but OPS-AGAINST for a pitcher
// (lower sim OPS-against than real is good) - mirrors OutlierGroup's positive/negative split
// (`summary.py`), which reverses direction for pitchers for the same reason. The key alone can't
// tell these apart, so this needs the row's player_type.
function diffLowerIsBetter(row: SimStatLine, key: string): boolean {
    return key === 'ops_diff' && row.player_type === 'Pitcher';
}

type SortKey = 'name' | 'team' | 'manager' | 'position' | string;
type SortState = { key: SortKey; dir: 'asc' | 'desc' } | null;

function sortValue(row: SimStatLine, key: SortKey, managers?: SimManagers): string | number {
    switch (key) {
        case 'name': return row.name;
        case 'team': return row.team ?? '';
        case 'manager': return managers?.[row.team ?? ''] ?? '';
        case 'position': return row.position ?? '';
        default: return row.stats[key] ?? -Infinity;
    }
}

// SHARED WITH THE FIRST BODY CELL BELOW SO THE FROZEN PLAYER COLUMN STAYS OPAQUE OVER WHATEVER
// SCROLLS UNDERNEATH IT, WITH A SHADOW MARKING WHERE THE SCROLLABLE PART BEGINS.
// design-ok: a short fade marks the pinned column's scroll edge
const STICKY_COL_CLASS = 'sticky left-0 bg-(--background-secondary) shadow-[2px_0_4px_-2px_rgba(0,0,0,0.15)]';

function SortHeader({ label, active, dir, onClick, align = 'right', sticky = false }: { label: string; active: boolean; dir?: 'asc' | 'desc'; onClick: () => void; align?: 'left' | 'right'; sticky?: boolean }) {
    const Icon = !active ? FaSort : dir === 'asc' ? FaSortUp : FaSortDown;
    return (
        <th className={`${align === 'right' ? 'text-right' : 'text-left'} font-semibold py-2 px-2 ${sticky ? `${STICKY_COL_CLASS} z-20` : ''}`}>
            <button
                type="button"
                onClick={onClick}
                className={`inline-flex items-center gap-1 cursor-pointer hover:text-(--text-primary) ${active ? 'text-(--text-primary)' : ''} ${align === 'right' ? 'flex-row-reverse' : ''}`}
            >
                {label}
                <Icon className="text-[9px]" />
            </button>
        </th>
    );
}

type Props = {
    rows: SimStatLine[];
    columns: string[];
    emptyLabel: string;
    /** Fetches and links each row to its real Showdown card via `SimStatLine.card_source` —
     * populated for every player, not just the user's own roster (see `SeasonSummaryBuilder._line`). */
    cardsEnabled?: boolean;
    /** Schedule key -> branding (`SeasonSimSummary.identities`). When a row's `team` resolves
     * here, its identity colors win over the card's own archived colors — a takeover/tournament
     * team's players should show that team's colors, not whatever real club they used to play for. */
    identities?: Record<string, SimTeamIdentity>;
    /** Adds a green/red arrow beside each name: sim OPS (hitters) / ERA (pitchers) against the
     *  card's real-life season. Needs `cardsEnabled`, since the real stat comes off the card. */
    showRealTrend?: boolean;
    /** Adds a Manager column with whoever runs each row's team. For tables that mix teams. */
    managers?: SimManagers;
};

/**
 * Sortable stat table shared by Batting, Pitching, League Leaders and Awards. `cardsEnabled`
 * additionally links each row to its real Showdown Bot card via the same (card_id, card_source)
 * pair `useCardMap` already fetches roster cards with in `TeamDetail.tsx` — no re-derivation.
 */
export function SimStatsTable({ rows, columns, emptyLabel, cardsEnabled = false, identities, showRealTrend = false, managers }: Props) {
    const [sort, setSort] = useState<SortState>(null);
    const showPosition = rows.some(row => row.position != null);

    const { recordFor, isLoadingCard, selected, selectedSimStats, open, close, isFetching } = useCardLinks(rows, cardsEnabled);

    const sortedRows = useMemo(() => {
        if (!sort) return rows;
        const dirMul = sort.dir === 'asc' ? 1 : -1;
        return [...rows].sort((a, b) => {
            const av = sortValue(a, sort.key, managers);
            const bv = sortValue(b, sort.key, managers);
            if (typeof av === 'string' || typeof bv === 'string') {
                return dirMul * String(av).localeCompare(String(bv));
            }
            return dirMul * (av - bv);
        });
    }, [rows, sort, managers]);

    const toggleSort = (key: SortKey) => {
        setSort(prev => {
            if (prev?.key === key) return { key, dir: prev.dir === 'asc' ? 'desc' : 'asc' };
            return { key, dir: ['name', 'team', 'manager', 'position'].includes(key) ? 'asc' : 'desc' };
        });
    };

    if (rows.length === 0) {
        return <p className="text-[13px] text-(--text-tertiary) py-6 text-center">{emptyLabel}</p>;
    }

    return (
        <div className="overflow-x-auto scrollbar-hide rounded-card border border-(--divider)">
            <table className="w-full text-[12px] whitespace-nowrap">
                <thead>
                    <tr className="text-(--text-tertiary) border-b border-(--divider)">
                        <SortHeader label="Player" align="left" sticky active={sort?.key === 'name'} dir={sort?.dir} onClick={() => toggleSort('name')} />
                        <SortHeader label="Team" align="left" active={sort?.key === 'team'} dir={sort?.dir} onClick={() => toggleSort('team')} />
                        {managers && (
                            <SortHeader label="Manager" align="left" active={sort?.key === 'manager'} dir={sort?.dir} onClick={() => toggleSort('manager')} />
                        )}
                        {showPosition && (
                            <SortHeader label="Pos" align="left" active={sort?.key === 'position'} dir={sort?.dir} onClick={() => toggleSort('position')} />
                        )}
                        {columns.map(key => (
                            <SortHeader key={key} label={COLUMN_LABELS[key] ?? key.toUpperCase()} active={sort?.key === key} dir={sort?.dir} onClick={() => toggleSort(key)} />
                        ))}
                    </tr>
                </thead>
                <tbody>
                    {sortedRows.map(row => {
                        const record = recordFor(row);
                        const clickable = !!record;
                        const teamIdentity = identities?.[row.team ?? ''];
                        const realTrend = showRealTrend && record ? simVsReal(row, record) : undefined;
                        return (
                            <tr
                                key={row.id}
                                className={`border-b border-(--divider)/50 ${clickable ? 'cursor-pointer hover:bg-(--background-primary)/50' : ''} ${record && isFetching(record.card_id) ? 'opacity-60' : ''}`}
                                onClick={clickable ? () => open(record!.card_id, record!.source, row.stats) : undefined}
                            >
                                <td className={`py-1.5 px-2 text-left ${STICKY_COL_CLASS} z-10`}>
                                    {cardsEnabled ? (
                                        <CardIdentityCell
                                            name={row.name} hasCard={!!record} isLoadingCard={isLoadingCard(row)}
                                            isPitcher={record?.is_pitcher}
                                            primaryColor={teamIdentity?.primary_color ?? record?.color_primary}
                                            secondaryColor={teamIdentity?.secondary_color ?? record?.color_secondary}
                                            command={record?.command} team={row.team} set={record?.showdown_set} points={record?.points}
                                            pointsAccessory={realTrend?.diff && (
                                                <span title={realTrend.title}>
                                                    <StatBadgeTrend trend={realTrend.diff} />
                                                </span>
                                            )}
                                        />
                                    ) : (
                                        <span className="font-medium text-(--text-primary)">{row.name}</span>
                                    )}
                                </td>
                                <td className="text-left py-1.5 px-2 text-(--text-tertiary)">{row.team ?? '—'}</td>
                                {managers && (
                                    <td className="text-left py-1.5 px-2"><ManagerName manager={managers[row.team ?? '']} /></td>
                                )}
                                {showPosition && (
                                    <td className="text-left py-1.5 px-2 text-(--text-tertiary)">{row.position ?? '—'}</td>
                                )}
                                {columns.map(key => (
                                    <td key={key} className="text-right py-1.5 px-2 tabular-nums text-(--text-secondary)">
                                        {isDiffColumn(key) && row.stats[key] !== undefined
                                            ? <DiffBadge diff={computeDiff(row.stats[key]!, { lowerIsBetter: diffLowerIsBetter(row, key) })} format={abs => formatStat(key, abs)} />
                                            : formatStat(key, row.stats[key])}
                                    </td>
                                ))}
                            </tr>
                        );
                    })}
                </tbody>
            </table>
            <div className={selected ? '' : 'hidden pointer-events-none'}>
                <Modal onClose={close} isVisible={!!selected}>
                    <CardDetail showdownBotCardData={selected} hideTrendGraphs={true} context="sim_result" parent="sim_result" simStats={selectedSimStats} tooltip={selectedSimStats ? SIM_STATS_TOOLTIP : undefined} />
                </Modal>
            </div>
        </div>
    );
}
