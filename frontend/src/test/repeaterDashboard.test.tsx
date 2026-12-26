import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import {
  RepeaterDashboard,
  resetSavedPasswordAutoLoginForTests,
} from '../components/RepeaterDashboard';
import type { UseRepeaterDashboardResult } from '../hooks/useRepeaterDashboard';
import type { Contact, Conversation, RepeaterLanStatus } from '../types';
import { api } from '../api';

// Mock the hook — typed as mutable version of the return type
const mockHook: {
  -readonly [K in keyof UseRepeaterDashboardResult]: UseRepeaterDashboardResult[K];
} = {
  loggedIn: false,
  loginLoading: false,
  loginError: null,
  lastLoginAttempt: null,
  paneData: {
    status: null,
    nodeInfo: null,
    neighbors: null,
    acl: null,
    radioSettings: null,
    advertIntervals: null,
    ownerInfo: null,
    lppTelemetry: null,
    regions: null,
    filter: null,
    filterDetails: null,
  },
  paneStates: {
    status: { loading: false, attempt: 0, error: null },
    nodeInfo: { loading: false, attempt: 0, error: null },
    neighbors: { loading: false, attempt: 0, error: null },
    acl: { loading: false, attempt: 0, error: null },
    radioSettings: { loading: false, attempt: 0, error: null },
    advertIntervals: { loading: false, attempt: 0, error: null },
    ownerInfo: { loading: false, attempt: 0, error: null },
    lppTelemetry: { loading: false, attempt: 0, error: null },
    regions: { loading: false, attempt: 0, error: null },
    filter: { loading: false, attempt: 0, error: null },
    filterDetails: { loading: false, attempt: 0, error: null },
  },
  consoleHistory: [],
  consoleLoading: false,
  login: vi.fn(),
  loginAsGuest: vi.fn(),
  resetLogin: vi.fn(),
  refreshPane: vi.fn(),
  loadAll: vi.fn(),
  sendConsoleCommand: vi.fn(),
  sendZeroHopAdvert: vi.fn(),
  sendFloodAdvert: vi.fn(),
  rebootRepeater: vi.fn(),
  syncClock: vi.fn(),
};

vi.mock('../hooks/useRepeaterDashboard', () => ({
  useRepeaterDashboard: () => mockHook,
}));

// Mock api module (TelemetryHistoryPane fetches on mount)
vi.mock('../api', () => ({
  api: {
    repeaterTelemetryHistory: vi.fn().mockResolvedValue([]),
    getServerPasswordStatus: vi
      .fn()
      .mockResolvedValue({ saved: false, usable: false, detail: null }),
    deleteServerPassword: vi.fn().mockResolvedValue({ saved: false, usable: false, detail: null }),
    setContactRoutingOverride: vi.fn().mockResolvedValue({ status: 'ok' }),
    getMapRepeaterLocations: vi.fn().mockResolvedValue([]),
    getRepeaterLan: vi.fn(),
    setRepeaterLan: vi.fn(),
    connectRepeaterLan: vi.fn(),
    disconnectRepeaterLanBeacon: vi.fn(),
  },
}));

const LAN_OFF: RepeaterLanStatus = {
  enabled: false,
  connected: false,
  ip: null,
  medium: null,
  started_by_us: false,
  detail: null,
};
const LAN_CONNECTED: RepeaterLanStatus = {
  ...LAN_OFF,
  enabled: true,
  connected: true,
  ip: '192.168.18.58',
  medium: 'wifi',
  started_by_us: true,
};

// Mock sonner toast
vi.mock('../components/ui/sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
    warning: vi.fn(),
  },
}));

// Mock leaflet imports (not needed in test)
vi.mock('react-leaflet', () => ({
  MapContainer: () => null,
  TileLayer: () => null,
  CircleMarker: () => null,
  Popup: () => null,
  Polyline: () => null,
}));

const REPEATER_KEY = 'aa'.repeat(32);

const conversation: Conversation = {
  type: 'contact',
  id: REPEATER_KEY,
  name: 'TestRepeater',
};

const contacts: Contact[] = [
  {
    public_key: REPEATER_KEY,
    name: 'TestRepeater',
    type: 2,
    flags: 0,
    direct_path: null,
    direct_path_len: -1,
    direct_path_hash_mode: 0,
    last_advert: null,
    lat: null,
    lon: null,
    last_seen: null,
    on_radio: false,
    favorite: false,
    last_contacted: null,
    last_read_at: null,
    first_seen: null,
  },
];

const defaultProps = {
  conversation,
  contacts,
  notificationsSupported: true,
  notificationsEnabled: false,
  notificationsPermission: 'granted' as const,
  radioLat: null,
  radioLon: null,
  radioName: null,
  onTrace: vi.fn(),
  onPathDiscovery: vi.fn(async () => {
    throw new Error('unused');
  }),
  onToggleNotifications: vi.fn(),
  onToggleFavorite: vi.fn(),
  onDeleteContact: vi.fn(),
  trackedTelemetryRepeaters: [] as string[],
  onToggleTrackedTelemetry: vi.fn(async () => {}),
};

function createDeferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe('RepeaterDashboard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    resetSavedPasswordAutoLoginForTests();
    vi.mocked(api.getRepeaterLan).mockResolvedValue(LAN_OFF);
    vi.mocked(api.setRepeaterLan).mockResolvedValue({ ...LAN_OFF, enabled: true });
    vi.mocked(api.connectRepeaterLan).mockResolvedValue(LAN_CONNECTED);
    // Reset mock hook state
    mockHook.loggedIn = false;
    mockHook.loginLoading = false;
    mockHook.loginError = null;
    mockHook.lastLoginAttempt = null;
    localStorage.clear();
    mockHook.paneData = {
      status: null,
      nodeInfo: null,
      neighbors: null,
      acl: null,
      radioSettings: null,
      advertIntervals: null,
      ownerInfo: null,
      lppTelemetry: null,
      regions: null,
      filter: null,
      filterDetails: null,
    };
    mockHook.paneStates = {
      status: { loading: false, attempt: 0, error: null },
      nodeInfo: { loading: false, attempt: 0, error: null },
      neighbors: { loading: false, attempt: 0, error: null },
      acl: { loading: false, attempt: 0, error: null },
      radioSettings: { loading: false, attempt: 0, error: null },
      advertIntervals: { loading: false, attempt: 0, error: null },
      ownerInfo: { loading: false, attempt: 0, error: null },
      lppTelemetry: { loading: false, attempt: 0, error: null },
      regions: { loading: false, attempt: 0, error: null },
      filter: { loading: false, attempt: 0, error: null },
      filterDetails: { loading: false, attempt: 0, error: null },
    };
    mockHook.consoleHistory = [];
    mockHook.consoleLoading = false;
  });

  it('renders login form when not logged in', () => {
    render(<RepeaterDashboard {...defaultProps} />);

    expect(screen.getByText('Login with Password')).toBeInTheDocument();
    expect(screen.getByText('Login as Guest / ACLs')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('Repeater password...')).toBeInTheDocument();
    expect(screen.getByText('Log in to access repeater dashboard')).toBeInTheDocument();
  });

  it('renders dashboard panes when logged in', () => {
    mockHook.loggedIn = true;

    render(<RepeaterDashboard {...defaultProps} />);

    expect(screen.getByText('Telemetry')).toBeInTheDocument();
    expect(screen.getByText('Node Info')).toBeInTheDocument();
    expect(screen.getByText('Neighbors')).toBeInTheDocument();
    expect(screen.getByText('ACL')).toBeInTheDocument();
    expect(screen.getByText('Radio Settings')).toBeInTheDocument();
    expect(screen.getByText('Advert Intervals')).toBeInTheDocument(); // sub-section inside Radio Settings
    expect(screen.getByText('LPP Sensors')).toBeInTheDocument();
    expect(screen.getByText('Owner Info')).toBeInTheDocument();
    expect(screen.getByText('Actions')).toBeInTheDocument();
    expect(screen.getByText('Console')).toBeInTheDocument();
  });

  it('shows not fetched placeholder for empty panes', () => {
    mockHook.loggedIn = true;

    render(<RepeaterDashboard {...defaultProps} />);

    // All panes should show <not fetched> since data is null
    const notFetched = screen.getAllByText('<not fetched>');
    expect(notFetched.length).toBeGreaterThanOrEqual(7); // At least 7 data panes (incl. LPP Sensors)
  });

  it('shows Load All button when logged in', () => {
    mockHook.loggedIn = true;

    render(<RepeaterDashboard {...defaultProps} />);

    expect(screen.getByText('Load All')).toBeInTheDocument();
  });

  it('calls loadAll when Load All button is clicked', async () => {
    mockHook.loggedIn = true;

    render(<RepeaterDashboard {...defaultProps} />);

    // Enabled once the LAN setting has been read
    await waitFor(() => expect(screen.getByRole('button', { name: 'Load All' })).toBeEnabled());
    fireEvent.click(screen.getByText('Load All'));
    expect(mockHook.loadAll).toHaveBeenCalledTimes(1);
  });

  it('shows enabled notification state and toggles when clicked', () => {
    render(
      <RepeaterDashboard
        {...defaultProps}
        notificationsEnabled
        onToggleNotifications={defaultProps.onToggleNotifications}
      />
    );

    fireEvent.click(screen.getByText('Notifications On'));

    expect(screen.getByText('Notifications On')).toBeInTheDocument();
    expect(defaultProps.onToggleNotifications).toHaveBeenCalledTimes(1);
  });

  it('shows login error when present', () => {
    mockHook.loginError = 'Invalid password';

    render(<RepeaterDashboard {...defaultProps} />);

    expect(screen.getByText('Invalid password')).toBeInTheDocument();
  });

  async function mockSavedPassword(usable = true) {
    const { api } = await import('../api');
    vi.mocked(api.getServerPasswordStatus).mockResolvedValue({
      saved: true,
      usable,
      detail: usable ? null : 'different radio identity',
    });
    return api;
  }

  async function resetPasswordStatus() {
    const { api } = await import('../api');
    vi.mocked(api.getServerPasswordStatus).mockResolvedValue({
      saved: false,
      usable: false,
      detail: null,
    });
  }

  it('logs in once automatically with the saved password', async () => {
    await mockSavedPassword();
    vi.mocked(mockHook.login).mockResolvedValue({
      status: 'error',
      authenticated: false,
      message: 'refused',
    });

    const { unmount } = render(<RepeaterDashboard {...defaultProps} />);
    await waitFor(() =>
      expect(mockHook.login).toHaveBeenCalledWith({ password: '', use_saved_password: true })
    );
    expect(mockHook.login).toHaveBeenCalledTimes(1);
    expect(mockHook.loadAll).not.toHaveBeenCalled();

    // No automatic retry after a failed login, also not after navigating back.
    unmount();
    render(<RepeaterDashboard {...defaultProps} />);
    expect(await screen.findByText('Login with Saved Password')).toBeInTheDocument();
    expect(mockHook.login).toHaveBeenCalledTimes(1);

    // The button still works.
    fireEvent.click(screen.getByText('Login with Saved Password'));
    await waitFor(() => expect(mockHook.login).toHaveBeenCalledTimes(2));
    await resetPasswordStatus();
  });

  it('does not log in automatically when already logged in', async () => {
    await mockSavedPassword();
    mockHook.loggedIn = true;

    render(<RepeaterDashboard {...defaultProps} />);
    await new Promise((r) => setTimeout(r, 0));

    expect(mockHook.login).not.toHaveBeenCalled();
    await resetPasswordStatus();
  });

  it('does not log in automatically without a usable saved password', async () => {
    await mockSavedPassword(false);

    render(<RepeaterDashboard {...defaultProps} />);
    expect(await screen.findByText('different radio identity')).toBeInTheDocument();

    expect(mockHook.login).not.toHaveBeenCalled();
    await resetPasswordStatus();
  });

  it('does not log in automatically when no password is saved', async () => {
    render(<RepeaterDashboard {...defaultProps} />);
    await new Promise((r) => setTimeout(r, 0));

    expect(mockHook.login).not.toHaveBeenCalled();
  });

  it('returns to an empty login form when re-entering the password', () => {
    const storageKey = `remoteterm-server-password:repeater:${REPEATER_KEY}`;
    localStorage.setItem(storageKey, JSON.stringify({ password: 'wrong-password' }));
    mockHook.loggedIn = true;
    mockHook.lastLoginAttempt = {
      method: 'password',
      outcome: 'not_confirmed',
      summary: 'Password login was not confirmed',
      details: null,
      heardBack: false,
      at: Date.now(),
    };
    mockHook.resetLogin = vi.fn(() => {
      mockHook.loggedIn = false;
      mockHook.lastLoginAttempt = null;
    });

    const { rerender } = render(<RepeaterDashboard {...defaultProps} />);

    fireEvent.click(screen.getByText('Re-enter Password'));
    expect(mockHook.resetLogin).toHaveBeenCalledTimes(1);

    rerender(<RepeaterDashboard {...defaultProps} />);

    expect(screen.getByPlaceholderText('Repeater password...')).toHaveValue('');
    expect(localStorage.getItem(storageKey)).toBe(null);
  });

  it('shows no login banner for a dashboard reopened after a page reload', () => {
    // A reload restores "logged in" but no attempt for this view.
    mockHook.loggedIn = true;
    mockHook.lastLoginAttempt = null;

    render(<RepeaterDashboard {...defaultProps} />);

    expect(screen.queryByText(/No server login attempt/)).not.toBeInTheDocument();
    expect(screen.queryByText('Re-enter Password')).not.toBeInTheDocument();
  });

  it('shows pane error when fetch fails', () => {
    mockHook.loggedIn = true;
    mockHook.paneStates.status = { loading: false, attempt: 3, error: 'Timeout' };

    render(<RepeaterDashboard {...defaultProps} />);

    expect(screen.getByText('Timeout')).toBeInTheDocument();
  });

  it('shows GPS unavailable message for neighbors when repeater coords are missing', () => {
    mockHook.loggedIn = true;
    mockHook.paneData.neighbors = {
      neighbors: [
        { pubkey_prefix: 'bbbbbbbbbbbb', name: 'Neighbor', snr: 7.2, last_heard_seconds: 9 },
      ],
    };
    mockHook.paneData.nodeInfo = {
      name: 'TestRepeater',
      lat: '0',
      lon: '0',
      clock_utc: null,
    };
    mockHook.paneStates.neighbors = {
      loading: false,
      attempt: 1,
      error: null,
      fetched_at: Date.now(),
    };
    mockHook.paneStates.nodeInfo = {
      loading: false,
      attempt: 1,
      error: null,
      fetched_at: Date.now(),
    };

    render(<RepeaterDashboard {...defaultProps} />);

    expect(
      screen.getByText(
        'Map and distance data are unavailable until this repeater has a valid position from either its advert or a Node Info fetch.'
      )
    ).toBeInTheDocument();
    expect(screen.getByText('No repeater position available')).toBeInTheDocument();
    expect(screen.queryByText('Dist')).not.toBeInTheDocument();
  });

  it('shows neighbor distance when repeater node info includes valid coords', () => {
    mockHook.loggedIn = true;
    mockHook.paneData.neighbors = {
      neighbors: [
        { pubkey_prefix: 'bbbbbbbbbbbb', name: 'Neighbor', snr: 7.2, last_heard_seconds: 9 },
      ],
    };
    mockHook.paneData.nodeInfo = {
      name: 'TestRepeater',
      lat: '-31.9500',
      lon: '115.8600',
      clock_utc: null,
    };
    mockHook.paneStates.neighbors = {
      loading: false,
      attempt: 1,
      error: null,
      fetched_at: Date.now(),
    };
    mockHook.paneStates.nodeInfo = {
      loading: false,
      attempt: 1,
      error: null,
      fetched_at: Date.now(),
    };

    const contactsWithNeighbor = [
      ...contacts,
      {
        public_key: 'bbbbbbbbbbbb0000000000000000000000000000000000000000000000000000',
        name: 'Neighbor',
        type: 1,
        flags: 0,
        direct_path: null,
        direct_path_len: 0,
        direct_path_hash_mode: 0,
        route_override_path: null,
        route_override_len: null,
        route_override_hash_mode: null,
        last_advert: null,
        lat: -31.94,
        lon: 115.87,
        last_seen: null,
        on_radio: false,
        favorite: false,
        last_contacted: null,
        last_read_at: null,
        first_seen: null,
      },
    ];

    render(<RepeaterDashboard {...defaultProps} contacts={contactsWithNeighbor} />);

    expect(screen.getByText('Dist')).toBeInTheDocument();
    expect(screen.getByText('Using repeater-reported position')).toBeInTheDocument();
    expect(
      screen.queryByText(
        'Map and distance data are unavailable until this repeater has a valid position from either its advert or a Node Info fetch.'
      )
    ).not.toBeInTheDocument();
  });

  it('uses advert coords for neighbor distance when node info is unavailable', () => {
    mockHook.loggedIn = true;
    mockHook.paneData.neighbors = {
      neighbors: [
        { pubkey_prefix: 'bbbbbbbbbbbb', name: 'Neighbor', snr: 7.2, last_heard_seconds: 9 },
      ],
    };
    mockHook.paneData.nodeInfo = null;
    mockHook.paneStates.neighbors = {
      loading: false,
      attempt: 1,
      error: null,
      fetched_at: Date.now(),
    };
    mockHook.paneStates.nodeInfo = {
      loading: false,
      attempt: 0,
      error: null,
      fetched_at: null,
    };

    const contactsWithAdvertAndNeighbor = [
      {
        ...contacts[0],
        lat: -31.95,
        lon: 115.86,
      },
      {
        public_key: 'bbbbbbbbbbbb0000000000000000000000000000000000000000000000000000',
        name: 'Neighbor',
        type: 1,
        flags: 0,
        direct_path: null,
        direct_path_len: 0,
        direct_path_hash_mode: 0,
        route_override_path: null,
        route_override_len: null,
        route_override_hash_mode: null,
        last_advert: null,
        lat: -31.94,
        lon: 115.87,
        last_seen: null,
        on_radio: false,
        favorite: false,
        last_contacted: null,
        last_read_at: null,
        first_seen: null,
      },
    ];

    render(<RepeaterDashboard {...defaultProps} contacts={contactsWithAdvertAndNeighbor} />);

    expect(screen.getByText('Dist')).toBeInTheDocument();
    expect(screen.getByText('Using advert position')).toBeInTheDocument();
  });

  it('sorts the neighbors table when column headers are clicked', () => {
    mockHook.loggedIn = true;
    mockHook.paneData.neighbors = {
      neighbors: [
        { pubkey_prefix: 'cccccccccccc', name: 'Mike', snr: 5.0, last_heard_seconds: 20 },
        { pubkey_prefix: 'dddddddddddd', name: 'Zeta', snr: 9.0, last_heard_seconds: 30 },
        { pubkey_prefix: 'eeeeeeeeeeee', name: 'Alpha', snr: 1.0, last_heard_seconds: 10 },
      ],
    };
    mockHook.paneStates.neighbors = {
      loading: false,
      attempt: 1,
      error: null,
      fetched_at: Date.now(),
    };

    render(<RepeaterDashboard {...defaultProps} />);

    // Scope to the Neighbors table; the dashboard renders multiple panes at once.
    const table = screen.getByRole('columnheader', { name: /last heard/i }).closest('table')!;
    // The first child of each name cell is the bare name text node (the prefix
    // lives in a nested span), so this reads exactly the neighbor name.
    const names = () =>
      within(table)
        .getAllByRole('row')
        .slice(1)
        .map((r) => r.querySelector('td')?.firstChild?.textContent ?? '');
    const header = (re: RegExp) => within(table).getByRole('columnheader', { name: re });

    // Default order is SNR descending (preserves the pre-sorting behavior).
    expect(names()).toEqual(['Zeta', 'Mike', 'Alpha']);

    // Name ascending, then toggle to descending on a second click.
    fireEvent.click(header(/name/i));
    expect(names()).toEqual(['Alpha', 'Mike', 'Zeta']);
    fireEvent.click(header(/name/i));
    expect(names()).toEqual(['Zeta', 'Mike', 'Alpha']);

    // Last Heard ascending surfaces the most recently heard neighbor first.
    fireEvent.click(header(/last heard/i));
    expect(names()).toEqual(['Alpha', 'Mike', 'Zeta']);
  });

  it('shows fetching state with attempt counter', () => {
    mockHook.loggedIn = true;
    mockHook.paneStates.status = { loading: true, attempt: 2, error: null };

    render(<RepeaterDashboard {...defaultProps} />);

    expect(screen.getByText('Fetching (attempt 2/3)...')).toBeInTheDocument();
  });

  it('renders telemetry data when available', () => {
    mockHook.loggedIn = true;
    mockHook.paneData.status = {
      battery_volts: 4.2,
      tx_queue_len: 0,
      noise_floor_dbm: -120,
      last_rssi_dbm: -85,
      last_snr_db: 7.5,
      packets_received: 100,
      packets_sent: 50,
      airtime_seconds: 600,
      rx_airtime_seconds: 1200,
      uptime_seconds: 86400,
      sent_flood: 10,
      sent_direct: 40,
      recv_flood: 30,
      recv_direct: 70,
      flood_dups: 1,
      direct_dups: 0,
      full_events: 0,
      recv_errors: 5,
      telemetry_history: [],
    };

    render(<RepeaterDashboard {...defaultProps} />);

    expect(screen.getByText('4.200V')).toBeInTheDocument();
    expect(screen.getByText('-120 dBm')).toBeInTheDocument();
    expect(screen.getByText('7.5 dB')).toBeInTheDocument();
  });

  it('spells out the debug flags, with a tooltip per bit', () => {
    mockHook.loggedIn = true;
    mockHook.paneData.status = {
      battery_volts: 4.2,
      tx_queue_len: 0,
      noise_floor_dbm: -120,
      last_rssi_dbm: -85,
      last_snr_db: 7.5,
      packets_received: 100,
      packets_sent: 50,
      airtime_seconds: 600,
      rx_airtime_seconds: 1200,
      uptime_seconds: 86400,
      sent_flood: 10,
      sent_direct: 40,
      recv_flood: 30,
      recv_direct: 70,
      flood_dups: 1,
      direct_dups: 0,
      full_events: 16,
      recv_errors: 5,
      telemetry_history: [],
    };

    render(<RepeaterDashboard {...defaultProps} />);

    const label = screen.getByText('(radio watchdog)');
    const value = label.closest('span[title]');
    expect(value).toHaveTextContent('16 (radio watchdog)');
    expect(value?.getAttribute('title')).toMatch(/^16: no radio activity/);
    expect(value?.getAttribute('title')).toMatch(/reboot or clear stats/);
  });

  it('formats the radio tuple and preserves the raw tuple in a tooltip', () => {
    mockHook.loggedIn = true;
    mockHook.paneData.radioSettings = {
      firmware_version: 'v1.0',
      radio: '910.5250244,62.5,7,5',
      tx_power: '20',
      airtime_factor: '0',
      duty_cycle_limit: '100.0%',
      repeat_enabled: '1',
      flood_max: '3',
    };

    render(<RepeaterDashboard {...defaultProps} />);

    const formatted = screen.getByText('910.525 MHz, BW 62.5 kHz, SF7, CR5');
    expect(formatted).toBeInTheDocument();
    expect(formatted).toHaveAttribute('title', '910.5250244,62.5,7,5');
  });

  it('shows LNA state in Radio Settings and next to the noise floor once known', () => {
    mockHook.loggedIn = true;
    mockHook.paneData.status = {
      battery_volts: 4.2,
      tx_queue_len: 0,
      noise_floor_dbm: -98,
      last_rssi_dbm: -85,
      last_snr_db: 7.5,
      packets_received: 100,
      packets_sent: 50,
      airtime_seconds: 600,
      rx_airtime_seconds: 1200,
      uptime_seconds: 86400,
      sent_flood: 10,
      sent_direct: 40,
      recv_flood: 30,
      recv_direct: 70,
      flood_dups: 1,
      direct_dups: 0,
      full_events: 0,
      recv_errors: 5,
      telemetry_history: [],
    };
    mockHook.paneData.radioSettings = {
      firmware_version: 'v1.0',
      radio: '869.618,62.5,8,8',
      tx_power: '22',
      airtime_factor: '0',
      duty_cycle_limit: '100.0%',
      repeat_enabled: '1',
      flood_max: '3',
      lna: 'on',
    };

    render(<RepeaterDashboard {...defaultProps} />);

    expect(screen.getByText('LNA')).toBeInTheDocument();
    expect(screen.getByText('on')).toBeInTheDocument();
    expect(screen.getByText('-98 dBm')).toBeInTheDocument();
    expect(screen.getByText('(LNA on)')).toBeInTheDocument();
  });

  it('hides LNA when the board has none or Radio Settings is not fetched', () => {
    mockHook.loggedIn = true;
    mockHook.paneData.radioSettings = {
      firmware_version: 'v1.0',
      radio: '869.618,62.5,8,8',
      tx_power: '22',
      airtime_factor: '0',
      duty_cycle_limit: '100.0%',
      repeat_enabled: '1',
      flood_max: '3',
      lna: null,
    };

    render(<RepeaterDashboard {...defaultProps} />);

    expect(screen.queryByText('LNA')).not.toBeInTheDocument();
    expect(screen.queryByText(/\(LNA /)).not.toBeInTheDocument();
  });

  it('shows fetched time and relative age when pane data has been loaded', () => {
    mockHook.loggedIn = true;
    mockHook.paneStates.status = {
      loading: false,
      attempt: 1,
      error: null,
      fetched_at: Date.now(),
    };

    render(<RepeaterDashboard {...defaultProps} />);

    expect(screen.getByText(/Fetched .*Just now/)).toBeInTheDocument();
  });

  it('keeps repeater clock drift anchored to fetch time across remounts', () => {
    vi.useFakeTimers();
    try {
      const fetchedAt = Date.UTC(2024, 0, 1, 12, 0, 0);
      vi.setSystemTime(fetchedAt);

      mockHook.loggedIn = true;
      mockHook.paneData.nodeInfo = {
        name: 'TestRepeater',
        lat: null,
        lon: null,
        clock_utc: '11:59:30 - 1/1/2024 UTC',
      };
      mockHook.paneStates.nodeInfo = {
        loading: false,
        attempt: 1,
        error: null,
        fetched_at: fetchedAt,
      };

      const firstRender = render(<RepeaterDashboard {...defaultProps} />);
      expect(screen.getByText(/\(drift: 30s\)/)).toBeInTheDocument();

      vi.setSystemTime(fetchedAt + 10 * 60 * 1000);
      firstRender.unmount();

      render(<RepeaterDashboard {...defaultProps} />);
      expect(screen.getByText(/\(drift: 30s\)/)).toBeInTheDocument();
      expect(screen.queryByText(/\(drift: 10m30s\)/)).not.toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it('renders action buttons', () => {
    mockHook.loggedIn = true;

    render(<RepeaterDashboard {...defaultProps} />);

    expect(screen.getByText('Zero Hop Advert')).toBeInTheDocument();
    expect(screen.getByText('Flood Advert')).toBeInTheDocument();
    expect(screen.getByText('Sync Clock')).toBeInTheDocument();
    expect(screen.getByText('Reboot')).toBeInTheDocument();
  });

  it('calls onTrace when trace button clicked', () => {
    render(<RepeaterDashboard {...defaultProps} />);

    // The trace button has title "Direct Trace"
    fireEvent.click(screen.getByTitle('Direct Trace'));
    expect(defaultProps.onTrace).toHaveBeenCalledTimes(1);
  });

  it('console shows placeholder when empty', () => {
    mockHook.loggedIn = true;

    render(<RepeaterDashboard {...defaultProps} />);

    expect(screen.getByText('Type a CLI command below...')).toBeInTheDocument();
  });

  it('console input does not autocapitalise or autocorrect', () => {
    mockHook.loggedIn = true;

    render(<RepeaterDashboard {...defaultProps} />);

    const input = screen.getByLabelText('Console command');
    expect(input).toHaveAttribute('autocapitalize', 'none');
    expect(input).toHaveAttribute('autocorrect', 'off');
    expect(input).toHaveAttribute('spellcheck', 'false');
  });

  describe('console command history recall', () => {
    const sent = (command: string) => ({
      command,
      response: '',
      timestamp: 0,
      outgoing: true,
    });

    beforeEach(() => {
      mockHook.loggedIn = true;
      mockHook.consoleHistory = [sent('advert'), sent('advert'), sent('clock sync')];
    });

    it('arrow up recalls the last command', () => {
      render(<RepeaterDashboard {...defaultProps} />);

      const input = screen.getByLabelText('Console command') as HTMLInputElement;
      fireEvent.keyDown(input, { key: 'ArrowUp' });
      expect(input.value).toBe('clock sync');
    });

    it('repeated arrow up walks further back, deduping consecutive repeats', () => {
      render(<RepeaterDashboard {...defaultProps} />);

      const input = screen.getByLabelText('Console command') as HTMLInputElement;
      fireEvent.keyDown(input, { key: 'ArrowUp' });
      fireEvent.keyDown(input, { key: 'ArrowUp' });
      expect(input.value).toBe('advert');

      // Only two distinct entries, so the third press is a no-op
      fireEvent.keyDown(input, { key: 'ArrowUp' });
      expect(input.value).toBe('advert');
    });

    it('arrow down returns toward the empty input', () => {
      render(<RepeaterDashboard {...defaultProps} />);

      const input = screen.getByLabelText('Console command') as HTMLInputElement;
      fireEvent.keyDown(input, { key: 'ArrowUp' });
      fireEvent.keyDown(input, { key: 'ArrowUp' });
      fireEvent.keyDown(input, { key: 'ArrowDown' });
      expect(input.value).toBe('clock sync');

      fireEvent.keyDown(input, { key: 'ArrowDown' });
      expect(input.value).toBe('');
    });

    it('is a no-op with empty history', () => {
      mockHook.consoleHistory = [];

      render(<RepeaterDashboard {...defaultProps} />);

      const input = screen.getByLabelText('Console command') as HTMLInputElement;
      fireEvent.change(input, { target: { value: 'partial' } });
      fireEvent.keyDown(input, { key: 'ArrowUp' });
      expect(input.value).toBe('partial');
    });

    it('links out to the MeshCore CLI docs', () => {
      render(<RepeaterDashboard {...defaultProps} />);

      const link = screen.getByRole('link', { name: 'CLI docs' });
      expect(link).toHaveAttribute('href', 'https://docs.meshcore.io/cli_commands/');
      expect(link).toHaveAttribute('target', '_blank');
    });
  });

  describe('path type display and reset', () => {
    it('shows flood when direct_path_len is -1', () => {
      render(<RepeaterDashboard {...defaultProps} />);

      expect(screen.getByText('flood')).toBeInTheDocument();
    });

    it('shows direct when direct_path_len is 0', () => {
      const directContacts: Contact[] = [
        { ...contacts[0], direct_path_len: 0, last_seen: 1700000000 },
      ];

      render(<RepeaterDashboard {...defaultProps} contacts={directContacts} />);

      expect(screen.getByText('direct')).toBeInTheDocument();
    });

    it('shows N hops when direct_path_len > 0', () => {
      const hoppedContacts: Contact[] = [
        { ...contacts[0], direct_path_len: 3, last_seen: 1700000000 },
      ];

      render(<RepeaterDashboard {...defaultProps} contacts={hoppedContacts} />);

      expect(screen.getByText('3 hops')).toBeInTheDocument();
    });

    it('shows 1 hop (singular) for single hop', () => {
      const oneHopContacts: Contact[] = [
        { ...contacts[0], direct_path_len: 1, last_seen: 1700000000 },
      ];

      render(<RepeaterDashboard {...defaultProps} contacts={oneHopContacts} />);

      expect(screen.getByText('1 hop')).toBeInTheDocument();
    });

    it('direct path is clickable, underlined, and marked as editable', () => {
      const directContacts: Contact[] = [
        { ...contacts[0], direct_path_len: 0, last_seen: 1700000000 },
      ];

      render(<RepeaterDashboard {...defaultProps} contacts={directContacts} />);

      const directEl = screen.getByTitle('Click to edit routing override');
      expect(directEl).toBeInTheDocument();
      expect(directEl.textContent).toBe('direct');
      expect(directEl.className).toContain('underline');
    });

    it('shows forced decorator when a routing override is active', () => {
      const forcedContacts: Contact[] = [
        {
          ...contacts[0],
          direct_path_len: 1,
          last_seen: 1700000000,
          route_override_path: 'ae92f13e',
          route_override_len: 2,
          route_override_hash_mode: 1,
        },
      ];

      render(<RepeaterDashboard {...defaultProps} contacts={forcedContacts} />);

      expect(screen.getByText('2 hops')).toBeInTheDocument();
      expect(screen.getByText('(forced)')).toBeInTheDocument();
    });

    it('clicking direct path opens modal and can force direct routing', async () => {
      const directContacts: Contact[] = [
        { ...contacts[0], direct_path_len: 0, last_seen: 1700000000 },
      ];

      const { api } = await import('../api');
      const overrideSpy = vi.spyOn(api, 'setContactRoutingOverride').mockResolvedValue({
        status: 'ok',
        public_key: REPEATER_KEY,
      });

      render(<RepeaterDashboard {...defaultProps} contacts={directContacts} />);

      fireEvent.click(screen.getByTitle('Click to edit routing override'));
      expect(await screen.findByRole('dialog')).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Force Direct' }));

      await waitFor(() => {
        expect(overrideSpy).toHaveBeenCalledWith(REPEATER_KEY, '0');
      });

      overrideSpy.mockRestore();
    });

    it('closing the routing override modal does not call the API', async () => {
      const directContacts: Contact[] = [
        { ...contacts[0], direct_path_len: 0, last_seen: 1700000000 },
      ];

      const { api } = await import('../api');
      const overrideSpy = vi.spyOn(api, 'setContactRoutingOverride').mockResolvedValue({
        status: 'ok',
        public_key: REPEATER_KEY,
      });

      render(<RepeaterDashboard {...defaultProps} contacts={directContacts} />);

      fireEvent.click(screen.getByTitle('Click to edit routing override'));
      expect(await screen.findByRole('dialog')).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));

      expect(overrideSpy).not.toHaveBeenCalled();

      overrideSpy.mockRestore();
    });
  });

  describe('telemetry history', () => {
    beforeEach(async () => {
      const { api } = await import('../api');
      vi.mocked(api.repeaterTelemetryHistory).mockResolvedValue([]);
    });

    it('loads telemetry history on mount when logged in', async () => {
      const { api } = await import('../api');
      mockHook.loggedIn = true;

      render(<RepeaterDashboard {...defaultProps} />);

      await waitFor(() => {
        expect(api.repeaterTelemetryHistory).toHaveBeenCalledWith(REPEATER_KEY);
      });
    });

    it('shows telemetry history pane in logged-in view even before status fetch', () => {
      mockHook.loggedIn = true;

      render(<RepeaterDashboard {...defaultProps} />);

      expect(screen.getByText('Telemetry History')).toBeInTheDocument();
      expect(screen.getByText(/No history yet/)).toBeInTheDocument();
    });

    it('updates history from live status fetch', async () => {
      const { api } = await import('../api');
      const historySpy = vi.mocked(api.repeaterTelemetryHistory);
      const liveEntry = { timestamp: 1700000000, data: { battery_volts: 4.2 } };
      historySpy.mockResolvedValue([]);

      mockHook.loggedIn = true;
      mockHook.paneData.status = {
        battery_volts: 4.2,
        tx_queue_len: 0,
        noise_floor_dbm: -120,
        last_rssi_dbm: -85,
        last_snr_db: 7.5,
        packets_received: 100,
        packets_sent: 50,
        airtime_seconds: 600,
        rx_airtime_seconds: 1200,
        uptime_seconds: 86400,
        sent_flood: 10,
        sent_direct: 40,
        recv_flood: 30,
        recv_direct: 70,
        flood_dups: 1,
        direct_dups: 0,
        full_events: 0,
        recv_errors: null,
        telemetry_history: [liveEntry],
      };

      render(<RepeaterDashboard {...defaultProps} />);

      await waitFor(() => {
        expect(screen.getByText('1 samples')).toBeInTheDocument();
      });
    });

    it('does not let an older preload overwrite newer live status history', async () => {
      const { api } = await import('../api');
      const historySpy = vi.mocked(api.repeaterTelemetryHistory);
      const deferred = createDeferred<{ timestamp: number; data: { battery_volts: number } }[]>();
      historySpy.mockReturnValue(deferred.promise);

      mockHook.loggedIn = true;
      mockHook.paneData.status = {
        battery_volts: 4.2,
        tx_queue_len: 0,
        noise_floor_dbm: -120,
        last_rssi_dbm: -85,
        last_snr_db: 7.5,
        packets_received: 100,
        packets_sent: 50,
        airtime_seconds: 600,
        rx_airtime_seconds: 1200,
        uptime_seconds: 86400,
        sent_flood: 10,
        sent_direct: 40,
        recv_flood: 30,
        recv_direct: 70,
        flood_dups: 1,
        direct_dups: 0,
        full_events: 0,
        recv_errors: null,
        telemetry_history: [{ timestamp: 1700000000, data: { battery_volts: 4.2 } }],
      };

      render(<RepeaterDashboard {...defaultProps} />);

      await waitFor(() => {
        expect(screen.getByText('1 samples')).toBeInTheDocument();
      });

      deferred.resolve([{ timestamp: 1690000000, data: { battery_volts: 3.9 } }]);
      await deferred.promise;

      expect(screen.getByText('1 samples')).toBeInTheDocument();
    });
  });

  describe('panes while a LoRa round trip is running', () => {
    it('greys and blocks the panes while the LAN session opens', async () => {
      mockHook.loggedIn = true;
      let finish: (value: RepeaterLanStatus) => void = () => {};
      vi.mocked(api.getRepeaterLan).mockResolvedValue({ ...LAN_OFF, enabled: true });
      vi.mocked(api.connectRepeaterLan).mockReturnValueOnce(
        new Promise<RepeaterLanStatus>((resolve) => {
          finish = resolve;
        })
      );
      render(<RepeaterDashboard {...defaultProps} />);

      expect(await screen.findByText('Connecting (over LoRa)…')).toBeInTheDocument();
      const panes = screen.getByTestId('repeater-panes');
      expect(panes).toHaveClass('opacity-50');
      expect(panes).toHaveAttribute('inert');
      expect(panes).toHaveAttribute('aria-busy', 'true');
      expect(screen.getByRole('button', { name: 'Load All' })).toBeDisabled();

      finish(LAN_CONNECTED);
      expect(await screen.findByText('Commands via Wi-Fi, 192.168.18.58')).toBeInTheDocument();
      expect(panes).not.toHaveClass('opacity-50');
      expect(panes).not.toHaveAttribute('inert');
      expect(panes).not.toHaveAttribute('aria-busy');
      expect(screen.getByRole('button', { name: 'Load All' })).toBeEnabled();
    });

    it('blocks clicks without greying until the LAN setting is read', async () => {
      mockHook.loggedIn = true;
      let answer: (value: RepeaterLanStatus) => void = () => {};
      vi.mocked(api.getRepeaterLan).mockReturnValueOnce(
        new Promise<RepeaterLanStatus>((resolve) => {
          answer = resolve;
        })
      );
      render(<RepeaterDashboard {...defaultProps} />);

      const panes = screen.getByTestId('repeater-panes');
      expect(panes).toHaveAttribute('inert');
      expect(panes).not.toHaveClass('opacity-50');

      answer(LAN_OFF);
      expect(await screen.findByRole('checkbox', { name: /Use LAN/ })).toBeInTheDocument();
      expect(panes).not.toHaveAttribute('inert');
      expect(panes).not.toHaveClass('opacity-50');
    });

    it('greys the panes during a login retry', async () => {
      mockHook.loggedIn = true;
      mockHook.loginLoading = true;
      render(<RepeaterDashboard {...defaultProps} />);

      await screen.findByRole('checkbox', { name: /Use LAN/ });
      const panes = screen.getByTestId('repeater-panes');
      expect(panes).toHaveClass('opacity-50');
      expect(panes).toHaveAttribute('inert');
    });
  });

  describe('LAN access', () => {
    it('is off by default and does not connect', async () => {
      mockHook.loggedIn = true;
      render(<RepeaterDashboard {...defaultProps} />);

      const box = await screen.findByRole('checkbox', { name: /Use LAN/ });
      expect(box).toHaveAttribute('data-state', 'unchecked');
      expect(api.connectRepeaterLan).not.toHaveBeenCalled();
    });

    it('connects after login when switched on, and closes on leaving', async () => {
      mockHook.loggedIn = true;
      vi.mocked(api.getRepeaterLan).mockResolvedValue({ ...LAN_OFF, enabled: true });
      const { unmount } = render(<RepeaterDashboard {...defaultProps} />);

      expect(await screen.findByText('Commands via Wi-Fi, 192.168.18.58')).toBeInTheDocument();
      expect(api.connectRepeaterLan).toHaveBeenCalledTimes(1);

      unmount();
      expect(api.disconnectRepeaterLanBeacon).toHaveBeenCalledWith(defaultProps.conversation.id);
    });

    it('switching on saves the choice and connects', async () => {
      mockHook.loggedIn = true;
      render(<RepeaterDashboard {...defaultProps} />);

      fireEvent.click(await screen.findByRole('checkbox', { name: /Use LAN/ }));

      await waitFor(() =>
        expect(api.setRepeaterLan).toHaveBeenCalledWith(defaultProps.conversation.id, true)
      );
      expect(await screen.findByText('Commands via Wi-Fi, 192.168.18.58')).toBeInTheDocument();
    });

    it('shows why it is using LoRa and offers to connect again', async () => {
      mockHook.loggedIn = true;
      vi.mocked(api.getRepeaterLan).mockResolvedValue({ ...LAN_OFF, enabled: true });
      vi.mocked(api.connectRepeaterLan).mockResolvedValueOnce({
        ...LAN_OFF,
        enabled: true,
        detail: 'web config on 192.168.18.58 not reachable (ConnectTimeout)',
      });
      render(<RepeaterDashboard {...defaultProps} />);

      expect(await screen.findByText(/Using LoRa: web config on/)).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Connect' }));
      expect(await screen.findByText('Commands via Wi-Fi, 192.168.18.58')).toBeInTheDocument();
    });

    it('re-reads the state after a console command, e.g. start ota closing the session', async () => {
      mockHook.loggedIn = true;
      vi.mocked(api.getRepeaterLan).mockResolvedValue({ ...LAN_OFF, enabled: true });
      const { rerender } = render(<RepeaterDashboard {...defaultProps} />);
      expect(await screen.findByText('Commands via Wi-Fi, 192.168.18.58')).toBeInTheDocument();

      mockHook.consoleLoading = true;
      rerender(<RepeaterDashboard {...defaultProps} />);
      vi.mocked(api.getRepeaterLan).mockResolvedValue({
        ...LAN_OFF,
        enabled: true,
        detail: 'closed for `start ota`; LoRa only until you connect again',
      });
      mockHook.consoleLoading = false;
      rerender(<RepeaterDashboard {...defaultProps} />);

      expect(await screen.findByText(/Using LoRa: closed for `start ota`/)).toBeInTheDocument();
      expect(api.connectRepeaterLan).toHaveBeenCalledTimes(1); // no automatic reconnect
    });

    it('does nothing before login', async () => {
      vi.mocked(api.getRepeaterLan).mockResolvedValue({ ...LAN_OFF, enabled: true });
      render(<RepeaterDashboard {...defaultProps} />);
      await waitFor(() => expect(api.getRepeaterLan).toHaveBeenCalled());
      expect(api.connectRepeaterLan).not.toHaveBeenCalled();
    });
  });
});
