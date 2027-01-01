import type { ReactNode } from 'react';
import { getContrastTextColor } from '../../functions/colors';
import { FitText } from '../shared/FitText';

/** The ballpark behind a team's tile (see DESIGN.md, "Team-color fields"): faded field art under a
 *  team-color wash, darkening toward the bottom. Fills a `relative overflow-hidden` box that has the team's color. */
export function TeamFieldBackdrop({ primary }: { primary: string }) {
    return (
        <>
            <img
                src="/images/teams/Field.png"
                className="absolute -translate-y-25 w-full h-full object-cover object-top select-none pointer-events-none opacity-30"
                alt=""
                aria-hidden
                draggable={false}
                loading="lazy"
            />
            {/* design-ok-start: readability scrims over the field photo, not decoration */}
            <div
                aria-hidden
                className="absolute inset-0 pointer-events-none"
                style={{ background: `linear-gradient(to bottom, color-mix(in srgb, ${primary} 30%, transparent) 0%, color-mix(in srgb, ${primary} 15%, transparent) 55%, transparent 75%)` }}
            />
            <div
                aria-hidden
                className="absolute inset-0 pointer-events-none"
                style={{ background: 'linear-gradient(to top, rgb(0 0 0 / 0.92) 0%, rgb(0 0 0 / 0.7) 35%, transparent 60%)' }}
            />
            {/* design-ok-end */}
        </>
    );
}

type TeamFieldNameProps = {
    abbreviation: string;
    name: string;
    primary: string;
    logoUrl?: string | null;
    /** Sits after the abbreviation. */
    trailing?: ReactNode;
};

/** A team's logo and big outlined abbreviation over its name, on its own color. */
export function TeamFieldName({ abbreviation, name, primary, logoUrl, trailing }: TeamFieldNameProps) {
    return (
        <>
            <div className="flex items-end gap-1.5 min-w-0">
                {logoUrl && (
                    <img
                        src={logoUrl}
                        alt=""
                        loading="lazy"
                        className="self-center w-7 h-7 rounded-[3px] object-cover shrink-0 ring-1 ring-white/20"
                    />
                )}
                <FitText minScale={0.45} className="font-display text-[44px] leading-[0.88] text-white text-outline-double">
                    {abbreviation}
                </FitText>
                {trailing}
            </div>
            <FitText minScale={0.75} className="font-display text-[11px] uppercase tracking-[0.2em] mt-1 opacity-90" style={{ color: getContrastTextColor(primary) }}>
                {name}
            </FitText>
        </>
    );
}
