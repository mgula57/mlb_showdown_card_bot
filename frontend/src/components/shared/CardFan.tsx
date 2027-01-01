import type { CSSProperties } from 'react';
import { cardImagePublicUrl } from '../../api/supabase';
import { BorderCroppedImage } from '../cards/BorderCroppedImage';
import { FAN_HOVER, FAN_LAYOUTS, fanTransform, hoveredPlacement } from './fanLayout';

export type FanCard = {
    /** Path in the `card_images` bucket. Null for one without an image yet, which shows a blank card. */
    thumbnail_path: string | null;
    name: string | null;
    /** Tells the cards apart. Needed when any has no image. */
    key?: string;
};

type CardFanProps = {
    images: FanCard[];
    /** Border color of a blank card. */
    blankColor?: string;
};

/** Up to 3 rendered card images fanned across a `relative` box like a hand of cards, opening a little
 *  further when a `group` ancestor is hovered or carries `data-fanned` (for taps on touch screens). */
export function CardFan({ images, blankColor }: CardFanProps) {
    const shown = images.slice(0, 3);
    return (
        <>
            {shown.map((image, i) => (
                <FannedCard key={image.key ?? image.thumbnail_path ?? i} image={image} index={i} cardCount={shown.length} blankColor={blankColor} />
            ))}
        </>
    );
}

/** One card in the fan. Rest/hover transforms are passed as CSS variables so the tile's hover
 *  (`group-hover`, only on devices that hover) or a `data-fanned` group can animate between them;
 *  not with reduced motion. */
function FannedCard({ image, index, cardCount, blankColor }: { image: FanCard; index: number; cardCount: number; blankColor?: string }) {
    const placement = FAN_LAYOUTS[cardCount][index];
    const style = {
        zIndex: cardCount - index,
        '--fan-rest': fanTransform(placement),
        '--fan-hover': fanTransform(hoveredPlacement(placement, cardCount), FAN_HOVER.scale),
        transitionDelay: `${index * FAN_HOVER.staggerMs}ms`,
    } as CSSProperties;
    return (
        <div
            className="
                absolute left-1/2 top-[10%] w-[48%] aspect-5/7 overflow-hidden rounded-card select-none drop-shadow-[0_2px_0_rgb(0_0_0/0.25)]
                transform-(--fan-rest) transition-transform duration-300 ease-out motion-reduce:transition-none
                [@media(hover:hover)]:motion-safe:group-hover:transform-(--fan-hover)
                motion-safe:group-data-fanned:transform-(--fan-hover)
            "
            style={style}
        >
            {image.thumbnail_path ? (
                <BorderCroppedImage
                    src={cardImagePublicUrl(image.thumbnail_path)}
                    alt={image.name ?? ''}
                    loading="lazy"
                    draggable={false}
                    className="w-full h-full object-cover"
                />
            ) : (
                <div aria-hidden className="h-full p-1 rounded-card border border-(--rule-strong) bg-(--background-secondary)">
                    <div className="h-full rounded-plate border-2 border-(--divider) bg-pinstripe" style={blankColor ? { borderColor: blankColor } : undefined} />
                </div>
            )}
        </div>
    );
}
