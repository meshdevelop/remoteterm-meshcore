import type { ReactNode } from 'react';
import { cn } from '@/lib/utils';
import { Separator } from '../ui/separator';
import { RepeaterPane, RefreshIcon, NotFetched, KvRow, formatDuration } from './repeaterPaneShared';
import type {
  FilterTypeCount,
  PaneState,
  RepeaterFilterDetailsResponse,
  RepeaterFilterResponse,
} from '../../types';

const BADGE = 'text-[0.625rem] uppercase tracking-wider px-1.5 py-0.5 rounded';

function NoReply() {
  return <span className="text-muted-foreground italic font-normal">no reply</span>;
}

function count(value: number | null | undefined): ReactNode {
  return value == null ? <NoReply /> : value.toLocaleString();
}

function typeList(types: FilterTypeCount[], render: (t: FilterTypeCount) => string): string {
  return types.map((t) => `${t.name} ${render(t)}`).join(' · ');
}

/** The repeater sends 5 decimals; drop trailing zeroes (52.37000 → 52.37). */
function formatCoordinate(value: number): string {
  return String(Number(value.toFixed(5)));
}

function OnOffBadge({ on, label }: { on: boolean | null; label?: string }) {
  if (on == null) return <NoReply />;
  return (
    <span
      className={cn(BADGE, on ? 'bg-success/15 text-success' : 'bg-muted text-muted-foreground')}
    >
      {label ?? (on ? 'On' : 'Off')}
    </span>
  );
}

function RuleRow({
  label,
  value,
  detail,
}: {
  label: string;
  value: ReactNode;
  detail?: ReactNode;
}) {
  return (
    <tr className="align-top">
      <td className="py-0.5 pr-2 text-muted-foreground whitespace-nowrap">{label}</td>
      <td className="py-0.5 pr-2 text-right font-medium tabular-nums">{value}</td>
      <td className="py-0.5 text-xs text-muted-foreground">{detail}</td>
    </tr>
  );
}

function Details({ data }: { data: RepeaterFilterDetailsResponse }) {
  const hash = data.hash;
  const geo = data.geo_stats;
  return (
    <div className="space-y-0.5">
      <KvRow
        label="Minimum path hash"
        value={data.min_hash_bytes == null ? <NoReply /> : `${data.min_hash_bytes} bytes`}
      />
      <KvRow
        label="Hop limits"
        value={
          data.hop_limits.length === 0
            ? (data.raw['filter hops'] ?? <NoReply />)
            : typeList(data.hop_limits, (t) => String(t.limit))
        }
      />
      <KvRow
        label="1-byte path"
        value={
          hash
            ? [
                `1B ${hash.one_byte ?? '?'} · 2B ${hash.two_byte ?? '?'} · 3B ${hash.three_byte ?? '?'}`,
                hash.top_types.length > 0
                  ? `top: ${typeList(hash.top_types, (t) => String(t.count))}`
                  : null,
              ]
                .filter(Boolean)
                .join(' — ')
            : (data.raw['filter stats hash'] ?? <NoReply />)
        }
      />
      <KvRow
        label="Rate limits"
        value={
          data.rate_limits.length === 0
            ? (data.raw['filter rate'] ?? <NoReply />)
            : typeList(data.rate_limits, (t) => `${t.limit}/${t.secs}s`)
        }
      />
      <KvRow
        label="Rate drops"
        value={
          data.rate_drops_none
            ? 'none'
            : data.rate_drops.length === 0
              ? (data.raw['filter stats rate'] ?? <NoReply />)
              : typeList(data.rate_drops, (t) => String(t.count))
        }
      />
      {geo && (
        <KvRow
          label="Geofence stats"
          value={[
            geo.active == null ? null : geo.active ? 'active' : 'inactive (no circle or list)',
            geo.checked != null ? `checked ${geo.checked.toLocaleString()}` : null,
            geo.judged != null ? `judged ${geo.judged.toLocaleString()}` : null,
          ]
            .filter(Boolean)
            .join(' · ')}
        />
      )}
      {(data.geo_channels != null || data.geo_list != null) && (
        <>
          <KvRow label="Geofence channels" value={data.geo_channels ?? <NoReply />} />
          <KvRow label="Geofence list" value={data.geo_list ?? <NoReply />} />
        </>
      )}
    </div>
  );
}

