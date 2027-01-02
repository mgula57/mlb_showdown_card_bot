import { Fragment, useState } from 'react';
import type { LeagueHistoryTotals, LeagueLeaderBoard } from '../../../api/leagues';
import { choiceClass } from '../../shared/choiceStyles';
import { EmptyState } from '../../shared/EmptyState';
import { Heading } from '../../shared/Heading';
import { ManagerName } from '../../shared/ManagerName';
import { LeaderList } from '../../team_builder/sim/LeaderList';
import { SectionCard } from '../../team_builder/sim/SectionCard';
import { formatStat } from '../../team_builder/sim/simStatColumns';
import { playerCardName } from './reportLabels';

const SPANS = [{ value: 'career', label: 'Career' }, { value: 'season', label: 'Single season' }] as const;
const GROUPS = [{ type: 'Hitter', label: 'Hitting' }, { type: 'Pitcher', label: 'Pitching' }] as const;

type Props = { leaders: LeagueHistoryTotals['leaders']; onOpenPlayer: (cardId: string) => void };

/** The top ten in each stat, over every season or in one. Careers have the most awards too. */
export function LeagueLeaders({ leaders, onOpenPlayer }: Props) {
    const [span, setSpan] = useState<typeof SPANS[number]['value']>('career');
    const isCareer = span === 'career';
    const boards = leaders[span];
    const groups = [
        ...GROUPS.map(({ type, label }) => ({ label, boards: boards.filter(board => board.player_type === type) })),
        { label: 'Awards', boards: isCareer ? leaders.awards : [] },
    ].filter(group => group.boards.length > 0);
    return (
        <div className="flex flex-col gap-5">
            <div className="flex flex-wrap items-center gap-1.5">
                {SPANS.map(({ value, label }) => (
                    <button key={value} type="button" onClick={() => setSpan(value)} className={choiceClass(value === span, 'sm')}>{label}</button>
                ))}
                <span className="ml-1 text-[12px] text-(--text-tertiary)">Regular season. Averages need enough playing time.{isCareer && ' Gray numbers are per finished season.'}</span>
            </div>
            {boards.length === 0 && <EmptyState size="inline">No stats yet.</EmptyState>}
            {groups.map(({ label, boards }) => (
                <section key={label} className="flex flex-col gap-2">
                    <Heading level="panel" as="h3">{label}</Heading>
                    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4">
                        {boards.map(board => <Board key={board.key} board={board} showsSeasons={!isCareer || label === 'Awards'} showsPerSeason={isCareer} onOpenPlayer={onOpenPlayer} />)}
                    </div>
                </section>
            ))}
        </div>
    );
}

type BoardProps = {
    board: LeagueLeaderBoard;
    /** Which seasons each entry is from, beside its teams. */
    showsSeasons: boolean;
    showsPerSeason: boolean;
    onOpenPlayer: (cardId: string) => void;
};

function Board({ board, showsSeasons, showsPerSeason, onOpenPlayer }: BoardProps) {
    // Kept as a column when only some have one, so the totals line up
    const hasPerSeason = showsPerSeason && board.entries.some(entry => entry.per_season !== null);
    return (
        <SectionCard title={board.label}>
            <LeaderList
                entries={board.entries.map((entry, i) => ({
                    key: `${entry.card_id}:${entry.seasons.join()}:${entry.teams.join()}:${i}`,
                    rank: i + 1,
                    name: playerCardName(entry),
                    detail: (
                        <>
                            {entry.teams.join('/')} ·{' '}
                            {entry.managers.map((manager, i) => <Fragment key={manager}>{i > 0 && ', '}<ManagerName manager={manager} /></Fragment>)}
                            {showsSeasons && ` · ${entry.seasons.map(n => `S${n}`).join(', ')}`}
                        </>
                    ),
                    value: formatStat(board.key, entry.value),
                    extra: hasPerSeason && (
                        <span title="Per finished season" className="w-9 shrink-0 text-right tabular-nums text-(--text-tertiary)">
                            {entry.per_season?.toFixed(1) ?? '—'}
                        </span>
                    ),
                    onOpen: () => onOpenPlayer(entry.card_id),
                }))}
            />
        </SectionCard>
    );
}
