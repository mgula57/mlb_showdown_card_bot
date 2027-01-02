import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import type { SeasonSimSummary, SimSeriesLine, SimStatLine } from '../../../api/sim';
import { fallbackIdentity, fromSimTeamIdentity } from '../../../domain/adapters/fromSim';
import { CAPS_LABEL_CLASS } from '../../shared/fieldStyles';
import { ManagerName } from '../../shared/ManagerName';
import { TeamChip } from '../../shared/TeamChip';
import { ChampionPanel } from './ChampionPanel';
import { seriesLength } from './postseasonReplay';
import { buildBracketTree, featuredSeries, isOpenSpot, isSeriesSet, seriesByRound, seriesMvp, type BracketNode } from './postseasonSeries';
import { roundLabel } from './roundLabel';
import { SeriesDetail } from './SeriesDetail';
import { SimCardModal } from './SimCardModal';
import type { SimManagers } from './simStandings';
import { useCardLinks } from './useCardLinks';

/** The players open their cards by id, so there are no statlines to look cards up for. */
const NO_ROWS: SimStatLine[] = [];

type Props = {
    summary: SeasonSimSummary;
    /** Schedule key of the page's team, whose run is picked out. */
    highlightAbbr?: string | null;
    /** Shown beside each team. */
    managers?: SimManagers;
    /** Beside the champion, or on its own until there is one. */
    action?: ReactNode;
};

/** A postseason: its champion, the bracket, and the games of whichever series is picked. */
export function SimBracket({ summary, highlightAbbr, managers, action }: Props) {
    const links = useCardLinks(NO_ROWS, false);
    const [picked, setPicked] = useState<SimSeriesLine | null>(null);
    const selected = picked && summary.postseason.includes(picked) ? picked : featuredSeries(summary, highlightAbbr);

    // The games can be below the fold, where picking a series would seem to do nothing
    const detailRef = useRef<HTMLDivElement>(null);
    useEffect(() => {
        if (picked) detailRef.current?.scrollIntoView({ block: 'nearest' });
    }, [picked]);

    const tree = useMemo(() => buildBracketTree(summary.postseason), [summary.postseason]);
    const seeds = useMemo(() => new Map(
        Object.values(summary.standings.divisions).flat().map(record => [record.name, record.playoff_seeding]),
    ), [summary.standings.divisions]);

    const champion = summary.champion;
    const championIdentity = champion ? summary.identities[champion] : null;
    const final = summary.postseason.find(series => series.round === 'WS');

    const renderMatchup = (series: SimSeriesLine) => (
        <Matchup
            series={series}
            summary={summary}
            seeds={seeds}
            managers={managers}
            highlightAbbr={highlightAbbr}
            isSelected={series === selected}
            onSelect={() => setPicked(series)}
        />
    );

    return (
        <>
            <div className="@container flex flex-col gap-4">
                {champion ? (
                    <ChampionPanel
                        team={championIdentity ? fromSimTeamIdentity(championIdentity) : fallbackIdentity(champion)}
                        manager={managers?.[champion]}
                        mvp={final && seriesMvp(summary, final)}
                        action={action}
                    />
                ) : action && <div className="flex justify-center">{action}</div>}

                <Bracket tree={tree} postseason={summary.postseason} highlightAbbr={highlightAbbr} hasManagers={!!managers} renderMatchup={renderMatchup} />

                {selected && (
                    <div ref={detailRef} className="scroll-my-4">
                        <SeriesDetail summary={summary} series={selected} managers={managers} links={links} />
                    </div>
                )}
            </div>
            {/* Outside the @container, which would otherwise hold the fixed modal inside it */}
            <SimCardModal links={links} />
        </>
    );
}

function Matchup({ series, summary, seeds, managers, highlightAbbr, isSelected, onSelect }: {
    series: SimSeriesLine;
    summary: SeasonSimSummary;
    seeds: Map<string, number | null>;
    managers?: SimManagers;
    highlightAbbr?: string | null;
    isSelected: boolean;
    onSelect: () => void;
}) {
    // The better seed is the series' home team
    const rows = [
        { key: series.home_team, wins: series.home_team_wins },
        { key: series.away_team, wins: series.away_team_wins },
    ];
    return (
        <button
            type="button"
            disabled={!isSeriesSet(summary, series)}
            aria-pressed={isSelected}
            onClick={onSelect}
            className={`
                flex w-full min-w-0 flex-col overflow-hidden rounded-control border bg-(--background-secondary) text-left transition-colors
                enabled:cursor-pointer
                ${isSelected ? 'border-(--showdown-blue) ring-1 ring-(--showdown-blue)' : 'border-(--divider) enabled:hover:border-(--rule-strong)'}
            `}
        >
            {rows.map(({ key, wins }, i) => {
                if (isOpenSpot(summary, key)) {
                    return <span key={i} className="flex h-7.5 items-center px-2 text-[12px] text-(--text-tertiary)">TBD</span>;
                }
                const identity = summary.identities[key];
                const isOut = !!series.winner && series.winner !== key;
                return (
                    <span key={i} className={`flex h-7.5 items-center gap-1.5 px-2 ${key === highlightAbbr ? 'bg-(--showdown-blue)/10' : ''}`}>
                        {seeds.get(key) != null && (
                            <span className="w-3.5 shrink-0 text-right text-[11px] tabular-nums text-(--text-tertiary)">{seeds.get(key)}</span>
                        )}
                        <TeamChip team={identity ? fromSimTeamIdentity(identity) : fallbackIdentity(key)} size="sm" className={`shrink-0 ${isOut ? 'opacity-50' : ''}`} />
                        <ManagerName manager={managers?.[key]} />
                        <span className={`ml-auto font-display-upright text-[17px] leading-none tabular-nums ${isOut ? 'text-(--text-tertiary)' : 'text-(--text-primary)'}`}>{wins}</span>
                    </span>
                );
            })}
        </button>
    );
}

