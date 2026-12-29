import { useEffect, useRef } from 'react';
import { FaRobot } from 'react-icons/fa6';
import { TeamChip } from '../../shared/TeamChip';
import { CardItemCompactFromCardDatabaseRecord } from '../../cards/CardItemCompact';
import type { CardDatabaseRecord } from '../../../api/card_db/cardDatabase';
import type { DraftPick, DraftState } from '../../../api/leagues';
import { isCpuSeat, leagueTeamIdentity } from '../leagueUi';
import { pickPositionLabel, shortName, type DraftView } from './draftView';

type Props = {
    draft: DraftState;
    view: DraftView;
    myMemberId: string | null;
    /** `big` is the TV Big Board: larger type, sized to fill the screen. */
    size?: 'normal' | 'big';
    /** Inclusive round range to show; defaults to every round. The Big Board passes a window
     *  around the current round so it fits one screen. */
    rounds?: [number, number];
    /** Drafted cards by release card id (`useCardMap`). When given, each pick renders as a
     *  compact card - a skeleton while it loads, the text summary if it can't be found. */
    cards?: Record<string, CardDatabaseRecord | null>;
};

const SIZES = {
    normal: { column: 'minmax(150px, 1fr)', roundColumn: '32px', cell: 'min-h-14 p-1.5 text-[11px]', name: 'text-[13px]', header: 'py-1.5', live: 'text-[13px]' },
    big: { column: 'minmax(120px, 1fr)', roundColumn: '56px', cell: 'min-h-[9vh] p-2.5 text-[1.1vw]', name: 'text-[1.45vw]', header: 'py-3', live: 'text-[1.4vw]' },
};

/** Rounds x teams grid of picks: done picks filled in, the live pick marked, the rest empty.
 *  Scrolls sideways when the teams don't fit, with the team row and round column pinned. */
export function DraftBoard({ draft, view, myMemberId, size = 'normal', rounds, cards }: Props) {
    const sizing = SIZES[size];
    const [firstRound, lastRound] = rounds ?? [1, draft.rounds];
    const roundNumbers = Array.from({ length: lastRound - firstRound + 1 }, (_, i) => firstRound + i);
    const gridTemplateColumns = `${sizing.roundColumn} repeat(${view.teams.length}, ${sizing.column})`;

    // Nobody can scroll a TV, so in a league too wide for it the board follows the pick on the clock
    const liveCellRef = useRef<HTMLDivElement>(null);
    useEffect(() => {
        if (size === 'big') liveCellRef.current?.scrollIntoView({ behavior: 'smooth', inline: 'center', block: 'nearest' });
    }, [size, draft.next_pick]);

    return (
        // A normal board scrolls inside a bounded box so the team row stays pinned while scrolling rounds
        <div className={`overflow-auto rounded-card border border-(--divider) bg-(--background-primary) ${size === 'normal' ? 'max-h-[75vh]' : ''}`}>
            <div className="grid min-w-max" style={{ gridTemplateColumns }}>
                {/* Team row */}
                <div className="sticky top-0 left-0 z-20 bg-(--table-header) border-b border-(--divider)" />
                {view.teams.map(team => (
                    <div
                        key={team.member_id}
                        className={`sticky top-0 z-10 flex flex-col items-center gap-0.5 px-1 ${sizing.header} border-b border-l border-(--divider) ${team.member_id === myMemberId ? 'bg-(--showdown-red)/10' : 'bg-(--table-header)'}`}
                    >
                        <TeamChip team={leagueTeamIdentity(team)} size={size === 'big' ? 'md' : 'sm'} />
                        <span className={`truncate max-w-full text-(--text-secondary) ${size === 'big' ? 'text-[1vw]' : 'text-[10px]'}`}>
                            {isCpuSeat(team) && <FaRobot className="inline mr-1 align-[-0.1em]" title="The CPU is drafting" />}
                            {team.display_name}
                        </span>
                    </div>
                ))}

                {roundNumbers.map(round => (
                    <div key={round} className="contents">
                        <div className={`sticky left-0 z-10 flex items-center justify-center bg-(--table-header) border-b border-(--divider) font-display-upright tabular-nums text-(--text-tertiary) ${size === 'big' ? 'text-[1.4vw]' : 'text-[13px]'}`}>
                            {round}
                        </div>
                        {view.teams.map(team => {
                            const pick = view.pickFor(round, team.member_id);
                            const isLive = !pick && draft.current_round === round && draft.on_the_clock_member_id === team.member_id;
                            return (
                                <div
                                    key={team.member_id}
                                    ref={isLive ? liveCellRef : undefined}
                                    className={`border-b border-l border-(--divider) ${sizing.cell} ${isLive ? 'bg-(--showdown-blue)/10 ring-2 ring-inset ring-(--showdown-blue)' : pick ? 'bg-(--background-secondary)' : ''}`}
                                >
                                    {pick ? (
                                        cards ? <PickCard pick={pick} card={cards[pick.release_card_id]} /> : <PickSummary pick={pick} nameClass={sizing.name} />
                                    ) : isLive ? (
                                        <div className={`h-full flex items-center justify-center text-center font-display uppercase leading-none text-(--showdown-blue) animate-pulse ${sizing.live}`}>
                                            On the clock
                                        </div>
                                    ) : null}
                                </div>
                            );
                        })}
                    </div>
                ))}
            </div>
        </div>
    );
}

function PickHeader({ pick }: { pick: DraftPick }) {
    return (
        <div className="flex items-center justify-between gap-1 text-(--text-tertiary)">
            <span className="flex items-center gap-1 tabular-nums">
                #{pick.overall_pick}
                {pick.is_auto && <FaRobot title="Auto-pick" />}
            </span>
            <span className="font-semibold">{pickPositionLabel(pick)}</span>
        </div>
    );
}

/** A pick as text: number, slot, name, points and team. */
function PickSummary({ pick, nameClass }: { pick: DraftPick; nameClass: string }) {
    return (
        <div className="flex flex-col gap-0.5 min-w-0">
            <PickHeader pick={pick} />
            <div className={`font-display-upright leading-tight text-(--text-primary) truncate ${nameClass}`} title={pick.name}>
                {shortName(pick.name)}
            </div>
            <div className="text-(--text-secondary) tabular-nums truncate">
                {pick.points} pts{pick.team ? ` · ${pick.team}` : ''}
            </div>
        </div>
    );
}

/** A pick as a compact card. `card` is undefined while loading and null if it wasn't found. */
function PickCard({ pick, card }: { pick: DraftPick; card: CardDatabaseRecord | null | undefined }) {
    if (card === null) return <PickSummary pick={pick} nameClass={SIZES.normal.name} />;
    return (
        <div className="flex flex-col gap-1.5 min-w-0">
            <PickHeader pick={pick} />
            {card
                ? <CardItemCompactFromCardDatabaseRecord card={card} fieldPosition={pick.roster_position} backgroundSettings="bg-(--background-primary)" />
                : <div aria-hidden className="h-11 rounded-trading-card bg-(--background-tertiary) animate-pulse" />}
        </div>
    );
}

/** Same shape as the board while the first poll is in flight. */
export function DraftBoardSkeleton() {
    return (
        <div aria-hidden className="rounded-card border border-(--divider) overflow-hidden animate-pulse">
            <div className="h-12 bg-(--background-tertiary)" />
            {Array.from({ length: 6 }, (_, i) => (
                <div key={i} className="h-14 border-t border-(--divider) bg-(--background-primary)" />
            ))}
        </div>
    );
}
