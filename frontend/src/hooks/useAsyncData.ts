/**
 * @fileoverview Fetching with a derived loading flag, so callers never set loading state from an
 * effect.
 */
import { useEffect, useState } from 'react';

type Loader<T> = (signal: AbortSignal) => Promise<T>;

/**
 * Runs `load` whenever its identity changes, so memoize it with `useCallback` / `useMemo` on the
 * request's inputs. Pass `null` when there is nothing to fetch.
 *
 * `data` is the last successful result and stays in place while the next request is in flight, so
 * check `isLoading` / `error` if stale data shouldn't show. `delayMs` debounces the request.
 */
export function useAsyncData<T>(load: Loader<T> | null, { delayMs }: { delayMs?: number } = {}) {
    const [result, setResult] = useState<{ load: Loader<T>; data?: T; error?: unknown } | null>(null);

    useEffect(() => {
        if (!load) return;
        const controller = new AbortController();
        const run = () => load(controller.signal).then(
            data => { if (!controller.signal.aborted) setResult({ load, data }); },
            (error: unknown) => { if (!controller.signal.aborted) setResult(prev => ({ load, data: prev?.data, error })); },
        );
        const timer = delayMs ? window.setTimeout(run, delayMs) : undefined;
        if (!delayMs) run();
        return () => {
            window.clearTimeout(timer);
            controller.abort();
        };
    }, [load, delayMs]);

    const isCurrent = result?.load === load;
    return {
        data: result?.data,
        error: load && isCurrent ? result?.error : undefined,
        isLoading: !!load && !isCurrent,
    };
}
