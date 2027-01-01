import { useCallback, useState } from 'react';
import { FaCheck, FaSpinner } from 'react-icons/fa6';
import { addCpuTeams, checkCpuTeams, setCpuTeam, type LeagueSlot, type LeagueState, type LeagueTeamOption, type SkippedCpuTeam } from '../../api/leagues';
import { fetchPublicTeams, fetchTeamCollections, fetchUserTeams, type TeamSummary } from '../../api/userTeams';
import { useAsyncData } from '../../hooks/useAsyncData';
import CustomSelect from '../shared/CustomSelect';
import { EmptyState } from '../shared/EmptyState';
import { InlineError } from '../shared/InlineError';
import { Modal } from '../shared/Modal';
import { ProblemList } from '../shared/ProblemList';
import { TeamChip } from '../shared/TeamChip';
import { ManagerName } from '../shared/ManagerName';
import { buttonClass } from '../shared/buttonStyles';
import { checkBoxClass } from '../shared/fieldStyles';
import { TeamSearchInput } from '../team_builder/TeamSearchInput';
import { errorMessage, leagueTeamIdentity } from './leagueUi';

const SECONDARY_SM = buttonClass('secondary', 'sm');
const SEARCH_DEBOUNCE_MS = 300;
const PUBLIC_LIMIT = 60;
const MY_TEAMS = 'mine';
const PUBLIC_TEAMS = 'public';

type CpuTeamPickerProps = {
    state: LeagueState;
    /** A CPU team already in the league to give another roster, or null to fill open seats. */
    slot: LeagueSlot | null;
    token: string;
    onStateChange: (state: LeagueState) => void;
    onClose: () => void;
};

type CheckedTeam = { team: TeamSummary; option: LeagueTeamOption };

/** The commissioner picks the rosters CPU teams play: their own teams, a community collection's, or any public
 *  one. Fills several open seats at once, or swaps a single CPU team's roster. */
