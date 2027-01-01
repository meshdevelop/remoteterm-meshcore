interface RadioSettings {
  freq: number;
  bw: number;
  sf: number;
  cr: number;
}

export interface RadioConfig {
  public_key: string;
  name: string;
  lat: number;
  lon: number;
  tx_power: number;
  max_tx_power: number;
  radio: RadioSettings;
  path_hash_mode: number;
  path_hash_mode_supported: boolean;
  cli_supported?: boolean;
  advert_location_source?: 'off' | 'current';
  multi_acks_enabled?: boolean;
  telemetry_mode_base?: number;
  telemetry_mode_loc?: number;
  telemetry_mode_env?: number;
}

export interface RadioConfigUpdate {
  name?: string;
  lat?: number;
  lon?: number;
  tx_power?: number;
  radio?: RadioSettings;
  path_hash_mode?: number;
  advert_location_source?: 'off' | 'current';
  multi_acks_enabled?: boolean;
  telemetry_mode_base?: number;
  telemetry_mode_loc?: number;
  telemetry_mode_env?: number;
}

export type RadioDiscoveryTarget = 'repeaters' | 'sensors' | 'all';

export interface RadioDiscoveryResult {
  public_key: string;
  name: string | null;
  node_type: 'repeater' | 'sensor';
  heard_count: number;
  local_snr: number | null;
  local_rssi: number | null;
  remote_snr: number | null;
}

export interface RadioDiscoveryResponse {
  target: RadioDiscoveryTarget;
  duration_seconds: number;
  results: RadioDiscoveryResult[];
}

export interface RadioRegionDiscoveryRepeater {
  public_key: string;
  name: string | null;
  answered: boolean;
  regions: string[];
}

export interface RadioRegionDiscoveryResponse {
  repeaters_queried: number;
  repeaters_answered: number;
  /** Deduplicated union of flood-allowed region names across all repeaters. */
  regions: string[];
  results: RadioRegionDiscoveryRepeater[];
}

export type RadioAdvertMode = 'flood' | 'zero_hop';

export interface FanoutStatusEntry {
  name: string;
  type: string;
  status: string;
  last_error?: string | null;
}

export interface AppInfo {
  version: string;
  commit_hash: string | null;
}

export interface RadioStatsSnapshot {
  timestamp: number | null;
  battery_mv: number | null;
  uptime_secs: number | null;
  queue_len: number | null;
  errors: number | null;
  noise_floor: number | null;
  last_rssi: number | null;
  last_snr: number | null;
  tx_air_secs: number | null;
  rx_air_secs: number | null;
  packets_recv: number | null;
  packets_sent: number | null;
  flood_tx: number | null;
  direct_tx: number | null;
  flood_rx: number | null;
  direct_rx: number | null;
}

export interface HealthStatus {
  status: string;
  radio_connected: boolean;
  radio_initializing: boolean;
  radio_state?: 'connected' | 'initializing' | 'connecting' | 'disconnected' | 'paused';
  connection_info: string | null;
  app_info?: AppInfo | null;
  radio_device_info?: {
    model: string | null;
    firmware_build: string | null;
    firmware_version: string | null;
    max_contacts: number | null;
    max_channels: number | null;
  } | null;
  radio_stats?: RadioStatsSnapshot | null;
  database_size_mb: number;
  oldest_undecrypted_timestamp: number | null;
  fanout_statuses: Record<string, FanoutStatusEntry>;
  bots_disabled: boolean;
  bots_disabled_source?: 'env' | 'until_restart' | null;
  basic_auth_enabled?: boolean;
}

export interface FanoutConfig {
  id: string;
  type: string;
  name: string;
  enabled: boolean;
  config: Record<string, unknown>;
  scope: Record<string, unknown>;
  sort_order: number;
  created_at: number;
}

export interface MaintenanceResult {
  packets_deleted: number;
  vacuumed: boolean;
}

export interface Contact {
  public_key: string;
  name: string | null;
  type: number;
  flags: number;
  direct_path: string | null;
  direct_path_len: number;
  direct_path_hash_mode: number;
  direct_path_updated_at?: number | null;
  route_override_path?: string | null;
  route_override_len?: number | null;
  route_override_hash_mode?: number | null;
  effective_route?: ContactRoute | null;
  effective_route_source?: 'override' | 'direct' | 'flood';
  direct_route?: ContactRoute | null;
  route_override?: ContactRoute | null;
  last_advert: number | null;
  lat: number | null;
  lon: number | null;
  last_seen: number | null;
  on_radio: boolean;
  favorite: boolean;
  last_contacted: number | null;
  last_read_at: number | null;
  first_seen: number | null;
  flood_scope_override?: string | null;
}

