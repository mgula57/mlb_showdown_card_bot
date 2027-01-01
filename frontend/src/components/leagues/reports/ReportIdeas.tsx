import { FaArrowRight } from 'react-icons/fa6';
import type { ReportCard, ReportIdea } from '../../../api/leagues';
import { formatStat } from '../../team_builder/sim/simStatColumns';
import { EmptyState } from '../../shared/EmptyState';
import { SPOT_LABEL, playerCardName, signedRuns } from './reportLabels';

type Props = { ideas: ReportIdea[]; onOpenPlayer: (cardId: string) => void };

/** Swaps for the weakest spots, from cards other teams in the league played. */
export function ReportIdeas({ ideas, onOpenPlayer }: Props) {
    if (ideas.length === 0) {
        return <EmptyState size="inline">No other team's cards were clearly better at your weak spots for the same points.</EmptyState>;
    }
    return (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {ideas.map(({ spot, current, cards }) => (
                <div key={spot} className="flex flex-col gap-2 rounded-card border border-(--divider) bg-(--background-secondary) p-3 min-w-0">
                    <div className="text-[13px] font-bold text-(--text-primary)">{SPOT_LABEL[spot] ?? spot}</div>
                    <IdeaCard card={current} detail="Your card" onOpenPlayer={onOpenPlayer} />
                    <ul className="flex flex-col gap-1 border-t border-(--divider) pt-2">
                        {cards.map(card => (
                            <li key={card.card_id} className="flex items-center gap-2">
                                <FaArrowRight aria-hidden className="shrink-0 text-[10px] text-(--text-tertiary)" />
                                <IdeaCard card={card} detail={`Played for ${card.team_key}`} onOpenPlayer={onOpenPlayer} />
                            </li>
                        ))}
                    </ul>
                </div>
            ))}
        </div>
    );
}

function IdeaCard({ card, detail, onOpenPlayer }: { card: ReportCard; detail: string; onOpenPlayer: (cardId: string) => void }) {
    const isPitcher = card.player_type === 'Pitcher';
    return (
        <button
            type="button"
            onClick={() => onOpenPlayer(card.card_id)}
            className="flex flex-1 min-w-0 items-center gap-2 rounded-control px-1.5 py-1 text-left hover:bg-(--background-tertiary) transition-colors cursor-pointer"
        >
            <span className="flex-1 min-w-0">
                <span className="block text-[12px] font-bold text-(--text-primary) truncate">{playerCardName(card)}</span>
                <span className="block text-[11px] text-(--text-tertiary) truncate">{detail} · {card.points} pts</span>
            </span>
            <span className="shrink-0 text-right text-[11px] tabular-nums text-(--text-secondary)">
                <span className="block">{isPitcher ? `${formatStat('era', card.stats.era)} ERA` : `${formatStat('ops', card.ops)} OPS`}</span>
                <span className="block text-(--text-tertiary)">{signedRuns(card.runs)} runs</span>
            </span>
        </button>
    );
}
