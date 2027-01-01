import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { FaPenToSquare } from 'react-icons/fa6';
import { SimResult } from '../../team_builder/sim/SimResult';
import BackButton from '../../shared/BackButton';
import type { League, LeagueSeason, LeagueTeam } from '../../../api/leagues';
import { CHAMPION_PANEL_CLASS, isMlbScheduleLeague, leagueTeamPath, managersByTeam } from '../leagueUi';
import { Heading } from '../../shared/Heading';
import { ManagerName } from '../../shared/ManagerName';
import { Plate } from '../../shared/Plate';
import { EmptyState } from '../../shared/EmptyState';
import { buttonClass } from '../../shared/buttonStyles';
import { LeagueRules } from '../LeagueRules';
import { LeagueTeamLink, ViewTeamButton } from '../LeagueTeamLink';
import { currentRound } from '../../team_builder/sim/postseasonProgress';
import { LeagueSummary } from './LeagueSummary';
import { SeasonChampion } from './SeasonChampion';
import { SeasonConfigForm } from './SeasonConfigForm';
import { SeasonResultsSkeleton } from './SeasonResultsSkeleton';
import { gamesPlayed } from './seasonProgress';

type Props = {
    league: League;
    season: LeagueSeason;
    teams: LeagueTeam[];
    /** The season as far as it can be shown without spoiling a replay (`useRevealedSeason`), and whether that's
     *  holding anything back. */
    shown: LeagueSeason | null;
    hidesResults: boolean;
    token: string;
    /** The teams I manage, the one I'm looking at first. Empty when looking in on a public league. */
    mySlotIds: string[];
    /** The commissioner, in the current season. */
    canManage: boolean;
    /** True for a past season opened from History. */
    isPast?: boolean;
    onChange?: () => void;
    /** Back to History, on a season opened from there. */
    onBack?: () => void;
};

/** One season: its schedule and teams before it starts, then the standard season result view. Starting and simming it
 *  are in the league's header (`LeagueActions`). */
export function LeagueSeasonTab({ league, season, teams, shown, hidesResults, token, mySlotIds, canManage, isPast = false, onChange = () => {}, onBack }: Props) {
    const navigate = useNavigate();
    // Results open on my team. Without one in this season, on whichever team gets picked.
    const [visitorFocus, setVisitorFocus] = useState<string>();
    const myAbbr = teams.find(team => team.slot_id === mySlotIds[0])?.abbreviation;
    const ownTeamKeys = useMemo(() => teams.filter(team => mySlotIds.includes(team.slot_id)).map(team => team.abbreviation), [teams, mySlotIds]);
    const isMine = (team: LeagueTeam) => mySlotIds.includes(team.slot_id);
    const champion = isPast ? teams.find(team => team.team_id === season.champion_team_id) : undefined;

    const managers = useMemo(() => managersByTeam(teams), [teams]);

    const inProgressLabel = useMemo(() => {
        if (!shown || shown.status === 'complete') return undefined;
        if (shown.status === 'postseason') {
            const round = currentRound(shown.summary);
            return round ? `${round.label} ${round.gamesPlayed > 0 ? 'in progress' : 'up next'}` : 'Postseason in progress';
        }
        return `Regular season · ${gamesPlayed(shown.summary)} of ${shown.config.games_per_team ?? '?'} games`;
    }, [shown]);

    return (
        <div className="flex flex-col gap-5">
            {(onBack || champion) && (
                <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
                    {onBack && <BackButton onBack={onBack} label="History" className="shrink-0 border border-(--divider) px-3! py-1.5!" />}
                    {/* The latest season's champion is in the league's header */}
                    {champion && <div className={`flex-1 min-w-0 sm:max-w-104 px-4 py-3 ${CHAMPION_PANEL_CLASS}`}><SeasonChampion season={season} champion={champion} /></div>}
                </div>
            )}

            {/* BEFORE THE SEASON: SETTINGS AND LINEUPS */}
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
                        seasonNumber={season.season_number}
                        initial={season.config}
                        teamCount={teams.length}
                        hasDivisions={(league.settings.divisions?.length ?? 0) > 0}
                        canEdit={canManage}
                        onSaved={onChange}
                    />}
                    {season.status === 'setup' && (
                        <section className="flex flex-col gap-2">
                            <div className="flex flex-col gap-1">
                                <Heading level="panel" as="h2">Teams</Heading>
                                {mySlotIds.length > 0 && (
                                    <p className="text-[12px] text-(--text-secondary)">
                                        Set your lineup, rotation and team name before the season starts. Your abbreviation is locked once it does.
                                    </p>
                                )}
                            </div>
                            <div className="flex flex-col rounded-card border border-(--divider) divide-y divide-(--divider) overflow-hidden">
                                {teams.map(team => (
                                    <div key={team.team_id} className="flex items-center gap-3 px-3 py-2 bg-(--background-secondary)">
                                        <LeagueTeamLink leagueId={league.league_id} team={team} />
                                        <div className="flex-1 min-w-0">
                                            <div className="text-[13px] font-bold text-(--text-primary) truncate">{team.name}</div>
                                            <div className="flex"><ManagerName manager={team.manager} /></div>
                                        </div>
                                        {team.is_ready ? <Plate variant="success" size="sm">Ready</Plate> : <Plate variant="outline" size="sm">Not ready</Plate>}
                                        {isMine(team) ? (
                                            <button type="button" onClick={() => navigate(leagueTeamPath(league.league_id, team.team_id))} className={buttonClass('secondary', 'sm')}>
                                                <FaPenToSquare /> Edit lineup
                                            </button>
                                        ) : <ViewTeamButton leagueId={league.league_id} team={team} />}
                                    </div>
                                ))}
                            </div>
                        </section>
                    )}
                </>
            )}

            {/* RESULTS SO FAR */}
            {shown?.summary ? (
                <div className="-mx-4 md:-mx-8">
                    <SimResult
                        summary={shown.summary}
                        // The league's own header is about my team in the latest season
                        header={!myAbbr ? 'tabs' : isPast ? 'slim' : 'none'}
                        renderSummary={context => (
                            <LeagueSummary
                                {...context}
                                hasTeam={!!myAbbr}
                                managers={managers}
                                status={shown.status}
                                playoffTeams={shown.config.postseason?.teams ?? 0}
                                isByLeague={isMlbScheduleLeague(league.settings)}
                            />
                        )}
                        fullWidth
                        focusAbbr={myAbbr ?? visitorFocus}
                        onFocusChange={myAbbr ? undefined : setVisitorFocus}
                        ownTeamKeys={ownTeamKeys}
                        inProgressLabel={inProgressLabel}
                        managers={managers}
                    />
                </div>
            ) : hidesResults ? <SeasonResultsSkeleton /> : (season.status === 'regular' && (
                <EmptyState size="inline">No games played yet.</EmptyState>
            ))}

            {/* THE LEAGUE'S OWN MAY HAVE CHANGED SINCE */}
            {isPast && (
                <section className="flex flex-col gap-2">
                    <Heading level="panel" as="h2">Rules this season</Heading>
                    <LeagueRules rules={season.rules} className="grid-cols-2 sm:grid-cols-4 lg:grid-cols-5" />
                </section>
            )}
        </div>
    );
}
