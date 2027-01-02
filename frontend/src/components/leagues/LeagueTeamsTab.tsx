import { useState, type ReactNode } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { FaArrowRotateRight, FaListCheck, FaLocationDot, FaPenToSquare, FaPlus, FaRobot, FaSpinner, FaUserMinus, FaUserPen, FaUserPlus, FaXmark } from 'react-icons/fa6';
import {
    addLeagueSlot, checkLeagueEntries, removeLeagueSlot, setCpuTeam, setSlotCpuControl, setSlotManager, updateLeagueSlot,
    type LeagueSlot, type LeagueSlotPlacement, type LeagueState,
} from '../../api/leagues';
import { relativeTime } from '../../functions/formatters';
import { COMMISSIONER_ROLE_LABEL, commissionerRole, errorMessage, isBetweenSeasons as isLeagueBetweenSeasons, isDraftLeague, isMlbScheduleLeague, leagueTeamPath, managersOf, seatsByDivision, slotPlacementNotes, usesSlotPlacement } from './leagueUi';
import { CpuTeamPicker } from './CpuTeamPicker';
import { leagueStart } from './leagueStart';
import { LeagueTeamEntry } from './LeagueTeamEntry';
import { LeagueTeamTile, OpenSeatTile, TEAM_TILE_GRID_CLASS } from './LeagueTeamTile';
import { ManagerInvite } from './ManagerInvite';
import { ManagerPicker } from './ManagerPicker';
import { leagueRuleUpdates, teamRulesSummary } from './ruleHelpers';
import { SlotPlacement } from './SlotPlacement';
import { Eyebrow } from '../shared/Eyebrow';
import { Heading } from '../shared/Heading';
import { InlineError } from '../shared/InlineError';
import { Modal } from '../shared/Modal';
import { ProblemList } from '../shared/ProblemList';
import type { MenuAction } from '../shared/ActionMenu';
import type { AccoladesFor } from '../../hooks/useLeagueAccolades';
import { useLeagueGameRules } from '../../hooks/useLeagueGameRules';
import { useLeagueTeamPreviews } from '../../hooks/useLeagueTeamPreviews';
import { buttonClass } from '../shared/buttonStyles';

const SECONDARY_SM = buttonClass('secondary', 'sm');

type Props = {
    state: LeagueState;
    token: string;
    userId?: string;
    accoladesFor: AccoladesFor;
    onStateChange: (state: LeagueState) => void;
    /** The caller gave up their last team. */
    onLeft: () => void;
};

/** The league's teams as tiles, each opening its roster (`LeagueTeamRoster`), with who runs it, and (commissioner) changing who runs a team and CPU teams. Without a draft, managers enter their teams here before each season. Visitors to a public
 *  league just see who's in. The rules have their own tab, and inviting people, answering requests
 *  and the league's own settings are in the Commissioner tab. */
