import { LeagueActions, type LeagueActionsProps } from './LeagueActions';
import { LeagueStatus } from './LeagueStatus';
import { CHAMPION_PANEL_CLASS, leagueChampion } from './leagueUi';

/** Where the league is right now and what to do about it, at the top right of every tab: the status on the left,
 *  the actions (`LeagueActions`) beside it, or under it when it's narrow. */
export function LeagueStatusPanel(props: LeagueActionsProps) {
    const { state, shown } = props;
    const champion = leagueChampion(state, shown);
    return (
        <section
            aria-label="League status"
            className={`flex flex-wrap items-center gap-x-6 gap-y-3 min-w-0 px-4 py-3 ${champion ? CHAMPION_PANEL_CLASS : 'rounded-card border border-(--divider) bg-(--background-secondary)'}`}
        >
            <div className="flex-1 basis-56 flex flex-col justify-center gap-2 min-w-0">
                <LeagueStatus state={state} shown={shown} />
            </div>
            <LeagueActions {...props} />
        </section>
    );
}
