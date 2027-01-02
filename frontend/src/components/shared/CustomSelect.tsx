/**
 * @fileoverview CustomSelect Component
 * 
 * A highly customizable dropdown select component with support for:
 * - Rich option content (images, symbols, icons, custom colors)
 * - Portal-based dropdown positioning to avoid z-index issues
 * - Intelligent positioning (opens above when there's insufficient space below)
 * - Click-outside detection for UX consistency
 * - Extensive styling customization through className props
 * - Responsive behavior with viewport boundary detection
 * 
 * The component uses React portals to render the dropdown menu directly to document.body,
 * ensuring it appears above other elements regardless of parent container z-index or overflow settings.
 * 
 * @component
 * @example
 * ```tsx
 * <CustomSelect
 *   value={selectedTeam}
 *   onChange={setSelectedTeam}
 *   options={[
 *     { value: 'nyy', label: 'Yankees', image: '/teams/nyy.png' },
 *     { value: 'bos', label: 'Red Sox', symbol: '⚾' }
 *   ]}
 *   suffix="Team"
 * />
 * ```
 */

import React, { useState, useRef, useEffect } from 'react';
import { FaChevronDown, FaCheck } from 'react-icons/fa6';
import { createPortal } from 'react-dom';
import { fieldClass, FIELD_CHANGED_CLASS, INLINE_FIELD_LABEL_CLASS, type FieldSize } from './fieldStyles';
import { swallowNextClick } from './outsidePress';

/**
 * Represents a single option in the custom select dropdown
 * Supports multiple content types for rich option display
 */
type SelectOption = {
    /** Unique identifier for the option */
    value: string;
    /** Display text for the option */
    label?: string;
    /** URL to an image to display alongside the option */
    image?: string;
    /** Smaller variant of `image` shown on the selected-value button below a 9rem width of the nearest `@container` ancestor */
    imageCompact?: string;
    /** Single character or emoji symbol to display */
    symbol?: string;
    /** React component or element to display as an icon */
    icon?: React.ReactNode;
    /** Smaller variant of `icon` shown on the selected-value button at narrow widths, like `imageCompact` */
    iconCompact?: React.ReactNode;
    /** Custom border color for the option when selected */
    borderColor?: string;
    /** Custom text color for the option */
    textColor?: string;
    /** Group/category label — consecutive options sharing the same group are rendered under a header */
    group?: string;
    /** Content rendered after the label inside dropdown items — e.g. small badge tags */
    trailing?: React.ReactNode;
}

/**
 * Props for the CustomSelect component
 * Provides extensive customization options for styling and behavior
 */
export type CustomSelectProps = {
    /** Currently selected value */
    value: string;
    /** Callback function called when selection changes */
    onChange: (value: string) => void;
    /** Array of selectable options */
    options: SelectOption[];
    /** Optional CSS class for the container element */
    className?: string;
    /** Field size from the shared field style: `md` for forms, `sm` for compact filter rows. */
    size?: FieldSize;
    /** Replaces the field styling entirely, for selects that aren't fields (e.g. an icon-only
     *  theme toggle). Don't use it to restyle a regular dropdown; pick a `size` instead. */
    buttonClassName?: string;
    /** Optional CSS class for option images */
    imageClassName?: string;
    /** Optional CSS class for option images in the open menu (falls back to `imageClassName`), e.g. larger previews */
    menuImageClassName?: string;
    /** Optional CSS class for `imageCompact` images (falls back to `imageClassName`) */
    compactImageClassName?: string;
    /** Optional CSS class for option labels */
    labelClassName?: string;
    /** Optional CSS class for the dropdown menu */
    dropdownClassName?: string;
    /** Optional text to display after the selected value */
    suffix?: string;
    /** Inline label inside the field, before the value ("Group Team", "Sort Points"), for toolbars
     *  where a stacked label is too tall. Same treatment as `SetMultiSelect`'s `prefix`. */
    prefix?: string;
    /** Whether the select is disabled */
    disabled?: boolean;
    /** Placeholder text shown in muted style when no option is selected */
    placeholder?: string;
    /** Optionally include visual dropdown arrow */
    showDropdownArrow?: boolean;
    /** Dropdown Arrow size number */
    dropdownArrowSize?: number;
    /** Which button edge the dropdown anchors to. 'right' grows the menu leftward (for buttons near the
     *  right edge of the screen); 'auto' picks whichever side has more room. Defaults to 'left'. */
    align?: 'left' | 'right' | 'auto';
    /** Always shows the selected option's compact image or icon on the button, whatever the container's width. The menu keeps the full ones */
    isCompact?: boolean;
    /** Highlights the field as holding a non-default value */
    isChanged?: boolean;
};