/** A repeater location imported from the MeshCore map (not a contact). */
export interface MapRepeaterLocation {
  public_key: string;
  name: string | null;
  type: number;
  lat: number;
  lon: number;
  updated_at: number | null;
}

export interface ContactRoute {
  path: string;
  path_len: number;
  path_hash_mode: number;
}

export interface ContactAdvertPath {
  path: string;
  path_len: number;
  next_hop: string | null;
  first_seen: number;
  last_seen: number;
  heard_count: number;
}

export interface ContactAdvertPathSummary {
  public_key: string;
  paths: ContactAdvertPath[];
}

export interface ContactNameHistory {
  name: string;
  first_seen: number;
  last_seen: number;
}

export interface ContactActiveRoom {
  channel_key: string;
  channel_name: string;
  message_count: number;
}

export interface NearestRepeater {
  public_key: string;
  name: string | null;
  path_len: number;
  last_seen: number;
  heard_count: number;
}

export interface ContactAnalyticsHourlyBucket {
  bucket_start: number;
  last_24h_count: number;
  last_week_average: number;
  all_time_average: number;
}

export interface ContactAnalyticsWeeklyBucket {
  bucket_start: number;
  message_count: number;
}

export interface ContactAnalytics {
  lookup_type: 'contact' | 'name';
  name: string;
  contact: Contact | null;
  name_first_seen_at: number | null;
  name_history: ContactNameHistory[];
  dm_message_count: number;
  channel_message_count: number;
  includes_direct_messages: boolean;
  most_active_rooms: ContactActiveRoom[];
  advert_paths: ContactAdvertPath[];
  advert_frequency: number | null;
  nearest_repeaters: NearestRepeater[];
  hourly_activity: ContactAnalyticsHourlyBucket[];
  weekly_activity: ContactAnalyticsWeeklyBucket[];
}

export interface Channel {
  key: string;
  name: string;
  is_hashtag: boolean;
  on_radio: boolean;
  flood_scope_override?: string | null;
  path_hash_mode_override?: number | null;
  last_read_at: number | null;
  favorite: boolean;
  muted: boolean;
  /** Per-channel spam filters: geofence on/off; others null = global default, 0/false = off */
  filter_geofence?: boolean;
  filter_replay_hours?: number | null;
  filter_age_minutes?: number | null;
  filter_malformed?: boolean | null;
  filter_one_byte?: boolean | null;
  filter_repeated_hop?: boolean | null;
  /** Log every arrival of a stored message: null = global default */
  log_repeats?: boolean | null;
}

export interface ChannelFilters {
  geofence: boolean;
  replay_hours: number | null;
  age_minutes: number | null;
  malformed: boolean | null;
  one_byte: boolean | null;
  repeated_hop: boolean | null;
  /** Log every arrival of a stored message: null = global default; left unchanged when omitted */
  log_repeats?: boolean | null;
}

export interface ChannelMessageCounts {
  last_1h: number;
  last_24h: number;
  last_48h: number;
  last_7d: number;
  all_time: number;
}

export interface ChannelTopSender {
  sender_name: string;
  sender_key: string | null;
  message_count: number;
}

export interface BulkCreateHashtagChannelsResult {
  created_channels: Channel[];
  existing_count: number;
  invalid_names: string[];
  decrypt_started: boolean;
  decrypt_total_packets: number;
  message: string;
}

export interface PathHashWidthStats {
  total_packets: number;
  single_byte: number;
  double_byte: number;
  triple_byte: number;
  single_byte_pct: number;
  double_byte_pct: number;
  triple_byte_pct: number;
}

export interface ChannelDetail {
  channel: Channel;
  message_counts: ChannelMessageCounts;
  first_message_at: number | null;
  unique_sender_count: number;
  top_senders_24h: ChannelTopSender[];
  path_hash_width_24h: PathHashWidthStats;
  /** Messages hidden by the replay filter or the geofence, counted once each */
  filtered_counts?: ChannelFilteredCounts;
}

