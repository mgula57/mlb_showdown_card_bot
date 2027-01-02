import { useMemo, useState } from 'react';
import { FaFire, FaSnowflake } from 'react-icons/fa6';
import type { SeasonSimSummary, SimGameLine, SimStatLine } from '../../../api/sim';
import { choiceClass } from '../../shared/choiceStyles';
import { EmptyState } from '../../shared/EmptyState';
import { SimCardModal } from './SimCardModal';
import { StarterChip } from './StarterChip';
import { calendarWeeks, groupGamesByMonth, parseGameDate, type MonthGroup } from './simMonths';
import { label, useIdentity } from './simStandings';
import { useCardLinks } from './useCardLinks';

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

/** The starters open their cards by id, so there are no statlines to look cards up for. */
const NO_ROWS: SimStatLine[] = [];

const formatDate = (iso: string) => parseGameDate(iso).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
const resultLetter = (game: SimGameLine) => (game.is_win ? 'W' : 'L');
const score = (game: SimGameLine) => `${game.runs_scored}–${game.runs_allowed}`;
const resultClass = (game: SimGameLine) => (game.is_win ? 'text-(--showdown-blue)' : 'text-(--text-tertiary)');

type GameViewProps = {
    games: SimGameLine[];
    selected: SimGameLine;
    onSelect: (game: SimGameLine) => void;
    opponentLabel: (game: SimGameLine) => string;
};

/** A month as a calendar. A doubleheader puts both games on its day. */
function MonthCalendar({ games, selected, onSelect, opponentLabel }: GameViewProps) {
    const weeks = useMemo(() => calendarWeeks(games), [games]);
    return (
        <div className="rounded-card border border-(--divider) overflow-hidden">
            <div className="grid grid-cols-7 bg-(--background-tertiary)">
                {WEEKDAYS.map(day => <div key={day} className="px-2 py-1.5 text-[11px] font-semibold text-(--text-tertiary)">{day}</div>)}
            </div>
            <div className="grid grid-cols-7 gap-px border-t border-(--divider) bg-(--divider)">
                {weeks.flat().map(day => (
                    <div key={day.key} className={`flex flex-col gap-1 min-h-20 min-w-0 p-1 ${day.isInRange ? 'bg-(--background-secondary)' : 'bg-(--background-primary)'}`}>
                        {day.isInRange && (
                            <span className="px-1 text-[11px] tabular-nums text-(--text-tertiary)">
                                {day.date.getDate() === 1 ? day.date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) : day.date.getDate()}
                            </span>
                        )}
                        {day.games.map((game, i) => (
                            <button
                                key={i}
                                type="button"
                                aria-pressed={game === selected}
                                aria-label={`${formatDate(game.date)}, ${game.is_home ? 'vs' : 'at'} ${opponentLabel(game)}, ${game.is_win ? 'won' : 'lost'} ${score(game)}`}
                                onClick={() => onSelect(game)}
                                className={`flex flex-1 flex-col justify-center min-w-0 rounded-control border px-1.5 py-1 text-left transition-colors cursor-pointer ${
                                    game.is_win ? 'bg-(--showdown-blue-fill) text-white' : 'bg-(--background-tertiary) text-(--text-secondary)'
                                } ${game === selected ? 'border-(--background-secondary) ring-2 ring-(--text-primary)' : 'border-transparent hover:border-(--rule-strong)'}`}
                            >
                                <span className="w-full truncate text-[12px] font-semibold">{game.is_home ? 'vs' : '@'} {opponentLabel(game)}</span>
                                <span className="text-[12px] tabular-nums whitespace-nowrap">
                                    <span className="font-bold">{resultLetter(game)}</span> {score(game)}
                                </span>
                            </button>
                        ))}
                    </div>
                ))}
            </div>
        </div>
    );
}

type Props = {
    summary: SeasonSimSummary;
    /** Schedule key of the team whose games these are. */
    teamKey: string;
    games: SimGameLine[];
};

/** A team's season, a month at a time: a calendar where there's room for one and a list where there isn't. Picking a
 *  game shows who started it and the record after it. Opens on the latest month and game played. */
