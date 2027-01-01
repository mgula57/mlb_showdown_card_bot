import type { ReactNode } from 'react';
import type { LeagueSeason, LeagueState } from '../../api/leagues';
import { currentRound, postseasonProgress } from '../team_builder/sim/postseasonProgress';
import { PostseasonOutPlate } from '../team_builder/sim/PostseasonOutPlate';
import { Heading } from '../shared/Heading';
import { CAPS_LABEL_CLASS } from '../shared/fieldStyles';
import { PostseasonRounds } from './season/PostseasonRounds';
import { SeasonChampion } from './season/SeasonChampion';
import { gamesPlayed, teamPlace } from './season/seasonProgress';
import { SEASON_STATUS_LABEL, isDraftLeague, leagueChampion, waitingLabel } from './leagueUi';

/** Filling up, drafting, how far into the season or the postseason it is, a sim under way, or who won it all. */
export function LeagueStatus({ state, shown }: { state: LeagueState; shown: LeagueSeason | null }) {
    return (
        <>
            <SeasonStatus state={state} shown={shown} />
            <MyTeamPlace state={state} shown={shown} />
        </>
    );
}

/** Where the viewer's team stands: "MON 2nd in NL EAST · 3 GB", or how its postseason is going. Once its season is
 *  over short of a title, a plate says so. */
function MyTeamPlace({ state, shown }: { state: LeagueState; shown: LeagueSeason | null }) {
    const team = state.teams.find(({ slot_id }) => slot_id === state.my_slot_ids[0]);
    const place = team && teamPlace(shown, team);
    if (!place) return null;
    return (
        <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[12px] tabular-nums text-(--text-secondary)">
            <span className="font-bold text-(--text-primary)">{team.abbreviation}</span>
            {place.out && <PostseasonOutPlate out={place.out} />}
            <span>{place.detail}</span>
        </div>
    );
}

function SeasonStatus({ state, shown }: { state: LeagueState; shown: LeagueSeason | null }) {
    const { league, slots, entries, season } = state;

    if (!season) {
        const { team_count: seats } = league.settings;
        // Once the seats are gone, it's the teams that are still to come
        const isEntering = !isDraftLeague(league.settings) && slots.length >= seats;
        return (
            <StatusLine label="Before season 1" title={waitingLabel(league.settings)} progress={isEntering ? [entries.length, slots.length] : [slots.length, seats]}>
                {isEntering ? `${entries.length} of ${slots.length} teams entered` : `${slots.length} of ${seats} seats taken`}
            </StatusLine>
        );
    }

    const champion = leagueChampion(state, shown);
    const label = `Season ${season.season_number}`;
    if (season.job_status === 'running') {
        const round = shown?.status === 'postseason' ? currentRound(shown.summary) : null;
        return <StatusLine label={label} title="Simulating" progress={[season.job_progress, season.job_total]}>{[round && `From the ${round.label}`, `${season.job_progress} games played`].filter(Boolean).join(' · ')}</StatusLine>;
    }
    if (!shown) return <StatusLine label={label} title="New results">Watch the replay to catch up</StatusLine>;
    if (champion) return <SeasonChampion season={shown} champion={champion} />;

    const rounds = shown.status === 'postseason' ? postseasonProgress(shown.summary) : [];
    if (rounds.some(round => round.status === 'current')) return <><StatusLabel>{label}</StatusLabel><PostseasonRounds rounds={rounds} /></>;

    const title = SEASON_STATUS_LABEL[shown.status];
    if (shown.status === 'regular') {
        const played = gamesPlayed(shown.summary);
        const total = shown.config.games_per_team;
        return <StatusLine label={label} title={title} progress={total ? [played, total] : undefined}>{total ? `${played} of ${total} games` : `${played} games played`}</StatusLine>;
    }
    return (
        <StatusLine label={label} title={title}>
            {shown.status === 'drafting' ? 'The draft is under way' : shown.status === 'setup' && !state.is_commissioner && 'The commissioner starts the season'}
        </StatusLine>
    );
}

function StatusLabel({ children }: { children: ReactNode }) {
    return <div className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>{children}</div>;
}

type StatusLineProps = {
    label: string;
    title: string;
    /** Done and total, for a bar. */
    progress?: [number, number];
    children?: ReactNode;
};

export function StatusLine({ label, title, progress, children }: StatusLineProps) {
    return (
        <>
            <StatusLabel>{label}</StatusLabel>
            <div className="flex flex-wrap items-baseline gap-x-3">
                <Heading level="section">{title}</Heading>
                {children && <span className="text-[12px] tabular-nums text-(--text-secondary)">{children}</span>}
            </div>
            {progress && (
                <div aria-hidden className="h-1.5 rounded-plate bg-(--background-tertiary) overflow-hidden">
                    <div
                        className="h-full bg-(--showdown-blue-fill) transition-[width] duration-500"
                        style={{ width: `${progress[1] ? Math.min(100, (progress[0] / progress[1]) * 100) : 0}%` }}
                    />
                </div>
            )}
        </>
    );
}
