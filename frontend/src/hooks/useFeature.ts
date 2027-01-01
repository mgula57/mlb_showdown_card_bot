import { createContext, useContext } from 'react';
import type { FeatureKey } from '../api/featureFlags';

export type FeatureFlagsState = {
    features: ReadonlySet<FeatureKey>;
    /** True until we know what this viewer can use. Everything is off meanwhile. */
    isLoading: boolean;
    /** Fetch again, after an admin changes a flag. */
    refresh: () => void;
};

/** Filled by `FeatureFlagsProvider`. */
export const FeatureFlagsContext = createContext<FeatureFlagsState>({ features: new Set(), isLoading: true, refresh: () => {} });

export const useFeatureFlags = () => useContext(FeatureFlagsContext);

/** Whether the viewer can use a feature that's still being built. False while loading, and when the
 *  flags couldn't be loaded. */
export const useFeature = (key: FeatureKey): boolean => useFeatureFlags().features.has(key);