export interface ChannelFilteredCounts {
  replay: ChannelMessageCounts;
  geofence: ChannelMessageCounts;
  age?: ChannelMessageCounts;
  malformed?: ChannelMessageCounts;
  one_byte?: ChannelMessageCounts;
  repeated_hop?: ChannelMessageCounts;
  made_up_hops?: ChannelMessageCounts;
  blocked_hop?: ChannelMessageCounts;
  run_block?: ChannelMessageCounts;
}

/** A single path that a message took to reach us */
export interface MessagePath {
  /** Hex-encoded routing path */
  path: string;
  /** Unix timestamp when this path was received */
  received_at: number;
  /** Hop count (number of intermediate nodes). Null for legacy data (infer as len(path)/2). */
  path_len?: number | null;
  /** Last-hop RSSI in dBm (null if not available, e.g. older data) */
  rssi?: number | null;
  /** Last-hop SNR in dB (null if not available, e.g. older data) */
  snr?: number | null;
}

export interface Message {
  id: number;
  type: 'PRIV' | 'CHAN';
  /** For PRIV: sender's PublicKey (or prefix). For CHAN: ChannelKey */
  conversation_key: string;
  text: string;
  sender_timestamp: number | null;
  received_at: number;
  /** List of routing paths this message arrived via. Null for outgoing messages. */
  paths: MessagePath[] | null;
  txt_type: number;
  signature: string | null;
  sender_key: string | null;
  outgoing: boolean;
  /** ACK count: 0 = not acked, 1+ = number of acks/flood echoes received */
  acked: number;
  sender_name: string | null;
  channel_name?: string | null;
  packet_id?: number | null;
  /** Region scope transport code (uint16) when this arrived via a transport-routed packet. */
  transport_code?: number | null;
  /** Resolved region name for the transport code, if it matched a known region. */
  region?: string | null;
  /** Frontend-only: queued locally, not yet confirmed sent by the radio. */
  pending?: boolean;
}

export interface MessagesAroundResponse {
  messages: Message[];
  has_older: boolean;
  has_newer: boolean;
}

/** One basic filter applied to a stored channel message (GET /messages/{id}/filter-explain). */
export interface FilterExplainCheck {
  reason: string;
  label: string;
  enabled: boolean;
  hit: boolean;
  detail: string;
}

export interface FilterExplainCandidate {
  name: string;
  lat: number;
  lon: number;
  distance_km: number;
  inside: boolean;
}

export interface FilterExplainHop {
  index: number;
  hop: string;
  candidates: FilterExplainCandidate[];
  /** first = repeated hash, counts once (inside only); later = ignored */
  repeated: 'first' | 'later' | null;
  vote: 'in' | 'out' | null;
  /** On the made-up hops list */
  made_up?: boolean;
  /** Matches a blocked repeater */
  blocked?: boolean;
}

export interface FilterExplainRoute {
  received_at: number;
  hop_count: number;
  hash_bytes: number;
  deciding: boolean;
  hops: FilterExplainHop[];
  inside_votes: number;
  votes: number;
  /** Dropped although the majority voted outside: starts inside, heads straight out */
  heading_out?: boolean;
  /** Judged from this hop (1-based), behind a step no radio link makes */
  jump_hop?: number | null;
  jump_km?: number | null;
  verdict: 'drop' | 'keep' | 'unplaced' | 'not_judged';
  note: string;
}

export interface FilterExplanation {
  message_id: number;
  channel_name: string;
  text: string;
  received_at: number;
  summary: string;
  basic: FilterExplainCheck[];
  blocked?: { listed: string[]; hop_index: number | null; hop: string | null };
  replay: { window_hours: number; earlier_message_id: number | null };
  geofence: {
    active: boolean;
    on_for_channel: boolean;
    lat: number | null;
    lon: number | null;
    radius_km: number;
    map_import: boolean;
  };
  exemptions: {
    radio_name: string;
    mentioned: boolean;
    reply_window_minutes: number;
    minutes_since_own_post: number | null;
    within_reply_window: boolean;
  };
  routes: FilterExplainRoute[];
}

export interface ResendChannelMessageResponse {
  status: string;
  message_id: number;
  message?: Message;
}

