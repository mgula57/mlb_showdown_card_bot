import { useMemo } from 'react';
import type { SimStatLine } from '../../../../api/sim';
import { SectionCard, type SectionAction } from '../SectionCard';
import { regularHitters, regularPitchers } from './playerLeaders';
import { PlayerStatTiles } from './PlayerStatTiles';

const HITTER_COUNT = 3;
const PITCHER_COUNT = 2;

/** A team's best hitters by OPS and pitchers by ERA. */
export function TopPerformersTile({ players, action }: { players: SimStatLine[]; action?: SectionAction }) {
    const performers = useMemo(
        () => [...regularHitters(players).slice(0, HITTER_COUNT), ...regularPitchers(players).slice(0, PITCHER_COUNT)]
            .map(player => ({ player, caption: `${player.position ? `${player.position} · ` : ''}${player.points} PT.` })),
        [players],
    );
    return (
        <SectionCard title="Top Performers" action={action}>
            {performers.length > 0
                ? <PlayerStatTiles entries={performers} />
                : <p className="text-[13px] text-(--text-tertiary) py-2">No player stats to show.</p>}
        </SectionCard>
    );
}
