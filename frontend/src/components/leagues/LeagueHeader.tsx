import { useState, type ReactNode } from 'react';
import { FaChevronLeft, FaComments, FaListOl } from 'react-icons/fa6';
import type { AccoladesFor } from '../../hooks/useLeagueAccolades';
import { Heading } from '../shared/Heading';
import { ModeBannerButton } from '../shared/ModeBanner';
import { PageSubtitle } from '../shared/PageSubtitle';
import LiveIcon from '../shared/icons/LiveIcon';
import { Plate } from '../shared/Plate';
import { SetBadgeRow } from '../shared/SetBadge';
import { bannerTokens, NEUTRAL_TEAM_COLOR, NEUTRAL_TEAM_COLOR_SECONDARY, type BannerTokens } from '../../functions/colors';
import type { LeagueState } from '../../api/leagues';
import type { LeagueActionsProps } from './LeagueActions';
import { LeagueMark } from './LeagueLook';
import { LeagueStatusPanel } from './LeagueStatusPanel';
import { ManagerStyleModal } from './ManagerStyleModal';
import { MyLeagueTeam } from './MyLeagueTeam';
import { leaguePhase, progressPercent, type LeaguePhase } from './leaguePhase';
import { isDraftLeague } from './leagueUi';
import { leagueSets } from './ruleHelpers';

/** The viewer's team on the left, the status and actions on the right, growing to half of a wide screen. Stacked below lg. */
const HEADER_GRID_CLASS = 'grid gap-4 lg:gap-8 lg:items-center lg:grid-cols-[minmax(0,1fr)_minmax(26rem,min(50%,56rem))]';

/** The pinstripe band detail pages open with (like Team Detail), under the league's own strip: out to the edges of `LEAGUE_PAGE_CLASS`. */
const HEADER_BAND_CLASS = '-mx-4 -mt-4 sm:-mx-8 border-b border-(--divider) bg-(--background-secondary)';
const HEADER_CONTENT_CLASS = `px-4 py-4 sm:px-8 ${HEADER_GRID_CLASS}`;

type ChatToggle = { isOpen: boolean; unreadCount: number; onToggle: () => void };

type Props = LeagueActionsProps & {
    accoladesFor: AccoladesFor;
    onPickTeam: (slotId: string) => void;
    onBack: () => void;
    /** Missing for a visitor, who can't read it. */
    chat?: ChatToggle;
    /** The page's tabs, along the band's bottom edge. None on a page inside the league (a player, a past season). */
    children?: ReactNode;
};

/** Ink for the strip of a league without its own colors, which is a plain surface in either theme. */
const PLAIN_STRIP_TOKENS: Pick<BannerTokens, 'fill' | 'btnClass'> = {
    fill: 'var(--text-primary)',
    btnClass: 'bg-(--background-secondary) hover:bg-(--background-primary) border border-(--rule-strong) text-(--text-primary)',
};

type LeagueStripProps = {
    /** None while the page loads. */
    league?: LeagueState['league'];
    /** Names the league here. Off for a visitor, who gets its name as the headline underneath. */
    showsName?: boolean;
    phase?: LeaguePhase;
    onBack: () => void;
    onOpenDraft?: () => void;
    chat?: ChatToggle;
};

/** The league on one line above everything else: a flat fill in its primary color, ruled underneath in its
 *  secondary. A plain surface with a hairline for a league that hasn't picked colors. */
function LeagueStrip({ league, showsName = false, phase, onBack, onOpenDraft, chat }: LeagueStripProps) {
    const hasColors = !!league && !!(league.primary_color || league.secondary_color);
    const primary = league?.primary_color ?? NEUTRAL_TEAM_COLOR;
    const secondary = league?.secondary_color ?? NEUTRAL_TEAM_COLOR_SECONDARY;
    const tokens = hasColors ? bannerTokens(primary) : PLAIN_STRIP_TOKENS;

    return (
        <div
            className={`flex items-center gap-3 min-h-12 px-4 sm:px-8 py-1.5 ${hasColors ? 'border-b-3' : 'border-b border-(--divider) bg-(--background-tertiary)'}`}
            style={hasColors ? { backgroundColor: primary, borderBottomColor: secondary } : undefined}
        >
            <ModeBannerButton onClick={onBack} title="Back to Leagues" tokens={tokens} className="shrink-0">
                <FaChevronLeft />
            </ModeBannerButton>
            {league && (
                <div className="flex-1 flex items-center gap-2.5 min-w-0">
                    {showsName && (
                        <>
                            <LeagueMark league={league} size="sm" onStrip={hasColors} />
                            <Heading level="panel" as="h1" fit title={league.name} style={{ color: tokens.fill }}>{league.name}</Heading>
                        </>
                    )}
                    <SetBadgeRow sets={leagueSets(league)} onField={hasColors} className="flex shrink-0" />
                </div>
            )}
            {phase && <StripPhase phase={phase} ink={tokens.fill} />}
            {onOpenDraft && (
                <ModeBannerButton onClick={onOpenDraft} title="Draft results" tokens={tokens} className="shrink-0">
                    <FaListOl /> <span className="hidden sm:inline">Draft results</span>
                </ModeBannerButton>
            )}
            {chat && (
                <ModeBannerButton onClick={chat.onToggle} title="League chat" isExpanded={chat.isOpen} tokens={tokens} className="shrink-0">
                    <FaComments /> <span className="sr-only sm:not-sr-only">Chat</span>
                    {/* The strip's ink with its fill on top, which reads on whatever color the league picked */}
                    {!chat.isOpen && chat.unreadCount > 0 && (
                        <Plate variant="custom" size="sm" style={{ backgroundColor: tokens.fill, color: hasColors ? primary : 'var(--background-primary)' }}>
                            {chat.unreadCount > 99 ? '99+' : chat.unreadCount}<span className="sr-only"> unread</span>
                        </Plate>
                    )}
                </ModeBannerButton>
            )}
        </div>
    );
}

