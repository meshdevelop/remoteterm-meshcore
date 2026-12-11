import { useCallback, type FormEvent } from 'react';
import { Input } from './ui/input';
import { Button } from './ui/button';
import { Checkbox } from './ui/checkbox';
import { shouldAutoFocusInput } from '../utils/autoFocusInput';
import type { SavedPasswordState } from '../hooks/useRememberedServerPassword';

interface RepeaterLoginProps {
  repeaterName: string;
  loading: boolean;
  error: string | null;
  password: string;
  onPasswordChange: (password: string) => void;
  rememberPassword: boolean;
  onRememberPasswordChange: (checked: boolean) => void;
  onLogin: (password: string) => Promise<void>;
  onLoginAsGuest: () => Promise<void>;
  /** Whether a password is saved on the server; with one, an empty field logs in with it */
  savedPassword?: SavedPasswordState;
  savedPasswordDetail?: string | null;
  onForgetSavedPassword?: () => void;
  description?: string;
  passwordPlaceholder?: string;
  loginLabel?: string;
  guestLabel?: string;
}

export function RepeaterLogin({
  repeaterName,
  loading,
  error,
  password,
  onPasswordChange,
  rememberPassword,
  onRememberPasswordChange,
  onLogin,
  onLoginAsGuest,
  savedPassword = 'none',
  savedPasswordDetail = null,
  onForgetSavedPassword,
  description = 'Log in to access repeater dashboard',
  passwordPlaceholder = 'Repeater password...',
  loginLabel = 'Login with Password',
  guestLabel = 'Login as Guest / ACLs',
}: RepeaterLoginProps) {
  const handleSubmit = useCallback(
    async (e: FormEvent) => {
      e.preventDefault();
      if (loading) return;
      await onLogin(password.trim());
    },
    [password, loading, onLogin]
  );
  const useSaved = savedPassword === 'saved' && password.trim().length === 0;

  return (
    <div className="flex-1 flex items-center justify-center p-4">
      <div className="w-full max-w-sm space-y-6">
        <div className="text-center space-y-1">
          <h2 className="text-lg font-semibold">{repeaterName}</h2>
          <p className="text-sm text-muted-foreground">{description}</p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4" autoComplete="off">
          <Input
            type="password"
            autoComplete="off"
            name="repeater-password"
            data-lpignore="true"
            data-1p-ignore="true"
            data-bwignore="true"
            value={password}
            onChange={(e) => onPasswordChange(e.target.value)}
            placeholder={
              savedPassword === 'saved' ? 'Saved password (type to replace)' : passwordPlaceholder
            }
            aria-label="Repeater password"
            disabled={loading}
            autoFocus={shouldAutoFocusInput()}
          />

          <label
            htmlFor="remember-server-password"
            className="flex items-center gap-2 text-sm text-muted-foreground"
          >
            <Checkbox
              id="remember-server-password"
              checked={rememberPassword}
              disabled={loading}
              onCheckedChange={(checked) => onRememberPasswordChange(checked === true)}
            />
            <span>Remember password</span>
          </label>

          {rememberPassword && (
            <p className="text-xs text-muted-foreground">
              Saved on the RemoteTerm server after a confirmed login, encrypted with a key derived
              from your radio&apos;s private key. Anyone who can open RemoteTerm can use it to log
              in, but nobody can read it back.
            </p>
          )}

          {savedPassword === 'saved' && (
            <p className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
              <span>A password is saved for this server.</span>
              {onForgetSavedPassword && (
                <button
                  type="button"
                  className="underline hover:text-primary transition-colors disabled:opacity-50"
                  disabled={loading}
                  onClick={onForgetSavedPassword}
                >
                  Forget saved password
                </button>
              )}
            </p>
          )}

          {savedPassword === 'unusable' && (
            <p className="text-xs text-warning" role="status">
              {savedPasswordDetail ?? 'The saved password cannot be used.'}
            </p>
          )}

          {error && (
            <p className="text-sm text-destructive text-center" role="alert">
              {error}
            </p>
          )}

          <div className="flex flex-col gap-2">
            <Button type="submit" disabled={loading} className="w-full">
              {loading ? 'Logging in...' : useSaved ? 'Login with Saved Password' : loginLabel}
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={loading}
              className="w-full"
              onClick={onLoginAsGuest}
            >
              {guestLabel}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
