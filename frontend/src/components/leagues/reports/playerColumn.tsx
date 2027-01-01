import type { ColumnDef } from '@tanstack/react-table';
import type { LeagueTeamReport, ReportCardIdentity } from '../../../api/leagues';
import CardIdentityCell from '../../cards/card_elements/CardIdentityCell';
import { playerCardName } from './reportLabels';

/** The card a report row is about, in its team's colors. */
export function playerColumn<Row extends ReportCardIdentity>(team: Pick<LeagueTeamReport['team'], 'primary_color' | 'secondary_color'>): ColumnDef<Row, unknown> {
    return {
        id: 'name', accessorFn: card => card.name, header: 'Player',
        cell: ({ row: { original: card } }) => (
            <CardIdentityCell
                hasCard name={playerCardName(card)} points={card.points}
                isPitcher={card.player_type === 'Pitcher'} command={card.command} team={card.card_team}
                primaryColor={team.primary_color} secondaryColor={team.secondary_color}
            />
        ),
    };
}
