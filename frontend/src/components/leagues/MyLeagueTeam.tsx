import { Link } from 'react-router-dom';
import { FaClipboardList, FaSliders, FaUsers } from 'react-icons/fa6';
import type { LeagueEntry, LeagueSeason, LeagueState, LeagueTeam } from '../../api/leagues';
import type { AccoladesFor } from '../../hooks/useLeagueAccolades';
import { NEUTRAL_TEAM_COLOR } from '../../functions/colors';
import { TeamLogo } from '../team_builder/TeamLogo';
import CustomSelect from '../shared/CustomSelect';
import { Heading } from '../shared/Heading';
import { buttonClass } from '../shared/buttonStyles';
import { PostseasonOutPlate } from '../team_builder/sim/PostseasonOutPlate';
import { AccoladeBanners, AccoladePlates } from './TeamAccolades';
import { teamPlace, teamStanding } from './season/seasonProgress';
import { isDraftLeague, leagueTeamPath, leagueTeamsPath } from './leagueUi';

type Props = {
    /** With the team being looked at first in `my_slot_ids`. */
    state: LeagueState;
    /** The season as far as it can be shown without spoiling a replay (`useRevealedSeason`). */
    shown: LeagueSeason | null;
    accoladesFor: AccoladesFor;
    onPick: (slotId: string) => void;
    /** Opens how the sim manages the team (`ManagerStyleModal`), which can change at any point in the league. */
    onEditStyle: () => void;
};

type Identity = Pick<LeagueTeam | LeagueEntry, 'name' | 'abbreviation' | 'primary_color' | 'logo_url'>;

/** The viewer's team as the headline of a league's page: how it's doing, or what it still needs before the
 *  first season, and what they've won with it. Someone with several picks which one they're looking at. Nothing for someone looking in. */
export function MyLeagueTeam({ state, shown, accoladesFor, onPick, onEditStyle }: Props) {
    const { league, season, teams, entries, slots, my_slot_ids: mySlotIds } = state;
    const [slotId, ...otherSlotIds] = mySlotIds;
    if (!slotId) return null;
    const accolades = accoladesFor(slotId);

    const isDraft = isDraftLeague(league.settings);
    const identityOf = (id: string): Identity | undefined => teams.find(team => team.slot_id === id) ?? entries.find(entry => entry.slot_id === id);
    const team = teams.find(({ slot_id }) => slot_id === slotId);
    const entry = team ? undefined : entries.find(({ slot_id }) => slot_id === slotId);
    const identity = team ?? entry;
    const needsTeam = !team && !isDraft && (!entry || entry.problems.length > 0);
    const to = team ? (season?.status === 'drafting' ? undefined : leagueTeamPath(league.league_id, team.team_id)) : entry && `/teams/${entry.team_id}`;
    const place = team && teamPlace(shown, team);
    const detail = team ? seasonDetail(shown, team)
        : entry ? (entry.problems.length > 0 ? "Doesn't fit the league's rules yet" : 'Entered for the next season')
        : isDraft ? "You'll pick your team in the draft" : 'Enter a team to play';

    return (
        <section aria-label="Your team" className="@container flex items-center gap-3 sm:gap-4 min-w-0">
            <TeamLogo logoUrl={identity?.logo_url ?? null} abbreviation={identity?.abbreviation ?? '?'} primaryColor={identity?.primary_color ?? NEUTRAL_TEAM_COLOR} size="lg" />
            <div className="flex-1 flex flex-col items-start gap-1.5 min-w-0">
                <div className="w-full min-w-0">
                    <Heading level="page" as="h2" fit>{identity?.name ?? 'Your team'}</Heading>
                </div>
                <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
                    <span className="mr-1 text-[13px] tabular-nums text-(--text-secondary)">{[detail, place?.detail].filter(Boolean).join(' · ')}</span>
                    {place?.out && <PostseasonOutPlate out={place.out} />}
                    {accolades && <AccoladePlates accolades={accolades} leagueId={league.league_id} bannerCountClass="@lg:hidden" />}
                </div>
                <div className="flex flex-wrap items-center gap-2">
                    {needsTeam && (
                        <Link to={leagueTeamsPath(league.league_id)} className={buttonClass('primary', 'sm')}>
                            <FaUsers /> {entry ? 'Fix team' : 'Enter a team'}
                        </Link>
                    )}
                    {to && (
                        <Link to={to} className={buttonClass('secondary', 'sm')}>
                            <FaClipboardList /> View team
                        </Link>
                    )}
                    <button type="button" onClick={onEditStyle} className={buttonClass('secondary', 'sm')}>
                        <FaSliders /> Manager style
                    </button>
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
            </div>
            {accolades && <AccoladeBanners accolades={accolades} color={identity?.primary_color ?? null} className="hidden @lg:flex self-start" />}
        </section>
    );
}

/** Its record. Where that puts it comes from `teamPlace`. */
function seasonDetail(shown: LeagueSeason | null, team: LeagueTeam): string {
    if (!shown) return 'New games to watch';
    if (shown.status === 'drafting') return 'Drafting now';
    const record = teamStanding(shown.summary, team.abbreviation)?.record;
    if (!record) return 'No games played yet';
    return `${record.wins}-${record.losses}${shown.champion_team_id === team.team_id ? ' · League champion' : ''}`;
}
