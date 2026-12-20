import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { NeighborsPane } from '../components/repeater/RepeaterNeighborsPane';
import { clearImportedRepeaterLocationsCache } from '../hooks/useImportedRepeaterLocations';
import type { Contact, MapRepeaterLocation, RepeaterNeighborsResponse } from '../types';

const mapLocations = vi.hoisted(() => ({ value: [] as MapRepeaterLocation[] }));

vi.mock('../api', () => ({
  api: { getMapRepeaterLocations: vi.fn(() => Promise.resolve(mapLocations.value)) },
}));

// The mini-map needs Leaflet; not under test here.
vi.mock('../components/NeighborsMiniMap', () => ({ NeighborsMiniMap: () => null }));

const MAP_ONLY_KEY = 'c6b3ffe38a07c41e67ca36f5e69ec4b827d74231adc60d745c6ed41f57a3a62d';
const CONTACT_KEY = '6582c2' + '11'.repeat(29);

function contact(key: string, name: string, lat: number | null, lon: number | null): Contact {
  return {
    public_key: key,
    name,
    type: 2,
    flags: 0,
    direct_path: null,
    direct_path_len: -1,
    direct_path_hash_mode: -1,
    last_advert: null,
    lat,
    lon,
    last_seen: null,
    on_radio: false,
    favorite: false,
    last_contacted: null,
    last_read_at: null,
    first_seen: null,
  };
}

const neighbors: RepeaterNeighborsResponse = {
  neighbors: [
    { pubkey_prefix: 'c6b3ffe3', name: null, snr: -6.5, last_heard_seconds: 960 },
    { pubkey_prefix: '6582c211', name: 'DTIS | NL HZD', snr: 10.8, last_heard_seconds: 960 },
  ],
};

function renderPane(contacts: Contact[]) {
  return render(
    <NeighborsPane
      data={neighbors}
      state={{ loading: false, attempt: 1, error: null }}
      onRefresh={() => {}}
      repeaterContact={null}
      contacts={contacts}
      nodeInfo={{ name: 'Repeater', lat: '53.25', lon: '6.70', clock_utc: null }}
      nodeInfoState={{ loading: false, attempt: 1, error: null }}
      repeaterName="Repeater"
    />
  );
}

describe('NeighborsPane map-import fallback', () => {
  beforeEach(() => {
    clearImportedRepeaterLocationsCache();
    mapLocations.value = [];
  });

  it('shows name and distance from the map for a neighbor without a contact', async () => {
    mapLocations.value = [
      {
        public_key: MAP_ONLY_KEY,
        name: 'Appingedam RP',
        type: 2,
        lat: 53.32,
        lon: 6.86,
        updated_at: null,
      },
    ];
    renderPane([contact(CONTACT_KEY, 'DTIS | NL HZD', 53.2, 6.6)]);

    expect(await screen.findByText('Appingedam RP (map)')).toBeInTheDocument();
    // Both now have a distance; none shows the "—" placeholder.
    expect(screen.queryByText('—')).not.toBeInTheDocument();
  });

  it('keeps a known contact’s own name and location over the map', async () => {
    mapLocations.value = [
      { public_key: CONTACT_KEY, name: 'Other name', type: 2, lat: 50, lon: 5, updated_at: null },
    ];
    renderPane([contact(CONTACT_KEY, 'DTIS | NL HZD', 53.2, 6.6)]);

    expect(await screen.findByText('DTIS | NL HZD')).toBeInTheDocument();
    expect(screen.queryByText(/Other name/)).not.toBeInTheDocument();
  });

  it('shows the key prefix when neither a contact nor the map knows the node', async () => {
    renderPane([]);
    expect(await screen.findByText('c6b3ffe3')).toBeInTheDocument();
  });
});
