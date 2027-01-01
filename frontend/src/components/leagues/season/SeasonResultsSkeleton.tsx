/** Stands in for the results while they load, or while their replay plays over a page just opened. */
export function SeasonResultsSkeleton() {
    return (
        <div aria-hidden className="flex flex-col gap-3 animate-pulse">
            <div className="h-10 rounded-plate bg-(--background-tertiary)" />
            <div className="h-96 rounded-card bg-(--background-tertiary)" />
        </div>
    );
}
