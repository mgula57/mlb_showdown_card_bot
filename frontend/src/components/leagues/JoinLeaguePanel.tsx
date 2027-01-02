import { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { FaRightToBracket, FaSpinner } from 'react-icons/fa6';
import { RightPanel } from '../shared/RightPanel';
import FormInput from '../customs/FormInput';
import { joinLeague, previewLeague, withdrawLeagueRequest, type LeagueJoinTarget, type LeaguePreview, type LeagueState } from '../../api/leagues';
import { COMMISSIONER_ROLE_LABEL, POOL_SOURCE_LABEL, errorMessage } from './leagueUi';
import { leagueSets, leagueSetsBySource, setNames } from './ruleHelpers';
import { LeagueMark } from './LeagueLook';
import { LeagueRules } from './LeagueRules';
import { Heading } from '../shared/Heading';
import { InlineError } from '../shared/InlineError';
import { SeatAvatar } from './SeatAvatar';
import { SetBadgeRow } from '../shared/SetBadge';
import { buttonClass } from '../shared/buttonStyles';

const JOIN_CODE_LENGTH = 6;

type Props = {
    token: string;
    /** A public league to look at, or null to enter a code. */
    leagueId: string | null;
    /** Prefilled from a shared link. */
    initialCode?: string;
    onJoined: (state: LeagueState) => void;
    /** A request to join was sent or withdrawn. */
    onRequestChange?: () => void;
};

/** Panel from the right for joining a league: a public one picked from the list, or by its code.
 *  Portaled to `<body>` so the phone slide-over covers the app header. The form mounts fresh each
 *  time it opens. */
export function JoinLeaguePanel({ isOpen, onClose, ...form }: Props & { isOpen: boolean; onClose: () => void }) {
    return createPortal(
        <RightPanel
            isOpen={isOpen}
            onClose={onClose}
            title="Join a league"
            subtitle={form.leagueId ? 'Look it over, then take a seat' : 'Enter the code the commissioner shared'}
        >
            {isOpen && <JoinLeagueForm key={form.leagueId ?? 'code'} {...form} />}
        </RightPanel>,
        document.body,
    );
}

function JoinLeagueForm({ token, leagueId, initialCode = '', onJoined, onRequestChange }: Props) {
    const [code, setCode] = useState(initialCode.toUpperCase());
    const [displayName, setDisplayName] = useState('');
    // EACH LOOKUP IS STORED WITH WHAT IT WAS FOR, SO EDITING THE CODE HIDES A STALE RESULT
    const [lookup, setLookup] = useState<{ key: string; preview: LeaguePreview | null; error: string | null } | null>(null);
    const [busy, setBusy] = useState(false);
    const [actionError, setActionError] = useState<string | null>(null);

    // What's being looked up, or null until the code is complete
    const lookupKey = leagueId ?? (code.trim().length === JOIN_CODE_LENGTH ? code : null);
    useEffect(() => {
        if (!lookupKey) return;
        let cancelled = false;
        previewLeague(token, leagueId ? { leagueId } : { code: lookupKey })
            .then(preview => { if (!cancelled) setLookup({ key: lookupKey, preview, error: null }); })
            .catch(err => { if (!cancelled) setLookup({ key: lookupKey, preview: null, error: errorMessage(err) }); });
        return () => { cancelled = true; };
    }, [lookupKey, leagueId, token]);

    const current = lookupKey && lookup?.key === lookupKey ? lookup : null;
    const preview = current?.preview ?? null;
    const error = actionError ?? current?.error ?? null;

    async function run(action: () => Promise<void>) {
        setBusy(true);
        setActionError(null);
        try {
            await action();
        } catch (err) {
            setActionError(errorMessage(err));
        } finally {
            setBusy(false);
        }
    }

    const setPreview = (next: LeaguePreview) => {
        if (lookupKey) setLookup({ key: lookupKey, preview: next, error: null });
        onRequestChange?.();
    };

    const handleJoin = () => run(async () => {
        const target: LeagueJoinTarget = leagueId ? { leagueId } : { code };
        const result = await joinLeague(token, target, displayName.trim() || undefined);
        if (result.state) onJoined(result.state);
        else setPreview(result.preview);
    });

    const handleWithdraw = (shown: LeaguePreview) => run(async () => {
        await withdrawLeagueRequest(token, shown.league_id);
        setPreview({ ...shown, my_request_status: null });
    });

    return (
        <div className="flex flex-col gap-4">
            {!leagueId && (
                <FormInput
                    label="Join code"
                    value={code}
                    onChange={v => { setCode((v ?? '').toUpperCase().slice(0, JOIN_CODE_LENGTH)); setActionError(null); }}
                    placeholder="ABC123"
                />
            )}
            {lookupKey && !current && <LeaguePreviewSkeleton />}
            {preview && (
                <>
                    <LeaguePreviewDetails preview={preview} />
                    <JoinAction
                        preview={preview}
                        displayName={displayName}
                        onDisplayNameChange={setDisplayName}
                        busy={busy}
                        onJoin={handleJoin}
                        onWithdraw={() => handleWithdraw(preview)}
                    />
                </>
            )}
            {error && <InlineError size="md">{error}</InlineError>}
        </div>
    );
}

/** The league's card pool, managers and rules. */
function LeaguePreviewDetails({ preview }: { preview: LeaguePreview }) {
    const { slots, editions, settings } = preview;
    const sets = leagueSets(preview);
    // Releases are listed by edition
    const { RELEASE: _releaseSets, ...setsBySource } = leagueSetsBySource(preview);
    const openSeats = Math.max(0, settings.team_count - slots.length);
    return (
        <>
            {preview.invited_team && (
                <p className="rounded-card border border-(--divider) bg-(--background-secondary) px-3 py-2 text-[13px] text-(--text-secondary)">
                    You're invited to take over <span className="font-bold text-(--text-primary)">{preview.invited_team.name ?? 'a team'}</span>
                    {preview.invited_team.manager_name ? ` from ${preview.invited_team.manager_name}` : ', a CPU team until now'}.
                </p>
            )}
            <div className="flex items-center gap-3">
                <LeagueMark league={preview} />
                <div className="flex-1 min-w-0">
                    <Heading level="section" as="h3" fit>{preview.name}</Heading>
                    <div className="flex flex-wrap items-center gap-x-2 text-[12px] text-(--text-secondary)">
                        <SetBadgeRow sets={sets} className="flex" />
                        {preview.commissioner_name && `Run by ${preview.commissioner_name}`}
                    </div>
                </div>
            </div>

            <section className="flex flex-col gap-1.5">
                <Heading level="panel" as="h4">
                    Managers <span className="tabular-nums text-(--text-tertiary)">{slots.length}/{settings.team_count}</span>
                </Heading>
                <ul className="flex flex-col rounded-card border border-(--divider) divide-y divide-(--divider) overflow-hidden">
                    {slots.map((slot, i) => (
                        <li key={i} className="flex items-center gap-2 px-3 py-1.5 bg-(--background-secondary) text-[13px]">
                            <SeatAvatar name={slot.display_name} avatarUrl={slot.avatar_url} isCpu={slot.is_bot} size={24} />
                            <span className="flex-1 min-w-0 truncate font-semibold text-(--text-primary)">{slot.display_name}</span>
                            {slot.commissioner_role && <span className="shrink-0 text-[11px] text-(--text-tertiary)">{COMMISSIONER_ROLE_LABEL[slot.commissioner_role]}</span>}
                        </li>
                    ))}
                    {openSeats > 0 && (
                        <li className="px-3 py-1.5 text-[12px] text-(--text-tertiary)">{openSeats} open seat{openSeats === 1 ? '' : 's'}{settings.cpu_fill ? ' · CPU if nobody joins' : ''}</li>
                    )}
                </ul>
            </section>

            <section className="flex flex-col gap-1.5">
                <Heading level="panel" as="h4">Card pool</Heading>
                {(Object.keys(setsBySource) as (keyof typeof setsBySource)[]).map(source => (
                    <p key={source} className="text-[13px] text-(--text-secondary)">
                        {POOL_SOURCE_LABEL[source]} cards from the {setNames(setsBySource[source]!)} set{setsBySource[source]!.length === 1 ? '' : 's'}
                    </p>
                ))}
                <ul className="flex flex-col gap-0.5 text-[13px] text-(--text-secondary)">
                    {editions.map(edition => (
                        <li key={edition.edition_id} className="flex justify-between gap-3">
                            <span className="min-w-0 truncate">{edition.release_name} · {edition.name}</span>
                            <span className="shrink-0 tabular-nums text-(--text-tertiary)">{edition.card_count} cards</span>
                        </li>
                    ))}
                </ul>
            </section>

            <section className="flex flex-col gap-1.5">
                <Heading level="panel" as="h4">Rules</Heading>
                <LeagueRules rules={{ settings, showdown_set: preview.showdown_set, edition_ids: editions.map(edition => edition.edition_id) }} className="grid-cols-2" />
            </section>
        </>
    );
}

type JoinActionProps = {
    preview: LeaguePreview;
    displayName: string;
    onDisplayNameChange: (value: string) => void;
    busy: boolean;
    onJoin: () => void;
    onWithdraw: () => void;
};

/** Where you stand with the league, and the button for it: open it, join, ask to join, or withdraw. */
function JoinAction({ preview, displayName, onDisplayNameChange, busy, onJoin, onWithdraw }: JoinActionProps) {
    const isFull = preview.slots.length >= preview.settings.team_count;
    const joinButton = (label: string) => (
        <button type="button" onClick={onJoin} disabled={busy} className={buttonClass('primary', 'md', 'w-full')}>
            {busy ? <FaSpinner className="animate-spin" /> : <FaRightToBracket className="text-[11px]" />}
            {label}
        </button>
    );
    const note = (text: string) => <p className="text-[13px] text-(--text-secondary)">{text}</p>;

    const nameField = <FormInput label="Your name in the league" value={displayName} onChange={v => onDisplayNameChange(v ?? '')} placeholder="Defaults to your username" />;

    if (preview.invited_team) {
        if (preview.invited_team.is_mine) return note('You already run this team. This link is for whoever takes it over next.');
        return (
            <>
                {!preview.is_member && nameField}
                {preview.invited_team.name && note('You get its roster and carry on from where the season is.')}
                {joinButton('Take over this team')}
            </>
        );
    }
    if (preview.is_member) return <>{note("You're already in this league.")}{joinButton('Open league')}</>;
    if (preview.status !== 'open') return note('This league has already started.');
    if (preview.requires_approval && preview.my_request_status === 'pending') {
        return (
            <>
                {note("Request sent. You'll get a notification when the commissioner answers.")}
                <button type="button" onClick={onWithdraw} disabled={busy} className={buttonClass('secondary', 'md', 'w-full')}>
                    {busy && <FaSpinner className="animate-spin" />} Withdraw request
                </button>
            </>
        );
    }
    if (preview.requires_approval && preview.my_request_status === 'declined') return note('The commissioner declined your request to join.');
    if (isFull) return note('This league is full.');
    return (
        <>
            {nameField}
            {preview.requires_approval && note('The commissioner approves each manager before they get a seat.')}
            {joinButton(preview.requires_approval ? 'Ask to join' : 'Join league')}
        </>
    );
}

function LeaguePreviewSkeleton() {
    return (
        <div aria-hidden className="flex flex-col gap-4 animate-pulse">
            <div className="h-9 w-48 rounded-plate bg-(--background-tertiary)" />
            <div className="h-32 rounded-card bg-(--background-tertiary)" />
            <div className="h-12 rounded-card bg-(--background-tertiary)" />
            <div className="h-44 rounded-card bg-(--background-tertiary)" />
        </div>
    );
}
