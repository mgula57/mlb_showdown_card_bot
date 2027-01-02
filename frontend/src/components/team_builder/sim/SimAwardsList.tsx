import { useMemo, type ReactNode } from 'react';
import type { AwardWinner, SeasonAwards, SimStatLine, SimTeamIdentity } from '../../../api/sim';
import type { CardDatabaseRecord } from '../../../api/card_db/cardDatabase';
import type { CardSource as CardSourceType } from '../../../types/cardSource';
import type { Lineup, LineupSlot } from '../../../api/userTeams';
import { CardItemFromCardDatabaseRecord, CardItemSkeleton } from '../../cards/CardItem';
import type { CardItemStatBadge } from '../../cards/CardItemCompact';
import { CAPS_LABEL_CLASS } from '../../shared/fieldStyles';
import { FieldView, FIELD_POSITIONS } from '../FieldView';
import { roundLabel } from './roundLabel';
import { SectionCard } from './SectionCard';
import { SimCardModal } from './SimCardModal';
import { withSimTeamColors } from './simCardColors';
import type { SimManagers } from './simStandings';
import { buildSimStatHighlights, seasonBadge, SIM_STATS_TOOLTIP } from './simStatColumns';
import { SimTeamTag } from './summary/SimTeamTag';
import { useCardLinks } from './useCardLinks';

/** As many columns as fit, filling the row. */
const AWARD_GRID_CLASS = 'grid grid-cols-[repeat(auto-fit,minmax(min(100%,19rem),1fr))]';

/** How each is picked is in `AwardsBuilder` (`core/simulation/awards.py`). */
const INFO = {
    mvp: 'The best hitter by wRC+ and games played, with a little extra for defense and steals. That adds up to his MVP score.',
    cyYoung: 'The pitcher who saved the most runs over his innings, going mostly by ERA and partly by WHIP. Relievers get less credit.',
    rookie: 'The rookie who ranks highest among all hitters or all pitchers.',
    series: 'The player worth the most runs to the winning team in each series. Stats are from that series only.',
    silverSluggers: 'The best OPS at each position. A caret compares it with his real season.',
};

type Props = {
    awards: SeasonAwards;
    /** Schedule key -> branding. A winner wears the colors of the team they played for, not their card's own. */
    identities: Record<string, SimTeamIdentity>;
    /** Shown beside each winner's team. */
    managers?: SimManagers;
    /** Schedule key of the page's team, whose winners are picked out. */
    highlightAbbr?: string | null;
};

/** A season's award winners as their cards: the big three, each series' MVP, then the Silver Sluggers on a field. */
export function SimAwardsList({ awards, identities, managers, highlightAbbr }: Props) {
    // The World Series MVP first, then the rounds before it
    const seriesMvps = useMemo(
        () => [...(awards.series_mvps ?? [])].sort((a, b) => Number(b.round === 'WS') - Number(a.round === 'WS')),
        [awards.series_mvps],
    );
    const players = useMemo(
        () => [...awards.mvp, ...awards.cy_young, ...awards.rookie_of_year, ...awards.silver_sluggers, ...seriesMvps].map(({ player }) => player),
        [awards, seriesMvps],
    );
    const links = useCardLinks(players, true);

    const leagues = [...new Set([...awards.mvp, ...awards.cy_young, ...awards.rookie_of_year, ...awards.silver_sluggers].map(award => award.league))].sort();
    // A season with one league has nothing to tell apart
    const leagueLabel = (league: string) => (leagues.length > 1 ? league : null);

    const coloredRecord = (player: SimStatLine): CardDatabaseRecord | undefined =>
        withSimTeamColors(links.recordFor(player), identities[player.team ?? ''], player.team) ?? undefined;

    const renderWinner = (key: string, player: SimStatLine, label: string | null, value: string) => (
        <Winner
            key={key}
            label={label}
            value={value}
            team={player.team && <SimTeamTag identities={identities} teamKey={player.team} managers={managers} />}
            isHighlighted={!!highlightAbbr && player.team === highlightAbbr}
        >
            <WinnerCard player={player} record={coloredRecord(player)} links={links} />
        </Winner>
    );

    const seasonAwards = [
        { title: 'Most Valuable Player', info: INFO.mvp, winners: awards.mvp },
        { title: 'Cy Young', info: INFO.cyYoung, winners: awards.cy_young },
        { title: 'Rookie of the Year', info: INFO.rookie, winners: awards.rookie_of_year },
    ].filter(({ winners }) => winners.length > 0);

    return (
        <div className="flex flex-col gap-3">
            {seasonAwards.length > 0 && (
                <div className={`${AWARD_GRID_CLASS} gap-3`}>
                    {seasonAwards.map(({ title, info, winners }) => (
                        <SectionCard key={title} title={title} info={info}>
                            <div className="flex flex-col gap-4">
                                {[...winners].sort((a, b) => leagues.indexOf(a.league) - leagues.indexOf(b.league))
                                    .map(award => renderWinner(award.league, award.player, leagueLabel(award.league), award.value_label))}
                            </div>
                        </SectionCard>
                    ))}
                </div>
            )}

            {seriesMvps.length > 0 && (
                <SectionCard title="Postseason MVPs" info={INFO.series}>
                    <div className={`${AWARD_GRID_CLASS} gap-4`}>
                        {seriesMvps.map((mvp, i) => renderWinner(String(i), mvp.player, roundLabel(mvp.round, mvp.league), mvp.value_label))}
                    </div>
                </SectionCard>
            )}

            {awards.silver_sluggers.length > 0 && (
                <SectionCard title="Silver Sluggers" info={INFO.silverSluggers}>
                    <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,28rem),1fr))] gap-3">
                        {leagues.map(league => {
                            const winners = awards.silver_sluggers.filter(award => award.league === league);
                            return winners.length > 0 && (
                                <SilverSluggerField
                                    key={league}
                                    label={leagueLabel(league) ?? 'Lineup'}
                                    winners={winners}
                                    recordFor={coloredRecord}
                                    isLoading={links.isLoadingCards}
                                />
                            );
                        })}
                    </div>
                </SectionCard>
            )}

            <SimCardModal links={links} size="xl" />
        </div>
    );
}