type ConversationType =
  'contact' | 'channel' | 'raw' | 'map' | 'visualizer' | 'search' | 'mentions' | 'trace';

export interface Conversation {
  type: ConversationType;
  /** PublicKey for contacts, ChannelKey for channels, 'raw'/'map' for special views */
  id: string;
  name: string;
  /** For map view: public key prefix to focus on */
  mapFocusKey?: string;
}

export interface RawPacket {
  id: number;
  /** Per-observation WS identity (unique per RF arrival, may be absent in older payloads) */
  observation_id?: number;
  timestamp: number;
  data: string; // hex
  payload_type: string;
  snr: number | null; // Signal-to-noise ratio in dB
  rssi: number | null; // Received signal strength in dBm
  decrypted: boolean;
  decrypted_info: {
    channel_name: string | null;
    sender: string | null;
    channel_key: string | null;
    contact_key: string | null;
    sender_timestamp: number | null;
    message: string | null;
  } | null;
  /** Region scope transport code (uint16) for TransportFlood/TransportDirect packets. */
  transport_code?: number | null;
  /** Resolved region name for the transport code, if it matched a known region. */
  region?: string | null;
  /**
   * Set when RemoteTerm's channel filters hid the decrypted message (malformed,
   * one_byte, repeated_hop, age, replay, geofence). Live broadcasts only.
   */
  filtered_reason?: string | null;
}

export interface RawPacketHistoryPage {
  packets: Pick<RawPacket, 'id' | 'timestamp' | 'data' | 'decrypted' | 'decrypted_info'>[];
  has_more: boolean;
}

export interface AppSettings {
  max_radio_contacts: number;
  auto_decrypt_dm_on_advert: boolean;
  last_message_times: Record<string, number>;
  advert_interval: number;
  last_advert_time: number;
  flood_scope: string;
  known_regions: string[];
  blocked_keys: string[];
  blocked_names: string[];
  discovery_blocked_types: number[];
  tracked_telemetry_repeaters: string[];
  tracked_telemetry_contacts: string[];
  auto_resend_channel: boolean;
  auto_resend_ignore_repeaters: string[];
  telemetry_interval_hours: number;
  telemetry_routed_hourly: boolean;
  ollama_enabled: boolean;
  ollama_base_url: string;
  ollama_model: string;
  llm_provider: 'ollama' | 'openai' | 'anthropic';
  llm_api_key_set: boolean;
  reach_analyzer: boolean;
  reach_corescope_url: string;
  send_gap_seconds: number;
  replay_filter_hours: number;
  geofence_lat: number | null;
  geofence_lon: number | null;
  geofence_radius_km: number;
  geofence_channels: string[];
  geofence_reply_window_minutes: number;
  /** Judge the path again behind a step longer than this per hop; 0 = off */
  geofence_jump_km?: number;
  message_age_limit_minutes: number;
  malformed_filter: boolean;
  one_byte_filter: boolean;
  repeated_hop_filter: boolean;
  /** Log every arrival of a stored channel message (service log); per channel overridable */
  log_channel_repeats?: boolean;
  /** On geofenced channels: hide messages whose path starts with listed hops */
  made_up_hops_filter?: boolean;
  /** 2- or 3-byte repeater hashes, hex upper case */
  made_up_hops_list?: string[];
  /** How many hops from the start must all be listed (2–8) */
  made_up_hops_run?: number;
  /** Blocked repeater hashes (2 or 3 bytes); empty = off */
  blocked_hops_list?: string[];
  /** Spam run block (like the repeater's `filter geo run`) */
  geofence_run_enabled?: boolean;
  /** Fast trigger: spam drops in the fast window (0 = off) */
  geofence_run_fast_count?: number;
  geofence_run_fast_minutes?: number;
  /** Slow trigger: messages through the circle in the slow window (0 = off) */
  geofence_run_slow_count?: number;
  geofence_run_slow_minutes?: number;
  /** Channel keys the run block applies to */
  geofence_run_channels?: string[];
  map_import_enabled: boolean;
  map_import_radius_km: number;
  map_import_last_at: number | null;
  map_import_count: number;
  room_keepalive_minutes: number;
}

