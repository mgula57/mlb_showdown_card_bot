import type { ReportSpotPlayer, ReportVerdict } from '../../../api/leagues';
import { Plate } from '../../shared/Plate';
import { signedColor } from '../../team_builder/sim/summary/recordGap';
import { VERDICT, playerCardName, signedRuns } from './reportLabels';

/** Runs are left out when they can't be told apart by player. `position` goes before the name when a bar covers several. */
type RunBarPlayer = Pick<ReportSpotPlayer, 'card_id' | 'name' | 'card_year'> & Partial<Pick<ReportSpotPlayer, 'share' | 'runs'>> & { position?: string };

export type RunBar = {
    key: string; label: string; detail: string; runs: number; verdict: ReportVerdict; title?: string; verdictLabel?: string;
    /** Most used first. */
    players: RunBarPlayer[];
};

type Props = { bars: RunBar[]; scale: number; onOpenPlayer: (cardId: string) => void };

/** Enough for a full rotation. */
const MAX_PLAYERS = 5;
/** Fill-ins under this share of the playing time are only counted. */
const MIN_SHARE = 0.1;

/** Runs above or below the league's average, one line each: who it was, a bar out from the middle, the number, and what
 *  was behind it. Below `lg` they go under the position, a lone name beside its bar
 *  and several above it, with the bar always half the row so every row has one scale. `scale` is the runs that fill a side, so lists
 *  on one page can be compared. */
export function RunBars({ bars, scale, onOpenPlayer }: Props) {
    return (
        <ul className="flex flex-col rounded-card border border-(--divider) divide-y divide-(--divider) overflow-hidden">
            {bars.map(({ key, label, detail, runs, verdict, title, verdictLabel, players }) => (
                <li
                    key={key}
                    title={title}
                    className="grid grid-cols-[minmax(0,1fr)_auto_auto] lg:grid-cols-[15rem_minmax(0,1.2fr)_minmax(0,1fr)_3.5rem_6.5rem] items-center gap-x-3 gap-y-1.5 px-3 py-2 bg-(--background-secondary)"
                >
                    <div className="min-w-0">
                        <div className="text-[13px] font-bold text-(--text-primary)">{label}</div>
                        <div className="text-[11px] tabular-nums text-(--text-tertiary)">{detail}</div>
                    </div>
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 max-lg:order-1 max-lg:col-span-3 lg:contents">
                        <div className={`min-w-0 ${players.length > 1 ? 'basis-full' : 'flex-1'}`}><Players players={players} onOpenPlayer={onOpenPlayer} /></div>
                        <div aria-hidden className="relative h-3 max-lg:ml-auto max-lg:w-1/2">
                            <span className="absolute inset-y-0 left-1/2 w-px bg-(--rule-strong)" />
                            <span
                                className={`absolute inset-y-0 rounded-plate ${runs < 0 ? 'right-1/2 bg-(--error)' : 'left-1/2 bg-(--success)'}`}
                                style={{ width: `${(Math.abs(runs) / scale) * 50}%` }}
                            />
                        </div>
                    </div>
                    <span className={`text-right font-display-upright text-[17px] leading-none tabular-nums ${signedColor(runs)}`}>{signedRuns(runs)}</span>
                    <span className="flex justify-end"><Plate size="sm" variant={VERDICT[verdict].variant}>{verdictLabel ?? VERDICT[verdict].label}</Plate></span>
                </li>
            ))}
        </ul>
    );
}

function Players({ players, onOpenPlayer }: { players: RunBarPlayer[]; onOpenPlayer: (cardId: string) => void }) {
    // The most used one always shows, however the time was split
    const shown = players.filter(({ share }, i) => i === 0 || share === undefined || share >= MIN_SHARE).slice(0, MAX_PLAYERS);
    const rest = players.filter(player => !shown.includes(player));
    return (
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 text-[13px]">
            {shown.map(player => (
                <button
                    key={`${player.card_id}-${player.position ?? ''}`}
                    type="button"
                    onClick={() => onOpenPlayer(player.card_id)}
                    title={player.share === undefined ? undefined : `${Math.round(player.share * 100)}% of the playing time here`}
                    className="text-left text-(--text-primary) hover:underline cursor-pointer"
                >
                    {player.position && <span className="mr-1 text-[11px] text-(--text-tertiary)">{player.position}</span>}
                    <span className="font-semibold">{playerCardName(player)}</span>
                    {/* A lone player's runs are the bar's */}
                    {player.runs !== undefined && players.length > 1 && (
                        <span className={`ml-1 text-[11px] tabular-nums ${signedColor(player.runs)}`}>{signedRuns(player.runs)}</span>
                    )}
                </button>
            ))}
            {rest.length > 0 && <span title={rest.map(playerCardName).join(', ')} className="text-[11px] text-(--text-tertiary)">+{rest.length} more</span>}
        </div>
    );
}
