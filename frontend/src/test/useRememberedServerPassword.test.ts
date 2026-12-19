import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi, type Mock } from 'vitest';

import {
  GUEST_LOGIN,
  resetRememberedServerPasswordsForTests,
  useRememberedServerPassword,
} from '../hooks/useRememberedServerPassword';

vi.mock('../api', () => ({
  api: {
    getServerPasswordStatus: vi.fn(),
    deleteServerPassword: vi.fn(),
  },
}));

const { api: _rawApi } = await import('../api');
const mockApi = _rawApi as unknown as Record<string, Mock>;

const KEY = 'aa'.repeat(32);
const legacyKey = `remoteterm-server-password:room:${KEY}`;
const notSaved = { saved: false, usable: false, detail: null };
const saved = { saved: true, usable: true, detail: null };
const ok = { status: 'ok', authenticated: true, message: null };

async function renderLoaded() {
  const hook = renderHook(() => useRememberedServerPassword('room', KEY));
  await waitFor(() => expect(hook.result.current.savedState).not.toBe('loading'));
  return hook;
}

describe('useRememberedServerPassword', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    resetRememberedServerPasswordsForTests();
    mockApi.getServerPasswordStatus.mockResolvedValue(notSaved);
    mockApi.deleteServerPassword.mockResolvedValue(notSaved);
  });

  it('keeps a typed password for this session only when remember is off', async () => {
    const { result, unmount } = await renderLoaded();

    const credentials = result.current.credentialsFor('room-secret');
    expect(credentials).toEqual({ password: 'room-secret', remember_password: false });
    act(() => result.current.afterLogin(credentials, ok));
    unmount();

    const { result: remounted } = await renderLoaded();
    expect(remounted.current.password).toBe('room-secret');
    expect(remounted.current.rememberPassword).toBe(false);
    expect(localStorage.getItem(legacyKey)).toBe(null);
  });

  it('logs in with the saved password when the field is empty', async () => {
    mockApi.getServerPasswordStatus.mockResolvedValue(saved);
    const { result } = await renderLoaded();

    expect(result.current.savedState).toBe('saved');
    expect(result.current.rememberPassword).toBe(true);
    expect(result.current.credentialsFor('')).toEqual({ password: '', use_saved_password: true });
    expect(result.current.credentialsFor('new')).toEqual({
      password: 'new',
      remember_password: true,
    });
  });

  it('moves an old plain-text browser password to the server', async () => {
    localStorage.setItem(legacyKey, JSON.stringify({ password: 'old-secret' }));
    const { result } = await renderLoaded();

    expect(result.current.password).toBe('old-secret');
    expect(result.current.legacyPassword).toBe('old-secret');
    const credentials = result.current.credentialsFor(result.current.password);
    expect(credentials).toEqual({ password: 'old-secret', remember_password: true });

    act(() => result.current.afterLogin(credentials, { ...ok, password_saved: true }));

    expect(localStorage.getItem(legacyKey)).toBe(null);
    expect(result.current.savedState).toBe('saved');
    expect(result.current.legacyPassword).toBe('');
  });

  it('drops the plain-text copy when the server already has a password', async () => {
    localStorage.setItem(legacyKey, JSON.stringify({ password: 'old-secret' }));
    mockApi.getServerPasswordStatus.mockResolvedValue(saved);

    const { result } = await renderLoaded();

    expect(localStorage.getItem(legacyKey)).toBe(null);
    expect(result.current.password).toBe('');
    expect(result.current.credentialsFor('')).toEqual({ password: '', use_saved_password: true });
  });

  it('keeps the plain-text copy when the login did not save it', async () => {
    localStorage.setItem(legacyKey, JSON.stringify({ password: 'old-secret' }));
    const { result } = await renderLoaded();

    const credentials = result.current.credentialsFor('old-secret');
    act(() =>
      result.current.afterLogin(credentials, {
        status: 'timeout',
        authenticated: false,
        message: 'No reply',
        password_saved: false,
      })
    );

    expect(localStorage.getItem(legacyKey)).not.toBe(null);
    expect(result.current.savedState).toBe('none');
  });

  it('reports an unusable saved password and falls back to a guest login', async () => {
    mockApi.getServerPasswordStatus.mockResolvedValue({
      saved: true,
      usable: false,
      detail: 'different radio identity',
    });
    const { result } = await renderLoaded();

    expect(result.current.savedState).toBe('unusable');
    expect(result.current.savedDetail).toBe('different radio identity');
    expect(result.current.credentialsFor('')).toBe(GUEST_LOGIN);
  });

  it('forgets the saved password on the server', async () => {
    mockApi.getServerPasswordStatus.mockResolvedValue(saved);
    const { result } = await renderLoaded();

    await act(async () => {
      await result.current.forgetSavedPassword();
    });

    expect(mockApi.deleteServerPassword).toHaveBeenCalledWith(KEY);
    expect(result.current.savedState).toBe('none');
    expect(result.current.rememberPassword).toBe(false);
  });
});
