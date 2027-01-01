import type { ReactNode } from 'react';
import { FaListOl } from 'react-icons/fa6';
import type { AccoladesFor } from '../../hooks/useLeagueAccolades';
import BackButton from '../shared/BackButton';
import { Heading } from '../shared/Heading';
import { PageSubtitle } from '../shared/PageSubtitle';
import { SetBadge } from '../shared/SetBadge';
import { buttonClass } from '../shared/buttonStyles';
import type { LeagueActionsProps } from './LeagueActions';
import { LeagueColorRule, LeagueMark } from './LeagueLook';
import { LeagueStatusPanel } from './LeagueStatusPanel';
import { MyLeagueTeam } from './MyLeagueTeam';
import { hasLeagueLook, isDraftLeague } from './leagueUi';

/** The league and the viewer's team on the left, the status and actions on the right, stacked below lg. */
const HEADER_GRID_CLASS = 'grid gap-4 lg:gap-8 lg:items-start lg:grid-cols-[minmax(0,1fr)_26rem] xl:grid-cols-[minmax(0,1fr)_32rem]';

/** The pinstripe band detail pages open with (like Team Detail): the league's colors along the top, then out to the edges of `LEAGUE_PAGE_CLASS`. */
const HEADER_BAND_CLASS = '-mx-4 -mt-4 sm:-mx-8 border-b border-(--divider) bg-(--background-secondary)';
const HEADER_CONTENT_CLASS = `px-4 py-4 sm:px-8 ${HEADER_GRID_CLASS}`;

type Props = LeagueActionsProps & {
    accoladesFor: AccoladesFor;
    onPickTeam: (slotId: string) => void;
    onBack: () => void;
    /** The page's tabs, along the band's bottom edge. None on a page inside the league (a player, a past season). */
    children?: ReactNode;
};

/** The top of a league's page, the same on every tab. The viewer's team is the headline, over a smaller league
 *  name; someone without one gets the league's name instead. */
export function LeagueHeader({ accoladesFor, onPickTeam, onBack, children, ...actions }: Props) {
    const { state, shown, onOpenDraft } = actions;
    const { league, season, is_commissioner: isCommissioner } = state;
    const isVisitor = state.my_slot_ids.length === 0;
    const hasDraftResults = !!season && season.status !== 'drafting' && isDraftLeague(league.settings);

    return (
        <header className={HEADER_BAND_CLASS}>
            {hasLeagueLook(league) && <LeagueColorRule league={league} />}
            <div className="bg-pinstripe flex flex-col">
                <div className={HEADER_CONTENT_CLASS}>
                    <div className="flex flex-col gap-4 min-w-0">
                        <div className="flex items-start gap-3">
                            <BackButton onBack={onBack} label="" />
                            <LeagueMark league={league} size={isVisitor ? 'md' : 'sm'} />
                            <div className="flex-1 min-w-0">
                                <Heading level={isVisitor ? 'page' : 'section'} as="h1" fit>{league.name}</Heading>
                                <PageSubtitle size="sm" className="mt-1 flex flex-wrap items-center gap-x-2">
                                    <SetBadge set={league.showdown_set} size="sm" />
                                    {isCommissioner ? 'You run this league' : isVisitor && "You're looking in on a public league"}
                                </PageSubtitle>
                            </div>
                            {hasDraftResults && (
                                <button type="button" onClick={onOpenDraft} className={buttonClass('secondary', 'sm')} title="Draft results" aria-label="Draft results">
                                    <FaListOl className="text-[11px]" /> <span className="hidden sm:inline">Draft results</span>
                                </button>
                            )}
                        </div>
                        <MyLeagueTeam state={state} shown={shown} accoladesFor={accoladesFor} onPick={onPickTeam} />
                    </div>
                    <LeagueStatusPanel {...actions} />
                </div>
                {children}
            </div>
        </header>
    );
}

export function LeagueHeaderSkeleton() {
    return (
        <div className={HEADER_BAND_CLASS}>
            <div className="bg-pinstripe flex flex-col">
                <div className={HEADER_CONTENT_CLASS}>
                    <div className="flex flex-col gap-4">
                        <div className="h-9 w-64 rounded-plate bg-(--background-tertiary)" />
                        <div className="h-20 w-96 max-w-full rounded-plate bg-(--background-tertiary)" />
                    </div>
                    <div className="h-24 rounded-card bg-(--background-tertiary)" />
                </div>
                {/* The tabs */}
                <div className="px-4 sm:px-8 pt-2 pb-3"><div className="h-5 w-96 max-w-full rounded-plate bg-(--background-tertiary)" /></div>
            </div>
        </div>
    );
}
