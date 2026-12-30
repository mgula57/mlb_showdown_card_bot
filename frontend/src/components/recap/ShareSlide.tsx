import { useEffect, useMemo, useRef, useState } from 'react';
import { FaArrowUpFromBracket, FaCheck, FaDownload, FaRegCopy } from 'react-icons/fa6';
import { track } from '../../analytics/track';
import type { CommunityRecap, RecapImages, UserRecap } from '../../api/recap';
import FormEnabler from '../customs/FormEnabler';
import { buttonClass } from '../shared/buttonStyles';
import { Heading } from '../shared/Heading';
import { InlineError } from '../shared/InlineError';
import { RetryableError } from '../shared/RetryableError';
import { builderTypeName, formatPeriod, RECAP_TITLE, RECAP_YEAR } from './recapContent';
import { RecapShareGraphic, type RecapShareData } from './RecapShareGraphic';
import { canCopyImage, canShareFile, copyImage, downloadFile, renderShareImage, SHARE_SIZE, shareFile, toDataUrl } from './shareImage';

const PREVIEW_WIDTH = 240;
const LOGO_URL = '/images/logos/logo-dark.png';

type ShareSlideProps = { recap: UserRecap; images: RecapImages; username: string | null; community: CommunityRecap };

/** Preview of the share graphic with its options. The PNG is rendered ahead of the tap, because
 *  Safari only opens the share sheet straight from one (see `shareImage.ts`). */
