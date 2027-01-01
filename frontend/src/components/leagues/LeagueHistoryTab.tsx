import { useState } from 'react';
import { FaChevronRight, FaPenToSquare, FaTrophy } from 'react-icons/fa6';
import { TeamChip } from '../shared/TeamChip';
import { ManagerName } from '../shared/ManagerName';
import { fetchLeagueAllTimeStandings, fetchLeagueHistory, fetchLeagueHistoryTotals, type LeagueAllTimeTeam, type LeagueHistoryEntry, type LeagueHistoryTotals } from '../../api/leagues';
import { useLeagueGameRules } from '../../hooks/useLeagueGameRules';
import { usePolling } from '../../hooks/usePolling';
import { SEASON_STATUS_LABEL } from './leagueUi';
import { Heading } from '../shared/Heading';
import { InlineError } from '../shared/InlineError';
import { buttonClass } from '../shared/buttonStyles';
import { CAPS_LABEL_CLASS } from '../shared/fieldStyles';
import { choiceClass } from '../shared/choiceStyles';
import { leagueRuleChanges } from './ruleHelpers';
import { AllTimeStandings } from './reports/AllTimeStandings';
import { LeagueLeaders } from './reports/LeagueLeaders';
import { EditSeasonModal } from './season/EditSeasonModal';
import { SeasonLabel } from './season/SeasonLabel';
import { LeagueRecords } from './reports/LeagueRecords';
import { ReportSkeleton } from './reports/ReportSkeleton';

const VIEWS = [
    { id: 'seasons', label: 'Seasons & standings' },
    { id: 'leaders', label: 'Leaders' },
    { id: 'records', label: 'Records' },
] as const;
type HistoryView = typeof VIEWS[number]['id'];

type Props = {
    leagueId: string;
    token: string;
    /** The commissioner, who can name a season or mark it as a test. */
    canEdit: boolean;
    /** Refetches the league, after a season is edited. */
    onChange: () => Promise<void>;
    /** From the URL. Anything unknown shows the seasons. */
    view: string | undefined;
    onViewChange: (view: HistoryView) => void;
    onOpenSeason: (seasonNumber: number) => void;
    onOpenPlayer: (cardId: string) => void;
};

/** The league over the years: each season, then all of them added up. */
export function LeagueHistoryTab({ leagueId, token, canEdit, onChange, view, onViewChange, onOpenSeason, onOpenPlayer }: Props) {
    const activeView = VIEWS.find(({ id }) => id === view)?.id ?? 'seasons';
    // Loads the standings again, since a test season doesn't count in them
    const [editCount, setEditCount] = useState(0);
    return (
        <div className="flex flex-col gap-4">
            <div className="flex flex-wrap gap-1.5">
                {VIEWS.map(({ id, label }) => (
                    <button key={id} type="button" onClick={() => onViewChange(id)} className={choiceClass(id === activeView, 'sm')}>{label}</button>
                ))}
            </div>
            {activeView === 'seasons'
                ? (
                    <div className="flex flex-col gap-6">
                        <section className="flex flex-col gap-2">
                            <Heading level="panel" as="h3">Seasons</Heading>
                            <SeasonList
                                leagueId={leagueId}
                                token={token}
                                canEdit={canEdit}
                                onChange={async () => { setEditCount(count => count + 1); await onChange(); }}
                                onOpenSeason={onOpenSeason}
                            />
                        </section>
                        <Standings key={editCount} leagueId={leagueId} token={token} />
                    </div>
                )
                : <HistoryTotals leagueId={leagueId} token={token} view={activeView} onOpenPlayer={onOpenPlayer} />}
        </div>
    );
}

/** Fetched without the leaders and records, which take longer to add up. */
function Standings({ leagueId, token }: Pick<Props, 'leagueId' | 'token'>) {
    const { data: teams, error } = usePolling<LeagueAllTimeTeam[]>(() => fetchLeagueAllTimeStandings(token, leagueId), null, [leagueId]);
    if (error) return <InlineError size="md">{error}</InlineError>;
    if (!teams) return <ReportSkeleton tiles={0} />;
    return <AllTimeStandings teams={teams} />;
}

function HistoryTotals({ leagueId, token, view, onOpenPlayer }: Pick<Props, 'leagueId' | 'token' | 'onOpenPlayer'> & { view: Exclude<HistoryView, 'seasons'> }) {
    const { data: totals, error } = usePolling<LeagueHistoryTotals>(() => fetchLeagueHistoryTotals(token, leagueId), null, [leagueId]);
    if (error) return <InlineError size="md">{error}</InlineError>;
    if (!totals) return <ReportSkeleton tiles={0} />;
    if (view === 'leaders') return <LeagueLeaders leaders={totals.leaders} onOpenPlayer={onOpenPlayer} />;
    return <LeagueRecords records={totals.records} />;
}

