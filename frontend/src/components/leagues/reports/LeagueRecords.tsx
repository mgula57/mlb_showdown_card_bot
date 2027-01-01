import type { LeagueRecord } from '../../../api/leagues';
import { CAPS_LABEL_CLASS } from '../../shared/fieldStyles';
import { ManagerName } from '../../shared/ManagerName';
import { EmptyState } from '../../shared/EmptyState';

/** The league's record book: the number, then whoever holds it. */
export function LeagueRecords({ records }: { records: LeagueRecord[] }) {
    if (records.length === 0) return <EmptyState size="inline">No records yet.</EmptyState>;
    return (
        <div className="grid gap-3 grid-cols-2 lg:grid-cols-4">
            {records.map(({ label, value, holders }) => (
                <div key={label} className="flex flex-col gap-1.5 rounded-card border border-(--divider) bg-(--background-secondary) p-3 min-w-0">
                    <span className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>{label}</span>
                    <span className="font-display-upright text-[30px] leading-none tabular-nums text-(--text-primary)">{value}</span>
                    <ul className="flex flex-col text-[12px] text-(--text-secondary)">
                        {holders.slice(0, 3).map(({ season_number, slot_id, name, manager, opponent }) => (
                            <li key={`${season_number}:${slot_id}`} className="flex flex-col" title={name}>
                                <span className="truncate"><span className="font-semibold">{name}</span>{opponent && ` over ${opponent}`}, S{season_number}</span>
                                <ManagerName manager={manager} />
                            </li>
                        ))}
                        {holders.length > 3 && <li className="text-(--text-tertiary)">and {holders.length - 3} more</li>}
                    </ul>
                </div>
            ))}
        </div>
    );
}
