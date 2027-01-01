import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, within, waitFor } from '@testing-library/react';

vi.mock('../api', () => ({
  api: { repeaterFilterForgedList: vi.fn(), updateSettings: vi.fn() },
}));

vi.mock('../components/ui/sonner', () => ({
  toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }),
}));

import { api } from '../api';
import { PacketFilterPane } from '../components/repeater/RepeaterPacketFilterPane';
import type {
  Contact,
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
  saved_airtime_ms: 52310,
  hop_drops: [t(0, 'REQ', { count: 32, limit: 8 }), t(2, 'TXT_MSG', { count: 9, limit: 8 })],
  fork_available: true,
  geo: {
    enabled: true,
    lat: 52.37,
    lon: 4.9,
    radius_km: 15,
    list_size: 6071,
    channels: 'Public',
    active: null,
    checked: null,
    judged: 6,
    dropped: 4,
  },
  loop: { enabled: true, dropped: 3, top_types: [] },
  raw: { filter: 'Filter on: Blocked [ Hops: 50 ] (dry-run)' },
  truncated: [],
};

function repeater(publicKey: string, name: string): Contact {
  return {
    public_key: publicKey,
    name,
    type: 2,
    flags: 0,
    direct_path: null,
    direct_path_len: -1,
    direct_path_hash_mode: -1,
    last_advert: null,
    lat: null,
    lon: null,
    last_seen: null,
    on_radio: false,
    favorite: false,
    last_contacted: null,
    last_read_at: null,
    first_seen: null,
  };
}

const CONTACTS = [
  repeater('a1b2' + '0'.repeat(60), 'Cornmeister'),
  repeater('011e' + '1'.repeat(60), 'Eenrum'),
  repeater('011e' + '2'.repeat(60), 'Ezinge'),
];

const NO_DETAILS = {
  min_hash_bytes: null,
  hop_limits: [],
  hash: null,
  rate_limits: [],
  rate_drops: [],
  rate_drops_none: false,
  geo_stats: null,
  geo_channels: null,
  geo_list: null,
  raw: {},
  truncated: [],
};

