import { useMemo } from 'react';
import type { CardDatabaseRecord } from '../../api/card_db/cardDatabase';
import type { ShowdownBotCardAPIResponse } from '../../api/showdownBotCard';
import { CardSource } from '../../types/cardSource';
import type { CardReleaseSource } from './card_detail/ReleaseSourceBadge';
import type { CardStyleOverrides } from './cardStyleOverrides';

/** What `CardDetail` needs to open a release card as its edition has it: the edition's own image, and a link to the card in
 *  the Release Builder (`id` is the release card's own id). Empty for other cards. */
export function useReleaseCardDetail(card: CardDatabaseRecord | null | undefined): { styleOverrides?: CardStyleOverrides; releaseSource?: CardReleaseSource | null } {
    return useMemo(() => ({
        styleOverrides: card?.release_image_path ? { storagePath: card.release_image_path } : undefined,
        releaseSource: card?.release_id && card.release_edition_slug && card.release_name && card.release_edition_name && !card.release_is_retired ? {
            releaseName: card.release_name,
            editionName: card.release_edition_name,
            path: `/release-builder/${card.release_id}/${card.release_edition_slug}/${card.id}`,
        } : null,
    }), [card]);
}

/** The same, for a roster slot's card, which opens by id unless it's a release's: that one comes with its own data, since
 *  the card behind it can be priced or styled differently. */
export function useRosterCardDetail(card: CardDatabaseRecord | null | undefined) {
    const release = useReleaseCardDetail(card);
    const showdownBotCardData = useMemo(
        () => (card?.source === CardSource.RELEASE && card.card_data ? { card: card.card_data } as ShowdownBotCardAPIResponse : undefined),
        [card],
    );
    return { cardId: card?.card_id, showdownBotCardData, ...release };
}
