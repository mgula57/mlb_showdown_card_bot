import { useEffect, useMemo, useRef, useState, type MouseEvent, type ReactNode } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { FaChevronLeft, FaChevronRight, FaUser, FaUsers, FaXmark } from 'react-icons/fa6';
import { track } from '../../analytics/track';
import type { CommunityRecap, GmRecap, RecapImages, UserRecap } from '../../api/recap';
import { buttonClass } from '../shared/buttonStyles';
import { CAPS_LABEL_CLASS } from '../shared/fieldStyles';
import IconButton from '../shared/IconButton';
import { PinstripeBackdrop } from '../shared/PinstripeBackdrop';
import { BestCardSlide, BuilderTypeSlide, CommunityBuilderTypesSlide, CommunityErasSlide, CommunityGmSlide, CommunityPlayersSlide, CommunitySetsSlide, CommunitySlide, CommunityTeamsSlide, CoverSlide, GmSlide, NextStepSlide, SetsSlide, TeamsSlide, TopPlayerSlide, TotalsSlide } from './RecapSlides';
import { ShareSlide } from './ShareSlide';

type RecapStoryProps = {
    community: CommunityRecap;
    /** Null when signed out, or when the user built nothing */
    recap: UserRecap | null;
    /** Null when signed out, or when the user built no teams and played no seasons with one */
    gm: GmRecap | null;
    images: RecapImages;
    username: string | null;
    isSignedIn: boolean;
    /** False while another page is showing, so arrow keys there don't move the deck */
    isActive: boolean;
};

/** Whose numbers a slide shows: the bars on top and in its charts take its color, and the label under them names it */
const SECTIONS = {
    user: { label: 'You', icon: <FaUser />, textClass: 'text-(--showdown-blue)', accentClass: '[--recap-accent:var(--showdown-blue)]', barClass: 'bg-(--showdown-blue)', upcomingBarClass: 'bg-(--showdown-blue)/30' },
    community: { label: 'Community', icon: <FaUsers />, textClass: 'text-(--showdown-red)', accentClass: '[--recap-accent:var(--showdown-red)]', barClass: 'bg-(--showdown-red)', upcomingBarClass: 'bg-(--showdown-red)/30' },
};

type SlideEntry = { key: string; section: keyof typeof SECTIONS; label: string; content: ReactNode };

function buildSlides({ community, recap, gm, images, username, isSignedIn }: Omit<RecapStoryProps, 'isActive'>): SlideEntry[] {
    const isFull = recap?.tier === 'full';
    const slides: (SlideEntry | false | null | undefined)[] = [
        { key: 'cover', section: recap ? 'user' : 'community', label: 'Cover', content: <CoverSlide recap={recap ?? undefined} images={images} username={username} community={community} /> },
        recap && { key: 'totals', section: 'user', label: 'Your cards', content: <TotalsSlide recap={recap} /> },
        recap && isFull && { key: 'player', section: 'user', label: 'Your player', content: <TopPlayerSlide recap={recap} images={images} /> },
        recap && isFull && { key: 'sets', section: 'user', label: 'Your set', content: <SetsSlide recap={recap} community={community} /> },
        recap && isFull && (recap.teams.length > 0 || recap.decades.length > 0) && { key: 'teams', section: 'user', label: 'Your clubs and eras', content: <TeamsSlide recap={recap} /> },
        recap?.best_card && { key: 'best', section: 'user', label: 'Your best card', content: <BestCardSlide recap={recap} images={images} /> },
        recap?.builder_type && { key: 'type', section: 'user', label: 'Your builder type', content: <BuilderTypeSlide recap={recap} /> },
        gm && { key: 'gm', section: 'user', label: 'Your front office', content: <GmSlide gm={gm} community={community} /> },
        { key: 'community', section: 'community', label: "Community builds", content: <CommunitySlide community={community} /> },
        community.top_players.length > 0 && { key: 'community-players', section: 'community', label: "Community top player", content: <CommunityPlayersSlide community={community} /> },
        { key: 'community-sets', section: 'community', label: "Community top set", content: <CommunitySetsSlide community={community} /> },
        community.teams.length > 0 && { key: 'community-teams', section: 'community', label: "Community top club", content: <CommunityTeamsSlide community={community} /> },
        community.eras.length > 0 && { key: 'community-eras', section: 'community', label: "Community top era", content: <CommunityErasSlide community={community} /> },
        Object.keys(community.builder_types).length > 0 && { key: 'community-types', section: 'community', label: 'Community builder types', content: <CommunityBuilderTypesSlide community={community} /> },
        community.gm && { key: 'community-gm', section: 'community', label: "Community front office", content: <CommunityGmSlide gm={community.gm} /> },
        recap
            ? { key: 'share', section: 'user', label: 'Share', content: <ShareSlide recap={recap} images={images} username={username} community={community} /> }
            : { key: 'next', section: 'user', label: 'Your recap', content: <NextStepSlide isSignedIn={isSignedIn} hasTeams={!!gm} /> },
    ];
    return slides.filter((slide): slide is SlideEntry => !!slide);
}

