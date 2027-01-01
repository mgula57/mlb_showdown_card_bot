import { useMemo, useState } from 'react';
import { fetchLeagueCardImage, type LeaguePlayer } from '../../../api/leagues';
import type { SimStatLine } from '../../../api/sim';
import { cardImagePublicUrl } from '../../../api/supabase';
import { usePolling } from '../../../hooks/usePolling';
import { BorderCroppedImage } from '../../cards/BorderCroppedImage';
import { CardDetail } from '../../cards/CardDetail';
import { Modal } from '../../shared/Modal';
import { useCardLinks } from '../../team_builder/sim/useCardLinks';
import { playerCardName } from './reportLabels';

type Props = { card: LeaguePlayer; leagueId: string; token: string };

/** A league card's rendered image, rendering it first if nobody has yet (signed-out visitors are asked to sign in
 *  for that). Opens the card in full. */
export function LeagueCardImage({ card, leagueId, token }: Props) {
    const { card_id: cardId, image_path: imagePath } = card;
    const { data: storagePath, error } = usePolling<string>(
        () => (imagePath ? Promise.resolve(imagePath) : fetchLeagueCardImage(token, leagueId, cardId).then(image => image.storage_path)),
        null, [leagueId, cardId, imagePath],
    );
    const [isLoaded, setIsLoaded] = useState(false);
    const [isBroken, setIsBroken] = useState(false);
    const hasFailed = !!error || isBroken;

    const rows = useMemo<SimStatLine[]>(() => [{
        id: cardId, name: card.name, team: card.card_team, points: card.points, command: card.command,
        player_type: card.player_type, stats: {}, card_source: card.card_source,
    }], [cardId, card]);
    const { recordFor, selected, open, close, isFetching } = useCardLinks(rows, true);
    const record = recordFor(rows[0]);
    const name = playerCardName(card);

    return (
        <>
            <button
                type="button"
                disabled={!record}
                onClick={() => record && open(record.card_id, record.source)}
                aria-label={`Open ${name}`}
                className={`relative block aspect-5/7 w-full overflow-hidden rounded-trading-card border border-(--divider) bg-(--background-tertiary) transition-colors ${record ? 'cursor-pointer hover:border-(--rule-strong)' : ''} ${record && isFetching(record.card_id) ? 'opacity-60' : ''}`}
            >
                {!isLoaded && !hasFailed && <span aria-hidden className="absolute inset-0 animate-pulse bg-(--background-secondary)" />}
                {hasFailed && <span className="absolute inset-0 flex items-center justify-center p-4 text-[12px] text-(--text-tertiary)">{error && !token ? "Sign in to see this card's image." : "Couldn't load the card's image."}</span>}
                {storagePath && !hasFailed && (
                    <BorderCroppedImage
                        src={cardImagePublicUrl(storagePath)} alt={name} onLoad={() => setIsLoaded(true)} onError={() => setIsBroken(true)}
                        className="absolute inset-0 h-full w-full object-cover"
                    />
                )}
            </button>
            <div className={selected ? '' : 'hidden pointer-events-none'}>
                <Modal onClose={close} isVisible={!!selected}>
                    <CardDetail
                        showdownBotCardData={selected} hideTrendGraphs={true} context="sim_result" parent="sim_result"
                        styleOverrides={storagePath ? { storagePath } : undefined} isImagePending={!storagePath && !hasFailed}
                    />
                </Modal>
            </div>
        </>
    );
}