export function LeagueTeamsTab({ state, token, userId, accoladesFor, onStateChange, onLeft }: Props) {
    const { league, slots, is_commissioner: isCommissioner, is_head_commissioner: isHeadCommissioner } = state;
    const navigate = useNavigate();
    const [busy, setBusy] = useState<string | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [isAddingTeam, setIsAddingTeam] = useState(false);
    // The team with something open over the page. Only its id is kept, since the league is polled behind it
    const [opened, setOpened] = useState<{ slotId: string; panel: 'manager' | 'invite' | 'placement' | 'problems' } | null>(null);
    // The CPU team whose roster is being picked, or 'new' to fill open seats
    const [pickingCpuTeamFor, setPickingCpuTeamFor] = useState<LeagueSlot | 'new' | null>(null);

    const isOpen = league.status === 'open';
    const openSeats = league.settings.team_count - slots.length;
    const cpuFill = !!league.settings.cpu_fill;
    const isMlbSchedule = isMlbScheduleLeague(league.settings);
    // Without a draft, every season starts from the teams entered here
    const isDraft = isDraftLeague(league.settings);
    const isBetweenSeasons = isLeagueBetweenSeasons(state);
    const isEnteringTeams = !isDraft && isBetweenSeasons;
    // Teams entered for the next season are only shown to members until it starts
    const canViewTeams = !isEnteringTeams || state.my_slot_ids.length > 0;
    const entryBySlot = new Map(state.entries.map(entry => [entry.slot_id, entry]));
    const teamBySlot = new Map(state.teams.map(team => [team.slot_id, team]));
    const mySlots = slots.filter(slot => state.my_slot_ids.includes(slot.slot_id));
    const people = new Map([...managersOf(slots)].map(([id, slot]) => [id, slot.display_name]));
    const isLastTeam = (slot: LeagueSlot) => slots.filter(other => other.user_id === slot.user_id).length === 1;
    const { misfits } = leagueStart(state);
    const placementLabel = isMlbSchedule ? 'Change club' : (league.settings.divisions ?? []).length > 0 ? 'Change division' : 'Limit its cards';
    const showsTeamRules = isEnteringTeams && mySlots.length > 0;
    const { catalog: simCatalog } = useLeagueGameRules();
    const [lastRuleChange] = isBetweenSeasons ? leagueRuleUpdates(league, league.rule_changes, simCatalog) : [];

    const shownTeams = isEnteringTeams ? state.entries : state.teams;
    const { previews, loadImages } = useLeagueTeamPreviews(
        token, league.league_id, [state.season?.season_id, state.season?.status, ...shownTeams.map(team => team.team_id)].join(),
    );

    // Without the clubs of a real schedule (MLB couldn't be reached) they're one list
    const divisions = seatsByDivision(state);
    const openSeatTiles = Array.from({ length: isOpen ? Math.max(0, openSeats) : 0 }, (_, i) => <OpenSeatTile key={`open-${i}`} note={cpuFill ? 'CPU if nobody joins' : undefined} />);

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
        setOpened(null);
    });

    const place = (slot: LeagueSlot, placement: LeagueSlotPlacement) => run(`place-${slot.slot_id}`, async () => {
        onStateChange(await updateLeagueSlot(token, league.league_id, slot.slot_id, placement));
    });

    const addTeam = (newUserId: string) => run('add-team', async () => {
        onStateChange(await addLeagueSlot(token, league.league_id, newUserId));
        setIsAddingTeam(false);
    });

    const checkEntries = () => run('check', async () => onStateChange(await checkLeagueEntries(token, league.league_id)));

    /** What a change of manager means for a team. */
    const handoverNote = (slot: LeagueSlot) => [
        slot.user_id && isLastTeam(slot) && `This takes ${slot.display_name} out of the league.`,
        state.season && !isDraft && 'The new manager gets a copy of its roster in My Teams, entered for the next season.',
        state.season && 'Past seasons stay with whoever ran the team then.',
    ].filter(Boolean).join(' ');

    /** Everyone else a team could be handed to. */
    const othersFor = (slot: LeagueSlot) => new Map([...people].filter(([id]) => id !== slot.user_id));

    const renderSlot = (slot: LeagueSlot) => {
        const isMe = slot.user_id === userId;
        const role = commissionerRole(league, slot.user_id);
        // The head commissioner can't be taken out of the league, and only they can take out a co-commissioner
        const isKeptIn = isLastTeam(slot) && (role === 'head' || (role === 'co' && !isMe && !isHeadCommissioner));
        const canRemove = isOpen && !isKeptIn && (isCommissioner || isMe);
        const isLeaving = isMe && isLastTeam(slot);
        const entry = isEnteringTeams ? entryBySlot.get(slot.slot_id) : undefined;
        const team = isEnteringTeams ? entry : teamBySlot.get(slot.slot_id);
        const canHandOver = isCommissioner && !isKeptIn;
        // The CPU only makes a roster, so it's offered until rosters are set - and to anyone who needs to switch it off
        const canPickCpuTeam = isCommissioner && !slot.user_id && isEnteringTeams;
        const canSetCpu = !!slot.user_id && (!entry || entry.problems.length > 0 || slot.is_cpu_controlled) && (isCommissioner || isMe)
            && (isOpen || isEnteringTeams || state.season?.status === 'drafting' || slot.is_cpu_controlled);
        // The commissioner between seasons: any of it. The team's manager before the first season: a club nobody has yet
        const canPickClub = isMe && isOpen && isMlbSchedule;
        const canPlace = (isCommissioner && isBetweenSeasons && usesSlotPlacement(league.settings)) || canPickClub;
        const problems = entry?.problems ?? [];

        // The one thing the team is waiting on goes on the tile, and isn't repeated in its menu
        const needsCpuTeam = canPickCpuTeam && (!entry || problems.length > 0);
        const needsClub = canPickClub && !slot.mlb_club;
        const canTakeOver = canSetCpu && slot.is_cpu_controlled && isMe;
        const primaryAction = needsCpuTeam ? (
            <button type="button" onClick={() => setPickingCpuTeamFor(slot)} disabled={busy !== null} className={SECONDARY_SM} title="Pick the roster this CPU team plays">
                <FaListCheck /> {entry ? 'Swap team' : 'Pick team'}
            </button>
        ) : needsClub ? (
            <button type="button" onClick={() => setOpened({ slotId: slot.slot_id, panel: 'placement' })} disabled={busy !== null} className={SECONDARY_SM}>
                <FaLocationDot /> Pick a club
            </button>
        ) : canTakeOver ? (
            <button type="button" onClick={() => toggleCpuControl(slot)} disabled={busy !== null} className={SECONDARY_SM} title={isDraft ? 'Give yourself the picks back' : 'Stop the CPU from building this team'}>
                {busy === `cpu-${slot.slot_id}` ? <FaSpinner className="animate-spin" /> : <FaRobot />} Take over
            </button>
        ) : undefined;

        const cpuBuildsTitle = `The CPU builds a team for ${isMe ? 'you' : slot.display_name} ${entry ? "to replace the one that doesn't fit" : "if there's none entered"}`;
        const actions: MenuAction[] = [
            ...(canPickCpuTeam && !needsCpuTeam ? [{ label: 'Swap team', icon: <FaListCheck />, title: 'Pick the roster this CPU team plays', onSelect: () => setPickingCpuTeamFor(slot) }] : []),
            ...(canPickCpuTeam && entry && entry.owner_user_id === userId ? [{ label: 'Edit team', icon: <FaPenToSquare />, onSelect: () => navigate(`/teams/${entry.team_id}`) }] : []),
            ...(canPickCpuTeam && entry && !isOpen ? [{ label: 'Let the CPU build it', icon: <FaRobot />, title: 'The CPU builds a roster in place of this one', onSelect: () => letCpuBuild(slot) }] : []),
            ...(canSetCpu && !canTakeOver ? [slot.is_cpu_controlled
                ? { label: 'Give back from CPU', icon: <FaRobot />, title: isDraft ? `Give ${slot.display_name} the picks back` : 'Stop the CPU from building this team', onSelect: () => toggleCpuControl(slot) }
                : { label: isDraft ? 'CPU drafts' : 'CPU builds', icon: <FaRobot />, title: isDraft ? `The CPU makes all of ${isMe ? 'your' : `${slot.display_name}'s`} picks until it's switched off` : cpuBuildsTitle, onSelect: () => toggleCpuControl(slot) },
            ] : []),
            ...(canPlace && !needsClub ? [{ label: placementLabel, icon: <FaLocationDot />, onSelect: () => setOpened({ slotId: slot.slot_id, panel: 'placement' }) }] : []),
            ...(canHandOver ? [{ label: 'Invite a new manager', icon: <FaUserPlus />, title: 'Invite someone to take this team over by username or link, even if they aren\'t in the league', onSelect: () => setOpened({ slotId: slot.slot_id, panel: 'invite' }) }] : []),
            ...(canHandOver && othersFor(slot).size > 0 ? [{ label: 'Change manager', icon: <FaUserPen />, onSelect: () => setOpened({ slotId: slot.slot_id, panel: 'manager' }) }] : []),
            ...(canRemove ? [{ label: isLeaving ? 'Leave league' : 'Remove team', icon: isLeaving ? <FaXmark /> : <FaUserMinus />, isDanger: true, onSelect: () => handleRemove(slot) }] : []),
        ];

        const preview = team && previews?.get(team.team_id);
        const status = (slot.is_cpu_controlled || canPickCpuTeam) && !entry ? (isDraft ? 'CPU drafting' : 'CPU builds')
            : isEnteringTeams && slot.user_id && !entry ? 'No team yet'
            : state.season?.status === 'drafting' && !preview?.is_full ? 'Drafting' : undefined;
        return (
            <LeagueTeamTile
                key={slot.slot_id}
                slot={slot}
                isMine={isMe}
                team={team}
                teamPath={team && canViewTeams ? leagueTeamPath(league.league_id, team.team_id) : undefined}
                preview={preview}
                onVisible={loadImages}
                role={[role && COMMISSIONER_ROLE_LABEL[role], !slot.user_id && 'CPU'].filter(Boolean).join(' · ') || 'Member'}
                status={status}
                placement={slotPlacementNotes(slot, league.settings)}
                accolades={accoladesFor(slot.slot_id)}
                problemCount={problems.length}
                onShowProblems={() => setOpened({ slotId: slot.slot_id, panel: 'problems' })}
                primaryAction={primaryAction}
                actions={actions}
                isBusy={busy !== null}
            />
        );
    };

    const openedSlot = opened && slots.find(slot => slot.slot_id === opened.slotId);
    const openedName = openedSlot ? ((isEnteringTeams ? entryBySlot : teamBySlot).get(openedSlot.slot_id)?.name ?? openedSlot.display_name) : undefined;
    const closePanel = () => setOpened(null);

    return (
        <div className="flex flex-col gap-5">
            {error && <InlineError size="md">{error}</InlineError>}

            {(showsTeamRules || lastRuleChange) && (
                <p className="text-[12px] text-(--text-secondary)">
                    {showsTeamRules && <><span className="font-bold text-(--text-primary)">Team rules:</span> {teamRulesSummary(league)} · </>}
                    {lastRuleChange && `Rules changed ${relativeTime(lastRuleChange.changed_at)} · `}
                    <Link to={`/leagues/${league.league_id}/rules`} className="whitespace-nowrap font-bold text-(--showdown-blue) hover:underline">See the rules</Link>
                </p>
            )}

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
                <div className="flex flex-col gap-4 mt-2">
                    {divisions.map(({ name, seats, openClubs, isMine }) => (
                        <SeatGroup key={name} label={isMine ? `${name} · Your division` : name} openClubs={openClubs.map(club => club.abbreviation)}>
                            {seats.map(renderSlot)}
                            {!name && openSeatTiles}
                        </SeatGroup>
                    ))}
                    {divisions[0].name && !isMlbSchedule && openSeatTiles.length > 0 && <SeatGroup label="Open seats">{openSeatTiles}</SeatGroup>}
                </div>
                {isCommissioner && isOpen && openSeats > 0 && (isAddingTeam ? (
                    <ManagerPicker
                        people={people}
                        confirmLabel="Add team"
                        note="Takes an open seat. They run it alongside the team they have."
                        isBusy={busy === 'add-team'}
                        onConfirm={addTeam}
                        onCancel={() => setIsAddingTeam(false)}
                    />
                ) : (
                    <div className="flex flex-wrap gap-2">
                        {!isDraft && (
                            <button type="button" onClick={() => setPickingCpuTeamFor('new')} disabled={busy !== null} className={SECONDARY_SM}>
                                <FaRobot /> Add CPU teams
                            </button>
                        )}
                        <button type="button" onClick={() => setIsAddingTeam(true)} disabled={busy !== null} className={SECONDARY_SM}>
                            <FaPlus className="text-[10px]" /> Give someone another team
                        </button>
                    </div>
                ))}
            </section>
            {openedSlot && opened.panel === 'problems' && (
                <Modal title={openedName} subtitle="What keeps this team from playing" size="sm" onClose={closePanel}>
                    <div className="p-4"><ProblemList problems={entryBySlot.get(openedSlot.slot_id)?.problems ?? []} /></div>
                </Modal>
            )}
            {openedSlot && opened.panel === 'placement' && (
                <Modal title={placementLabel} subtitle={openedName} size="sm" onClose={closePanel}>
                    <div className="flex flex-col gap-3 p-4">
                        {error && <InlineError size="md">{error}</InlineError>}
                        <SlotPlacement
                            slot={openedSlot}
                            slots={slots}
                            settings={league.settings}
                            clubs={state.mlb_clubs}
                            canEdit={isCommissioner && isBetweenSeasons}
                            canPickClub={openedSlot.user_id === userId && isOpen}
                            isBusy={busy === `place-${openedSlot.slot_id}`}
                            onChange={placement => place(openedSlot, placement)}
                        />
                    </div>
                </Modal>
            )}
            {openedSlot && opened.panel === 'invite' && (
                <Modal title="Invite a new manager" subtitle={openedName} size="sm" onClose={closePanel}>
                    <div className="p-4">
                        <ManagerInvite
                            leagueId={league.league_id}
                            slotId={openedSlot.slot_id}
                            token={token}
                            note={`The first person to accept takes the team over. It works once, at any point in a season. ${handoverNote(openedSlot)}`.trim()}
                            onCancelled={closePanel}
                        />
                    </div>
                </Modal>
            )}
            {openedSlot && opened.panel === 'manager' && (
                <Modal title="Change manager" subtitle={openedName} size="sm" onClose={closePanel}>
                    <div className="flex flex-col gap-3 p-4">
                        {error && <InlineError size="md">{error}</InlineError>}
                        <ManagerPicker
                            people={othersFor(openedSlot)}
                            confirmLabel="Hand over"
                            note={handoverNote(openedSlot) || 'They run this team from now on.'}
                            isBusy={busy === `manager-${openedSlot.slot_id}`}
                            onConfirm={newUserId => changeManager(openedSlot, newUserId)}
                            onCancel={closePanel}
                        />
                    </div>
                </Modal>
            )}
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

/** A grid of team tiles, under their division's name when the league has them, with the clubs nobody has listed below:
 *  a real schedule has up to 30, too many for a tile each. */
function SeatGroup({ label, openClubs = [], children }: { label?: string; openClubs?: string[]; children: ReactNode }) {
    return (
        <div className="flex flex-col gap-1.5">
            {label && <Eyebrow>{label}</Eyebrow>}
            <div className={`${TEAM_TILE_GRID_CLASS} empty:hidden`}>{children}</div>
            {openClubs.length > 0 && <p className="text-[12px] text-(--text-tertiary)">Open: {openClubs.join(', ')}</p>}
        </div>
    );
}
