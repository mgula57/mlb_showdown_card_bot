import { useMemo, useState } from 'react';
import type { SeasonSimSummary } from '../../../api/sim';
import { choiceClass } from '../../shared/choiceStyles';
import { EmptyState } from '../../shared/EmptyState';
import { Heading } from '../../shared/Heading';
import { LeaderList } from './LeaderList';
import { LEADERS_SHOWN, leaderGroups, qualifyingMinimums, type LeaderBoard } from './leaderBoards';
import { SectionCard } from './SectionCard';
import { SimCardModal } from './SimCardModal';
import { SimStatsTable } from './SimStatsTable';
import { HITTER_COLUMNS, PITCHER_COLUMNS, formatStat } from './simStatColumns';
import type { SimManagers } from './simStandings';
import { SimTeamTag } from './summary/SimTeamTag';
import { useCardLinks } from './useCardLinks';

const TOP_PERFORMERS = 'Top Performers';

type Props = {
    summary: SeasonSimSummary;
    /** Marks this team's players. */
    teamKey: string;
    /** Set for a league, which also gets the stats nobody wants to lead. */
    managers?: SimManagers;
};

/** Who leads the league: a tile per stat, a group of them at a time, or the best overall with their full stat lines. */
export function SimLeadersTab({ summary, teamKey, managers }: Props) {
    const groups = useMemo(() => leaderGroups(summary, !!managers), [summary, managers]);
    const [view, setView] = useState('Hitting');

    if (groups.length === 0) return <TopPerformers summary={summary} managers={managers} />;
    const { pa, starterIp, relieverIp } = qualifyingMinimums(summary);
    const group = groups.find(({ label }) => label === view);
    return (
        <div className="flex flex-col gap-4">
            <div className="flex flex-wrap items-center gap-1.5">
                {[...groups.map(({ label }) => label), TOP_PERFORMERS].map(label => (
                    <button key={label} type="button" aria-pressed={label === view} onClick={() => setView(label)} className={choiceClass(label === view, 'sm')}>{label}</button>
                ))}
                {group?.boards.some(board => board.isRate) && (
                    <span className="ml-1 text-[12px] text-(--text-tertiary)">
                        Averages need {view === 'Hitting' ? `${pa} PA` : `${starterIp} IP for starters, ${relieverIp} for relievers`}.
                    </span>
                )}
            </div>
            {group
                ? <StatLeaders boards={group.boards} summary={summary} teamKey={teamKey} managers={managers} />
                : <TopPerformers summary={summary} managers={managers} />}
        </div>
    );
}

function StatLeaders({ boards, summary, teamKey, managers }: Props & { boards: LeaderBoard[] }) {
    const [expanded, setExpanded] = useState<string[]>([]);
    const shownBoards = useMemo(() => boards.map(board => ({
        board, shown: expanded.includes(board.label) ? board.leaders : board.leaders.slice(0, LEADERS_SHOWN),
    })), [boards, expanded]);
    const players = useMemo(() => shownBoards.flatMap(({ shown }) => shown.map(({ player }) => player)), [shownBoards]);
    const links = useCardLinks(players, true);

    const toggle = (label: string) => setExpanded(prev => (prev.includes(label) ? prev.filter(other => other !== label) : [...prev, label]));
    return (
        <div className="grid gap-3 items-start sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4">
            {shownBoards.map(({ board, shown }) => (
                <SectionCard
                    key={board.label}
                    title={board.label}
                    action={board.leaders.length > LEADERS_SHOWN ? {
                        label: expanded.includes(board.label) ? 'Show less' : `Top ${board.leaders.length}`, onClick: () => toggle(board.label),
                    } : undefined}
                >
                    <LeaderList
                        hasLead
                        entries={shown.map(({ player, value, rank }, i) => {
                            const record = links.recordFor(player);
                            return {
                                key: `${player.id}:${player.team}:${i}`,
                                rank,
                                name: player.name,
                                detail: player.team && <SimTeamTag identities={summary.identities} teamKey={player.team} managers={managers} />,
                                value: formatStat(board.key, value),
                                isMine: player.team === teamKey,
                                onOpen: record ? () => links.open(record.card_id, record.source, player.stats) : undefined,
                            };
                        })}
                    />
                </SectionCard>
            ))}
            <SimCardModal links={links} />
        </div>
    );
}

const PERFORMER_TABLES = [
    { key: 'position_player', title: 'Hitters by OPS', columns: HITTER_COLUMNS, emptyLabel: 'No qualified hitters.' },
    { key: 'starting_pitcher', title: 'Starting Pitchers by ERA', columns: PITCHER_COLUMNS, emptyLabel: 'No qualified starters.' },
    { key: 'relief_pitcher', title: 'Relief Pitchers by ERA', columns: PITCHER_COLUMNS, emptyLabel: 'No qualified relievers.' },
] as const;

/** The ten best of each kind of player, with everything they did. */
function TopPerformers({ summary, managers }: Omit<Props, 'teamKey'>) {
    if (!summary.top_players) return <EmptyState size="inline">No player stats to show.</EmptyState>;
    return (
        <div className="flex flex-col gap-5">
            {PERFORMER_TABLES.map(({ key, title, columns, emptyLabel }) => (
                <section key={key} className="flex flex-col gap-2 min-w-0">
                    <Heading level="panel" as="h2">{title}</Heading>
                    <SimStatsTable rows={summary.top_players[key] ?? []} columns={columns} emptyLabel={emptyLabel} cardsEnabled identities={summary.identities} managers={managers} />
                </section>
            ))}
        </div>
    );
}
