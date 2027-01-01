import { useEffect, useMemo, useState } from 'react';
import { deleteLeagueLogo, updateLeague, uploadLeagueLogo, type LeagueLook, type LeagueState } from '../api/leagues';
import { DEFAULT_PRIMARY_COLOR, DEFAULT_SECONDARY_COLOR } from '../api/userSettings';
import { validateTeamLogoFile } from '../api/userTeams';
import { useAuth } from '../components/auth/AuthContext';

export type LeagueColors = { primary_color: string; secondary_color: string };

/** A league's colors and logo while they're being picked. Nothing is saved until the form is, so a new
 *  logo is held as a file. Starts from `current`, or the user's own default colors. */
export function useLeagueLookDraft(current: LeagueLook | null = null) {
    const { userSettings } = useAuth();
    // As it was when the form opened. The league page keeps polling behind it
    const [before] = useState(current);
    const [picked, setPicked] = useState<Partial<LeagueColors>>({});
    // A new file, null to remove the logo, or undefined to leave it
    const [logoChange, setLogoChange] = useState<File | null | undefined>(undefined);
    const [logoError, setLogoError] = useState<string | null>(null);

    const colors: LeagueColors = {
        primary_color: picked.primary_color ?? before?.primary_color ?? userSettings?.default_primary_color ?? DEFAULT_PRIMARY_COLOR,
        secondary_color: picked.secondary_color ?? before?.secondary_color ?? userSettings?.default_secondary_color ?? DEFAULT_SECONDARY_COLOR,
    };

    const previewUrl = useMemo(() => (logoChange ? URL.createObjectURL(logoChange) : null), [logoChange]);
    useEffect(() => () => { if (previewUrl) URL.revokeObjectURL(previewUrl); }, [previewUrl]);

    const haveColorsChanged = colors.primary_color !== before?.primary_color || colors.secondary_color !== before?.secondary_color;

    function setLogo(file: File) {
        const problem = validateTeamLogoFile(file);
        setLogoError(problem);
        if (!problem) setLogoChange(file);
    }

    function removeLogo() {
        setLogoError(null);
        setLogoChange(before?.logo_url ? null : undefined);
    }

    /** Save just the logo, for a league that already has the colors. Null when it didn't change. */
    async function saveLogo(token: string, leagueId: string): Promise<LeagueState | null> {
        if (logoChange === undefined) return null;
        return logoChange ? uploadLeagueLogo(token, leagueId, logoChange) : deleteLeagueLogo(token, leagueId);
    }

    /** Save whatever changed. Null when nothing did. */
    async function save(token: string, leagueId: string): Promise<LeagueState | null> {
        const recolored = haveColorsChanged ? await updateLeague(token, leagueId, colors) : null;
        return await saveLogo(token, leagueId) ?? recolored;
    }

    return {
        colors,
        setColors: (patch: Partial<LeagueColors>) => setPicked(prev => ({ ...prev, ...patch })),
        logoUrl: logoChange === undefined ? before?.logo_url ?? null : previewUrl,
        logoError,
        setLogo,
        removeLogo,
        hasChanges: haveColorsChanged || logoChange !== undefined,
        saveLogo,
        save,
    };
}

export type LeagueLookDraft = ReturnType<typeof useLeagueLookDraft>;
