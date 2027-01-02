import type { ReactNode } from 'react';

export type LeaderEntry = {
    key: string;
    rank: number;
    name: string;
    /** Under the name: the team, who runs it. */
    detail?: ReactNode;
    value: ReactNode;
    /** A quieter number in a column after the value. */
    extra?: ReactNode;
    /** On the page's own team. */
    isMine?: boolean;
    onOpen?: () => void;
};

/** A stat's best players, one to a line with the number at the right. `hasLead` sets the first apart in bigger type. */
export function LeaderList({ entries, hasLead = false }: { entries: LeaderEntry[]; hasLead?: boolean }) {
    return (
        <ol className="flex flex-col">
            {entries.map(({ key, rank, name, detail, value, extra, isMine, onOpen }, i) => {
                const isLead = hasLead && i === 0;
                return (
                    <li key={key}>
                        <button
                            type="button"
                            disabled={!onOpen}
                            onClick={onOpen}
                            className={`flex w-full items-center gap-2 rounded-control px-1 text-left text-[12px] transition-colors enabled:cursor-pointer ${isLead ? 'py-1.5' : 'py-1'} ${isMine ? 'bg-(--showdown-blue)/10 enabled:hover:bg-(--showdown-blue)/20' : 'enabled:hover:bg-(--background-tertiary)'}`}
                        >
                            <span className="w-4 shrink-0 text-right tabular-nums text-(--text-tertiary)">{rank}</span>
                            <span className="flex-1 min-w-0 flex flex-col">
                                <span className={`truncate text-(--text-primary) ${isLead ? 'text-[14px] font-bold' : 'font-semibold'}`}>{name}</span>
                                {detail && <span className="truncate text-[11px] text-(--text-tertiary)">{detail}</span>}
                            </span>
                            <span className={`shrink-0 font-display-upright leading-none tabular-nums text-(--text-primary) ${isLead ? 'text-[28px]' : 'text-[15px]'}`}>{value}</span>
                            {extra}
                        </button>
                    </li>
                );
            })}
        </ol>
    );
}
