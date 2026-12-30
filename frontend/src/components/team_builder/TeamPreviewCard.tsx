import type { CardDatabaseRecord } from '../../api/card_db/cardDatabase';
import type { TeamSource } from '../../api/userTeams';
import { CardItemCompactFromCardDatabaseRecord } from '../cards/CardItemCompact';
import { getContrastTextColor } from '../../functions/colors';
import { SetBadgeRow } from '../shared/SetBadge';
import { useAuth } from '../auth/AuthContext';
import { FaCircle, FaHatWizard, FaRobot, FaUsers, FaHeart, FaEye } from 'react-icons/fa6';
import type { ReactNode } from 'react';
import { Plate } from '../shared/Plate';
import { FitText } from '../shared/FitText';

// A minimal, source-agnostic shape so the same tile renders community teams (TeamSummary),
// historical MLB teams, and All-Star teams alike.
export type TeamPreviewData = {
    abbreviation: string;
    name: string;
    primary_color?: string | null;
    secondary_color?: string | null;
    total_points?: number;
    roster_size?: number;
    is_drafting?: boolean;
    allowed_card_sources?: string[] | null;
    /** Team provenance. */
    source?: TeamSource;
    /** Whether the team is publicly browseable. Along with `source === 'official'`, gates
     *  whether like/view stats are shown — historical/ASG tiles never set this, so it's
     *  falsy and those pills simply don't render on them. */
    is_public?: boolean;
    view_count?: number;
    like_count?: number;
    /** Showdown set(s) this team is tied to. Rendered as set-logo icons in the top-right. */
    allowed_sets?: string[] | null;
    /** Top-3 cards, hydrated on the list payload. Optional — historical tiles have none. */
    top_players?: CardDatabaseRecord[];
    /** Small ribbon in the top-left, e.g. a year or "ALL-STAR". */
    badge?: string;
    /** Admin-applied tags. The first takes the ribbon spot when there's no `badge`. */
    tags?: string[];
    /** Small line under the name (e.g. set name, roster count) shown when there are no points. */
    subtitle?: string | null;
    /** Uploaded team logo image, shown next to the abbreviation. Historical/ASG tiles have none. */
    logo_url?: string | null;
    /** Owner's user id — used to show the viewer's own avatar only on their own teams. */
    user_id?: string | null;
    /** Owner's username. Rendered as a byline; replaced by a "Your team" tag on the viewer's own. */
    creator_username?: string | null;
};

type TeamPreviewCardProps = {
    team: TeamPreviewData;
    onClick: () => void;
    /** Tile width. 'md' matches the Recent shelf; 'sm' packs more per row. */
    size?: 'sm' | 'md';
    className?: string;
};

/** "Album cover" tile for a team in the card-front style: team-color field with pinstripes and a
 *  watermark, white card edge, identity plates, and top-3 cards. */
