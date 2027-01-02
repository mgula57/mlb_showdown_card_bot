import type { CSSProperties, ReactNode } from 'react';
import { FaCircle, FaRobot, FaStar } from 'react-icons/fa6';
import type { LeagueListItem, LeagueListTeam } from '../../api/leagues';
import { getContrastTextColor, NEUTRAL_TEAM_COLOR, NEUTRAL_TEAM_COLOR_SECONDARY } from '../../functions/colors';
import { ordinal } from '../../functions/formatters';
import { FramedTile } from '../shared/FramedTile';
import { Heading } from '../shared/Heading';
import { Plate } from '../shared/Plate';
import { SetBadgeRow } from '../shared/SetBadge';
import { LeagueColorRule, LeagueMark } from './LeagueLook';
import { COMMISSIONER_ROLE_LABEL, SEASON_STATUS_LABEL, commissionerRole, readyCount, seasonName, waitingLabel } from './leagueUi';
import { leagueSets } from './ruleHelpers';
import { TestSeasonPlate } from './season/SeasonLabel';

/** Tile frame shared by LeagueItem and its skeleton. It fills its grid cell, since the pennant
 *  row needs the width of a full league. */
const TILE_FRAME = 'w-full h-60 rounded-trading-card';

/** A pennant's drop as a percentage of the row's height. The worst record in the league hangs at
 *  `min` and the best at `max`, so a close race still shows; `rest` is before any games are played.
 *  `min` leaves room for an abbreviation and a picture. */
const PENNANT_DROP = { min: 68, rest: 76, max: 100 };

/** Long banner with a point at the bottom. */
const PENNANT_SHAPE = 'polygon(0 0, 100% 0, 100% calc(100% - 12px), 50% 100%, 0 calc(100% - 12px))';

/** Hovering a tile stirs the pennants: each swings the opposite way to its neighbor, in a ripple. */
const PENNANT_SWAY = { degrees: 3, staggerMs: 25 };

function pennantDrop(team: LeagueListTeam, teams: LeagueListTeam[]): number {
    if (team.is_champion || team.is_on_the_clock) return PENNANT_DROP.max;
    const played = teams.filter(t => t.wins + t.losses > 0);
    if (played.length === 0) return PENNANT_DROP.rest;
    const pcts = played.map(t => t.win_pct);
    const low = Math.min(...pcts);
    const high = Math.max(...pcts);
    if (high === low) return PENNANT_DROP.rest;
    return PENNANT_DROP.min + (PENNANT_DROP.max - PENNANT_DROP.min) * (team.win_pct - low) / (high - low);
}

const recordLabel = (team: LeagueListTeam) => `${team.wins}-${team.losses}`;

/** Your standing with an open league you could join, in place of the season status. */
function requestPlate(league: LeagueListItem) {
    if (league.my_request_status === 'pending') return <Plate variant="navy" size="sm">Requested</Plate>;
    if (league.requires_approval) return <Plate variant="outline" size="sm">Needs approval</Plate>;
    return <Plate variant="success" size="sm">Open</Plate>;
}

type LeagueItemProps = {
    league: LeagueListItem;
    /** The viewer, to pick out their team and their turn on the clock. */
    userId: string | undefined;
    /** Listed as one to join rather than one of the viewer's own. */
    isJoinable?: boolean;
    onClick: () => void;
};

/** League tile for the Leagues list: the pennant race. Every seat hangs a pennant from the rail in
 *  its team's colors, longest for the best record, over the league's own logo, colors and name and
 *  where its season is.
 *  Open seats hang empty until someone takes them. A big league hangs only its leaders and the
 *  viewer's team. */
