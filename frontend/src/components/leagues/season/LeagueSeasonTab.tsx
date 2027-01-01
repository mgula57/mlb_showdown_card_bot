import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { FaArrowRotateRight, FaForward, FaPenToSquare, FaPlay, FaShuffle, FaSpinner, FaTrophy, FaUsers } from 'react-icons/fa6';
import { SimResult } from '../../team_builder/sim/SimResult';
import BackButton from '../../shared/BackButton';
import { TeamChip } from '../../shared/TeamChip';
import {
    fetchSeason, runItBack, simSeason, startDraft, startSeason,
    type League, type LeagueTeam, type SeasonPayload, type SimTarget,
} from '../../../api/leagues';
import { usePolling } from '../../../hooks/usePolling';
import { errorMessage, isDraftLeague, isMlbScheduleLeague, leagueTeamIdentity, managerLabel } from '../leagueUi';
import { Heading } from '../../shared/Heading';
import { InlineError } from '../../shared/InlineError';
import { EmptyState } from '../../shared/EmptyState';
import { buttonClass } from '../../shared/buttonStyles';
import { CAPS_LABEL_CLASS } from '../../shared/fieldStyles';
import { LeagueRules } from '../LeagueRules';
import { LeagueTeamLink, ViewTeamButton } from '../LeagueTeamLink';
import { currentRound, postseasonProgress, type RoundProgress } from '../../team_builder/sim/postseasonProgress';
import { PostseasonRounds } from './PostseasonRounds';
import { SeasonConfigForm } from './SeasonConfigForm';

const PRIMARY_SM = buttonClass('primary', 'sm');
const SECONDARY_SM = buttonClass('secondary', 'sm');

const RUNNING_POLL_MS = 1500;
const IDLE_POLL_MS = 15000;

const SIM_BUTTONS: Record<'regular' | 'postseason', { target: SimTarget; label: string }[]> = {
    regular: [
        { target: 'day', label: 'Sim day' },
        { target: 'week', label: 'Sim week' },
        { target: 'month', label: 'Sim month' },
        { target: 'regular_end', label: 'To end of season' },
        { target: 'postseason_end', label: 'To a champion' },
    ],
    postseason: [
        { target: 'day', label: 'Sim day' },
        { target: 'round', label: 'Finish round' },
        { target: 'postseason_end', label: 'To a champion' },
    ],
};

/** The sim buttons for where the season is, naming the postseason round they'd play. */
function simButtons(status: 'regular' | 'postseason', round: RoundProgress | null) {
    if (status === 'regular' || !round) return SIM_BUTTONS[status];
    return SIM_BUTTONS.postseason
        // Finishing the World Series is getting to a champion
        .filter(({ target }) => target !== 'postseason_end' || round.round !== 'WS')
        .map(button => (button.target === 'round' ? { ...button, label: `${round.gamesPlayed > 0 ? 'Finish' : 'Sim'} ${round.label}` } : button));
}

type Props = {
    league: League;
    seasonNumber: number;
    token: string;
    /** The teams I manage. Empty when looking in on a public league. */
    mySlotIds: string[];
    isCommissioner: boolean;
    /** True for a past season opened from History - no setup or sim controls. */
    readOnly?: boolean;
    /** Results past this day wait for their replay (`useLeagueRecaps`). No limit when left out. */
    revealedDay?: number;
    /** The season moved on (started, new season created) - the league page refetches. */
    onLeagueChange: () => void;
    /** Back to History, on a season opened from there. Shares the top row with the champion or sim controls. */
    onBack?: () => void;
};

