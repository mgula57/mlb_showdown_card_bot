import { useState } from 'react';
import { FaPenToSquare } from 'react-icons/fa6';
import type { LeagueState } from '../../api/leagues';
import { Heading } from '../shared/Heading';
import { buttonClass } from '../shared/buttonStyles';
import { EditRulesModal } from './EditRulesModal';
import { LeagueRules } from './LeagueRules';
import { isBeforeFirstGame, isBetweenSeasons } from './leagueUi';

type Props = {
    state: LeagueState;
    token: string;
    onStateChange: (state: LeagueState) => void;
};

/** The rules everyone in the league plays by, which the commissioner edits here between seasons. How games are simmed can change
 *  until a season's first one is played. */
export function LeagueRulesTab({ state, token, onStateChange }: Props) {
    const { league, is_commissioner: isCommissioner } = state;
    // Set as it opens, so a season starting behind it doesn't swap the form
    const [isSimulationOnly, setIsSimulationOnly] = useState(false);
    const [isEditing, setIsEditing] = useState(false);
    const canChangeAll = isBetweenSeasons(state);
    const canChangeSim = isBeforeFirstGame(state);
    const canChange = canChangeAll || canChangeSim;
    function openEditor() {
        setIsSimulationOnly(!canChangeAll);
        setIsEditing(true);
    }

    return (
        <section className="flex flex-col gap-4">
            <div className="flex flex-col gap-1">
                <div className="flex items-center justify-between gap-3">
                    <Heading level="panel" as="h2">Rules</Heading>
                    {isCommissioner && canChange && (
                        <button type="button" onClick={openEditor} className={buttonClass('secondary', 'sm')}>
                            <FaPenToSquare /> {canChangeAll ? 'Edit rules' : 'Edit simulation'}
                        </button>
                    )}
                </div>
                {isCommissioner && !canChangeAll && (
                    <p className="text-[12px] text-(--text-secondary)">
                        {canChangeSim
                            ? 'You can change the simulation settings until the first game is played, and the rest once the season is over.'
                            : 'You can change these again once the season is over.'}
                    </p>
                )}
            </div>
            <LeagueRules rules={league} updates={canChange ? league.rule_changes : undefined} isGrouped className="grid-cols-2 sm:grid-cols-3 lg:grid-cols-5" />
            {isEditing && <EditRulesModal state={state} token={token} onSaved={onStateChange} onClose={() => setIsEditing(false)} isSimulationOnly={isSimulationOnly} />}
        </section>
    );
}