/** A winner under what they won it for. The page's own team is tinted, as in the bracket. */
function Winner({ label, value, team, isHighlighted, children }: {
    label: string | null;
    value: string;
    team: ReactNode;
    isHighlighted: boolean;
    children: ReactNode;
}) {
    return (
        <div className={`flex flex-col gap-1.5 min-w-0 rounded-card ${isHighlighted ? '-m-1.5 p-1.5 bg-(--showdown-blue)/10' : ''}`}>
            <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 min-h-5">
                {label && <span className={`${CAPS_LABEL_CLASS} text-(--text-secondary)`}>{label}</span>}
                {team}
                <span className="ml-auto text-[12px] tabular-nums text-(--text-secondary)">{value}</span>
            </div>
            {/* Level with the cards beside it when a caption wraps */}
            <div className="mt-auto">{children}</div>
        </div>
    );
}

/** The winner's card, with the simulated season's stats on it. Just the name and stats when there's no card to show. */
function WinnerCard({ player, record, links }: { player: SimStatLine; record: CardDatabaseRecord | undefined; links: ReturnType<typeof useCardLinks> }) {
    if (!record) {
        if (links.isLoadingCard(player)) return <CardItemSkeleton className="max-w-full" />;
        return (
            <div className="flex flex-col gap-1 rounded-control border border-(--divider) px-3 py-2">
                <span className="text-[14px] font-semibold text-(--text-primary)">{player.name}</span>
                <span className="text-[12px] tabular-nums text-(--text-tertiary)">{buildSimStatHighlights(player).join(' · ')}</span>
            </div>
        );
    }
    return (
        <CardItemFromCardDatabaseRecord
            card={record}
            className={`cursor-pointer ${links.isFetching(record.card_id) ? 'opacity-50' : ''}`}
            onClick={() => links.open(record.card_id, record.source, player.stats)}
            statHighlightsOverride={buildSimStatHighlights(player)}
            awardListOverride={['SIM:']}
        />
    );
}

/** One league's Silver Sluggers at their positions, each with the OPS that won it. */
function SilverSluggerField({ label, winners, recordFor, isLoading }: {
    label: string;
    winners: AwardWinner[];
    recordFor: (player: SimStatLine) => CardDatabaseRecord | undefined;
    isLoading: boolean;
}) {
    const cardMap: Record<string, CardDatabaseRecord | null> = {};
    const badges: Record<string, CardItemStatBadge> = {};
    const stats: Record<string, Record<string, number>> = {};
    const names: Record<string, { name: string }> = {};
    for (const { player } of winners) {
        const record = recordFor(player);
        cardMap[player.id] = record ?? null;
        badges[player.id] = seasonBadge(player, record);
        stats[player.id] = player.stats;
        names[player.id] = { name: player.name };
    }
    const lineup: Lineup = {
        name: 'Silver Sluggers',
        index: 0,
        slots: winners
            .filter((award): award is AwardWinner & { position: string } => !!award.position)
            .map(({ player, position }): LineupSlot => ({
                card_id: player.id,
                card_source: (player.card_source ?? 'BOT') as CardSourceType,
                field_position: position,
                batting_order: 1,
            })),
    };
    return (
        <div className="w-full max-w-3xl mx-auto min-w-0 overflow-hidden rounded-card border border-(--divider)">
            <FieldView
                lineup={lineup}
                cardMap={cardMap}
                onSlotClick={() => {}}
                readOnly
                isLoadingCards={isLoading}
                // A league without a DH has no DH to award
                positions={FIELD_POSITIONS.filter(position => position !== 'DH' || winners.some(award => award.position === 'DH'))}
                headerLabel={label}
                showDefenseSummary={false}
                detailStat1Category="hr"
                statBadgeMap={badges}
                simStatsMap={stats}
                simStatsTooltip={SIM_STATS_TOOLTIP}
                notFoundLabels={names}
            />
        </div>
    );
}
