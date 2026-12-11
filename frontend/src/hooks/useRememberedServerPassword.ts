import { useCallback, useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import { toast } from '../components/ui/sonner';
import type { RepeaterLoginResponse, ServerLoginCredentials } from '../types';

type ServerLoginKind = 'repeater' | 'room';

/** Whether the backend holds a saved (encrypted) password for this server. */
export type SavedPasswordState = 'loading' | 'none' | 'saved' | 'unusable';

// Older versions kept remembered passwords in plain text in localStorage. They
// are moved to the backend on the next confirmed login and then deleted here.
const LEGACY_STORAGE_KEY_PREFIX = 'remoteterm-server-password';
// The last typed password per server, for this browser session only (retry,
// Sync Now). Never persisted.
const inMemoryPasswords = new Map<string, string>();

function getStorageKey(kind: ServerLoginKind, publicKey: string): string {
  return `${LEGACY_STORAGE_KEY_PREFIX}:${kind}:${publicKey}`;
}

function loadLegacyPassword(storageKey: string): string {
  try {
    const raw = localStorage.getItem(storageKey);
    if (!raw) return '';
    const parsed = JSON.parse(raw) as { password?: unknown };
    return typeof parsed.password === 'string' ? parsed.password : '';
  } catch {
    return '';
  }
}

function removeLegacyPassword(storageKey: string) {
  try {
    localStorage.removeItem(storageKey);
  } catch {
    // localStorage may be unavailable
  }
}

export function resetRememberedServerPasswordsForTests() {
  inMemoryPasswords.clear();
}

export const GUEST_LOGIN: ServerLoginCredentials = { password: '' };

export function useRememberedServerPassword(kind: ServerLoginKind, publicKey: string) {
  const storageKey = useMemo(() => getStorageKey(kind, publicKey), [kind, publicKey]);
  // Loaded synchronously so mount-time effects see it on first render.
  const [legacyPassword, setLegacyPassword] = useState(() => loadLegacyPassword(storageKey));
  const [password, setPassword] = useState(
    () => legacyPassword || inMemoryPasswords.get(storageKey) || ''
  );
  const [rememberPassword, setRememberPassword] = useState(() => legacyPassword !== '');
  const [savedState, setSavedState] = useState<SavedPasswordState>('loading');
  const [savedDetail, setSavedDetail] = useState<string | null>(null);

  useEffect(() => {
    const legacy = loadLegacyPassword(storageKey);
    setLegacyPassword(legacy);
    setPassword(legacy || inMemoryPasswords.get(storageKey) || '');
    setRememberPassword(legacy !== '');
    setSavedState('loading');
    setSavedDetail(null);

    let cancelled = false;
    api
      .getServerPasswordStatus(publicKey)
      .then((status) => {
        if (cancelled) return;
        if (status.saved && status.usable) {
          setSavedState('saved');
          setRememberPassword(true);
          if (legacy) {
            // The backend already has one: the plain-text copy can go.
            removeLegacyPassword(storageKey);
            setLegacyPassword('');
            setPassword(inMemoryPasswords.get(storageKey) || '');
          }
        } else {
          setSavedState(status.saved ? 'unusable' : 'none');
          setSavedDetail(status.detail ?? null);
        }
      })
      .catch(() => {
        if (!cancelled) setSavedState('none');
      });
    return () => {
      cancelled = true;
    };
  }, [publicKey, storageKey]);

  /** What the password button sends: the typed password, else the saved one. */
  const credentialsFor = useCallback(
    (typed: string): ServerLoginCredentials => {
      const trimmed = typed.trim();
      if (trimmed) return { password: trimmed, remember_password: rememberPassword };
      if (savedState === 'saved') return { password: '', use_saved_password: true };
      return GUEST_LOGIN;
    },
    [rememberPassword, savedState]
  );

  /** Record the outcome of a login made with ``credentialsFor``. */
  const afterLogin = useCallback(
    (credentials: ServerLoginCredentials, response: RepeaterLoginResponse | null) => {
      if (!credentials.password) return;
      inMemoryPasswords.set(storageKey, credentials.password);
      if (credentials.remember_password === false) {
        removeLegacyPassword(storageKey);
        setLegacyPassword('');
        setSavedState('none');
        return;
      }
      if (response?.password_saved) {
        removeLegacyPassword(storageKey);
        setLegacyPassword('');
        setSavedState('saved');
        setSavedDetail(null);
      } else if (response?.password_saved === false && response.authenticated) {
        toast.warning('Password not saved', {
          description: response.password_note ?? undefined,
        });
      }
    },
    [storageKey]
  );

  /** Back to an empty form, e.g. after a mistyped password. Keeps a saved password. */
  const clearTypedPassword = useCallback(() => {
    inMemoryPasswords.delete(storageKey);
    removeLegacyPassword(storageKey);
    setLegacyPassword('');
    setPassword('');
  }, [storageKey]);

  const forgetSavedPassword = useCallback(async () => {
    clearTypedPassword();
    setRememberPassword(false);
    try {
      await api.deleteServerPassword(publicKey);
      setSavedState('none');
      setSavedDetail(null);
    } catch (err) {
      toast.error('Could not forget the saved password', {
        description: err instanceof Error ? err.message : undefined,
      });
    }
  }, [clearTypedPassword, publicKey]);

  return {
    password,
    setPassword,
    rememberPassword,
    setRememberPassword,
    legacyPassword,
    savedState,
    savedDetail,
    credentialsFor,
    afterLogin,
    clearTypedPassword,
    forgetSavedPassword,
  };
}