type BracketProps = {
    tree: BracketNode | null;
    postseason: SimSeriesLine[];
    highlightAbbr?: string | null;
    hasManagers: boolean;
    renderMatchup: (series: SimSeriesLine) => ReactNode;
};

/** The bracket where it fits, and otherwise its rounds as a list. */
function Bracket({ tree, postseason, highlightAbbr, hasManagers, renderMatchup }: BracketProps) {
    const layout = useMemo(() => (tree ? layoutBracket(tree) : null), [tree]);
    if (!layout) return <RoundList postseason={postseason} renderMatchup={renderMatchup} />;

    const size = layout.columns <= 4 ? BRACKET_FITS.narrow : hasManagers ? BRACKET_FITS.wide : BRACKET_FITS.medium;
    return (
        <>
            {/* In bracket order, so a series sits level with the one it feeds */}
            <div className={size.list}><RoundList postseason={layout.cells.map(({ node }) => node.series)} renderMatchup={renderMatchup} /></div>
            <div
                className={`${size.bracket} w-full mx-auto`}
                style={{
                    maxWidth: `${layout.columns * 15}rem`,
                    gridTemplateColumns: Array(layout.columns).fill('minmax(0, 1fr)').join(' 1.5rem '),
                    gridTemplateRows: `auto repeat(${layout.rows}, minmax(4.75rem, auto))`,
                }}
            >
                {layout.headers.map(({ column, series, league }) => (
                    <div key={column} style={{ gridColumn: column, gridRow: 1 }} className="self-end pb-1">
                        <RoundLabel round={series.round} league={league} series={[series]} isCentered />
                    </div>
                ))}
                {layout.cells.map(({ node, column, row, span, isMirrored }, i) => (
                    <div key={i} className="contents">
                        <div style={{ gridColumn: column, gridRow: `${row + 2} / span ${span}` }} className="flex items-center min-w-0">{renderMatchup(node.series)}</div>
                        {node.feeders.length > 0 && !(layout.isTwoSided && node === tree) && (
                            <Connector
                                node={node}
                                highlightAbbr={highlightAbbr}
                                isMirrored={isMirrored}
                                style={{ gridColumn: isMirrored ? column + 1 : column - 1, gridRow: `${row + 2} / span ${span}` }}
                            />
                        )}
                    </div>
                ))}
                {/* Both leagues' champions walk straight into the final, one from each side */}
                {layout.isTwoSided && tree?.feeders.map((feeder, i) => (
                    <div
                        key={i}
                        aria-hidden
                        style={{ gridColumn: layout.columns + (i === 0 ? -1 : 1), gridRow: `2 / span ${layout.rows}` }}
                        className={`self-center border-t ${lineClass(feeder.series, highlightAbbr)}`}
                    />
                ))}
            </div>
        </>
    );
}

/** The container width each size of bracket needs. Written out whole, so Tailwind finds them. */
const BRACKET_FITS = {
    narrow: { list: '@2xl:hidden', bracket: 'hidden @2xl:grid' },
    medium: { list: '@4xl:hidden', bracket: 'hidden @4xl:grid' },
    wide: { list: '@5xl:hidden', bracket: 'hidden @5xl:grid' },
};

/** The page's team leaves a navy trail as far as it got. */
const lineClass = (feeder: SimSeriesLine, highlightAbbr?: string | null) => (
    highlightAbbr && feeder.winner === highlightAbbr ? 'border-(--showdown-blue)' : 'border-(--rule-strong)'
);

