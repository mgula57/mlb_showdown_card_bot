import type { ReactNode } from 'react';
import type { FeatureKey } from '../../api/featureFlags';
import { useFeatureFlags } from '../../hooks/useFeature';
import { buttonClass } from './buttonStyles';
import { EmptyState } from './EmptyState';

type FeatureGateProps = {
    feature: FeatureKey;
    /** The feature as a sentence starts with it ("Live games"). */
    name: string;
    onBack: () => void;
    /** Shown until we know whether the viewer has the feature. */
    loading?: ReactNode;
    children: ReactNode;
};

/** A page that only some viewers can use yet, for links that land on it directly. Anyone else is told
 *  it isn't available. Buttons that lead there check `useFeature` instead. */
export function FeatureGate({ feature, name, onBack, loading = null, children }: FeatureGateProps) {
    const { features, isLoading } = useFeatureFlags();
    if (features.has(feature)) return children;
    if (isLoading) return loading;
    return (
        <EmptyState
            title="NOT AVAILABLE YET."
            className="min-h-[60vh] justify-center"
            action={<button type="button" onClick={onBack} className={buttonClass('primary')}>Go to Team Builder</button>}
        >
            {name} aren't open to your account yet. Check back soon.
        </EmptyState>
    );
}
