import { useCallback, useState } from 'react';
import { fetchAdminFeatures, setFeatureAudience, type AdminFeature, type FeatureAudience, type FeatureKey } from '../../api/featureFlags';
import { useAsyncData } from '../../hooks/useAsyncData';
import { useFeatureFlags } from '../../hooks/useFeature';
import { ChoiceCards, type ChoiceCardOption } from '../shared/ChoiceCards';
import { Heading } from '../shared/Heading';
import { InlineError } from '../shared/InlineError';
import { RetryableError } from '../shared/RetryableError';

const AUDIENCES: ChoiceCardOption<FeatureAudience>[] = [
    { value: 'off', label: 'Off', detail: 'Hidden for everyone' },
    { value: 'admins', label: 'Admins only', detail: 'Hidden for everyone else' },
    { value: 'everyone', label: 'Everyone', detail: 'Released' },
];

const PANEL_CLASS = 'rounded-card border border-(--divider) bg-(--background-secondary) p-4 sm:p-5';

/** Who can use each feature that's still being built. A pick saves right away. */
export function FeaturesTab({ token }: { token: string }) {
    const { refresh } = useFeatureFlags();
    const [retryCount, setRetryCount] = useState(0);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- retryCount gives a retry a new loader
    const load = useCallback(() => fetchAdminFeatures(token), [token, retryCount]);
    const { data, error, isLoading } = useAsyncData(load);
    // What the last save came back with, newer than `data`
    const [saved, setSaved] = useState<AdminFeature[] | null>(null);
    const [saving, setSaving] = useState<{ key: FeatureKey; audience: FeatureAudience } | null>(null);
    const [saveError, setSaveError] = useState<{ key: FeatureKey; message: string } | null>(null);
    const features = saved ?? data;

    async function pick(feature: AdminFeature, audience: FeatureAudience) {
        if (audience === feature.audience) return;
        setSaving({ key: feature.key, audience });
        setSaveError(null);
        try {
            setSaved(await setFeatureAudience(feature.key, audience, token));
            refresh();
        } catch (err) {
            setSaveError({ key: feature.key, message: err instanceof Error ? err.message : "Couldn't save. Try again." });
        } finally {
            setSaving(null);
        }
    }

    if (!features) {
        if (error && !isLoading) {
            return <RetryableError onRetry={() => setRetryCount(count => count + 1)}>{error instanceof Error ? error.message : "Couldn't load features."}</RetryableError>;
        }
        return (
            <div className="flex flex-col gap-3" aria-busy="true">
                {[0, 1].map(row => <div key={row} className={`${PANEL_CLASS} h-44 animate-pulse`} />)}
            </div>
        );
    }

    return (
        <div className="flex flex-col gap-3">
            <p className="text-[13px] text-(--text-tertiary)">Changes reach everyone within about a minute. Pages that are already open need a reload.</p>
            {features.map(feature => (
                <section key={feature.key} className={`${PANEL_CLASS} flex flex-col gap-3`}>
                    <div>
                        <Heading level="panel">{feature.label}</Heading>
                        <p className="mt-1 text-[13px] text-(--text-secondary)">{feature.description}</p>
                    </div>
                    <ChoiceCards
                        label="Who can use it"
                        options={AUDIENCES}
                        value={feature.audience}
                        onChange={audience => pick(feature, audience)}
                        savingValue={saving?.key === feature.key ? saving.audience : null}
                        disabled={!!saving}
                    />
                    {saveError?.key === feature.key && <InlineError>{saveError.message}</InlineError>}
                    {feature.updated_at && (
                        <p className="text-[11px] text-(--text-tertiary)">Changed {new Date(feature.updated_at).toLocaleString()}</p>
                    )}
                </section>
            ))}
        </div>
    );
}
