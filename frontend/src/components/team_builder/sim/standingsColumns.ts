import type { ReactNode } from 'react';
import type { SimTeamRecord } from '../../../api/sim';

/** A column of `SimStandingsTable`, after the team. */
export type StandingsColumn = {
    label: string;
    /** Spelled out on hover when the label is short for something. */
    title?: string;
    value: (record: SimTeamRecord) => ReactNode;
    /** Its text color, when it isn't the usual one. */
    className?: string;
    /** Left out when the table's container is narrow. Needs an `@container` around it. */
    isWideOnly?: boolean;
};

export const WIN_LOSS_COLUMN: StandingsColumn = { label: 'W-L', className: 'text-(--text-primary)', value: record => `${record.wins}-${record.losses}` };

export const GAMES_BACK_COLUMN: StandingsColumn = { label: 'GB', title: 'Games back', value: record => record.games_back || '-' };

export const POINTS_COLUMN: StandingsColumn = { label: 'Pts', title: 'Roster points', value: record => record.points };
