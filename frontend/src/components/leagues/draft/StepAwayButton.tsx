import { FaPersonWalkingArrowRight, FaSpinner } from 'react-icons/fa6';
import { buttonClass } from '../../shared/buttonStyles';

type Props = {
    onClick: () => void;
    isSaving: boolean;
    disabled?: boolean;
    className?: string;
};

/** Hands the drafter's picks to the CPU: in the top bar on desktop, in the teams sheet on phones. */
export function StepAwayButton({ onClick, isSaving, disabled = false, className = '' }: Props) {
    return (
        <button type="button" onClick={onClick} disabled={isSaving || disabled} className={buttonClass('secondary', 'sm', className)} title="The CPU makes all your picks until you take over again">
            {isSaving ? <FaSpinner className="animate-spin" /> : <FaPersonWalkingArrowRight />} Step away
        </button>
    );
}
