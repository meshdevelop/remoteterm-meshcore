import { useState, type ReactNode } from 'react';
import { api } from '../../api';
import { toast } from '../ui/sonner';
import { cn } from '@/lib/utils';
import { Separator } from '../ui/separator';
import { RepeaterPane, RefreshIcon, NotFetched, KvRow, formatDuration } from './repeaterPaneShared';
import type {
  Contact,
  FilterTypeCount,
  PaneState,
  RepeaterFilterDetailsResponse,
  RepeaterFilterForgedListResponse,
  RepeaterFilterResponse,
} from '../../types';

const REPEATER_TYPE = 2;

/**
 * A repeater's name for a 2- or 3-byte path hash: the known repeaters whose key
 * starts with it. Several matches show the first with a question mark.
 */
function hashName(hash: string, contacts: Contact[]): { name: string; title?: string } | null {
  const prefix = hash.toLowerCase();
  const matches = contacts.filter(
    (c) => c.type === REPEATER_TYPE && c.name && c.public_key.toLowerCase().startsWith(prefix)
  );
  if (matches.length === 0) return null;
  if (matches.length === 1) return { name: matches[0].name as string };
  return { name: `${matches[0].name}?`, title: matches.map((c) => c.name).join(', ') };
}

function HashLabel({ hash, contacts }: { hash: string; contacts: Contact[] }) {
  const named = hashName(hash, contacts);
  if (!named) return <span className="font-mono">{hash}</span>;
  return (
    <span title={named.title ? `${hash}: ${named.title}` : hash}>
      {named.name} <span className="font-mono text-muted-foreground">{hash}</span>
    </span>
  );
}

function joined(items: ReactNode[]): ReactNode {
  return items.map((item, i) => (
    <span key={i}>
      {i > 0 && ' · '}
      {item}
    </span>
  ));
}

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
  title,
}: {
  label: string;
  value: ReactNode;
  detail?: ReactNode;
  /** Tooltip on the label */
  title?: string;
}) {
  return (
    <tr className="align-top">
      <td className="py-0.5 pr-2 text-muted-foreground whitespace-nowrap" title={title}>
        {label}
      </td>
      <td className="py-0.5 pr-2 text-right font-medium tabular-nums">{value}</td>
      <td className="py-0.5 text-xs text-muted-foreground">{detail}</td>
    </tr>
  );
}

function triggerText(
  trigger: { count: number; minutes: number; now: number; now_capped: boolean },
  what: string
): string {
  return `${trigger.now}${trigger.now_capped ? '+' : ''} ${what} in ${trigger.minutes} min (from ${trigger.count})`;
}

/** `filter geo run`: state badge, both triggers, runs and channels. */
function RunDetail({ run }: { run: NonNullable<RepeaterFilterResponse['geo_run']> }) {
  if (!run.enabled) return <OnOffBadge on={false} />;
  const minutes = run.active_minutes;
  const badge =
    run.state === 'active'
      ? `active${minutes != null ? ` ${minutes >= 120 ? `${Math.floor(minutes / 60)}h` : `${minutes}m`}` : ''}`
      : run.state;
  const parts: string[] = [
    run.fast ? triggerText(run.fast, 'recognised') : 'fast off',
    run.slow ? triggerText(run.slow, 'through the area') : 'slow off',
  ];
  if (run.runs != null) parts.push(`${run.runs} ${run.runs === 1 ? 'run' : 'runs'}`);
  if (run.channels.length > 0) {
    parts.push(run.channels.join(', ') + (run.channels_cut ? ' …' : ''));
  }
  return (
    <span className="inline-flex flex-wrap items-center gap-x-1.5">
      <span
        className={cn(
          'rounded px-1.5 py-0.5 text-[0.625rem] font-medium uppercase tracking-wider',
          run.state === 'active' ? 'bg-warning/15 text-warning' : 'bg-muted text-muted-foreground'
        )}
        title={
          run.state === 'inactive'
            ? 'On, but the geofence is off or has no list: it does nothing'
            : undefined
        }
      >
        {badge}
      </span>
      <span>{parts.join(' · ')}</span>
    </span>
  );
}