export interface AppSettingsUpdate {
  max_radio_contacts?: number;
  auto_decrypt_dm_on_advert?: boolean;
  advert_interval?: number;
  auto_resend_channel?: boolean;
  auto_resend_ignore_repeaters?: string[];
  flood_scope?: string;
  known_regions?: string[];
  blocked_keys?: string[];
  blocked_names?: string[];
  discovery_blocked_types?: number[];
  telemetry_interval_hours?: number;
  telemetry_routed_hourly?: boolean;
  ollama_enabled?: boolean;
  ollama_base_url?: string;
  ollama_model?: string;
  llm_provider?: 'ollama' | 'openai' | 'anthropic';
  llm_api_key?: string;
  reach_analyzer?: boolean;
  reach_corescope_url?: string;
  send_gap_seconds?: number;
  replay_filter_hours?: number;
  geofence_lat?: number;
  geofence_lon?: number;
  geofence_radius_km?: number;
  geofence_channels?: string[];
  geofence_reply_window_minutes?: number;
  geofence_jump_km?: number;
  message_age_limit_minutes?: number;
  malformed_filter?: boolean;
  one_byte_filter?: boolean;
  repeated_hop_filter?: boolean;
  log_channel_repeats?: boolean;
  made_up_hops_filter?: boolean;
  made_up_hops_list?: string[];
  made_up_hops_run?: number;
  blocked_hops_list?: string[];
  geofence_run_enabled?: boolean;
  geofence_run_fast_count?: number;
  geofence_run_fast_minutes?: number;
  geofence_run_slow_count?: number;
  geofence_run_slow_minutes?: number;
  geofence_run_channels?: string[];
  map_import_enabled?: boolean;
  map_import_radius_km?: number;
  room_keepalive_minutes?: number;
}

export interface PacketReach {
  packet_hash: string;
  observer_count: number;
  regions: string[];
  max_hops: number;
  sources: string[];
  warnings: string[];
  checked_at: number;
}

export interface ChannelUnreadSummary {
  summary: string | null;
  message_count: number;
  reason: string | null;
}

export interface TelemetrySchedule {
  preferred_hours: number;
  effective_hours: number;
  options: number[];
  tracked_count: number;
  max_tracked: number;
  next_run_at: number | null;
  routed_hourly: boolean;
  next_routed_run_at: number | null;
}

export interface TrackedTelemetryResponse {
  tracked_telemetry_repeaters: string[];
  names: Record<string, string>;
  schedule: TelemetrySchedule;
}

/** Contact type constants */
export const CONTACT_TYPE_REPEATER = 2;
export const CONTACT_TYPE_ROOM = 3;

export interface NeighborInfo {
  pubkey_prefix: string;
  name: string | null;
  snr: number;
  last_heard_seconds: number;
}

export interface AclEntry {
  pubkey_prefix: string;
  name: string | null;
  permission: number;
  permission_name: string;
}

export interface CommandResponse {
  command: string;
  response: string;
  sender_timestamp: number | null;
  /** "lan" when the command ran over the repeater's web config portal */
  via?: string | null;
}

/** LAN access to a repeater's CLI through its web config portal */
export interface RepeaterLanStatus {
  enabled: boolean;
  connected: boolean;
  ip: string | null;
  medium: string | null;
  started_by_us: boolean;
  /** Why the last connect failed or the session was dropped */
  detail: string | null;
}

// --- Granular repeater endpoint types ---

export interface RepeaterLoginResponse {
  status: string;
  authenticated: boolean;
  message: string | null;
  /** Outcome of remember_password=true; null/absent when not requested */
  password_saved?: boolean | null;
  password_note?: string | null;
  /** null when unknown; always false from servers that send the legacy "OK" reply */
  is_admin?: boolean | null;
}

/** Body of a repeater / room-server login. */
export interface ServerLoginCredentials {
  password: string;
  /** Use the password saved on the server (only when `password` is empty) */
  use_saved_password?: boolean;
  /** Typed password: true saves it after a confirmed login, false forgets the saved one */
  remember_password?: boolean | null;
}

/** Whether a password is saved on the server for a repeater / room server. */
export interface ServerPasswordStatus {
  saved: boolean;
  usable: boolean;
  detail: string | null;
}

