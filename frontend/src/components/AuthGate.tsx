import { useEffect, useState, type ReactNode } from 'react';
import { api, AUTH_REQUIRED_EVENT } from '../api';
import { LoginPage } from './LoginPage';

type GateState =
  { kind: 'checking' } | { kind: 'login'; sessionDays: number | null } | { kind: 'app' };

/**
 * Shows the login page instead of the app when session login is on and this
 * browser has no valid session. With Basic auth or no auth the app renders as
 * before. An API call that finds the session gone switches back to the login page.
 */
export function AuthGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<GateState>({ kind: 'checking' });

  useEffect(() => {
    let cancelled = false;
    api
      .getAuthStatus()
      .then((status) => {
        if (cancelled) return;
        setState(
          status.mode === 'session' && !status.authenticated
            ? { kind: 'login', sessionDays: status.session_days }
            : { kind: 'app' }
        );
      })
      .catch(() => {
        // Older backend or a network hiccup: behave as before.
        if (!cancelled) setState({ kind: 'app' });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const onAuthRequired = () =>
      setState((prev) => (prev.kind === 'login' ? prev : { kind: 'login', sessionDays: null }));
    window.addEventListener(AUTH_REQUIRED_EVENT, onAuthRequired);
    return () => window.removeEventListener(AUTH_REQUIRED_EVENT, onAuthRequired);
  }, []);

  if (state.kind === 'checking') return null;
  if (state.kind === 'login') return <LoginPage sessionDays={state.sessionDays} />;
  return <>{children}</>;
}
