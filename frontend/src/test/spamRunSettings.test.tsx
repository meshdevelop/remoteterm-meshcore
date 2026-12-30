import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useState } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => ({
  api: { getChannels: vi.fn(), getSpamRunStatus: vi.fn() },
}));

import { api } from '../api';
import {
  SpamRunIndicator,
  SpamRunSettings,
  type SpamRunFields,
} from '../components/settings/SpamRunSettings';
import type { Channel } from '../types';

const PUBLIC = '8B3387E9C5CDEA6AC9E5EDBAA115CD72';
const RADAR = 'AAAABBBBCCCCDDDDEEEEFFFF00001111';

function channel(key: string, name: string): Channel {
  return { key, name } as Channel;
}

const START: SpamRunFields = {
  enabled: true,
  fastCount: '10',
  fastMinutes: '10',
  slowCount: '20',
  slowMinutes: '30',
  channels: [PUBLIC],
};

function Harness({ onChange }: { onChange: (v: SpamRunFields) => void }) {
  const [value, setValue] = useState(START);
  return (
    <SpamRunSettings
      value={value}
      onChange={(next) => {
        setValue(next);
        onChange(next);
      }}
    />
  );
}

describe('SpamRunSettings', () => {
  beforeEach(() => {
    vi.mocked(api.getChannels).mockResolvedValue([
      channel(PUBLIC, 'Public'),
      channel(RADAR, '#mc-radar'),
    ]);
    vi.mocked(api.getSpamRunStatus).mockResolvedValue({
      enabled: true,
      active: false,
      since: null,
      fast_now: 2,
      slow_now: 7,
      runs: 1,
      dropped: 4,
    });
  });

  it('lists the channels with Public ticked, and adds one', async () => {
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);

    const publicBox = await screen.findByRole('checkbox', { name: 'Spam run block on Public' });
    expect(publicBox).toBeChecked();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Spam run block on #mc-radar' }));
    expect(onChange).toHaveBeenLastCalledWith({ ...START, channels: [PUBLIC, RADAR] });
  });

  it('edits the fast trigger', async () => {
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);
    fireEvent.change(screen.getByLabelText('Fast'), { target: { value: '0' } });
    expect(onChange).toHaveBeenLastCalledWith({ ...START, fastCount: '0' });
  });

  it('says when no run is on', async () => {
    render(<SpamRunIndicator />);
    expect(await screen.findByRole('status')).toHaveTextContent(
      'No spam run · 1 since restart, 4 hidden'
    );
  });

  it('shows a run with its start time', async () => {
    vi.mocked(api.getSpamRunStatus).mockResolvedValue({
      enabled: true,
      active: true,
      since: 1_800_000_000,
      fast_now: 18,
      slow_now: 41,
      runs: 2,
      dropped: 23,
    });
    render(<SpamRunIndicator />);
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(/^Spam run since /));
  });

  it('shows nothing while the run block is off', async () => {
    vi.mocked(api.getSpamRunStatus).mockResolvedValue({
      enabled: false,
      active: false,
      since: null,
      fast_now: 0,
      slow_now: 0,
      runs: 0,
      dropped: 0,
    });
    const { container } = render(<SpamRunIndicator />);
    await waitFor(() => expect(api.getSpamRunStatus).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
