import { useState } from 'react';

/** The quiet text actions under a comment (Reply, Delete). */
export const COMMENT_ACTION_CLASS = 'text-[12px] font-semibold text-(--text-tertiary) hover:text-(--text-primary) transition-colors cursor-pointer disabled:opacity-50';

/** Deleting something that asks once, in place. `remove` throws on failure, which brings the item back with an `error`. */
export function useInlineDelete(remove: () => Promise<void>) {
    const [isConfirming, setIsConfirming] = useState(false);
    const [isDeleting, setIsDeleting] = useState(false);
    const [error, setError] = useState<string | null>(null);

    async function confirm() {
        setIsDeleting(true);
        setError(null);
        try {
            await remove();
        } catch (err) {
            setError(err instanceof Error ? err.message : "Couldn't delete that. Try again.");
            setIsDeleting(false);
            setIsConfirming(false);
        }
    }

    return { isConfirming, isDeleting, error, ask: () => setIsConfirming(true), cancel: () => setIsConfirming(false), confirm };
}