export function CpuTeamPicker({ state, slot, token, onStateChange, onClose }: CpuTeamPickerProps) {
    const { league, slots, entries } = state;
    const leagueId = league.league_id;
    const slotId = slot?.slot_id ?? null;
    const [source, setSource] = useState(MY_TEAMS);
    const [query, setQuery] = useState('');
    const [picked, setPicked] = useState<string[]>([]);
    const [skipped, setSkipped] = useState<SkippedCpuTeam[]>([]);
    const [showsMisfits, setShowsMisfits] = useState(false);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const { data: collections } = useAsyncData(fetchTeamCollections);
    const collection = collections?.find(({ slug }) => source === `collection:${slug}`);
    const search = source === PUBLIC_TEAMS ? query.trim() : '';
    // What's in already decides what still fits. The league page keeps polling behind this
    const entered = entries.map(entry => `${entry.slot_id}${entry.team_id}`).join();

    const load = useCallback(async (): Promise<CheckedTeam[]> => {
        const teams = collection ? collection.teams ?? []
            : source === PUBLIC_TEAMS ? await fetchPublicTeams(['user', 'official'], PUBLIC_LIMIT, 0, search || undefined)
            : await fetchUserTeams(token);
        const usable = teams.filter(team => !team.is_archived);
        const options = await checkCpuTeams(token, leagueId, usable.map(team => team.team_id), slotId);
        const optionById = new Map(options.map(option => [option.team_id, option]));
        return usable.flatMap(team => {
            const option = optionById.get(team.team_id);
            return option ? [{ team, option }] : [];
        });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `entered` checks the list again once a team goes in
    }, [collection, source, search, token, leagueId, slotId, entered]);
    const { data, error: loadError, isLoading } = useAsyncData(load, { delayMs: search ? SEARCH_DEBOUNCE_MS : undefined });

    const teams = isLoading ? null : data ?? [];
    const fitting = (teams ?? []).filter(({ option }) => option.problems.length === 0);
    const misfits = (teams ?? []).filter(({ option }) => option.problems.length > 0);
    const seats = slot ? 1 : Math.max(0, league.settings.team_count - slots.length);
    const unpicked = fitting.filter(({ team }) => !picked.includes(team.team_id));

    const changeSource = (next: string) => {
        setSource(next);
        setPicked([]);
        setSkipped([]);
    };

    const toggle = (teamId: string) => setPicked(current => {
        if (current.includes(teamId)) return current.filter(id => id !== teamId);
        if (slot) return [teamId];
        return current.length < seats ? [...current, teamId] : current;
    });

    async function save() {
        setSaving(true);
        setError(null);
        setSkipped([]);
        try {
            if (slot) {
                onStateChange(await setCpuTeam(token, leagueId, slot.slot_id, picked[0]));
                onClose();
                return;
            }
            const result = await addCpuTeams(token, leagueId, picked);
            onStateChange(result.state);
            setPicked([]);
            setSkipped(result.skipped);
            if (result.skipped.length === 0) onClose();
        } catch (err) {
            setError(errorMessage(err));
        } finally {
            setSaving(false);
        }
    }

    const footer = (
        <div className="flex flex-col gap-2 w-full">
            {error && <InlineError size="md">{error}</InlineError>}
            <div className="flex items-center gap-2">
                <span className="mr-auto text-[12px] text-(--text-secondary) tabular-nums">
                    {!slot && `${picked.length} picked · ${seats} open seat${seats === 1 ? '' : 's'}`}
                </span>
                <button type="button" onClick={onClose} className={SECONDARY_SM}>{skipped.length > 0 ? 'Done' : 'Cancel'}</button>
                <button type="button" onClick={save} disabled={picked.length === 0 || saving} className={buttonClass('primary', 'sm')}>
                    {saving ? <FaSpinner className="animate-spin" /> : <FaCheck className="text-[10px]" />}
                    {slot ? 'Use this team' : `Add ${picked.length || ''} team${picked.length === 1 ? '' : 's'}`}
                </button>
            </div>
        </div>
    );

    return (
        <Modal
            title={slot ? 'Pick a CPU team' : 'Add CPU teams'}
            subtitle={slot
                ? `The CPU plays this roster in place of ${slot.display_name}'s next season`
                : "Each takes an open seat. You get your own copy of anyone else's team"}
            onClose={onClose}
            footer={footer}
            size="md"
        >
            <div className="flex flex-col gap-3 p-4">
                <CustomSelect
                    value={source}
                    onChange={changeSource}
                    options={[
                        { value: MY_TEAMS, label: 'My teams' },
                        { value: PUBLIC_TEAMS, label: 'All public teams' },
                        ...(collections ?? []).filter(({ teams }) => teams?.length).map(({ slug, title }) => ({ value: `collection:${slug}`, label: title, group: 'Collections' })),
                    ]}
                    prefix="From"
                    size="md"
                />
                {source === PUBLIC_TEAMS && <TeamSearchInput value={query} onChange={setQuery} placeholder="Search public teams by name…" />}

                {skipped.length > 0 && (
                    <div className="flex flex-col gap-2 rounded-card border border-(--divider) bg-(--background-secondary) px-3 py-2">
                        <span className="text-[13px] font-bold text-(--text-primary)">
                            {skipped.length === 1 ? "1 team wasn't added" : `${skipped.length} teams weren't added`}
                        </span>
                        {skipped.map(({ team_id, name, problems }) => (
                            <div key={team_id} className="flex flex-col gap-0.5">
                                {name && <span className="text-[12px] text-(--text-secondary)">{name}</span>}
                                <ProblemList problems={problems} />
                            </div>
                        ))}
                    </div>
                )}

                {loadError ? <InlineError size="md">{errorMessage(loadError)}</InlineError> : !teams ? <PickerSkeleton /> : (
                    <>
                        {!slot && fitting.length > 1 && (
                            <div className="flex items-center justify-between gap-3">
                                <span className="text-[12px] text-(--text-secondary) tabular-nums">{fitting.length} fit this league's rules</span>
                                {unpicked.length > 0 && picked.length < seats ? (
                                    <button
                                        type="button"
                                        onClick={() => setPicked(current => [...current, ...unpicked.map(({ team }) => team.team_id)].slice(0, seats))}
                                        className={SECONDARY_SM}
                                    >
                                        {fitting.length <= seats ? 'Pick all' : `Pick ${seats}`}
                                    </button>
                                ) : <button type="button" onClick={() => setPicked([])} className={SECONDARY_SM}>Clear</button>}
                            </div>
                        )}
                        {fitting.length > 0 ? (
                            <ul className="flex flex-col rounded-card border border-(--divider) divide-y divide-(--divider) overflow-hidden">
                                {fitting.map(({ team, option }) => {
                                    const isPicked = picked.includes(team.team_id);
                                    return (
                                        <li key={team.team_id}>
                                            <button
                                                type="button"
                                                role="checkbox"
                                                aria-checked={isPicked}
                                                onClick={() => toggle(team.team_id)}
                                                disabled={saving || (!slot && !isPicked && picked.length >= seats)}
                                                className="w-full flex items-center gap-3 px-3 py-2 max-sm:min-h-11 text-left bg-(--background-secondary) hover:bg-(--background-tertiary) disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
                                            >
                                                <span aria-hidden className={`w-4 h-4 text-[9px] ${checkBoxClass(isPicked)}`}>{isPicked && <FaCheck />}</span>
                                                <TeamChip team={leagueTeamIdentity(team)} className="shrink-0" />
                                                <span className="flex-1 min-w-0 flex flex-col">
                                                    <span className="text-[13px] font-bold text-(--text-primary) truncate">{team.name}</span>
                                                    {source !== MY_TEAMS && team.creator_username && <ManagerName manager={`@${team.creator_username}`} />}
                                                </span>
                                                {option.points !== null && <span className="shrink-0 text-[12px] text-(--text-secondary) tabular-nums">{Math.round(option.points)} pts</span>}
                                            </button>
                                        </li>
                                    );
                                })}
                            </ul>
                        ) : (
                            <EmptyState size="inline">{misfits.length > 0 ? "None of these teams fit this league's rules." : 'No teams here.'}</EmptyState>
                        )}

                        {misfits.length > 0 && (
                            <div className="flex flex-col items-start gap-2">
                                <button type="button" onClick={() => setShowsMisfits(shown => !shown)} aria-expanded={showsMisfits} className={SECONDARY_SM}>
                                    {showsMisfits ? 'Hide' : 'Show'} {misfits.length} {misfits.length === 1 ? "team that doesn't" : "teams that don't"} fit
                                </button>
                                {showsMisfits && (
                                    <ul className="w-full flex flex-col rounded-card border border-(--divider) divide-y divide-(--divider) overflow-hidden">
                                        {misfits.map(({ team, option }) => (
                                            <li key={team.team_id} className="flex flex-col gap-1 px-3 py-2 bg-(--background-secondary)">
                                                <span className="text-[13px] font-bold text-(--text-primary) truncate">{team.name}</span>
                                                <ProblemList problems={option.problems} />
                                            </li>
                                        ))}
                                    </ul>
                                )}
                            </div>
                        )}
                    </>
                )}
            </div>
        </Modal>
    );
}

function PickerSkeleton() {
    return (
        <div aria-hidden className="flex flex-col gap-px animate-pulse">
            {Array.from({ length: 6 }, (_, i) => <div key={i} className="h-11 rounded-plate bg-(--background-tertiary)" />)}
        </div>
    );
}
