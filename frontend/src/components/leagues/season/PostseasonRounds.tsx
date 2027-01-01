import { FaCheck } from 'react-icons/fa6';
import type { RoundProgress } from '../../team_builder/sim/postseasonProgress';
import { Heading } from '../../shared/Heading';

const STATUS_CLASSES: Record<RoundProgress['status'], { bar: string; label: string }> = {
    done: { bar: 'bg-(--showdown-blue-fill)', label: 'text-(--text-secondary)' },
    current: { bar: 'bg-(--showdown-red-fill)', label: 'font-bold text-(--text-primary)' },
    next: { bar: 'bg-(--background-quaternary)', label: 'text-(--text-tertiary)' },
};

/** Which round a league's postseason is on: the round and its next game, over a bar for each round. */
export function PostseasonRounds({ rounds }: { rounds: RoundProgress[] }) {
    const current = rounds.find(round => round.status === 'current');
    if (!current) return null;
    return (
        <div className="flex flex-col gap-2">
            <div className="flex flex-wrap items-baseline gap-x-3">
                <Heading level="section">{current.label}</Heading>
                <span className="text-[12px] tabular-nums text-(--text-secondary)">
                    Game {current.gamesPlayed + 1} is next{current.series > 1 && ` · ${current.decided} of ${current.series} series decided`}
                </span>
            </div>
            <ol className="flex gap-1.5">
                {rounds.map(({ round, label, status }) => (
                    <li key={round} aria-current={status === 'current' ? 'step' : undefined} className="flex-1 min-w-0 flex flex-col gap-1">
                        <div className={`h-1.5 rounded-plate ${STATUS_CLASSES[status].bar}`} />
                        <span className={`flex items-start gap-1 text-[11px] leading-tight ${STATUS_CLASSES[status].label}`}>
                            {status === 'done' && <FaCheck className="mt-0.5 shrink-0 text-[9px]" aria-label="Done:" />}
                            {label}
                        </span>
                    </li>
                ))}
            </ol>
        </div>
    );
}
