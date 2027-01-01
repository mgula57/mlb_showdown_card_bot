import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { fetchLeagueTeamPreviews, fetchLeagueTeamThumbnail, type LeagueTeamPreview } from '../api/leagues';
import { usePolling } from './usePolling';

/** Card images asked for at once. Each one that isn't made yet takes the server a few seconds of work. */
const MAX_CONCURRENT = 2;

type ThumbnailRequest = { key: string; teamId: string; cardId: string };
const thumbnailKey = (teamId: string, cardId: string) => `${teamId}:${cardId}`;

/**
 * Previews of a league's teams by team id, null while they load. `version` changes whenever the teams may have.
 * Call `loadImages` with a preview once its tile is on screen: cards without an image yet are rendered a couple at a
 * time and fill in as they finish. One that fails stays blank, as do all of them signed out.
 */
export function useLeagueTeamPreviews(token: string, leagueId: string, version: string) {
    const { data, refresh } = usePolling<LeagueTeamPreview[]>(() => fetchLeagueTeamPreviews(token, leagueId), null, [leagueId]);
    const [rendered, setRendered] = useState<Record<string, string>>({});

    // What's on screen stays there while the new previews load
    const loadedVersion = useRef(version);
    useEffect(() => {
        if (loadedVersion.current === version) return;
        loadedVersion.current = version;
        refresh();
    }, [version, refresh]);

    const tokenRef = useRef(token);
    useEffect(() => { tokenRef.current = token; }, [token]);
    const queue = useRef<ThumbnailRequest[]>([]);
    const asked = useRef(new Set<string>());
    const running = useRef(0);

    useEffect(() => () => {
        // Anything not started yet is dropped, and asked for again if this league comes back
        queue.current.forEach(({ key }) => asked.current.delete(key));
        queue.current = [];
    }, [leagueId]);

    const loadImages = useCallback((preview: LeagueTeamPreview) => {
        if (!tokenRef.current) return;
        const runNext = () => {
            const next = running.current < MAX_CONCURRENT ? queue.current.shift() : undefined;
            if (!next) return;
            running.current += 1;
            fetchLeagueTeamThumbnail(tokenRef.current, leagueId, next.teamId, next.cardId)
                .then(({ thumbnail_path }) => setRendered(current => ({ ...current, [next.key]: thumbnail_path })))
                .catch(err => console.error("Couldn't load a card image:", err))
                .finally(() => {
                    running.current -= 1;
                    runNext();
                });
            runNext();
        };
        for (const card of preview.top_cards) {
            const key = thumbnailKey(preview.team_id, card.card_id);
            if (!preview.is_full || card.thumbnail_path || asked.current.has(key)) continue;
            asked.current.add(key);
            queue.current.push({ key, teamId: preview.team_id, cardId: card.card_id });
        }
        runNext();
    }, [leagueId]);

    const previews = useMemo(() => data && new Map(data.map(preview => [preview.team_id, {
        ...preview,
        top_cards: preview.top_cards.map(card => ({ ...card, thumbnail_path: card.thumbnail_path ?? rendered[thumbnailKey(preview.team_id, card.card_id)] ?? null })),
    }])), [data, rendered]);
    return { previews, loadImages };
}
