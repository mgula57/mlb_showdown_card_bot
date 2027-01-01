import { useMemo, type ReactNode } from 'react';
import type { SimStatLine } from '../../../../api/sim';
import { SimCardModal } from '../SimCardModal';
import { COLUMN_LABELS, formatStat } from '../simStatColumns';
import { useCardLinks } from '../useCardLinks';

/** Players by the one number that sums up their season, hitters' OPS in red and pitchers' ERA in navy. Each opens
 *  its card. */
export function PlayerStatTiles({ entries }: { entries: { player: SimStatLine; caption: ReactNode }[] }) {
    const players = useMemo(() => entries.map(({ player }) => player), [entries]);
    const links = useCardLinks(players, true);
    return (
        <>
            <div className="grid grid-cols-[repeat(auto-fit,minmax(5.5rem,1fr))] gap-2">
                {entries.map(({ player, caption }, i) => {
                    const isPitcher = player.player_type === 'Pitcher';
                    const statKey = isPitcher ? 'era' : 'ops';
                    const record = links.recordFor(player);
                    return (
                        <button
                            key={`${player.id}-${i}`}
                            type="button"
                            disabled={!record}
                            onClick={() => record && links.open(record.card_id, record.source, player.stats)}
                            className="group flex flex-col gap-1.5 min-w-0 text-left enabled:cursor-pointer"
                        >
                            <span className={`flex flex-col justify-end w-full h-20 rounded-card p-2 text-white transition-[filter] group-enabled:group-hover:brightness-110 ${isPitcher ? 'bg-(--showdown-blue-fill)' : 'bg-(--showdown-red-fill)'}`}>
                                <span className="font-display-upright text-[28px] leading-none tabular-nums">{formatStat(statKey, player.stats[statKey])}</span>
                                <span className="text-[11px]">{COLUMN_LABELS[statKey] ?? statKey.toUpperCase()}</span>
                            </span>
                            <span className="min-w-0 text-[12px] leading-tight">
                                <span className="block font-bold text-(--text-primary)">{player.name}</span>
                                <span className="text-(--text-tertiary)">{caption}</span>
                            </span>
                        </button>
                    );
                })}
            </div>
            <SimCardModal links={links} />
        </>
    );
}