function ForgedList({
  publicKey,
  contacts,
  fromDetails,
  listed,
  run,
  disabled,
}: {
  publicKey: string;
  contacts: Contact[];
  fromDetails: RepeaterFilterForgedListResponse | null;
  listed: number;
  run: number | null;
  disabled?: boolean;
}) {
  const [loaded, setLoaded] = useState<RepeaterFilterForgedListResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [copying, setCopying] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const list = fromDetails ?? loaded;

  const copyToRemoteTerm = async (hashes: string[]) => {
    setCopying(true);
    try {
      const saved = await api.updateSettings({
        made_up_hops_list: hashes,
        ...(run != null ? { made_up_hops_run: run } : {}),
      });
      toast.success(
        `Copied ${hashes.length} hashes (first ${saved.made_up_hops_run ?? run ?? 3} hops) to RemoteTerm's made-up hops filter` +
          (saved.made_up_hops_filter ? '' : '; switch it on in Settings')
      );
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to copy the list');
    } finally {
      setCopying(false);
    }
  };

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      setLoaded(await api.repeaterFilterForgedList(publicKey));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load the list');
    } finally {
      setLoading(false);
    }
  };

  if (!list) {
    return (
      <span className="inline-flex flex-wrap items-center justify-end gap-x-2">
        <span>{listed} hashes</span>
        <button
          type="button"
          onClick={load}
          disabled={disabled || loading}
          className="text-xs text-primary hover:underline disabled:opacity-50"
          title="Reads the list in pages: several LoRa messages without a LAN connection"
        >
          {loading ? 'Loading…' : 'Load list (several LoRa messages)'}
        </button>
        {error && <span className="text-xs text-destructive">{error}</span>}
      </span>
    );
  }
  return (
    <span>
      {list.hashes.length === 0
        ? 'empty'
        : joined(list.hashes.map((h) => <HashLabel key={h} hash={h} contacts={contacts} />))}
      {!list.complete && (
        <span className="text-xs text-warning"> (incomplete: a page didn&apos;t arrive)</span>
      )}
      {list.hashes.length > 0 && (
        <button
          type="button"
          onClick={() => copyToRemoteTerm(list.hashes)}
          disabled={disabled || copying || !list.complete}
          className="ml-2 text-xs text-primary hover:underline disabled:opacity-50"
          title={
            list.complete
              ? "Replaces the list (and the number of hops) of RemoteTerm's own made-up hops filter"
              : 'Load the whole list first'
          }
        >
          {copying ? 'Copying…' : "Use in RemoteTerm's filter"}
        </button>
      )}
    </span>
  );
}

