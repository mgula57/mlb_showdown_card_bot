/** The recap's slides. Each fills the deck in `RecapStory` and only shows data it was given. */
import type { ReactNode } from 'react';
import { FaStar } from 'react-icons/fa6';
import { Link } from 'react-router-dom';
import type { BuilderTypeKey, CommunityRecap, GmRecap, RecapImages, UserRecap } from '../../api/recap';
import { ERA_OPTIONS } from '../customs/eraOptions';
import { buttonClass } from '../shared/buttonStyles';
import { EmptyState } from '../shared/EmptyState';
import { Eyebrow } from '../shared/Eyebrow';
import { Heading } from '../shared/Heading';
import { Plate } from '../shared/Plate';
import { SetBadge } from '../shared/SetBadge';
import { SignInPrompt } from '../shared/SignInPrompt';
import { StatTile } from '../shared/StatTile';
import { CompareBars, MonthBars, RankBars, SetShareChart } from './RecapCharts';
import { BUILDER_TYPES, COMMUNITY_CARDS, count, formatDay, monthName, percent, percentLabel, RECAP_TITLE, RECAP_YEAR } from './recapContent';

type UserSlideProps = { recap: UserRecap; images: RecapImages };

function Slide({ eyebrow, title, children }: { eyebrow: string; title: ReactNode; children?: ReactNode }) {
    return (
        <div className="w-full flex flex-col items-center gap-5 text-center">
            <div className="flex flex-col items-center gap-3">
                <Eyebrow>{eyebrow}</Eyebrow>
                <Heading level="page" className="text-[40px]! sm:text-[52px]! text-balance wrap-anywhere">{title}</Heading>
            </div>
            {children}
        </div>
    );
}

function Note({ children }: { children: ReactNode }) {
    return <p className="text-sm text-(--text-secondary) text-balance">{children}</p>;
}

const cardImageUrl = (images: RecapImages, buildId: number | null) => (buildId === null ? undefined : images[buildId]?.url);

function CardImage({ src, name, className }: { src: string | undefined; name: string; className: string }) {
    if (!src) return null;
    return <img src={src} alt={`${name} card`} className={`w-auto h-auto object-contain rounded-trading-card ${className}`} />;
}

export function CoverSlide({ recap, images, username, community }: Partial<UserSlideProps> & { username: string | null; community: CommunityRecap }) {
    const fan = recap
        ? recap.featured_cards.filter(card => card.build_id !== null && images?.[card.build_id]).slice(0, 3).map(card => ({ name: card.name, src: images![card.build_id!].thumbnail_url }))
        : COMMUNITY_CARDS.map(({ player, src }) => ({ name: player, src }));
    return (
        <Slide eyebrow={(recap && username) || 'Year in review'} title={RECAP_TITLE}>
            {fan.length > 0 && (
                <div className="flex justify-center -space-x-16 py-3">
                    {fan.map((card, index) => (
                        <img
                            key={card.src}
                            src={card.src}
                            alt={`${card.name} card`}
                            className="w-36 sm:w-44 rounded-trading-card border-2 border-(--background-primary)"
                            style={{ transform: `rotate(${(index - (fan.length - 1) / 2) * 8}deg)` }}
                        />
                    ))}
                </div>
            )}
            {recap ? (
                <Note>Your custom card stats, after accounts went live on Showdown Bot this summer.</Note>
            ) : (
                <Note>The custom cards the community built through {formatDay(community.through)}.</Note>
            )}
        </Slide>
    );
}

export function TotalsSlide({ recap }: { recap: UserRecap }) {
    const { cards, builds, players, active_days, longest_streak } = recap.totals;
    return (
        <Slide eyebrow="Cards" title={count(cards, 'card')}>
            {recap.percentile !== null && recap.percentile >= 50 && <Note>{recap.percentile === 100 ? 'The most of any builder.' : `More than ${recap.percentile}% of other builders.`}</Note>}
            <div className="w-full grid grid-cols-2 sm:grid-cols-4 gap-2">
                <StatTile label="Builds" value={builds.toLocaleString()} />
                <StatTile label="Players" value={players.toLocaleString()} />
                <StatTile label="Active days" value={active_days} />
                <StatTile label="Best streak" value={count(longest_streak, 'day')} />
            </div>
            <MonthBars months={recap.months} />
            <Note>{monthName(recap.busiest_month)} was your busiest month.</Note>
        </Slide>
    );
}

