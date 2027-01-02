import { FaDiceD20 } from 'react-icons/fa6';
import { changedRuleKeys, defaultChoices, ruleValueLabel, type RuleChoices, type RulePart } from '../../api/gameRules';
import { leagueGameRules, type LeagueSettings } from '../../api/leagues';
import { useLeagueGameRules } from '../../hooks/useLeagueGameRules';
import FormSection from '../customs/FormSection';
import { formSectionSummary } from '../customs/FormSectionSummary';
import { GameRulesFields, GameRulesFieldsSkeleton } from '../games/rules/GameRulesFields';
import { InlineError } from '../shared/InlineError';
import { isSimRuleInSet } from './ruleHelpers';

type Props = {
    settings: LeagueSettings;
    /** The sets the league's cards are from, which decide whether icons can be played. */
    sets: string[];
    onChange: (gameRules: RuleChoices) => void;
    /** Just this part's settings, with no section around them: for a modal that's only these. */
    part?: RulePart['key'];
};

/** What a league's games are simmed under, in its rules form. */
export function SimulationRulesSection({ settings, sets, onChange, part }: Props) {
    const { catalog, error } = useLeagueGameRules();
    const rules = (catalog ?? []).filter(rule => isSimRuleInSet(rule, sets));
    const choices: RuleChoices = { ...defaultChoices(rules), ...leagueGameRules(settings) };
    const changedKeys = changedRuleKeys(rules, choices);
    const summary = changedKeys.length === 0 ? ['Standard'] : rules
        .filter(rule => changedKeys.includes(rule.key))
        .map(rule => `${rule.label}: ${ruleValueLabel(rule, choices[rule.key])}`);
    const fields = catalog
        ? <GameRulesFields catalog={part ? rules.filter(rule => rule.section.part.key === part) : rules} value={choices} onChange={onChange} />
        : error ? <InlineError>{`${error}. These stay as they are.`}</InlineError> : <GameRulesFieldsSkeleton />;
    if (part) return fields;
    return (
        <FormSection
            title="Simulation"
            icon={<FaDiceD20 />}
            childrenWhenClosed={catalog ? formSectionSummary(summary.map(value => ({ value, label: value }))) : undefined}
            onReset={changedKeys.length > 0 ? () => onChange(defaultChoices(rules)) : undefined}
        >
            <div className="col-span-full">{fields}</div>
        </FormSection>
    );
}
