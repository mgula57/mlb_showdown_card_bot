import { useMemo } from 'react';
import { FaTrophy } from 'react-icons/fa6';
import type { AwardWinner, SeasonSimSummary } from '../../../api/sim';
import Standings from '../../seasons/Standings';
import { TeamChip } from '../../shared/TeamChip';
import { ManagerName } from '../../shared/ManagerName';
import { fromSimTeamIdentity, fallbackIdentity } from '../../../domain/adapters/fromSim';
import { useStandingsEntries, useIdentity, hashId, computePtsEfficiency, type SimManagers } from './simStandings';
import { useClubSeason } from './simClubSeason';
import { SectionCard } from './SectionCard';
import { SimWinPctChart } from './SimWinPctChart';
import { SimStatsTable } from './SimStatsTable';
import { HITTER_COLUMNS, PITCHER_COLUMNS } from './simStatColumns';
import { KpiTile } from './KpiTile';
import { roundLabel } from './roundLabel';

const TOP_PERFORMERS_COUNT = 5;

const AWARD_LABELS: Record<AwardWinner['category'], string> = {
    MVP: 'MVP',
    CY_YOUNG: 'Cy Young',
    ROY: 'Rookie of the Year',
    SILVER_SLUGGER: 'Silver Slugger',
};

type Props = {
    summary: SeasonSimSummary;
    /** Schedule key the takeover team runs under (the club it replaced). */
    teamKey: string;
    managers?: SimManagers;
};

