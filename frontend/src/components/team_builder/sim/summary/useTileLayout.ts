import { useMemo, useState } from 'react';

/** The kinds of season that each keep their own layout. */
export type SeasonKind = 'team' | 'mlb' | 'challenge' | 'league';

/** A tile's share of a wide screen's row, in twelfths. */
export type TileWidth = 3 | 4 | 5 | 6 | 7 | 8 | 12;

/** The widths a viewer steps through. The ones in between are only defaults. */
const WIDTH_STEPS: TileWidth[] = [3, 4, 6, 8, 12];

/** Only what the viewer changed, by tile id. A season without one of these tiles leaves its entry alone. */
type SavedLayout = { order?: string[]; shown?: Record<string, boolean>; widths?: Record<string, TileWidth> };

type Tile = { id: string; width: TileWidth; startsHidden?: boolean };

const storageKey = (kind: SeasonKind) => `seasonSummary.tiles.${kind}`;

function readLayout(kind: SeasonKind): SavedLayout {
    try {
        const saved: unknown = JSON.parse(localStorage.getItem(storageKey(kind)) ?? '{}');
        return saved && typeof saved === 'object' ? saved as SavedLayout : {};
    } catch {
        return {};
    }
}

function storeLayout(kind: SeasonKind, layout: SavedLayout) {
    try { localStorage.setItem(storageKey(kind), JSON.stringify(layout)); } catch { /* storage unavailable */ }
}

/** The saved order with any tile it doesn't know put after the one it follows by default. */
function fullOrder(saved: string[] | undefined, tiles: Tile[]): string[] {
    const order = [...(saved ?? [])];
    tiles.forEach(({ id }, i) => {
        if (order.includes(id)) return;
        order.splice(i === 0 ? 0 : order.indexOf(tiles[i - 1].id) + 1, 0, id);
    });
    return order;
}

function nextWidth(width: TileWidth, step: 1 | -1): TileWidth | undefined {
    return step === 1 ? WIDTH_STEPS.find(other => other > width) : WIDTH_STEPS.filter(other => other < width).pop();
}

/** How the viewer arranged a kind of season's tiles, remembered on this device. */
export function useTileLayout<T extends Tile>(kind: SeasonKind, tiles: T[]) {
    const [saved, setSaved] = useState(() => readLayout(kind));
    const update = (next: SavedLayout) => {
        setSaved(next);
        storeLayout(kind, next);
    };

    const order = useMemo(() => fullOrder(saved.order, tiles), [saved.order, tiles]);
    const arranged = useMemo(() => {
        const sorted = [...tiles].sort((a, b) => order.indexOf(a.id) - order.indexOf(b.id));
        return sorted.map(tile => ({ ...tile, width: saved.widths?.[tile.id] ?? tile.width }));
    }, [tiles, order, saved.widths]);
    const isShown = (tile: T) => saved.shown?.[tile.id] ?? !tile.startsHidden;

    return {
        shown: arranged.filter(isShown),
        hidden: arranged.filter(tile => !isShown(tile)),
        isChanged: Object.keys(saved).length > 0,
        /** Puts a tile in another's place, pushing that one along. */
        move: (id: string, targetId: string) => {
            const target = order.indexOf(targetId);
            const next = order.filter(other => other !== id);
            next.splice(target, 0, id);
            update({ ...saved, order: next });
        },
        canResize: (tile: T, step: 1 | -1) => nextWidth(tile.width, step) !== undefined,
        resize: (tile: T, step: 1 | -1) => {
            const width = nextWidth(tile.width, step);
            if (width) update({ ...saved, widths: { ...saved.widths, [tile.id]: width } });
        },
        setShown: (id: string, shown: boolean) => update({ ...saved, shown: { ...saved.shown, [id]: shown } }),
        reset: () => update({}),
    };
}
