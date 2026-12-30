import { Component, type ReactNode } from 'react';
import { RetryableError } from './RetryableError';

type LoadErrorBoundaryProps = {
    message: string;
    children: ReactNode;
};

/** Wrap a `lazy()` page in this, outside its `Suspense`: without it, a file that fails to load (such as
 *  one replaced by a deploy) blanks the whole app. Try again reloads the page, since React keeps the
 *  failed import and only a fresh page knows the new file names. */
export class LoadErrorBoundary extends Component<LoadErrorBoundaryProps, { hasError: boolean }> {
    state = { hasError: false };

    static getDerivedStateFromError() {
        return { hasError: true };
    }

    render() {
        if (!this.state.hasError) return this.props.children;
        return <RetryableError className="p-6" onRetry={() => window.location.reload()}>{this.props.message}</RetryableError>;
    }
}

export default LoadErrorBoundary;
