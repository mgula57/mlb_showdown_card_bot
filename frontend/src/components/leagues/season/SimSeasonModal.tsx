import { useState } from 'react';
import { FaForward } from 'react-icons/fa6';
import { simSeason, type LeagueSeason, type LeagueState, type SimTarget } from '../../../api/leagues';
import { ChoiceCards, type ChoiceCardOption } from '../../shared/ChoiceCards';
import { InlineError } from '../../shared/InlineError';
import { Modal } from '../../shared/Modal';
import { buttonClass } from '../../shared/buttonStyles';
import { SimDiceRoll } from '../../team_builder/sim/SimDiceRoll';
import { currentRound, type RoundProgress } from '../../team_builder/sim/postseasonProgress';
import { LeagueStatus, StatusLine } from '../LeagueStatus';
import { errorMessage } from '../leagueUi';
import { SeasonLabel } from './SeasonLabel';

const REGULAR_TARGETS: ChoiceCardOption<SimTarget>[] = [
    { value: 'day', label: 'One day', detail: 'The next day of games' },
    { value: 'week', label: 'One week', detail: 'The next 7 days of games' },
    { value: 'month', label: 'One month', detail: 'Through the end of the month' },
    { value: 'regular_end', label: 'End of season', detail: 'Every game up to the postseason' },
    { value: 'postseason_end', label: 'To a champion', detail: 'The rest of the season and the postseason' },
];

/** How far the commissioner can sim from where the season is, naming the postseason round they'd play. */
function simTargets(round: RoundProgress | null): ChoiceCardOption<SimTarget>[] {
    if (!round) return REGULAR_TARGETS;
    const targets: ChoiceCardOption<SimTarget>[] = [
        { value: 'day', label: 'One day', detail: 'The next game of each series' },
        { value: 'round', label: `${round.gamesPlayed > 0 ? 'Finish' : 'Play'} the ${round.label}`, detail: round.round === 'WS' ? 'To a champion' : 'Every series in this round' },
    ];
    // Finishing the World Series is getting to a champion
    return round.round === 'WS' ? targets : [...targets, { value: 'postseason_end', label: 'To a champion', detail: 'Every round left' }];
}

type Props = {
    state: LeagueState;
    season: LeagueSeason;
    /** The season as far as it can be shown without spoiling a replay (`useRevealedSeason`). */
    shown: LeagueSeason | null;
    /** The games are in, and their replay is about to take this modal's place. */
    isWaitingForReplay: boolean;
    token: string;
    /** Refetches the league. */
    onChange: () => Promise<void>;
    onClose: () => void;
};

/** The commissioner plays games: how far to go, then the sim as it runs. The replay of the results opens in its place.
 *  With no replay to watch, it's back to how far to go next. Closing it doesn't stop a sim. */
export function SimSeasonModal({ state, season, shown, isWaitingForReplay, token, onChange, onClose }: Props) {
    const round = shown?.status === 'postseason' ? currentRound(shown.summary) : null;
    const targets = simTargets(round);
    const [picked, setPicked] = useState<SimTarget>('week');
    const target = targets.some(({ value }) => value === picked) ? picked : 'day';
    const [isStarting, setIsStarting] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const isRunning = season.job_status === 'running';
    const isPlaying = isStarting || isRunning || isWaitingForReplay;
    const failure = error ?? (season.job_status === 'failed' ? season.job_error : null);

    async function start() {
        setIsStarting(true);
        setError(null);
        try {
            await simSeason(token, season.league_id, season.season_number, target);
            await onChange();
        } catch (err) {
            setError(errorMessage(err));
        } finally {
            setIsStarting(false);
        }
    }

    const footer = (
        <div className="flex w-full items-center justify-end gap-2">
            {isPlaying && <p className="flex-1 text-[12px] text-(--text-secondary)">You can close this. The games keep going.</p>}
            <button type="button" onClick={onClose} className={buttonClass('secondary', 'sm')}>{isPlaying ? 'Close' : 'Cancel'}</button>
            {!isPlaying && (
                <button type="button" onClick={start} className={buttonClass('feature', 'sm')}>
                    <FaForward className="text-[11px]" /> Simulate
                </button>
            )}
        </div>
    );

    return (
        <Modal title="Simulate" onClose={onClose} footer={footer} size="md">
            <div className="flex flex-col gap-5 p-4">
                <div className="flex flex-col gap-2" aria-live="polite">
                    {isWaitingForReplay && !isRunning
                        ? <StatusLine label={<SeasonLabel season={season} />} title="Games played" progress={[1, 1]}>Getting the results ready</StatusLine>
                        : <LeagueStatus state={state} shown={shown} />}
                </div>
                {isPlaying ? (
                    // About as tall as the choices, so the modal doesn't jump
                    <div className="flex items-center justify-center min-h-44 pt-8"><SimDiceRoll /></div>
                ) : (
                    <>
                        <ChoiceCards label="How far to play" options={targets} value={target} onChange={setPicked} />
                        <p className="text-[12px] text-(--text-secondary)">Managers can change their lineups between sims, but not while one is running.</p>
                        {failure && <InlineError size="md">{failure}</InlineError>}
                    </>
                )}
            </div>
        </Modal>
    );
}