function renderPane(
  data: RepeaterFilterResponse | null,
  details: RepeaterFilterDetailsResponse | null = null,
  onLoadDetails = vi.fn()
) {
  render(
    <PacketFilterPane
      publicKey="ab"
      contacts={CONTACTS}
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
  beforeEach(() => {
    vi.mocked(api.repeaterFilterForgedList).mockReset();
    vi.mocked(api.updateSettings).mockReset();
  });

  describe('impossible jump (part of the geofence)', () => {
    it('shows its share without changing the geofence count', () => {
      renderPane({ ...shed, geo_jump: { enabled: true, km: 25, dropped: 3 } });
      const geofence = row('Geofence');
      expect(within(geofence).getByText('4')).toBeInTheDocument();
      expect(geofence).toHaveTextContent('made-up start: 3 (jump over 25 km)');
    });

    it('says when the check is off', () => {
      renderPane({ ...shed, geo_jump: { enabled: false, km: null, dropped: null } });
      expect(row('Geofence')).toHaveTextContent('jump check off');
    });

    it('names the prefix list on builds without the full list', () => {
      renderPane({
        ...shed,
        geo: { ...shed.geo!, prefix_list: true, list_size: 40, radius_km: null },
      });
      expect(row('Geofence')).toHaveTextContent('prefix list 40');
    });

    it('shows nothing on firmware without the rule', () => {
      renderPane({ ...shed, geo_jump: null });
      expect(row('Geofence')).not.toHaveTextContent(/jump/);
    });
  });

  describe('made-up hops and airtime gate', () => {
    const withRules: RepeaterFilterResponse = {
      ...shed,
      forged: { active: true, hashes: 52, run: 3, dropped: 17 },
      air_gate: { enabled: false, limit: '10%', dropped: 0, over_limit: ['A1B2'], over_count: 1 },
    };

    it('adds the dropped direct messages to the total and says how many', () => {
      renderPane({
        ...withRules,
        forged: { active: true, hashes: 52, run: 3, dropped: 17, dm_enabled: true, dm_dropped: 4 },
      });
      const forgedRow = row('Made-up hops');
      expect(within(forgedRow).getByText('21')).toBeInTheDocument();
      expect(forgedRow).toHaveTextContent(
        'of which 4 DM · 52 hashes · first 3 hops listed · DMs on'
      );
    });

    it('says when the option is off', () => {
      renderPane({
        ...withRules,
        forged: { active: true, hashes: 52, run: 3, dropped: 17, dm_enabled: false, dm_dropped: 0 },
      });
      const forgedRow = row('Made-up hops');
      expect(within(forgedRow).getByText('17')).toBeInTheDocument();
      expect(forgedRow).toHaveTextContent('52 hashes · first 3 hops listed · DMs off');
      expect(forgedRow).not.toHaveTextContent('of which');
    });

    it('shows both rows, with the neighbour over the limit by name', () => {
      renderPane(withRules);
      const forgedRow = row('Made-up hops');
      expect(within(forgedRow).getByText('17')).toBeInTheDocument();
      expect(within(forgedRow).getByText(/52 hashes · first 3 hops listed/)).toBeInTheDocument();
      expect(forgedRow).not.toHaveTextContent(/DM/);
      const gateRow = row('Airtime gate');
      expect(within(gateRow).getByText('Off')).toBeInTheDocument();
      expect(within(gateRow).getByText('limit 10%')).toBeInTheDocument();
      expect(within(gateRow).getByText(/Cornmeister/)).toBeInTheDocument();
    });

    it('lists the rules in the order the firmware applies them', () => {
      renderPane(withRules);
      const table = screen.getByRole('table', { name: 'Packet filter drops' });
      const labels = within(table)
        .getAllByRole('row')
        .slice(1)
        .map((r) => r.querySelector('td')?.textContent);
      expect(labels).toEqual([
        '1-byte path',
        'Loop',
        'Made-up hops',
        'Airtime gate',
        'Hop limit',
        'Rate limit',
        'Channel',
        'Geofence',
        'Malformed',
      ]);
      expect(within(table).getByText('Rate limit')).toHaveAttribute(
        'title',
        expect.stringMatching(/channel messages and group data are rate-limited last/)
      );
    });

    it('shows an active spam run and the blocked path prefixes, in firmware order', () => {
      renderPane({
        ...withRules,
        geo_run: {
          enabled: true,
          state: 'active',
          active_minutes: 12,
          fast: { count: 10, minutes: 10, now: 18, now_capped: false },
          slow: { count: 20, minutes: 30, now: 41, now_capped: false },
          dropped: 23,
          runs: 2,
          channels: ['Public', '#nl'],
          channels_cut: false,
        },
        path_block: {
          total: 500,
          prefixes: [
            { hash: 'C337', count: 412 },
            { hash: 'A1B2', count: 88 },
          ],
        },
      });
      const runRow = row('Spam run');
      expect(within(runRow).getByText('23')).toBeInTheDocument();
      expect(within(runRow).getByText('active 12m')).toBeInTheDocument();
      expect(runRow).toHaveTextContent(
        '18 recognised in 10 min (from 10) · 41 through the area in 30 min (from 20) · 2 runs · Public, #nl'
      );
      const pathRow = row('Blocked path');
      expect(within(pathRow).getByText('500')).toBeInTheDocument();
      expect(pathRow).toHaveTextContent('C337 412 · Cornmeister A1B2 88');

      const table = screen.getByRole('table', { name: 'Packet filter drops' });
      const labels = within(table)
        .getAllByRole('row')
        .slice(1)
        .map((r) => r.querySelector('td')?.textContent);
      expect(labels.indexOf('Blocked path')).toBe(labels.indexOf('Made-up hops') - 1);
      expect(labels.indexOf('Spam run')).toBe(labels.indexOf('Geofence') + 1);
    });

    it('shows a switched-off spam run, a trigger off and 100+', () => {
      renderPane({
        ...withRules,
        geo_run: {
          enabled: true,
          state: 'idle',
          active_minutes: null,
          fast: null,
          slow: { count: 20, minutes: 30, now: 100, now_capped: true },
          dropped: 0,
          runs: 0,
          channels: ['Public', '#nl'],
          channels_cut: true,
        },
      });
      expect(row('Spam run')).toHaveTextContent(
        'idlefast off · 100+ through the area in 30 min (from 20) · 0 runs · Public, #nl …'
      );
    });

    it('hides both rows on firmware without them', () => {
      renderPane(withRules);
      const table = screen.getByRole('table', { name: 'Packet filter drops' });
      expect(within(table).queryByText('Spam run')).not.toBeInTheDocument();
      expect(within(table).queryByText('Blocked path')).not.toBeInTheDocument();
    });

    it('says when the made-up hops list is empty', () => {
      renderPane({ ...withRules, forged: { active: false, hashes: 0, run: null, dropped: null } });
      expect(within(row('Made-up hops')).getByText('list empty, inactive')).toBeInTheDocument();
    });

    it('hides both rows on firmware without them', () => {
      renderPane(shed);
      const table = screen.getByRole('table', { name: 'Packet filter drops' });
      expect(within(table).queryByText('Made-up hops')).not.toBeInTheDocument();
      expect(within(table).queryByText('Airtime gate')).not.toBeInTheDocument();
    });

    it('lists the neighbours airtime in the details, busiest first', () => {
      renderPane(withRules, {
        ...NO_DETAILS,
        air_limit: '10%',
        air_gate_enabled: false,
        air_neighbours: [
          { hash: 'A1B2', percent: 11.4, over: true },
          { hash: 'C3D4', percent: 4.1, over: false },
        ],
      });
      const value = screen.getByText('Airtime per neighbour').parentElement as HTMLElement;
      expect(value).toHaveTextContent('Cornmeister A1B2 11.4% (over) · C3D4 4.1%');
    });

    it('shows the list read over the LAN with the details, names marked when unsure', () => {
      renderPane(withRules, {
        ...NO_DETAILS,
        forged_list: { hashes: ['011E', '0490'], complete: true, via_lan: true },
      });
      const value = screen.getByText('Made-up hops list').parentElement as HTMLElement;
      expect(value).toHaveTextContent('Eenrum? 011E · 0490');
      expect(screen.getByTitle('011E: Eenrum, Ezinge')).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /Load list/ })).not.toBeInTheDocument();
    });

    it("copies a complete list and the run to RemoteTerm's own filter", async () => {
      vi.mocked(api.updateSettings).mockResolvedValue({
        made_up_hops_run: 3,
        made_up_hops_filter: false,
      } as never);
      renderPane(withRules, {
        ...NO_DETAILS,
        forged_list: { hashes: ['011E', '0490'], complete: true, via_lan: true },
      });
      fireEvent.click(screen.getByRole('button', { name: "Use in RemoteTerm's filter" }));
      await waitFor(() =>
        expect(api.updateSettings).toHaveBeenCalledWith({
          made_up_hops_list: ['011E', '0490'],
          made_up_hops_run: 3,
        })
      );
    });

    it('does not copy an incomplete list', () => {
      renderPane(withRules, {
        ...NO_DETAILS,
        forged_list: { hashes: ['011E'], complete: false, via_lan: false },
      });
      expect(screen.getByRole('button', { name: "Use in RemoteTerm's filter" })).toBeDisabled();
    });

    it('loads the list on demand without a LAN connection', async () => {
      vi.mocked(api.repeaterFilterForgedList).mockResolvedValue({
        hashes: ['011E'],
        complete: false,
        via_lan: false,
      });
      renderPane(withRules, NO_DETAILS);
      fireEvent.click(screen.getByRole('button', { name: /Load list/ }));

      await waitFor(() => expect(screen.getByText(/incomplete/)).toBeInTheDocument());
      expect(api.repeaterFilterForgedList).toHaveBeenCalledWith('ab');
      expect(screen.getByText('Made-up hops list').parentElement).toHaveTextContent('Eenrum? 011E');
    });
  });

  it('shows not fetched before loading', () => {
    renderPane(null);
    expect(screen.getByText('<not fetched>')).toBeInTheDocument();
  });

  it('shows the drops per rule with a dry-run label', () => {
    renderPane(shed);

    expect(screen.getByText('Dry run')).toBeInTheDocument();
    expect(screen.getByText('Airtime that would be saved')).toBeInTheDocument();
    expect(screen.getByTitle('52,310 ms')).toHaveTextContent('52s');
    expect(screen.getByText('Would drop')).toBeInTheDocument();
    expect(within(row('Hop limit')).getByText('50')).toBeInTheDocument();
    expect(within(row('Hop limit')).getByText(/REQ 32 \(max 8\)/)).toBeInTheDocument();
    expect(within(row('1-byte path')).getByText('7')).toBeInTheDocument();
    expect(within(row('Geofence')).getByText('4')).toBeInTheDocument();
    expect(within(row('Geofence')).getByText('of 6 judged')).toBeInTheDocument();
    expect(within(row('Geofence')).getByText(/15 km around 52\.37, 4\.9$/)).toBeInTheDocument();
    expect(within(row('Loop')).getByText('3')).toBeInTheDocument();
    // No total: one packet can be counted by several rules.
    expect(screen.queryByText('Total')).not.toBeInTheDocument();
  });

  it('says Dropped when dry run is off', () => {
    renderPane({ ...shed, dry_run: false });
    expect(screen.queryByText('Dry run')).not.toBeInTheDocument();
    expect(screen.getByText('Airtime saved')).toBeInTheDocument();
    expect(screen.getByText('Dropped')).toBeInTheDocument();
  });

  it('hides the geofence and loop rows on DMC firmware without a loop check', () => {
    renderPane({ ...shed, fork_available: false, geo: null, loop: null });
    const table = screen.getByRole('table', { name: 'Packet filter drops' });
    expect(within(table).queryByText('Geofence')).not.toBeInTheDocument();
    expect(within(table).queryByText('Loop')).not.toBeInTheDocument();
  });

  it('shows the loop row on DMC firmware with its loop check, with the types', () => {
    renderPane({
      ...shed,
      fork_available: false,
      geo: null,
      loop: {
        enabled: true,
        dropped: 61,
        top_types: [
          t(5, 'GRP_TXT', { count: 40 }),
          t(4, 'ADVERT', { count: 15 }),
          t(2, 'TXT_MSG', { count: 6 }),
        ],
      },
    });
    const table = screen.getByRole('table', { name: 'Packet filter drops' });
    expect(within(table).queryByText('Geofence')).not.toBeInTheDocument();
    const loopRow = within(table).getByText('Loop').closest('tr') as HTMLElement;
    expect(within(loopRow).getByText('61')).toBeInTheDocument();
    expect(within(loopRow).getByText(/GRP_TXT 40/)).toBeInTheDocument();
  });

  it('leaves the centre out when no circle is set', () => {
    renderPane({ ...shed, geo: { ...shed.geo!, lat: null, lon: null, radius_km: null } });
    expect(within(row('Geofence')).queryByText(/km/)).not.toBeInTheDocument();
  });

  it('shows no reply for missing values', () => {
    renderPane({ ...shed, totals: null, saved_airtime_ms: null });
    expect(within(row('Rate limit')).getByText('no reply')).toBeInTheDocument();
    expect(screen.getAllByText('no reply').length).toBeGreaterThan(5);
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

  it('shows the details sub-section as not fetched, without extra buttons', () => {
    renderPane(shed);

    expect(screen.getByText('Packet Filter details')).toBeInTheDocument();
    expect(screen.getByText('<not fetched>')).toBeInTheDocument();
    expect(screen.queryByText('More details')).not.toBeInTheDocument();
    expect(screen.queryByText('Raw replies')).not.toBeInTheDocument();
  });

  it('fetches the details with the refresh icon', () => {
    const onLoad = renderPane(shed);
    fireEvent.click(screen.getByRole('button', { name: 'Refresh Packet Filter details' }));
    expect(onLoad).toHaveBeenCalledTimes(1);
  });

  it('renders the details', () => {
    renderPane(shed, {
      min_hash_bytes: 2,
      hop_limits: [t(0, 'REQ', { limit: 8 }), t(5, 'GRP_TXT', { limit: 32 })],
      hash: {
        blocked: 82,
        one_byte: 82,
        two_byte: 0,
        three_byte: 0,
        top_types: [t(5, 'GRP_TXT', { count: 66 })],
      },
      rate_limits: [t(5, 'GRP_TXT', { limit: 20, secs: 60, soft: '0' })],
      rate_drops: [],
      rate_drops_none: true,
      geo_stats: {
        enabled: null,
        lat: null,
        lon: null,
        radius_km: null,
        list_size: 6071,
        channels: null,
        active: true,
        checked: 1061,
        judged: 1061,
        dropped: 573,
      },
      geo_channels: 'Public',
      geo_list: 'list 6071, built 2026-12-10 14:39Z, checked 6m ago, unchanged',
      raw: {},
      truncated: [],
    });

    expect(screen.getByText('2 bytes')).toBeInTheDocument();
    expect(screen.getByText('REQ 8 · GRP_TXT 32')).toBeInTheDocument();
    expect(screen.getByText('1B 82 · 2B 0 · 3B 0 — top: GRP_TXT 66')).toBeInTheDocument();
    expect(screen.getByText('active · checked 1,061 · judged 1,061')).toBeInTheDocument();
    expect(screen.queryByText('Loop top types')).not.toBeInTheDocument();
    expect(screen.getByText('GRP_TXT 20/60s')).toBeInTheDocument();
    expect(screen.getByText('none')).toBeInTheDocument();
    expect(screen.queryByText('<not fetched>')).not.toBeInTheDocument();
  });
});
