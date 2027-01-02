import { FaCaretUp, FaUsers } from 'react-icons/fa6';
import type { DraftState, LeagueSettings } from '../../../api/leagues';
import { buttonClass } from '../../shared/buttonStyles';
import { DraftTeamSummary } from './DraftTeamSummary';
import { teamRoster, type DraftView } from './draftView';

// Pins flush beneath the h-14 top bar, and stays under it (z-30) and the sheets (z-40 up)
const BANNER_CLASS = 'sticky top-14 z-20 shrink-0 h-14 w-full px-4 sm:px-6 flex items-center gap-3 border-b border-(--divider) bg-(--background-secondary)';

type Props = {
    draft: DraftState;
    view: DraftView;
    settings: LeagueSettings;
    isOpen: boolean;
    onClick: () => void;
};

/** Phone-only strip above the draft's tabs that opens the teams sheet. Pinned while the pool scrolls.
 *  A drafter sees their team that's up, or next up, with its picks made and what's left under the cap.
 *  Spectators get a plain way in to every team's roster. */
export function DraftTeamBanner({ draft, view, settings, isOpen, onClick }: Props) {
    const myTeam = view.activeSlotId ? view.teamsBySlot.get(view.activeSlotId) : undefined;
    const roster = myTeam && teamRoster(draft.picks, myTeam, settings);

    return (
        <button type="button" onClick={onClick} aria-haspopup="dialog" aria-expanded={isOpen} className={`${BANNER_CLASS} text-left cursor-pointer`}>
            <div className="flex-1 min-w-0">
                {myTeam && roster ? (
                    <DraftTeamSummary team={myTeam} points={roster.points} picksMade={roster.picksMade} settings={settings} isCapBrief />
                ) : (
                    <span className="flex items-center gap-2 text-[13px] font-semibold text-(--text-secondary)">
                        <FaUsers className="shrink-0" /> {draft.teams.length} teams drafting
                    </span>
                )}
            </div>
            {/* Looks like a button, but the whole strip is the target */}
            <span className={buttonClass('secondary', 'sm', 'shrink-0')}>
                {myTeam ? 'Roster' : 'Rosters'} <FaCaretUp />
            </span>
        </button>
    );
}

/** `DraftTeamBanner` placeholder while the draft loads. */
export function DraftTeamBannerSkeleton() {
    return (
        <div aria-hidden className={BANNER_CLASS}>
            <div className="h-9 w-full rounded-plate bg-(--background-tertiary) animate-pulse" />
        </div>
    );
}