export function TopPlayerSlide({ recap, images }: UserSlideProps) {
    const [top, ...others] = recap.top_players;
    return (
        <Slide eyebrow="Top player" title={top.name}>
            <CardImage src={cardImageUrl(images, top.build_id)} name={top.name} className="max-h-[38dvh] max-w-full" />
            <Note>
                Built {count(top.builds, 'time')} across {count(top.cards, 'card')}.
                {top.other_builders > 0 && ` ${count(top.other_builders, 'other builder')} picked them too.`}
            </Note>
            {others.length > 0 && (
                <RankBars peak={top.builds} rows={others.map((player, index) => ({ key: `${index}-${player.name}`, label: `${index + 2}. ${player.name}`, value: player.builds, display: count(player.builds, 'build') }))} />
            )}
        </Slide>
    );
}

export function SetsSlide({ recap, community }: { recap: UserRecap; community: CommunityRecap }) {
    const share = (sets: UserRecap['sets'], total: number, set: string) => percent(sets.find(entry => entry.set === set)?.builds ?? 0, total);
    const [top] = recap.sets;
    return (
        <Slide eyebrow="Top set" title={<SetBadge set={top.set} className="text-[56px]! sm:text-[72px]!" />}>
            <Note>{share(recap.sets, recap.totals.builds, top.set)}% of your builds. For the community, it was {share(community.sets, community.builds, top.set)}%.</Note>
            <CompareBars
                rows={community.sets.map(({ set }) => ({
                    key: set,
                    label: <SetBadge set={set} size="sm" />,
                    yours: share(recap.sets, recap.totals.builds, set),
                    community: share(community.sets, community.builds, set),
                }))}
            />
        </Slide>
    );
}

export function TeamsSlide({ recap }: { recap: UserRecap }) {
    const [topTeam] = recap.teams;
    const [topDecade] = recap.decades;
    return (
        <Slide eyebrow="Clubs and eras" title={[topTeam?.team, topDecade && `${topDecade.decade}s`].filter(Boolean).join(' / ')}>
            <div className="w-full grid sm:grid-cols-2 gap-6 text-left">
                {recap.teams.length > 0 && (
                    <div className="flex flex-col gap-3">
                        <Heading level="panel">Top clubs</Heading>
                        <RankBars rows={recap.teams.map(({ team, cards }) => ({ key: team, label: team, value: cards, display: count(cards, 'card') }))} />
                    </div>
                )}
                {recap.decades.length > 0 && (
                    <div className="flex flex-col gap-3">
                        <Heading level="panel">Top decades</Heading>
                        <RankBars rows={recap.decades.slice(0, 5).map(({ decade, cards }) => ({ key: String(decade), label: `${decade}s`, value: cards, display: count(cards, 'card') }))} />
                    </div>
                )}
            </div>
        </Slide>
    );
}

export function BestCardSlide({ recap, images }: UserSlideProps) {
    const card = recap.best_card!;
    return (
        <Slide eyebrow="Best card" title={`${card.points!.toLocaleString()} PT.`}>
            <CardImage src={cardImageUrl(images, card.build_id)} name={card.name} className="max-h-[48dvh] max-w-full" />
            <div className="flex flex-wrap items-center justify-center gap-2">
                <Heading level="panel" as="span">{card.name}</Heading>
                <Plate>{card.season}</Plate>
                <SetBadge set={card.set} />
            </div>
            {recap.tier === 'full' && recap.average_points !== null && <Note>Your cards averaged {recap.average_points} PT.</Note>}
        </Slide>
    );
}