export function TeamPreviewCard({ team, onClick, size = 'md', className = '' }: TeamPreviewCardProps) {
    const { user, userSettings } = useAuth();
    const primary = team.primary_color || 'rgb(20,20,20)';
    const onPrimary = getContrastTextColor(primary);
    const isOwnTeam = !!user && !!team.user_id && team.user_id === user.id;
    const avatarUrl = isOwnTeam ? userSettings?.avatar_url : null;
    // Curated (official), All-Star, and synthetic MLB tiles carry their own credit/badge — the
    // owner byline is only meaningful for community (user) teams.
    const isUserTeam = !team.source || team.source === 'user';
    const byline = !isUserTeam ? null
        : team.creator_username ? `@${team.creator_username}`
        : null;

    const widthClass = size === 'sm' ? 'w-40' : 'w-52';

    const slots: (CardDatabaseRecord | null)[] = [
        team.top_players?.[0] ?? null,
        team.top_players?.[1] ?? null,
        team.top_players?.[2] ?? null,
    ];
    const hasCards = slots.some(Boolean);

    const tags = team.tags ?? [];
    const ribbon = team.badge || (tags.length > 1 ? `${tags[0]} +${tags.length - 1}` : tags[0]);

    const allowedSets = team.allowed_sets ?? [];
    const showSetGrid = allowedSets.length > 0;

    // Chips on the team field: a dark stat plate for points, outline plates for everything else.
    const outlineChip = (key: string, content: ReactNode, title?: string) => (
        <Plate key={key} variant="onFieldOutline" size="sm" title={title}>{content}</Plate>
    );

    return (
        <button
            type="button"
            onClick={onClick}
            className={`
                snap-start shrink-0 relative
                ${widthClass} aspect-3/4 rounded-trading-card
                overflow-hidden
                border-[3px] border-(--card-edge) ring-1 ring-(--rule-strong)
                [@media(hover:hover)]:hover:scale-[1.025] [@media(hover:hover)]:active:scale-[0.975]
                [@media(hover:hover)]:transition-transform [@media(hover:hover)]:duration-150
                text-left
                cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-(--showdown-blue) focus-visible:ring-offset-1
                ${className}
            `}
            style={{ backgroundColor: primary }}
        >
            {/* Ballpark backdrop: faded field art, a team-color wash up top, darkening toward the roster */}
            <img
                src="/images/teams/Field.png"
                className="absolute -translate-y-25 w-full h-full object-cover object-top select-none pointer-events-none opacity-30"
                alt=""
                aria-hidden
                draggable={false}
                loading="lazy"
            />
            {/* design-ok-start: readability scrims over the field photo, not decoration */}
            <div
                aria-hidden
                className="absolute inset-0 pointer-events-none"
                style={{ background: `linear-gradient(to bottom, color-mix(in srgb, ${primary} 30%, transparent) 0%, color-mix(in srgb, ${primary} 15%, transparent) 55%, transparent 75%)` }}
            />
            <div
                aria-hidden
                className="absolute inset-0 pointer-events-none"
                style={{ background: 'linear-gradient(to top, rgb(0 0 0 / 0.92) 0%, rgb(0 0 0 / 0.7) 35%, transparent 60%)' }}
            />
            {/* design-ok-end */}

            <div className="absolute top-1.5 left-1.5 z-20 flex flex-col items-start gap-0.5 max-w-32">
                {ribbon && (
                    <Plate variant="onField" size="sm" className="max-w-full" title={team.badge ? undefined : tags.join(', ')}>
                        <span className="truncate">{ribbon}</span>
                    </Plate>
                )}
            </div>
            <div className="absolute top-1.5 right-1.5 z-20 flex flex-col items-end gap-0.5">
                {team.is_drafting && (
                    <Plate variant="onField" size="sm" className="text-(--field-live)">
                        <FaCircle className="animate-pulse motion-reduce:animate-none w-1.5 h-1.5" />
                        Drafting
                    </Plate>
                )}
                {showSetGrid && (
                    <SetBadgeRow
                        sets={allowedSets}
                        onField
                        className="rounded-plate p-1 flex flex-wrap items-center justify-end gap-0.5 max-w-24 bg-(--field-ink)/60"
                    />
                )}
            </div>

            {/* Content */}
            <div className="relative z-10 flex flex-col h-full p-2 gap-1">
                <div className={`flex-1 flex flex-col justify-start min-h-0 ${ribbon || team.is_drafting ? 'pt-6' : 'pt-1'}`}>

                    {/* Team logo and abbreviation */}
                    <div className="flex items-end gap-1.5 min-w-0">
                        {team.logo_url && (
                            <img
                                src={team.logo_url}
                                alt=""
                                loading="lazy"
                                className="self-center w-7 h-7 rounded-[3px] object-cover shrink-0 ring-1 ring-white/20"
                            />
                        )}
                        <FitText minScale={0.45} className="font-display text-[44px] leading-[0.88] text-white text-outline-double">
                            {team.abbreviation}
                        </FitText>
                        {avatarUrl && (
                            <img
                                src={avatarUrl}
                                alt="Your avatar"
                                loading="lazy"
                                className="w-5 h-5 mb-1 rounded-full object-cover shrink-0 ring-1 ring-white/30"
                            />
                        )}
                    </div>
                    <FitText minScale={0.75} className="font-display text-[11px] uppercase tracking-[0.2em] mt-1 opacity-90" style={{ color: onPrimary }}>
                        {team.name}
                    </FitText>
                    {byline && (
                        <div className="text-[10px] font-semibold line-clamp-1 opacity-75" style={{ color: onPrimary }}>
                            {byline}
                        </div>
                    )}

                    {/* Team stats and allowed card sources */}
                    <div className="flex items-center gap-1 mt-1.5 flex-wrap">
                        {team.total_points && team.total_points > 0 ? (
                            <Plate variant="onField" size="sm">{team.total_points.toLocaleString()} pt.</Plate>
                        ) : team.subtitle ? (
                            <Plate variant="onField" size="sm">{team.subtitle}</Plate>
                        ) : null}
                        {team.roster_size ? outlineChip('roster', <><FaUsers className="w-2.5 h-2.5" />{team.roster_size}</>, `${team.roster_size}-player roster`) : null}
                        {team.allowed_card_sources?.map(src => outlineChip(src, <>
                            {src === 'WOTC' ? <FaHatWizard className="w-2.5 h-2.5" /> : undefined}
                            {src === 'BOT' ? <FaRobot className="w-2.5 h-2.5" /> : undefined}
                            {src}
                        </>))}
                        {(team.is_public || team.source === 'official') && (team.like_count ?? 0) > 0 &&
                            outlineChip('likes', <><FaHeart className="w-2.5 h-2.5" />{team.like_count}</>, `${team.like_count} likes`)}
                        {(team.is_public || team.source === 'official') && (team.view_count ?? 0) > 0 &&
                            outlineChip('views', <><FaEye className="w-2.5 h-2.5" />{team.view_count}</>, `${team.view_count} views`)}
                    </div>
                </div>

                {/* User teams always show three slots, so a fresh or mid-draft roster keeps its shape;
                    other tiles only render the cards they have. */}
                {(hasCards || isUserTeam) && (
                    <div className="flex flex-col gap-0.5">
                        {!hasCards && (
                            <div className="text-[9px] font-semibold uppercase tracking-wider text-white/70 pl-0.5">
                                {team.is_drafting ? 'On the clock' : 'No picks yet'}
                            </div>
                        )}
                        {slots.map((card, i) => (
                            card ? <CardItemCompactFromCardDatabaseRecord key={i} card={card} hideDetails />
                                : isUserTeam ? <EmptyRosterSlot key={i} n={i + 1} />
                                : null
                        ))}
                    </div>
                )}
            </div>
        </button>
    );
}

/** An open top-3 slot on a user team that hasn't filled it yet, sized like a `CardItemCompact` row. */
function EmptyRosterSlot({ n }: { n: number }) {
    return (
        <div
            aria-hidden
            className="h-9 flex items-center gap-2 pl-1.5 rounded-trading-card border border-dashed border-white/35 bg-(--field-ink)/30"
        >
            <span className="font-display-upright text-[13px] leading-none text-white/45 w-3 text-center">{n}</span>
            <span className="h-1.5 w-16 rounded-plate bg-white/15" />
        </div>
    );
}

/** Loading placeholder sized to match TeamPreviewCard, for shelves that are still fetching. */
export function TeamPreviewCardSkeleton({ size = 'md', className = '' }: { size?: 'sm' | 'md'; className?: string }) {
    const widthClass = size === 'sm' ? 'w-40' : 'w-52';
    return (
        <div
            aria-hidden
            className={`snap-start shrink-0 ${widthClass} aspect-3/4 rounded-trading-card bg-(--background-tertiary) animate-pulse ${className}`}
        />
    );
}

export default TeamPreviewCard;
