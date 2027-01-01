import { useMemo } from 'react';
import { FaBaseball, FaBaseballBatBall } from 'react-icons/fa6';
import type { SeasonSimSummary } from '../../../api/sim';
import { ordinal } from '../../../functions/formatters';
import CustomSelect from '../../shared/CustomSelect';
import { ManagerName } from '../../shared/ManagerName';
import { KpiTile } from './KpiTile';
import { SimClubRosterView } from './SimClubRosterView';
import { SimStatsTable } from './SimStatsTable';
import { useClubSeason } from './simClubSeason';
import { HITTER_COLUMNS, PITCHER_COLUMNS, buildHitterTeamKpis, buildPitcherTeamKpis } from './simStatColumns';
import type { SimManagers } from './simStandings';

type Props = {
    summary: SeasonSimSummary;
    /** Schedule key of the team being looked at. */
    teamKey: string;
    onSelectTeam: (teamKey: string) => void;
    /** Schedule keys of the viewer's own teams, listed first. */
    ownTeamKeys?: string[];
    managers?: SimManagers;
};

/** One team's season: its roster on the field, then its batting and pitching. Any team can be picked when the
 *  summary covers them all (a league or an open sim). A takeover or challenge run only keeps its own. */
export function SimTeamPerformanceTab({ summary, teamKey, onSelectTeam, ownTeamKeys = [], managers }: Props) {
    const { team, players } = useClubSeason(summary, teamKey);
    // ABSENT FOR AN OPEN SIM'S REAL CLUBS AND ON SUMMARIES SAVED BEFORE ROSTER SNAPSHOTS EXISTED
    const rosterSnapshot = summary.club_rosters?.[teamKey];

    const hitters = useMemo(() => players.filter(p => p.player_type === 'Hitter'), [players]);
    const pitchers = useMemo(() => players.filter(p => p.player_type === 'Pitcher'), [players]);
    const teamCount = Object.keys(summary.identities).length;
    const hitterKpis = useMemo(() => buildHitterTeamKpis(hitters, summary.league_totals['Hitter'], teamCount), [hitters, summary.league_totals, teamCount]);
    const pitcherKpis = useMemo(() => buildPitcherTeamKpis(pitchers, summary.league_totals['Pitcher'], teamCount), [pitchers, summary.league_totals, teamCount]);

    const teamOptions = useMemo(() => {
        // ONLY A SUMMARY WITH EVERY CLUB'S GAMES HAS EVERY CLUB'S PLAYERS (SEE `useClubSeason`)
        if ((summary.season_games?.length ?? 0) === 0) return [];
        const options = Object.values(summary.standings.divisions).flat().map(({ name: key, identity }) => {
            const isOwn = ownTeamKeys.includes(key);
            return {
                value: key,
                label: `${identity?.name || identity?.abbreviation || key}${summary.takeover_abbrs?.includes(key) ? ' ★' : ''}`,
                group: ownTeamKeys.length === 0 ? undefined : isOwn ? (ownTeamKeys.length > 1 ? 'Your teams' : 'Your team') : 'Around the league',
                trailing: !isOwn && <ManagerName manager={managers?.[key]} />,
                isOwn,
            };
        });
        return options.sort((a, b) => Number(b.isOwn) - Number(a.isOwn) || a.label.localeCompare(b.label));
    }, [summary.season_games, summary.standings, summary.takeover_abbrs, ownTeamKeys, managers]);

    if (!team) return null;

    return (
        <div className="flex flex-col gap-4">
            {teamOptions.length > 1 && (
                <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                    <CustomSelect size="md" className="w-80 max-w-full" value={teamKey} onChange={onSelectTeam} options={teamOptions} />
                    <p className="text-[12px] text-(--text-secondary) tabular-nums">
                        <span className="font-bold text-(--text-primary)">{team.wins}-{team.losses}</span>
                        {team.division && team.division_rank ? ` · ${ordinal(team.division_rank)} in the ${team.division}` : ''}
                        {` · ${team.points} PTS`}
                    </p>
                </div>
            )}
            <div className={rosterSnapshot ? 'grid gap-4 lg:grid-cols-[minmax(0,460px)_minmax(0,1fr)] items-start' : ''}>
                {rosterSnapshot && (
                    <div className="rounded-card border border-(--divider) bg-(--background-secondary) overflow-hidden">
                        <SimClubRosterView snapshot={rosterSnapshot} players={players} identity={team.identity} />
                    </div>
                )}
                <div className="flex flex-col gap-4 min-w-0">
                    <div className="flex flex-col gap-2">
                        <p className="flex items-center gap-1.5 text-[12px] font-bold text-(--text-primary)"><FaBaseballBatBall className="text-[12px]" />Batting</p>
                        {hitterKpis.length > 0 && (
                            <div className="grid grid-cols-3 sm:grid-cols-6 gap-2 mb-3">
                                {hitterKpis.map(kpi => <KpiTile key={kpi.label} label={kpi.label} value={kpi.value} comparison={kpi.comparison} />)}
                            </div>
                        )}
                        <SimStatsTable rows={hitters} columns={HITTER_COLUMNS} emptyLabel="No hitters on this roster." cardsEnabled identities={summary.identities} showRealTrend />
                    </div>

                    <div className="flex flex-col gap-2">
                        <p className="flex items-center gap-1.5 text-[12px] font-bold text-(--text-primary)"><FaBaseball className="text-[12px]" />Pitching</p>
                        {pitcherKpis.length > 0 && (
                            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 mb-3">
                                {pitcherKpis.map(kpi => <KpiTile key={kpi.label} label={kpi.label} value={kpi.value} comparison={kpi.comparison} />)}
                            </div>
                        )}
                        <SimStatsTable rows={pitchers} columns={PITCHER_COLUMNS} emptyLabel="No pitchers on this roster." cardsEnabled identities={summary.identities} showRealTrend />
                    </div>
                </div>
            </div>
        </div>
    );
}
