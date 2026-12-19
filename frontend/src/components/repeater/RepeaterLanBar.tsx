import type { ReactNode } from 'react';
import { Button } from '../ui/button';
import { Checkbox } from '../ui/checkbox';
import type { RepeaterLanState } from '../../hooks/useRepeaterLan';

function mediumLabel(medium: string | null): string {
  if (medium === 'wifi') return 'Wi-Fi';
  if (medium === 'ethernet') return 'Ethernet';
  return 'LAN';
}

/**
 * Per-repeater switch for running CLI commands over the repeater's web config portal
 * instead of LoRa, with the session state. Off by default: a repeater can report a
 * network link that RemoteTerm cannot reach.
 */
export function RepeaterLanBar({ lan }: { lan: RepeaterLanState }) {
  const { status, connecting, setEnabled, connect } = lan;
  if (!status) return null;

  let state: ReactNode = null;
  if (status.enabled) {
    if (connecting) {
      state = <span className="text-muted-foreground">Connecting (over LoRa)…</span>;
    } else if (status.connected) {
      state = (
        <span className="text-success">
          Commands via {mediumLabel(status.medium)}, {status.ip}
        </span>
      );
    } else {
      state = (
        <span className="flex min-w-0 items-center gap-2 text-muted-foreground">
          <span className="min-w-0 truncate" title={status.detail ?? undefined}>
            Using LoRa{status.detail ? `: ${status.detail}` : ''}
          </span>
          <Button
            variant="outline"
            size="sm"
            className="h-6 px-2 text-[0.6875rem]"
            onClick={() => void connect()}
          >
            Connect
          </Button>
        </span>
      );
    }
  }

  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 rounded-md border border-border px-3 py-2 text-xs">
      <label
        htmlFor="repeater-lan-access"
        className="flex items-center gap-2 text-muted-foreground"
        title="Run CLI commands over the repeater's web config portal (Wi-Fi or Ethernet) instead of LoRa. Only for repeaters this RemoteTerm server can reach on your network."
      >
        <Checkbox
          id="repeater-lan-access"
          checked={status.enabled}
          disabled={connecting}
          onCheckedChange={(checked) => void setEnabled(checked === true)}
        />
        <span>Use LAN when the repeater has it</span>
      </label>
      {state && <div className="min-w-0">{state}</div>}
    </div>
  );
}
