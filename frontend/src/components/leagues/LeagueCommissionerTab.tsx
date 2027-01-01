import { useState } from 'react';
import { FaCheck, FaCopy, FaLink } from 'react-icons/fa6';
import { updateLeague, type LeagueAccess, type LeagueState } from '../../api/leagues';
import { useCopyLink } from '../../hooks/useCopyLink';
import { Heading } from '../shared/Heading';
import { InlineError } from '../shared/InlineError';
import { SoftNotice } from '../shared/SoftNotice';
import { buttonClass } from '../shared/buttonStyles';
import FormEnabler from '../customs/FormEnabler';
import { CpuFillField } from './CpuFillField';
import { JoinRequests } from './JoinRequests';
import { LeagueAccessFields } from './LeagueAccessFields';
import { LeagueCommissioners } from './LeagueCommissioners';
import { LeagueLookForm } from './LeagueLookForm';
import { errorMessage, isMlbScheduleLeague } from './leagueUi';

type Props = {
    state: LeagueState;
    token: string;
    userId?: string;
    onStateChange: (state: LeagueState) => void;
};

/** Copies a link to this league's page or its invite. */
function CopyLinkButton({ path, label }: { path: string; label: string }) {
    const { copied, error, copy } = useCopyLink(`${window.location.origin}${path}`);
    return (
        <>
            <button type="button" onClick={copy} className={buttonClass('secondary', 'sm')}>
                {copied ? <FaCheck /> : <FaLink />} {copied ? 'Link copied' : label}
            </button>
            {error && <InlineError>{error}</InlineError>}
        </>
    );
}

/** The code people join with, and a link that fills it in. */
function LeagueInvite({ joinCode }: { joinCode: string }) {
    const { copied, error, copy } = useCopyLink(joinCode);
    return (
        <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-2 rounded-card border border-(--divider) bg-(--background-secondary) pl-3 pr-1 py-1">
                <span className="font-display-upright text-[22px] leading-none tracking-[0.2em] text-(--text-primary) tabular-nums">{joinCode}</span>
                <button type="button" onClick={copy} className={buttonClass('secondary', 'sm')} title="Copy code" aria-label="Copy code">
                    {copied ? <FaCheck /> : <FaCopy />}
                </button>
            </div>
            <CopyLinkButton path={`/leagues/join/${joinCode}`} label="Copy invite link" />
            {error && <InlineError>{error}</InlineError>}
        </div>
    );
}

/** How the league is set up, for its commissioner: requests to join, its look, inviting people, who can join or view it, CPU teams, and who the commissioners are.
 *  Running it (starting, simming) is in the header, each team's own settings are in Members, and the rules have their own tab. */
export function LeagueCommissionerTab({ state, token, userId, onStateChange }: Props) {
    const { league, season } = state;
    // The settings being saved, which save as they're changed
    const [savingAccess, setSavingAccess] = useState<Partial<LeagueAccess> | null>(null);
    const [savingCpuFill, setSavingCpuFill] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [savingClubLooks, setSavingClubLooks] = useState(false);
    // A season's abbreviations are fixed once it starts
    const isPlaying = season?.status === 'regular' || season?.status === 'postseason';
    const isOpen = league.status === 'open';

    async function save(payload: Parameters<typeof updateLeague>[2]) {
        setError(null);
        try {
            onStateChange(await updateLeague(token, league.league_id, payload));
        } catch (err) {
            setError(errorMessage(err));
        }
    }

    async function saveAccess(patch: Partial<LeagueAccess>) {
        setSavingAccess(patch);
        await save(patch);
        setSavingAccess(null);
    }

    async function saveCpuFill(cpuFill: boolean) {
        setSavingCpuFill(true);
        await save({ settings: { cpu_fill: cpuFill } });
        setSavingCpuFill(false);
    }

    async function saveClubLooks(usesClubLooks: boolean) {
        setSavingClubLooks(true);
        await save({ uses_club_looks: usesClubLooks });
        setSavingClubLooks(false);
    }

    return (
        <div className="grid gap-x-10 gap-y-8 lg:grid-cols-2 lg:items-start">
            {isOpen && state.join_requests.length > 0 && (
                <div className="min-w-0 lg:col-span-2"><JoinRequests state={state} token={token} onStateChange={onStateChange} /></div>
            )}
            <section className="flex flex-col gap-3 min-w-0">
                <Heading level="panel" as="h2">Look</Heading>
                <LeagueLookForm
                    key={[league.logo_url, league.primary_color, league.secondary_color].join()}
                    league={league}
                    token={token}
                    onSaved={onStateChange}
                />
                {isMlbScheduleLeague(league.settings) && (
                    <FormEnabler
                        label="Show teams as their MLB clubs"
                        description={`Each team uses its club's abbreviation and colors, like STL in Cardinals red. Names and logos stay their own.${isPlaying ? ' Changes start with the next season.' : ''}`}
                        isEnabled={league.uses_club_looks}
                        onChange={wasEnabled => saveClubLooks(!wasEnabled)}
                        isDisabled={savingClubLooks}
                    />
                )}
            </section>

            <section className="flex flex-col items-start gap-2 min-w-0">
                <Heading level="panel" as="h2">{isOpen ? 'Joining' : 'Visibility'}</Heading>
                {isOpen && league.join_code && <LeagueInvite joinCode={league.join_code} />}
                <div className="flex flex-col gap-2 w-full max-w-xl">
                    <LeagueAccessFields access={league} onChange={saveAccess} saving={savingAccess} showApproval={isOpen} />
                    {isOpen && <CpuFillField isEnabled={!!league.settings.cpu_fill} onChange={saveCpuFill} isDisabled={savingCpuFill} />}
                </div>
                {league.visibility === 'public' && (league.is_pool_shared
                    ? !isOpen && <CopyLinkButton path={`/leagues/${league.league_id}`} label="Copy league link" />
                    : <SoftNotice>A release in the card pool is private or unpublished now, so only members can see this league.</SoftNotice>
                )}
                {error && <InlineError size="md">{error}</InlineError>}
            </section>

            <LeagueCommissioners state={state} token={token} userId={userId} onStateChange={onStateChange} />
        </div>
    );
}
