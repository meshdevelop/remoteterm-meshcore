import { useEffect, useRef, useState } from 'react';

import { api } from '../api';
import { toast } from './ui/sonner';
import { Button } from './ui/button';
import { Bell, Info, Route, Star, Trash2 } from 'lucide-react';
import { DirectTraceIcon } from './DirectTraceIcon';
import { RepeaterLogin } from './RepeaterLogin';
import { ServerLoginStatusBanner } from './ServerLoginStatusBanner';
import { useRememberedServerPassword } from '../hooks/useRememberedServerPassword';
import { useRepeaterDashboard } from '../hooks/useRepeaterDashboard';
import { useRepeaterLan } from '../hooks/useRepeaterLan';
import { handleKeyboardActivate } from '../utils/a11y';
import { isValidLocation } from '../utils/pathUtils';
import { ContactStatusInfo } from './ContactStatusInfo';
import type { Contact, Conversation, PathDiscoveryResponse, TelemetryHistoryEntry } from '../types';
import { cn } from '../lib/utils';
import { TelemetryPane } from './repeater/RepeaterTelemetryPane';
import { NeighborsPane } from './repeater/RepeaterNeighborsPane';
import { AclPane } from './repeater/RepeaterAclPane';
import { NodeInfoPane } from './repeater/RepeaterNodeInfoPane';
import { RadioSettingsPane } from './repeater/RepeaterRadioSettingsPane';
import { PacketFilterPane } from './repeater/RepeaterPacketFilterPane';
import { LppTelemetryPane } from './repeater/RepeaterLppTelemetryPane';
import { OwnerInfoPane } from './repeater/RepeaterOwnerInfoPane';
import { RegionsPane } from './repeater/RepeaterRegionsPane';
import { ActionsPane } from './repeater/RepeaterActionsPane';
import { ConsolePane } from './repeater/RepeaterConsolePane';
import { RepeaterLanBar } from './repeater/RepeaterLanBar';
import { TelemetryHistoryPane } from './repeater/RepeaterTelemetryHistoryPane';
import { ContactPathDiscoveryModal } from './ContactPathDiscoveryModal';

// Re-export for backwards compatibility (used by repeaterFormatters.test.ts)
export { formatDuration, formatClockDrift } from './repeater/repeaterPaneShared';

// --- Main Dashboard ---

interface RepeaterDashboardProps {
  conversation: Conversation;
  contacts: Contact[];
  notificationsSupported: boolean;
  notificationsEnabled: boolean;
  notificationsPermission: NotificationPermission | 'unsupported';
  radioLat: number | null;
  radioLon: number | null;
  radioName: string | null;
  onTrace: () => void;
  onPathDiscovery: (publicKey: string) => Promise<PathDiscoveryResponse>;
  onToggleNotifications: () => void;
  onToggleFavorite: (type: 'channel' | 'contact', id: string) => void;
  onDeleteContact: (publicKey: string) => void;
  onOpenContactInfo?: (publicKey: string) => void;
  trackedTelemetryRepeaters: string[];
  onToggleTrackedTelemetry: (publicKey: string) => Promise<void>;
  autoLoginAndLoadAll?: boolean;
  onAutoLoginConsumed?: () => void;
}

// Repeaters already tried with the saved password in this page load.
const savedPasswordAutoLoginTried = new Set<string>();

export function resetSavedPasswordAutoLoginForTests() {
  savedPasswordAutoLoginTried.clear();
}