/** The lines from the series feeding one into it. Feeders share its height evenly, so they're centered at its quarters. */
function Connector({ node, highlightAbbr, isMirrored, style }: {
    node: BracketNode;
    highlightAbbr?: string | null;
    isMirrored: boolean;
    style: React.CSSProperties;
}) {
    if (node.feeders.length === 1) {
        return <div aria-hidden style={style} className={`self-center border-t ${lineClass(node.feeders[0].series, highlightAbbr)}`} />;
    }
    const color = node.feeders.map(feeder => lineClass(feeder.series, highlightAbbr));
    const isInto = node.feeders.find(feeder => highlightAbbr && feeder.series.winner === highlightAbbr) ?? node.feeders[0];
    const near = isMirrored ? 'right-0 border-l' : 'left-0 border-r';
    return (
        <div aria-hidden style={style} className="relative">
            <span className={`absolute top-1/4 h-1/4 w-1/2 border-t ${near} ${color[0]}`} />
            <span className={`absolute top-1/2 h-1/4 w-1/2 border-b ${near} ${color[1]}`} />
            <span className={`absolute top-1/2 w-1/2 border-t ${isMirrored ? 'left-0' : 'right-0'} ${lineClass(isInto.series, highlightAbbr)}`} />
        </div>
    );
}

type BracketCell = { node: BracketNode; column: number; row: number; span: number; isMirrored: boolean };

const rowsNeeded = (node: BracketNode): number => (
    node.feeders.length === 0 ? 1 : node.feeders.length * Math.max(...node.feeders.map(rowsNeeded))
);
const roundsBefore = (node: BracketNode): number => (
    node.feeders.length === 0 ? 0 : 1 + Math.max(...node.feeders.map(roundsBefore))
);

/**
 * Where each series goes on the grid. Every other column holds the lines between two rounds. Two leagues come in from
 * either side and meet in the middle. A bracket without leagues reads left to right.
 */
function layoutBracket(tree: BracketNode) {
    const [first, second] = tree.feeders;
    const isTwoSided = !!first?.series.league && !!second?.series.league && first.series.league !== second.series.league;
    const depth = roundsBefore(tree);
    const columns = isTwoSided ? depth * 2 + 1 : depth + 1;
    const rows = isTwoSided ? Math.max(rowsNeeded(first), rowsNeeded(second)) : rowsNeeded(tree);

    const cells: BracketCell[] = [];
    const place = (node: BracketNode, column: number, row: number, span: number, isMirrored: boolean) => {
        cells.push({ node, column, row, span, isMirrored });
        const share = span / node.feeders.length;
        node.feeders.forEach((feeder, i) => place(feeder, column + (isMirrored ? 2 : -2), row + i * share, share, isMirrored));
    };
    const finalColumn = depth * 2 + 1;
    if (isTwoSided) {
        cells.push({ node: tree, column: finalColumn, row: 0, span: rows, isMirrored: false });
        place(first, finalColumn - 2, 0, rows, false);
        place(second, finalColumn + 2, 0, rows, true);
    } else {
        place(tree, finalColumn, 0, rows, false);
    }

    const headers = [...new Map(cells.map(({ node, column }) => [column, { column, series: node.series, league: isTwoSided ? node.series.league : null }])).values()];
    return { cells, headers, columns, rows, isTwoSided };
}

function RoundLabel({ round, league, series, isCentered = false }: { round: string; league: string | null; series: SimSeriesLine[]; isCentered?: boolean }) {
    const length = seriesLength(series);
    return (
        <p className={`flex flex-wrap items-baseline gap-x-2 ${isCentered ? 'justify-center text-center' : ''}`}>
            <span className={`${CAPS_LABEL_CLASS} text-(--text-secondary)`}>{roundLabel(round, league)}</span>
            {length !== null && <span className="text-[11px] text-(--text-tertiary)">{length === 1 ? 'One game' : `Best of ${length}`}</span>}
        </p>
    );
}

/** The rounds one under another, the last on top. With two leagues, each keeps to its own column. */
function RoundList({ postseason, renderMatchup }: Pick<BracketProps, 'postseason' | 'renderMatchup'>) {
    const rounds = seriesByRound(postseason).reverse();
    return (
        <div className="flex flex-col gap-4">
            {rounds.map(([round, list]) => {
                const leagues = [...new Set(list.map(series => series.league))].sort();
                const isSplit = leagues.length === 2 && !leagues.includes(null);
                return (
                    <section key={round} className="flex flex-col gap-1.5">
                        {!isSplit && <RoundLabel round={round} league={null} series={list} />}
                        {isSplit ? (
                            <div className="grid grid-cols-2 gap-2">
                                {leagues.map(league => {
                                    const own = list.filter(series => series.league === league);
                                    return (
                                        <div key={league} className="flex flex-col gap-1.5 min-w-0">
                                            <RoundLabel round={round} league={league} series={own} />
                                            {own.map((series, i) => <div key={i}>{renderMatchup(series)}</div>)}
                                        </div>
                                    );
                                })}
                            </div>
                        ) : (
                            <div className={`grid gap-2 ${list.length > 1 ? 'grid-cols-2' : ''}`}>
                                {list.map((series, i) => <div key={i} className="min-w-0">{renderMatchup(series)}</div>)}
                            </div>
                        )}
                    </section>
                );
            })}
        </div>
    );
}
