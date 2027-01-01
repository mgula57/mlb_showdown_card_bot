/**
 * @fileoverview Feature flags: who can use features that are still being built. Mirrors
 * `core/feature_flags.py` and the routes in `mlb_showdown_bot/api/feature_flags.py`. Components ask
 * `useFeature`; only the admin dashboard sees audiences.
 */
import { authHeaders, request } from "./http";

/** Every flag's key (`Feature` on the server). */
export type FeatureKey = "live_games" | "faceoffs";

/** Who can use a feature (`FeatureAudience`). */
export type FeatureAudience = "off" | "admins" | "everyone";

/** A flag as the admin dashboard shows it. */
export type AdminFeature = {
    key: FeatureKey;
    label: string;
    description: string;
    audience: FeatureAudience;
    /** Null while it's never been changed from its default. */
    updated_at: string | null;
};

/** The features the viewer can use. */
export async function fetchFeatures(token?: string): Promise<FeatureKey[]> {
    return (await request<{ features: FeatureKey[] }>("/features", { headers: authHeaders(token) }, "Failed to load features")).features;
}

export async function fetchAdminFeatures(token: string): Promise<AdminFeature[]> {
    return (await request<{ features: AdminFeature[] }>("/admin/features", { headers: authHeaders(token) }, "Failed to load features")).features;
}

/** Changes who can use a feature. Resolves to every feature. */
export async function setFeatureAudience(key: FeatureKey, audience: FeatureAudience, token: string): Promise<AdminFeature[]> {
    return (await request<{ features: AdminFeature[] }>(`/admin/features/${key}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json", ...authHeaders(token) },
        body: JSON.stringify({ audience }),
    }, "Failed to save the feature")).features;
}