export interface RepeaterStatusResponse {
  battery_volts: number;
  tx_queue_len: number;
  noise_floor_dbm: number;
  last_rssi_dbm: number;
  last_snr_db: number;
  packets_received: number;
  packets_sent: number;
  airtime_seconds: number;
  rx_airtime_seconds: number;
  uptime_seconds: number;
  sent_flood: number;
  sent_direct: number;
  recv_flood: number;
  recv_direct: number;
  /** null when fetched over the LAN (the stats-* CLI commands don't report them) */
  flood_dups: number | null;
  direct_dups: number | null;
  full_events: number;
  recv_errors: number | null;
  telemetry_history: TelemetryHistoryEntry[];
}

export interface RepeaterNeighborsResponse {
  neighbors: NeighborInfo[];
  // Total neighbor count reported by the repeater firmware, independent of how many
  // entries were actually returned. Exceeds neighbors.length when a multi-chunk fetch
  // is incomplete. Null on older firmware / failed fetches.
  reported_count?: number | null;
}

export interface RepeaterAclResponse {
  acl: AclEntry[];
}

export interface RepeaterNodeInfoResponse {
  name: string | null;
  lat: string | null;
  lon: string | null;
  clock_utc: string | null;
}

export interface RepeaterRadioSettingsResponse {
  firmware_version: string | null;
  radio: string | null;
  tx_power: string | null;
  airtime_factor: string | null;
  // Configured duty-cycle limit (e.g. "25.0%"), firmware-derived from airtime_factor.
  // Only present on firmware >= 1.15; null on older nodes.
  duty_cycle_limit: string | null;
  repeat_enabled: string | null;
  flood_max: string | null;
  /** LNA (LoRa FEM RX gain): "on" / "off"; null on boards without a switchable LNA */
  lna?: string | null;
}

export interface RepeaterAdvertIntervalsResponse {
  advert_interval: string | null;
  flood_advert_interval: string | null;
}

export interface RepeaterOwnerInfoResponse {
  owner_info: string | null;
  firmware_version: string | null;
  name: string | null;
  guest_password: string | null;
}

export interface RepeaterRegionEntry {
  name: string;
  depth: number;
  flood_allowed: boolean;
  is_home: boolean;
}

export interface RepeaterRegionsResponse {
  regions: RepeaterRegionEntry[];
  raw: string | null;
  truncated: boolean;
  /** 'cli' = full admin hierarchy; 'anon' = guest flood-allowed names only. */
  source: 'cli' | 'anon' | null;
}

export interface LppSensor {
  channel: number;
  type_name: string;
  value: number | Record<string, number>;
}

export interface RepeaterLppTelemetryResponse {
  sensors: LppSensor[];
}

export interface ContactTelemetryResponse {
  sensors: LppSensor[];
  fetched_at: number;
  telemetry_history: TelemetryHistoryEntry[];
}

export interface TrackedTelemetryContactsResponse {
  tracked_telemetry_contacts: string[];
  names: Record<string, string>;
  schedule: TelemetrySchedule;
}

/** A per-packet-type number from a repeater's packet filter. */
export interface FilterTypeCount {
  type: number;
  name: string;
  count: number | null;
  limit: number | null;
  secs: number | null;
  soft: string | null;
}

export interface FilterTotals {
  hops: number | null;
  rate: number | null;
  channel: number | null;
  hash: number | null;
  malformed: number | null;
}

export interface FilterHashStats {
  blocked: number;
  one_byte: number | null;
  two_byte: number | null;
  three_byte: number | null;
  top_types: FilterTypeCount[];
}

export interface FilterGeoState {
  enabled: boolean | null;
  lat: number | null;
  lon: number | null;
  radius_km: number | null;
  list_size: number | null;
  /** A build without the full list: list_size counts prefixes */
  prefix_list?: boolean;
  channels: string | null;
  active: boolean | null;
  checked: number | null;
  judged: number | null;
  dropped: number | null;
}

/** Impossible jump: part of the geofence's drops */
export interface FilterGeoJumpState {
  enabled: boolean;
  km: number | null;
  dropped: number | null;
}

/** One trigger of `filter geo run`; null when switched off */
export interface FilterRunTrigger {
  count: number;
  minutes: number;
  now: number;
  /** Sent as `100+` */
  now_capped: boolean;
}

/** Spam run block (`filter geo run`, fork firmware after v1.19.0.11) */
export interface FilterGeoRunState {
  enabled: boolean;
  /** off, idle, inactive (geofence off or no list) or active */
  state: string;
  active_minutes: number | null;
  fast: FilterRunTrigger | null;
  slow: FilterRunTrigger | null;
  /** Not part of the geofence's count */
  dropped: number | null;
  runs: number | null;
  channels: string[];
  channels_cut: boolean;
}