/** One season: setup before it starts, then sim controls over the standard season result view. */
export function LeagueSeasonTab({ league, seasonNumber, token, mySlotIds, isCommissioner, readOnly = false, revealedDay = Infinity, onLeagueChange, onBack }: Props) {
    const navigate = useNavigate();
    const [busy, setBusy] = useState<string | null>(null);
    const [actionError, setActionError] = useState<string | null>(null);
    const [isRunning, setIsRunning] = useState(false);

    const { data, setData, error, refresh } = usePolling<SeasonPayload>(
        () => fetchSeason(token, league.league_id, seasonNumber),
        readOnly ? null : isRunning ? RUNNING_POLL_MS : IDLE_POLL_MS,
        [league.league_id, seasonNumber],
    );
    const season = data?.season ?? null;
    const teams = data?.teams ?? [];
    const running = season?.job_status === 'running';
    if (running !== isRunning) setIsRunning(running);
    // Until the replay's been watched, the results stay as they were, or as a placeholder on a fresh page
    const hidesResults = !!season && season.last_day > revealedDay;
    const lastRevealed = useRef<SeasonPayload['season'] | null>(null);
    if (season && !hidesResults) lastRevealed.current = season;
    const shown = hidesResults ? lastRevealed.current : season;
    const [focusAbbr, setFocusAbbr] = useState<string | undefined>();

    // A chunk just finished: the league page's status/tabs may need to catch up (e.g. complete)
    const wasRunning = useRef(false);
    useEffect(() => {
        if (wasRunning.current && !running) onLeagueChange();
        wasRunning.current = running;
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [running]);

    // This can hear of new games before the league page does, which is what fetches their replay
    useEffect(() => {
        if (hidesResults) onLeagueChange();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [hidesResults, season?.last_day]);

    // From what's revealed, so the round doesn't give away a replay still to play
    const rounds = useMemo(() => (shown?.status === 'postseason' ? postseasonProgress(shown.summary) : []), [shown]);
    const round = rounds.find(({ status }) => status === 'current') ?? null;

    const isMine = (team: LeagueTeam) => mySlotIds.includes(team.slot_id);
    const myTeams = teams.filter(isMine);
    const canManage = isCommissioner && !readOnly;
    const isDraft = isDraftLeague(league.settings);

    const inProgressLabel = useMemo(() => {
        if (!shown || shown.status === 'complete') return undefined;
        if (shown.status === 'postseason') {
            const round = currentRound(shown.summary);
            return round ? `${round.label} ${round.gamesPlayed > 0 ? 'in progress' : 'up next'}` : 'Postseason in progress';
        }
        const records = Object.values(shown.summary?.standings.divisions ?? {}).flat();
        const played = Math.max(0, ...records.map(r => r.wins + r.losses));
        return `Regular season · ${played} of ${shown.config.games_per_team ?? '?'} games`;
    }, [shown]);

    async function act(key: string, action: () => Promise<void>) {
        setBusy(key);
        setActionError(null);
        try {
            await action();
        } catch (err) {
            setActionError(errorMessage(err));
        } finally {
            setBusy(null);
        }
    }

    const sim = (target: SimTarget) => act(`sim-${target}`, async () => {
        setData(await simSeason(token, league.league_id, seasonNumber, target));
        setIsRunning(true);
    });

    const backButton = onBack && <BackButton onBack={onBack} label="History" className="shrink-0 border border-(--divider) px-3! py-1.5!" />;

    if (!season) {
        return (
            <div className="flex flex-col gap-5">
                <div className="flex items-center gap-3">
                    {backButton}
                    {error ? <InlineError size="md">{error}</InlineError> : <div aria-hidden className="h-20 flex-1 sm:max-w-[26rem] rounded-card bg-(--background-tertiary) animate-pulse" />}
                </div>
                {!error && <ResultsSkeleton />}
            </div>
        );
    }

    const champion = season.champion_team_id ? teams.find(t => t.team_id === season.champion_team_id) : null;
    const shownChampion = !hidesResults && season.status === 'complete' ? champion : null;
    const showNextSeason = !hidesResults && season.status === 'complete' && !readOnly && (canManage || (!isDraft && mySlotIds.length > 0));
    const mvp = season.awards?.mvp?.[0]?.player.name;

    return (
        <div className="flex flex-col gap-5">
            {/* TOP ROW: BACK, CHAMPION AND CONTROLS SIDE BY SIDE, WRAPPING WHEN NARROW */}
            <div className="flex flex-wrap items-center gap-x-5 gap-y-3 empty:hidden">
                {/* CHAMPION */}
                {(backButton || shownChampion) && (
                    <div className={`flex items-stretch gap-3 min-w-0 ${shownChampion ? 'w-full' : ''} ${showNextSeason ? 'lg:w-auto lg:flex-1' : ''}`}>
                        {backButton}
                        {shownChampion && (
                            <div className={`flex-1 flex items-center gap-4 min-w-0 rounded-card border border-(--gold)/40 bg-(--gold)/10 pl-4 pr-6 py-3 ${showNextSeason ? '' : 'sm:max-w-[26rem]'}`}>
                                <FaTrophy className="text-[28px] text-(--gold) shrink-0" />
                                <div className="flex-1 flex flex-col gap-1 min-w-0">
                                    <div className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>Season {season.season_number} champion</div>
                                    <div className="flex items-center gap-2 min-w-0">
                                        <TeamChip team={leagueTeamIdentity(shownChampion)} />
                                        <Heading level="section" as="div" fit>{shownChampion.name}</Heading>
                                    </div>
                                    <div className="text-[11px] text-(--text-secondary)">{managerLabel(shownChampion)}{mvp ? ` · MVP ${mvp}` : ''}</div>
                                </div>
                            </div>
                        )}
                    </div>
                )}

                {/* NEXT SEASON */}
                {showNextSeason && (
                    <section className="flex-1 basis-80 min-w-0 flex flex-col gap-1.5 lg:flex-none lg:items-end lg:text-right">
                        <div className="flex flex-wrap items-center gap-2 lg:justify-end">
                            <Heading level="panel" as="h2" className="mr-1">Next season</Heading>
                            {canManage && <button type="button" onClick={() => act('again', async () => { await runItBack(token, league.league_id); onLeagueChange(); })} disabled={busy !== null} className={PRIMARY_SM}>
                                {busy === 'again' ? <FaSpinner className="animate-spin" /> : <FaArrowRotateRight />}
                                Run it back
                            </button>}
                            {!isDraft && (
                                <button type="button" onClick={() => navigate(`/leagues/${league.league_id}/members`)} className={canManage ? SECONDARY_SM : PRIMARY_SM}>
                                    <FaUsers /> {canManage ? 'Bring new teams' : 'Pick your next team'}
                                </button>
                            )}
                            {isDraft && <button type="button" onClick={() => act('redraft', async () => { await startDraft(token, league.league_id, seasonNumber + 1); onLeagueChange(); })} disabled={busy !== null} className={SECONDARY_SM}>
                                {busy === 'redraft' ? <FaSpinner className="animate-spin" /> : <FaShuffle />}
                                Redraft
                            </button>}
                        </div>
                        <span className="max-w-sm text-[11px] text-(--text-tertiary)">
                            {isDraft ? "Run it back keeps every team's roster and this season's rules. Redraft starts a new draft from empty teams, by the league's current rules."
                                : canManage ? "Run it back keeps every team's roster and this season's rules. Or have everyone enter a team in Members, then start the season there."
                                : 'Have a team ready in case the commissioner starts the next season with new ones.'}
                        </span>
                    </section>
                )}

                {/* SIM CONTROLS */}
                {(season.status === 'regular' || season.status === 'postseason') && !readOnly && (
                    <section className="flex-1 basis-80 min-w-0 flex flex-col gap-3">
                        <PostseasonRounds rounds={rounds} />
                        <div className="flex flex-wrap gap-2 empty:hidden">
                            {canManage && simButtons(season.status, round).map(({ target, label }, i) => (
                                <button key={target} type="button" onClick={() => sim(target)} disabled={running || busy !== null} className={i === 0 ? PRIMARY_SM : SECONDARY_SM}>
                                    {busy === `sim-${target}` ? <FaSpinner className="animate-spin" /> : <FaForward className="text-[10px]" />}
                                    {label}
                                </button>
                            ))}
                            {!running && myTeams.map(team => (
                                <button key={team.team_id} type="button" onClick={() => navigate(`/teams/${team.team_id}`)} className={SECONDARY_SM}>
                                    <FaPenToSquare /> {myTeams.length > 1 ? `Edit ${team.name}` : 'Edit my lineup'}
                                </button>
                            ))}
                        </div>
                        {running && (
                            <div className="flex flex-col gap-1">
                                <div className="h-2 rounded-plate bg-(--background-tertiary) overflow-hidden">
                                    <div
                                        className="h-full bg-(--showdown-blue-fill) transition-[width] duration-500"
                                        style={{ width: `${season.job_total ? Math.min(100, (season.job_progress / season.job_total) * 100) : 5}%` }}
                                    />
                                </div>
                                <span className="text-[11px] text-(--text-tertiary)">{round ? `Simulating from the ${round.label}…` : 'Simulating games…'}</span>
                            </div>
                        )}
                        {season.job_status === 'failed' && season.job_error && <InlineError size="md">{season.job_error}</InlineError>}
                        {!canManage && !running && <p className="text-[11px] text-(--text-tertiary)">The commissioner sims the games.{myTeams.length > 0 && ' You can change your lineup between sims.'}</p>}
                    </section>
                )}
            </div>

            {/* BEFORE THE SEASON: SETTINGS, LINEUPS, START */}
            {(season.status === 'drafting' || season.status === 'setup') && (
                <>
                    {season.status === 'drafting' && (
                        <p className="text-[13px] text-(--text-secondary)">The season can start once the draft is done. The commissioner can set the schedule now.</p>
                    )}
                    {isMlbScheduleLeague(league.settings) ? (
                        <section className="flex flex-col gap-1">
                            <Heading level="panel" as="h2">Schedule & postseason</Heading>
                            <p className="text-[13px] text-(--text-secondary)">
                                Each team plays its club's {league.settings.schedule_year} schedule. In each league the three division winners and
                                three wild cards make the postseason, and the top two seeds skip the first round.
                            </p>
                        </section>
                    ) : <SeasonConfigForm
                        token={token}
                        leagueId={league.league_id}
                        seasonNumber={seasonNumber}
                        initial={season.config}
                        teamCount={teams.length}
                        hasDivisions={(league.settings.divisions?.length ?? 0) > 0}
                        canEdit={canManage}
                        onSaved={refresh}
                    />}
                    {season.status === 'setup' && (
                        <section className="flex flex-col gap-2">
                            <div className="flex flex-wrap items-center justify-between gap-x-5 gap-y-3">
                                <div className="flex flex-col gap-1 min-w-0">
                                    <Heading level="panel" as="h2">Teams</Heading>
                                    {myTeams.length > 0 && (
                                        <p className="text-[12px] text-(--text-secondary)">
                                            Set your lineup, rotation and team name before the season starts. Your abbreviation is locked once it does.
                                        </p>
                                    )}
                                </div>
                                {canManage && (
                                    <div className="flex flex-col items-start gap-1 sm:items-end">
                                        <button type="button" onClick={() => act('start', async () => { await startSeason(token, league.league_id, seasonNumber); await refresh(); onLeagueChange(); })} disabled={busy !== null} className={buttonClass('feature', 'md')}>
                                            {busy === 'start' ? <FaSpinner className="animate-spin" /> : <FaPlay className="text-[12px]" />}
                                            Start season
                                        </button>
                                        <span className="text-[11px] text-(--text-tertiary)">Writes the schedule. Settings above lock once the season starts.</span>
                                    </div>
                                )}
                            </div>
                            {actionError && <InlineError size="md">{actionError}</InlineError>}
                            <div className="flex flex-col rounded-card border border-(--divider) divide-y divide-(--divider) overflow-hidden">
                                {teams.map(team => (
                                    <div key={team.team_id} className="flex items-center gap-3 px-3 py-2 bg-(--background-secondary)">
                                        <LeagueTeamLink leagueId={league.league_id} team={team} />
                                        <div className="flex-1 min-w-0">
                                            <div className="text-[13px] font-bold text-(--text-primary) truncate">{team.name}</div>
                                            <div className="text-[11px] text-(--text-tertiary)">{managerLabel(team)}</div>
                                        </div>
                                        <ViewTeamButton leagueId={league.league_id} team={team} />
                                        {isMine(team) && (
                                            <button type="button" onClick={() => navigate(`/teams/${team.team_id}`)} className={SECONDARY_SM}>
                                                <FaPenToSquare /> Edit lineup
                                            </button>
                                        )}
                                    </div>
                                ))}
                            </div>
                        </section>
                    )}
                </>
            )}

            {/* In setup it's beside the start button, above the teams */}
            {actionError && season.status !== 'setup' && <InlineError size="md">{actionError}</InlineError>}

            {/* RESULTS SO FAR */}
            {shown?.summary ? (
                <div className="-mx-4 md:-mx-8">
                    <SimResult
                        summary={shown.summary}
                        fullWidth
                        focusAbbr={focusAbbr ?? myTeams[0]?.abbreviation}
                        onFocusChange={setFocusAbbr}
                        inProgressLabel={inProgressLabel}
                    />
                </div>
            ) : hidesResults ? <ResultsSkeleton /> : (season.status === 'regular' && (
                <EmptyState size="inline">No games played yet.</EmptyState>
            ))}

            {/* THE LEAGUE'S OWN MAY HAVE CHANGED SINCE */}
            {readOnly && (
                <section className="flex flex-col gap-2">
                    <Heading level="panel" as="h2">Rules this season</Heading>
                    <LeagueRules rules={season.rules} className="grid-cols-2 sm:grid-cols-4 lg:grid-cols-5" />
                </section>
            )}
        </div>
    );
}

/** Stands in for the results while they load, or while their replay plays over a page just opened. */
function ResultsSkeleton() {
    return (
        <div aria-hidden className="flex flex-col gap-3 animate-pulse">
            <div className="h-10 rounded-plate bg-(--background-tertiary)" />
            <div className="h-96 rounded-card bg-(--background-tertiary)" />
        </div>
    );
}