export function BuilderTypeSlide({ recap }: { recap: UserRecap }) {
    const { key, value } = recap.builder_type!;
    return (
        <Slide eyebrow={key === 'all_rounder' ? "You're an" : "You're a"} title={BUILDER_TYPES[key].name}>
            <p className="text-lg text-balance">{BUILDER_TYPES[key].meaning}</p>
            <div className="flex flex-col items-center gap-2">
                <Eyebrow>Why you got it</Eyebrow>
                <Note>{BUILDER_TYPES[key].reason(value)}</Note>
            </div>
            <Note>There are {Object.keys(BUILDER_TYPES).length} builder types, based on the habits in the cards you built.</Note>
        </Slide>
    );
}

function GmTiles({ gm }: { gm: Pick<GmRecap, 'teams' | 'seasons' | 'averages'> }) {
    return (
        <div className="w-full grid grid-cols-2 sm:grid-cols-3 gap-2">
            <StatTile label="Teams built" value={gm.teams.toLocaleString()} />
            <StatTile label="Seasons played" value={gm.seasons.toLocaleString()} />
            {gm.averages && (
                <>
                    <StatTile label="Avg. wins" value={gm.averages.wins} />
                    <StatTile label="Avg. losses" value={gm.averages.losses} />
                    <StatTile label="Made playoffs" value={`${gm.averages.playoff_pct}%`} />
                    <StatTile label="Won World Series" value={`${gm.averages.champion_pct}%`} />
                </>
            )}
        </div>
    );
}

