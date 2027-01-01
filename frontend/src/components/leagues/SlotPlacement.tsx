import { useMemo, useState } from 'react';
import { FaCheck, FaPenToSquare, FaSpinner } from 'react-icons/fa6';
import type { LeagueSettings, LeagueSlot, LeagueSlotPlacement, MlbClub } from '../../api/leagues';
import SetMultiSelect from '../cards/SetMultiSelect';
import CustomSelect from '../shared/CustomSelect';
import { buttonClass } from '../shared/buttonStyles';
import { isMlbScheduleLeague } from './leagueUi';

type SlotPlacementProps = {
    slot: LeagueSlot;
    slots: LeagueSlot[];
    settings: LeagueSettings;
    clubs: MlbClub[];
    /** The commissioner between seasons: any of it, including swapping two teams' clubs. */
    canEdit: boolean;
    /** The team's manager before the first season: a club nobody has yet. */
    canPickClub: boolean;
    isBusy: boolean;
    onChange: (placement: LeagueSlotPlacement) => void;
};

/** Where a team sits in the league: its MLB club, its division, and whose cards it may use, whichever the
 *  league's settings call for. Plain text for anyone who can't change it, and nothing if none apply.
 *  Sits in a team's row: on its own line, or inline once the row's container is wide enough.
 *  Card limits can name several clubs, so those leagues always get the line. */
export function SlotPlacement({ slot, slots, settings, clubs, canEdit, canPickClub, isBusy, onChange }: SlotPlacementProps) {
    const usesClub = isMlbScheduleLeague(settings);
    const divisions = settings.divisions ?? [];
    const limitsCards = settings.card_team_limit === 'custom';
    const [draftTeams, setDraftTeams] = useState<string[] | null>(null);

    const clubOptions = useMemo(() => {
        const holderByClub = new Map(slots.filter(other => other.slot_id !== slot.slot_id && other.mlb_club).map(other => [other.mlb_club, other.display_name]));
        return clubs
            .filter(club => canEdit || !holderByClub.has(club.abbreviation))
            .map(club => {
                const holder = holderByClub.get(club.abbreviation);
                return {
                    value: club.abbreviation, label: club.abbreviation, group: club.division,
                    trailing: holder && <span className="text-[11px] text-(--text-tertiary)">swap with {holder}</span>,
                };
            });
    }, [clubs, slots, slot.slot_id, canEdit]);

    const readOnlyNotes = [
        usesClub && !(canEdit || canPickClub) && slot.mlb_club,
        divisions.length > 0 && !canEdit && slot.division,
        limitsCards && !canEdit && slot.card_teams.length > 0 && `${slot.card_teams.join(', ')} cards only`,
    ].filter(note => !!note);
    const showsFields = canEdit ? usesClub || divisions.length > 0 || limitsCards : usesClub && canPickClub;
    if (!showsFields && readOnlyNotes.length === 0) return null;

    return (
        <div className={`order-last basis-full flex flex-wrap items-center gap-2 pl-11 ${limitsCards ? '' : '@3xl:order-none @3xl:basis-52 @3xl:flex-nowrap @3xl:pl-0'}`}>
            {readOnlyNotes.length > 0 && <span className="text-[12px] text-(--text-secondary)">{readOnlyNotes.join(' · ')}</span>}
            {usesClub && (canEdit || canPickClub) && (
                <CustomSelect
                    value={slot.mlb_club ?? ''}
                    onChange={mlb_club => onChange({ mlb_club })}
                    options={clubOptions}
                    placeholder="Pick an MLB club"
                    size="sm"
                    className="w-44"
                    disabled={isBusy || clubs.length === 0}
                />
            )}
            {divisions.length > 0 && canEdit && (
                <CustomSelect
                    value={slot.division ?? ''}
                    onChange={division => onChange({ division })}
                    options={divisions.map(name => ({ value: name, label: name }))}
                    placeholder="Any division"
                    size="sm"
                    className="w-40"
                    disabled={isBusy}
                />
            )}
            {limitsCards && canEdit && (draftTeams === null ? (
                <button type="button" onClick={() => setDraftTeams(slot.card_teams)} disabled={isBusy} className={buttonClass('secondary', 'sm')}>
                    <FaPenToSquare /> {slot.card_teams.length > 0 ? `${slot.card_teams.join(', ')} cards only` : "Any club's cards"}
                </button>
            ) : (
                <>
                    <div className="w-60">
                        <SetMultiSelect
                            variant="form"
                            options={clubs.map(club => ({ value: club.abbreviation, label: club.abbreviation, group: club.division }))}
                            selections={draftTeams}
                            onChange={setDraftTeams}
                            placeholder="Any club's cards"
                        />
                    </div>
                    <button type="button" onClick={() => { onChange({ card_teams: draftTeams }); setDraftTeams(null); }} disabled={isBusy} className={buttonClass('primary', 'sm')}>
                        <FaCheck /> Save
                    </button>
                    <button type="button" onClick={() => setDraftTeams(null)} className={buttonClass('secondary', 'sm')}>Cancel</button>
                </>
            ))}
            {isBusy && <FaSpinner className="animate-spin text-(--text-tertiary)" />}
        </div>
    );
}
