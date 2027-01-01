import type { LeagueSlot, LeagueState } from '../../api/leagues';
import { isBetweenSeasons as isLeagueBetweenSeasons, isDraftLeague, isMlbScheduleLeague } from './leagueUi';

/** Whether the commissioner can start the first draft, or a season of brought teams, and what it's waiting on. */
export type LeagueStart = {
    canStart: boolean;
    /** What's in the way, or what starting does. */
    note: string;
    nextSeasonNumber: number;
    /** Teams entered that don't fit the rules anymore. */
    misfits: LeagueSlot[];
};

const names = (slots: LeagueSlot[]) => [...new Set(slots.map(slot => slot.display_name))].join(', ');

export function leagueStart({ league, slots, entries, season }: LeagueState): LeagueStart {
    const { settings } = league;
    const isOpen = league.status === 'open';
    const isDraft = isDraftLeague(settings);
    const isMlbSchedule = isMlbScheduleLeague(settings);
    const isBetweenSeasons = isLeagueBetweenSeasons({ season });
    const isEnteringTeams = !isDraft && isBetweenSeasons;
    const openSeats = settings.team_count - slots.length;
    const cpuFill = !!settings.cpu_fill;
    const entryBySlot = new Map(entries.map(entry => [entry.slot_id, entry]));

    // An MLB schedule needs a team for every club
    const hasEnoughTeams = (isOpen && cpuFill && openSeats > 0) || (isMlbSchedule ? openSeats <= 0 : slots.length >= 2);
    const waitingOn = isEnteringTeams
        ? slots.filter(slot => slot.user_id && !slot.is_cpu_controlled && !entryBySlot.has(slot.slot_id))
        : [];
    const waitingOnClub = isMlbSchedule && isBetweenSeasons ? slots.filter(slot => slot.user_id && !slot.mlb_club) : [];
    const misfits = isEnteringTeams ? slots.filter(slot => entryBySlot.get(slot.slot_id)?.problems.length) : [];

    function note(): string {
        if (!hasEnoughTeams && isMlbSchedule) return `The MLB schedule needs all ${settings.team_count} teams. Invite more people, or turn on CPU teams.`;
        if (!hasEnoughTeams) return `You need at least 2 teams to ${isDraft ? 'draft' : 'play'}. Invite someone, or turn on CPU teams.`;
        if (waitingOnClub.length > 0) return `Waiting on an MLB club for ${names(waitingOnClub)}. You can pick one for them in Teams.`;
        if (waitingOn.length > 0) return `Waiting on a team from ${names(waitingOn)}. In Teams, you can have the CPU build one for anyone who can't make it.`;
        if (misfits.length > 0) return `${misfits.length === 1 ? "A team doesn't" : `${misfits.length} teams don't`} fit the rules anymore: ${names(misfits)}. ${misfits.every(slot => !slot.user_id) ? 'Pick another roster for the CPU to play.' : 'They can edit or swap theirs, or you can have the CPU build one.'}`;
        if (season) return isDraft ? '' : "Teams, lineups and settings carry over. Managers can still swap or edit their team in the Teams tab.";
        const lockNote = isDraft ? 'The draft order is random, and nobody new can join after this.' : 'The season gets its own copy of each team, and nobody new can join after this.';
        if (!isOpen || openSeats <= 0) return lockNote;
        if (cpuFill) return `${openSeats === 1 ? 'A CPU team takes the open seat' : `CPU teams take the ${openSeats} open seats`} when you start. ${lockNote}`;
        return `${openSeats} seat${openSeats === 1 ? ' is' : 's are'} still open - the ${isDraft ? 'draft' : 'season'} runs with the ${slots.length} teams here. Turn on CPU teams if you want ${settings.team_count}.`;
    }

    return {
        canStart: hasEnoughTeams && waitingOn.length === 0 && misfits.length === 0 && waitingOnClub.length === 0,
        note: note(),
        nextSeasonNumber: (season?.season_number ?? 0) + 1,
        misfits,
    };
}
