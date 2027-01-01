import { useId, useState, type ReactNode } from 'react';
import { FaChevronDown } from 'react-icons/fa6';
import type { LeagueTeamReport, ReportCard } from '../../../api/leagues';
import { Heading } from '../../shared/Heading';
import { playerCardName, signedRuns } from './reportLabels';

/** Playing time that runs are scaled to before they're priced. Matches `LeagueCardRuns.FULL_SEASON_PA`. */
const FULL_SEASON_PA = 600;

type PointsPerRun = LeagueTeamReport['points_per_run'];

const KIND_LABEL: Record<keyof PointsPerRun, string> = { hitter: 'hitters', SP: 'starters', RP: 'relievers' };

/** How the report's run and point estimates are worked out, folded away until someone wants it. */
export function EstimatesExplainer({ report: { cards, defense, points_per_run: pointsPerRun } }: { report: LeagueTeamReport }) {
    const [isOpen, setIsOpen] = useState(false);
    const contentId = useId();
    const rates = (Object.keys(KIND_LABEL) as (keyof PointsPerRun)[]).filter(kind => pointsPerRun[kind] !== undefined);
    const example = exampleCard(cards, pointsPerRun);

    return (
        <section className="rounded-card border border-(--divider) bg-(--background-secondary)">
            <button
                type="button"
                onClick={() => setIsOpen(open => !open)}
                aria-expanded={isOpen}
                aria-controls={contentId}
                className="flex w-full items-center justify-between gap-3 px-3 py-2.5 text-left cursor-pointer"
            >
                <Heading level="panel" as="h3">How are runs and points estimated?</Heading>
                <FaChevronDown aria-hidden className={`shrink-0 text-[11px] text-(--text-tertiary) transition-transform ${isOpen ? 'rotate-180' : ''}`} />
            </button>
            {isOpen && (
                <dl id={contentId} className="flex flex-col gap-3 border-t border-(--divider) px-3 py-3">
                    <Term name="Runs">
                        How many runs better or worse than average the card was. Zero is an average card in the same role in this league.
                        Hitters get credit for each hit, walk and steal{defense && ', plus their defense'}. Pitchers are measured by
                        earned runs over the innings they threw{defense && ', leaving out what the defense behind them saved or cost'}.
                    </Term>
                    <Term name="Card">
                        The runs its chart should have been worth against the teams in this league, with average dice.
                        A hitter's steals{defense && ' and defense'} count here too.
                    </Term>
                    <Term name="Luck">
                        Runs minus Card: how the dice fell. For pitchers it also covers when the hits came, since scattered hits score fewer runs than bunched ones.
                    </Term>
                    {rates.length > 0 && (
                        <Term name="Sim PTS">
                            What the card cost, plus or minus its luck. Luck is scaled to {FULL_SEASON_PA} plate appearances, then priced at what cards in this
                            league cost for each extra run: {rates.map(kind => `${pointsPerRun[kind]} PTS for ${KIND_LABEL[kind]}`).join(', ')}.
                            A card that did better than its chart lands above its cost, even if it was still below average. The lowest is 10.
                            {example && <span className="mt-1.5 block">{exampleText(example)}</span>}
                        </Term>
                    )}
                </dl>
            )}
        </section>
    );
}

function Term({ name, children }: { name: string; children: ReactNode }) {
    return (
        <div className="grid gap-x-4 gap-y-0.5 sm:grid-cols-[5rem_minmax(0,1fr)]">
            <dt className="text-[13px] font-bold text-(--text-primary)">{name}</dt>
            <dd className="max-w-prose text-[13px] text-(--text-secondary)">{children}</dd>
        </div>
    );
}

type Example = { card: ReportCard; worth: number; perRun: number };

/** The team's card whose luck moved its points the most, leaving out any held up by the 10-point minimum. */
function exampleCard(cards: ReportCard[], pointsPerRun: PointsPerRun): Example | null {
    const examples = cards.flatMap(card => {
        const perRun = pointsPerRun[card.player_type === 'Hitter' ? 'hitter' : card.spots[0] as 'SP' | 'RP'];
        return perRun !== undefined && card.sim_points !== null && card.sim_points > 10 && card.sim_points !== card.points
            ? [{ card, worth: card.sim_points, perRun }] : [];
    });
    const moved = ({ card, worth }: Example) => Math.abs(worth - card.points);
    return examples.reduce<Example | null>((most, example) => (most && moved(most) >= moved(example) ? most : example), null);
}

function exampleText({ card, worth, perRun }: Example): string {
    const luck = card.luck_runs / card.stats.pa * FULL_SEASON_PA;
    return `For example, ${playerCardName(card)} cost ${card.points}. Luck was worth ${signedRuns(card.luck_runs)} runs in ${card.stats.pa} plate appearances, `
        + `or ${signedRuns(luck)} per ${FULL_SEASON_PA}. At ${perRun} PTS a run, that makes ${worth}.`;
}