export function LeagueItem({ league, userId, isJoinable = false, onClick }: LeagueItemProps) {
    const { teams, settings } = league;
    const myRole = commissionerRole(league, userId);
    const myTeam = teams.find(team => team.user_id === userId) ?? null;
    const myRank = myTeam ? teams.indexOf(myTeam) + 1 : 0;
    const hasRecords = league.games_played > 0;

    return (
        <FramedTile onClick={onClick} className={TILE_FRAME}>
            {/* Pennants on the silver card-back field */}
            <div className="relative flex-1 min-h-0 bg-(--release-tile-field) bg-pinstripe">
                <div className="absolute top-1 inset-x-1 z-1 flex items-start justify-between gap-1">
                    <div className="flex flex-wrap gap-1">
                        {league.current_season_number !== null && (
                            <Plate variant="ink" size="sm" className="max-w-36">
                                <span className="truncate">{seasonName({ season_number: league.current_season_number, name: league.current_season_name })}</span>
                            </Plate>
                        )}
                        {league.current_season_is_test && <span className="inline-flex bg-(--background-secondary)"><TestSeasonPlate /></span>}
                        {myRole && <Plate variant="outline" size="sm" className="bg-(--background-secondary)">{COMMISSIONER_ROLE_LABEL[myRole]}</Plate>}
                    </div>
                    <SetBadgeRow sets={leagueSets(league)} />
                </div>
                <PennantRow league={league} myTeamId={myTeam?.team_id ?? null} />
            </div>

            {/* Details */}
            <LeagueColorRule league={league} className="shrink-0" />
            <div className="relative flex flex-col gap-1.5 px-2 py-2 bg-(--background-secondary)">
                <div className="flex items-center gap-2">
                    <LeagueMark league={league} size="sm" />
                    <div className="flex-1 min-w-0"><Heading level="section" as="div" fit>{league.name}</Heading></div>
                </div>
                <div className="flex items-center justify-between gap-2 min-w-0">
                    <div className="flex items-center gap-1 min-w-0">
                        {isJoinable ? requestPlate(league) : <SeasonPlate league={league} isMyPick={!!myTeam?.is_on_the_clock} needsMyLineup={teams.some(team => team.user_id === userId && !team.is_ready)} />}
                    </div>
                    <SeasonProgress league={league} />
                </div>
                <div className="flex items-center justify-between gap-2 text-[11px] font-medium tabular-nums text-(--text-tertiary)">
                    <span className="min-w-0 truncate">
                        {!myTeam && !myRole && league.commissioner_name && `Run by ${league.commissioner_name}`}
                        {myTeam && `${myTeam.name}${hasRecords ? ` · ${recordLabel(myTeam)} · ${ordinal(myRank)} of ${teams.length}` : ''}`}
                    </span>
                    <span className="shrink-0">
                        {settings.roster_size} cards{settings.pts_cap ? ` · ${settings.pts_cap.toLocaleString()} PT. cap` : ''}
                    </span>
                </div>
            </div>
        </FramedTile>
    );
}

/** A league with more seats than this is cut down to `CUT_PENNANTS`, since a pennant each would be
 *  too narrow for an abbreviation. */
const MAX_PENNANTS = 14;
const CUT_PENNANTS = 10;

type PennantLineup = {
    teams: LeagueListTeam[];
    /** The viewer's team, when it isn't among `teams`. Hangs apart from them. */
    myTeam: LeagueListTeam | null;
    takenSeats: number;
    openSeats: number;
    /** Seats left off the rail. */
    hiddenSeats: number;
};

/** Teams in the order they matter now: from the one on the clock through the snake while a draft
 *  is on, otherwise as they came (standings order, or draft order before any games). */
function pennantOrder({ teams, draft_pick }: LeagueListItem): LeagueListTeam[] {
    if (draft_pick === null) return teams;
    // Two rounds always include every team. The set drops the repeats where the snake turns.
    const upcoming = Array.from({ length: teams.length * 2 }, (_, i) => {
        const index = draft_pick - 1 + i;
        const slot = index % teams.length;
        const isReversed = Math.floor(index / teams.length) % 2 === 1;
        return teams[isReversed ? teams.length - 1 - slot : slot];
    });
    return [...new Set(upcoming)];
}

