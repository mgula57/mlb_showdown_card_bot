import { FaArrowRight } from 'react-icons/fa6';
import type { LeagueRuleChange } from './ruleHelpers';

/** Changed rules as "Points cap  5000 pts → 8000 pts", one line each. */
export function RuleChangeList({ changes }: { changes: LeagueRuleChange[] }) {
    return (
        <ul className="flex flex-col gap-0.5 text-[12px] text-(--text-secondary)">
            {changes.map(({ label, from, to }) => (
                <li key={label} className="flex flex-wrap items-center gap-x-1.5">
                    <span className="font-bold text-(--text-primary)">{label}</span>
                    {from} <FaArrowRight role="img" aria-label="to" className="text-[9px] text-(--text-tertiary)" /> {to}
                </li>
            ))}
        </ul>
    );
}
