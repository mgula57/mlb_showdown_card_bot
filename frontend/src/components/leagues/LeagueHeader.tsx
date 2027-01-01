import { FaListOl } from 'react-icons/fa6';
import BackButton from '../shared/BackButton';
import { Heading } from '../shared/Heading';
import { PageSubtitle } from '../shared/PageSubtitle';
import { buttonClass } from '../shared/buttonStyles';
import type { LeagueActionsProps } from './LeagueActions';
import { LeagueColorRule, LeagueMark } from './LeagueLook';
import { LeagueStatusPanel } from './LeagueStatusPanel';
import { MyLeagueTeam } from './MyLeagueTeam';
import { hasLeagueLook, isDraftLeague } from './leagueUi';

/** The league and the viewer's team on the left, the status and actions on the right, stacked below lg. */
const HEADER_GRID_CLASS = 'grid gap-4 lg:gap-8 lg:items-start lg:grid-cols-[minmax(0,1fr)_26rem] xl:grid-cols-[minmax(0,1fr)_32rem]';

type Props = LeagueActionsProps & {
    onPickTeam: (slotId: string) => void;
    onBack: () => void;
};

/** The top of a league's page, the same on every tab. The viewer's team is the headline, over a smaller league
 *  name; someone without one gets the league's name instead. */
export function LeagueHeader({ onPickTeam, onBack, ...actions }: Props) {
    const { state, shown, onOpenDraft } = actions;
    const { league, season, is_commissioner: isCommissioner } = state;
    const isVisitor = state.my_slot_ids.length === 0;
    const hasDraftResults = !!season && season.status !== 'drafting' && isDraftLeague(league.settings);

    return (
        <>
            <header className={HEADER_GRID_CLASS}>
                <div className="flex flex-col gap-4 min-w-0">
                    <div className="flex items-start gap-3">
                        <BackButton onBack={onBack} label="" />
                        <LeagueMark league={league} size={isVisitor ? 'md' : 'sm'} />
                        <div className="flex-1 min-w-0">
                            <Heading level={isVisitor ? 'page' : 'section'} as="h1" fit>{league.name}</Heading>
                            <PageSubtitle size="sm">
                                Set {league.showdown_set}
                                {isCommissioner ? ' · You run this league' : isVisitor ? " · You're looking in on a public league" : ''}
                            </PageSubtitle>
                        </div>
                        {hasDraftResults && (
                            <button type="button" onClick={onOpenDraft} className={buttonClass('secondary', 'sm')} title="Draft results" aria-label="Draft results">
                                <FaListOl className="text-[11px]" /> <span className="hidden sm:inline">Draft results</span>
                            </button>
                        )}
                    </div>
                    <MyLeagueTeam state={state} shown={shown} onPick={onPickTeam} />
                </div>
                <LeagueStatusPanel {...actions} />
            </header>
            {hasLeagueLook(league) && <LeagueColorRule league={league} />}
        </>
    );
}

export function LeagueHeaderSkeleton() {
    return (
        <div className={HEADER_GRID_CLASS}>
            <div className="flex flex-col gap-4">
                <div className="h-9 w-64 rounded-plate bg-(--background-tertiary)" />
                <div className="h-20 w-96 max-w-full rounded-plate bg-(--background-tertiary)" />
            </div>
            <div className="h-24 rounded-card bg-(--background-tertiary)" />
        </div>
    );
}