export function PacketFilterPane({
  data,
  state,
  onRefresh,
  disabled,
  details,
  detailsState,
  onLoadDetails,
}: {
  data: RepeaterFilterResponse | null;
  state: PaneState;
  onRefresh: () => void;
  disabled?: boolean;
  details: RepeaterFilterDetailsResponse | null;
  detailsState: PaneState;
  onLoadDetails: () => void;
}) {
  const dryRun = data?.dry_run === true;
  const geo = data?.geo ?? null;
  const loop = data?.loop ?? null;
  const totals = data?.totals ?? null;

  return (
    <RepeaterPane
      title="Packet Filter"
      headerNote="Packets this repeater did not forward (DMC firmware filter), since boot"
      state={state}
      onRefresh={onRefresh}
      disabled={disabled}
    >
      {!data ? (
        <NotFetched />
      ) : data.supported === null ? (
        <p className="text-sm text-muted-foreground italic">
          No reply to <code>filter</code>. The repeater may be out of reach, or the filter commands
          need an admin login.
        </p>
      ) : data.supported === false ? (
        <div className="space-y-1">
          <p className="text-sm text-muted-foreground italic">
            This repeater&apos;s firmware has no packet filter (DutchMeshCore firmware needed).
          </p>
          {data.raw.filter && (
            <p className="text-xs text-muted-foreground font-mono break-all">{data.raw.filter}</p>
          )}
        </div>
      ) : (
        <div className="space-y-3">
          <div className="flex items-center gap-2 text-sm">
            <span className="text-muted-foreground">Filter</span>
            <OnOffBadge on={data.enabled} />
            {dryRun && <span className={cn(BADGE, 'bg-warning/15 text-warning')}>Dry run</span>}
          </div>
          <div className="flex items-baseline justify-between gap-2 rounded-md bg-muted/50 px-2.5 py-1.5">
            <span className="text-sm text-muted-foreground">
              {dryRun ? 'Airtime that would be saved' : 'Airtime saved'}
            </span>
            <span
              className="text-base font-semibold tabular-nums"
              title={
                data.saved_airtime_ms != null
                  ? `${data.saved_airtime_ms.toLocaleString()} ms`
                  : undefined
              }
            >
              {data.saved_airtime_ms == null ? (
                <NoReply />
              ) : (
                formatDuration(Math.round(data.saved_airtime_ms / 1000))
              )}
            </span>
          </div>
          {dryRun && (
            <p className="text-xs text-muted-foreground">
              Dry run: nothing is actually dropped. The counts are packets that would have been
              dropped.
            </p>
          )}

          <table className="w-full text-sm" aria-label="Packet filter drops">
            <thead>
              <tr className="text-xs text-muted-foreground">
                <th className="text-left font-normal">Rule</th>
                <th className="text-right font-normal pr-2">{dryRun ? 'Would drop' : 'Dropped'}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              <RuleRow
                label="Hop limit"
                value={count(totals?.hops)}
                detail={
                  data.hop_drops.length > 0
                    ? typeList(data.hop_drops, (t) => `${t.count} (max ${t.limit})`)
                    : undefined
                }
              />
              <RuleRow label="Rate limit" value={count(totals?.rate)} />
              <RuleRow label="Channel" value={count(totals?.channel)} />
              <RuleRow label="1-byte path" value={count(totals?.hash)} />
              <RuleRow label="Malformed" value={count(totals?.malformed)} />
              {geo && (
                <RuleRow
                  label="Geofence"
                  value={count(geo.dropped)}
                  detail={
                    <span className="inline-flex flex-wrap items-center gap-x-1.5">
                      <OnOffBadge on={geo.enabled} />
                      {geo.judged != null && <span>of {geo.judged.toLocaleString()} judged</span>}
                      {geo.radius_km != null && (
                        <span>
                          · {geo.radius_km} km
                          {geo.lat != null && geo.lon != null && (
                            <>
                              {' '}
                              around {formatCoordinate(geo.lat)}, {formatCoordinate(geo.lon)}
                            </>
                          )}
                        </span>
                      )}
                      {geo.list_size != null && (
                        <span>· list {geo.list_size.toLocaleString()}</span>
                      )}
                      {geo.channels && (
                        <span>· {geo.channels === '*' ? 'all channels' : geo.channels}</span>
                      )}
                    </span>
                  }
                />
              )}
              {loop && (
                <RuleRow
                  label="Loop"
                  value={count(loop.dropped)}
                  detail={
                    <span className="inline-flex flex-wrap items-center gap-x-1.5">
                      <OnOffBadge on={loop.enabled} />
                      {loop.top_types.length > 0 && (
                        <span>{typeList(loop.top_types, (t) => String(t.count))}</span>
                      )}
                    </span>
                  }
                />
              )}
            </tbody>
          </table>

          {data.truncated.length > 0 && (
            <p className="text-xs text-warning">
              Cut off by the repeater: {data.truncated.join(', ')}
            </p>
          )}

          {/* Details sub-section, fetched on demand like Advert Intervals */}
          <div>
            <Separator className="my-2" />
            <div className="flex items-center justify-between mb-1">
              <span className="text-xs font-medium text-muted-foreground">
                Packet Filter details
              </span>
              <button
                type="button"
                onClick={onLoadDetails}
                disabled={disabled || detailsState.loading}
                className={cn(
                  'p-1 rounded transition-colors disabled:opacity-50',
                  disabled || detailsState.loading
                    ? 'text-muted-foreground'
                    : 'text-success hover:bg-accent hover:text-success'
                )}
                title="Refresh Packet Filter details"
                aria-label="Refresh Packet Filter details"
              >
                <RefreshIcon
                  className={cn(
                    'w-3 h-3',
                    detailsState.loading && 'animate-spin [animation-direction:reverse]'
                  )}
                />
              </button>
            </div>
            {detailsState.error && (
              <p className="text-xs text-destructive mb-1">{detailsState.error}</p>
            )}
            {detailsState.loading ? (
              <p className="text-sm text-muted-foreground italic">
                Fetching{detailsState.attempt > 1 ? ` (attempt ${detailsState.attempt}/3)` : ''}...
              </p>
            ) : !details ? (
              <NotFetched />
            ) : (
              <Details data={details} />
            )}
          </div>
        </div>
      )}
    </RepeaterPane>
  );
}
