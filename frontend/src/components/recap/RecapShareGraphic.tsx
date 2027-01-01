import type { ReactNode, Ref } from 'react';
import { SetBadge } from '../shared/SetBadge';
import { SHARE_SIZE } from './shareImage';

export type RecapShareData = {
    title: string;
    /** Null when the user hides their name */
    username: string | null;
    /** What the numbers cover, e.g. "June 15 to December 31" */
    period: string;
    cards: number;
    players: number;
    topPlayer: string;
    topSet: string;
    topTeam: string | null;
    /** Null for users with too few cards to have one */
    builderType: string | null;
};

type RecapShareGraphicProps = {
    data: RecapShareData;
    /** Images as data URLs (see `toDataUrl`), so the capture never waits on the network */
    cardImage: string | null;
    logo: string;
    ref?: Ref<HTMLDivElement>;
};

function Stat({ label, children }: { label: string; children: ReactNode }) {
    return (
        <div className="flex flex-col gap-3.5 min-w-0">
            <span className="text-[24px] leading-none font-semibold uppercase tracking-[0.08em] text-(--text-tertiary)">{label}</span>
            <span className="font-display-upright text-[58px] leading-none tabular-nums wrap-break-word">{children}</span>
        </div>
    );
}

/**
 * The recap's share image, laid out at its real export size: scale it down with a transform on a
 * parent, never on this element, which is what gets captured. Always dark, whatever the site theme.
 * `--spacing` is pinned to px so a larger browser font size cannot change the layout.
 */
export function RecapShareGraphic({ data, cardImage, logo, ref }: RecapShareGraphicProps) {
    const stats = (
        <>
            <Stat label="Cards built">{data.cards.toLocaleString()}</Stat>
            <Stat label="Players">{data.players.toLocaleString()}</Stat>
            <Stat label="Top player">{data.topPlayer}</Stat>
            {/* No outline: Safari leaves text shadows and strokes out of the captured image */}
            <Stat label="Top set"><SetBadge set={data.topSet} className="text-[58px]! pl-0! text-shadow-none!" /></Stat>
            {data.topTeam && <Stat label="Top team">{data.topTeam}</Stat>}
            {data.builderType && <Stat label="Builder type">{data.builderType}</Stat>}
        </>
    );
    const card = cardImage && <img src={cardImage} alt="" data-share-card className="block h-auto shrink-0 w-130" />;

    return (
        <div
            ref={ref}
            style={SHARE_SIZE}
            className="dark [--spacing:4px] bg-(--background-primary) bg-pinstripe text-white flex flex-col justify-between overflow-hidden p-17.5"
        >
            <div className="flex flex-col gap-5">
                <img src={logo} alt="" className="block w-70 h-auto self-start mb-3" />
                <span className="font-display uppercase text-[88px] leading-none whitespace-nowrap">{data.title}</span>
                <div className="flex items-baseline gap-5 text-[30px] leading-[1.2] whitespace-nowrap">
                    {data.username && <span className="font-semibold truncate min-w-0">{data.username}</span>}
                    <span className="shrink-0 text-(--text-tertiary)">{data.period}</span>
                </div>
            </div>

            <div className="flex items-center gap-15">
                {card}
                <div className="flex flex-col gap-10.5 min-w-0">{stats}</div>
            </div>

            <span className="text-[30px] leading-none font-semibold">showdownbot.com</span>
        </div>
    );
}

export default RecapShareGraphic;