/** Which seats hang a pennant: all of them, or in a big league the leaders and the viewer's team. */
function pennantLineup(league: LeagueListItem, myTeamId: string | null): PennantLineup {
    const { teams, settings, member_count } = league;
    const takenSeats = teams.length > 0 ? 0 : member_count;
    const openSeats = Math.max(0, settings.team_count - teams.length - takenSeats);
    const seatCount = teams.length + takenSeats + openSeats;
    if (seatCount <= MAX_PENNANTS) return { teams, myTeam: null, takenSeats, openSeats, hiddenSeats: 0 };

    // No teams yet, so show how full the league is, never quite full or empty unless it really is.
    if (teams.length === 0) {
        const scaled = Math.round(CUT_PENNANTS * takenSeats / seatCount);
        const taken = Math.min(Math.max(scaled, takenSeats > 0 ? 1 : 0), CUT_PENNANTS - (openSeats > 0 ? 1 : 0));
        return { teams, myTeam: null, takenSeats: taken, openSeats: CUT_PENNANTS - taken, hiddenSeats: 0 };
    }

    const ordered = pennantOrder(league);
    const myTeam = ordered.slice(CUT_PENNANTS).find(team => team.team_id === myTeamId) ?? null;
    const shown = ordered.slice(0, myTeam ? CUT_PENNANTS - 1 : CUT_PENNANTS);
    const shownOpen = Math.min(openSeats, CUT_PENNANTS - shown.length - (myTeam ? 1 : 0));
    return { teams: shown, myTeam, takenSeats: 0, openSeats: shownOpen, hiddenSeats: seatCount - CUT_PENNANTS };
}

/** The rail and its pennants. Before the first draft there are no teams yet, so taken seats hang
 *  plain navy pennants. */
function PennantRow({ league, myTeamId }: { league: LeagueListItem; myTeamId: string | null }) {
    const { teams, myTeam, takenSeats, openSeats, hiddenSeats } = pennantLineup(league, myTeamId);
    const swayStyle = (index: number) => ({
        '--sway': `${index % 2 === 0 ? PENNANT_SWAY.degrees : -PENNANT_SWAY.degrees}deg`,
        transitionDelay: `${index * PENNANT_SWAY.staggerMs}ms`,
    } as CSSProperties);
    // Lengths compare against the whole league, not just the teams shown
    const teamPennant = (team: LeagueListTeam, index: number) => (
        <PennantHanger key={team.team_id} style={swayStyle(index)} pulse={team.is_on_the_clock}>
            <TeamPennant team={team} drop={pennantDrop(team, league.teams)} isMine={team.team_id === myTeamId} />
        </PennantHanger>
    );

    return (
        <div aria-hidden className="absolute top-8 bottom-2 inset-x-0">
            <div className="absolute top-0 inset-x-0 h-0.5 bg-(--rule-strong)" />
            <div className="absolute inset-x-3 top-0.5 bottom-0 flex justify-center gap-1">
                {teams.map(teamPennant)}
                {Array.from({ length: takenSeats }, (_, i) => (
                    <PennantHanger key={`taken-${i}`} style={swayStyle(i)}>
                        <div className="w-full bg-(--showdown-blue-fill)" style={{ height: `${PENNANT_DROP.rest}%`, clipPath: PENNANT_SHAPE }} />
                    </PennantHanger>
                ))}
                {Array.from({ length: openSeats }, (_, i) => (
                    <PennantHanger key={`open-${i}`} style={swayStyle(teams.length + takenSeats + i)}>
                        <div className="w-full bg-(--rule-strong)/20" style={{ height: `${PENNANT_DROP.min}%`, clipPath: PENNANT_SHAPE }} />
                    </PennantHanger>
                ))}
                {myTeam && <span className="w-1.5 shrink-0" />}
                {myTeam && teamPennant(myTeam, teams.length + openSeats)}
                {hiddenSeats > 0 && (
                    <Plate variant="outline" size="sm" className="shrink-0 self-start mt-1.5 bg-(--background-secondary)">+{hiddenSeats}</Plate>
                )}
            </div>
        </div>
    );
}

/** One seat's slot on the rail, hinged at the top. The hard shadow sits out here because a
 *  pennant's own clip path would cut it off. */
function PennantHanger({ children, style, pulse = false }: { children: ReactNode; style: CSSProperties; pulse?: boolean }) {
    return (
        <div
            className={`
                flex-1 min-w-0 max-w-11 h-full origin-top drop-shadow-[0_2px_0_rgb(0_0_0/0.25)]
                transition-[rotate] duration-300 ease-out [@media(hover:hover)]:group-hover:rotate-(--sway)
                ${pulse ? 'animate-pulse' : ''}
            `}
            style={style}
        >
            {children}
        </div>
    );
}

