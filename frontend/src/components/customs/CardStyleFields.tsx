/**
 * @fileoverview CardStyleFields - Set and Image style form fields shared by the Custom Card
 * Builder and the Release Builder's per-edition style defaults.
 *
 * Only covers the "style" settings that apply equally to any card. Per-card inputs (set number,
 * image link/upload) stay with the Custom Card Builder and are slotted in where needed.
 */

import type { ReactNode } from 'react';
import { FaImage, FaLayerGroup } from 'react-icons/fa';
import FormDropdown from './FormDropdown';
import FormEnabler from './FormEnabler';
import FormInput from './FormInput';
import FormSection from './FormSection';
import { formSectionSummary } from './FormSectionSummary';
import { InfoTooltip } from '../shared/InfoTooltip';
import { ParallelPreview } from './ParallelPreview';
import {
    canHideDisplayText, isFieldChanged, expansionOptions, editionOptions, imageParallelOptions, imageColoringOptions, parallelColoringOptions,
    isTeamColoredParallel, outerGlowOptions, statHighlightsTypeOptions, nicknameIndexOptions, setStyleSummary, imageStyleSummary,
    type CardStyleSettings,
} from './cardStyle';

import { Eyebrow } from '../shared/Eyebrow';
import { hasTeamColorChartSet } from '../../functions/showdownSets';

// ----------------------------------
// MARK: - Fields
// ----------------------------------

type StyleFieldsProps = {
    values: CardStyleSettings;
    onChange: (patch: Partial<CardStyleSettings>) => void;
    /** Highlights the fields that differ from these */
    defaults?: CardStyleSettings;
};

type SetStyleFieldsProps = StyleFieldsProps & {
    /** Slots per-card inputs (e.g. Set Number) between Edition and the toggles */
    afterEdition?: ReactNode;
    /** Offers Set Year, for cards made as part of a release */
    showSetYear?: boolean;
};

/** Set section fields. */
export function SetStyleFields({ values, onChange, defaults, afterEdition, showSetYear = false }: SetStyleFieldsProps) {
    const isChanged = (key: keyof CardStyleSettings) => isFieldChanged(values, defaults, key);
    return (
        <>
            <FormDropdown
                label="Expansion"
                options={expansionOptions}
                selectedOption={values.expansion}
                isChanged={isChanged('expansion')}
                onChange={(value) => onChange({
                    expansion: value,
                    // Don't carry a TRUE hide-date-text value forward if it's no longer applicable.
                    ...(!canHideDisplayText(value, values.edition) && { disable_display_text_on_card: false }),
                })}
            />

            <FormDropdown
                label="Edition"
                options={editionOptions}
                selectedOption={values.edition}
                isChanged={isChanged('edition')}
                onChange={(value) => onChange({
                    edition: value,
                    ...(!canHideDisplayText(values.expansion, value) && { disable_display_text_on_card: false }),
                })}
            />

            {afterEdition}

            {showSetYear && (
                <FormInput
                    label="Set Year"
                    className='col-span-full'
                    value={values.set_year ?? ''}
                    isChanged={isChanged('set_year')}
                    placeholder="Card's year"
                    inputMode="numeric"
                    maxLength={4}
                    isClearable={true}
                    onChange={(value) => {
                        const setYear = value?.replace(/\D/g, '') || null;
                        onChange({ set_year: setYear, ...(setYear && { add_one_to_set_year: false }) });
                    }}
                />
            )}

            <FormEnabler label='Show Year as Text' isEnabled={values.show_year_text} isChanged={isChanged('show_year_text')} onChange={(isEnabled) => onChange({ show_year_text: !isEnabled })} />
            <FormEnabler
                label='Add 1 to Set Year'
                isEnabled={values.add_one_to_set_year}
                isChanged={isChanged('add_one_to_set_year')}
                onChange={(isEnabled) => onChange({ add_one_to_set_year: !isEnabled })}
                isDisabled={showSetYear && !!values.set_year}
                disabledReason='Not used when a Set Year is entered'
            />

            <FormEnabler
                label={
                    <span className="inline-flex items-center gap-1.5">
                        Hide Date Text
                        <InfoTooltip text="Removes the banner that normally shows the split or date range used for this card's stats (e.g. 'First Half' or '2023-05-01 to 2023-10-01'). Only available with a Trading Deadline/Pennant Run expansion or an All-Star Game/Postseason edition, since those already communicate the card's context without it." />
                    </span>
                }
                className='col-span-full'
                isEnabled={values.disable_display_text_on_card || false}
                isChanged={isChanged('disable_display_text_on_card')}
                onChange={(isEnabled) => onChange({ disable_display_text_on_card: !isEnabled })}
                isDisabled={!canHideDisplayText(values.expansion, values.edition)}
                disabledReason='Only available with a Trading Deadline/Pennant Run expansion or an All-Star Game/Postseason edition'
            />
        </>
    );
}

