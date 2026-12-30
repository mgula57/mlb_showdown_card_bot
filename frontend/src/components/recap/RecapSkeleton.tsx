/** Stands in for the deck's cover slide while the recap loads. */
export function RecapSkeleton() {
    return (
        <div aria-busy="true" aria-label="Loading your recap" className="h-[calc(100dvh-2.5rem)] w-full max-w-xl mx-auto flex flex-col items-center justify-center gap-5 px-5 animate-pulse">
            <div className="h-3 w-28 rounded-plate bg-(--background-tertiary)" />
            <div className="h-12 w-full max-w-sm rounded-plate bg-(--background-tertiary)" />
            <div className="h-56 w-40 rounded-trading-card bg-(--background-tertiary)" />
            <div className="h-4 w-64 rounded-plate bg-(--background-tertiary)" />
        </div>
    );
}

export default RecapSkeleton;
