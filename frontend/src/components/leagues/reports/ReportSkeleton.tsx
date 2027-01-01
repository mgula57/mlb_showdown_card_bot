/** Stands in for a report while it loads: a row of tiles over a table. */
export function ReportSkeleton({ tiles = 4 }: { tiles?: number }) {
    return (
        <div aria-hidden className="flex flex-col gap-4 animate-pulse">
            {tiles > 0 && (
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                    {Array.from({ length: tiles }, (_, i) => <div key={i} className="h-16 rounded-card bg-(--background-tertiary)" />)}
                </div>
            )}
            <div className="h-80 rounded-card bg-(--background-tertiary)" />
        </div>
    );
}
