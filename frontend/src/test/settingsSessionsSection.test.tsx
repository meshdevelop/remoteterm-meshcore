import { describe, it, expect, vi, beforeEach, type Mock } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';

vi.mock('../api', () => ({
  api: {
    getAuthStatus: vi.fn(),
    getAuthSessions: vi.fn(),
    logout: vi.fn(),
    revokeAuthSession: vi.fn(),
    revokeOtherAuthSessions: vi.fn(),
  },
}));
vi.mock('../components/ui/sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const { api } = await import('../api');
const { SettingsSessionsSection } = await import('../components/settings/SettingsSessionsSection');
const mockApi = api as unknown as Record<string, Mock>;

const now = Math.floor(Date.now() / 1000);
const safari =
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15';
const iphone =
  'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1';

const sessions = [
  {
    id: 'aaa',
    created_at: now - 86400,
    last_seen_at: now - 30,
    expires_at: now + 30 * 86400,
    user_agent: safari,
    ip: '192.168.1.10',
    current: true,
  },
  {
    id: 'bbb',
    created_at: now - 5 * 86400,
    last_seen_at: now - 3 * 3600,
    expires_at: now + 27 * 86400,
    user_agent: iphone,
    ip: '192.168.1.20',
    current: false,
  },
];

describe('SettingsSessionsSection', () => {
  const reload = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: { ...window.location, reload },
    });
    mockApi.getAuthStatus.mockResolvedValue({
      mode: 'session',
      authenticated: true,
      username: 'mesh',
      session_days: 30,
    });
    mockApi.getAuthSessions.mockResolvedValue(sessions);
    mockApi.revokeAuthSession.mockResolvedValue({ ok: true });
    mockApi.revokeOtherAuthSessions.mockResolvedValue({ ok: true, removed: 1 });
    mockApi.logout.mockResolvedValue({ ok: true });
  });

  it('lists the active sessions', async () => {
    render(<SettingsSessionsSection />);

    const list = await screen.findByRole('list', { name: 'Active sessions' });
    const items = within(list).getAllByRole('listitem');
    expect(items).toHaveLength(2);
    expect(within(items[0]).getByText('Safari on macOS')).toBeInTheDocument();
    expect(within(items[0]).getByText('This browser')).toBeInTheDocument();
    expect(within(items[1]).getByText('Safari on iOS')).toBeInTheDocument();
    expect(within(items[1]).getByText(/192\.168\.1\.20 · last used 3 h ago/)).toBeInTheDocument();
    expect(screen.getByText(/valid for 30 days after its last use/)).toBeInTheDocument();
  });

  it('logs out another session', async () => {
    render(<SettingsSessionsSection />);

    fireEvent.click(await screen.findByRole('button', { name: 'Log out Safari on iOS' }));

    await waitFor(() => expect(mockApi.revokeAuthSession).toHaveBeenCalledWith('bbb'));
    expect(mockApi.getAuthSessions).toHaveBeenCalledTimes(2);
    expect(reload).not.toHaveBeenCalled();
  });

  it('has one log out button per session, none at the top', async () => {
    render(<SettingsSessionsSection />);

    await screen.findByRole('list', { name: 'Active sessions' });
    expect(screen.getAllByRole('button', { name: /^Log out Safari/ })).toHaveLength(2);
    expect(screen.queryByRole('button', { name: 'Log out' })).not.toBeInTheDocument();
  });

  it('logs out this browser through logout', async () => {
    render(<SettingsSessionsSection />);

    fireEvent.click(await screen.findByRole('button', { name: 'Log out Safari on macOS' }));

    await waitFor(() => expect(mockApi.logout).toHaveBeenCalledTimes(1));
    expect(mockApi.revokeAuthSession).not.toHaveBeenCalled();
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('logs out all other sessions', async () => {
    render(<SettingsSessionsSection />);

    fireEvent.click(await screen.findByText('Log out all other sessions'));

    await waitFor(() => expect(mockApi.revokeOtherAuthSessions).toHaveBeenCalledTimes(1));
  });

  it('explains how to enable session login in basic mode', async () => {
    mockApi.getAuthStatus.mockResolvedValue({
      mode: 'basic',
      authenticated: true,
      username: null,
      session_days: null,
    });
    render(<SettingsSessionsSection />);

    expect(await screen.findByText(/browser's own login dialog/)).toBeInTheDocument();
    expect(screen.getByText(/MESHCORE_AUTH_MODE=session/)).toBeInTheDocument();
    expect(mockApi.getAuthSessions).not.toHaveBeenCalled();
  });
});
