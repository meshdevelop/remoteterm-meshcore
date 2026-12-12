import { useCallback, useEffect, useState } from 'react';
import { api } from '../../api';
import type { AuthSessionInfo, AuthStatus } from '../../types';
import { describeUserAgent } from '../../utils/userAgent';
import { Button } from '../ui/button';
import { toast } from '../ui/sonner';

const BADGE = 'text-[0.625rem] uppercase tracking-wider px-1.5 py-0.5 rounded';

function formatAgo(unixSeconds: number, now: number): string {
  const seconds = Math.max(0, now - unixSeconds);
  if (seconds < 120) return 'just now';
  const minutes = Math.round(seconds / 60);
  if (minutes < 120) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours} h ago`;
  return `${Math.round(hours / 24)} days ago`;
}

function formatDate(unixSeconds: number): string {
  return new Date(unixSeconds * 1000).toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  });
}

function NotSessionMode({ mode }: { mode: AuthStatus['mode'] }) {
  return (
    <div className="space-y-2 text-[0.8125rem] text-muted-foreground">
      <p>
        {mode === 'basic'
          ? "RemoteTerm uses the browser's own login dialog (HTTP Basic auth)."
          : 'RemoteTerm has no login.'}{' '}
        For a login page that keeps you logged in, set these on the server and restart it:
      </p>
      <pre className="rounded-md bg-muted px-3 py-2 text-xs text-foreground overflow-x-auto">
        {`MESHCORE_BASIC_AUTH_USERNAME=...
MESHCORE_BASIC_AUTH_PASSWORD=...
MESHCORE_AUTH_MODE=session
MESHCORE_AUTH_SESSION_DAYS=30   # optional, 1-365`}
      </pre>
    </div>
  );
}

export function SettingsSessionsSection({ className }: { className?: string }) {
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const [sessions, setSessions] = useState<AuthSessionInfo[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const nextStatus = await api.getAuthStatus();
      setStatus(nextStatus);
      if (nextStatus.mode === 'session') setSessions(await api.getAuthSessions());
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load sessions');
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const logOutHere = async () => {
    setBusy(true);
    try {
      await api.logout();
    } finally {
      window.location.reload();
    }
  };

  const revoke = async (session: AuthSessionInfo) => {
    setBusy(true);
    try {
      await api.revokeAuthSession(session.id);
      toast.success('Session logged out');
      await load();
    } catch (err) {
      toast.error('Could not log out that session', {
        description: err instanceof Error ? err.message : undefined,
      });
    } finally {
      setBusy(false);
    }
  };

  const revokeOthers = async () => {
    setBusy(true);
    try {
      const result = await api.revokeOtherAuthSessions();
      toast.success(
        result.removed === 1
          ? '1 other session logged out'
          : `${result.removed} other sessions logged out`
      );
      await load();
    } catch (err) {
      toast.error('Could not log out the other sessions', {
        description: err instanceof Error ? err.message : undefined,
      });
    } finally {
      setBusy(false);
    }
  };

  const now = Math.floor(Date.now() / 1000);
  const others = sessions?.filter((s) => !s.current).length ?? 0;

  return (
    <div className={className}>
      {error && <p className="text-sm text-destructive">{error}</p>}
      {!status && !error && <p className="text-sm text-muted-foreground">Loading...</p>}
      {status && status.mode !== 'session' && <NotSessionMode mode={status.mode} />}
      {status && status.mode === 'session' && (
        <div className="space-y-5">
          <div className="flex items-center justify-between gap-3">
            <p className="text-[0.8125rem] text-muted-foreground">
              Logged in as <span className="text-foreground font-medium">{status.username}</span>. A
              session stays valid for {status.session_days} days after its last use.
            </p>
            <Button variant="outline" size="sm" onClick={() => void logOutHere()} disabled={busy}>
              Log out
            </Button>
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between gap-3">
              <h3 className="text-base font-semibold tracking-tight">Active sessions</h3>
              {others > 0 && (
                <Button
                  variant="outline"
                  size="sm"
                  className="border-destructive/50 text-destructive hover:bg-destructive/10"
                  onClick={() => void revokeOthers()}
                  disabled={busy}
                >
                  Log out all other sessions
                </Button>
              )}
            </div>
            <ul
              className="divide-y divide-border rounded-md border border-border"
              aria-label="Active sessions"
            >
              {(sessions ?? []).map((session) => (
                <li key={session.id} className="flex items-start justify-between gap-3 px-3 py-2">
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex items-center gap-2 text-sm font-medium">
                      <span>{describeUserAgent(session.user_agent)}</span>
                      {session.current && (
                        <span className={`${BADGE} bg-primary/10 text-primary`}>This browser</span>
                      )}
                    </div>
                    <div className="text-xs text-muted-foreground">
                      {session.ip ?? 'unknown address'} · last used{' '}
                      {formatAgo(session.last_seen_at, now)} · logged in{' '}
                      {formatDate(session.created_at)} · expires {formatDate(session.expires_at)}
                    </div>
                  </div>
                  {/* This browser logs out with the button above. */}
                  {!session.current && (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => void revoke(session)}
                      disabled={busy}
                      aria-label={`Log out ${describeUserAgent(session.user_agent)}`}
                    >
                      Log out
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </div>
  );
}