export function ShareSlide({ recap, images, username, community }: ShareSlideProps) {
    const cards = useMemo(() => recap.featured_cards.filter(card => card.build_id !== null && images[card.build_id]), [recap, images]);
    const [buildId, setBuildId] = useState<number | null>(cards[0]?.build_id ?? null);
    const [showName, setShowName] = useState(true);
    const [attempt, setAttempt] = useState(0);
    const [art, setArt] = useState<{ buildId: number | null; card: string | null; logo: string } | null>(null);
    const [file, setFile] = useState<File | null>(null);
    const [error, setError] = useState<'render' | 'share' | 'copy' | null>(null);
    const [copied, setCopied] = useState(false);
    const graphicRef = useRef<HTMLDivElement>(null);

    const data: RecapShareData = useMemo(() => ({
        title: RECAP_TITLE,
        username: showName ? username : null,
        period: formatPeriod(community.signed_in_since ?? recap.first_build_on, community.through),
        cards: recap.totals.cards,
        players: recap.totals.players,
        topPlayer: recap.top_players[0].name,
        topSet: recap.sets[0].set,
        topTeam: recap.teams[0]?.team ?? null,
        builderType: builderTypeName(recap),
    }), [recap, community, username, showName]);

    // Any change makes the current file stale until it's rendered again
    const change = (apply: () => void) => {
        setFile(null);
        setError(null);
        setCopied(false);
        apply();
    };

    useEffect(() => {
        let isCurrent = true;
        Promise.all([buildId === null ? null : toDataUrl(images[buildId].url), toDataUrl(LOGO_URL)])
            .then(([card, logo]) => { if (isCurrent) setArt({ buildId, card, logo }); })
            .catch(() => { if (isCurrent) setError('render'); });
        return () => { isCurrent = false; };
    }, [buildId, images, attempt]);

    const isArtReady = art?.buildId === buildId;
    useEffect(() => {
        const node = graphicRef.current;
        if (!isArtReady || !node) return;
        let isCurrent = true;
        renderShareImage(node)
            .then(blob => { if (isCurrent) setFile(new File([blob], `showdown-recap-${RECAP_YEAR}.png`, { type: 'image/png' })); })
            .catch(() => { if (isCurrent) setError('render'); });
        return () => { isCurrent = false; };
    }, [art, isArtReady, data]);

    const share = async () => {
        if (!file) return;
        setError(null);
        try {
            if (await shareFile(file)) track('recap_share', { method: 'share' });
        } catch {
            setError('share');
        }
    };

    const copy = async () => {
        if (!file) return;
        setError(null);
        try {
            await copyImage(file);
            setCopied(true);
            track('recap_share', { method: 'copy' });
        } catch {
            setError('copy');
        }
    };
    useEffect(() => {
        if (!copied) return;
        const timer = setTimeout(() => setCopied(false), 2000);
        return () => clearTimeout(timer);
    }, [copied]);

    const download = () => {
        if (!file) return;
        downloadFile(file);
        track('recap_share', { method: 'download' });
    };

    const scale = PREVIEW_WIDTH / SHARE_SIZE.width;
    const canShare = !!file && canShareFile(file);

    return (
        <div className="w-full flex flex-col items-center gap-4">
            <Heading level="page">Share your recap</Heading>
            <div className="w-full flex flex-col sm:flex-row items-center sm:items-start justify-center gap-5">
                <div className="shrink-0 overflow-hidden rounded-card border border-(--divider) bg-(--background-tertiary)" style={{ width: PREVIEW_WIDTH + 2, height: SHARE_SIZE.height * scale + 2 }}>
                    {art && (
                        <div style={{ transform: `scale(${scale})`, transformOrigin: 'top left', width: SHARE_SIZE.width }}>
                            <RecapShareGraphic ref={graphicRef} data={data} cardImage={art.card} logo={art.logo} />
                        </div>
                    )}
                </div>
                <div className="w-full sm:w-64 flex flex-col gap-4">
                    {cards.length > 1 && (
                        <div className="grid grid-cols-6 sm:grid-cols-4 gap-2">
                            {cards.map(card => (
                                <button
                                    key={card.build_id}
                                    type="button"
                                    aria-pressed={card.build_id === buildId}
                                    aria-label={`Feature ${card.season} ${card.name}, ${card.set} set`}
                                    onClick={() => { if (card.build_id !== buildId) change(() => setBuildId(card.build_id)); }}
                                    className={`rounded-control overflow-hidden cursor-pointer ring-2 ${card.build_id === buildId ? 'ring-(--showdown-blue)' : 'ring-transparent hover:ring-(--rule-strong)'}`}
                                >
                                    <img src={images[card.build_id!].thumbnail_url} alt="" loading="lazy" className="block w-full aspect-5/7 object-cover bg-(--background-tertiary)" />
                                </button>
                            ))}
                        </div>
                    )}
                    {username && <FormEnabler label="Show my username" isEnabled={showName} onChange={isEnabled => change(() => setShowName(!isEnabled))} />}
                    {/* First on phones, so sharing doesn't need a scroll */}
                    <div className="order-first sm:order-none flex flex-col gap-2">
                        {error === 'render' ? (
                            <RetryableError onRetry={() => change(() => { setArt(null); setAttempt(previous => previous + 1); })}>Couldn't create your image.</RetryableError>
                        ) : (
                            <div className="flex flex-wrap gap-2">
                                {canShare && <button type="button" onClick={share} className={buttonClass('primary', 'md', 'w-full')}><FaArrowUpFromBracket /> Share</button>}
                                {canCopyImage() && (
                                    <button type="button" disabled={!file} onClick={copy} className={buttonClass('secondary', 'md', 'flex-1')}>
                                        {copied ? <FaCheck /> : <FaRegCopy />} {copied ? 'Copied' : 'Copy'}
                                    </button>
                                )}
                                <button type="button" disabled={!file} onClick={download} className={buttonClass(canShare ? 'secondary' : 'primary', 'md', 'flex-1')}>
                                    <FaDownload /> {file ? 'Download' : 'Creating…'}
                                </button>
                            </div>
                        )}
                        {error === 'copy' && <InlineError>Couldn't copy the image. Download it instead.</InlineError>}
                        {error === 'share' && <InlineError>Couldn't open sharing. Download the image instead.</InlineError>}
                    </div>
                </div>
            </div>
        </div>
    );
}

export default ShareSlide;
