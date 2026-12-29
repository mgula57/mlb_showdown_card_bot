import { useState } from 'react';
import { Link } from 'react-router-dom';
import { FaChevronRight } from 'react-icons/fa6';
import { useAuth } from '../auth/AuthContext';
import { buttonClass } from '../shared/buttonStyles';
import { Heading } from '../shared/Heading';
import { UserAvatar } from '../shared/UserAvatar';
import { isRecapPromoted, RECAP_TITLE } from './recapContent';

/** Strip at the top of Home linking to the yearly recap while it's running. */
export function HomeRecapPromo() {
    const { user, username, userSettings } = useAuth();
    const [isShown] = useState(isRecapPromoted);
    if (!isShown) return null;
    return (
        <aside aria-label={RECAP_TITLE} className="max-w-7xl mx-auto flex flex-wrap items-center justify-between gap-x-6 gap-y-3 rounded-card border border-(--divider) border-l-4 border-l-(--showdown-red) bg-(--background-secondary) px-4 py-3">
            <div className="flex items-center gap-3 min-w-0">
                {user && (
                    <UserAvatar
                        name={username || user.email}
                        avatarUrl={userSettings?.avatar_url}
                        primaryColor={userSettings?.default_primary_color}
                        size={44}
                    />
                )}
                <div className="flex flex-col gap-1.5 min-w-0">
                    <Heading level="section">{RECAP_TITLE}</Heading>
                    <p className="text-sm text-(--text-secondary)">
                        {user ? 'Your top player, your set and your best card, ready to share.' : 'See what the community built this year, or sign in for your own.'}
                    </p>
                </div>
            </div>
            <Link to="/recap" state={{ fromHome: true }} className={buttonClass('primary', 'md', 'w-full sm:w-auto')}>See the recap <FaChevronRight /></Link>
        </aside>
    );
}

export default HomeRecapPromo;
