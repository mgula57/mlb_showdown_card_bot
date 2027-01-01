import type { ReactNode } from 'react';
import { FaArrowRotateLeft, FaCheck, FaChevronRight, FaTrophy, FaXmark } from 'react-icons/fa6';
import type { ChallengeStanding, SeasonSimSummary, SimTeamSeason } from '../../../api/sim';
import { ordinal } from '../../../functions/formatters';
import { buttonClass } from '../../shared/buttonStyles';
import { CAPS_LABEL_CLASS } from '../../shared/fieldStyles';
import { Heading } from '../../shared/Heading';
import { ManagerName } from '../../shared/ManagerName';
import { SetBadge } from '../../shared/SetBadge';
import { KpiTile } from './KpiTile';
import { describePostseasonExit } from './postseasonExit';
import { useSeasonKpis } from './seasonKpis';

type OutcomeTone = 'good' | 'mixed' | 'bad';

/** Full class strings per outcome (Tailwind can't see classes assembled from a variable). */
const OUTCOME_TONE_CLASSES: Record<OutcomeTone, { text: string; panel: string }> = {
    good:  { text: 'text-(--green)', panel: 'border-(--green)/30 bg-(--green)/10 text-(--green)' },
    mixed: { text: 'text-(--gold)',  panel: 'border-(--gold)/30 bg-(--gold)/10 text-(--gold)' },
    bad:   { text: 'text-(--red)',   panel: 'border-(--red)/30 bg-(--red)/10 text-(--red)' },
};

/** How a team's season ended, or `inProgressLabel` while it's still being played. */
function seasonOutcome(summary: SeasonSimSummary, team: SimTeamSeason, inProgressLabel?: string): string {
    if (inProgressLabel) return inProgressLabel;
    if (team.is_champion) return 'Won the World Series';
    const exit = describePostseasonExit(summary, team.replaced_abbr ?? '');
    if (exit) return `Lost ${exit.roundLabel.replace(/^[AN]L /, '')} to ${exit.opponentAbbr}`;
    return team.made_playoffs ? 'Made the playoffs' : 'Missed the playoffs';
}

type Props = {
    summary: SeasonSimSummary;
    /** Whose season the page is about (`useClubSeason`). */
    team: SimTeamSeason;
    /** `slim` is one line on whose season it is, for a page that says the rest itself (a league's). */
    variant: 'full' | 'slim';
    manager?: string;
    inProgressLabel?: string;
    challengeResult?: 'passed' | 'failed' | null;
    challengeStanding?: ChallengeStanding | null;
    onOpenChallengeLeaderboard?: () => void;
    /** The button under the outcome. */
    action?: { label: string; onClick: () => void };
};

/** Who a sim result is about and how their season went. The full one runs the width of the page: team and record,
 *  then its numbers, then the outcome. Its numbers need the room, so a narrow one leaves them to the Summary tab. */
