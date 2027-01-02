import { SetBadge, type SetBadgeSize } from './SetBadge';
import { showdownSets } from '../../functions/showdownSets';

/**
 * A set as a `CustomSelect` / `MultiSelect` option. `compact` adds the abbreviated badge for the
 * button at narrow widths; only use it inside an `@container`, since the swap is a container query, or
 * with `CustomSelect`'s `isCompact`.
 */
// eslint-disable-next-line react-refresh/only-export-components -- builds option objects, not a component
export const setSelectOption = (set: string, { label = '', compact = false, size = 'md' }: { label?: string; compact?: boolean; size?: SetBadgeSize } = {}) => ({
    value: set,
    label,
    icon: <SetBadge set={set} size={size} />,
    ...(compact && { iconCompact: <SetBadge set={set} size={size} abbreviated /> }),
});

/** Every set as `CustomSelect` options, in site order. */
export const SET_SELECT_OPTIONS = showdownSets.map(s => setSelectOption(s.value));
/** Large badges, for the account set picker. */
export const SET_SELECT_OPTIONS_LG = showdownSets.map(s => setSelectOption(s.value, { size: 'lg' }));

/** Large badges with a short form, for the header's set picker (`isCompact` on phones). */
export const SET_SELECT_OPTIONS_HEADER = showdownSets.map(s => setSelectOption(s.value, { size: 'lg', compact: true }));
