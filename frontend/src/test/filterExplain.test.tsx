import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { PathModal } from '../components/PathModal';
import type { FilterExplanation } from '../types';

const mockGetFilterExplanation = vi.fn();
const mockToastSuccess = vi.fn();

vi.mock('../api', () => ({
  api: {
    getFilterExplanation: (...args: unknown[]) => mockGetFilterExplanation(...args),
    getMapImportLocations: vi.fn().mockResolvedValue([]),
  },
}));

vi.mock('../hooks/useImportedRepeaterLocations', () => ({
  useImportedRepeaterLocations: () => [],
}));

vi.mock('../components/ui/sonner', () => ({
  toast: Object.assign(vi.fn(), {
    success: (...a: unknown[]) => mockToastSuccess(...a),
    error: vi.fn(),
  }),
}));

const explanation: FilterExplanation = {
  message_id: 22662,
  channel_name: 'Public',
  text: 'Eline: hallo',
  received_at: 1_800_000_000,
  summary: 'Kept: geofence 1 of 3 inside.',
  basic: [
    { reason: 'malformed', label: 'Malformed', enabled: true, hit: false, detail: '' },
    {
      reason: 'repeated_hop',
      label: 'Repeated hop',
      enabled: false,
      hit: true,
      detail: 'hop 8888 occurs more than once',
    },
  ],
  replay: { window_hours: 24, earlier_message_id: null },
  geofence: {
    active: true,
    on_for_channel: true,
    lat: 52.37,
    lon: 4.9,
    radius_km: 15,
    map_import: true,
  },
  exemptions: {
    radio_name: 'TenBoer',
    mentioned: false,
    reply_window_minutes: 5,
    minutes_since_own_post: null,
    within_reply_window: false,
  },
  routes: [
    {
      received_at: 1_800_000_000,
      hop_count: 2,
      hash_bytes: 2,
      deciding: true,
      inside_votes: 1,
      votes: 2,
      verdict: 'keep',
      note: '',
      hops: [
        {
          index: 1,
          hop: '8888',
          repeated: 'first',
          vote: 'in',
          made_up: true,
          blocked: true,
          candidates: [
            { name: 'Ams Zuidas', lat: 52.3367, lon: 4.8737, distance_km: 4.1, inside: true },
          ],
        },
        {
          index: 2,
          hop: '3336',
          repeated: null,
          vote: 'out',
          candidates: [
            { name: 'Almere Centrum', lat: 52.376, lon: 5.219, distance_km: 21.7, inside: false },
          ],
        },
      ],
    },
  ],
};

const baseProps = {
  open: true,
  onClose: vi.fn(),
  paths: [{ path: '88883336', path_len: 2, received_at: 1_800_000_000 }],
  senderInfo: { name: 'Eline', publicKeyOrPrefix: '', lat: null, lon: null, pathHashMode: null },
  contacts: [],
  config: null,
  messageId: 22662,
};

describe('PathModal filter explanation', () => {
  beforeEach(() => {
    mockGetFilterExplanation.mockReset();
    mockToastSuccess.mockReset();
  });

  it('shows the message id and explains an incoming channel message on request', async () => {
    mockGetFilterExplanation.mockResolvedValue(explanation);
    render(<PathModal {...baseProps} isIncomingChan />);

    expect(screen.getByRole('button', { name: 'Copy message ID 22662' })).toHaveTextContent(
      '#22662'
    );
    expect(mockGetFilterExplanation).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Why was this kept?' }));
    expect(await screen.findByTestId('filter-explain-summary')).toHaveTextContent(
      'Kept: geofence 1 of 3 inside.'
    );
    expect(mockGetFilterExplanation).toHaveBeenCalledWith(22662);
    expect(screen.getByText('would hide')).toBeInTheDocument();
    expect(screen.getByText(/repeated: inside only/)).toBeInTheDocument();
    expect(screen.getByText(/on the made-up hops list/)).toBeInTheDocument();
    expect(screen.getByText(/blocked repeater/)).toBeInTheDocument();
    expect(screen.getByText(/1 of 2 inside → keep/)).toBeInTheDocument();
  });

  it('names a drop because the route heads out of the circle', async () => {
    const route = explanation.routes[0];
    mockGetFilterExplanation.mockResolvedValue({
      ...explanation,
      summary: 'Would now be hidden: geofence, 1 of 3 inside, but heading out from inside.',
      routes: [{ ...route, inside_votes: 1, votes: 3, heading_out: true, verdict: 'drop' }],
    });
    render(<PathModal {...baseProps} isIncomingChan />);

    fireEvent.click(screen.getByRole('button', { name: 'Why was this kept?' }));
    expect(
      await screen.findByText(/1 of 3 inside, heading out from inside → drop/)
    ).toBeInTheDocument();
  });

  it('names a drop behind an impossible jump', async () => {
    const route = explanation.routes[0];
    mockGetFilterExplanation.mockResolvedValue({
      ...explanation,
      routes: [
        { ...route, inside_votes: 3, votes: 3, jump_hop: 4, jump_km: 106.4, verdict: 'drop' },
      ],
    });
    render(<PathModal {...baseProps} isIncomingChan />);

    fireEvent.click(screen.getByRole('button', { name: 'Why was this kept?' }));
    expect(
      await screen.findByText(/3 of 3 inside, behind a jump of 106 km to hop 4 → drop/)
    ).toBeInTheDocument();
  });

  it('copies the message id', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    render(<PathModal {...baseProps} isIncomingChan />);
    fireEvent.click(screen.getByRole('button', { name: 'Copy message ID 22662' }));
    expect(writeText).toHaveBeenCalledWith('22662');
    await vi.waitFor(() => expect(mockToastSuccess).toHaveBeenCalled());
  });

  it('offers no explanation for our own messages', () => {
    render(<PathModal {...baseProps} isOutgoingChan />);
    expect(screen.queryByRole('button', { name: 'Why was this kept?' })).not.toBeInTheDocument();
  });
});
