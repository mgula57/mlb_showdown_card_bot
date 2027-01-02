import { useMemo } from 'react';
import type { SimStatLine } from '../../../../api/sim';
import { SectionCard, type SectionAction } from '../SectionCard';
import { SimCardModal } from '../SimCardModal';
import { COLUMN_LABELS, formatStat } from '../simStatColumns';
import { useCardLinks } from '../useCardLinks';

export type RosterRow = {
    player: SimStatLine;
    /** Spot in the batting order or rotation. Blank for a reliever. */
    spot?: number;
    position: string;
};

type Props = {
    title: string;
    rows: RosterRow[];
    /** `stats` keys, one column each. */
    columns: string[];
    action?: SectionAction;
};

/** Part of a team in its order, with a few stats each. A name opens that player's card. */
export function RosterStatsTile({ title, rows, columns, action }: Props) {
    const players = useMemo(() => rows.map(({ player }) => player), [rows]);
    const links = useCardLinks(players, true);
    return (
        <SectionCard title={title} action={action}>
            <table className="w-full text-[12px] whitespace-nowrap tabular-nums">
                <thead>
                    <tr className="text-(--text-tertiary) border-b border-(--divider)">
                        <th scope="col" className="text-right font-semibold py-1.5 pl-1 pr-2">#</th>
                        <th scope="col" className="text-left font-semibold py-1.5 px-2">Name</th>
                        <th scope="col" className="text-left font-semibold py-1.5 px-2">Pos</th>
                        {columns.map(key => <th key={key} scope="col" className="text-right font-semibold py-1.5 px-2">{COLUMN_LABELS[key] ?? key.toUpperCase()}</th>)}
                    </tr>
                </thead>
                <tbody>
                    {rows.map(({ player, spot, position }) => {
                        const record = links.recordFor(player);
                        return (
                            <tr key={player.id} className="border-b border-(--divider)/50 last:border-b-0">
                                <td className="text-right py-1.5 pl-1 pr-2 text-(--text-tertiary)">{spot}</td>
                                <td className="w-full max-w-0 py-1.5 px-2">
                                    <button
                                        type="button"
                                        disabled={!record}
                                        onClick={() => record && links.open(record.card_id, record.source, player.stats)}
                                        className="block max-w-full truncate font-bold text-(--text-primary) enabled:cursor-pointer enabled:hover:underline"
                                    >
                                        {player.name}
                                    </button>
                                </td>
                                <td className="py-1.5 px-2 text-(--text-secondary)">{position}</td>
                                {columns.map(key => <td key={key} className="text-right py-1.5 px-2 text-(--text-primary)">{formatStat(key, player.stats[key])}</td>)}
                            </tr>
                        );
                    })}
                </tbody>
            </table>
            <SimCardModal links={links} />
        </SectionCard>
    );
}