/** The Image Parallel dropdown with sample thumbnails. Also used by the Release Builder's style rules. */
export function ParallelDropdown({ value, onChange, className = '', isChanged, excluded = [] }: {
    value: string; onChange: (value: string) => void; className?: string; isChanged?: boolean;
    /** Parallel values to leave out of the menu (e.g. ones a two-way card can't use) */
    excluded?: string[];
}) {
    const options = excluded.length ? imageParallelOptions.filter(option => !excluded.includes(option.value)) : imageParallelOptions;
    return (
        <FormDropdown
            label="Image Parallel"
            className={className}
            options={options}
            selectedOption={value}
            onChange={onChange}
            isChanged={isChanged}
            imageClassName="mr-2 w-5 h-5 shrink-0 object-cover rounded-plate"
            menuImageClassName="mr-2 w-9 h-10 shrink-0 object-cover rounded-control"
        />
    );
}

type ImageStyleFieldsProps = StyleFieldsProps & {
    /** The Showdown sets being styled, for options only some sets have */
    showdownSets: Array<string | null | undefined>;
    hideParallel?: boolean;
    excludedParallels?: string[];
};

/** Image section fields after the image source inputs. Parallel only applies to auto images, so
 * the Custom Card Builder hides it for linked/uploaded images. */
export function ImageStyleFields({ values, onChange, defaults, showdownSets, hideParallel = false, excludedParallels }: ImageStyleFieldsProps) {
    const isChanged = (key: keyof CardStyleSettings) => isFieldChanged(values, defaults, key);
    const teamColorChartDisabledReason = !hasTeamColorChartSet(showdownSets)
        ? 'Only available for the 2004 and 2005 sets'
        : values.hide_team_logo ? 'Not used when Remove Team is on' : undefined;
    // Base needs no preview; it's what the card looks like without a parallel
    const previewParallel = hideParallel || values.image_parallel === 'NONE'
        ? undefined
        : imageParallelOptions.find(option => option.value === values.image_parallel);
    return (
        <>
            <ParallelDropdown
                className={`col-span-full ${hideParallel ? 'hidden' : ''}`}
                value={values.image_parallel}
                isChanged={isChanged('image_parallel')}
                excluded={excludedParallels}
                onChange={(value) => onChange({
                    image_parallel: value,
                    // Don't carry a coloring forward to a parallel that can't use it.
                    ...(!isTeamColoredParallel(value) && { image_parallel_coloring: 'DEFAULT' }),
                })}
            />
            {previewParallel && <ParallelPreview parallel={previewParallel} />}
            {previewParallel?.isTeamColored && (
                <FormDropdown
                    label="Parallel Coloring"
                    className='col-span-full'
                    options={parallelColoringOptions}
                    selectedOption={values.image_parallel_coloring}
                    isChanged={isChanged('image_parallel_coloring')}
                    onChange={(value) => onChange({ image_parallel_coloring: value })}
                />
            )}

            <FormDropdown
                label="Image Coloring"
                options={imageColoringOptions}
                selectedOption={values.image_coloring}
                isChanged={isChanged('image_coloring')}
                onChange={(value) => onChange({ image_coloring: value })}
                className='text-nowrap'
            />

            <FormDropdown
                label="Outer Glow"
                options={outerGlowOptions}
                selectedOption={values.image_glow_multiplier}
                isChanged={isChanged('image_glow_multiplier')}
                onChange={(value) => onChange({ image_glow_multiplier: value })}
            />

            <FormEnabler
                label={
                    <span className="inline-flex items-center gap-1.5">
                        Team Color Chart
                        <InfoTooltip text="Colors the chart background to match the team, following Image Coloring (Multi-Color uses the primary color). Editions and parallels with their own chart color keep it." />
                    </span>
                }
                className='col-span-full'
                isEnabled={!teamColorChartDisabledReason && values.is_team_colored_chart}
                isChanged={!teamColorChartDisabledReason && isChanged('is_team_colored_chart')}
                onChange={(isEnabled) => onChange({ is_team_colored_chart: !isEnabled })}
                isDisabled={!!teamColorChartDisabledReason}
                disabledReason={teamColorChartDisabledReason}
            />

            {/* Extras */}
            <Eyebrow className="col-span-full mt-2">Extras</Eyebrow>
            <FormDropdown
                label="Show Real Stats?"
                options={statHighlightsTypeOptions}
                selectedOption={values.stat_highlights_type || 'NONE'}
                isChanged={isChanged('stat_highlights_type')}
                onChange={(value) => onChange({ stat_highlights_type: value })}
            />
            <FormDropdown
                label="Show Nickname?"
                options={nicknameIndexOptions}
                selectedOption={values.nickname_index || 'NONE'}
                isChanged={isChanged('nickname_index')}
                onChange={(value) => onChange({ nickname_index: value })}
            />
            <FormEnabler label='Add Border' isEnabled={values.is_bordered} isChanged={isChanged('is_bordered')} onChange={(isEnabled) => onChange({ is_bordered: !isEnabled })} />
            <FormEnabler label='Dark Mode' isEnabled={values.is_dark_mode} isChanged={isChanged('is_dark_mode')} onChange={(isEnabled) => onChange({ is_dark_mode: !isEnabled })} />
            <FormEnabler label='Remove Team' className='col-span-full' isEnabled={values.hide_team_logo} isChanged={isChanged('hide_team_logo')} onChange={(isEnabled) => onChange({ hide_team_logo: !isEnabled })} />
        </>
    );
}

