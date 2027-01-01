import { useState } from 'react';
import { FaPlay, FaSpinner } from 'react-icons/fa6';
import { runItBack, startDraft, type League } from '../../api/leagues';
import { useLeagueGameRules } from '../../hooks/useLeagueGameRules';
import { ChoiceCards, type ChoiceCardOption } from '../shared/ChoiceCards';
import { InlineError } from '../shared/InlineError';
import { Modal } from '../shared/Modal';
import { buttonClass } from '../shared/buttonStyles';
import { errorMessage } from './leagueUi';
import { leagueRuleUpdates } from './ruleHelpers';

type NextTeams = 'keep' | 'draft';

const CHOICES: ChoiceCardOption<NextTeams>[] = [
    { value: 'keep', label: 'Keep the same teams', detail: 'Every roster and lineup carries over' },
    { value: 'draft', label: 'Hold a new draft', detail: 'Everyone starts from an empty team' },
];

type Props = {
    league: League;
    seasonNumber: number;
    token: string;
    /** The season was made with last season's teams. */
    onKept: () => Promise<void>;
    /** Its draft is under way. */
    onDraftStarted: () => Promise<void> | void;
    onClose: () => void;
};

/** How a draft league starts its next season: with the teams it has, or a new draft. Leagues of brought teams don't
 *  need to ask, since theirs carry over unless a manager changes one. */
export function NextSeasonModal({ league, seasonNumber, token, onKept, onDraftStarted, onClose }: Props) {
    const { catalog: simCatalog } = useLeagueGameRules();
    const [teams, setTeams] = useState<NextTeams>('keep');
    const [isStarting, setIsStarting] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const hasNewRules = leagueRuleUpdates(league, league.rule_changes, simCatalog).length > 0;
    const isDraft = teams === 'draft';

    async function start() {
        setIsStarting(true);
        setError(null);
        try {
            await (isDraft ? startDraft(token, league.league_id, seasonNumber) : runItBack(token, league.league_id));
            onClose();
            await (isDraft ? onDraftStarted() : onKept());
        } catch (err) {
            setError(errorMessage(err));
            setIsStarting(false);
        }
    }

    const footer = (
        <div className="flex w-full items-center justify-end gap-2">
            <button type="button" onClick={onClose} className={buttonClass('secondary', 'sm')}>Cancel</button>
            <button type="button" onClick={start} disabled={isStarting} className={buttonClass('feature', 'sm')}>
                {isStarting ? <FaSpinner className="animate-spin" /> : <FaPlay className="text-[11px]" />} {isDraft ? 'Start draft' : `Start season ${seasonNumber}`}
            </button>
        </div>
    );

    return (
        <Modal title={`Season ${seasonNumber}`} onClose={onClose} footer={footer} size="md">
            <div className="flex flex-col gap-4 p-4">
                <ChoiceCards label="Teams" options={CHOICES} value={teams} onChange={setTeams} disabled={isStarting} />
                <p className="text-[12px] text-(--text-secondary)">
                    {isDraft ? `The draft ${hasNewRules ? "uses the league's new rules" : 'keeps the same rules'} and starts right away.`
                        : hasNewRules ? "These teams were drafted under last season's rules, so they play by those again. Your rule changes wait for the next draft."
                        : 'The rules stay the same. Managers can set their lineups before the first game.'}
                </p>
                {error && <InlineError size="md">{error}</InlineError>}
            </div>
        </Modal>
    );
}
