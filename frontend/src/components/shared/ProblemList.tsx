import { FaXmark } from 'react-icons/fa6';

/** What keeps something from being used, one line each. */
export function ProblemList({ problems }: { problems: string[] }) {
    if (problems.length === 0) return null;
    return (
        <ul className="flex flex-col gap-0.5">
            {problems.map(problem => (
                <li key={problem} className="flex items-start gap-1.5 text-[11px] text-(--red)">
                    <FaXmark className="text-[10px] mt-0.5 shrink-0" /> {problem}
                </li>
            ))}
        </ul>
    );
}