export function RepeaterDashboard({
  conversation,
  contacts,
  notificationsSupported,
  notificationsEnabled,
  notificationsPermission,
  radioLat,
  radioLon,
  radioName,
  onTrace,
  onPathDiscovery,
  onToggleNotifications,
  onToggleFavorite,
  onDeleteContact,
  onOpenContactInfo,
  trackedTelemetryRepeaters,
  onToggleTrackedTelemetry,
  autoLoginAndLoadAll,
  onAutoLoginConsumed,
}: RepeaterDashboardProps) {
  const [pathDiscoveryOpen, setPathDiscoveryOpen] = useState(false);
  const contact = contacts.find((c) => c.public_key === conversation.id) ?? null;
  const hasAdvertLocation = isValidLocation(contact?.lat ?? null, contact?.lon ?? null);
  const {
    loggedIn,
    loginLoading,
    loginError,
    lastLoginAttempt,
    paneData,
    paneStates,
    consoleHistory,
    consoleLoading,
    login,
    loginAsGuest,
    resetLogin,
    refreshPane,
    loadAll,
    sendConsoleCommand,
    sendZeroHopAdvert,
    sendFloodAdvert,
    rebootRepeater,
    syncClock,
  } = useRepeaterDashboard(conversation, { hasAdvertLocation });
  const {
    password,
    setPassword,
    rememberPassword,
    setRememberPassword,
    savedState,
    savedDetail,
    credentialsFor,
    afterLogin,
    clearTypedPassword,
    forgetSavedPassword,
  } = useRememberedServerPassword('repeater', conversation.id);
  const lan = useRepeaterLan(conversation.id, loggedIn);

  // Telemetry history: preload from stored data, refresh from live status
  const [telemetryHistory, setTelemetryHistory] = useState<TelemetryHistoryEntry[]>([]);
  const telemetryHistorySourceRef = useRef<'none' | 'preload' | 'live'>('none');
  const telemetryHistoryRequestRef = useRef(0);

  useEffect(() => {
    telemetryHistoryRequestRef.current += 1;
    telemetryHistorySourceRef.current = 'none';
    setTelemetryHistory([]);

    if (!loggedIn) return;

    const requestId = telemetryHistoryRequestRef.current;
    api
      .repeaterTelemetryHistory(conversation.id)
      .then((history) => {
        if (telemetryHistoryRequestRef.current !== requestId) return;
        if (telemetryHistorySourceRef.current === 'live') return;
        telemetryHistorySourceRef.current = 'preload';
        setTelemetryHistory(history);
      })
      .catch(() => {});
  }, [loggedIn, conversation.id]);

  // When a live status fetch returns embedded telemetry_history, replace local state
  useEffect(() => {
    const liveHistory = paneData.status?.telemetry_history;
    if (!liveHistory) return;
    telemetryHistorySourceRef.current = 'live';
    setTelemetryHistory(liveHistory);
  }, [paneData.status?.telemetry_history]);

  // Log in with the saved password once per repeater per page load. A refused or
  // unanswered login leaves the form as it is: no retries, and navigating back
  // doesn't try again (every login is mesh traffic). Panes are not loaded.
  useEffect(() => {
    if (loggedIn || loginLoading || autoLoginAndLoadAll) return;
    if (savedState !== 'saved' || savedPasswordAutoLoginTried.has(conversation.id)) return;
    savedPasswordAutoLoginTried.add(conversation.id);
    void handleRepeaterLogin('');
    // handleRepeaterLogin is recreated every render; the guards above make this run once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoLoginAndLoadAll, conversation.id, loggedIn, loginLoading, savedState]);

  // Command palette "ACL login + load all" auto-action
  const autoLoginConsumedRef = useRef(false);
  useEffect(() => {
    if (!autoLoginAndLoadAll || autoLoginConsumedRef.current) return;
    autoLoginConsumedRef.current = true;
    onAutoLoginConsumed?.();
    void loginAsGuest().then(() => loadAll());
  }, [autoLoginAndLoadAll, onAutoLoginConsumed, loginAsGuest, loadAll]);

  const isFav = contact?.favorite ?? false;

  const handleRepeaterLogin = async (nextPassword: string) => {
    const credentials = credentialsFor(nextPassword);
    const response = await login(credentials);
    afterLogin(credentials, response);
  };
  const handleRepeaterGuestLogin = async () => {
    await loginAsGuest();
  };
  const handleReenterPassword = () => {
    clearTypedPassword();
    resetLogin();
  };

  // Loading all panes indicator
  const anyLoading = Object.values(paneStates).some((s) => s.loading);

  // After panes or console commands ran, re-read the LAN state: a dropped session
  // falls back to LoRa on the server, and the bar should say so.
  const lanBusy = anyLoading || consoleLoading;

  // While a LoRa round trip decides how commands will go (the LAN session being
  // opened, or a login retry from the banner), the panes wait: clicking one would
  // only queue behind it. Until the LAN setting has been read, clicks wait too but
  // nothing greys, so repeaters without LAN don't flicker.
  const panesGreyed = lan.connecting || (loggedIn && loginLoading);
  const panesWaiting = panesGreyed || lan.status === null;
  const lanWasBusyRef = useRef(false);
  const refreshLan = lan.refresh;
  useEffect(() => {
    if (lanWasBusyRef.current && !lanBusy && lan.status?.connected) refreshLan();
    lanWasBusyRef.current = lanBusy;
  }, [lanBusy, lan.status?.connected, refreshLan]);

  return (
    <div className="flex-1 flex flex-col min-h-0">
      {/* Header */}
      <header
        className={cn(
          'grid items-start gap-x-2 min-[1100px]:items-center gap-y-0.5 border-b border-border px-4 py-2.5',
          contact
            ? 'grid-cols-[minmax(0,1fr)_auto] min-[1100px]:grid-cols-[minmax(0,1fr)_auto_auto]'
            : 'grid-cols-[minmax(0,1fr)_auto]'
        )}
      >
        <span className="flex min-w-0 flex-col">
          <span className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-0.5">
            <span className="flex min-w-0 flex-1 items-baseline gap-2">
              <h2 className="min-w-0 flex-shrink font-semibold text-base">
                {onOpenContactInfo ? (
                  <button
                    type="button"
                    className="flex max-w-full min-w-0 items-center gap-1.5 overflow-hidden rounded-sm text-left transition-colors hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    aria-label={`View info for ${conversation.name}`}
                    onClick={() => onOpenContactInfo(conversation.id)}
                  >
                    <span className="truncate">{conversation.name}</span>
                    <Info
                      className="h-3.5 w-3.5 flex-shrink-0 text-muted-foreground/80"
                      aria-hidden="true"
                    />
                  </button>
                ) : (
                  <span className="truncate">{conversation.name}</span>
                )}
              </h2>
              <span
                className="min-w-0 flex-1 truncate font-mono text-[0.6875rem] text-muted-foreground transition-colors hover:text-primary"
                role="button"
                tabIndex={0}
                onKeyDown={handleKeyboardActivate}
                onClick={() => {
                  navigator.clipboard.writeText(conversation.id);
                  toast.success('Contact key copied!');
                }}
                title="Click to copy"
              >
                {conversation.id}
              </span>
            </span>
          </span>
        </span>
        {contact && (
          <div className="col-span-2 row-start-2 flex min-w-0 items-center text-[0.6875rem] text-muted-foreground min-[1100px]:col-span-1 min-[1100px]:col-start-2 min-[1100px]:row-start-1">
            <ContactStatusInfo contact={contact} ourLat={radioLat} ourLon={radioLon} />
          </div>
        )}
        <div className="flex items-center gap-0.5">
          {loggedIn && (
            <Button
              variant="outline"
              size="sm"
              onClick={loadAll}
              disabled={anyLoading || panesWaiting}
              className="h-7 px-2 text-[0.6875rem] leading-none border-success text-success hover:bg-success/10 hover:text-success sm:h-8 sm:px-3 sm:text-xs"
            >
              {anyLoading ? 'Loading...' : 'Load All'}
            </Button>
          )}
          {contact && (
            <button
              className="p-1 rounded hover:bg-accent text-lg leading-none transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              onClick={() => setPathDiscoveryOpen(true)}
              title="Path Discovery. Send a routed probe and inspect the forward and return paths"
              aria-label="Path Discovery"
            >
              <Route className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
            </button>
          )}
          <button
            className="p-1 rounded hover:bg-accent text-lg leading-none transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            onClick={onTrace}
            title="Direct Trace"
            aria-label="Direct Trace"
          >
            <DirectTraceIcon className="h-4 w-4 text-muted-foreground" />
          </button>
          {notificationsSupported && (
            <button
              className="flex items-center gap-1 rounded px-1 py-1 hover:bg-accent text-lg leading-none transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              onClick={onToggleNotifications}
              title={
                notificationsEnabled
                  ? 'Disable desktop notifications for this conversation'
                  : notificationsPermission === 'denied'
                    ? 'Notifications blocked by the browser'
                    : 'Enable desktop notifications for this conversation'
              }
              aria-label={
                notificationsEnabled
                  ? 'Disable notifications for this conversation'
                  : 'Enable notifications for this conversation'
              }
            >
              <Bell
                className={`h-4 w-4 ${notificationsEnabled ? 'text-status-connected' : 'text-muted-foreground'}`}
                fill={notificationsEnabled ? 'currentColor' : 'none'}
                aria-hidden="true"
              />
              {notificationsEnabled && (
                <span className="hidden md:inline text-[0.6875rem] font-medium text-status-connected">
                  Notifications On
                </span>
              )}
            </button>
          )}
          <button
            className="p-1 rounded hover:bg-accent text-lg leading-none transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            onClick={() => onToggleFavorite('contact', conversation.id)}
            title={
              isFav
                ? 'Remove from favorites. Favorite contacts stay loaded on the radio for ACK support.'
                : 'Add to favorites. Favorite contacts stay loaded on the radio for ACK support.'
            }
            aria-label={isFav ? 'Remove from favorites' : 'Add to favorites'}
          >
            {isFav ? (
              <Star className="h-4 w-4 fill-current text-favorite" aria-hidden="true" />
            ) : (
              <Star className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
            )}
          </button>
          <button
            className="p-1 rounded hover:bg-destructive/10 text-muted-foreground hover:text-destructive text-lg leading-none transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            onClick={() => onDeleteContact(conversation.id)}
            title="Delete"
            aria-label="Delete"
          >
            <Trash2 className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
        {contact && (
          <ContactPathDiscoveryModal
            open={pathDiscoveryOpen}
            onClose={() => setPathDiscoveryOpen(false)}
            contact={contact}
            contacts={contacts}
            radioName={radioName}
            onDiscover={onPathDiscovery}
          />
        )}
      </header>
      <div data-toast-anchor="conversation" aria-hidden="true" />

      {/* Body */}
      <div className="flex-1 overflow-y-auto p-4">
        {!loggedIn ? (
          <RepeaterLogin
            repeaterName={conversation.name}
            loading={loginLoading}
            error={loginError}
            password={password}
            onPasswordChange={setPassword}
            rememberPassword={rememberPassword}
            onRememberPasswordChange={setRememberPassword}
            onLogin={handleRepeaterLogin}
            onLoginAsGuest={handleRepeaterGuestLogin}
            savedPassword={savedState}
            savedPasswordDetail={savedDetail}
            onForgetSavedPassword={() => void forgetSavedPassword()}
          />
        ) : (
          <div className="space-y-4">
            {/* No attempt in this view means the dashboard was reopened after a page
                reload (the login is remembered, the attempt isn't): nothing to report. */}
            {lastLoginAttempt && (
              <ServerLoginStatusBanner
                attempt={lastLoginAttempt}
                loading={loginLoading}
                canRetryPassword={password.trim().length > 0 || savedState === 'saved'}
                onRetryPassword={() => handleRepeaterLogin(password)}
                onRetryBlank={handleRepeaterGuestLogin}
                onReenterPassword={handleReenterPassword}
                blankRetryLabel="Retry Existing-Access Login"
              />
            )}
            <RepeaterLanBar lan={lan} />
            <div
              data-testid="repeater-panes"
              className={cn('space-y-4 transition-opacity', panesGreyed && 'opacity-50')}
              inert={panesWaiting}
              aria-busy={panesGreyed || undefined}
            >
              {/* Top row: Telemetry + Radio Settings | Node Info + Neighbors */}
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2 md:items-stretch">
                <div className="flex flex-col gap-4">
                  <NodeInfoPane
                    data={paneData.nodeInfo}
                    state={paneStates.nodeInfo}
                    onRefresh={() => refreshPane('nodeInfo')}
                    disabled={anyLoading}
                  />
                  <TelemetryPane
                    data={paneData.status}
                    lna={paneData.radioSettings?.lna}
                    state={paneStates.status}
                    onRefresh={() => refreshPane('status')}
                    disabled={anyLoading}
                  />
                  <RadioSettingsPane
                    data={paneData.radioSettings}
                    state={paneStates.radioSettings}
                    onRefresh={() => refreshPane('radioSettings')}
                    disabled={anyLoading}
                    advertData={paneData.advertIntervals}
                    advertState={paneStates.advertIntervals}
                    onRefreshAdvert={() => refreshPane('advertIntervals')}
                  />
                  <LppTelemetryPane
                    data={paneData.lppTelemetry}
                    state={paneStates.lppTelemetry}
                    onRefresh={() => refreshPane('lppTelemetry')}
                    disabled={anyLoading}
                  />
                </div>
                <div className="flex min-h-0 flex-col gap-4">
                  <NeighborsPane
                    data={paneData.neighbors}
                    state={paneStates.neighbors}
                    onRefresh={() => refreshPane('neighbors')}
                    disabled={anyLoading}
                    repeaterContact={contact}
                    contacts={contacts}
                    nodeInfo={paneData.nodeInfo}
                    nodeInfoState={paneStates.nodeInfo}
                    repeaterName={conversation.name}
                  />
                </div>
              </div>

              {/* Remaining panes: ACL + Regions | Owner Info + Actions */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="flex flex-col gap-4">
                  <AclPane
                    data={paneData.acl}
                    state={paneStates.acl}
                    onRefresh={() => refreshPane('acl')}
                    disabled={anyLoading}
                  />
                  <RegionsPane
                    data={paneData.regions}
                    state={paneStates.regions}
                    onRefresh={() => refreshPane('regions')}
                    disabled={anyLoading}
                  />
                  <PacketFilterPane
                    data={paneData.filter}
                    state={paneStates.filter}
                    onRefresh={() => refreshPane('filter')}
                    disabled={anyLoading}
                    details={paneData.filterDetails}
                    detailsState={paneStates.filterDetails}
                    onLoadDetails={() => refreshPane('filterDetails')}
                    publicKey={conversation.id}
                    contacts={contacts}
                  />
                </div>
                <div className="flex flex-col gap-4">
                  <OwnerInfoPane
                    data={paneData.ownerInfo}
                    state={paneStates.ownerInfo}
                    onRefresh={() => refreshPane('ownerInfo')}
                    disabled={anyLoading}
                  />
                  <ActionsPane
                    onSendZeroHopAdvert={sendZeroHopAdvert}
                    onSendFloodAdvert={sendFloodAdvert}
                    onSyncClock={syncClock}
                    onReboot={rebootRepeater}
                    consoleLoading={consoleLoading}
                  />
                </div>
              </div>

              {/* Console — full width */}
              <ConsolePane
                history={consoleHistory}
                loading={consoleLoading}
                onSend={sendConsoleCommand}
              />

              {/* Telemetry history chart — full width, below console */}
              <TelemetryHistoryPane
                entries={telemetryHistory}
                publicKey={conversation.id}
                contacts={contacts}
                trackedTelemetryRepeaters={trackedTelemetryRepeaters}
                onToggleTrackedTelemetry={onToggleTrackedTelemetry}
              />
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