/** A team's pennant, trimmed in the white card edge so dark team colors hold up on the dark field. */
function TeamPennant({ team, drop, isMine }: { team: LeagueListTeam; drop: number; isMine: boolean }) {
    const primary = team.primary_color || NEUTRAL_TEAM_COLOR;
    return (
        <div className="w-full bg-(--card-edge) p-px" style={{ height: `${drop}%`, clipPath: PENNANT_SHAPE }}>
            <div
                className="flex flex-col items-center gap-1 h-full"
                style={{ backgroundColor: primary, color: getContrastTextColor(primary), clipPath: PENNANT_SHAPE }}
            >
                <span className="h-1 w-full shrink-0" style={{ backgroundColor: team.secondary_color || NEUTRAL_TEAM_COLOR_SECONDARY }} />
                <span className="font-display-upright uppercase text-[12px] leading-none tracking-wide [writing-mode:vertical-rl]">
                    {team.abbreviation}
                </span>
                <PennantEmblem team={team} isMine={isMine} />
            </div>
        </div>
    );
}

/** What sits at a pennant's point: the champion's star, or else the team's logo, its manager's avatar
 *  or a robot for a CPU team. The viewer's own is ringed in white, or a white diamond without a picture. */
function PennantEmblem({ team, isMine }: { team: LeagueListTeam; isMine: boolean }) {
    if (team.is_champion) {
        return (
            <span className="flex items-center justify-center size-3.5 mt-auto mb-3 shrink-0 rounded-plate bg-(--field-ink) text-(--gold)">
                <FaStar className="size-2.5" />
            </span>
        );
    }
    const picture = team.logo_url ?? team.avatar_url;
    if (picture) {
        return (
            <img
                src={picture}
                alt=""
                loading="lazy"
                className={`size-4 mt-auto mb-2.5 shrink-0 object-cover ${team.logo_url ? 'rounded-plate' : 'rounded-full'} ${isMine ? 'ring-2 ring-(--card-edge)' : ''}`}
            />
        );
    }
    if (team.user_id === null) return <FaRobot className="size-3.5 mt-auto mb-2.5 shrink-0" />;
    if (isMine) return <span className="size-2 mt-auto mb-3.5 shrink-0 rotate-45 bg-(--card-edge) ring-1 ring-(--field-ink)" />;
    return null;
}

function SeasonPlate({ league, isMyPick, needsMyLineup }: { league: LeagueListItem; isMyPick: boolean; needsMyLineup: boolean }) {
    const status = league.current_season_status;
    if (!status) return <Plate variant="outline" size="sm">{waitingLabel(league.settings)}</Plate>;
    if (isMyPick) return <Plate variant="navy" size="sm">Your pick</Plate>;
    if (status === 'setup' && needsMyLineup) return <Plate variant="navy" size="sm">Finalize your roster</Plate>;
    if (status === 'drafting') {
        return (
            <Plate variant="red" size="sm">
                <FaCircle className="animate-pulse w-1.5 h-1.5" />
                {SEASON_STATUS_LABEL.drafting}
            </Plate>
        );
    }
    return <Plate variant={status === 'regular' || status === 'postseason' ? 'ink' : 'outline'} size="sm">{SEASON_STATUS_LABEL[status]}</Plate>;
}

/** How far along things are, opposite the status plate: picks, teams ready, games, or who won it all. */
function SeasonProgress({ league }: { league: LeagueListItem }) {
    const { teams, draft_pick, draft_total_picks, games_played, games_per_team, current_season_status: status } = league;
    const champion = teams.find(team => team.is_champion);
    const text = league.has_replay ? 'New games to watch'
        : !status ? `${league.member_count}/${league.settings.team_count} teams`
        : draft_pick !== null ? `Pick ${draft_pick} of ${draft_total_picks}`
        : status === 'setup' ? `${readyCount(teams).join(' of ')} ready`
        : champion ? `${champion.abbreviation} won it all`
        : status === 'regular' && games_per_team ? `${games_played} of ${games_per_team} games`
        : null;
    if (!text) return null;
    return <span className="shrink-0 text-[11px] font-semibold tabular-nums text-(--text-secondary)">{text}</span>;
}

/** Loading placeholder sized to match LeagueItem. */
export function LeagueItemSkeleton() {
    return <div aria-hidden className={`${TILE_FRAME} border-2 border-(--divider) bg-(--background-tertiary) animate-pulse`} />;
}

export default LeagueItem;
