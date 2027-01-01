import { useMemo } from 'react';
import type { AwardWinner, SeasonAwards, SeasonSimSummary, SimStatLine } from '../../../../api/sim';
import { SectionCard, type SectionAction } from '../SectionCard';
import type { SimManagers } from '../simStandings';
import { FactList } from './FactList';
import { PlayerStatTiles } from './PlayerStatTiles';
import { SimTeamTag } from './SimTeamTag';

const AWARD_LABELS: Record<AwardWinner['category'], string> = {
    MVP: 'MVP',
    CY_YOUNG: 'Cy Young',
    ROY: 'Rookie of the Year',
    SILVER_SLUGGER: 'Silver Slugger',
};

/** The rest are in the Awards tab. */
const MAX_SHOWN = 5;

const awardLabel = (award: AwardWinner) => [award.league, AWARD_LABELS[award.category]].filter(Boolean).join(' ');

/** The season awards a team's own players won, biggest first. */
export function AwardsTile({ awards, players, action }: { awards: SeasonAwards; players: SimStatLine[]; action?: SectionAction }) {
    const won = useMemo(() => {
        // By team too: a drafted player's own club can have him as well, on the same card
        const teamById = new Map(players.map(player => [player.id, player.team]));
        return [...awards.mvp, ...awards.cy_young, ...awards.rookie_of_year, ...awards.silver_sluggers]
            .filter(award => teamById.has(award.player.id) && teamById.get(award.player.id) === award.player.team);
    }, [awards, players]);

    return (
        <SectionCard title="Awards" count={won.length || undefined} action={won.length > 0 ? action : undefined}>
            {won.length > 0 ? (
                <FactList
                    facts={won.slice(0, MAX_SHOWN).map((award, i) => ({
                        key: String(i), label: award.player.name, value: award.value_label,
                        detail: `${awardLabel(award)}${award.position ? ` (${award.position})` : ''}`,
                    }))}
                />
            ) : (
                <p className="text-[13px] text-(--text-tertiary) py-2">No awards won.</p>
            )}
        </SectionCard>
    );
}

/** The season's big awards, whoever won them. */
export function AwardWinnersTile({ summary, awards, managers, action }: { summary: SeasonSimSummary; awards: SeasonAwards; managers?: SimManagers; action?: SectionAction }) {
    const winners = useMemo(() => [
        ...[...awards.mvp, ...awards.cy_young, ...awards.rookie_of_year].map(award => ({ player: award.player, label: awardLabel(award) })),
        ...(awards.series_mvps ?? []).filter(mvp => mvp.round === 'WS').map(mvp => ({ player: mvp.player, label: 'World Series MVP' })),
    ].map(({ player, label }) => ({
        player,
        caption: <>{label}{player.team && <span className="mt-1 flex"><SimTeamTag identities={summary.identities} teamKey={player.team} managers={managers} /></span>}</>,
    })), [awards, managers, summary.identities]);
    return (
        <SectionCard title="Award Winners" action={action}>
            <PlayerStatTiles entries={winners} />
        </SectionCard>
    );
}
