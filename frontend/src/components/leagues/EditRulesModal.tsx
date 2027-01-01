import { useState } from 'react';
import { FaCheck, FaSpinner } from 'react-icons/fa6';
import { updateLeague, type LeagueRulesSnapshot, type LeagueState } from '../../api/leagues';
import { cleanPlayerFilters } from '../../domain/playerFilters';
import { useLeagueGameRules } from '../../hooks/useLeagueGameRules';
import { useReleaseEditionOptions } from '../../hooks/useReleaseEditionOptions';
import { InlineError } from '../shared/InlineError';
import { Modal } from '../shared/Modal';
import { SoftNotice } from '../shared/SoftNotice';
import { buttonClass } from '../shared/buttonStyles';
import { LeagueRulesForm } from './LeagueRulesForm';
import { SimulationRulesSection } from './SimulationRulesSection';
import { RuleChangeList } from './RuleChangeList';
import { leagueRuleChanges, leagueRulesOf, leagueRulesProblems } from './ruleHelpers';
import { errorMessage, leaguePoolSource, setName } from './leagueUi';

type EditRulesModalProps = {
    state: LeagueState;
    token: string;
    onSaved: (state: LeagueState) => void;
    onClose: () => void;
    /** Just the simulation settings, for a season that's on but hasn't played yet. */
    isSimulationOnly?: boolean;
};

/** The commissioner changes the rules the league's next season plays by, or how the one about to start is simmed. */
export function EditRulesModal({ state, token, onSaved, onClose, isSimulationOnly = false }: EditRulesModalProps) {
    const { league, slots, entries } = state;
    const { catalog: simCatalog } = useLeagueGameRules();
    const editionOptions = useReleaseEditionOptions(token);
    // As they were when this opened. The league page keeps polling behind it
    const [before] = useState<LeagueRulesSnapshot>(() => leagueRulesOf(league));
    const [rules, setRules] = useState<LeagueRulesSnapshot>(() => ({
        ...before, settings: { ...before.settings, player_filters: cleanPlayerFilters(before.settings.player_filters) },
    }));
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const isReleasePool = leaguePoolSource(rules.settings) === 'RELEASE';
    const lockedTeams = league.status === 'open' ? null : slots.length;
    const changes = leagueRuleChanges(before, rules, simCatalog);
    const problems = isSimulationOnly ? [] : leagueRulesProblems(rules, { visibility: league.visibility, editionOptions, lockedTeams });
    const canSave = changes.length > 0 && problems.length === 0 && (isSimulationOnly || !isReleasePool || rules.edition_ids.length > 0) && !saving;

    async function save() {
        if (!canSave) return;
        setSaving(true);
        setError(null);
        try {
            // CPU teams are switched on and off in Teams, maybe since this opened
            const { cpu_fill: _cpuFill, draft_order_mode: _draftOrderMode, ...settings } = rules.settings;
            onSaved(await updateLeague(token, league.league_id, isSimulationOnly ? { settings: { game_rules: settings.game_rules } } : {
                settings,
                ...(isReleasePool ? { edition_ids: rules.edition_ids } : { showdown_set: rules.showdown_set }),
            }));
            onClose();
        } catch (err) {
            setError(errorMessage(err));
            setSaving(false);
        }
    }

    const entered = `${entries.length} team${entries.length === 1 ? ' is' : 's are'} already entered.`;
    const footer = (
        <div className="flex flex-col gap-2 w-full">
            {changes.length > 0 && <div className="max-h-32 overflow-y-auto"><RuleChangeList changes={changes} /></div>}
            {!isSimulationOnly && changes.length > 0 && entries.length > 0 && (
                <SoftNotice>
                    {rules.showdown_set !== before.showdown_set
                        ? `${entered} They're built from ${setName(before.showdown_set)} cards, so every manager will need a new team.`
                        : `${entered} Any that don't fit the new rules stay in, but the season can't start until they're fixed or swapped.`}
                </SoftNotice>
            )}
            {problems.map(problem => <InlineError key={problem} icon>{problem}</InlineError>)}
            {error && <InlineError size="md">{error}</InlineError>}
            <div className="flex justify-end gap-2">
                <button type="button" onClick={onClose} className={buttonClass('secondary', 'sm')}>Cancel</button>
                <button type="button" onClick={save} disabled={!canSave} className={buttonClass('primary', 'sm')}>
                    {saving ? <FaSpinner className="animate-spin" /> : <FaCheck className="text-[10px]" />}
                    {isSimulationOnly ? 'Save settings' : 'Save rules'}
                </button>
            </div>
        </div>
    );

    return (
        <Modal title={isSimulationOnly ? 'Edit simulation settings' : 'Edit rules'} subtitle="Everyone in the league is told when these change" onClose={onClose} footer={footer} size="md">
            <div className="flex flex-col gap-4 p-4">
                {isSimulationOnly ? (
                    <SimulationRulesSection
                        settings={rules.settings}
                        showdownSet={rules.showdown_set}
                        onChange={game_rules => setRules({ ...rules, settings: { ...rules.settings, game_rules } })}
                        isOpenByDefault
                    />
                ) : (
                    <LeagueRulesForm
                        rules={rules}
                        onChange={setRules}
                        editionOptions={editionOptions}
                        isSourceLocked
                        minTeams={slots.length}
                        lockedTeams={lockedTeams}
                    />
                )}
            </div>
        </Modal>
    );
}
