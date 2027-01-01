
/**
 * @fileoverview App Component - Main Application Entry Point
 * 
 * The root component that orchestrates the entire MLB Showdown Bot application.
 * Implements a custom routing strategy that maintains component state across
 * navigation by keeping all major components mounted and using visibility
 * toggling instead of traditional route-based mounting/unmounting.
 * 
 * **Architecture Decisions:**
 * - Lazy mounting strategy: components load only when first visited
 * - State preservation via visibility toggling after initial mount
 * - Global context providers for site-wide settings and theme management
 * - Centralized layout management through AppLayout wrapper
 * 
 * **Benefits of This Approach:**
 * - Faster initial page load (only loads current route)
 * - Lower initial memory footprint
 * - Preserves component state across navigation (form inputs, scroll positions, etc.)
 * - Eliminates component re-initialization overhead after first visit
 * - Maintains complex UI state (modals, expanded sections) when switching routes
 * - Reduces unnecessary API calls and data fetching on route changes
 * 
 * **Trade-offs:**
 * - Slight delay on first visit to each route (mounting overhead)
 * - Memory grows as user explores more pages
 * - More complex visibility logic compared to standard routing
 * - Potential SEO considerations for single-page architecture
 * 
 * @component
 */

import { BrowserRouter, useLocation, useNavigate } from "react-router-dom";
import { lazy, Suspense, useState, useEffect } from "react";
import AppLayout from "./components/AppLayout";
import CustomCardBuilder from "./components/customs/CustomCardBuilder";
import { SiteSettingsProvider } from "./components/shared/SiteSettingsContext";
import { AuthProvider } from "./components/auth/AuthContext";
import { FeatureFlagsProvider } from "./components/shared/FeatureFlagsProvider";
import CardExplorer from "./components/cards/CardExplorer";
import Home from "./components/Home";
import AccountPage from "./components/account/AccountPage";
import Seasons from "./components/seasons/Seasons";
import Privacy from "./components/Privacy";
import { ResetPasswordPage } from "./components/auth/ResetPasswordPage";
import TeamBuilder from "./components/team_builder/TeamBuilder";
import SeasonSimulator from "./components/simulate/SeasonSimulator";
import AdminPage from "./components/admin/AdminPage";
import { track } from "./analytics/track";
import { RecapSkeleton } from "./components/recap/RecapSkeleton";
import { LoadErrorBoundary } from "./components/shared/LoadErrorBoundary";

// Temporary yearly recap, loaded only when visited (see RECAP_UNTIL in components/recap/recapContent.ts)
const RecapPage = lazy(() => import("./components/recap/RecapPage"));

// MLB seasons selectable on the Seasons page: newest first, then prior years. An upcoming season
// (2027 here) is listed once the prior World Series is over; the page opens on the newest season
// that has started (see `defaultSeason`) and shows an upcoming one as its offseason.
const MLB_SEASONS_EARLIEST_YEAR = 1920;
const mlbSeasons = [
    { regular_season_start_date: "2027-03-25", season_end_date: "2027-10-31", season_id: "2027" },
    { regular_season_start_date: "2026-03-25", season_end_date: "2026-10-31", season_id: "2026" },
    ...Array.from({ length: 2025 - MLB_SEASONS_EARLIEST_YEAR + 1 }, (_, index) => {
        const year = 2025 - index;
        return {
            regular_season_start_date: `${year}-03-20`,
            season_end_date: `${year}-11-15`,
            season_id: `${year}`,
        };
    }),
];
import Releases from "./components/releases/Releases";
import Leagues from "./components/leagues/Leagues";
import ReleaseShortLink from "./components/releases/ReleaseShortLink";

/**
 * Inner application content component that handles route-based visibility
 * 
 * This component implements a lazy mounting strategy with state preservation.
 * Components are only mounted when first visited, then remain mounted (but hidden)
 * to preserve their state across navigation.
 * 
 * **Routing Logic:**
 * - Components mount only on first visit (reduces initial load)
 * - Once mounted, they stay mounted but toggle visibility
 * - State is preserved across all subsequent navigations
 * 
 * **Lazy Mounting Benefits:**
 * - Faster initial page load (only loads current route)
 * - Reduced memory usage until pages are visited
 * - State still preserved after first visit
 * - Network requests only fire when user actually visits a page
 * 
 * **State Preservation Benefits:**
 * - Form inputs remain filled when navigating away and back
 * - Scroll positions are maintained within components
 * - Modal states and expanded sections persist across routes
 * - Search filters and table states are preserved
 * - Component initialization overhead is eliminated on repeat visits
 * 
 * @returns Application content with lazy mounting and route-based visibility management
 */
