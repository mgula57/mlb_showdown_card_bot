import { FaDiceD20 } from 'react-icons/fa6';
import { changedRuleKeys, defaultChoices, ruleValueLabel, type RuleChoices } from '../../api/gameRules';
import { leagueGameRules, type LeagueSettings } from '../../api/leagues';
import { useLeagueGameRules } from '../../hooks/useLeagueGameRules';
import FormSection from '../customs/FormSection';
import { formSectionSummary } from '../customs/FormSectionSummary';
import { GameRuleList, GameRulesFieldsSkeleton } from '../games/rules/GameRulesFields';
import { InlineError } from '../shared/InlineError';
import { isSimRuleInSet } from './ruleHelpers';

type Props = {
    settings: LeagueSettings;
    /** The set the league's cards are from, which decides whether icons can be played. */
    showdownSet: string;
    onChange: (gameRules: RuleChoices) => void;
    isOpenByDefault?: boolean;
};

/** What a league's games are simmed under, in its rules form. */
export function SimulationRulesSection({ settings, showdownSet, onChange, isOpenByDefault = false }: Props) {
    const { catalog, error } = useLeagueGameRules();
    const rules = (catalog ?? []).filter(rule => isSimRuleInSet(rule, showdownSet));
    const choices: RuleChoices = { ...defaultChoices(rules), ...leagueGameRules(settings) };
    const changedKeys = changedRuleKeys(rules, choices);
    const summary = changedKeys.length === 0 ? ['Standard'] : rules
        .filter(rule => changedKeys.includes(rule.key))
        .map(rule => `${rule.label}: ${ruleValueLabel(rule, choices[rule.key])}`);
    return (
        <FormSection
            title="Simulation"
            icon={<FaDiceD20 />}
            isOpenByDefault={isOpenByDefault}
            childrenWhenClosed={catalog ? formSectionSummary(summary.map(value => ({ value, label: value }))) : undefined}
            onReset={changedKeys.length > 0 ? () => onChange(defaultChoices(rules)) : undefined}
        >
            {catalog
                ? <GameRuleList rules={rules} value={choices} onChange={onChange} />
                : <div className="col-span-full">{error ? <InlineError>{`${error}. These stay as they are.`}</InlineError> : <GameRulesFieldsSkeleton rows={5} />}</div>}
        </FormSection>
    );
}
