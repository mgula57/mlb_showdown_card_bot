import { useEffect, useRef, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { FaTriangleExclamation } from 'react-icons/fa6';
import type { LeagueSlot, LeagueTeam, LeagueTeamPreview, TeamPointsGroup } from '../../api/leagues';
import { NEUTRAL_TEAM_COLOR } from '../../functions/colors';
import { getLastName } from '../../functions/names';
import { ActionMenu, type MenuAction } from '../shared/ActionMenu';
import { CardFan, type FanCard } from '../shared/CardFan';
import { Plate } from '../shared/Plate';
import { TeamFieldBackdrop, TeamFieldName } from '../team_builder/TeamColorField';
import type { Accolades } from './accolades';
import { AccoladePlates } from './TeamAccolades';
import { leagueInitials } from './leagueUi';
import { SeatAvatar } from './SeatAvatar';

/** A grid of team tiles, as many across as fit. */
export const TEAM_TILE_GRID_CLASS = 'grid gap-3 grid-cols-[repeat(auto-fill,minmax(min(100%,15rem),1fr))]';

const POINTS_GROUPS: { group: TeamPointsGroup; label: string; title: string; fill: string }[] = [
    { group: 'lineup', label: 'Lineup', title: 'Lineup and bench', fill: 'bg-(--showdown-red-fill)' },
    { group: 'rotation', label: 'Rotation', title: 'Rotation', fill: 'bg-(--showdown-blue-fill)' },
    { group: 'bullpen', label: 'Pen', title: 'Bullpen', fill: 'bg-(--text-tertiary)' },
];

const BLANK_HAND: FanCard[] = [0, 1, 2].map(i => ({ key: `blank-${i}`, name: null, thumbnail_path: null }));

type LeagueTeamTileProps = {
    slot: LeagueSlot;
    /** The viewer runs it, which makes it stand out. */
    isMine: boolean;
    /** The team it has now. Left out before there's one. */
    team?: Pick<LeagueTeam, 'team_id' | 'name' | 'abbreviation' | 'primary_color' | 'secondary_color' | 'logo_url'>;
    /** The team's page. Left out when the viewer can't open it. */
    teamPath?: string;
    /** Left out while it loads, or for a team the viewer can't look into. */
    preview?: LeagueTeamPreview;
    /** Called when the tile comes on screen, to load its card images. */
    onVisible: (preview: LeagueTeamPreview) => void;
    /** Who the manager is to the league: "Commissioner". */
    role: string;
    /** What the team is waiting on or doing, e.g. "No team yet" or "Drafting". Goes over the cards until they have images. */
    status?: string;
    /** Its club, division and card limit. */
    placement: string[];
    /** What its manager has won with it. Null before its first finished season. */
    accolades: Accolades | null;
    /** How many reasons it can't play, and what opens them. */
    problemCount: number;
    onShowProblems: () => void;
    /** The one thing to do with it now, if there is one. */
    primaryAction?: ReactNode;
    /** Everything else, behind the "⋯" button. */
    actions: MenuAction[];
    isBusy: boolean;
};

/** A team in the league's Teams tab, dealt as a hand of its three best cards on the team's color, with where its
 *  points go and, along the bottom, who runs it and what can be done with it. */
export function LeagueTeamTile({
    slot, isMine, team, teamPath, preview, onVisible, role, status, placement, accolades, problemCount, onShowProblems, primaryAction, actions, isBusy,
}: LeagueTeamTileProps) {
    const tileRef = useRef<HTMLDivElement>(null);
    const primary = team?.primary_color || NEUTRAL_TEAM_COLOR;

    useEffect(() => {
        const tile = tileRef.current;
        if (!tile || !preview) return;
        const observer = new IntersectionObserver(entries => {
            if (!entries.some(entry => entry.isIntersecting)) return;
            onVisible(preview);
            observer.disconnect();
        });
        observer.observe(tile);
        return () => observer.disconnect();
    }, [preview, onVisible]);

    const topCards = preview?.top_cards ?? [];
    // Cards get images once the roster is full. Until then the tile says what the team is up to over a blank hand
    const hasImages = topCards.some(card => card.thumbnail_path);
    const hand = hasImages ? topCards.map(card => ({ ...card, key: card.card_id })) : BLANK_HAND;
    const field = (
        <>
            <TeamFieldBackdrop primary={primary} />
            <div className="relative p-2 pb-0">
                <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 flex-1">
                        <TeamFieldName abbreviation={team?.abbreviation ?? leagueInitials(slot.display_name)} name={team?.name ?? slot.display_name} primary={primary} logoUrl={team?.logo_url} />
                    </div>
                    <div className="flex flex-col items-end gap-1 shrink-0">
                        {preview && preview.points > 0 && <Plate variant="onField" size="sm">{preview.points.toLocaleString()} PT.</Plate>}
                        {status && hasImages && <Plate variant="onField" size="sm">{status}</Plate>}
                    </div>
                </div>
                <div className="relative w-full aspect-5/4">
                    <div className={`absolute inset-0 ${hasImages ? '' : 'opacity-40'}`}>
                        <CardFan images={hand} blankColor={primary} />
                    </div>
                    {!hasImages && status && (
                        <div className="absolute inset-0 z-10 flex items-center justify-center">
                            <span className="max-w-full truncate px-3 py-2 rounded-plate bg-(--field-ink) text-white font-display-upright uppercase text-[20px] leading-none">{status}</span>
                        </div>
                    )}
                </div>
            </div>
            <div className="relative z-10 mt-auto h-6 flex items-center justify-center px-2 bg-(--field-ink) text-white text-[11px] font-semibold">
                <span className="truncate">{topCards.map(card => getLastName(card.name)).join(' · ')}</span>
            </div>
        </>
    );
    const fieldClass = 'group relative isolate flex-1 flex flex-col overflow-hidden';

    return (
        <div ref={tileRef} className={`min-w-0 flex flex-col overflow-hidden rounded-trading-card border-[3px] border-(--card-edge) bg-(--background-secondary) ${isMine ? 'ring-3 ring-(--showdown-red)' : 'ring-1 ring-(--rule-strong)'}`}>
            {teamPath && team ? (
                <Link
                    to={teamPath}
                    aria-label={`View ${team.name}`}
                    className={`${fieldClass} focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-white`}
                    style={{ backgroundColor: primary }}
                >
                    {field}
                </Link>
            ) : (
                <div className={fieldClass} style={{ backgroundColor: primary }}>{field}</div>
            )}
            <PointsSplit preview={preview} />
            <div className="flex flex-col gap-2 p-2">
                <div className="flex items-center gap-2 min-w-0">
                    <SeatAvatar name={slot.display_name} avatarUrl={slot.avatar_url} isCpu={!slot.user_id} size={28} />
                    <div className="flex-1 min-w-0">
                        <div className="text-[13px] font-bold text-(--text-primary) truncate">{slot.display_name}</div>
                        <div className="text-[11px] text-(--text-tertiary) truncate" title={[role, ...placement].join(' · ')}>{[role, ...placement].join(' · ')}</div>
                    </div>
                    {isMine && <Plate variant="navy" size="sm">You</Plate>}
                    <ActionMenu label={`Actions for ${team?.name ?? slot.display_name}`} actions={actions} disabled={isBusy} />
                </div>
                {accolades && (
                    <div className="flex flex-wrap items-center gap-1"><AccoladePlates accolades={accolades} leagueId={slot.league_id} isShort /></div>
                )}
                {(problemCount > 0 || primaryAction) && (
                    <div className="flex flex-wrap items-center gap-2">
                        {problemCount > 0 && (
                            <button type="button" onClick={onShowProblems} className="cursor-pointer" title="See what keeps this team from playing">
                                <Plate variant="red" size="md"><FaTriangleExclamation /> {problemCount} problem{problemCount === 1 ? '' : 's'}</Plate>
                            </button>
                        )}
                        {primaryAction}
                    </div>
                )}
            </div>
        </div>
    );
}

/** What share of the team's points goes to each part of it. Keeps its height while there's nothing to split. */
function PointsSplit({ preview }: { preview?: LeagueTeamPreview }) {
    const total = preview ? POINTS_GROUPS.reduce((sum, { group }) => sum + preview.points_by_group[group], 0) : 0;
    const share = (group: TeamPointsGroup) => (preview && total > 0 ? Math.round(100 * preview.points_by_group[group] / total) : 0);
    return (
        <div className="flex flex-col gap-1 px-2 pt-2">
            <div aria-hidden className="h-1.5 flex gap-px overflow-hidden rounded-plate bg-(--background-tertiary)">
                {total > 0 && POINTS_GROUPS.map(({ group, fill }) => <span key={group} className={fill} style={{ width: `${share(group)}%` }} />)}
            </div>
            <div className="flex items-center justify-between gap-2 text-[10px] font-medium tabular-nums text-(--text-tertiary)">
                {POINTS_GROUPS.map(({ group, label, title, fill }) => (
                    <span key={group} className="flex items-center gap-1 whitespace-nowrap" title={total > 0 ? `${title}: ${preview?.points_by_group[group].toLocaleString()} PT.` : title}>
                        <span aria-hidden className={`size-1.5 rounded-plate ${fill}`} />
                        {label}{total > 0 && ` ${share(group)}%`}
                    </span>
                ))}
            </div>
        </div>
    );
}

/** A seat nobody has yet, in a team tile's place. */
export function OpenSeatTile({ note }: { note?: string }) {
    return (
        <div className="min-h-40 flex flex-col items-center justify-center gap-1 p-4 text-center rounded-trading-card border-2 border-dashed border-(--divider) text-(--text-tertiary)">
            <span className="text-[13px] font-semibold">Open seat</span>
            {note && <span className="text-[11px]">{note}</span>}
        </div>
    );
}
