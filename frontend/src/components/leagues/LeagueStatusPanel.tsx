import { LeagueActions, type LeagueActionsProps } from './LeagueActions';
import { SeasonStatus } from './LeagueStatus';
import { CHAMPION_PANEL_CLASS, leagueChampion } from './leagueUi';

/** Where the league is right now and what to do about it, at the top right of every tab: the status on the left,
 *  the actions (`LeagueActions`) beside it, or under it when it's narrow. With the width for it, the actions' note sits
 *  between them rather than on a line below. How the viewer's team is doing is with the team (`MyLeagueTeam`). */
export function LeagueStatusPanel(props: LeagueActionsProps) {
    const { state, shown } = props;
    const champion = leagueChampion(state, shown);
    return (
        <section
            aria-label="League status"
            className={`@container min-w-0 px-4 py-3 ${champion ? CHAMPION_PANEL_CLASS : 'rounded-card border border-(--divider) bg-(--background-primary)'}`}
        >
            <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
                <div className="flex-1 basis-56 @lg:flex-3 @lg:basis-0 flex flex-col justify-center gap-2 min-w-0">
                    <SeasonStatus state={state} shown={shown} />
                </div>
                <LeagueActions {...props} />
            </div>
        </section>
    );
}
