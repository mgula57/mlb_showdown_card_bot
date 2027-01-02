import type { SeasonSimSummary, SimStatLine } from '../../../api/sim';
import { ordinal } from '../../../functions/formatters';
import { SectionCard, type SectionAction } from '../../team_builder/sim/SectionCard';
import { formatStat, sumStat, weightedAvgStat } from '../../team_builder/sim/simStatColumns';
import { FactList, type Fact } from '../../team_builder/sim/summary/FactList';
import { allRecords } from '../../team_builder/sim/simStandings';

type TeamTotals = { hitters: SimStatLine[]; starters: SimStatLine[]; bullpen: SimStatLine[]; scored: number; allowed: number; games: number };

type RankedStat = {
    label: string;
    /** Undefined for a team with nothing to measure, which isn't ranked. */
    value: (team: TeamTotals) => number | undefined;
    format: (value: number) => string;
    isLowBest?: boolean;
};

const perGame = (value: number) => value.toFixed(1);
const rate = (rows: SimStatLine[], key: string, weightKey: string) => (sumStat(rows, weightKey) > 0 ? weightedAvgStat(rows, key, weightKey) : undefined);

const GROUPS: { label: string; stats: RankedStat[] }[] = [
    {
        label: 'Hitting',
        stats: [
            { label: 'Runs a game', value: team => (team.games > 0 ? team.scored / team.games : undefined), format: perGame },
            { label: 'OPS', value: team => rate(team.hitters, 'ops', 'pa'), format: value => formatStat('ops', value) },
            { label: 'On-base %', value: team => rate(team.hitters, 'obp', 'pa'), format: value => formatStat('obp', value) },
            { label: 'Slugging', value: team => rate(team.hitters, 'slg', 'pa'), format: value => formatStat('slg', value) },
            { label: 'Home runs', value: team => sumStat(team.hitters, 'hr'), format: value => formatStat('hr', value) },
            { label: 'Steals', value: team => sumStat(team.hitters, 'sb'), format: value => formatStat('sb', value) },
        ],
    },
    {
        label: 'Pitching',
        stats: [
            { label: 'Runs allowed a game', value: team => (team.games > 0 ? team.allowed / team.games : undefined), format: perGame, isLowBest: true },
            { label: 'Starters’ ERA', value: team => rate(team.starters, 'era', 'ip'), format: value => formatStat('era', value), isLowBest: true },
            { label: 'Bullpen ERA', value: team => rate(team.bullpen, 'era', 'ip'), format: value => formatStat('era', value), isLowBest: true },
            { label: 'WHIP', value: team => rate([...team.starters, ...team.bullpen], 'whip', 'ip'), format: value => formatStat('whip', value), isLowBest: true },
            { label: 'Strikeouts per 9', value: team => rate([...team.starters, ...team.bullpen], 'so9', 'ip'), format: value => formatStat('so9', value) },
            { label: 'Home runs allowed', value: team => sumStat([...team.starters, ...team.bullpen], 'hr'), format: value => formatStat('hr', value), isLowBest: true },
        ],
    },
];

function totalsByTeam(summary: SeasonSimSummary): Map<string, TeamTotals> {
    const totals = new Map(allRecords(summary).map(({ name }) => [name, { hitters: [], starters: [], bullpen: [], scored: 0, allowed: 0, games: 0 } as TeamTotals]));
    for (const player of summary.players) {
        const team = totals.get(player.team ?? '');
        if (!team) continue;
        (player.player_type !== 'Pitcher' ? team.hitters : player.position === 'STARTER' ? team.starters : team.bullpen).push(player);
    }
    for (const { home_team, away_team, home_score, away_score } of summary.season_games ?? []) {
        for (const [key, scored, allowed] of [[home_team, home_score, away_score], [away_team, away_score, home_score]] as const) {
            const team = totals.get(key);
            if (!team) continue;
            team.scored += scored;
            team.allowed += allowed;
            team.games += 1;
        }
    }
    return totals;
}

/** One team's stat and its place among the league's, green in the best third and red in the worst. */
function rankFact({ label, value, format, isLowBest }: RankedStat, totals: Map<string, TeamTotals>, teamKey: string): Fact[] {
    const team = totals.get(teamKey);
    const mine = team && value(team);
    if (mine === undefined) return [];
    const others = [...totals.values()].map(value).filter(other => other !== undefined);
    const rank = 1 + others.filter(other => (isLowBest ? other < mine : other > mine)).length;
    const share = others.length > 1 ? (rank - 1) / (others.length - 1) : 0.5;
    return [{ key: label, label, detail: format(mine), value: ordinal(rank), tone: share <= 1 / 3 ? 'good' : share >= 2 / 3 ? 'bad' : 'plain' }];
}

/** Where the viewer's team ranks in the league, to show what's holding it back. */
export function TeamRanksTile({ summary, teamKey, action }: { summary: SeasonSimSummary; teamKey: string; action?: SectionAction }) {
    const totals = totalsByTeam(summary);
    return (
        <SectionCard title={`Your Team Ranks · Of ${totals.size}`} info="Green is the best third of the league and red is the worst third." action={action}>
            <div className="flex flex-wrap gap-x-6 gap-y-3">
                {GROUPS.map(({ label, stats }) => (
                    <div key={label} className="flex flex-col gap-1 grow basis-60 min-w-0">
                        <p className="text-[11px] font-semibold text-(--text-tertiary)">{label}</p>
                        <FactList facts={stats.flatMap(stat => rankFact(stat, totals, teamKey))} />
                    </div>
                ))}
            </div>
        </SectionCard>
    );
}
