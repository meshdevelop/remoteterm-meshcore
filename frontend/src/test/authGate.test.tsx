import { describe, it, expect, vi, beforeEach, type Mock } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';

vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>();
  return {
    ...actual,
    api: { getAuthStatus: vi.fn(), login: vi.fn() },
  };
});

const { api, AUTH_REQUIRED_EVENT, ApiError } = await import('../api');
const { AuthGate } = await import('../components/AuthGate');
const mockApi = api as unknown as Record<string, Mock>;

const loggedOut = { mode: 'session', authenticated: false, username: null, session_days: 30 };
const loggedIn = { mode: 'session', authenticated: true, username: 'mesh', session_days: 30 };

function renderGate() {
  return render(
    <AuthGate>
      <div>the app</div>
    </AuthGate>
  );
}

describe('AuthGate', () => {
  const reload = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: { ...window.location, reload },
    });
  });

  it('shows the login page without a session', async () => {
    mockApi.getAuthStatus.mockResolvedValue(loggedOut);
    renderGate();

    expect(await screen.findByRole('form', { name: 'Log in to RemoteTerm' })).toBeInTheDocument();
    expect(screen.queryByText('the app')).not.toBeInTheDocument();
    expect(screen.getByText(/logged in on this browser for 30 days/)).toBeInTheDocument();
    // What password managers look for.
    expect(screen.getByLabelText('Username')).toHaveAttribute('autocomplete', 'username');
    expect(screen.getByLabelText('Password')).toHaveAttribute('autocomplete', 'current-password');
  });

  it.each([
    ['session, logged in', loggedIn],
    ['basic auth', { mode: 'basic', authenticated: true, username: null, session_days: null }],
    ['no auth', { mode: 'none', authenticated: true, username: null, session_days: null }],
  ])('shows the app with %s', async (_label, status) => {
    mockApi.getAuthStatus.mockResolvedValue(status);
    renderGate();
    expect(await screen.findByText('the app')).toBeInTheDocument();
  });

  it('shows the app when the status call fails', async () => {
    mockApi.getAuthStatus.mockRejectedValue(new Error('network'));
    renderGate();
    expect(await screen.findByText('the app')).toBeInTheDocument();
  });

  it('logs in and reloads', async () => {
    mockApi.getAuthStatus.mockResolvedValue(loggedOut);
    mockApi.login.mockResolvedValue({ ok: true, expires_at: 1 });
    renderGate();

    fireEvent.change(await screen.findByLabelText('Username'), { target: { value: 'mesh' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'pw' } });
    fireEvent.click(screen.getByRole('button', { name: 'Log in' }));

    await waitFor(() => expect(reload).toHaveBeenCalledTimes(1));
    expect(mockApi.login).toHaveBeenCalledWith('mesh', 'pw');
  });

  it('shows the error of a failed login', async () => {
    mockApi.getAuthStatus.mockResolvedValue(loggedOut);
    mockApi.login.mockRejectedValue(new ApiError('Wrong username or password', 401));
    renderGate();

    fireEvent.change(await screen.findByLabelText('Username'), { target: { value: 'mesh' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'nope' } });
    fireEvent.click(screen.getByRole('button', { name: 'Log in' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Wrong username or password');
    expect(reload).not.toHaveBeenCalled();
  });

  it('returns to the login page when the session ends during use', async () => {
    mockApi.getAuthStatus.mockResolvedValue(loggedIn);
    renderGate();
    expect(await screen.findByText('the app')).toBeInTheDocument();

    act(() => {
      window.dispatchEvent(new Event(AUTH_REQUIRED_EVENT));
    });

    expect(await screen.findByRole('form', { name: 'Log in to RemoteTerm' })).toBeInTheDocument();
    expect(screen.queryByText('the app')).not.toBeInTheDocument();
  });
});
