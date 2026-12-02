/** Whether any of `sets` can use variable speed (2000/2001, where speed is otherwise only 10/15/20) */
export const hasVariableSpeedSet = (sets: Array<string | null | undefined>): boolean =>
    sets.some(set => set === '2000' || set === '2001');

/** Whether any of `sets` can color its chart in the team color (2004/2005; Classic and Expanded always do) */
export const hasTeamColorChartSet = (sets: Array<string | null | undefined>): boolean =>
    sets.some(set => set === '2004' || set === '2005');
