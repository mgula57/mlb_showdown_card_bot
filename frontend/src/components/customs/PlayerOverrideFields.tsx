/**
 * @fileoverview PlayerOverrideFields - the Player section's overrides: which card to build (Type)
 * and which club's part of the season (Team), tucked behind an "Overrides" toggle that shows the
 * active overrides while closed. Rules live in domain/playerOverrides.ts.
 */

import { useEffect, useState } from 'react';
import { FaChevronDown } from 'react-icons/fa6';
import FormDropdown from './FormDropdown';
import { InfoTooltip } from '../shared/InfoTooltip';
import { NewBadge } from '../shared/NewBadge';
import { Coachmark } from '../shared/Coachmark';
import { FIELD_LABEL_CLASS } from '../shared/fieldStyles';
import { choiceClass } from '../shared/choiceStyles';
import { fetchPlayerSeasonClubs, fetchSeasonClubs, type PlayerSeasonClub, type Team } from '../../api/mlbAPI';
import { TWO_WAY_SETS_LABEL } from '../../domain/twoWay';
import {
    PLAYER_TYPE_CHOICES, PLAYER_TYPE_LABELS, typeChoiceFormFields, type PlayerTypeChoice,
} from '../../domain/playerOverrides';

type PlayerOverrideFieldsProps = {
    /** The type the build uses (Auto already resolved to Two-Way for known two-way players) */
    typeChoice: PlayerTypeChoice;
    isTwoWaySetSupported: boolean;
    onTypeChange: (fields: ReturnType<typeof typeChoiceFormFields>) => void;
    /** Season whose clubs the Team field lists. Null hides the field (multi-year, splits, MiLB) */
    season: string | null;
    /** Picked club's Baseball Reference code, or null for Auto */
    teamOverride: string | null;
    onTeamChange: (teamOverride: string | null) => void;
    /** Picked player's id, else the typed name: lists the clubs he played for that season first */
    playerId: string | null;
    playerName: string;
    /** Suffixes just moved out of the name ('"(Pitcher)"'), shown once as a tip on this menu */
    movedSuffixesNotice: string | null;
    onMovedSuffixesNoticeDismiss: () => void;
};

const AUTO_TEAM = '';

