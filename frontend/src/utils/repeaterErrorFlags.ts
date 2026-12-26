/**
 * The firmware's error bits (`_err_flags`, sent as `err_events`; RemoteTerm calls the
 * field `full_events` after its old firmware name). Set when something happens, cleared
 * only by a reboot or `clear stats` (the watchdog reboot only by a reboot). Bits from
 * MeshCore's `src/Dispatcher.h`. Upstream MeshCore added the watchdog reboot as 8 in
 * December 2026 and moved the radio watchdog from 8 to 16; the pane can't tell which
 * firmware sent an 8, so it names both.
 */
const ERROR_FLAG_BITS: { bit: number; label: string; detail: string }[] = [
  { bit: 1, label: 'pool full', detail: 'a packet was dropped: no packet buffer free' },
  {
    bit: 2,
    label: 'channel busy',
    detail: 'the channel stayed busy too long before a send (CAD timeout)',
  },
  { bit: 4, label: 'RX start timeout', detail: 'the radio was out of receive mode for over 8 s' },
  {
    bit: 8,
    label: 'watchdog',
    detail:
      'firmware from late December 2026: the node was restarted by its watchdog (nRF52); older firmware: the radio watchdog (see 16)',
  },
  {
    bit: 16,
    label: 'radio watchdog',
    detail:
      'no radio activity for longer than the watchdog time (5 min by default, observer builds), so the radio was restarted',
  },
  {
    bit: 256,
    label: 'role-specific',
    detail: 'role-specific error (repeater: an admin CLI message with invalid text)',
  },
];

export interface ErrorFlagsDescription {
  /** Short names of the set bits, e.g. "radio watchdog"; empty for 0 */
  labels: string[];
  /** One line per set bit, for a tooltip */
  details: string[];
}

export function describeErrorFlags(flags: number): ErrorFlagsDescription {
  const labels: string[] = [];
  const details: string[] = [];
  let rest = flags;
  for (const { bit, label, detail } of ERROR_FLAG_BITS) {
    if ((flags & bit) === 0) continue;
    rest &= ~bit;
    labels.push(label);
    details.push(`${bit}: ${detail}`);
  }
  for (let bit = 1; rest > 0 && bit <= 0x8000; bit <<= 1) {
    if ((rest & bit) === 0) continue;
    rest &= ~bit;
    labels.push(`bit ${bit}`);
    details.push(`${bit}: unknown`);
  }
  return { labels, details };
}
