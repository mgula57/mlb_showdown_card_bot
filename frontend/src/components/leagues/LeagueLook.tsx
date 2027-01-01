import type { LeagueLook } from '../../api/leagues';
import { NEUTRAL_TEAM_COLOR, NEUTRAL_TEAM_COLOR_SECONDARY } from '../../functions/colors';
import { TeamLogo } from '../team_builder/TeamLogo';
import { hasLeagueLook, leagueInitials } from './leagueUi';

type LeagueMarkProps = {
    league: LeagueLook & { name: string };
    size?: 'sm' | 'md';
    /** On a fill of the league's primary color: initials go on its secondary, so the mark still has an edge. */
    onStrip?: boolean;
    className?: string;
};

/** A league's logo, or its initials on its primary color. Nothing for a league that hasn't set a look. */
export function LeagueMark({ league, size = 'md', onStrip = false, className }: LeagueMarkProps) {
    if (!hasLeagueLook(league)) return null;
    return (
        <TeamLogo
            logoUrl={league.logo_url}
            abbreviation={leagueInitials(league.name)}
            primaryColor={onStrip ? league.secondary_color ?? NEUTRAL_TEAM_COLOR_SECONDARY : league.primary_color ?? NEUTRAL_TEAM_COLOR}
            size={size}
            className={className}
        />
    );
}

/** The league's two colors as a rule: its primary, underlined in its secondary. A plain hairline without a look. */
export function LeagueColorRule({ league, className = '' }: { league: LeagueLook; className?: string }) {
    if (!hasLeagueLook(league)) return <div aria-hidden className={`h-px bg-(--divider) ${className}`} />;
    return (
        <div aria-hidden className={`flex flex-col ${className}`}>
            <span className="h-1" style={{ backgroundColor: league.primary_color ?? NEUTRAL_TEAM_COLOR }} />
            <span className="h-0.5" style={{ backgroundColor: league.secondary_color ?? NEUTRAL_TEAM_COLOR_SECONDARY }} />
        </div>
    );
}