function Details({
  data,
  forged,
  publicKey,
  contacts,
  disabled,
}: {
  data: RepeaterFilterDetailsResponse;
  forged: RepeaterFilterResponse['forged'];
  publicKey: string;
  contacts: Contact[];
  disabled?: boolean;
}) {
  const hash = data.hash;
  const geo = data.geo_stats;
  const neighbours = data.air_neighbours ?? null;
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
      {neighbours && (
        <KvRow
          label="Airtime per neighbour"
          value={
            <span title={`Past hour, busiest first; limit ${data.air_limit ?? '?'}`}>
              {neighbours.length === 0
                ? 'no neighbours heard'
                : joined(
                    neighbours.map((n) => (
                      <span key={n.hash} className={cn(n.over && 'text-warning')}>
                        <HashLabel hash={n.hash} contacts={contacts} /> {n.percent}%
                        {n.over && ' (over)'}
                      </span>
                    ))
                  )}
            </span>
          }
        />
      )}
      {(data.forged_list || forged?.active) && (
        <KvRow
          label="Made-up hops list"
          value={
            <ForgedList
              publicKey={publicKey}
              contacts={contacts}
              fromDetails={data.forged_list ?? null}
              listed={forged?.hashes ?? 0}
              run={forged?.run ?? null}
              disabled={disabled}
            />
          }
        />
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
  publicKey,
  contacts = [],
}: {
  publicKey: string;
  contacts?: Contact[];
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
  const geoJump = data?.geo_jump ?? null;
  const geoRun = data?.geo_run ?? null;
  const pathBlock = data?.path_block ?? null;
  const loop = data?.loop ?? null;
  const forged = data?.forged ?? null;
  const airGate = data?.air_gate ?? null;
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
              {/* In the order the firmware applies them (Filter::allowPacketForward):
                  a packet stops at the first rule that drops it. */}
              <RuleRow label="1-byte path" value={count(totals?.hash)} />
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
              {pathBlock && (
                <RuleRow
                  label="Blocked path"
                  value={count(pathBlock.total)}
                  detail={joined(
                    pathBlock.prefixes.map((p) => (
                      <span key={p.hash}>
                        <HashLabel hash={p.hash} contacts={contacts} /> {p.count.toLocaleString()}
                      </span>
                    ))
                  )}
                />
              )}
              {forged && (
                <RuleRow
                  label="Made-up hops"
                  value={
                    forged.active
                      ? count(
                          forged.dropped == null ? null : forged.dropped + (forged.dm_dropped ?? 0)
                        )
                      : '–'
                  }
                  detail={
                    forged.active
                      ? [
                          forged.dm_dropped ? `of which ${forged.dm_dropped} DM` : null,
                          `${forged.hashes} hashes`,
                          `first ${forged.run ?? '?'} hops listed`,
                          forged.dm_enabled == null
                            ? null
                            : `DMs ${forged.dm_enabled ? 'on' : 'off'}`,
                        ]
                          .filter(Boolean)
                          .join(' · ')
                      : 'list empty, inactive'
                  }
                />
              )}
              {airGate && (
                <RuleRow
                  label="Airtime gate"
                  value={count(airGate.dropped)}
                  detail={
                    <span className="inline-flex flex-wrap items-center gap-x-1.5">
                      <OnOffBadge on={airGate.enabled} />
                      {airGate.limit && (
                        <span>
                          limit{' '}
                          {airGate.limit === 'none' ? 'none for this frequency' : airGate.limit}
                        </span>
                      )}
                      {airGate.over_limit.length > 0 && (
                        <span>
                          · over:{' '}
                          {joined(
                            airGate.over_limit.map((h) => (
                              <HashLabel key={h} hash={h} contacts={contacts} />
                            ))
                          )}
                        </span>
                      )}
                    </span>
                  }
                />
              )}
              <RuleRow
                label="Hop limit"
                value={count(totals?.hops)}
                detail={
                  data.hop_drops.length > 0
                    ? typeList(data.hop_drops, (t) => `${t.count} (max ${t.limit})`)
                    : undefined
                }
              />
              <RuleRow
                label="Rate limit"
                value={count(totals?.rate)}
                title="Most packet types here; channel messages and group data are rate-limited last, after the channel rules"
              />
              <RuleRow label="Channel" value={count(totals?.channel)} />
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
                        <span>
                          · {geo.prefix_list ? 'prefix list' : 'list'}{' '}
                          {geo.list_size.toLocaleString()}
                        </span>
                      )}
                      {geo.channels && (
                        <span>· {geo.channels === '*' ? 'all channels' : geo.channels}</span>
                      )}
                      {geoJump && (
                        <span title="Part of the geofence drops: the path began with hops from another area, followed by a jump no radio link makes">
                          ·{' '}
                          {geoJump.enabled
                            ? `made-up start: ${(geoJump.dropped ?? 0).toLocaleString()} (jump over ${geoJump.km} km)`
                            : 'jump check off'}
                        </span>
                      )}
                    </span>
                  }
                />
              )}
              {geoRun && (
                <RuleRow
                  label="Spam run"
                  value={geoRun.enabled ? count(geoRun.dropped) : '–'}
                  title="Its drops are not part of the geofence's count"
                  detail={<RunDetail run={geoRun} />}
                />
              )}
              <RuleRow
                label="Malformed"
                value={count(totals?.malformed)}
                title="The text scan, after the geofence; channel messages too short to be real are counted here before the channel rules"
              />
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
              <Details
                data={details}
                forged={forged}
                publicKey={publicKey}
                contacts={contacts}
                disabled={disabled}
              />
            )}
          </div>
        </div>
      )}
    </RepeaterPane>
  );
}
