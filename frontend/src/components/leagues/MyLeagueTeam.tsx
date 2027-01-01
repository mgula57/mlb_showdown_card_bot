import { Link } from 'react-router-dom';
import { FaUsers } from 'react-icons/fa6';
import { fetchLeagueAllTimeStandings, type LeagueAllTimeTeam, type LeagueEntry, type LeagueSeason, type LeagueState, type LeagueTeam } from '../../api/leagues';
import { usePolling } from '../../hooks/usePolling';
import { NEUTRAL_TEAM_COLOR } from '../../functions/colors';
import { TeamLogo } from '../team_builder/TeamLogo';
import CustomSelect from '../shared/CustomSelect';
import { Heading } from '../shared/Heading';
import { buttonClass } from '../shared/buttonStyles';
import { AccoladeBanners, AccoladePlates } from './TeamAccolades';
import { accoladesOf } from './accolades';
import { teamStanding } from './season/seasonProgress';
import { isDraftLeague, rosterPath } from './leagueUi';

type Props = {
    /** With the team being looked at first in `my_slot_ids`. */
    state: LeagueState;
    /** The season as far as it can be shown without spoiling a replay (`useRevealedSeason`). */
    shown: LeagueSeason | null;
    token: string;
    onPick: (slotId: string) => void;
};

type Identity = Pick<LeagueTeam | LeagueEntry, 'name' | 'abbreviation' | 'primary_color' | 'logo_url'>;

/** The viewer's team as the headline of a league's page: how it's doing, or what it still needs before the
 *  first season, and what they've won with it. Someone with several picks which one they're looking at. Nothing for someone looking in. */
export function MyLeagueTeam({ state, shown, token, onPick }: Props) {
    const { league, season, teams, entries, slots, my_slot_ids: mySlotIds } = state;
    const [slotId, ...otherSlotIds] = mySlotIds;
    // The last season whose result can be shown
    const lastFinished = season ? season.season_number - (shown?.status === 'complete' ? 0 : 1) : 0;
    const hasHistory = !!slotId && lastFinished > 0;
    // A nice-to-have: without it, the header just has no accolades
    const { data: standings } = usePolling<LeagueAllTimeTeam[]>(
        () => (hasHistory ? fetchLeagueAllTimeStandings(token, league.league_id) : Promise.resolve([])), null, [league.league_id, hasHistory, lastFinished],
    );
    if (!slotId) return null;
    const accolades = standings && accoladesOf(standings, slotId, slots.find(slot => slot.slot_id === slotId)?.user_id ?? null, lastFinished);

    const isDraft = isDraftLeague(league.settings);
    const identityOf = (id: string): Identity | undefined => teams.find(team => team.slot_id === id) ?? entries.find(entry => entry.slot_id === id);
    const team = teams.find(({ slot_id }) => slot_id === slotId);
    const entry = team ? undefined : entries.find(({ slot_id }) => slot_id === slotId);
    const identity = team ?? entry;
    const needsTeam = !team && !isDraft && (!entry || entry.problems.length > 0);
    const to = team ? (season?.status === 'drafting' ? undefined : rosterPath(league.league_id, slotId)) : entry && `/teams/${entry.team_id}`;
    const detail = team ? seasonDetail(shown, team)
        : entry ? (entry.problems.length > 0 ? "Doesn't fit the league's rules yet" : 'Entered for the next season')
        : isDraft ? "You'll pick your team in the draft" : 'Enter a team to play';

    const name = <Heading level="page" as="h2" fit>{identity?.name ?? 'Your team'}</Heading>;
    return (
        <section aria-label="Your team" className="@container flex items-center gap-3 sm:gap-4 min-w-0">
            <TeamLogo logoUrl={identity?.logo_url ?? null} abbreviation={identity?.abbreviation ?? '?'} primaryColor={identity?.primary_color ?? NEUTRAL_TEAM_COLOR} size="lg" />
            <div className="flex-1 flex flex-col items-start gap-1.5 min-w-0">
                <div className="w-full min-w-0">
                    {to ? <Link to={to} className="block hover:underline">{name}</Link> : name}
                </div>
                <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
                    <span className="mr-1 text-[13px] tabular-nums text-(--text-secondary)">{detail}</span>
                    {accolades && <AccoladePlates accolades={accolades} leagueId={league.league_id} bannerCountClass="@lg:hidden" />}
                </div>
                {(needsTeam || otherSlotIds.length > 0) && (
                    <div className="flex flex-wrap items-center gap-2">
                        {needsTeam && (
                            <Link to={`/leagues/${league.league_id}/members`} className={buttonClass('primary', 'sm')}>
                                <FaUsers /> {entry ? 'Fix team' : 'Enter a team'}
                            </Link>
                        )}
                        {otherSlotIds.length > 0 && (
                            <CustomSelect
                                size="sm"
                                className="w-36"
                                value=""
                                placeholder="Switch team"
                                onChange={onPick}
                                options={otherSlotIds.map(id => {
                                    const other = identityOf(id);
                                    return {
                                        value: id,
                                        label: other?.name ?? slots.find(slot => slot.slot_id === id)?.mlb_club ?? 'No team yet',
                                        icon: <TeamLogo logoUrl={other?.logo_url ?? null} abbreviation={other?.abbreviation ?? '?'} primaryColor={other?.primary_color ?? NEUTRAL_TEAM_COLOR} size="sm" />,
                                    };
                                })}
                            />
                        )}
                    </div>
                )}
            </div>
            {accolades && <AccoladeBanners accolades={accolades} color={identity?.primary_color ?? null} className="hidden @lg:flex self-start" />}
        </section>
    );
}

/** Its record. Where that puts it is in the league's status, across the header. */
function seasonDetail(shown: LeagueSeason | null, team: LeagueTeam): string {
    if (!shown) return 'New games to watch';
    if (shown.status === 'drafting') return 'Drafting now';
    const record = teamStanding(shown.summary, team.abbreviation)?.record;
    if (!record) return 'No games played yet';
    return `${record.wins}-${record.losses}${shown.champion_team_id === team.team_id ? ' · League champion' : ''}`;
}