export function GmSlide({ gm, community }: { gm: GmRecap; community: CommunityRecap }) {
    const { best_season: best, averages } = gm;
    const typical = community.gm?.averages;
    const title = gm.championships ? count(gm.championships, 'title') : gm.seasons ? count(gm.seasons, 'season') : count(gm.teams, 'team');
    return (
        <Slide eyebrow="Front office" title={title}>
            {averages && <Note>From the seasons you simulated with your own teams.</Note>}
            {averages ? <GmTiles gm={gm} /> : <Note>Built in the Team Builder. Simulate a season to see how they'd do.</Note>}
            {best && (
                <div className="flex flex-col items-center gap-2">
                    <Eyebrow>Best season</Eyebrow>
                    <div className="flex flex-wrap items-center justify-center gap-2">
                        <Heading level="panel" as="span" className="wrap-anywhere">{best.team}</Heading>
                        <Plate>{best.year}</Plate>
                    </div>
                    <Note>{best.wins}-{best.losses}{best.is_champion && ', and won the World Series'}</Note>
                </div>
            )}
            {averages && typical && <Note>The average GM went {typical.wins}-{typical.losses} and won the World Series {typical.champion_pct}% of the time.</Note>}
        </Slide>
    );
}

export function CommunitySlide({ community }: { community: CommunityRecap }) {
    return (
        <Slide eyebrow="Builds" title={count(community.builds, 'build')}>
            <Note>Custom cards built on Showdown Bot through {formatDay(community.through)}, by month.</Note>
            <MonthBars months={community.months} />
        </Slide>
    );
}

/** Ties the starred player in the list to the note below it */
const QuirkStar = () => <FaStar aria-hidden className="inline size-3 -mt-1 text-(--showdown-red)" />;

export function CommunityPlayersSlide({ community }: { community: CommunityRecap }) {
    const [top] = community.top_players;
    const players = community.top_players.slice(0, 5);
    const superfanPick = players.find(player => player.superfan_builds);
    return (
        <Slide eyebrow="Top player" title={top.name}>
            <Note>Built {count(top.builds, 'time')} in {RECAP_YEAR}, more than any other player.</Note>
            <CardImage src={COMMUNITY_CARDS.find(({ player }) => player === top.name)?.src} name={top.name} className="max-h-[23dvh] max-w-full" />
            <RankBars rows={players.map((player, index) => ({ key: `${index}-${player.name}`, label: <>{index + 1}. {player.name}{player === superfanPick && <> <QuirkStar /></>}</>, value: player.builds, display: count(player.builds, 'build') }))} />
            {superfanPick && <Note><QuirkStar /> Fun quirk: one builder really loves {superfanPick.name}. {superfanPick.superfan_builds!.toLocaleString()} of those {superfanPick.builds.toLocaleString()} builds are theirs.</Note>}
        </Slide>
    );
}

export function CommunitySetsSlide({ community }: { community: CommunityRecap }) {
    const [top] = community.sets;
    const card = COMMUNITY_CARDS.find(({ set }) => set === top.set);
    return (
        <Slide eyebrow="Top set" title={<SetBadge set={top.set} className="text-[56px]! sm:text-[72px]!" />}>
            <Note>{percent(top.builds, community.builds)}% of all builds. Here's how the sets split each month.</Note>
            <SetShareChart
                months={community.months}
                sets={community.sets}
                aside={card && <CardImage src={card.src} name={`${card.season} ${card.player}`} className="max-h-[30dvh] max-w-[45%]" />}
            />
        </Slide>
    );
}

export function CommunityTeamsSlide({ community }: { community: CommunityRecap }) {
    const [top] = community.teams;
    return (
        <Slide eyebrow="Top club" title={top.team}>
            <Note>The {community.teams.length} most built clubs, by share of all builds.</Note>
            <RankBars rows={community.teams.map(({ team, builds }, index) => ({ key: team, label: `${index + 1}. ${team}`, value: builds, display: `${percentLabel(builds, community.builds)} · ${count(builds, 'build')}` }))} />
        </Slide>
    );
}

export function CommunityErasSlide({ community }: { community: CommunityRecap }) {
    const [top] = community.eras;
    const builds = (era: string) => community.eras.find(entry => entry.era === era)?.builds ?? 0;
    const topLabel = ERA_OPTIONS.find(({ value }) => value === top.era)?.label ?? top.era;
    return (
        <Slide eyebrow="Top era" title={topLabel.replace(/ \(.*\)$/, '')}>
            <Note>{percentLabel(top.builds, community.builds)} of all builds used this era.</Note>
            <RankBars rows={ERA_OPTIONS.map(({ value, label }) => ({ key: value, label, value: builds(value), display: percentLabel(builds(value), community.builds) }))} />
        </Slide>
    );
}

export function CommunityBuilderTypesSlide({ community }: { community: CommunityRecap }) {
    const types = (Object.keys(BUILDER_TYPES) as BuilderTypeKey[])
        .map(key => ({ key, users: community.builder_types[key] ?? 0 }))
        .sort((a, b) => b.users - a.users);
    const total = types.reduce((sum, { users }) => sum + users, 0);
    const [top] = types;
    return (
        <Slide eyebrow="Builder types" title={BUILDER_TYPES[top.key].name}>
            <Note>Share of signed-in builders with at least 3 cards.</Note>
            <RankBars rows={types.map(({ key, users }) => ({ key, label: BUILDER_TYPES[key].name, value: users, display: percentLabel(users, total), detail: BUILDER_TYPES[key].brief }))} />
        </Slide>
    );
}

export function CommunityGmSlide({ gm }: { gm: NonNullable<CommunityRecap['gm']> }) {
    return (
        <Slide eyebrow="Front office" title={count(gm.teams, 'team')}>
            <Note>{count(gm.gms, 'GM')} built teams or simulated seasons with them, winning {count(gm.championships, 'World Series title')}.</Note>
            <GmTiles gm={gm} />
            {gm.averages && <Note>Averages count every GM equally, however many seasons they played.</Note>}
        </Slide>
    );
}

/** The last slide for anyone without a recap of their own. */
export function NextStepSlide({ isSignedIn, hasTeams }: { isSignedIn: boolean; hasTeams: boolean }) {
    if (!isSignedIn) return <SignInPrompt title="See your own recap" message="Sign in to see the cards you built this year." />;
    return (
        <EmptyState title="Your turn." action={<Link to="/customs" className={buttonClass('primary')}>Build a card</Link>}>
            You didn't build a custom card while signed in this year, so there's no {hasTeams ? 'card recap to share' : 'recap of your own'} yet.
        </EmptyState>
    );
}