// ----------------------------------
// MARK: - Sections
// ----------------------------------

/** The Set and Image sections as standalone collapsible panels, for style editors outside the
 * Custom Card Builder (an edition's default style, a single card's style). Collapsed summaries
 * and field highlights show what differs from `defaults`. */
export function CardStyleSections({ values, onChange, defaults, showdownSets, isOpenByDefault = true, showSetYear = false }: Omit<ImageStyleFieldsProps, 'hideParallel' | 'excludedParallels'> & { defaults: CardStyleSettings; isOpenByDefault?: boolean; showSetYear?: boolean }) {
    return (
        <>
            <FormSection
                title='Set'
                icon={<FaLayerGroup />}
                isOpenByDefault={isOpenByDefault}
                childrenWhenClosed={formSectionSummary(setStyleSummary(values, defaults))}
            >
                <SetStyleFields values={values} onChange={onChange} defaults={defaults} showSetYear={showSetYear} />
            </FormSection>
            <FormSection
                title='Image'
                icon={<FaImage />}
                isOpenByDefault={isOpenByDefault}
                childrenWhenClosed={formSectionSummary(imageStyleSummary(values, defaults))}
            >
                <ImageStyleFields values={values} onChange={onChange} defaults={defaults} showdownSets={showdownSets} />
            </FormSection>
        </>
    );
}
