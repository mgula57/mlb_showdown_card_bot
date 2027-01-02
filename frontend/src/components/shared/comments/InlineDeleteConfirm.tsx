import { FaSpinner } from 'react-icons/fa6';
import { COMMENT_ACTION_CLASS, type useInlineDelete } from './useInlineDelete';

type InlineDeleteConfirmProps = {
    state: ReturnType<typeof useInlineDelete>;
    question: string;
};

/** The question, and the two ways to answer it. */
export function InlineDeleteConfirm({ state, question }: InlineDeleteConfirmProps) {
    return (
        <>
            <span className="text-[12px] text-(--text-secondary)">{question}</span>
            <button type="button" onClick={state.confirm} disabled={state.isDeleting} className={`${COMMENT_ACTION_CLASS} text-(--showdown-red)! flex items-center gap-1`}>
                {state.isDeleting && <FaSpinner className="animate-spin text-[10px]" />}
                Delete
            </button>
            <button type="button" onClick={state.cancel} disabled={state.isDeleting} className={COMMENT_ACTION_CLASS}>Cancel</button>
        </>
    );
}
