import { useState } from 'react';
import { FaPenToSquare } from 'react-icons/fa6';
import type { LeagueState } from '../../api/leagues';
import { Heading } from '../shared/Heading';
import { buttonClass } from '../shared/buttonStyles';
import { EditRulesModal } from './EditRulesModal';
import { LeagueRules } from './LeagueRules';
import { isBetweenSeasons } from './leagueUi';

type Props = {
    state: LeagueState;
    token: string;
    onStateChange: (state: LeagueState) => void;
};

/** The rules everyone in the league plays by, which the commissioner edits here between seasons. */
export function LeagueRulesTab({ state, token, onStateChange }: Props) {
    const { league, is_commissioner: isCommissioner } = state;
    const [isEditing, setIsEditing] = useState(false);
    const canChange = isBetweenSeasons(state);
    return (
        <section className="flex flex-col gap-4">
            <div className="flex flex-col gap-1">
                <div className="flex items-center justify-between gap-3">
                    <Heading level="panel" as="h2">Rules</Heading>
                    {isCommissioner && canChange && (
                        <button type="button" onClick={() => setIsEditing(true)} className={buttonClass('secondary', 'sm')}>
                            <FaPenToSquare /> Edit rules
                        </button>
                    )}
                </div>
                {isCommissioner && !canChange && <p className="text-[12px] text-(--text-secondary)">You can change these again once the season is over.</p>}
            </div>
            <LeagueRules rules={league} updates={canChange ? league.rule_changes : undefined} isGrouped className="grid-cols-2 sm:grid-cols-3 lg:grid-cols-5" />
            {isEditing && <EditRulesModal state={state} token={token} onSaved={onStateChange} onClose={() => setIsEditing(false)} />}
        </section>
    );
}
