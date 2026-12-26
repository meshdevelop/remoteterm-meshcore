import { describe, expect, it } from 'vitest';
import { describeErrorFlags } from '../utils/repeaterErrorFlags';

describe('describeErrorFlags', () => {
  it('has nothing to say for 0', () => {
    expect(describeErrorFlags(0)).toEqual({ labels: [], details: [] });
  });

  it('names 8 as a watchdog, with both meanings', () => {
    const d = describeErrorFlags(8);
    expect(d.labels).toEqual(['watchdog']);
    expect(d.details[0]).toMatch(
      /^8: .*restarted by its watchdog.*older firmware: the radio watchdog/
    );
  });

  it('names the radio watchdog at its new bit', () => {
    const d = describeErrorFlags(16);
    expect(d.labels).toEqual(['radio watchdog']);
    expect(d.details[0]).toMatch(/^16: no radio activity/);
  });

  it('names every set bit, in bit order', () => {
    expect(describeErrorFlags(1 + 4 + 256).labels).toEqual([
      'pool full',
      'RX start timeout',
      'role-specific',
    ]);
  });

  it('shows unknown bits by value', () => {
    expect(describeErrorFlags(2 + 32).labels).toEqual(['channel busy', 'bit 32']);
  });
});