/** Blocked path prefixes (`filter stats path`, DMC) */
export interface FilterPathStats {
  total: number;
  prefixes: { hash: string; count: number }[];
}

export interface FilterLoopState {
  enabled: boolean | null;
  dropped: number | null;
  top_types: FilterTypeCount[];
}

/** GET /settings/spam-run: whether the spam run block is on now (in memory, resets on restart). */
export interface SpamRunStatus {
  enabled: boolean;
  active: boolean;
  /** Unix time the current run started */
  since: number | null;
  fast_now: number;
  slow_now: number;
  runs: number;
  dropped: number;
}

/** Made-up hops rule (`filter stats forged`, DMC 25 Dec 2026). */
export interface FilterForgedState {
  /** false while the hash list is empty */
  active: boolean;
  hashes: number;
  run: number | null;
  /** Channel messages */
  dropped: number | null;
  /** `filter forged dm` (DMC 30 Dec 2026); absent/null on older firmware */
  dm_enabled?: boolean | null;
  /** Direct messages, not part of `dropped` */
  dm_dropped?: number | null;
}

/** Airtime gate (`filter stats air gate`, DMC 26 Dec 2026). */
export interface FilterAirGateState {
  enabled: boolean | null;
  /** As sent: "10%", "0.1%" or "none" */
  limit: string | null;
  dropped: number | null;
  /** 2-byte neighbour hashes over the limit right now */
  over_limit: string[];
  over_count: number | null;
}

export interface FilterAirNeighbour {
  hash: string;
  percent: number;
  over: boolean;
}

/** The made-up hops list, read in pages (POST /contacts/{key}/repeater/filter-forged-list). */
export interface RepeaterFilterForgedListResponse {
  hashes: string[];
  /** false when a page didn't arrive */
  complete: boolean;
  via_lan: boolean;
}

/** Packet filter of a DMC-based repeater (POST /contacts/{key}/repeater/filter). */
export interface RepeaterFilterResponse {
  /** true: DMC filter present; false: other firmware; null: no reply */
  supported: boolean | null;
  enabled: boolean | null;
  dry_run: boolean | null;
  totals: FilterTotals | null;
  /** Airtime saved by not forwarding; 0 when none yet */
  saved_airtime_ms: number | null;
  hop_drops: FilterTypeCount[];
  /** Geofence commands exist (fork firmware); null when unknown */
  fork_available: boolean | null;
  geo: FilterGeoState | null;
  /** null on firmware without the rule */
  geo_jump?: FilterGeoJumpState | null;
  /** null on firmware without the rule */
  geo_run?: FilterGeoRunState | null;
  /** null when nothing is blocked */
  path_block?: FilterPathStats | null;
  loop: FilterLoopState | null;
  /** null on firmware without the rule */
  forged?: FilterForgedState | null;
  /** null on firmware without the airtime meter */
  air_gate?: FilterAirGateState | null;
  raw: Record<string, string | null>;
  truncated: string[];
}

export interface RepeaterFilterDetailsResponse {
  min_hash_bytes: number | null;
  hop_limits: FilterTypeCount[];
  hash: FilterHashStats | null;
  rate_limits: FilterTypeCount[];
  rate_drops: FilterTypeCount[];
  rate_drops_none: boolean;
  geo_stats: FilterGeoState | null;
  geo_channels: string | null;
  geo_list: string | null;
  air_limit?: string | null;
  air_gate_enabled?: boolean | null;
  /** From `filter air`, busiest first; null on firmware without the meter */
  air_neighbours?: FilterAirNeighbour[] | null;
  /** Read with the details only over a LAN session */
  forged_list?: RepeaterFilterForgedListResponse | null;
  raw: Record<string, string | null>;
  truncated: string[];
}

export type PaneName =
  | 'status'
  | 'nodeInfo'
  | 'neighbors'
  | 'acl'
  | 'radioSettings'
  | 'advertIntervals'
  | 'ownerInfo'
  | 'lppTelemetry'
  | 'regions'
  | 'filter'
  | 'filterDetails';

export interface PaneState {
  loading: boolean;
  attempt: number;
  error: string | null;
  fetched_at?: number | null;
}

