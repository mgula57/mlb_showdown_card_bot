import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { FaPenToSquare, FaPlus, FaSpinner, FaXmark } from 'react-icons/fa6';
import { fetchTeamOptions, setLeagueEntry, type League, type LeagueEntry, type LeagueState, type LeagueTeamOption } from '../../api/leagues';
import { createTeam, fetchUserTeams, type TeamSummary } from '../../api/userTeams';
import { cleanPlayerFilters } from '../../domain/playerFilters';
import { buildDefaultTeamPayload, numberedName } from '../../domain/newTeam';
import { useAuth } from '../auth/AuthContext';
import { EmptyState } from '../shared/EmptyState';
import { Heading } from '../shared/Heading';
import { InlineError } from '../shared/InlineError';
import { ProblemList } from '../shared/ProblemList';
import { SoftNotice } from '../shared/SoftNotice';
import { TeamChip } from '../shared/TeamChip';
import { buttonClass } from '../shared/buttonStyles';
import { TeamCard } from '../team_builder/TeamCard';
import { errorMessage, leaguePoolSources, leagueTeamIdentity } from './leagueUi';
import { leagueSets, leagueSetsBySource } from './ruleHelpers';

const SECONDARY_SM = buttonClass('secondary', 'sm');

type LeagueTeamEntryProps = {
    league: League;
    /** The slot of mine this team is for. */
    slotId: string;
    title: string;
    /** Every team code its cards may have, or null for any. */
    allowedCardTeams: string[] | null;
    /** It can't pick cards until it has an MLB club, whose franchise they have to come from. */
    needsClub: boolean;
    /** What my other slots have in. A team can only be entered once, so this refreshes what fits. */
    enteredElsewhere: string;
    /** The team I have in now, if any. */
    entry: LeagueEntry | null;
    /** My name in the league, for naming a new team. */
    displayName: string;
    token: string;
    onStateChange: (state: LeagueState) => void;
};

type CheckedTeam = { team: TeamSummary; option: LeagueTeamOption };

/** Picking my team for a league without a draft: my Team Builder teams that fit its rules, and what
 *  keeps each of the others out. */
