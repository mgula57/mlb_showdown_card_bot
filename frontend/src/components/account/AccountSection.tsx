import React, { useEffect } from 'react';
import { useLocation } from 'react-router-dom';

import { smoothScrollBehavior } from '../../hooks/usePrefersReducedMotion';
import { Heading } from '../shared/Heading';
type AccountSectionProps = {
    /** DOM id, for deep links (ex: /account#image-libraries): opening that link scrolls to it. */
    id?: string;
    /** Section heading. Omit for headerless cards (ex: profile). */
    title?: string;
    icon?: React.ReactNode;
    /** Short line under the heading. */
    description?: React.ReactNode;
    /** Content aligned right of the heading (ex: an action button). */
    action?: React.ReactNode;
    children: React.ReactNode;
};

/** Bordered card used for each block on the Account page. */
export const AccountSection: React.FC<AccountSectionProps> = ({ id, title, icon, description, action, children }) => {
    const location = useLocation();

    // Pages stay mounted (hidden) across routes, so the browser won't jump to the hash on its own
    useEffect(() => {
        if (!id || location.pathname !== '/account' || location.hash !== `#${id}`) return;
        const timeout = setTimeout(() => {
            document.getElementById(id)?.scrollIntoView({ behavior: smoothScrollBehavior(), block: 'start' });
        }, 50);
        return () => clearTimeout(timeout);
    }, [id, location.pathname, location.hash, location.key]);

    return (
        <div id={id} className="scroll-mt-4 rounded-card border border-(--divider) bg-(--background-secondary) p-6">
            {title && (
                <div className="flex items-start justify-between gap-4 mb-4">
                    <div>
                        <div className="flex items-center space-x-2">
                            {icon && <span className="text-secondary">{icon}</span>}
                            <Heading level="section">{title}</Heading>
                        </div>
                        {description && <p className="text-sm text-(--text-tertiary) mt-1">{description}</p>}
                    </div>
                    {action}
                </div>
            )}
            {children}
        </div>
    );
};

export default AccountSection;