/**
 * Custom select component with intelligent dropdown positioning and rich option support
 * 
 * Features:
 * - Portal-based dropdown rendering to avoid z-index issues
 * - Automatic positioning (above/below) based on available viewport space
 * - Support for images, symbols, and icons in options
 * - Extensive styling customization
 * - Click-outside detection for smooth UX
 * - Responsive positioning that updates on scroll/resize
 * 
 * @param props - Component props
 * @returns A customizable select dropdown component
 */
const CustomSelect: React.FC<CustomSelectProps> = ({ value, onChange, options, className = "", suffix = null, prefix, size = 'md', buttonClassName = "", imageClassName = "", menuImageClassName = "", compactImageClassName = "", labelClassName = "", dropdownClassName = "", disabled = false, placeholder, showDropdownArrow = true, dropdownArrowSize = 11, align = 'left', isCompact = false, isChanged = false }) => {

    // State management for dropdown behavior and positioning
    /** Controls whether the dropdown menu is visible */
    const [isOpen, setIsOpen] = useState(false);
    /** Determines if dropdown should open above the button (when space below is limited) */
    const [openAbove, setOpenAbove] = useState(false);
    /** Absolute positioning coordinates and sizing for the portal dropdown */
    const [menuPos, setMenuPos] = useState<{ left?: number; right?: number; top: number; minWidth: number; maxWidth: number; maxHeight: number }>({ left: 0, top: 0, minWidth: 0, maxWidth: 9999, maxHeight: 400 });

    // Refs for DOM element access and click-outside detection
    const buttonRef = useRef<HTMLButtonElement | null>(null);
    const dropdownRef = useRef<HTMLDivElement | null>(null);
    const selectedItemRef = useRef<HTMLDivElement | null>(null);

    /** Toggles dropdown visibility when the select button is clicked */
    const handleToggle = () => {
        if (disabled) return;
        setIsOpen(!isOpen);
    };

    /** Handles option selection and closes the dropdown */
    const handleOptionClick = (optionValue: string) => {
        if (disabled) return;
        onChange(optionValue);
        setIsOpen(false);
    };

    /** 
     * Closes dropdown when clicking outside the component
     * Uses event delegation to detect clicks outside both button and dropdown
     */
    const handleClickOutside = (event: MouseEvent) => {
        const target = event.target;
        if (!(target instanceof Node)) return;

        // Close if click is outside both the button and dropdown elements
        if (
            dropdownRef.current &&
            !dropdownRef.current.contains(target) &&
            buttonRef.current &&
            !buttonRef.current.contains(target)
        ) {
            setIsOpen(false);
            swallowNextClick();
        }
    };

    /**
     * Calculates optimal dropdown positioning based on available viewport space
     * 
     * Intelligently determines whether to open above or below the button by:
     * - Measuring available space above and below the button
     * - Comparing against dropdown menu height
     * - Positioning the portal dropdown with fixed coordinates
     * - Ensuring dropdown stays within viewport boundaries
     */
    const measureAndSetDirection = () => {
        if (!buttonRef.current) return;
        
        const btnRect = buttonRef.current.getBoundingClientRect();
        const spaceBelow = window.innerHeight - btnRect.bottom;
        const spaceAbove = btnRect.top;
        const menuH = dropdownRef.current?.getBoundingClientRect().height ?? 0;

        const MARGIN = 8;

        // Open above if insufficient space below and more space above
        const shouldOpenAbove = spaceBelow < menuH && spaceAbove > spaceBelow;
        setOpenAbove(shouldOpenAbove);

        // Height: constrained to whichever direction we open into
        const maxHeight = (shouldOpenAbove ? spaceAbove : spaceBelow) - MARGIN;

        // Anchor side: 'auto' anchors right when there's more room to the left of the button
        const anchorRight = align === 'right' || (align === 'auto' && btnRect.right > window.innerWidth - btnRect.left);
        const top = shouldOpenAbove ? btnRect.top : btnRect.bottom;

        // Width: at least as wide as the button, capped so it doesn't overflow the far edge
        const minWidth = btnRect.width;

        if (anchorRight) {
            // Right edge pinned to the button's right edge; menu grows leftward
            const maxWidth = Math.min(400, btnRect.right - MARGIN);
            setMenuPos({ right: Math.max(0, window.innerWidth - btnRect.right), top, minWidth, maxWidth, maxHeight });
            return;
        }

        const maxWidth = Math.min(400, window.innerWidth - 2 * MARGIN);
        // Shift left (rather than squeeze) when the menu's natural width would overflow the right edge
        const menuW = Math.max(minWidth, Math.min(maxWidth, dropdownRef.current?.getBoundingClientRect().width ?? 0));
        const left = Math.min(btnRect.left, window.innerWidth - menuW - MARGIN);
        setMenuPos({ left: Math.max(0, left), top, minWidth, maxWidth, maxHeight });
    };

    /**
     * Effect for managing dropdown positioning and event listeners
     * 
     * When dropdown opens:
     * - Calculates initial position
     * - Sets up responsive listeners for resize/scroll to maintain position
     * - Adds click-outside detection
     * 
     * Uses capture:true for scroll to catch events from any scrollable container
     */
    useEffect(() => {
        if (!isOpen) return;

        measureAndSetDirection();
        if (selectedItemRef.current && dropdownRef.current) {
            const item = selectedItemRef.current;
            const container = dropdownRef.current;
            container.scrollTop = item.offsetTop - container.clientHeight / 2 + item.offsetHeight / 2;
        }
        const handleUpdate = () => measureAndSetDirection();
        
        // Listen for viewport changes to maintain correct positioning
        window.addEventListener('resize', handleUpdate);
        window.addEventListener('scroll', handleUpdate, true); // Capture phase for nested scrollers
        document.addEventListener('mousedown', handleClickOutside);
        
        return () => {
            window.removeEventListener('resize', handleUpdate);
            window.removeEventListener('scroll', handleUpdate, true);
            document.removeEventListener('mousedown', handleClickOutside);
        };

    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [isOpen, options.length]);

    /** 
     * Renders an image element for options that include image URLs
     * @param image - Optional image URL string
     * @returns Image element or null if no image provided
     */
    const renderImage = (image: string | undefined, extraClassName = "", className = imageClassName) => {
        if (image) {
            return <img src={image} alt="option image" className={`${className || imageClassName || 'mr-2 w-5 h-5 object-contain object-center'} ${extraClassName}`} />;
        }
        return null;
    };

    /**
     * Renders the selected option's image on the button, swapping to its compact variant
     * (when provided) at narrow container widths
     * @param option - The currently selected option
     */
    const renderSelectedImage = (option: SelectOption | undefined) => {
        if (!option?.imageCompact) return renderImage(option?.image);
        if (isCompact) return renderImage(option.imageCompact, '', compactImageClassName);
        return (
            <>
                {renderImage(option.imageCompact, '@min-[100px]:hidden', compactImageClassName)}
                {renderImage(option.image, 'hidden @min-[100px]:block')}
            </>
        );
    };

    /** 
     * Renders a symbol/emoji for options that include symbol content
     * @param symbol - Optional symbol string (emoji, character, etc.)
     * @returns Span element with symbol or null if no symbol provided
     */
    const renderSymbol = (symbol: string | undefined) => {
        if (symbol) {
            return <span className="mr-2">{symbol}</span>;
        }
        return null;
    };

    /** 
     * Renders a React component/element for options that include custom icons
     * @param icon - Optional React node for icon display
     * @returns Span wrapper with icon or null if no icon provided
     */
    const renderIcon = (icon: React.ReactNode, extraClassName = "") => {
        if (icon) {
            return <span className={`my-auto mr-2 shrink-0 ${extraClassName}`}>{icon}</span>;
        }
        return null;
    };

    /**
     * Renders the selected option's icon on the button, swapping to its compact variant
     * (when provided) at narrow container widths
     * @param option - The currently selected option
     */
    const renderSelectedIcon = (option: SelectOption | undefined) => {
        if (!option?.iconCompact) return renderIcon(option?.icon);
        if (isCompact) return renderIcon(option.iconCompact);
        return (
            <>
                {renderIcon(option.iconCompact, '@min-[100px]:hidden')}
                {renderIcon(option.icon, 'hidden @min-[100px]:block')}
            </>
        );
    };

    /** Options can tint the field's border (e.g. an edition's color) */
    const selectedBorderColor = options.find(option => option.value === value)?.borderColor ?? '';

    return (
        // Container
        <div className={`relative ${className}`}>
            {/* Dropdown button */}
            <button
                type="button"
                ref={buttonRef}
                className={buttonClassName || fieldClass(size, `w-full flex items-center text-left text-nowrap overflow-clip cursor-pointer focus:outline-none focus-visible:border-(--showdown-blue) ${isOpen ? 'border-(--showdown-blue)' : selectedBorderColor} ${isChanged ? FIELD_CHANGED_CLASS : ''}`)}
                onClick={handleToggle}
                disabled={disabled}
            >
                <div className="flex flex-1 min-w-0 items-center overflow-clip">
                    {prefix && <span className={`${INLINE_FIELD_LABEL_CLASS} mr-1`}>{prefix}</span>}
                    { renderSelectedImage(options.find(option => option.value === value)) }
                    { renderSymbol(options.find(option => option.value === value)?.symbol) }
                    { renderSelectedIcon(options.find(option => option.value === value)) }
                    {options.find(option => option.value === value)?.label
                        ? <span className={labelClassName}>{options.find(option => option.value === value)?.label}</span>
                        : <span className={`${labelClassName} text-tertiary`}>{placeholder}</span>
                    }
                    {suffix && <span className='ml-1'>{suffix}</span>}
                    {showDropdownArrow && <FaChevronDown className={`ml-auto pl-1.5 shrink-0 text-(--text-tertiary) transition-transform ${isOpen ? 'rotate-180' : ''}`} size={dropdownArrowSize} />}
                </div>
            </button>

            {/* Dropdown menu popup */}
            {isOpen && !disabled && typeof document !== 'undefined' && (
                createPortal(
                    <div 
                        ref={dropdownRef}
                        data-select-menu
                        className={`
                            ${dropdownClassName}
                            fixed z-1000
                            transform
                            ${openAbove ? '-translate-y-full -mt-1' : 'mt-1'}
                            bg-(--background-secondary) rounded-card shadow-overlay
                            border border-(--rule-strong) py-1
                            overflow-auto scrollbar-hide
                        `}
                        style={{ left: menuPos.left, right: menuPos.right, top: menuPos.top, minWidth: menuPos.minWidth, maxWidth: menuPos.maxWidth, maxHeight: menuPos.maxHeight }}
                    >
                        {options.reduce<React.ReactNode[]>((acc, option, idx) => {
                            const prevGroup = idx > 0 ? options[idx - 1].group : undefined;
                            if (option.group && option.group !== prevGroup) {
                                acc.push(
                                    <div
                                        key={`group-${option.group}`}
                                        className="px-3 pt-3 pb-1 font-display text-[11px] uppercase tracking-[0.3em] text-(--text-tertiary) select-none"
                                    >
                                        {option.group}
                                    </div>
                                );
                            }
                            acc.push(
                                <div
                                    key={option.value}
                                    ref={option.value === value ? selectedItemRef : null}
                                    className={`
                                        ${option.group ? 'pl-6 pr-3' : 'px-3'} py-2 text-sm
                                        cursor-pointer hover:bg-(--background-tertiary)
                                        flex items-center gap-2 ${option.textColor || 'text-inherit'}
                                        ${option.value === value ? 'bg-(--background-tertiary) font-semibold shadow-[inset_3px_0_0_var(--showdown-red)]' : ''}
                                    `}
                                    onClick={() => handleOptionClick(option.value)}
                                >
                                    { renderImage(option.image, "", menuImageClassName || imageClassName) }
                                    { renderSymbol(option.symbol) }
                                    { renderIcon(option.icon) }
                                    <span className="flex flex-1">{option.label}</span>
                                    { option.trailing }
                                    {option.value === value && (
                                        <FaCheck className="ml-auto shrink-0 text-(--showdown-blue) text-[11px]" />
                                    )}
                                </div>
                            );
                            return acc;
                        }, [])}
                    </div>,
                    document.body
                )
            )}
        </div>
    );
};

export type { SelectOption };
export default CustomSelect;