export function SimScheduleTab({ summary, teamKey, games }: Props) {
    const identityFor = useIdentity(summary);
    const links = useCardLinks(NO_ROWS, false);
    const months = useMemo(() => groupGamesByMonth(games), [games]);
    const [monthKey, setMonthKey] = useState<string | null>(null);
    const [picked, setPicked] = useState<SimGameLine | null>(null);

    const month: MonthGroup | undefined = months.find(({ key }) => key === monthKey) ?? months.at(-1);
    if (!month) return <EmptyState size="inline">No games played yet.</EmptyState>;
    const selected = picked && month.games.includes(picked) ? picked : month.games[month.games.length - 1];

    const opponentLabel = (game: SimGameLine) => label(identityFor(game.opponent), game.opponent);
    const starterOf = (id: string | null | undefined) => (id ? summary.starters?.[id] : undefined);

    const starters = (game: SimGameLine) => {
        const sides = [{ key: teamKey, starter: starterOf(game.starter_id) }, { key: game.opponent, starter: starterOf(game.opponent_starter_id) }];
        // Seasons simmed before starters were kept have none
        if (sides.every(side => !side.starter)) return null;
        const [team, opponent] = sides.map(({ key, starter }) => (
            <StarterChip
                key={key}
                starter={starter}
                identity={identityFor(key)}
                onOpen={({ id, card_source }) => links.open(id, card_source ?? 'BOT')}
                isFetching={!!starter && links.isFetching(starter.id)}
            />
        ));
        return (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                {team}
                <span className="text-[11px] text-(--text-tertiary)">vs</span>
                {opponent}
            </div>
        );
    };
    const recordAfter = (game: SimGameLine) => (
        <span className="text-[12px] tabular-nums text-(--text-tertiary)">{game.wins}–{game.losses} after</span>
    );

    return (
        <>
            <div className="@container flex flex-col gap-3">
                <div className="flex gap-1.5 overflow-x-auto scrollbar-hide p-0.5">
                    {months.map(({ key, label: name, wins, losses, temp }) => (
                        <button key={key} type="button" aria-pressed={key === month.key} onClick={() => setMonthKey(key)} className={choiceClass(key === month.key, 'sm')}>
                            {name}
                            <span className="tabular-nums text-(--text-tertiary)">{wins}–{losses}</span>
                            {temp === 'hot' && <FaFire className="text-(--error)" title="Hot month" />}
                            {temp === 'cold' && <FaSnowflake className="text-(--showdown-blue)" title="Cold month" />}
                        </button>
                    ))}
                </div>

                <div className="hidden @2xl:flex flex-col gap-3">
                    <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 min-h-14 rounded-card border border-(--divider) bg-(--background-secondary) px-3 py-2">
                        <div className="flex flex-wrap items-baseline gap-x-3">
                            <span className="text-[12px] text-(--text-tertiary)">{formatDate(selected.date)}</span>
                            <span className="text-[14px] font-semibold text-(--text-primary)">{selected.is_home ? 'vs' : '@'} {opponentLabel(selected)}</span>
                            <span className="text-[14px] tabular-nums text-(--text-primary)">
                                <span className={`font-bold ${resultClass(selected)}`}>{resultLetter(selected)}</span> {score(selected)}
                            </span>
                            {recordAfter(selected)}
                        </div>
                        {starters(selected)}
                    </div>
                    <MonthCalendar games={month.games} selected={selected} onSelect={setPicked} opponentLabel={opponentLabel} />
                </div>

                <ul className="@2xl:hidden rounded-card border border-(--divider) divide-y divide-(--divider) bg-(--background-secondary) overflow-hidden">
                    {/* Newest first, so the game it opens on is at the top */}
                    {[...month.games].reverse().map((game, i) => (
                        <li key={i}>
                            <button
                                type="button"
                                aria-expanded={game === selected}
                                onClick={() => setPicked(game)}
                                className={`flex w-full items-center gap-3 px-3 py-2.5 text-left text-[13px] cursor-pointer ${game === selected ? 'bg-(--background-tertiary)' : ''}`}
                            >
                                <span className="w-22 shrink-0 text-[12px] text-(--text-tertiary)">{formatDate(game.date)}</span>
                                <span className="flex-1 min-w-0 truncate font-semibold text-(--text-primary)">{game.is_home ? 'vs' : '@'} {opponentLabel(game)}</span>
                                <span className={`font-bold ${resultClass(game)}`}>{resultLetter(game)}</span>
                                <span className="w-11 text-right tabular-nums text-(--text-secondary)">{score(game)}</span>
                            </button>
                            {game === selected && (
                                <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 bg-(--background-tertiary) px-3 pb-2.5">
                                    {starters(game)}
                                    {recordAfter(game)}
                                </div>
                            )}
                        </li>
                    ))}
                </ul>
            </div>
            {/* Outside the @container, which would otherwise hold the fixed modal inside it */}
            <SimCardModal links={links} />
        </>
    );
}