/** Where the league is in its year, in the strip's own ink since its fill can be any color: a ping while it's
 *  drafting or simming, how far along it is, or the round. A phone drops the words a number or a round covers. */
function StripPhase({ phase: { title, isLive, progress, round }, ink }: { phase: LeaguePhase; ink: string }) {
    const percent = progress && progressPercent(progress);
    const hasValue = percent !== undefined || !!round;
    return (
        <div className="shrink-0 flex items-center gap-2 text-xs font-semibold tabular-nums whitespace-nowrap" style={{ color: ink }}>
            {isLive && <LiveIcon size={7} color={ink} title={title} />}
            <span className={hasValue ? 'sr-only sm:not-sr-only' : ''}>{title}</span>
            {percent !== undefined && (
                <>
                    <span aria-hidden className="hidden sm:block relative h-1.5 w-16 lg:w-24 rounded-plate overflow-hidden">
                        <span className="absolute inset-0 opacity-25" style={{ backgroundColor: ink }} />
                        <span className="absolute inset-y-0 left-0 transition-[width] duration-500" style={{ width: `${percent}%`, backgroundColor: ink }} />
                    </span>
                    <span>{percent}%</span>
                </>
            )}
            {round && <span><span aria-hidden className="hidden sm:inline">· </span>{round}</span>}
        </div>
    );
}

/** The top of a league's page, the same on every tab: the league's strip, then the viewer's team as the
 *  headline. Someone without one gets the league's name instead. */
export function LeagueHeader({ accoladesFor, onPickTeam, onBack, chat, children, ...actions }: Props) {
    const { state, shown, onOpenDraft } = actions;
    const [isStyleOpen, setIsStyleOpen] = useState(false);
    const mySlot = state.slots.find(slot => slot.slot_id === state.my_slot_ids[0]);
    const { league, season, is_commissioner: isCommissioner } = state;
    const isVisitor = state.my_slot_ids.length === 0;
    const hasDraftResults = !!season && season.status !== 'drafting' && isDraftLeague(league.settings);

    return (
        <header className={HEADER_BAND_CLASS}>
            <LeagueStrip
                league={league}
                showsName={!isVisitor}
                phase={leaguePhase(state, shown)}
                onBack={onBack}
                onOpenDraft={hasDraftResults ? onOpenDraft : undefined}
                chat={chat}
            />
            <div className="bg-pinstripe flex flex-col">
                <div className={HEADER_CONTENT_CLASS}>
                    {isVisitor ? (
                        <div className="flex items-center gap-3 min-w-0">
                            <LeagueMark league={league} size="md" />
                            <div className="flex-1 min-w-0">
                                <Heading level="page" fit>{league.name}</Heading>
                                {!isCommissioner && <PageSubtitle size="sm" className="mt-1">You're looking in on a public league</PageSubtitle>}
                            </div>
                        </div>
                    ) : (
                        <MyLeagueTeam state={state} shown={shown} accoladesFor={accoladesFor} onPick={onPickTeam} onEditStyle={() => setIsStyleOpen(true)} />
                    )}
                    <LeagueStatusPanel {...actions} />
                </div>
                {children}
            </div>
            {/* Out here because the team above is a @container, which would cut a fixed overlay off */}
            {isStyleOpen && mySlot && (
                <ManagerStyleModal
                    slot={mySlot}
                    teamName={[...state.teams, ...state.entries].find(team => team.slot_id === mySlot.slot_id)?.name ?? 'Your team'}
                    isSimming={season?.job_status === 'running'}
                    token={actions.token}
                    onChange={actions.onChange}
                    onClose={() => setIsStyleOpen(false)}
                />
            )}
        </header>
    );
}

/** The header while the league loads, with a back button that already works. */
export function LeagueHeaderSkeleton({ onBack }: { onBack: () => void }) {
    return (
        <div className={HEADER_BAND_CLASS}>
            <LeagueStrip onBack={onBack} />
            <div aria-hidden className="bg-pinstripe flex flex-col animate-pulse">
                <div className={HEADER_CONTENT_CLASS}>
                    <div className="h-20 w-96 max-w-full rounded-plate bg-(--background-tertiary)" />
                    <div className="h-24 rounded-card bg-(--background-tertiary)" />
                </div>
                {/* The tabs */}
                <div className="px-4 sm:px-8 pt-2 pb-3"><div className="h-5 w-96 max-w-full rounded-plate bg-(--background-tertiary)" /></div>
            </div>
        </div>
    );
}
