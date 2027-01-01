import { useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { FaArrowRotateRight, FaListCheck, FaPenToSquare, FaPlus, FaRobot, FaSpinner, FaUserMinus, FaUserPen } from 'react-icons/fa6';
import {
    addLeagueSlot, checkLeagueEntries, removeLeagueSlot, setCpuTeam, setSlotCpuControl, setSlotManager, updateLeagueSlot,
    type LeagueSlot, type LeagueSlotPlacement, type LeagueState,
} from '../../api/leagues';
import { errorMessage, isDraftLeague, isMlbScheduleLeague, leagueTeamIdentity, seatsByDivision } from './leagueUi';
import { CpuTeamPicker } from './CpuTeamPicker';
import { leagueStart } from './leagueStart';
import { LeagueRules } from './LeagueRules';
import { LeagueTeamEntry } from './LeagueTeamEntry';
import { LeagueTeamLink, ViewTeamButton } from './LeagueTeamLink';
import { ManagerPicker } from './ManagerPicker';
import { SeatAvatar } from './SeatAvatar';
import { SlotPlacement } from './SlotPlacement';
import { Eyebrow } from '../shared/Eyebrow';
import { Heading } from '../shared/Heading';
import { InlineError } from '../shared/InlineError';
import { ProblemList } from '../shared/ProblemList';
import { TeamChip } from '../shared/TeamChip';
import { buttonClass } from '../shared/buttonStyles';

const SECONDARY_SM = buttonClass('secondary', 'sm');

type Props = {
    state: LeagueState;
    token: string;
    userId?: string;
    onStateChange: (state: LeagueState) => void;
    /** The caller gave up their last team. */
    onLeft: () => void;
};

/** The league's teams and who runs each, and (commissioner) changing who runs a team and CPU teams. Without a draft, managers enter their teams here before each season. Visitors to a public
 *  league just see who's in and the rules. Inviting people, answering requests
 *  and the league's own settings are in the Commissioner tab. */
export function LeagueMembersTab({ state, token, userId, onStateChange, onLeft }: Props) {
    const { league, slots, is_commissioner: isCommissioner } = state;
    const navigate = useNavigate();
    const [busy, setBusy] = useState<string | null>(null);
    const [error, setError] = useState<string | null>(null);
    // The slot whose manager is being changed, or 'new' for an extra team
    const [pickingFor, setPickingFor] = useState<string | null>(null);
    // The CPU team whose roster is being picked, or 'new' to fill open seats
    const [pickingCpuTeamFor, setPickingCpuTeamFor] = useState<LeagueSlot | 'new' | null>(null);

    const isOpen = league.status === 'open';
    const openSeats = league.settings.team_count - slots.length;
    const cpuFill = !!league.settings.cpu_fill;
    const isMlbSchedule = isMlbScheduleLeague(league.settings);
    // Without a draft, every season starts from the teams entered here
    const isDraft = isDraftLeague(league.settings);
    const isBetweenSeasons = !state.season || state.season.status === 'complete';
    const isEnteringTeams = !isDraft && isBetweenSeasons;
    // Teams entered for the next season are only shown to members until it starts
    const canViewTeams = !isEnteringTeams || state.my_slot_ids.length > 0;
    const entryBySlot = new Map(state.entries.map(entry => [entry.slot_id, entry]));
    const teamBySlot = new Map(state.teams.map(team => [team.slot_id, team]));
    const mySlots = slots.filter(slot => state.my_slot_ids.includes(slot.slot_id));
    const people = new Map(slots.flatMap(slot => (slot.user_id ? [[slot.user_id, slot.display_name] as const] : [])));
    const isLastTeam = (slot: LeagueSlot) => slots.filter(other => other.user_id === slot.user_id).length === 1;
    const { misfits } = leagueStart(state);

    // Playing a real schedule, each seat is a club's. Without the clubs (MLB couldn't be reached) they're one list
    const { divisions, withoutClub } = seatsByDivision(isMlbSchedule ? state.mlb_clubs : [], slots);

    async function run(key: string, action: () => Promise<void>) {
        setBusy(key);
        setError(null);
        try {
            await action();
        } catch (err) {
            setError(errorMessage(err));
        } finally {
            setBusy(null);
        }
    }

    const handleRemove = (slot: LeagueSlot) => run(`remove-${slot.slot_id}`, async () => {
        const next = await removeLeagueSlot(token, league.league_id, slot.slot_id);
        if (slot.user_id === userId && isLastTeam(slot)) onLeft();
        else onStateChange(next);
    });

    const toggleCpuControl = (slot: LeagueSlot) => run(`cpu-${slot.slot_id}`, async () => {
        onStateChange(await setSlotCpuControl(token, league.league_id, slot.slot_id, !slot.is_cpu_controlled));
    });

    const letCpuBuild = (slot: LeagueSlot) => run(`cpu-${slot.slot_id}`, async () => {
        onStateChange(await setCpuTeam(token, league.league_id, slot.slot_id, null));
    });

    const changeManager = (slot: LeagueSlot, newUserId: string) => run(`manager-${slot.slot_id}`, async () => {
        onStateChange(await setSlotManager(token, league.league_id, slot.slot_id, newUserId));
        setPickingFor(null);
    });

    const place = (slot: LeagueSlot, placement: LeagueSlotPlacement) => run(`place-${slot.slot_id}`, async () => {
        onStateChange(await updateLeagueSlot(token, league.league_id, slot.slot_id, placement));
    });

    const addTeam = (newUserId: string) => run('add-team', async () => {
        onStateChange(await addLeagueSlot(token, league.league_id, newUserId));
        setPickingFor(null);
    });

    const checkEntries = () => run('check', async () => onStateChange(await checkLeagueEntries(token, league.league_id)));

    const renderSlot = (slot: LeagueSlot) => {
        const isMe = slot.user_id === userId;
        const isMemberCommissioner = slot.user_id === league.commissioner_user_id;
        const isLast = isLastTeam(slot);
        const canRemove = isOpen && !(isMemberCommissioner && isLast) && (isCommissioner || isMe);
        const entry = isEnteringTeams ? entryBySlot.get(slot.slot_id) : undefined;
        const team = isEnteringTeams ? entry : teamBySlot.get(slot.slot_id);
        const others = new Map([...people].filter(([id]) => id !== slot.user_id));
        const canChangeManager = isCommissioner && others.size > 0 && !(isMemberCommissioner && isLast);
        // The CPU only makes a roster, so it's offered until rosters are set - and to anyone who needs to switch it off
        const canPickCpuTeam = isCommissioner && !slot.user_id && isEnteringTeams;
        const canSetCpu = !!slot.user_id && (!entry || entry.problems.length > 0 || slot.is_cpu_controlled) && (isCommissioner || isMe)
            && (isOpen || isEnteringTeams || state.season?.status === 'drafting' || slot.is_cpu_controlled);
        return (
            <div key={slot.slot_id} className="flex flex-col gap-2 px-3 py-2 bg-(--background-secondary)">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                    <SeatAvatar name={slot.display_name} avatarUrl={slot.avatar_url} isCpu={!slot.user_id} size={32} />
                    <div className="flex-1 min-w-0 @3xl:flex-none @3xl:w-44">
                        <div className="text-[13px] font-bold text-(--text-primary) truncate">{slot.display_name}</div>
                        <div className="text-[11px] text-(--text-tertiary)">
                            {[isMemberCommissioner && 'Commissioner', !slot.user_id && 'CPU', isMe && 'You', (slot.is_cpu_controlled || canPickCpuTeam) && !entry && (isDraft ? 'CPU is drafting' : 'CPU builds the team'),
                                isEnteringTeams && slot.user_id && !slot.is_cpu_controlled && !entry && 'No team yet'].filter(Boolean).join(' · ') || 'Member'}
                        </div>
                    </div>
                    <SlotPlacement
                        slot={slot}
                        slots={slots}
                        settings={league.settings}
                        clubs={state.mlb_clubs}
                        canEdit={isCommissioner && isBetweenSeasons}
                        canPickClub={isMe && isOpen}
                        isBusy={busy === `place-${slot.slot_id}`}
                        onChange={placement => place(slot, placement)}
                    />
                    {team && (canViewTeams ? <LeagueTeamLink leagueId={league.league_id} team={team} showName={team.name !== slot.display_name} /> : (
                        <span className="flex items-center gap-2 min-w-0 text-[12px] text-(--text-secondary)">
                            <TeamChip team={leagueTeamIdentity(team)} />
                            {team.name !== slot.display_name && <span className="hidden sm:inline truncate">{team.name}</span>}
                        </span>
                    ))}
                    <div className="ml-auto flex items-center gap-2 shrink-0">
                        {team && canViewTeams && <ViewTeamButton leagueId={league.league_id} team={team} />}
                        {canPickCpuTeam && (
                            <button type="button" onClick={() => setPickingCpuTeamFor(slot)} disabled={busy !== null} className={SECONDARY_SM} title="Pick the roster this CPU team plays">
                                <FaListCheck /> <span className="hidden sm:inline">{entry ? 'Swap team' : 'Pick team'}</span>
                            </button>
                        )}
                        {canPickCpuTeam && entry && (
                            <button type="button" onClick={() => navigate(`/teams/${entry.team_id}`)} className={SECONDARY_SM} title="Edit team" aria-label={`Edit ${entry.name}`}>
                                <FaPenToSquare />
                            </button>
                        )}
                        {canPickCpuTeam && entry && !isOpen && (
                            <button type="button" onClick={() => letCpuBuild(slot)} disabled={busy !== null} className={SECONDARY_SM} title="The CPU builds a roster in place of this one" aria-label="CPU builds">
                                {busy === `cpu-${slot.slot_id}` ? <FaSpinner className="animate-spin" /> : <FaRobot />}
                            </button>
                        )}
                        {canSetCpu && (
                            <button
                                type="button"
                                onClick={() => toggleCpuControl(slot)}
                                disabled={busy !== null}
                                className={SECONDARY_SM}
                                title={!isDraft
                                    ? (slot.is_cpu_controlled ? 'Stop the CPU from building this team' : `The CPU builds a team for ${isMe ? 'you' : slot.display_name} ${entry ? "to replace the one that doesn't fit" : "if there's none entered"}`)
                                    : slot.is_cpu_controlled
                                    ? `Give ${isMe ? 'yourself' : slot.display_name} the picks back`
                                    : `The CPU makes all of ${isMe ? 'your' : `${slot.display_name}'s`} picks until it's switched off`}
                            >
                                {busy === `cpu-${slot.slot_id}` ? <FaSpinner className="animate-spin" /> : <FaRobot />}
                                {slot.is_cpu_controlled ? (isMe ? 'Take over' : 'Give back') : isDraft ? 'CPU drafts' : 'CPU builds'}
                            </button>
                        )}
                        {canChangeManager && (
                            <button type="button" onClick={() => setPickingFor(slot.slot_id)} disabled={busy !== null} className={SECONDARY_SM} title="Change manager" aria-label="Change manager">
                                <FaUserPen />
                            </button>
                        )}
                        {canRemove && (
                            <button type="button" onClick={() => handleRemove(slot)} disabled={busy !== null} className={SECONDARY_SM} title={isMe && isLast ? 'Leave league' : 'Remove team'}>
                                {busy === `remove-${slot.slot_id}` ? <FaSpinner className="animate-spin" /> : <FaUserMinus />}
                                <span className="hidden sm:inline">{isMe && isLast ? 'Leave' : 'Remove'}</span>
                            </button>
                        )}
                    </div>
                </div>
                {entry && <ProblemList problems={entry.problems} />}
                {pickingFor === slot.slot_id && canChangeManager && (
                    <ManagerPicker
                        people={others}
                        confirmLabel="Hand over"
                        note={[
                            slot.user_id && isLast && `This takes ${slot.display_name} out of the league.`,
                            state.season && 'Past seasons stay with whoever ran the team then.',
                        ].filter(Boolean).join(' ') || 'They run this team from now on.'}
                        isBusy={busy === `manager-${slot.slot_id}`}
                        onConfirm={newUserId => changeManager(slot, newUserId)}
                        onCancel={() => setPickingFor(null)}
                    />
                )}
            </div>
        );
    };

    return (
        <div className="flex flex-col gap-5">
            {error && <InlineError size="md">{error}</InlineError>}

            {/* On a wide screen the teams take the main column, with the rules beside them */}
            <div className="flex flex-col gap-5 lg:grid lg:grid-cols-[minmax(0,1fr)_20rem] lg:items-start lg:gap-x-8 xl:grid-cols-[minmax(0,1fr)_22rem]">
                <div className="flex flex-col gap-5 min-w-0">
                    {isEnteringTeams && mySlots.map((slot, index) => (
                        <LeagueTeamEntry
                            key={slot.slot_id}
                            league={league}
                            slotId={slot.slot_id}
                            title={mySlots.length > 1 ? `Your team ${index + 1} of ${mySlots.length}` : 'Your team'}
                            allowedCardTeams={slot.allowed_card_teams}
                            needsClub={league.settings.card_team_limit === 'club' && !slot.mlb_club}
                            enteredElsewhere={mySlots.filter(other => other !== slot).map(other => entryBySlot.get(other.slot_id)?.team_id ?? '').join()}
                            entry={entryBySlot.get(slot.slot_id) ?? null}
                            displayName={slot.display_name}
                            token={token}
                            onStateChange={onStateChange}
                        />
                    ))}

                    <section className="flex flex-col gap-2">
                        <Heading level="panel" as="h2">Teams <span className="tabular-nums text-(--text-tertiary)">{slots.length}/{league.settings.team_count}</span></Heading>
                        {isCommissioner && misfits.length > 0 && (
                            <button type="button" onClick={checkEntries} disabled={busy !== null} className={`${SECONDARY_SM} self-start`}>
                                <FaArrowRotateRight className={busy === 'check' ? 'animate-spin' : ''} /> Check teams again
                            </button>
                        )}
                        {divisions.length > 0 ? (
                            <div className="flex flex-col gap-4 mt-2">
                                {withoutClub.length > 0 && (
                                    <SeatGroup label="No club yet">{withoutClub.map(renderSlot)}</SeatGroup>
                                )}
                                {divisions.map(({ name, seats, openClubs }) => (
                                    <SeatGroup key={name} label={name}>
                                        {seats.map(renderSlot)}
                                        {openClubs.length > 0 && <OpenSeats names={openClubs.map(club => club.abbreviation)} note=" · Open" />}
                                    </SeatGroup>
                                ))}
                            </div>
                        ) : (
                            <SeatGroup>
                                {slots.map(renderSlot)}
                                {isOpen && openSeats > 0 && <OpenSeats names={Array.from({ length: openSeats }, () => 'Open seat')} note={cpuFill && <span className="hidden @lg:inline"> · CPU if nobody joins</span>} />}
                            </SeatGroup>
                        )}
                        {isCommissioner && isOpen && openSeats > 0 && (pickingFor === 'new' ? (
                            <ManagerPicker
                                people={people}
                                confirmLabel="Add team"
                                note="Takes an open seat. They run it alongside the team they have."
                                isBusy={busy === 'add-team'}
                                onConfirm={addTeam}
                                onCancel={() => setPickingFor(null)}
                            />
                        ) : (
                            <div className="flex flex-wrap gap-2">
                                {!isDraft && (
                                    <button type="button" onClick={() => setPickingCpuTeamFor('new')} disabled={busy !== null} className={SECONDARY_SM}>
                                        <FaRobot /> Add CPU teams
                                    </button>
                                )}
                                <button type="button" onClick={() => setPickingFor('new')} disabled={busy !== null} className={SECONDARY_SM}>
                                    <FaPlus className="text-[10px]" /> Give someone another team
                                </button>
                            </div>
                        ))}
                    </section>
                </div>

                <section className="flex flex-col gap-2 min-w-0">
                    <Heading level="panel" as="h2">Rules</Heading>
                    <LeagueRules rules={league} updates={isBetweenSeasons ? league.rule_changes : undefined} className="grid-cols-2 sm:grid-cols-4 lg:grid-cols-2" />
                </section>
            </div>
            {pickingCpuTeamFor && (
                <CpuTeamPicker
                    state={state}
                    slot={pickingCpuTeamFor === 'new' ? null : pickingCpuTeamFor}
                    token={token}
                    onStateChange={onStateChange}
                    onClose={() => setPickingCpuTeamFor(null)}
                />
            )}
        </div>
    );
}

/** A bordered list of seats, under its division's name when the league has clubs. */
function SeatGroup({ label, children }: { label?: string; children: ReactNode }) {
    return (
        <div className="flex flex-col gap-1.5">
            {label && <Eyebrow>{label}</Eyebrow>}
            <div className="flex flex-col rounded-card border border-(--divider) divide-y divide-(--divider) overflow-hidden @container">{children}</div>
        </div>
    );
}

/** Seats nobody has yet, by club name when each one is a club's. */
function OpenSeats({ names, note }: { names: string[]; note: ReactNode }) {
    return (
        <div className="grid gap-x-3 gap-y-2 grid-cols-2 px-3 py-2 @2xl:grid-cols-3">
            {names.map((name, i) => (
                <div key={i} className="flex items-center gap-3 min-w-0 text-[12px] text-(--text-tertiary)">
                    <div className="size-8 shrink-0 rounded-full border border-dashed border-(--divider)" />
                    <span className="min-w-0">{name}{note}</span>
                </div>
            ))}
        </div>
    );
}
