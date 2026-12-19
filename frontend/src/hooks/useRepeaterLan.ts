import { useCallback, useEffect, useRef, useState } from 'react';

import { api } from '../api';
import type { RepeaterLanStatus } from '../types';

export interface RepeaterLanState {
  status: RepeaterLanStatus | null;
  connecting: boolean;
  setEnabled: (enabled: boolean) => Promise<void>;
  connect: () => Promise<void>;
  /** Re-read the status (e.g. after panes ran, to notice a dropped session) */
  refresh: () => void;
}

/**
 * LAN access to a repeater's CLI through its web config portal.
 *
 * Off unless switched on per repeater. When on, a session is opened after each
 * login (discovery and `start webconfig` go over LoRa, the rest over HTTP), and
 * closed again on logout, when leaving the dashboard or closing the page; the
 * backend also closes it after 20 minutes without use.
 */
export function useRepeaterLan(publicKey: string, loggedIn: boolean): RepeaterLanState {
  const [status, setStatus] = useState<RepeaterLanStatus | null>(null);
  const [connecting, setConnecting] = useState(false);
  const keyRef = useRef(publicKey);
  keyRef.current = publicKey;
  // A session may be open (or opening) for this key; only then is disconnect sent.
  const openKeyRef = useRef<string | null>(null);
  const autoTriedRef = useRef(false);

  const load = useCallback(() => {
    const key = publicKey;
    api
      .getRepeaterLan(key)
      .then((next) => {
        if (keyRef.current === key) setStatus(next);
      })
      .catch(() => {});
  }, [publicKey]);

  useEffect(() => {
    setStatus(null);
    autoTriedRef.current = false;
    load();
  }, [load]);

  const connect = useCallback(async () => {
    const key = publicKey;
    openKeyRef.current = key;
    setConnecting(true);
    try {
      const next = await api.connectRepeaterLan(key);
      if (keyRef.current === key && openKeyRef.current === key) {
        setStatus(next);
      } else if (next.connected) {
        // Left the dashboard while connecting: close what just opened.
        api.disconnectRepeaterLanBeacon(key);
      }
    } catch {
      load();
    } finally {
      if (keyRef.current === key) setConnecting(false);
    }
  }, [publicKey, load]);

  // Open the session once per login when the switch is on.
  useEffect(() => {
    if (!loggedIn) {
      autoTriedRef.current = false;
      return;
    }
    if (!status?.enabled || status.connected || autoTriedRef.current) return;
    autoTriedRef.current = true;
    void connect();
  }, [loggedIn, status?.enabled, status?.connected, connect]);

  // Close it on logout, when switching repeater or leaving, and when the page goes away.
  useEffect(() => {
    if (!loggedIn) return;
    const key = publicKey;
    const close = () => {
      if (openKeyRef.current !== key) return;
      openKeyRef.current = null;
      api.disconnectRepeaterLanBeacon(key);
    };
    window.addEventListener('pagehide', close);
    return () => {
      window.removeEventListener('pagehide', close);
      close();
    };
  }, [loggedIn, publicKey]);

  const setEnabled = useCallback(
    async (enabled: boolean) => {
      const key = publicKey;
      if (!enabled) openKeyRef.current = null;
      try {
        const next = await api.setRepeaterLan(key, enabled);
        if (keyRef.current !== key) return;
        setStatus(next);
        if (enabled && loggedIn && !next.connected) {
          autoTriedRef.current = true;
          await connect();
        }
      } catch {
        load();
      }
    },
    [publicKey, loggedIn, connect, load]
  );

  return { status, connecting, setEnabled, connect, refresh: load };
}