export function LeagueTeamEntry({ league, slotId, title, allowedCardTeams, needsClub, enteredElsewhere, entry, displayName, token, onStateChange }: LeagueTeamEntryProps) {
    const navigate = useNavigate();
    const { userSettings } = useAuth();
    const [teams, setTeams] = useState<CheckedTeam[] | null>(null);
    const [busy, setBusy] = useState<string | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [showsMisfits, setShowsMisfits] = useState(false);
    const leagueId = league.league_id;
    const cardTeams = allowedCardTeams?.join('/') ?? '';

    useEffect(() => {
        let cancelled = false;
        Promise.all([fetchUserTeams(token), fetchTeamOptions(token, leagueId, slotId)])
            .then(([summaries, options]) => {
                if (cancelled) return;
                const optionById = new Map(options.map(option => [option.team_id, option]));
                setTeams(summaries.flatMap(team => {
                    const option = optionById.get(team.team_id);
                    return option && !team.is_archived ? [{ team, option }] : [];
                }));
            })
            .catch(err => { if (!cancelled) setError(errorMessage(err)); });
        return () => { cancelled = true; };
    }, [token, leagueId, slotId, enteredElsewhere, cardTeams, league.updated_at]);

    const { fitting, misfits } = useMemo(() => ({
        fitting: (teams ?? []).filter(({ option }) => option.problems.length === 0),
        misfits: (teams ?? []).filter(({ option }) => option.problems.length > 0),
    }), [teams]);
    // A team can be edited after it's entered, and that's checked with the rest of mine
    const entryProblems = teams?.find(({ team }) => team.team_id === entry?.team_id)?.option.problems ?? entry?.problems ?? [];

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

    const enter = (teamId: string | null) => run(teamId ?? 'withdraw', async () => {
        onStateChange(await setLeagueEntry(token, leagueId, slotId, teamId));
    });

    /** Start a Team Builder team already set to the league's rules. */
    const buildTeam = () => run('new', async () => {
        const { settings } = league;
        const leagueFilters = cleanPlayerFilters({
            ...settings.player_filters,
            ...(leaguePoolSources(settings).includes('RELEASE') && { release_edition_id: league.edition_ids }),
        });
        const playerFilters = allowedCardTeams
            ? { ...leagueFilters, team: leagueFilters.team?.filter(team => allowedCardTeams.includes(team)) ?? allowedCardTeams }
            : leagueFilters;
        const baseName = `${displayName} - ${league.name}`;
        const team = await createTeam(buildDefaultTeamPayload({
            displayName,
            showdownSet: league.showdown_set,
            defaultPrimaryColor: userSettings?.default_primary_color,
            defaultSecondaryColor: userSettings?.default_secondary_color,
            overrides: {
                name: numberedName(baseName, (teams ?? []).filter(({ team }) => team.name.startsWith(baseName)).length),
                pts_limit: settings.pts_cap,
                roster_size: settings.roster_size,
                num_starters: settings.num_starters,
                min_bench: settings.min_bench,
                min_bullpen: settings.min_bullpen,
                allowed_card_sources: leaguePoolSources(settings),
                allowed_sets: leagueSets(league),
                allowed_sets_by_source: leagueSetsBySource(league),
                player_filters: Object.keys(playerFilters).length ? playerFilters : null,
                creation_source: 'new_team',
            },
        }), token);
        navigate(`/teams/${team.team_id}`, { state: { isNewTeam: true } });
    });

    return (
        <section className="flex flex-col gap-3">
            <div className="flex items-center justify-between gap-3">
                <Heading level="panel" as="h2">{title}</Heading>
                <button type="button" onClick={buildTeam} disabled={busy !== null || !teams || needsClub} className={SECONDARY_SM}>
                    {busy === 'new' ? <FaSpinner className="animate-spin" /> : <FaPlus className="text-[10px]" />}
                    Build a team for this league
                </button>
            </div>

            {needsClub ? <SoftNotice>Pick this team's MLB club below first. Its cards have to come from that franchise.</SoftNotice>
                : cardTeams && <p className="text-[12px] text-(--text-secondary)">This team can only use <span className="font-bold text-(--text-primary)">{cardTeams}</span> cards.</p>}

            {entry && (
                <div className="flex flex-col gap-2 rounded-card border border-(--divider) bg-(--background-secondary) px-3 py-2">
                    <div className="flex items-center gap-3">
                        <TeamChip team={leagueTeamIdentity(entry)} />
                        <div className="flex-1 min-w-0">
                            <div className="text-[13px] font-bold text-(--text-primary) truncate">{entry.name}</div>
                            <div className="text-[11px] text-(--text-tertiary)">
                                {entryProblems.length > 0 ? "This team doesn't fit the rules anymore. Edit it or swap it so the season can start."
                                    : "You're in. The season plays with this team as it is when the commissioner starts."}
                            </div>
                        </div>
                        <button type="button" onClick={() => navigate(`/teams/${entry.team_id}`)} className={SECONDARY_SM} title="Edit team">
                            <FaPenToSquare /> <span className="hidden sm:inline">Edit</span>
                        </button>
                        <button type="button" onClick={() => enter(null)} disabled={busy !== null} className={SECONDARY_SM} title="Take it out">
                            {busy === 'withdraw' ? <FaSpinner className="animate-spin" /> : <FaXmark />}
                            <span className="hidden sm:inline">Take it out</span>
                        </button>
                    </div>
                    <ProblemList problems={entryProblems} />
                </div>
            )}

            {!teams ? (!error && <TeamsSkeleton />) : (
                <>
                    {fitting.length > 0 ? (
                        <>
                            <p className="text-[12px] text-(--text-secondary)">
                                {entry ? 'Pick another to swap it in.' : 'These fit the rules. Pick one to enter it.'}
                            </p>
                            <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                                {fitting.map(({ team, option }) => (
                                    <div key={team.team_id} className="flex flex-col gap-1">
                                        <TeamCard
                                            team={team}
                                            isSelected={team.team_id === entry?.team_id}
                                            onClick={busy !== null || team.team_id === entry?.team_id ? undefined : () => enter(team.team_id)}
                                        />
                                        <span className="flex items-center gap-1.5 text-[11px] text-(--text-tertiary) tabular-nums">
                                            {busy === team.team_id && <FaSpinner className="animate-spin" />}
                                            {/* The league may price a team differently than its own settings do */}
                                            {option.points !== null && Math.round(option.points) !== Math.round(team.total_points) && `${Math.round(option.points)} pts in this league`}
                                        </span>
                                    </div>
                                ))}
                            </div>
                        </>
                    ) : !entry && (
                        <EmptyState size="inline">None of your teams fit this league's rules yet.</EmptyState>
                    )}

                    {misfits.length > 0 && (
                        <div className="flex flex-col items-start gap-2">
                            <button type="button" onClick={() => setShowsMisfits(shown => !shown)} aria-expanded={showsMisfits} className={SECONDARY_SM}>
                                {showsMisfits ? 'Hide' : 'Show'} {misfits.length} {misfits.length === 1 ? "team that doesn't" : "teams that don't"} fit
                            </button>
                            {showsMisfits && (
                                <ul className="w-full flex flex-col rounded-card border border-(--divider) divide-y divide-(--divider) overflow-hidden">
                                    {misfits.map(({ team, option }) => (
                                        <li key={team.team_id} className="flex items-start gap-3 px-3 py-2 bg-(--background-secondary)">
                                            <div className="flex-1 min-w-0 flex flex-col gap-1">
                                                <span className="text-[13px] font-bold text-(--text-primary) truncate">{team.name}</span>
                                                <ProblemList problems={option.problems} />
                                            </div>
                                            <button type="button" onClick={() => navigate(`/teams/${team.team_id}`)} className={SECONDARY_SM} title="Edit team" aria-label={`Edit ${team.name}`}>
                                                <FaPenToSquare />
                                            </button>
                                        </li>
                                    ))}
                                </ul>
                            )}
                        </div>
                    )}
                </>
            )}

            {error && <InlineError size="md">{error}</InlineError>}
        </section>
    );
}

function TeamsSkeleton() {
    return (
        <div aria-hidden className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
            {Array.from({ length: 3 }, (_, i) => <div key={i} className="h-20 rounded-control bg-(--background-tertiary) animate-pulse" />)}
        </div>
    );
}
