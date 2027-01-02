import { useState } from 'react';
import { FaPlus, FaSpinner } from 'react-icons/fa6';
import { Modal } from '../shared/Modal';
import FormInput from '../customs/FormInput';
import { useSiteSettings } from '../shared/SiteSettingsContext';
import { useLeagueLookDraft } from '../../hooks/useLeagueLookDraft';
import { useReleaseEditionOptions } from '../../hooks/useReleaseEditionOptions';
import { createLeague, DEFAULT_LEAGUE_SETTINGS, type LeagueAccess, type LeagueRulesSnapshot, type LeagueState } from '../../api/leagues';
import { VISIBILITY_LABEL, errorMessage, leaguePoolSources } from './leagueUi';
import { useCardPoolSize } from '../../hooks/useCardPoolSize';
import { CardPoolSizeNote } from './CardPoolSizeNote';
import { cardPoolPayload, leagueRulesProblems } from './ruleHelpers';
import { CpuFillField } from './CpuFillField';
import { LeagueAccessFields } from './LeagueAccessFields';
import { LeagueLookFields } from './LeagueLookFields';
import { LeagueRulesForm } from './LeagueRulesForm';
import { InlineError } from '../shared/InlineError';
import { buttonClass } from '../shared/buttonStyles';

type Props = {
    token: string;
    onCreated: (state: LeagueState) => void;
    onClose: () => void;
};

/** Create a league: name, logo and colors, whether it drafts, its card pool, and its roster rules. */
export function NewLeagueModal({ token, onCreated, onClose }: Props) {
    const editionOptions = useReleaseEditionOptions(token);
    const { userShowdownSet } = useSiteSettings();
    const [name, setName] = useState('');
    const [displayName, setDisplayName] = useState('');
    const [rules, setRules] = useState<LeagueRulesSnapshot>({ settings: DEFAULT_LEAGUE_SETTINGS, showdown_set: userShowdownSet, edition_ids: [] });
    const [access, setAccess] = useState<LeagueAccess>({ visibility: 'invite', requires_approval: false, is_listed: false });
    const look = useLeagueLookDraft();
    const [creating, setCreating] = useState(false);
    // Created, but its logo didn't upload. All that's left is to say so and open it
    const [created, setCreated] = useState<LeagueState | null>(null);
    const [error, setError] = useState<string | null>(null);

    const { settings, edition_ids: editionIds } = rules;
    const isReleasePool = leaguePoolSources(settings).includes('RELEASE');
    // Shown by the Create button, since the section with the field may be closed
    const problems = leagueRulesProblems(rules, { visibility: access.visibility, editionOptions });
    const hasPool = (!isReleasePool || editionIds.length > 0) && problems.length === 0;
    const poolSize = useCardPoolSize(token, hasPool ? cardPoolPayload(rules) : null);
    const canCreate = name.trim().length > 0 && hasPool && !poolSize.problem && !creating;

    async function handleCreate() {
        if (!canCreate) return;
        setCreating(true);
        setError(null);
        let league: LeagueState | null = null;
        try {
            league = await createLeague(token, {
                name: name.trim(),
                ...cardPoolPayload(rules),
                ...access,
                ...look.colors,
                display_name: displayName.trim() || undefined,
            });
            onCreated(await look.saveLogo(token, league.league.league_id) ?? league);
        } catch (err) {
            setCreated(league);
            setError(league ? `Your league is ready, but the logo didn't upload: ${errorMessage(err)}. You can add it from Edit look.` : errorMessage(err));
            setCreating(false);
        }
    }

    const footer = (
        <div className="flex flex-col gap-2 w-full">
            {problems.map(problem => <InlineError key={problem} icon>{problem}</InlineError>)}
            {!created && <CardPoolSizeNote {...poolSize} />}
            {error && <InlineError size="md">{error}</InlineError>}
            <div className="flex justify-end gap-2">
                {created ? (
                    <button type="button" onClick={() => onCreated(created)} className={buttonClass('primary', 'sm')}>Open league</button>
                ) : (
                    <>
                        <button type="button" onClick={onClose} className={buttonClass('secondary', 'sm')}>Cancel</button>
                        <button type="button" onClick={handleCreate} disabled={!canCreate} className={buttonClass('primary', 'sm')}>
                            {creating ? <FaSpinner className="animate-spin" /> : <FaPlus className="text-[10px]" />}
                            Create league
                        </button>
                    </>
                )}
            </div>
        </div>
    );

    return (
        <Modal title="New league" subtitle="Pick a card pool and roster rules - you'll invite people next" onClose={created ? () => onCreated(created) : onClose} footer={footer} size="md">
            <div className="flex flex-col gap-4 p-4">
                <FormInput label="League name" value={name} onChange={v => setName(v ?? '')} placeholder="Friday Night Showdown" />
                <FormInput label="Your name in the league" value={displayName} onChange={v => setDisplayName(v ?? '')} placeholder="Defaults to your username" />
                <LeagueLookFields draft={look} name={name || 'New League'} disabled={creating || !!created} />

                <LeagueRulesForm
                    rules={rules}
                    onChange={setRules}
                    editionOptions={editionOptions}
                    managers={{
                        fields: (
                            <>
                                <CpuFillField isEnabled={!!settings.cpu_fill} onChange={cpu_fill => setRules({ ...rules, settings: { ...settings, cpu_fill } })} />
                                <LeagueAccessFields access={access} onChange={patch => setAccess(prev => ({ ...prev, ...patch }))} />
                            </>
                        ),
                        summary: [!!settings.cpu_fill && 'CPU fill', VISIBILITY_LABEL[access.visibility], access.requires_approval && 'Approval'],
                    }}
                />
            </div>
        </Modal>
    );
}
