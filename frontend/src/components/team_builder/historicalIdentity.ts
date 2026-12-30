// League team-colors for the All-Star tiles / detail header.
export const ASG_COLORS: Record<string, { primary: string; secondary: string }> = {
    AL: { primary: 'rgb(200,16,46)', secondary: 'rgb(255,255,255)' },
    NL: { primary: 'rgb(0,45,114)', secondary: 'rgb(255,255,255)' },
};

/** Display identity for an All-Star team — shared by the tile and the full-detail header overlay. */
export function asgIdentity(season: string | number, league: string) {
    return {
        abbr: league,
        name: `${season} ${league} All-Stars`,
        primary_color: ASG_COLORS[league]?.primary,
        secondary_color: ASG_COLORS[league]?.secondary,
    };
}

/** Identity carried on navigation so the detail view can render colors/name without re-resolving. */
export type HistoricalNavState = {
    abbr: string;
    name: string;
    primary_color?: string;
    secondary_color?: string;
};
