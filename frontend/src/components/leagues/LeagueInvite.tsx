import { FaCheck, FaCopy, FaLink } from 'react-icons/fa6';
import { useCopyLink } from '../../hooks/useCopyLink';
import { InlineError } from '../shared/InlineError';
import { buttonClass } from '../shared/buttonStyles';

/** Copies a link to this league's page or an invite. */
export function CopyLinkButton({ path, label }: { path: string; label: string }) {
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

/** A code people join with (the league's, or one team's), and a link that fills it in. */
export function LeagueInvite({ joinCode }: { joinCode: string }) {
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
