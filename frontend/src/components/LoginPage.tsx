import { useState, type FormEvent } from 'react';
import { api, ApiError } from '../api';
import { Button } from './ui/button';
import { Input } from './ui/input';
import { Label } from './ui/label';

/**
 * Session login (MESHCORE_AUTH_MODE=session). A real form with the autocomplete
 * hints password managers look for, so browsers offer to save and fill it in.
 */
export function LoginPage({ sessionDays }: { sessionDays: number | null }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await api.login(username, password);
      // A full reload starts the app (and its prefetches) with the new session,
      // and is also the navigation browsers wait for before offering to save.
      window.location.reload();
    } catch (err) {
      setError(err instanceof ApiError || err instanceof Error ? err.message : 'Login failed');
      setBusy(false);
    }
  };

  return (
    <main className="min-h-dvh flex items-center justify-center bg-background p-4">
      <form
        method="post"
        action="#"
        onSubmit={handleSubmit}
        className="w-full max-w-sm space-y-4 rounded-lg border border-border bg-card p-6 shadow-sm"
        aria-label="Log in to RemoteTerm"
      >
        <div className="flex items-center gap-3">
          <img src="./favicon.svg" alt="" className="h-8 w-8" />
          <div>
            <h1 className="text-lg font-semibold tracking-tight">RemoteTerm</h1>
            <p className="text-[0.8125rem] text-muted-foreground">Log in to continue</p>
          </div>
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="login-username">Username</Label>
          <Input
            id="login-username"
            name="username"
            autoComplete="username"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            autoFocus
            required
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="login-password">Password</Label>
          <Input
            id="login-password"
            name="password"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </div>

        {error && (
          <p className="text-sm text-destructive" role="alert">
            {error}
          </p>
        )}

        <Button type="submit" className="w-full" disabled={busy}>
          {busy ? 'Logging in...' : 'Log in'}
        </Button>

        {sessionDays != null && (
          <p className="text-xs text-muted-foreground text-center">
            You stay logged in on this browser for {sessionDays} days after your last visit.
          </p>
        )}
      </form>
    </main>
  );
}
