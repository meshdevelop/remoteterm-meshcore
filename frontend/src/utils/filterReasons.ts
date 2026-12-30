/**
 * RemoteTerm's channel spam filters, as named in raw_packet `filtered_reason`,
 * with the colour and label used for them in the packet feed and the
 * visualizer's filter shield. In the order the filters are applied.
 */
export const FILTER_REASONS = [
  { reason: 'malformed', label: 'Malformed', color: '#a855f7' },
  { reason: 'one_byte', label: '1-byte path', color: '#64748b' },
  { reason: 'repeated_hop', label: 'Repeated hop', color: '#f59e0b' },
  { reason: 'made_up_hops', label: 'Made-up hops', color: '#84cc16' },
  { reason: 'blocked_hop', label: 'Blocked repeater', color: '#0ea5e9' },
  { reason: 'run_block', label: 'Spam run', color: '#d946ef' },
  { reason: 'age', label: 'Too old/new', color: '#06b6d4' },
  { reason: 'replay', label: 'Replayed', color: '#ec4899' },
  { reason: 'geofence', label: 'Geofenced', color: '#ef4444' },
] as const;

const FALLBACK_COLOR = '#ef4444';

export function filterReasonColor(reason: string): string {
  return FILTER_REASONS.find((r) => r.reason === reason)?.color ?? FALLBACK_COLOR;
}

export function filterReasonLabel(reason: string): string {
  return FILTER_REASONS.find((r) => r.reason === reason)?.label ?? reason;
}
