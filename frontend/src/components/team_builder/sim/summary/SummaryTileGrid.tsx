import { useState, type ReactNode } from 'react';
import { FaArrowLeft, FaArrowRight, FaCompress, FaExpand, FaEyeSlash, FaPlus, FaTableCellsLarge } from 'react-icons/fa6';
import { buttonClass } from '../../../shared/buttonStyles';
import IconButton from '../../../shared/IconButton';
import { useTileLayout, type SeasonKind, type TileWidth } from './useTileLayout';

/** Full class strings per width in twelfths (Tailwind can't see classes assembled from a variable). A little under
 *  their share, then growing into it, so a row with a tile missing still fills the page. On a narrow screen the
 *  smallest sit in pairs and the rest take the full width. */
const WIDTH_CLASSES: Record<TileWidth, string> = {
    3: 'basis-[calc(50%-0.75rem)] lg:basis-[calc(25%-0.75rem)]',
    4: 'basis-full lg:basis-[calc(33.333%-0.75rem)]',
    5: 'basis-full lg:basis-[calc(41.666%-0.75rem)]',
    6: 'basis-full lg:basis-[calc(50%-0.75rem)]',
    7: 'basis-full lg:basis-[calc(58.333%-0.75rem)]',
    8: 'basis-full lg:basis-[calc(66.666%-0.75rem)]',
    12: 'basis-full',
};

export type SummaryTile = {
    id: string;
    /** What it's called while the tiles are being edited. */
    title: string;
    width: TileWidth;
    content: ReactNode;
    /** Left out until the viewer adds it. */
    startsHidden?: boolean;
};

type Props = {
    /** Each kind of season keeps its own layout. */
    kind: SeasonKind;
    /** Always first, and can't be moved or hidden. */
    lead: ReactNode;
    /** In their default order. */
    tiles: SummaryTile[];
};

/** A season summary's tiles, which the viewer can move, resize and hide. Tiles in a row stretch to the same height. */
export function SummaryTileGrid({ kind, lead, tiles }: Props) {
    const [isEditing, setIsEditing] = useState(false);
    const layout = useTileLayout(kind, tiles);
    const [draggedId, setDraggedId] = useState<string | null>(null);
    const [targetId, setTargetId] = useState<string | null>(null);

    return (
        <div className="flex flex-col gap-3">
            <div className="flex flex-wrap gap-3">
                <div className={`grid grow min-w-0 ${WIDTH_CLASSES[7]}`}>{lead}</div>
                {layout.shown.map((tile, i) => (
                    <div
                        key={tile.id}
                        draggable={isEditing}
                        onDragStart={isEditing ? () => setDraggedId(tile.id) : undefined}
                        onDragOver={isEditing ? event => { event.preventDefault(); setTargetId(tile.id); } : undefined}
                        onDrop={isEditing ? event => { event.preventDefault(); if (draggedId) layout.move(draggedId, tile.id); } : undefined}
                        onDragEnd={isEditing ? () => { setDraggedId(null); setTargetId(null); } : undefined}
                        className={`grid grow min-w-0 ${WIDTH_CLASSES[tile.width]} ${isEditing ? 'cursor-grab' : ''} ${draggedId === tile.id ? 'opacity-40' : ''}`}
                    >
                        {isEditing ? (
                            <div className={`flex flex-col justify-between gap-3 min-h-28 p-3 rounded-card border border-dashed bg-(--background-secondary) ${targetId === tile.id && draggedId !== tile.id ? 'border-(--showdown-blue) ring-1 ring-(--showdown-blue)' : 'border-(--rule-strong)'}`}>
                                <p className="text-[13px] font-bold text-(--text-primary)">{tile.title}</p>
                                <div className="flex flex-wrap gap-1">
                                    <IconButton icon={<FaArrowLeft />} label={`Move ${tile.title} earlier`} disabled={i === 0} onClick={() => layout.move(tile.id, layout.shown[i - 1].id)} />
                                    <IconButton icon={<FaArrowRight />} label={`Move ${tile.title} later`} disabled={i === layout.shown.length - 1} onClick={() => layout.move(tile.id, layout.shown[i + 1].id)} />
                                    <IconButton icon={<FaCompress />} label={`Make ${tile.title} narrower`} disabled={!layout.canResize(tile, -1)} onClick={() => layout.resize(tile, -1)} />
                                    <IconButton icon={<FaExpand />} label={`Make ${tile.title} wider`} disabled={!layout.canResize(tile, 1)} onClick={() => layout.resize(tile, 1)} />
                                    <IconButton icon={<FaEyeSlash />} label={`Hide ${tile.title}`} onClick={() => layout.setShown(tile.id, false)} />
                                </div>
                            </div>
                        ) : tile.content}
                    </div>
                ))}
            </div>

            {isEditing && layout.hidden.length > 0 && (
                <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[12px] text-(--text-tertiary)">Hidden</span>
                    {layout.hidden.map(tile => (
                        <button key={tile.id} type="button" onClick={() => layout.setShown(tile.id, true)} className={buttonClass('secondary', 'sm')}>
                            <FaPlus className="text-[10px]" /> {tile.title}
                        </button>
                    ))}
                </div>
            )}

            <div className="flex flex-wrap items-center justify-end gap-2">
                {isEditing && (
                    <>
                        <p className="flex-1 min-w-48 text-[12px] text-(--text-tertiary)">Drag tiles to move them. Saved on this device for every season of this kind.</p>
                        <button type="button" onClick={layout.reset} disabled={!layout.isChanged} className={buttonClass('ghost', 'sm')}>Reset</button>
                    </>
                )}
                <button type="button" onClick={() => setIsEditing(prev => !prev)} className={buttonClass(isEditing ? 'primary' : 'ghost', 'sm')}>
                    {isEditing ? 'Done' : <><FaTableCellsLarge className="text-[11px]" /> Edit tiles</>}
                </button>
            </div>
        </div>
    );
}
