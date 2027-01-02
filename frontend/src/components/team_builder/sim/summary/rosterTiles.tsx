import type { SeasonSimSummary, SimStatLine } from '../../../../api/sim';
import { realCardId } from '../../../../domain/adapters/simBoxscore';
import type { SectionAction } from '../SectionCard';
import { RosterStatsTile, type RosterRow } from './RosterStatsTile';
import type { SummaryTile } from './SummaryTileGrid';

const LINEUP_COLUMNS = ['ba', 'ops', 'hr'];
const PITCHING_COLUMNS = ['era', 'whip', 'ip'];

type Options = {
    summary: SeasonSimSummary;
    teamKey: string;
    /** The team's own stat lines. */
    players: SimStatLine[];
    /** Put before each title, like "Your". */
    owner?: string;
    action?: SectionAction;
};

/** A team's batting order, and its rotation then bullpen, with their stats. None for a season saved without its
 *  rosters, which is every older one. */
export function rosterTiles({ summary, teamKey, players, owner, action }: Options): SummaryTile[] {
    const snapshot = summary.club_rosters?.[teamKey];
    if (!snapshot) return [];
    // By type too, since a two-way player has a line for each
    const lineFor = (type: 'Hitter' | 'Pitcher', cardId: string) => players.find(player => player.player_type === type && realCardId(player.id) === cardId);

    const lineup = [...(snapshot.lineup?.slots ?? [])].sort((a, b) => a.batting_order - b.batting_order).flatMap((slot): RosterRow[] => {
        const player = lineFor('Hitter', slot.card_id);
        return player ? [{ player, spot: slot.batting_order, position: slot.field_position }] : [];
    });
    const rotation = snapshot.rotation.flatMap(({ card_id }, i): RosterRow[] => {
        const player = lineFor('Pitcher', card_id);
        return player ? [{ player, spot: i + 1, position: 'SP' }] : [];
    });
    const starters = new Set(rotation.map(({ player }) => player));
    const bullpen = players
        .filter(player => player.player_type === 'Pitcher' && !starters.has(player) && (player.stats.ip ?? 0) > 0)
        .sort((a, b) => b.stats.ip - a.stats.ip)
        .map((player): RosterRow => ({ player, position: player.position === 'CLOSER' ? 'CL' : 'RP' }));

    const tile = (id: string, name: string, rows: RosterRow[], columns: string[]): SummaryTile[] => {
        const title = owner ? `${owner} ${name}` : name;
        return rows.length > 0 ? [{ id, title, width: 6, content: <RosterStatsTile title={title} rows={rows} columns={columns} action={action} /> }] : [];
    };
    return [
        ...tile('lineup', snapshot.source === 'most_used' ? 'Most-Used Lineup' : 'Lineup', lineup, LINEUP_COLUMNS),
        ...tile('pitching', 'Pitching Staff', [...rotation, ...bullpen], PITCHING_COLUMNS),
    ];
}