export function SimResultHeader({
    summary, team, variant, manager, inProgressLabel, challengeResult, challengeStanding, onOpenChallengeLeaderboard, action,
}: Props) {
    const kpis = useSeasonKpis(summary, team);
    const name = team.identity?.name || team.identity?.abbreviation || 'Your team';
    const place = team.division && team.division_rank ? `${ordinal(team.division_rank)} in the ${team.division}` : null;
    const outcome = seasonOutcome(summary, team, inProgressLabel);

    // A challenge attempt is colored by its result, so a title that still missed the goal isn't green
    const tone: OutcomeTone = inProgressLabel ? 'mixed'
        : challengeResult === 'failed' ? 'bad'
        : team.is_champion || challengeResult === 'passed' ? 'good'
        : team.made_playoffs ? 'mixed'
        : 'bad';

    const record = <>{team.wins}<span className="text-(--text-tertiary)">-</span>{team.losses}</>;

    if (variant === 'slim') {
        return (
            <div className="px-4 flex flex-wrap items-baseline gap-x-3 gap-y-1 min-w-0">
                <Heading level="panel" as="h2" className="min-w-0 truncate">{name}</Heading>
                <ManagerName manager={manager} />
                <span className="font-display-upright text-[20px] leading-none tabular-nums text-(--text-primary)">{record}</span>
                {place && <span className="text-[12px] text-(--text-secondary)">{place}</span>}
                <span className={`text-[12px] font-bold ${OUTCOME_TONE_CLASSES[tone].text}`}>{outcome}</span>
            </div>
        );
    }

    const isTakeover = (summary.season_games?.length ?? 0) === 0 && !!team.replaced_abbr;
    const isResumed = Object.keys(summary.seeded_records ?? {}).length > 0;
    const details = [
        String(summary.year),
        isTakeover && `took over ${team.replaced_abbr}`,
        isResumed && 'resumed mid-season',
        summary.real_stats_as_of && `real stats through ${new Date(summary.real_stats_as_of).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}`,
    ].filter(Boolean).join(' · ');

    return (
        <header className="@container px-4">
            <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
                <div className="flex-1 @5xl:flex-none @5xl:w-60 flex flex-col gap-1 min-w-0">
                    <div className="flex items-center gap-1.5 flex-wrap text-[11px] text-(--text-tertiary)">
                        <SetBadge set={summary.set} size="sm" />
                        {details}
                    </div>
                    <div className="w-full min-w-0"><Heading level="section" as="h1" fit>{name}</Heading></div>
                    <p className="flex items-center gap-2 font-display-upright text-[28px] leading-none tabular-nums text-(--text-primary)">
                        <span>{record}</span>
                        {team.is_champion && <FaTrophy className="text-[18px] text-(--gold)" />}
                    </p>
                    {place && <p className="@5xl:hidden text-[12px] text-(--text-secondary)">{place}</p>}
                </div>

                <div className={`order-last basis-full @5xl:order-0 @5xl:basis-0 @5xl:flex-1 min-w-0 flex-col gap-2 ${challengeStanding ? 'flex' : 'hidden @5xl:flex'}`}>
                    <div className="hidden @5xl:grid grid-flow-col auto-cols-fr gap-2">
                        {/* A challenge's budget tile already has the points */}
                        {kpis.filter(kpi => !challengeStanding || kpi.key !== 'points').map(({ key, label, value, info }) => (
                            <KpiTile key={key} label={label} value={value} info={info} />
                        ))}
                    </div>
                    {challengeStanding && (
                        <div className="flex flex-wrap gap-2">
                            <ChallengeTiles standing={challengeStanding} onOpenLeaderboard={onOpenChallengeLeaderboard} />
                        </div>
                    )}
                </div>

                <div className={`shrink-0 max-w-1/2 flex flex-col items-center gap-1 px-3 sm:px-4 py-2 rounded-card border font-bold text-center ${OUTCOME_TONE_CLASSES[tone].panel}`}>
                    {challengeResult && (
                        <p className="flex items-center gap-1 text-[13px] sm:text-[14px]">
                            {challengeResult === 'passed' ? <FaCheck /> : <FaXmark />}
                            {challengeResult === 'passed' ? 'Challenge passed' : 'Challenge failed'}
                        </p>
                    )}
                    <p className={challengeResult ? 'text-[12px]' : 'text-[13px] sm:text-[14px]'}>{outcome}</p>
                    {action && (
                        <button type="button" onClick={action.onClick} className={buttonClass('secondary', 'sm')}>
                            <FaArrowRotateLeft className="text-[10px]" /> {action.label}
                        </button>
                    )}
                </div>
            </div>
        </header>
    );
}

/** Where a challenge run stands: which attempt it was, what it spent and its place on the leaderboard. */
function ChallengeTiles({ standing, onOpenLeaderboard }: { standing: ChallengeStanding; onOpenLeaderboard?: () => void }) {
    const { attempts, roster_points: points, pts_limit: limit, rank, entrants, is_best: isBest } = standing;
    const underCap = limit != null && points != null ? limit - points : null;
    return (
        <>
            <ChallengeTile label="Attempt" value={`#${attempts}`} />
            <ChallengeTile
                label="Budget"
                value={<>{points ?? '?'}{limit != null && <span className="text-(--text-tertiary)"> / {limit}</span>}</>}
                note={underCap != null && (underCap >= 0 ? `${underCap} under cap` : `${-underCap} over cap`)}
            />
            <ChallengeTile
                label={<>Leaderboard{onOpenLeaderboard && <FaChevronRight className="text-[8px]" />}</>}
                value={rank != null ? `${ordinal(rank)} of ${entrants}` : `${entrants} entered`}
                note={<span className={isBest ? 'font-bold text-(--success)' : ''}>{isBest ? 'New personal best' : "Didn't beat your best"}</span>}
                onClick={onOpenLeaderboard}
            />
        </>
    );
}

/** A `KpiTile` with a note under its value, and clickable when it links somewhere. */
function ChallengeTile({ label, value, note, onClick }: { label: ReactNode; value: ReactNode; note?: ReactNode; onClick?: () => void }) {
    const className = 'flex-1 min-w-26 flex flex-col items-center text-center rounded-card border border-(--divider) bg-(--background-secondary) px-3 py-2';
    const content = (
        <>
            <span className={`flex items-center gap-1 ${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>{label}</span>
            <span className="font-display-upright text-xl leading-6 whitespace-nowrap tabular-nums text-(--text-primary)">{value}</span>
            {note && <span className="text-[10px] text-(--text-tertiary)">{note}</span>}
        </>
    );
    return onClick
        ? <button type="button" onClick={onClick} className={`${className} hover:bg-(--background-tertiary) transition-colors cursor-pointer`}>{content}</button>
        : <div className={className}>{content}</div>;
}
