import { useState } from 'react';
import { FaPenToSquare } from 'react-icons/fa6';
import type { LeagueState } from '../../api/leagues';
import { Heading } from '../shared/Heading';
import { Tabs } from '../shared/Tabs';
import { buttonClass } from '../shared/buttonStyles';
import { EditRulesModal } from './EditRulesModal';
import { LeagueRuleGroupTiles, LeagueRuleUpdates } from './LeagueRules';
import { isBeforeFirstGame, isBetweenSeasons } from './leagueUi';
import { RULE_GROUPS, isSimulationGroup, ruleGroupLabel, type LeagueRuleGroup } from './ruleHelpers';

type Props = {
    state: LeagueState;
    token: string;
    onStateChange: (state: LeagueState) => void;
    /** The group of rules showing, from the URL. Anything unknown shows the first. */
    view: string | undefined;
    onViewChange: (view: LeagueRuleGroup) => void;
};

/** The rules everyone in the league plays by, a tab for each group, which the commissioner edits one group at a time between
 *  seasons. How games are simmed can change until a season's first one is played. */
export function LeagueRulesTab({ state, token, onStateChange, view, onViewChange }: Props) {
    const { league, is_commissioner: isCommissioner } = state;
    const group = RULE_GROUPS.find(({ id }) => id === view)?.id ?? RULE_GROUPS[0].id;
    const [editing, setEditing] = useState<LeagueRuleGroup | null>(null);
    const canChangeAll = isBetweenSeasons(state);
    const canChangeSim = isBeforeFirstGame(state);

    return (
        <section className="flex flex-col gap-4">
            <div className="flex flex-col gap-1">
                <Heading level="panel" as="h2">Rules</Heading>
                {isCommissioner && !canChangeAll && (
                    <p className="text-[12px] text-(--text-secondary)">
                        {canChangeSim
                            ? 'You can change the last three tabs, how games are simmed, until the first game is played, and the rest once the season is over.'
                            : 'You can change these again once the season is over.'}
                    </p>
                )}
            </div>
            {(canChangeAll || canChangeSim) && <LeagueRuleUpdates rules={league} updates={league.rule_changes ?? []} />}
            <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2 border-b border-(--divider)">
                <Tabs<LeagueRuleGroup> tabs={RULE_GROUPS} value={group} onChange={onViewChange} size="sm" hideBorder className="max-w-full" />
                {isCommissioner && (canChangeAll || (canChangeSim && isSimulationGroup(group))) && (
                    <button type="button" onClick={() => setEditing(group)} className={buttonClass('secondary', 'sm', 'mb-1.5')}>
                        <FaPenToSquare /> Edit {ruleGroupLabel(group)}
                    </button>
                )}
            </div>
            <LeagueRuleGroupTiles rules={league} group={group} className="grid-cols-2 sm:grid-cols-3 lg:grid-cols-5" />
            {editing && <EditRulesModal state={state} token={token} group={editing} onSaved={onStateChange} onClose={() => setEditing(null)} />}
        </section>
    );
}
