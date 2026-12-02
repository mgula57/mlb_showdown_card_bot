/**
 * @fileoverview The current update's "what changed" copy, per screen. Each screen's
 * `WhatsNewBanner` lists its features, and Home's one-time modal shows `WHATS_NEW_HOME`.
 * Replace the entries, bump the version and move `WHATS_NEW_UNTIL` with each update; dismissals are
 * stored per version, and nothing shows once the end date passes.
 */
import type { ComponentType } from 'react';
import {
    FaImage, FaArrowRightArrowLeft, FaChartColumn, FaPercent,
    FaLayerGroup,
} from 'react-icons/fa6';
import { FaGoogleDrive } from 'react-icons/fa';
import TwoWayIcon from '../cards/card_elements/TwoWayIcon';

export const WHATS_NEW_VERSION = '4.5.2';

/** The update's callouts stop showing at this moment (about a week after the release) */
export const WHATS_NEW_UNTIL = new Date('2026-12-08T00:00:00');

/** Home's modal: the update's headline and an example card, rendered in every set */
export const WHATS_NEW_HOME = {
    title: 'Two-Way Cards',
    description: 'Build one card that hits and pitches: both charts on one side. The new custom design works on every set.',
    image: {
        /** One render per set, e.g. two-way-ohtani-2026-classic.jpg */
        src: (set: string) => `/images/home/two-way-ohtani-2026-${set.toLowerCase()}.jpg`,
        alt: (setName: string) => `2026 Shohei Ohtani two-way card, ${setName} set`,
        width: 750,
        height: 1048,
    },
    cta: { label: 'Try it now', to: '/customs' },
};

export type WhatsNewFeature = { Icon: ComponentType<{ className?: string }>; text: string };

export type WhatsNewScreen = 'customs' | 'cards' | 'teams' | 'releases';

export const WHATS_NEW: Record<WhatsNewScreen, WhatsNewFeature[]> = {
    customs: [
        { Icon: TwoWayIcon, text: 'Two-way cards: search a two-way season (like 2026 Ohtani) and pick Two-Way' },
        { Icon: FaImage, text: 'Displays both hitting and pitching charts on one card' },
        { Icon: FaGoogleDrive, text: 'Images are auto blended, upload your own through Google Drive' },
        { Icon: FaLayerGroup, text: 'Available on all sets - 2000-2005, Classic and Expanded' },
    ],
    teams: [
        { Icon: TwoWayIcon, text: 'Draft a two-way card into multiple spots' },
        { Icon: FaPercent, text: 'New Two-Way Discount team setting: a points multiplier or a flat PT discount' },
    ],
    releases: [
        { Icon: TwoWayIcon, text: 'New Two-Way Players setting: one two-way card, or separate hitter and pitcher cards' },
    ],
    cards: [
        { Icon: TwoWayIcon, text: 'Two-way cards now show in search, next to the separate hitter and pitcher cards' },
        { Icon: FaArrowRightArrowLeft, text: 'Flip a card between HIT and PITCH, or swipe it on mobile' },
        { Icon: FaChartColumn, text: 'Card details switch between Hitting and Pitching for every chart and stat' },
    ],
};