/** The recap deck: tap the sides, use the buttons or arrow keys, or jump with the bars on top. */
export function RecapStory({ isActive, ...props }: RecapStoryProps) {
    const { community, recap, gm, images, username, isSignedIn } = props;
    const slides = useMemo(
        () => buildSlides({ community, recap, gm, images, username, isSignedIn }),
        [community, recap, gm, images, username, isSignedIn],
    );
    const [index, setIndex] = useState(0);
    const current = Math.min(index, slides.length - 1);
    const section = SECTIONS[slides[current].section];
    const isLast = current === slides.length - 1;

    const navigate = useNavigate();
    const location = useLocation();
    const fromHome = !!(location.state as { fromHome?: boolean } | null)?.fromHome;
    const audience = recap?.tier ?? (isSignedIn ? 'no_cards' : 'signed_out');
    const tracked = useRef({ view: false, complete: false });
    useEffect(() => {
        if (tracked.current.view) return;
        tracked.current.view = true;
        track('recap_view', { audience, from_home: fromHome });
    }, [audience, fromHome]);
    useEffect(() => {
        if (!isLast || tracked.current.complete) return;
        tracked.current.complete = true;
        track('recap_complete');
    }, [isLast]);

    const go = (step: number) => setIndex(Math.max(0, Math.min(current + step, slides.length - 1)));

    useEffect(() => {
        if (!isActive) return;
        const onKeyDown = (event: KeyboardEvent) => {
            const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
            const isInControl = event.target instanceof Element && event.target.closest('input, textarea, select, [role="dialog"]');
            if (!step || isInControl || event.metaKey || event.ctrlKey || event.altKey) return;
            setIndex(previous => Math.max(0, Math.min(previous + step, slides.length - 1)));
        };
        window.addEventListener('keydown', onKeyDown);
        return () => window.removeEventListener('keydown', onKeyDown);
    }, [isActive, slides.length]);

    const handleTap = (event: MouseEvent<HTMLDivElement>) => {
        // The last slide has controls of its own, so a near miss shouldn't leave it. Taps on a chart read it
        if (isLast || (event.target as Element).closest('button, a, input, [data-chart]')) return;
        const { left, width } = event.currentTarget.getBoundingClientRect();
        const position = (event.clientX - left) / width;
        if (position < 0.3) go(-1);
        else if (position > 0.7) go(1);
    };

    return (
        <section aria-label="Yearly recap" className="relative isolate h-[calc(100dvh-2.5rem)] flex flex-col text-(--text-primary)">
            <PinstripeBackdrop heightClass="h-full" />
            <div className="w-full max-w-xl mx-auto flex items-center gap-3 px-4 pt-1">
                <div className="flex-1 min-w-0">
                    <nav aria-label="Slides" className="flex gap-1">
                        {slides.map((slide, position) => (
                            <button
                                key={slide.key}
                                type="button"
                                aria-label={slide.label}
                                aria-current={position === current ? 'step' : undefined}
                                onClick={() => setIndex(position)}
                                className="flex-1 py-2 cursor-pointer"
                            >
                                <span className={`block h-1 rounded-plate ${SECTIONS[slide.section][position <= current ? 'barClass' : 'upcomingBarClass']}`} />
                            </button>
                        ))}
                    </nav>
                    <p className={`${CAPS_LABEL_CLASS} ${section.textClass} flex items-center gap-1.5 leading-none`}>{section.icon} {section.label}</p>
                </div>
                <IconButton icon={<FaXmark className="text-[16px]" />} label="Exit recap" onClick={() => navigate('/')} />
            </div>
            <div key={slides[current].key} onClick={handleTap} className={`flex-1 min-h-0 overflow-y-auto ${section.accentClass}`}>
                <div className="min-h-full max-w-xl mx-auto px-5 py-4 flex flex-col items-center justify-center fade-in">
                    {slides[current].content}
                </div>
            </div>
            <div className="w-full max-w-xl mx-auto flex justify-between gap-2 px-4 pt-2 pb-[max(1rem,env(safe-area-inset-bottom))]">
                <button type="button" onClick={() => go(-1)} disabled={current === 0} className={buttonClass('secondary')}><FaChevronLeft /> Back</button>
                {isLast
                    ? <button type="button" onClick={() => setIndex(0)} className={buttonClass('secondary')}>Start over</button>
                    : <button type="button" onClick={() => go(1)} className={buttonClass('primary')}>Next <FaChevronRight /></button>}
            </div>
        </section>
    );
}

export default RecapStory;