export function SimSummaryTab({ summary, teamKey, managers }: Props) {
    const { team, games, players } = useClubSeason(summary, teamKey);
    const identityFor = useIdentity(summary);
    const standingsEntries = useStandingsEntries(summary, managers);

    const divisionEntries = useMemo(
        () => standingsEntries.filter(([, groups]) => groups[0]?.division?.name === team?.division),
        [standingsEntries, team],
    );

    const playoffCutlinePct = useMemo(() => {
        const playoffTeams = Object.values(summary.standings.divisions)
            .flat()
            .filter(record => record.playoff_seeding != null);
        return playoffTeams.length > 0 ? Math.min(...playoffTeams.map(record => record.win_pct)) : null;
    }, [summary.standings]);

    const mySeries = useMemo(
        () => summary.postseason.filter(s => s.home_team === teamKey || s.away_team === teamKey),
        [summary.postseason, teamKey],
    );

    const myPlayerIds = useMemo(() => new Set(players.map(p => p.id)), [players]);
    const myAwards = useMemo(() => {
        const awards = summary.awards;
        if (!awards) return [];
        return [...awards.mvp, ...awards.cy_young, ...awards.rookie_of_year, ...awards.silver_sluggers]
            .filter(a => myPlayerIds.has(a.player.id));
    }, [summary.awards, myPlayerIds]);

    const topHitters = useMemo(
        () => players.filter(p => p.player_type === 'Hitter').slice(0, TOP_PERFORMERS_COUNT),
        [players],
    );
    const topPitchers = useMemo(
        () => players.filter(p => p.player_type === 'Pitcher').slice(0, TOP_PERFORMERS_COUNT),
        [players],
    );

    const ptsEfficiency = useMemo(() => computePtsEfficiency(summary, team), [summary, team]);

    // A rest-of-season projection's streaks only ever see the simulated games, not the real
    // season leading up to the resume date - so the label needs to say so, or a "best win streak"
    // of 3 reads as the whole season's high point rather than just what's been simulated.
    const isResumed = Object.keys(summary.seeded_records ?? {}).length > 0;
    const streakSuffix = isResumed ? ' (since resume)' : '';

    // This club's real record as of the resume date, for `SimWinPctChart` to plot as a distinct
    // landmark ahead of the simulated games - `undefined` (not resumed, or this club wasn't a
    // real one that season) is fine, the chart treats a missing seed the same as 0-0.
    const seedRecord = useMemo(() => {
        const seeded = summary.seeded_records?.[teamKey];
        return seeded ? { wins: seeded[0], losses: seeded[1] } : null;
    }, [summary.seeded_records, teamKey]);

    const kpis = useMemo(() => [
        { label: 'Win %', value: (team?.win_pct ?? 0).toFixed(3).replace(/^0\./, '.') },
        {
            label: 'PTS+',
            value: ptsEfficiency != null ? String(ptsEfficiency) : '—',
            info: 'Wins per roster point, indexed to the league average that season (100 = average, like OPS+/wRC+). Higher means the points were spent more wisely.',
        },
        { label: `Best W Streak${streakSuffix}`, value: String(team?.longest_win_streak ?? 0) },
        { label: `Worst L Streak${streakSuffix}`, value: String(team?.longest_losing_streak ?? 0) },
    ], [team, ptsEfficiency, streakSuffix]);

    if (!team) return null;

    return (
        <div className="flex flex-col gap-4">
            <SectionCard title="Season KPIs">
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                    {kpis.map(kpi => <KpiTile key={kpi.label} label={kpi.label} value={kpi.value} info={kpi.info} />)}
                </div>
            </SectionCard>

            <div className="grid gap-4 md:grid-cols-2">
                <SectionCard title={team.division ? `${team.division} Standings` : 'Standings'}>
                    {divisionEntries.length > 0 ? (
                        <Standings standingsEntries={divisionEntries} selectedTeamId={teamKey ? hashId(teamKey) : null} />
                    ) : (
                        <p className="text-[13px] text-(--text-tertiary) py-2">No division data available.</p>
                    )}
                </SectionCard>

                <SectionCard title={`Win % Over Time · ${team.wins}–${team.losses}`}>
                    <SimWinPctChart
                        games={games} playoffCutlinePct={playoffCutlinePct} seedRecord={seedRecord}
                        noRegularSeasonGames={summary.schedule_length === 0}
                    />
                </SectionCard>
            </div>

            <SectionCard title="Postseason">
                {mySeries.length > 0 ? (
                    <div className="flex flex-col gap-1.5">
                        {mySeries.map((series, i) => {
                            const opponentKey = series.home_team === teamKey ? series.away_team : series.home_team;
                            const opponentIdentity = identityFor(opponentKey);
                            const myWins = series.home_team === teamKey ? series.home_team_wins : series.away_team_wins;
                            const oppWins = series.home_team === teamKey ? series.away_team_wins : series.home_team_wins;
                            const won = series.winner === teamKey;
                            return (
                                <div key={i} className="flex items-center gap-2 text-[12px] rounded-card bg-(--background-secondary) px-3 py-2">
                                    <span className="text-(--text-tertiary) w-20 shrink-0 font-semibold">{roundLabel(series.round, series.league)}</span>
                                    <span className={`font-bold ${won ? 'text-(--showdown-blue)' : 'text-(--text-tertiary)'}`}>{won ? 'W' : 'L'}</span>
                                    <span className="text-(--text-primary)">{myWins}–{oppWins} vs</span>
                                    <TeamChip team={opponentIdentity ? fromSimTeamIdentity(opponentIdentity) : fallbackIdentity(opponentKey)} size="sm" />
                                    <ManagerName manager={managers?.[opponentKey]} />
                                </div>
                            );
                        })}
                    </div>
                ) : (
                    <p className="text-[13px] text-(--text-tertiary) py-2">Didn't make the postseason.</p>
                )}
            </SectionCard>

            {/* A league season has none until it's over, or ever if it doesn't give them out */}
            {summary.awards && (
                <SectionCard title="Awards">
                    {myAwards.length > 0 ? (
                        <div className="flex flex-col gap-1.5">
                            {myAwards.map((award, i) => (
                                <div key={i} className="flex items-center gap-2 text-[12px] rounded-card bg-(--background-secondary) px-3 py-2">
                                    <FaTrophy className="text-(--secondary) shrink-0" />
                                    <span className="font-bold text-(--text-primary)">{award.player.name}</span>
                                    <span className="text-(--text-tertiary)">
                                        won {award.league} {AWARD_LABELS[award.category]}{award.position ? ` (${award.position})` : ''} · {award.value_label}
                                    </span>
                                </div>
                            ))}
                        </div>
                    ) : (
                        <p className="text-[13px] text-(--text-tertiary) py-2">No awards won.</p>
                    )}
                </SectionCard>
            )}

            <SectionCard title="Top Performers">
                <div className="flex flex-col gap-3">
                    <SimStatsTable rows={topHitters} columns={HITTER_COLUMNS} emptyLabel="No hitters on this roster." cardsEnabled identities={summary.identities} />
                    <SimStatsTable rows={topPitchers} columns={PITCHER_COLUMNS} emptyLabel="No pitchers on this roster." cardsEnabled identities={summary.identities} />
                </div>
            </SectionCard>
        </div>
    );
}
