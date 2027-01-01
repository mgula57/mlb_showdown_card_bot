import type { CSSProperties, ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { FaFlag, FaTrophy } from 'react-icons/fa6';
import { NEUTRAL_TEAM_COLOR, getReadableTextColor } from '../../functions/colors';
import { ordinal } from '../../functions/formatters';
import { Plate } from '../shared/Plate';
import type { Accolades } from './accolades';

/** More than this crowds out the team's name. */
const BANNERS_SHOWN = 4;
const SWALLOWTAIL = 'polygon(0 0, 100% 0, 100% 100%, 50% 84%, 0 100%)';

/** The banners a team has hung: gold for each title, its own color for each final it lost. The latest of each, titles first. */
export function AccoladeBanners({ accolades, color, className = '' }: { accolades: Accolades; color: string | null; className?: string }) {
    const fill = color ?? NEUTRAL_TEAM_COLOR;
    const banners = [
        ...[...accolades.titles].reverse().map(season => ({ season, isTitle: true })),
        ...[...accolades.finalsLost].reverse().map(season => ({ season, isTitle: false })),
    ];
    if (banners.length === 0) return null;
    const hidden = banners.length - BANNERS_SHOWN;
    return (
        <div className={`items-start gap-1.5 ${className}`}>
            {banners.slice(0, BANNERS_SHOWN).map(({ season, isTitle }) => (
                <Banner
                    key={season}
                    label={isTitle ? `Season ${season} champion` : `Lost the season ${season} final`}
                    className={isTitle ? 'bg-(--gold) text-(--field-ink)' : ''}
                    style={isTitle ? undefined : { backgroundColor: fill, color: getReadableTextColor(fill, 'white') }}
                >
                    {isTitle ? <FaTrophy className="text-[18px]" /> : <FaFlag className="text-[15px]" />}
                    <span className="font-display-upright text-[16px] leading-none tabular-nums">S{season}</span>
                </Banner>
            ))}
            {hidden > 0 && <span className="self-center text-[12px] font-semibold tabular-nums text-(--text-secondary)">+{hidden}</span>}
        </div>
    );
}

function Banner({ label, className, style, children }: { label: string; className: string; style?: CSSProperties; children: ReactNode }) {
    return (
        <div
            role="img"
            aria-label={label}
            title={label}
            className={`w-10 h-17 pt-2.5 flex flex-col items-center gap-1.5 ${className}`}
            style={{ ...style, clipPath: SWALLOWTAIL }}
        >
            {children}
        </div>
    );
}

const counted = (count: number, one: string) => `${count} ${one}${count === 1 ? '' : 's'}`;

/** The seasons a count is made of, for its tooltip: "Champion: season 1, 3". */
const inSeasons = (what: string, seasons: number[]) => `${what}: season ${seasons.join(', ')}`;

type AccoladePlatesProps = {
    accolades: Accolades;
    leagueId: string;
    /** On the title and final counts, e.g. to hide them where the banners show the same. */
    bannerCountClass?: string;
    /** Leaves out division titles and playoff trips, to fit one line of a tile. */
    isShort?: boolean;
};

/** A team's accolades as plates: titles and lost finals, its all-time place, then the rest. */
export function AccoladePlates({ accolades, leagueId, bannerCountClass = '', isShort = false }: AccoladePlatesProps) {
    const { titles, finalsLost, divisionTitles, playoffTrips, rank } = accolades;
    return (
        <>
            {titles.length > 0 && (
                <Plate size="sm" variant="custom" title={inSeasons('Champion', titles)} className={`bg-(--gold) text-(--field-ink) ${bannerCountClass}`}><FaTrophy /> {counted(titles.length, 'title')}</Plate>
            )}
            {finalsLost.length > 0 && (
                <Plate size="sm" title={inSeasons('Lost the final', finalsLost)} className={bannerCountClass}>{counted(finalsLost.length, 'final')} lost</Plate>
            )}
            <Link to={`/leagues/${leagueId}/history/standings`} title="All-time standings" className="flex hover:opacity-80">
                <Plate size="sm" variant="navy">{ordinal(rank)} all-time</Plate>
            </Link>
            {!isShort && divisionTitles > 0 && <Plate size="sm">{counted(divisionTitles, 'division title')}</Plate>}
            {!isShort && playoffTrips > 0 && <Plate size="sm">{counted(playoffTrips, 'playoff trip')}</Plate>}
        </>
    );
}