export default function PlayerOverrideFields({
    typeChoice, isTwoWaySetSupported, onTypeChange, season, teamOverride, onTeamChange, playerId, playerName,
    movedSuffixesNotice, onMovedSuffixesNoticeDismiss,
}: PlayerOverrideFieldsProps) {

    // Shown while closed, so an override never goes unseen. Opens on load when one is set.
    const activeSummary = [
        typeChoice !== 'AUTO' ? PLAYER_TYPE_LABELS[typeChoice] : null,
        teamOverride,
    ].filter(Boolean).join(' · ');
    const [isOpen, setIsOpen] = useState(() => !!activeSummary);
    // The one-time tip holds the menu open so it points at what moved
    const isPanelOpen = isOpen || !!movedSuffixesNotice;
    const [toggleElement, setToggleElement] = useState<HTMLButtonElement | null>(null);
    // Clubs only load once the menu is open, so the builder doesn't look them up for every name
    const lookupSeason = isPanelOpen ? season : null;

    // The season's clubs, keyed by season so a slow answer for an old year never applies
    const [seasonClubs, setSeasonClubs] = useState<{ season: string; clubs: Team[] } | null>(null);
    useEffect(() => {
        if (!lookupSeason) return;
        let isCurrent = true;
        fetchSeasonClubs(lookupSeason)
            .then(clubs => { if (isCurrent) setSeasonClubs({ season: lookupSeason, clubs }); })
            .catch(() => { if (isCurrent) setSeasonClubs({ season: lookupSeason, clubs: [] }); });
        return () => { isCurrent = false; };
    }, [lookupSeason]);
    const clubs = seasonClubs?.season === season ? seasonClubs.clubs : null;

    // The clubs the player appeared for that season, once a picked id or a typed name settles
    const trimmedName = playerName.trim();
    const playerLookupKey = lookupSeason && (playerId || trimmedName.length >= 3)
        ? `${lookupSeason}|${playerId ?? trimmedName.toLowerCase()}` : null;
    const [playerClubs, setPlayerClubs] = useState<{ key: string; clubs: PlayerSeasonClub[] | null } | null>(null);
    useEffect(() => {
        if (!playerLookupKey || !lookupSeason) return;
        const controller = new AbortController();
        const timer = setTimeout(() => {
            fetchPlayerSeasonClubs({ season: lookupSeason, playerId, name: trimmedName }, controller.signal)
                .then(clubs => setPlayerClubs({ key: playerLookupKey, clubs }))
                .catch(() => { /* aborted or offline: every club stays listed */ });
        }, playerId ? 0 : 400);
        return () => { clearTimeout(timer); controller.abort(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [playerLookupKey]);
    const playedFor = (playerClubs?.key === playerLookupKey ? playerClubs?.clubs : null) ?? [];

    // Only his clubs, by club code with games played. Without a match (name not archived, or shared
    // by two players), every club that season.
    const clubOptions: { value: string; label: string }[] = playedFor.length
        ? playedFor.map(club => ({ value: club.team, label: `${club.team} · ${club.games} G` }))
        : (clubs ?? [])
            .map(club => ({ value: club.bref_team_id!, label: club.bref_team_id! }))
            .sort((a, b) => a.label.localeCompare(b.label));
    // A club typed into the name ("(TEX)") before the list loads, or that the list doesn't have
    if (teamOverride && !clubOptions.some(option => option.value === teamOverride)) {
        clubOptions.unshift({ value: teamOverride, label: teamOverride });
    }

    return (
        <div className="col-span-full space-y-3">
            <button
                type="button"
                ref={setToggleElement}
                onClick={() => setIsOpen(!isPanelOpen)}
                aria-expanded={isPanelOpen}
                className="group flex w-full items-center gap-1.5 text-left cursor-pointer"
            >
                <span className={`${FIELD_LABEL_CLASS} inline-flex items-center gap-1.5 group-hover:text-(--text-secondary)`}>
                    Overrides <NewBadge />
                </span>
                {!isPanelOpen && activeSummary && (
                    <span title={activeSummary} className="min-w-0 truncate text-[11px] font-semibold text-(--text-secondary)">{activeSummary}</span>
                )}
                <FaChevronDown className={`ml-auto shrink-0 text-[10px] text-(--text-tertiary) opacity-60 group-hover:opacity-100 transition-transform ${isPanelOpen ? 'rotate-180' : ''}`} />
            </button>

            {movedSuffixesNotice && (
                <Coachmark
                    anchor={toggleElement}
                    placement="top"
                    title="Overrides have a menu now"
                    onDismiss={() => { setIsOpen(true); onMovedSuffixesNoticeDismiss(); }}
                >
                    {movedSuffixesNotice} moved out of the name and into Overrides. Set Type (Hitter, Pitcher, Two-Way) and Team here from now on.
                </Coachmark>
            )}

            {isPanelOpen && (<>
                <div className="space-y-1">
                    <div className={`${FIELD_LABEL_CLASS} inline-flex items-center gap-1.5`}>
                        Type
                        <InfoTooltip text="Build any player as a hitter, a pitcher, or a two-way card with both sides (points are the two sides added together). Auto builds his usual card, or Two-Way for two-way players. The season needs plate appearances for a hitting card and innings for a pitching card." />
                    </div>
                    <div className="flex gap-1" role="group" aria-label="Card type">
                        {PLAYER_TYPE_CHOICES.map(choice => {
                            const isUnavailable = choice === 'TWO_WAY' && !isTwoWaySetSupported;
                            return (
                                <button
                                    key={choice}
                                    type="button"
                                    disabled={isUnavailable}
                                    title={isUnavailable ? `Two-way cards are available for the ${TWO_WAY_SETS_LABEL} sets` : undefined}
                                    aria-pressed={typeChoice === choice}
                                    onClick={() => onTypeChange(typeChoiceFormFields(choice))}
                                    className={choiceClass(typeChoice === choice, 'sm', 'flex-1')}
                                >
                                    {PLAYER_TYPE_LABELS[choice]}
                                </button>
                            );
                        })}
                    </div>
                </div>

                {season && (
                    <FormDropdown
                        label={
                            <span className="inline-flex items-center gap-1.5">
                                Team
                                <InfoTooltip text="Use only his stats with one club, for a player who changed teams during the season. Auto uses the whole season." />
                            </span>
                        }
                        isChanged={!!teamOverride}
                        options={[{ value: AUTO_TEAM, label: 'Auto' }, ...clubOptions]}
                        selectedOption={teamOverride ?? AUTO_TEAM}
                        onChange={(value) => onTeamChange(value === AUTO_TEAM ? null : value)}
                        disabled={clubs === null}
                    />
                )}
            </>)}
        </div>
    );
}
