import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, within } from '@testing-library/react';
import { PacketFilterPane } from '../components/repeater/RepeaterPacketFilterPane';
import type {
  FilterTypeCount,
  PaneState,
  RepeaterFilterDetailsResponse,
  RepeaterFilterResponse,
} from '../types';

const idle: PaneState = { loading: false, attempt: 0, error: null };

function t(type: number, name: string, extra: Partial<FilterTypeCount>): FilterTypeCount {
  return { type, name, count: null, limit: null, secs: null, soft: null, ...extra };
}

// The shed repeater after its first hour (dry run), as the backend parses it.
const shed: RepeaterFilterResponse = {
  supported: true,
  enabled: true,
  dry_run: true,
  totals: { hops: 50, rate: 0, channel: 0, hash: 7, malformed: 0 },
  hop_limits: [t(0, 'REQ', { limit: 8 }), t(5, 'GRP_TXT', { limit: 16 })],
  hop_drops: [t(0, 'REQ', { count: 32, limit: 8 }), t(2, 'TXT_MSG', { count: 9, limit: 8 })],
  hash: {
    blocked: 7,
    one_byte: 7,
    two_byte: 0,
    three_byte: 0,
    top_types: [t(5, 'GRP_TXT', { count: 5 })],
  },
  fork_available: true,
  geo: {
    enabled: true,
    lat: 52.37,
    lon: 4.9,
    radius_km: 15,
    list_size: 6071,
    channels: 'Public',
    active: true,
    checked: 6,
    judged: 6,
    dropped: 4,
  },
  loop: { enabled: true, dropped: 3, top_types: [t(5, 'GRP_TXT', { count: 3 })] },
  raw: { filter: 'Filter on: Blocked [ Hops: 50 ] (dry-run)' },
  truncated: [],
};

function renderPane(
  data: RepeaterFilterResponse | null,
  details: RepeaterFilterDetailsResponse | null = null,
  onLoadDetails = vi.fn()
) {
  render(
    <PacketFilterPane
      data={data}
      state={idle}
      onRefresh={vi.fn()}
      details={details}
      detailsState={idle}
      onLoadDetails={onLoadDetails}
    />
  );
  return onLoadDetails;
}

function row(label: string) {
  const table = screen.getByRole('table', { name: 'Packet filter drops' });
  const cell = within(table).getByText(label);
  return cell.closest('tr') as HTMLElement;
}

describe('PacketFilterPane', () => {
  it('shows not fetched before loading', () => {
    renderPane(null);
    expect(screen.getByText('<not fetched>')).toBeInTheDocument();
  });

  it('shows the drops per rule with a dry-run label', () => {
    renderPane(shed);

    expect(screen.getByText('Dry run')).toBeInTheDocument();
    expect(screen.getByText('Would drop')).toBeInTheDocument();
    expect(within(row('Hop limit')).getByText('50')).toBeInTheDocument();
    expect(within(row('Hop limit')).getByText(/REQ 32 \(max 8\)/)).toBeInTheDocument();
    expect(within(row('1-byte path')).getByText('7')).toBeInTheDocument();
    expect(within(row('Geofence')).getByText('4')).toBeInTheDocument();
    expect(within(row('Geofence')).getByText('of 6 judged')).toBeInTheDocument();
    expect(within(row('Geofence')).getByText(/15 km around 52\.37, 4\.9$/)).toBeInTheDocument();
    expect(within(row('Loop')).getByText('3')).toBeInTheDocument();
    expect(screen.getByText(/Hop limits: REQ 8 · GRP_TXT 16/)).toBeInTheDocument();
    // No total: one packet can be counted by several rules.
    expect(screen.queryByText('Total')).not.toBeInTheDocument();
  });

  it('says Dropped when dry run is off', () => {
    renderPane({ ...shed, dry_run: false });
    expect(screen.queryByText('Dry run')).not.toBeInTheDocument();
    expect(screen.getByText('Dropped')).toBeInTheDocument();
  });

  it('hides the fork rows on DMC firmware', () => {
    renderPane({ ...shed, fork_available: false, geo: null, loop: null });
    const table = screen.getByRole('table', { name: 'Packet filter drops' });
    expect(within(table).queryByText('Geofence')).not.toBeInTheDocument();
    expect(within(table).queryByText('Loop')).not.toBeInTheDocument();
  });

  it('leaves the centre out when no circle is set', () => {
    renderPane({ ...shed, geo: { ...shed.geo!, lat: null, lon: null, radius_km: null } });
    expect(within(row('Geofence')).queryByText(/km/)).not.toBeInTheDocument();
  });

  it('shows no reply for missing values', () => {
    renderPane({ ...shed, totals: null, hash: null });
    expect(within(row('Rate limit')).getByText('no reply')).toBeInTheDocument();
  });

  it('explains unsupported firmware and missing replies', () => {
    renderPane({ ...shed, supported: false, raw: { filter: 'Unknown command' } });
    expect(screen.getByText(/has no packet filter/)).toBeInTheDocument();
    expect(screen.getByText('Unknown command')).toBeInTheDocument();
  });

  it('explains a missing reply to the probe', () => {
    renderPane({ ...shed, supported: null, raw: { filter: null } });
    expect(screen.getByText(/need an admin login/)).toBeInTheDocument();
  });

  it('flags cut-off replies', () => {
    renderPane({ ...shed, truncated: ['filter stats hops'] });
    expect(screen.getByText('Cut off by the repeater: filter stats hops')).toBeInTheDocument();
  });

  it('loads and shows details on demand', () => {
    const onLoad = renderPane(shed);
    fireEvent.click(screen.getByText('More details'));
    expect(onLoad).toHaveBeenCalledTimes(1);
  });

  it('renders the details', () => {
    renderPane(shed, {
      min_hash_bytes: 2,
      rate_limits: [t(5, 'GRP_TXT', { limit: 20, secs: 60, soft: '0' })],
      rate_drops: [],
      rate_drops_none: true,
      saved_airtime_ms: 52310,
      geo_channels: 'Public',
      geo_list: 'list 6071, built 2026-12-10 14:39Z, checked 6m ago, unchanged',
      raw: {},
      truncated: [],
    });

    expect(screen.getByText('2 bytes')).toBeInTheDocument();
    expect(screen.getByText('52s')).toBeInTheDocument();
    expect(screen.getByText('GRP_TXT 20/60s')).toBeInTheDocument();
    expect(screen.getByText('none')).toBeInTheDocument();
    expect(screen.getByText('Refresh details')).toBeInTheDocument();
  });
});