const AppContent = () => {
    const location = useLocation();
    const navigate = useNavigate();

    const normalizePath = (path: string) => {
        if (path === '/home') return '/';
        if (path === '/explore') return '/cards';
        if (path.startsWith('/teams/')) return '/teams';
        if (path.startsWith('/seasons/')) return '/seasons';
        if (path.startsWith('/simulate/')) return '/simulate';
        if (path.startsWith('/release-builder/')) return '/release-builder';
        if (path.startsWith('/leagues/')) return '/leagues';
        // Short links redirect into the Release Builder, so mount it while the slug resolves
        if (path.startsWith('/r/')) return '/release-builder';
        if (path.startsWith('/admin/')) return '/admin';
        return path;
    };
    
    // Initialize with current route only (don't mount home unless user is on home)
    const [mountedRoutes, setMountedRoutes] = useState<Set<string>>(() => {
        const initialPath = normalizePath(location.pathname);
        return new Set([initialPath]);
    });

    // Track which routes have been visited to enable lazy mounting
    const currentRoute = normalizePath(location.pathname);
    if (!mountedRoutes.has(currentRoute)) {
        setMountedRoutes(prev => new Set([...prev, currentRoute]));
    }

    // One page view per route change (paths only: query strings and hashes aren't recorded)
    useEffect(() => {
        track('page_view');
    }, [location.pathname]);

    useEffect(() => {
        if (location.pathname === '/explore') {
            navigate('/cards', { replace: true });
        }
    }, [location.pathname, navigate]);

    const isActive = (path: string) => {
        if (path === '/') {
            return location.pathname === '/' || location.pathname === '/home';
        }
        if (path === '/cards') {
            return location.pathname === '/cards' || location.pathname === '/explore';
        }
        return location.pathname === path || location.pathname.startsWith(path + '/');
    };

    return (
        <AppLayout>
            {/* Home Page - Mount on initial load */}
            {mountedRoutes.has('/') && (
                <div className={isActive('/') ? 'block' : 'hidden'}>
                    <Home />
                </div>
            )}

            {/* Custom Card Builder - Mount when first visited */}
            {mountedRoutes.has('/customs') && (
                <div className={isActive('/customs') ? 'block' : 'hidden'}>
                    <CustomCardBuilder isHidden={!isActive('/customs')} />
                </div>
            )}

            {/* Card Explorer - Mount when first visited */}
            {mountedRoutes.has('/cards') && (
                <div className={isActive('/cards') ? 'block' : 'hidden'}>
                    <CardExplorer />
                </div>
            )}

            {/* Account Page - Mount when first visited */}
            {mountedRoutes.has('/account') && (
                <div className={isActive('/account') ? 'block' : 'hidden'}>
                    <AccountPage />
                </div>
            )}

            {/* Privacy Policy - Mount when first visited (not in nav) */}
            {mountedRoutes.has('/privacy') && (
                <div className={isActive('/privacy') ? 'block' : 'hidden'}>
                    <Privacy />
                </div>
            )}

            {/* Reset Password - shown when user arrives via password reset email */}
            {mountedRoutes.has('/reset-password') && (
                <div className={isActive('/reset-password') ? 'block' : 'hidden'}>
                    <ResetPasswordPage />
                </div>
            )}

            {/* Teams - Mount when first visited */}
            {mountedRoutes.has('/teams') && (
                <div className={isActive('/teams') ? 'block' : 'hidden'}>
                    <TeamBuilder />
                </div>
            )}

            {/* Release short links (/r/<slug>) redirect to the release */}
            {location.pathname.startsWith('/r/') && <ReleaseShortLink />}

            {/* Releases - Mount when first visited */}
            {mountedRoutes.has('/release-builder') && (
                <div className={isActive('/release-builder') ? 'block' : 'hidden'}>
                    <Releases />
                </div>
            )}

            {/* Leagues - Mount when first visited */}
            {mountedRoutes.has('/leagues') && (
                <div className={isActive('/leagues') ? 'block' : 'hidden'}>
                    <Leagues />
                </div>
            )}

            {/* Seasons - Mount when first visited */}
            {mountedRoutes.has('/seasons') && (
                <div className={isActive('/seasons') ? 'block' : 'hidden'}>
                    <Seasons
                        type="mlb"
                        title="Seasons"
                        subtitle="Watch real MLB seasons play out pitch by pitch, or simulate your own. All brought to life with MLB Showdown cards."
                        staticSports={[{ id: 1, name: 'MLB' }]}
                        staticSeasons={mlbSeasons}
                    />
                </div>
            )}

            {/* Simulate - Mount when first visited */}
            {mountedRoutes.has('/simulate') && (
                <div className={isActive('/simulate') ? 'block' : 'hidden'}>
                    <SeasonSimulator />
                </div>
            )}

            {/* Yearly recap - Mount when first visited (not in nav) */}
            {mountedRoutes.has('/recap') && (
                <div className={isActive('/recap') ? 'block' : 'hidden'}>
                    <LoadErrorBoundary message="Couldn't load the recap. Try again.">
                        <Suspense fallback={<RecapSkeleton />}>
                            <RecapPage isActive={isActive('/recap')} />
                        </Suspense>
                    </LoadErrorBoundary>
                </div>
            )}

            {/* Admin dashboard - Mount when first visited (nav item shown to admins only) */}
            {mountedRoutes.has('/admin') && (
                <div className={isActive('/admin') ? 'block' : 'hidden'}>
                    <AdminPage />
                </div>
            )}

        </AppLayout>
    );
};

/**
 * Root Application Component
 * 
 * The main App component that establishes the application's foundation by
 * providing essential context providers and routing infrastructure.
 * 
 * **Provider Hierarchy:**
 * 1. **BrowserRouter**: Enables client-side routing with HTML5 history API
 * 2. **SiteSettingsProvider**: Provides global state for user preferences
 *    - Theme management (light/dark/system)
 *    - MLB Showdown set selection
 *    - localStorage persistence for user settings
 * 3. **AppContent**: Custom routing logic with state preservation
 * 
 * **Architecture Pattern:**
 * This follows the "Provider > Router > App Content" pattern where:
 * - Global state is established at the highest level
 * - Routing context is provided to enable navigation
 * - Application content can access both global state and routing
 * 
 * **Context Access:**
 * Components within this hierarchy can access:
 * - `useLocation()`, `useNavigate()` from React Router
 * - `useSiteSettings()`, `useTheme()` from SiteSettingsContext
 * - All routing and global state management capabilities
 * 
 * @returns Complete application with routing and global state management
 */
function App() {
    return (
        <BrowserRouter>
            <AuthProvider>
                <FeatureFlagsProvider>
                    <SiteSettingsProvider>
                        <AppContent />
                    </SiteSettingsProvider>
                </FeatureFlagsProvider>
            </AuthProvider>
        </BrowserRouter>
    );
}

export default App;
