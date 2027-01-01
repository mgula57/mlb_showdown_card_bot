import { useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { FaArrowRotateRight, FaCheck, FaCopy, FaLink, FaListCheck, FaPenToSquare, FaPlay, FaPlus, FaRobot, FaSpinner, FaUserMinus, FaUserPen, FaXmark } from 'react-icons/fa6';
import {
    addLeagueSlot, answerLeagueRequest, checkLeagueEntries, removeLeagueSlot, setCpuTeam, setSlotCpuControl, setSlotManager, startDraft, startWithEnteredTeams, updateLeague, updateLeagueSlot,
    type LeagueAccess, type LeagueJoinRequest, type LeagueSlot, type LeagueSlotPlacement, type LeagueState,
} from '../../api/leagues';
import { errorMessage, isDraftLeague, isMlbScheduleLeague, leagueTeamIdentity, seatsByDivision } from './leagueUi';
import { CpuFillField } from './CpuFillField';
import { CpuTeamPicker } from './CpuTeamPicker';
import { EditRulesModal } from './EditRulesModal';
import { LeagueAccessFields } from './LeagueAccessFields';
import { LeagueRules } from './LeagueRules';
import { LeagueTeamEntry } from './LeagueTeamEntry';
import { LeagueTeamLink, ViewTeamButton } from './LeagueTeamLink';
import { ManagerPicker } from './ManagerPicker';
import { SeatAvatar } from './SeatAvatar';
import { SlotPlacement } from './SlotPlacement';
import { relativeTime } from '../../functions/formatters';
import { Eyebrow } from '../shared/Eyebrow';
import { Heading } from '../shared/Heading';
import { InlineError } from '../shared/InlineError';
import { ProblemList } from '../shared/ProblemList';
import { SoftNotice } from '../shared/SoftNotice';
import { TeamChip } from '../shared/TeamChip';
import { UserAvatar } from '../shared/UserAvatar';
import { buttonClass } from '../shared/buttonStyles';

const SECONDARY_SM = buttonClass('secondary', 'sm');

type Props = {
    state: LeagueState;
    token: string;
    userId?: string;
    onStateChange: (state: LeagueState) => void;
    /** The draft (or, without one, the season) started - the caller refetches and moves to it. */
    onStarted: () => void;
    /** The caller gave up their last team. */
    onLeft: () => void;
};

/** The league's teams and who runs each, how to invite more, and (commissioner) who can join, answering
 *  requests, changing who runs a team, CPU teams and starting the draft. Without a draft, managers enter their teams here before each
 *  season instead, and the commissioner starts it. Visitors to a public league just see who's in and the rules. */
export function LeagueMembersTab({ state, token, userId, onStateChange, onStarted, onLeft }: Props) {
    const { league, slots, join_requests: joinRequests, is_commissioner: isCommissioner } = state;
    const navigate = useNavigate();
    const [busy, setBusy] = useState<string | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [copied, setCopied] = useState<'code' | 'link' | null>(null);
    // The slot whose manager is being changed, or 'new' for an extra team
    const [pickingFor, setPickingFor] = useState<string | null>(null);
    // The CPU team whose roster is being picked, or 'new' to fill open seats
    const [pickingCpuTeamFor, setPickingCpuTeamFor] = useState<LeagueSlot | 'new' | null>(null);
    const [isEditingRules, setIsEditingRules] = useState(false);
    const [savingAccess, setSavingAccess] = useState<Partial<LeagueAccess> | null>(null);

    const isOpen = league.status === 'open';
    const openSeats = league.settings.team_count - slots.length;
    const cpuFill = !!league.settings.cpu_fill;
    // An MLB schedule needs a team for every club
    const isMlbSchedule = isMlbScheduleLeague(league.settings);
    const hasEnoughTeams = (isOpen && cpuFill && openSeats > 0) || (isMlbSchedule ? openSeats <= 0 : slots.length >= 2);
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
    const waitingOn = isEnteringTeams
        ? slots.filter(slot => slot.user_id && !slot.is_cpu_controlled && !entryBySlot.has(slot.slot_id))
        : [];
    const waitingOnClub = isMlbSchedule && isBetweenSeasons ? slots.filter(slot => slot.user_id && !slot.mlb_club) : [];
    // Entered, but the rules or the team changed since
    const misfits = isEnteringTeams ? slots.filter(slot => entryBySlot.get(slot.slot_id)?.problems.length) : [];
    const canStart = hasEnoughTeams && waitingOn.length === 0 && misfits.length === 0 && waitingOnClub.length === 0;
    const nextSeasonNumber = (state.season?.season_number ?? 0) + 1;
    const cpuFillNote = `${openSeats === 1 ? 'A CPU team takes' : 'CPU teams take'} the ${openSeats === 1 ? 'open seat' : `${openSeats} open seats`} when you start.`;

    // Playing a real schedule, each seat is a club's. Without the clubs (MLB couldn't be reached) they're one list
    const { divisions, withoutClub } = seatsByDivision(isMlbSchedule ? state.mlb_clubs : [], slots);

    const names = (waiting: LeagueSlot[]) => [...new Set(waiting.map(slot => slot.display_name))].join(', ');

    function startNote(): string {
        if (!hasEnoughTeams && isMlbSchedule) return `The MLB schedule needs all ${league.settings.team_count} teams. Invite more people, or turn on CPU teams.`;
        if (!hasEnoughTeams) return `You need at least 2 teams to ${isDraft ? 'draft' : 'play'}. Invite someone, or turn on CPU teams.`;
        if (waitingOnClub.length > 0) return `Waiting on an MLB club for ${names(waitingOnClub)}. You can pick one for them.`;
        if (waitingOn.length > 0) return `Waiting on a team from ${names(waitingOn)}. You can have the CPU build one for anyone who can't make it.`;
        if (misfits.length > 0) return `${misfits.length === 1 ? "A team doesn't" : `${misfits.length} teams don't`} fit the rules anymore: ${names(misfits)}. ${misfits.every(slot => !slot.user_id) ? 'Pick another roster for the CPU to play.' : 'They can edit or swap theirs, or you can have the CPU build one.'}`;
        const lockNote = isDraft ? 'The draft order is random, and nobody new can join after this.' : 'The season gets its own copy of each team, and nobody new can join after this.';
        if (!isOpen || openSeats <= 0) return lockNote;
        if (cpuFill) return `${cpuFillNote} ${lockNote}`;
        return `${openSeats} seat${openSeats === 1 ? ' is' : 's are'} still open - the ${isDraft ? 'draft' : 'season'} runs with the ${slots.length} teams here. Turn on CPU teams if you want ${league.settings.team_count}.`;
    }

    const start = () => run('start', async () => {
        if (isDraft) await startDraft(token, league.league_id, 1);
        else await startWithEnteredTeams(token, league.league_id, nextSeasonNumber);
        onStarted();
    });
    // Only members get the code
    const joinCode = league.join_code;
    const inviteLink = `${window.location.origin}/leagues/join/${joinCode}`;
    const leagueLink = `${window.location.origin}/leagues/${league.league_id}`;

    const hasInvite = (isOpen && !!joinCode) || isCommissioner;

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

    function copy(text: string, which: 'code' | 'link') {
        navigator.clipboard?.writeText(text).then(() => {
            setCopied(which);
            window.setTimeout(() => setCopied(null), 1500);
        });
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

    async function saveAccess(patch: Partial<LeagueAccess>) {
        setSavingAccess(patch);
        await run('access', async () => onStateChange(await updateLeague(token, league.league_id, patch)));
        setSavingAccess(null);
    }

    const saveCpuFill = (cpuFill: boolean) => run('cpu-fill', async () => {
        onStateChange(await updateLeague(token, league.league_id, { settings: { cpu_fill: cpuFill } }));
    });

    const answerRequest = (request: LeagueJoinRequest, approve: boolean) => run(`request-${request.user_id}`, async () => {
        onStateChange(await answerLeagueRequest(token, league.league_id, request.user_id, approve));
    });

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
            {isCommissioner && isOpen && joinRequests.length > 0 && (
                <JoinRequests requests={joinRequests} hasSeat={openSeats > 0} busy={busy} onAnswer={answerRequest} />
            )}

            {/* On a wide screen the teams take the main column, with everything about running the league beside them */}
            <div className="flex flex-col gap-5 lg:grid lg:grid-cols-[minmax(0,1fr)_20rem] lg:grid-rows-[auto_1fr] lg:items-start lg:gap-x-8 xl:grid-cols-[minmax(0,1fr)_22rem]">
                {hasInvite && (
                    <div className="flex flex-col gap-5 min-w-0 lg:col-start-2 lg:row-start-1">
                        {isOpen && joinCode && (
                            <section className="flex flex-col gap-2">
                                <Heading level="panel" as="h2">Invite</Heading>
                                <div className="flex flex-wrap items-center gap-2">
                                    <div className="flex items-center gap-2 rounded-card border border-(--divider) bg-(--background-secondary) pl-3 pr-1 py-1">
                                        <span className="font-display-upright text-[22px] leading-none tracking-[0.2em] text-(--text-primary) tabular-nums">{joinCode}</span>
                                        <button type="button" onClick={() => copy(joinCode, 'code')} className={SECONDARY_SM} title="Copy code" aria-label="Copy code">
                                            {copied === 'code' ? <FaCheck /> : <FaCopy />}
                                        </button>
                                    </div>
                                    <button type="button" onClick={() => copy(inviteLink, 'link')} className={SECONDARY_SM}>
                                        {copied === 'link' ? <FaCheck /> : <FaLink />}
                                        {copied === 'link' ? 'Link copied' : 'Copy invite link'}
                                    </button>
                                </div>
                            </section>
                        )}

                        {isCommissioner && (
                            <section className="flex flex-col items-start gap-2">
                                <div className="w-full max-w-xl">
                                    <LeagueAccessFields access={league} onChange={saveAccess} saving={savingAccess} showApproval={isOpen} />
                                </div>
                                {league.visibility === 'public' && (league.is_pool_shared ? (
                                    !isOpen && (
                                        <button type="button" onClick={() => copy(leagueLink, 'link')} className={SECONDARY_SM}>
                                            {copied === 'link' ? <FaCheck /> : <FaLink />}
                                            {copied === 'link' ? 'Link copied' : 'Copy league link'}
                                        </button>
                                    )
                                ) : (
                                    <SoftNotice>A release in the card pool is private or unpublished now, so only members can see this league.</SoftNotice>
                                ))}
                            </section>
                        )}
                    </div>
                )}

                <div className="flex flex-col gap-5 min-w-0 lg:col-start-1 lg:row-start-1 lg:row-span-2">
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
                        {isCommissioner && isOpen && (
                            <div className="w-full max-w-xl">
                                <CpuFillField isEnabled={cpuFill} onChange={saveCpuFill} isDisabled={busy !== null} />
                            </div>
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

                <div className={`flex flex-col gap-5 min-w-0 lg:col-start-2 ${hasInvite ? 'lg:row-start-2' : 'lg:row-start-1 lg:row-span-2'}`}>
                    <section className="flex flex-col gap-2">
                        <div className="flex items-center justify-between gap-3">
                            <Heading level="panel" as="h2">Rules</Heading>
                            {isCommissioner && isBetweenSeasons && (
                                <button type="button" onClick={() => setIsEditingRules(true)} disabled={busy !== null} className={SECONDARY_SM}>
                                    <FaPenToSquare /> Edit rules
                                </button>
                            )}
                        </div>
                        <LeagueRules rules={league} updates={isBetweenSeasons ? league.rule_changes : undefined} className="grid-cols-2 sm:grid-cols-4 lg:grid-cols-2" />
                    </section>

                    {error && <div className="lg:-order-2"><InlineError size="md">{error}</InlineError></div>}

                    {isCommissioner && (isOpen || isEnteringTeams) && (
                        <section className="flex flex-col items-start gap-1 lg:-order-1">
                            <button
                                type="button"
                                onClick={start}
                                disabled={busy !== null || !canStart}
                                className={buttonClass('feature', 'md')}
                            >
                                {busy === 'start' ? <FaSpinner className="animate-spin" /> : <FaPlay className="text-[12px]" />}
                                {isDraft ? 'Start draft' : `Start season ${nextSeasonNumber}`}
                            </button>
                            <span className="text-[11px] text-(--text-tertiary)">
                                {startNote()}
                            </span>
                            {misfits.length > 0 && (
                                <button type="button" onClick={checkEntries} disabled={busy !== null} className={SECONDARY_SM}>
                                    <FaArrowRotateRight className={busy === 'check' ? 'animate-spin' : ''} /> Check teams again
                                </button>
                            )}
                        </section>
                    )}
                </div>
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
            {isEditingRules && <EditRulesModal state={state} token={token} onSaved={onStateChange} onClose={() => setIsEditingRules(false)} />}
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

type JoinRequestsProps = {
    requests: LeagueJoinRequest[];
    hasSeat: boolean;
    /** The action in flight, `request-<user id>` for an answer here. */
    busy: string | null;
    onAnswer: (request: LeagueJoinRequest, approve: boolean) => void;
};

/** People waiting on the commissioner. Declined ones stay listed, so a no can be taken back. */
function JoinRequests({ requests, hasSeat, busy, onAnswer }: JoinRequestsProps) {
    return (
        <section className="flex flex-col gap-2">
            <Heading level="panel" as="h2">Requests to join</Heading>
            <div className="flex flex-col rounded-card border border-(--divider) divide-y divide-(--divider) overflow-hidden">
                {requests.map(request => {
                    const isDeclined = request.status === 'declined';
                    const showsUsername = request.username && request.username !== request.display_name;
                    return (
                        <div key={request.user_id} className="flex items-center gap-3 px-3 py-2 bg-(--background-secondary)">
                            <UserAvatar name={request.display_name} avatarUrl={request.avatar_url} size={32} />
                            <div className="flex-1 min-w-0">
                                <div className="text-[13px] font-bold text-(--text-primary) truncate">{request.display_name}</div>
                                <div className="text-[11px] text-(--text-tertiary) truncate">
                                    {[showsUsername && request.username, isDeclined ? 'Declined' : `Asked ${relativeTime(request.requested_at)}`].filter(Boolean).join(' · ')}
                                </div>
                            </div>
                            {!isDeclined && (
                                <button type="button" onClick={() => onAnswer(request, false)} disabled={busy !== null} className={SECONDARY_SM} title="Decline">
                                    <FaXmark /> <span className="hidden sm:inline">Decline</span>
                                </button>
                            )}
                            <button
                                type="button"
                                onClick={() => onAnswer(request, true)}
                                disabled={busy !== null || !hasSeat}
                                className={buttonClass(isDeclined ? 'secondary' : 'primary', 'sm')}
                                title={hasSeat ? 'Approve' : 'No open seats'}
                            >
                                {busy === `request-${request.user_id}` ? <FaSpinner className="animate-spin" /> : <FaCheck />} Approve
                            </button>
                        </div>
                    );
                })}
            </div>
            {!hasSeat && <span className="text-[11px] text-(--text-tertiary)">The league is full. Remove a member to approve someone else.</span>}
        </section>
    );
}
