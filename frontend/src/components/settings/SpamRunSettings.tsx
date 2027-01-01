import { useEffect, useState } from 'react';

import { api } from '../../api';
import type { Channel, SpamRunStatus } from '../../types';
import { Checkbox } from '../ui/checkbox';
import { Input } from '../ui/input';
import { Label } from '../ui/label';

export interface SpamRunFields {
  enabled: boolean;
  fastCount: string;
  fastMinutes: string;
  slowCount: string;
  slowMinutes: string;
  channels: string[];
}

const STATUS_POLL_MS = 30_000;

function clock(unix: number): string {
  return new Date(unix * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

/** Whether a spam run is on now: "Spam run since 23:47". Polled while shown. */
export function SpamRunIndicator() {
  const [status, setStatus] = useState<SpamRunStatus | null>(null);

  useEffect(() => {
    let cancelled = false;
    const load = () => {
      api
        .getSpamRunStatus()
        .then((s) => {
          if (!cancelled) setStatus(s);
        })
        .catch(() => {
          if (!cancelled) setStatus(null);
        });
    };
    load();
    const timer = setInterval(load, STATUS_POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);

  if (!status?.enabled) return null;
  if (status.active) {
    return (
      <span
        className="rounded bg-warning/15 px-1.5 py-0.5 text-xs font-medium text-warning"
        role="status"
        title={`${status.fast_now} spam drops in the fast window, ${status.slow_now} messages through the circle in the slow window`}
      >
        Spam run{status.since ? ` since ${clock(status.since)}` : ''}
      </span>
    );
  }
  return (
    <span className="text-xs text-muted-foreground" role="status">
      No spam run · {status.runs} since restart, {status.dropped} hidden
    </span>
  );
}

/** Settings for the spam run block; the values live in the parent's form state. */
export function SpamRunSettings({
  value,
  onChange,
}: {
  value: SpamRunFields;
  onChange: (next: SpamRunFields) => void;
}) {
  const [channels, setChannels] = useState<Channel[]>([]);

  useEffect(() => {
    let cancelled = false;
    api
      .getChannels()
      .then((list) => {
        if (!cancelled) setChannels(list);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  const set = (patch: Partial<SpamRunFields>) => onChange({ ...value, ...patch });
  const selected = new Set(value.channels.map((k) => k.toUpperCase()));
  // Channels in the setting that this list doesn't show (deleted since) stay listed by key
  const known = new Set(channels.map((c) => c.key.toUpperCase()));
  const unknown = value.channels.filter((k) => !known.has(k.toUpperCase()));

  const toggle = (key: string, on: boolean) => {
    const upper = key.toUpperCase();
    set({
      channels: on
        ? [...value.channels.filter((k) => k.toUpperCase() !== upper), upper]
        : value.channels.filter((k) => k.toUpperCase() !== upper),
    });
  };

  return (
    <div className="flex items-start gap-3 rounded-md border border-border/60 p-3">
      <Checkbox
        id="geofence-run-enabled"
        checked={value.enabled}
        onCheckedChange={(checked) => set({ enabled: checked === true })}
        className="mt-0.5"
      />
      <div className="w-full space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <Label htmlFor="geofence-run-enabled">Spam Run Block</Label>
          <SpamRunIndicator />
        </div>
        <p className="text-[0.8125rem] text-muted-foreground">
          While a spam run is on, hides every new message on the chosen channels that came through
          the geofence circle (a repeater in its path lies inside), genuine ones too. Very long
          messages that arrive without their path are hidden as well. A run is on while the spam
          filters hid many messages in a short time (fast), or many messages came through the circle
          (slow). Same rule as the repeater firmware&apos;s <code>filter geo run</code>. @-mentions
          and the reply window still get through. Counts are kept in memory and start at zero after
          a restart. A count of 0 switches that trigger off.
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <Label htmlFor="geofence-run-fast-count" className="text-xs text-muted-foreground">
            Fast
          </Label>
          <Input
            id="geofence-run-fast-count"
            type="number"
            min="0"
            max="100"
            step="1"
            value={value.fastCount}
            onChange={(e) => set({ fastCount: e.target.value })}
            className="w-20"
          />
          <span className="text-sm text-muted-foreground">spam drops in</span>
          <Input
            id="geofence-run-fast-minutes"
            aria-label="Fast window (minutes)"
            type="number"
            min="1"
            max="60"
            step="1"
            value={value.fastMinutes}
            onChange={(e) => set({ fastMinutes: e.target.value })}
            className="w-20"
          />
          <span className="text-sm text-muted-foreground">min</span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Label htmlFor="geofence-run-slow-count" className="text-xs text-muted-foreground">
            Slow
          </Label>
          <Input
            id="geofence-run-slow-count"
            type="number"
            min="0"
            max="100"
            step="1"
            value={value.slowCount}
            onChange={(e) => set({ slowCount: e.target.value })}
            className="w-20"
          />
          <span className="text-sm text-muted-foreground">messages through the circle in</span>
          <Input
            id="geofence-run-slow-minutes"
            aria-label="Slow window (minutes)"
            type="number"
            min="1"
            max="120"
            step="1"
            value={value.slowMinutes}
            onChange={(e) => set({ slowMinutes: e.target.value })}
            className="w-20"
          />
          <span className="text-sm text-muted-foreground">min</span>
        </div>
        <fieldset className="space-y-1">
          <legend className="text-xs text-muted-foreground">Channels</legend>
          <div className="flex flex-wrap gap-x-4 gap-y-1">
            {channels.map((c) => (
              <label key={c.key} className="flex items-center gap-1.5 text-sm">
                <Checkbox
                  checked={selected.has(c.key.toUpperCase())}
                  onCheckedChange={(checked) => toggle(c.key, checked === true)}
                  aria-label={`Spam run block on ${c.name}`}
                />
                {c.name}
              </label>
            ))}
            {unknown.map((k) => (
              <label key={k} className="flex items-center gap-1.5 text-sm font-mono">
                <Checkbox checked onCheckedChange={() => toggle(k, false)} aria-label={k} />
                {k.slice(0, 8)}…
              </label>
            ))}
          </div>
        </fieldset>
      </div>
    </div>
  );
}