export interface TelemetryLppSensor {
  channel: number;
  type_name: string;
  value: number;
}

export interface TelemetryHistoryEntry {
  timestamp: number;
  data: Record<string, number> & { lpp_sensors?: TelemetryLppSensor[] };
}

export interface PushSubscriptionInfo {
  id: string;
  endpoint: string;
  p256dh: string;
  auth: string;
  label: string;
  created_at: number;
  last_success_at: number | null;
  failure_count: number;
}

export interface TraceResponse {
  remote_snr: number | null;
  local_snr: number | null;
  path_len: number;
}

export interface RadioTraceNode {
  role: 'repeater' | 'custom' | 'local';
  public_key: string | null;
  name: string | null;
  observed_hash: string | null;
  snr: number | null;
}

export interface RadioTraceHopRequest {
  public_key?: string | null;
  hop_hex?: string | null;
}

export interface RadioTraceResponse {
  path_len: number;
  timeout_seconds: number;
  nodes: RadioTraceNode[];
}

export interface PathDiscoveryRoute {
  path: string;
  path_len: number;
  path_hash_mode: number;
}

export interface PathDiscoveryResponse {
  contact: Contact;
  forward_path: PathDiscoveryRoute;
  return_path: PathDiscoveryRoute;
}

export interface UnreadCounts {
  counts: Record<string, number>;
  mentions: Record<string, boolean>;
  last_message_times: Record<string, number>;
  last_read_ats: Record<string, number | null>;
  /** stateKey -> id of the oldest unread message. Locates the unread divider. */
  first_unread_ids: Record<string, number | null>;
}

interface BusyChannel {
  channel_key: string;
  channel_name: string;
  message_count: number;
}

interface ContactActivityCounts {
  last_hour: number;
  last_24_hours: number;
  last_week: number;
}

export interface NoiseFloorSample {
  timestamp: number;
  noise_floor_dbm: number;
}

export interface NoiseFloorHistoryStats {
  sample_interval_seconds: number;
  coverage_seconds: number;
  latest_noise_floor_dbm: number | null;
  latest_timestamp: number | null;
  samples: NoiseFloorSample[];
}

interface PacketsPerHourBucket {
  timestamp: number;
  count: number;
}

/**
 * Regional flood-scope adoption over the last 24h. Two views with different
 * denominators that will not agree — traffic spans all channels including
 * undecryptable ones (so it carries a false-positive floor from corrupt RF
 * captures), while senders requires decryption and is therefore noise-free but
 * limited to channels we hold keys for.
 */
export interface RegionScopeStats {
  total_messages: number;
  scoped_messages: number;
  scoped_pct: number;
  /** Estimated false positives in scoped_messages. At or below this = not adoption. */
  false_positive_floor: number;
  total_senders: number;
  scoped_senders: number;
  scoped_senders_pct: number;
}

export interface StatisticsResponse {
  busiest_channels_24h: BusyChannel[];
  contact_count: number;
  repeater_count: number;
  channel_count: number;
  total_packets: number;
  decrypted_packets: number;
  undecrypted_packets: number;
  total_dms: number;
  total_channel_messages: number;
  total_outgoing: number;
  contacts_heard: ContactActivityCounts;
  repeaters_heard: ContactActivityCounts;
  known_channels_active: ContactActivityCounts;
  path_hash_width_24h: {
    total_packets: number;
    single_byte: number;
    double_byte: number;
    triple_byte: number;
    single_byte_pct: number;
    double_byte_pct: number;
    triple_byte_pct: number;
  };
  region_scope_24h: RegionScopeStats;
  packets_per_hour_72h: PacketsPerHourBucket[];
  noise_floor_24h: NoiseFloorHistoryStats;
}

/** GET /api/auth/status */
export interface AuthStatus {
  /** "none": no login; "basic": browser Basic auth; "session": login page + session cookie */
  mode: 'none' | 'basic' | 'session';
  authenticated: boolean;
  username: string | null;
  session_days: number | null;
}

/** One active login session (GET /api/auth/sessions). */
export interface AuthSessionInfo {
  id: string;
  created_at: number;
  last_seen_at: number;
  expires_at: number;
  user_agent: string | null;
  ip: string | null;
  /** The session of this browser */
  current: boolean;
}
