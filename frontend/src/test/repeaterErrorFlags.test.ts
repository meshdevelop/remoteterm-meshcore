import { describe, expect, it } from 'vitest';
import { describeErrorFlags } from '../utils/repeaterErrorFlags';

describe('describeErrorFlags', () => {
  it('has nothing to say for 0', () => {
    expect(describeErrorFlags(0)).toEqual({ labels: [], details: [] });
  });

  it('names the radio watchdog', () => {
    const d = describeErrorFlags(8);
    expect(d.labels).toEqual(['radio watchdog']);
    expect(d.details[0]).toMatch(/^8: no radio activity/);
  });

  it('names every set bit, in bit order', () => {
    expect(describeErrorFlags(1 + 4 + 256).labels).toEqual([
      'pool full',
      'RX start timeout',
      'role-specific',
    ]);
  });

  it('shows unknown bits by value', () => {
    expect(describeErrorFlags(2 + 16).labels).toEqual(['channel busy', 'bit 16']);
  });
});
