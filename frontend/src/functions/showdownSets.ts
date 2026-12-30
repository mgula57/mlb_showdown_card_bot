/**
 * Available MLB Showdown sets, in site order. `name` and `abbr` are what `SetBadge` prints;
 * `tone` is the set's color (red for 2000, 2001 and Classic, navy for the rest).
 */
export const showdownSets: Array<{ value: string; name: string; abbr: string; tone: 'red' | 'blue'; }> = [
    { value: "2000", name: "2000", abbr: "'00", tone: "red" },
    { value: "2001", name: "2001", abbr: "'01", tone: "red" },
    { value: "CLASSIC", name: "Classic", abbr: "CLS", tone: "red" },
    { value: "2002", name: "2002", abbr: "'02", tone: "blue" },
    { value: "2003", name: "2003", abbr: "'03", tone: "blue" },
    { value: "2004", name: "2004", abbr: "'04", tone: "blue" },
    { value: "2005", name: "2005", abbr: "'05", tone: "blue" },
    { value: "EXPANDED", name: "Expanded", abbr: "EXP", tone: "blue" },
];

/** Whether any of `sets` can use variable speed (2000/2001, where speed is otherwise only 10/15/20) */
export const hasVariableSpeedSet = (sets: Array<string | null | undefined>): boolean =>
    sets.some(set => set === '2000' || set === '2001');

/** Whether any of `sets` can color its chart in the team color (2004/2005; Classic and Expanded always do) */
export const hasTeamColorChartSet = (sets: Array<string | null | undefined>): boolean =>
    sets.some(set => set === '2004' || set === '2005');