/** Every season, newest first: its champion and award winners. Opens a season's full results. */
function SeasonList({ leagueId, token, canEdit, onChange, onOpenSeason }: Pick<Props, 'leagueId' | 'token' | 'canEdit' | 'onChange' | 'onOpenSeason'>) {
    const [editing, setEditing] = useState<LeagueHistoryEntry | null>(null);
    const { data: seasons, error, refresh } = usePolling<LeagueHistoryEntry[]>(() => fetchLeagueHistory(token, leagueId), null, [leagueId]);
    const { catalog: simCatalog } = useLeagueGameRules();

    if (error) return <InlineError size="md">{error}</InlineError>;
    if (!seasons) {
        return (
            <div aria-hidden className="flex flex-col gap-2 animate-pulse">
                {Array.from({ length: 3 }, (_, i) => <div key={i} className="h-16 rounded-card bg-(--background-tertiary)" />)}
            </div>
        );
    }

    return (
        <>
        <div className="flex flex-col rounded-card border border-(--divider) divide-y divide-(--divider) overflow-hidden">
            {seasons.map((season, i) => {
                // Newest first, so the season before is the next one down
                const previous = seasons[i + 1];
                const ruleChanges = previous ? leagueRuleChanges(previous.rules, season.rules, simCatalog) : [];
                const mvp = season.awards?.mvp?.[0]?.player.name;
                const cyYoung = season.awards?.cy_young?.[0]?.player.name;
                return (
                    <div key={season.season_id} className="flex items-center bg-(--background-secondary)">
                    <button
                        type="button"
                        onClick={() => onOpenSeason(season.season_number)}
                        className="flex flex-1 min-w-0 items-center gap-3 px-3 py-2.5 text-left hover:bg-(--background-tertiary) transition-colors cursor-pointer"
                    >
                        <div className="w-16 shrink-0">
                            <div className={`${CAPS_LABEL_CLASS} text-(--text-tertiary)`}>Season</div>
                            <div className="font-display-upright text-[22px] leading-none tabular-nums text-(--text-primary)">{season.season_number}</div>
                        </div>
                        <div className="flex-1 min-w-0">
                            {(season.name || season.is_test) && (
                                <div className="text-[12px] font-semibold text-(--text-secondary)"><SeasonLabel season={season} /></div>
                            )}
                            {season.champion_name ? (
                                <>
                                    <div className="flex items-center gap-2 min-w-0">
                                        <FaTrophy className="shrink-0 text-(--gold)" />
                                        <TeamChip
                                            team={{
                                                key: season.season_id,
                                                abbreviation: season.champion_abbreviation ?? '',
                                                name: season.champion_name,
                                                primaryColor: season.champion_primary_color ?? undefined,
                                                secondaryColor: season.champion_secondary_color ?? undefined,
                                            }}
                                            size="sm"
                                        />
                                        <span className="text-[13px] font-bold text-(--text-primary) truncate">{season.champion_name}</span>
                                    </div>
                                    <div className="text-[11px] text-(--text-tertiary) truncate">
                                        <ManagerName manager={season.champion_manager} />{mvp && ` · MVP ${mvp}`}{cyYoung && ` · Cy Young ${cyYoung}`}
                                    </div>
                                </>
                            ) : (
                                <div className="text-[12px] text-(--text-secondary)">{SEASON_STATUS_LABEL[season.status]}</div>
                            )}
                            {ruleChanges.length > 0 && (
                                <div
                                    className="text-[11px] text-(--text-secondary) truncate"
                                    title={ruleChanges.map(({ label, from, to }) => `${label}: ${from} to ${to}`).join('\n')}
                                >
                                    New rules: {ruleChanges.map(({ label }) => label).join(', ')}
                                </div>
                            )}
                        </div>
                        <FaChevronRight className="shrink-0 text-[10px] text-(--text-tertiary)" />
                    </button>
                    {canEdit && (
                        <button type="button" onClick={() => setEditing(season)} title="Edit season" aria-label={`Edit season ${season.season_number}`} className={buttonClass('secondary', 'sm', 'mx-3 shrink-0')}>
                            <FaPenToSquare /> <span className="hidden sm:inline">Edit</span>
                        </button>
                    )}
                    </div>
                );
            })}
        </div>
        {editing && (
            <EditSeasonModal
                leagueId={leagueId}
                season={editing}
                token={token}
                onChange={async () => { await Promise.all([refresh(), onChange()]); }}
                onClose={() => setEditing(null)}
            />
        )}
        </>
    );
}
