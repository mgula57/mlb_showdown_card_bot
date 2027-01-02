import { useMemo } from 'react';
import type { SimStatLine } from '../../../../api/sim';
import { SectionCard, type SectionAction } from '../SectionCard';
import { formatStat } from '../simStatColumns';
import { regularHitters, regularPitchers } from './playerLeaders';
import { PlayerStatTiles } from './PlayerStatTiles';

const SHOWN_EACH = 3;

/** The counting stats behind a player's OPS or ERA. Relievers go by saves once they have any. */
function countingStats({ player_type, stats }: SimStatLine): string {
    const stat = (key: string) => formatStat(key, stats[key] ?? 0);
    if (player_type !== 'Pitcher') return `${stat('hr')} HR, ${stat('rbi')} RBI`;
    return `${stats.sv ? `${stat('sv')} SV` : `${stat('wins')}-${stat('losses')}`}, ${stat('ip')} IP`;
}

const toEntry = (player: SimStatLine) => ({
    player,
    caption: (
        <>
            <span className="block">{player.position ? `${player.position} · ` : ''}{player.points} PT.</span>
            <span className="block tabular-nums text-(--text-secondary)">{countingStats(player)}</span>
        </>
    ),
});

type Props = { players: SimStatLine[]; title?: string; action?: SectionAction };

/** A team's three best hitters by OPS and pitchers by ERA. */
export function TopPerformersTile({ players, title = 'Top Performers', action }: Props) {
    const groups = useMemo(() => [
        { label: 'Hitters', entries: regularHitters(players).slice(0, SHOWN_EACH).map(toEntry) },
        { label: 'Pitchers', entries: regularPitchers(players).slice(0, SHOWN_EACH).map(toEntry) },
    ].filter(({ entries }) => entries.length > 0), [players]);
    return (
        <SectionCard title={title} action={action}>
            {groups.length > 0 ? (
                <div className="flex flex-wrap gap-x-4 gap-y-3">
                    {groups.map(({ label, entries }) => (
                        <div key={label} className="flex flex-col gap-1.5 grow basis-72 min-w-0">
                            <p className="text-[11px] font-semibold text-(--text-tertiary)">{label}</p>
                            <PlayerStatTiles entries={entries} />
                        </div>
                    ))}
                </div>
            ) : <p className="text-[13px] text-(--text-tertiary) py-2">No player stats to show.</p>}
        </SectionCard>
    );
}
