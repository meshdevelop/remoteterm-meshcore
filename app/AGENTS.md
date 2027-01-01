# Backend AGENTS.md

This document is the backend working guide for agents and developers.
Keep it aligned with `app/` source files and router behavior.

## Stack

- FastAPI
- aiosqlite
- Pydantic
- MeshCore Python library (`meshcore` from PyPI)
- PyCryptodome

## Code Ethos

- Prefer strong domain modules over layers of pass-through helpers.
- Split code when the new module owns real policy, not just a nicer name.
- Avoid wrapper services around globals unless they materially improve testability or reduce coupling.
- Keep workflows locally understandable; do not scatter one reasoning unit across several files without a clear contract.
- Typed write/read contracts are preferred over loose dict-shaped repository inputs.

## Backend Map

```text
app/
├── main.py              # App startup/lifespan, router registration, static frontend mounting
├── api_docs.py          # OpenAPI description/tag metadata and docs route registration
├── config.py            # Env-driven runtime settings
├── channel_constants.py # Public/default channel constants shared across sync/send logic
├── database.py          # SQLite connection + base schema + migration runner
├── migrations/          # Schema migrations (SQLite user_version, per-version modules), numbered exactly as upstream
│   └── fork/            # This fork's own migrations: separate track, own counter (fork_schema_version), run after upstream's
├── models.py            # Pydantic request/response models and typed write contracts (for example ContactUpsert)
├── version_info.py      # Unified version/build metadata resolution for debug + startup surfaces
├── repository/          # Data access layer (contacts, channels, messages, raw_packets, settings, fanout, push_subscriptions, telemetry_history)
├── services/            # Shared orchestration/domain services
│   ├── messages.py              # Shared message creation, dedup, ACK application
│   ├── filter_explain.py        # Read-only re-run of the channel spam filters on a stored message (API + scripts/explain_geofence.py)
│   ├── message_send.py          # Direct send, channel send, resend workflows
│   ├── dm_ingest.py             # Shared direct-message ingest / dedup seam for packet + fallback paths
│   ├── dm_ack_apply.py          # Shared DM ACK application over pending/buffered ACK state
│   ├── dm_ack_tracker.py        # Pending DM ACK state
│   ├── contact_reconciliation.py # Prefix-claim, sender-key backfill, name-history wiring
│   ├── flood_scope.py           # Firmware-version-aware flood-scope set/clear command seam
│   ├── server_passwords.py      # Saved repeater/room passwords, encrypted with a key derived from the radio's private key
│   ├── repeater_lan.py          # Repeater CLI over the LAN via the firmware web config portal (opt-in per repeater; LoRa fallback)
│   ├── repeater_filter.py       # Read-only `filter` CLI command sets + reply parsing for the repeater Packet Filter pane (DMC firmware)
│   ├── radio_lifecycle.py       # Post-connect setup and reconnect/setup helpers
│   ├── radio_cli.py             # CLI commands on the connected radio; must not log command or reply text
│   ├── radio_commands.py        # Radio config/private-key command workflows
│   ├── radio_stats.py           # In-memory local radio stats sampling and noise-floor history
│   └── radio_runtime.py         # Router/dependency seam over the global RadioManager
├── radio.py             # RadioManager transport/session state + lock management
├── radio_sync.py        # Polling, sync, periodic advertisement loop
├── decoder.py           # Packet parsing/decryption
├── packet_processor.py  # Raw packet pipeline, dedup, path handling
├── event_handlers.py    # MeshCore event subscriptions and ACK tracking
├── events.py            # Typed WS event payload serialization
├── websocket.py         # WS manager + broadcast helpers
├── security.py          # Optional app-wide auth for HTTP + WS: Basic auth, or session login (MESHCORE_AUTH_MODE=session)
├── push/                # Web Push notification subsystem
│   ├── vapid.py                 # VAPID key generation, storage, caching
│   ├── send.py                  # pywebpush wrapper (async via thread executor)
│   └── manager.py               # Push dispatch: filter, build payload, concurrent send
├── fanout/              # Fanout bus: MQTT, bots, webhooks, Apprise, Pushbullet, Pushover, SQS (see fanout/AGENTS_fanout.md)
├── telemetry_interval.py # Shared telemetry interval math for tracked-repeater scheduler
├── path_utils.py        # Path hex rendering and hop-width helpers
├── region_scope.py      # Normalize/validate regional flood-scope values
├── region_resolver.py   # Recompute transport codes per known region to name a packet's region
├── keystore.py          # Ephemeral private/public key storage for DM decryption
├── frontend_static.py   # Mount/serve built frontend (production)
└── routers/
    ├── auth.py             # Session login: login/logout/status, active sessions
    ├── health.py
    ├── debug.py
    ├── radio.py
    ├── contacts.py
    ├── channels.py
    ├── messages.py
    ├── packets.py
    ├── read_state.py
    ├── rooms.py
    ├── server_control.py   # Shared helpers for repeater/room CLI flows (not an APIRouter)
    ├── settings.py
    ├── fanout.py
    ├── repeaters.py
    ├── statistics.py
    ├── push.py
    └── ws.py
```

## Core Runtime Flows

### Incoming data

1. Radio emits events.
2. `on_rx_log_data` stores raw packet and tries decrypt/pipeline handling.
3. Shared message-domain services create/update `messages` and shape WS payloads.
4. Direct-message storage is centralized in `services/dm_ingest.py`; packet-processor DMs and `CONTACT_MSG_RECV` fallback events both route through that seam.

### Outgoing messages

1. Send endpoints in `routers/messages.py` validate requests and delegate to `services/message_send.py`.
2. Service-layer send workflows call MeshCore commands, persist outgoing messages, and wire ACK tracking.
3. Endpoint broadcasts WS `message` event so all live clients update.
4. ACK/repeat updates arrive later as `message_acked` events.
5. Channel resend (`POST /messages/channel/{id}/resend`) strips the sender name prefix by exact match against the current radio name. This assumes the radio name hasn't changed between the original send and the resend. Name changes require an explicit radio config update and are rare, but the `new_timestamp=true` resend path has no time window, so a mismatch is possible if the name was changed between the original send and a later resend.

### Connection lifecycle

- `RadioManager.start_connection_monitor()` checks health every 5s.
- `RadioManager.post_connect_setup()` delegates to `services/radio_lifecycle.py`.
- Routers, startup/lifespan code, fanout helpers, and `radio_sync.py` should reach radio state through `services/radio_runtime.py`, not by importing `app.radio.radio_manager` directly.
- Shared reconnect/setup helpers in `services/radio_lifecycle.py` are used by startup, the monitor, and manual reconnect/reboot flows before broadcasting healthy state.
- Setup still includes handler registration, key export, time sync, contact/channel sync, and advertisement tasks. The message-poll task always starts: by default it runs as a low-frequency hourly audit, and `MESHCORE_ENABLE_MESSAGE_POLL_FALLBACK=true` switches it to aggressive 10-second polling. That audit checks both missed-radio-message drift and channel-slot cache drift; cache mismatches are logged, toasted, the send-slot cache is reset, and the slots are read and loaded again.
- Post-connect setup is timeout-bounded. If initial radio offload/setup hangs too long, the backend logs the failure and broadcasts an `error` toast telling the operator to reboot the radio and restart the server.

## Important Behaviors

### Multibyte routing

- Packet `path_len` values are hop counts, not byte counts.
- Hop width comes from the packet or radio `path_hash_mode`: `0` = 1-byte, `1` = 2-byte, `2` = 3-byte.
- Channel slot count comes from firmware-reported `DEVICE_INFO.max_channels`; do not hardcode `40` when scanning/offloading channel slots.
- Firmware leaves raw packets over 173 bytes out of `LOG_RX_DATA`, so long channel messages (about 140+ bytes of `Sender: text`, depending on path length) arrive only through the radio's message queue, and only for channels the radio holds a key for. `load_channels_into_slots()` therefore keeps the slots full after connect: favorites first, then unmuted, then most recently active. `store_queued_channel_message()` stores a queued copy only if the RX-log copy did not arrive.
- Queued channel messages carry a slot number, not a key. Before a slot is given to another channel, call `drain_pending_messages()`, or a queued message is filed under the wrong channel. The meshcore library reconnects by itself without a new setup, so `resync_channel_slots()` reads the slots again after each such reconnect.
- Queued messages from the startup backlog, or older than 10 minutes, are stored but not sent to fanout, bots, or push.
- Channel sends use a session-local LRU slot cache that is seeded from the slots found and loaded at connect. Repeated sends to the same channel reuse the loaded slot; new channels fill free slots up to the discovered channel capacity, then evict the least recently used cached channel.
- TCP radios do not trust cached slot contents. Slots are tracked, but channel sends still force `set_channel(...)` before every send, and queued messages are stored only after the slot's key is confirmed, because this backend does not have exclusive device access.
- `MESHCORE_FORCE_CHANNEL_SLOT_RECONFIGURE=true` disables slot reuse on all transports and forces the old always-`set_channel(...)` behavior before every channel send.
- Contacts persist canonical direct-route fields (`direct_path`, `direct_path_len`, `direct_path_hash_mode`) so contact sync and outbound DM routing reuse the exact stored hop width instead of inferring from path bytes.
- Direct-route sources are limited to radio contact sync (`out_path`) and PATH/path-discovery updates. This mirrors firmware `onContactPathRecv(...)`, which replaces `ContactInfo.out_path` when a new returned path is heard.
- `route_override_path`, `route_override_len`, and `route_override_hash_mode` take precedence over the learned direct route for radio-bound sends.
- Advertisement paths are stored only in `contact_advert_paths` for analytics/visualization. They are not part of `Contact.to_radio_dict()` or DM route selection.
- `contact_advert_paths` identity is `(public_key, path_hex, path_len)` because the same hex bytes can represent different routes at different hop widths.

### Read/unread state

- Server is source of truth (`contacts.last_read_at`, `channels.last_read_at`).
- `GET /api/read-state/unreads` returns counts, mention flags, `last_message_times`, `last_read_ats`, and `first_unread_ids`.
- `first_unread_ids` maps stateKey -> id of the oldest unread message, so the client can anchor the unread divider (and jump to it) without paging back through history. It is computed per conversation as a correlated `ORDER BY received_at, id LIMIT 1` subquery inside the unread-count queries (one seek on `idx_messages_unread_covering`) — deliberately not `MIN(received_at)` with a bare id, because sender timestamps are whole seconds and same-second ties are routine, and not `MIN(id)`, because historical decryption inserts old messages with new ids.

### DM ingest + ACKs

- `services/dm_ingest.py` is the one place that should decide fallback-context resolution, DM dedup/reconciliation, and packet-linked vs. content-based storage behavior.
- `CONTACT_MSG_RECV` is a fallback path, not a parallel source of truth. If you change DM storage behavior, trace both `event_handlers.py` and `packet_processor.py`.
- DM ACK tracking is an in-memory pending/buffered map in `services/dm_ack_tracker.py`, with periodic expiry from `radio_sync.py`.
- Outgoing DMs send once inline, store/broadcast immediately after the first successful `MSG_SENT`, then may retry up to 2 more times in the background only when the initial `MSG_SENT` result includes an expected ACK code and the message remains unacked.
- DM retry timing follows the firmware-provided `suggested_timeout` from `PACKET_MSG_SENT`; do not replace it with a fixed app timeout unless you intentionally want more aggressive duplicate-prone retries.
- Server (repeater/room) login waits follow the same `suggested_timeout` (÷800, matching `send_login_sync`) on a 10s floor. Multi-hop and flood login replies routinely outlast a 5s wait, which made working logins report `timeout`.
- Direct-message send behavior is intended to emulate `meshcore_py.commands.send_msg_with_retry(...)` when the radio provides an expected ACK code: stage the effective contact route on the radio, send, wait for ACK, and on the final retry force flood via `reset_path(...)`.
- Non-final DM attempts use the contact's effective route (`override > direct > flood`). The final retry is intentionally sent as flood even when a routing override exists.
- DM ACK state is terminal on first ACK. Retry attempts may register multiple expected ACK codes for the same message, but sibling pending codes are cleared once one ACK wins so a DM should not accrue multiple delivery confirmations from retries.
- ACKs are delivery state, not routing state. Bundled ACKs inside PATH packets still satisfy pending DM sends, but ACK history does not feed contact route learning.
- DM ACKs are matched from two independent radio emissions, so confirmation does not depend on the radio surfacing a host control frame: (1) the `EventType.ACK`/`SEND_CONFIRMED` host frame via `event_handlers.on_ack`, and (2) the raw RF packet itself via `packet_processor.process_raw_packet`. The packet processor extracts ACK codes both from PATH-return packets (flood replies, ACK embedded in `extra`) and from standalone `PayloadType.ACK` packets (direct replies, 4-byte cleartext payload), feeding both into `apply_dm_ack_code`. This matters for companion firmwares (e.g. pyMC over TCP) that do not reliably emit a separate host ACK frame for direct-routed replies.

### Server login route escalation

`prepare_authenticated_contact_connection` (`routers/server_control.py`, shared by repeater and room login) sends one login over the contact's effective route. If that draws **no reply at all**, it calls `reset_path(...)` and retries exactly once as flood.

This is intentionally *more* than the reference implementations do — do not "correct" it back to single-shot:
- Firmware `BaseChatMesh::sendLogin` picks flood only when `out_path_len == OUT_PATH_UNKNOWN` and never retries; `CMD_SEND_LOGIN` calls it once.
- `meshcore_py` has `send_msg_with_retry` (with `flood_after` + `reset_path`) but no login equivalent — `send_login`/`send_login_sync` are single-shot.
- Firmware only clears a stale path when the *host* asks (`CMD_RESET_PATH`); client-side path learning is otherwise passive via `onContactPathRecv`.

Escalating is still correct because the **server** side treats an inbound flood as its cue to relearn the return path (`simple_repeater`/`simple_room_server`: `if (is_flood) client->out_path_len = OUT_PATH_UNKNOWN`). A flood login is therefore what repairs a broken route in both directions, and login gates the whole repeater dashboard.

Escalation is bounded to one extra attempt and only fires when:
- the first attempt **timed out**. `LOGIN_FAILED` means the server heard us and refused, so the route is fine and retrying only hammers it with bad credentials; a send error is a local radio problem a different route will not fix.
- the contact was **not already on flood** (`effective_route_source != "flood"`), since the retry would otherwise be byte-identical.

The retry deliberately does not re-run `_ensure_on_radio` — re-adding the contact would restore the route just cleared. `reset_path` clears the route on the radio only; the stored contact route is untouched, so the next `add_contact` re-stages it. That mirrors the DM retry and keeps one bad login from discarding a route that may be fine.

### Echo/repeat dedup

- Channel message uniqueness (`idx_messages_dedup_null_safe`): `(type, conversation_key, text, COALESCE(sender_timestamp, 0))` where `type = 'CHAN'`.
- Incoming PRIV message uniqueness (`idx_messages_incoming_priv_dedup`): `(type, conversation_key, text, COALESCE(sender_timestamp, 0), COALESCE(sender_key, ''))` where `type = 'PRIV' AND outgoing = 0` — `sender_key` was added in migration 056 to distinguish room-server posts from different senders in the same second.
- Duplicate insert is treated as an echo/repeat: the new path (if any) is appended, and the ACK count is incremented only for outgoing channel messages. Incoming direct messages with the same dedup identity also collapse onto one stored row, with later observations merging path data instead of creating a second DM.

### Region scope decoding (transport codes)

- `ROUTE_TYPE_TRANSPORT_FLOOD`/`ROUTE_TYPE_TRANSPORT_DIRECT` packets carry a 4-byte transport-code block; `parse_packet_envelope` exposes it as `transport_codes = (code_1, code_2)` (little-endian uint16s; `code_2` is reserved/0).
- `code_1` is a keyed MAC over the payload, not a stable per-region id: `code = HMAC-SHA256(SHA256("#" + region_name)[:16], payload_type || payload)[:2]` (firmware `TransportKeyStore.cpp`; reserved values `0x0000`/`0xFFFF` are nudged to `0x0001`/`0xFFFE`). There is **no** reverse lookup table — to name a packet's region you recompute the code per candidate region and check for a match (`app/region_resolver.py`).
- Candidate region names come from `app_settings.known_regions` (user-editable, seeded by migration 063 from `flood_scope` + channel `flood_scope_override`).
- Outbound scope is tri-state per conversation (`channels.flood_scope_override`, `contacts.flood_scope_override`): NULL inherits the global `flood_scope`, `*` forces unscoped/plain flood, and `#Region` scopes the send. `parse_override_input`/`resolve_override_scope` in `region_scope.py` are the single decision point; `temporary_flood_scope` in `services/flood_scope.py` applies and restores it around a send. A contact override only reaches the mesh on flood-routed DMs — a direct send over a known path carries no transport code.
- Channel messages persist `messages.transport_code` (uint16, NULL = unscoped plain flood) and `messages.region` (resolved name, NULL = scoped but no list match) at ingest, so the chat region badge survives raw-packet purge. The packet inspector (`GET /packets/{id}` and the `raw_packet` WS broadcast) resolves region on the fly against the current list since it still holds the raw payload.

### Region-scope adoption stats (`region_scope_24h`)

`GET /statistics` reports regional flood-scope uptake as two views with different denominators that intentionally will not agree:

- **Traffic** (`bucket_region_scope` in `path_utils.py`) counts flood-routed (`route_type` 0/1) GroupText packets across all channels, including undecryptable ones. Zero-hop/direct sends are excluded because firmware reaches them through the non-transport `sendZeroHop`/`sendDirect` overloads and they can never carry transport codes.
- **Senders** (`StatisticsRepository._region_scope_senders_24h`) counts distinct senders with at least one scoped message. Attribution requires decryption, so it only covers channels we hold keys for — narrower, but self-validating (a decrypted packet is provably not a corrupt capture) and immune to one chatty node skewing the result. Identity is `sender_key` falling back to `sender_name`; scoping reads `messages.transport_code`, falling back to the linked raw packet for rows stored before region tagging existed.

`false_positive_floor` exists because corrupt RF captures land in `raw_packets` with effectively random headers and a share of them claim `TRANSPORT_FLOOD`. That garbage spreads near-uniformly across payload-type buckets, so it is measured directly from payload types the protocol does not define (`0x0C`/`0x0D`/`0x0E`) and averaged per bucket. **A `scoped_messages` count at or below the floor is not evidence of adoption**; surface the two together and never show the percentage alone. Do not "fix" the floor by removing it — without it the metric reads several times higher than reality.

Both traffic buckets come from one 24h raw-packet scan (`_packet_shape_24h`) shared with `path_hash_width_24h`, so adding region stats costs no extra query or parse pass.

### Raw packet dedup policy

- Raw packet storage deduplicates by payload hash (`RawPacketRepository.create`), excluding routing/path bytes.
- Stored packet `id` is therefore a payload identity, not a per-arrival identity.
- Realtime raw-packet WS broadcasts include `observation_id` (unique per RF arrival) in addition to `id`.
- Frontend packet-feed features should key/dedupe by `observation_id`; use `id` only as the storage reference.
- Message-layer repeat handling (`_handle_duplicate_message` + `MessageRepository.add_path`) is separate from raw-packet storage dedup.

### Contact sync throttle

- `ensure_contact_on_radio()` sets `_last_contact_sync = now` before the sync completes.
- This is intentional: if sync fails, the next attempt is still throttled to prevent a retry-storm against a flaky radio. Contacts will resync on the next scheduled cycle or on reconnect.

### Periodic advertisement

- Controlled by `app_settings.advert_interval` (seconds).
- `0` means disabled.
- Last send time tracked in `app_settings.last_advert_time`.

### Repeater CLI over the LAN

`services/repeater_lan.py`. With a session open for a repeater, `batch_cli_fetch` and `send_contact_cli_command` send the commands as one `POST /api/cli` to the repeater's web config portal (chunks of 24, results polled from `/api/cli/result`) instead of one LoRa round trip each. `None` from `run_commands` means LoRa: no session, a command the portal refuses (`clock sync`, `get acl`, `log`, `start ota`, start/stop webconfig), or a failure, which also drops the session (and stops a portal RemoteTerm started). Console commands that free the portal (`start ota` needs port 80; `stop webconfig`) first close the session (`release_for_command`). For `start ota` the portal is always stopped over LoRa and the command is sent only once `/api/status` stops answering (5 s max); otherwise the console gets a "(RemoteTerm: …)" note instead. So the dashboard is on LoRa until the user connects again. The portal allows one login at a time, so a 401 triggers one re-login; 409 (another batch running) is retried three times. Plain HTTP: only private addresses, and the password is only sent after `/api/status` matched the repeater's key. Binary requests (neighbors, ACL, LPP) always use LoRa; status has the `stats-*` LAN path above.

### Fanout bus

- All external integrations (MQTT, bots, webhooks, Apprise, Pushbullet, Pushover, SQS) are managed through the fanout bus (`app/fanout/`).
- Configs stored in `fanout_configs` table, managed via `GET/POST/PATCH/DELETE /api/fanout`.
- `broadcast_event()` in `websocket.py` dispatches to the fanout manager for `message`, `raw_packet`, and `contact` events.
- `on_message` and `on_raw` are scope-gated. `on_contact`, `on_telemetry`, and `on_health` are dispatched to all modules unconditionally (modules filter internally).
- Repeater telemetry broadcasts are emitted after `RepeaterTelemetryRepository.record()` in both `radio_sync.py` (auto-collect) and `routers/repeaters.py` (manual fetch). Contact LPP telemetry is similarly recorded to `ContactTelemetryRepository` and dispatched to fanout.
- The telemetry collection loop in `radio_sync.py` is unified: it iterates over both `tracked_telemetry_repeaters` and `tracked_telemetry_contacts`, dispatching to `_collect_repeater_telemetry` (type 2) or `_collect_contact_telemetry` (others). The daily check ceiling uses the combined count.
- The 60-second radio stats sampling loop in `radio_stats.py` dispatches an enriched health snapshot (radio identity + full stats) to all fanout modules after each sample.
- Community MQTT publishes raw packets only, but its derived `path` field for direct packets is emitted as comma-separated hop identifiers, not flat path bytes.
- The Home Assistant MQTT module (`fanout/mqtt_ha.py`) can also expose `tracked_channels` (32-hex keys): per channel an HA device with message counts, replay/geofence-hidden counts and their sum `hidden_*` (totals with `state_class: total_increasing`, plus last-hour values) on `{prefix}/ch_<key12>/stats`, published at most once a minute from the health tick.
- HA entities survive restarts and settings reloads: `MqttHaModule.stop()` only marks them unavailable (retained `offline` on `{prefix}/remoteterm_<config id>/availability`, also set as the MQTT last will; `online` on connect; every discovery config carries `availability_topic`). Entities are removed only by `retire()`, which `FanoutManager.remove_config` calls when an integration is deleted or disabled (not on reload, timeout restart or shutdown). Published discovery topics are remembered per config id across instances, so a reload still clears configs it no longer generates.
- See `app/fanout/AGENTS_fanout.md` for full architecture details and event payload shapes.

### Web Push notifications

Web Push is a standalone subsystem in `app/push/`, separate from the fanout module system. It sends browser push notifications for incoming messages even when the tab is closed.

- **Not a fanout module** — Web Push manages per-browser subscriptions (N browsers, each with its own endpoint and delivery state), unlike fanout which is one-config-to-one-destination.
- **VAPID keys**: auto-generated P-256 key pair on first startup, stored in `app_settings.vapid_private_key` / `vapid_public_key`. Cached in-module by `app/push/vapid.py`.
- **VAPID subject**: the JWT `sub` claim comes from `get_vapid_claims()` in `app/push/vapid.py`, configurable via `MESHCORE_VAPID_SUBJECT` (default `mailto:noreply@meshcore.local`). Apple's APNs rejects `.local` subjects with `403 BadJwtToken`, so iOS/Safari deployments must set a real `mailto:`/`https:` contact.
- **Dispatch**: `broadcast_event()` in `websocket.py` fires `push_manager.dispatch_message(data)` alongside fanout for `message` events. The manager checks the global `app_settings.push_conversations` list, then sends to all currently registered subscriptions via `pywebpush` (run in a thread executor).
- **Stale cleanup**: HTTP 404/410 from the push service triggers immediate subscription deletion.
- **Subscriptions stored** in `push_subscriptions` table with `UNIQUE(endpoint)` for upsert semantics.
- Requires HTTPS (self-signed OK) and outbound internet to reach browser push services.

## API Surface (all under `/api`)

### Auth (session login, `MESHCORE_AUTH_MODE=session`)
- `POST /auth/login` — `{username, password}`; sets the `remoteterm_session` cookie (HttpOnly, SameSite=Strict, Secure over HTTPS incl. `X-Forwarded-Proto`, Max-Age = session days). 401 on wrong credentials; 429 with `Retry-After` after 5 failures from one address in 15 min. 404 when session login is off
- `POST /auth/logout` — ends this browser's session, clears the cookie
- `GET /auth/status` — `{mode: none|basic|session, authenticated, username, session_days}`; the frontend's `AuthGate` uses it to choose between login page and app
- `GET /auth/sessions` — active sessions (`id`, `created_at`, `last_seen_at`, `expires_at`, `user_agent`, `ip`, `current`)
- `DELETE /auth/sessions/{id}` — log out one session
- `POST /auth/sessions/revoke-others` — log out all sessions except the current one

In session mode the middleware lets through the page shell (everything outside `/api`, except `/docs` and `/openapi.json`) and `/api/auth/login|status|logout`; everything else, the WebSocket included, needs a valid session cookie or a correct Basic Authorization header (for scripts). Its 401 (`{"detail": "Not logged in"}`) has no `WWW-Authenticate`, so browsers don't show their dialog. Sessions slide: use extends `expires_at` (written at most once a minute per session).

### Health
- `GET /health`

### Debug
- `GET /debug` — support snapshot with recent logs, live radio probe, slot/contact audits, and version/git info

### Radio
- `GET /radio/config` — includes `path_hash_mode`, `path_hash_mode_supported`, advert-location on/off, and `multi_acks_enabled`
- `PATCH /radio/config` — may update `path_hash_mode` (`0..2`) when firmware supports it, and `multi_acks_enabled`
- `GET /radio/private-key` — export in-memory private key as hex (requires `MESHCORE_ENABLE_LOCAL_PRIVATE_KEY_EXPORT=true`)
- `PUT /radio/private-key`
- `POST /radio/advertise` — manual advert send; request body may set `mode` to `flood` or `zero_hop` (defaults to `flood`)
- `POST /radio/discover` — short mesh discovery sweep for nearby repeaters/sensors
- `POST /radio/discover-regions` — sweep nearby repeaters via the guest anon regions request; aggregates flood-allowed region names into a deduped union for merging into `known_regions` (direct-routed, so only in-range repeaters answer; optional `public_keys`, else recent repeaters)
- `POST /radio/trace` — send a multi-hop trace loop through known repeaters and back to the local radio
- `POST /radio/disconnect`
- `POST /radio/command` — run a CLI command on the connected radio (companion firmware 1.18+)
- `POST /radio/reboot`
- `POST /radio/reconnect`

### Contacts
- `GET /contacts`
- `GET /contacts/analytics` — unified keyed-or-name analytics payload
- `GET /contacts/repeaters/advert-paths` — recent advert paths for all contacts
- `POST /contacts`
- `POST /contacts/bulk-delete`
- `DELETE /contacts/{public_key}`
- `POST /contacts/{public_key}/mark-read`
- `POST /contacts/{public_key}/command`
- `POST /contacts/{public_key}/routing-override`
- `POST /contacts/{public_key}/flood-scope-override` — per-contact regional override for flood-routed DMs (same tri-state as the channel endpoint)
- `POST /contacts/{public_key}/trace`
- `POST /contacts/{public_key}/path-discovery` — discover forward/return paths, persist the learned direct route, and sync it back to the radio best-effort
- `POST /contacts/{public_key}/repeater/login` — one attempt on the effective route, then one flood retry on timeout. Body: `password`, `use_saved_password` (use the saved password when `password` is empty; 409 if none or undecryptable), `remember_password` (typed password: true saves it after a confirmed login, false forgets the saved one, null leaves it). Response adds `password_saved` / `password_note`.
- `GET /contacts/{public_key}/server-password` — `{saved, usable, detail}` for a repeater/room server; never the password
- `DELETE /contacts/{public_key}/server-password` — forget the saved password
- `GET /contacts/{public_key}/repeater/lan` — LAN access switch + session (`enabled`, `connected`, `ip`, `medium`, `started_by_us`, `detail`)
- `PUT /contacts/{public_key}/repeater/lan` — `{enabled}`; off (the default) also closes the session
- `POST /contacts/{public_key}/repeater/lan/connect` — over LoRa `get link.status`; if the portal does not already answer on that IP, `start webconfig` over LoRa (retried once after 3 s on `still stopping`); then `GET http://<ip>/api/status` must show this repeater's `node_id` before `POST /api/login` with the admin password (the last confirmed login's, in memory, or the saved one). Failure is `connected: false` + `detail`, not an HTTP error; 409 while switched off
- `POST /contacts/{public_key}/repeater/lan/disconnect` — portal logout, then `stop webconfig` over LoRa (also when the portal was already running). Sessions also close after 20 min unused
- `POST /contacts/{public_key}/repeater/status` — with a LAN session from `stats-core` / `stats-radio` / `stats-packets` (`parse_lan_status`; `flood_dups`/`direct_dups` None, no LPP sensors); otherwise, or on any parse failure, the binary request over LoRa. Recorded and sent to fanout the same way
- `POST /contacts/{public_key}/repeater/lpp-telemetry` — over LoRa; the scalar sensors also go to fanout as an LPP-only telemetry broadcast (not recorded). The HA module's value templates skip a missing key, so such partial messages (and LAN status without LPP) leave the other entities alone; discovery takes LPP sensors from `get_latest_with_lpp` when the newest snapshot has none (fork §31)
- `POST /contacts/{public_key}/repeater/neighbors`
- `POST /contacts/{public_key}/repeater/acl`
- `POST /contacts/{public_key}/repeater/node-info`
- `POST /contacts/{public_key}/repeater/radio-settings` — includes `lna` from `get radio.fem.rxgain` (`on`/`off`; None for `Error: unsupported`, `Unknown command` or no reply)
- `POST /contacts/{public_key}/repeater/regions` — CLI region hierarchy, falling back to the guest anon flood-allowed names (`source`: `cli` or `anon`)
- `POST /contacts/{public_key}/repeater/advert-intervals`
- `POST /contacts/{public_key}/repeater/filter` — packet filter of a DutchMeshCore (DMC) repeater: sends `filter` first and only on a DMC-style reply the rest of the basic set (`filter stats air`, `filter stats hops`, `filter geo`, `filter geo jump`, `filter stats loop`, `filter stats forged`, `filter stats air gate`, `filter geo run`, `filter stats path`); parsed into `supported`, `enabled`, `dry_run`, `totals`, `saved_airtime_ms`, hop drops, the fork-only `geo` and `loop`, plus `raw` replies and `truncated` commands. `geo` exists only on the meshdevelop fork (`Filter: command error` elsewhere → `fork_available: false`). `loop` comes from `filter stats loop`, independent of `fork_available`: DMC has its own loop check since 18 Dec 2026 (`Filter: loop check on[, no loops dropped]`, or `Loop check on: dropped N` + `  Types: 05:40, 04:15`), and the fork used DMC's since `217acca`; the fork's older `Loop stats: on, dropped N, top 05:9` is still parsed. No loop check (a command error, or the `filter stats` help text on older DMC) → `loop` None. Not `filter loop`: DMC's reply to it has no count. Also `filter stats forged` → `forged` (made-up hops rule; `dropped` = channel messages, plus `dm_enabled` / `dm_dropped` from DMC's second line `Direct messages: on, dropped N`, None on older firmware) and `filter stats air gate` → `air_gate` (airtime gate), both DMC since 25/26 Dec 2026 and None on firmware without them. `geo.prefix_list` is true on builds without the full list (`Geo: on prefix list, list 40, …`: nRF52, ESP32 without Wi-Fi), where `list_size` counts prefixes. `filter geo jump` → `geo_jump` (fork from v1.19.0.11; its count is part of `geo.dropped`; None without the rule). `filter geo run` → `geo_run` (spam run block, fork after v1.19.0.11: state off/idle/inactive/active + minutes, fast/slow triggers (None = off, `now_capped` for `100+`), dropped (not part of the geofence's), runs, channels (`channels_cut` for a trailing ` +`)). `filter stats path` → `path_block` (DMC blocked path prefixes, `C337: 412, 8BF0: 88`; None for `None`). Command sets are fixed in `services/repeater_filter.py`; never commands that change settings or counters
- `POST /contacts/{public_key}/repeater/filter-details` — on demand: `filter hash`, `filter hops`, `filter stats hash`, `filter rate`, `filter stats rate`, `filter stats geo`, `filter geo channel`, `filter geo list`, `filter air` (→ `air_neighbours`, busiest first) (the loop types arrive in the basic set's `loop.top_types`). With a LAN session it also reads `forged_list` (`filter forged list`, every page, LAN only: a LAN failure stops it rather than paging over LoRa)
- `POST /contacts/{public_key}/repeater/filter-forged-list` — the whole made-up hops list on request, page by page (`filter forged list [from]`, next start from the `more: <n>` at the end of a reply, 12 pages max): over the LAN when connected, otherwise LoRa
- `POST /contacts/{public_key}/repeater/owner-info`
- `GET /contacts/{public_key}/repeater/telemetry-history` — stored telemetry history for a repeater (read-only, no radio access)
- `POST /contacts/{public_key}/telemetry` — on-demand CayenneLPP telemetry from any contact (persists in `contact_telemetry_history`)
- `GET /contacts/{public_key}/telemetry-history` — stored LPP telemetry history for a contact (read-only)
- `POST /contacts/{public_key}/room/login` — one attempt on the effective route, then one flood retry on timeout; same password fields as the repeater login
- `POST /contacts/{public_key}/room/status`
- `POST /contacts/{public_key}/room/lpp-telemetry`
- `POST /contacts/{public_key}/room/acl`

### Channels
- `GET /channels`
- `GET /channels/{key}/detail` — includes `filtered_counts` (replay / geofence / age / malformed / one_byte / repeated_hop: messages hidden by those filters, one row per distinct message in `channel_filtered_messages`)
- `POST /channels`
- `POST /channels/bulk-hashtag`
- `DELETE /channels/{key}`
- `POST /channels/{key}/flood-scope-override`
- `POST /channels/{key}/path-hash-mode-override`
- `POST /channels/{key}/filters` — per-channel spam filters: `geofence` (bool), `replay_hours`, `age_minutes` (null = global default, 0 = off, N = custom), `malformed`, `one_byte`, `repeated_hop` (null = global, false/true); also `log_repeats` (log every arrival; null = global; unchanged when not sent)
- `POST /channels/{key}/mark-read`

### Messages
- `GET /messages` — list with filters; supports `q` (full-text search), `mentions=true` (incoming messages containing `@[radio name]`, for the Mentions pane), `after`/`after_id` (forward cursor, ascending; either works alone: `after_id` alone is a plain id cursor)
- `GET /messages/around/{message_id}` — context messages around a target (for jump-to-message navigation)
- `GET /messages/{message_id}/filter-explain` — how the channel spam filters judge a stored channel message, re-run with the current settings and repeater locations (summary, basic filter checks, replay, exemptions, per-route geofence hops/votes); read-only, 404 for unknown or non-channel messages. Basic filter rules live in `basic_filter_checks` (`services/channel_filters.py`), shared with ingest.
- `POST /messages/direct`
- `POST /messages/channel`
  - Both return 422 for text the firmware would refuse or truncate: over 156 UTF-8 bytes for DMs, or 156 minus `len(radio name) + 2` for channels (`max_text_bytes` in `services/message_send.py`, matching the frontend composer).
- `POST /messages/channel/{message_id}/resend`

### Packets
- `GET /packets/undecrypted/count`
- `POST /packets/region-backfill` — re-resolve region scope for stored channel messages that still have a retained raw packet (region is otherwise only tagged at ingest); returns `{scanned, scoped, named}`
- `GET /packets?since=&until=&limit=&before_timestamp=&before_id=` — stored packets in a time range, newest first; keyset-paginated, `limit` capped at 1000, no message text
- `GET /packets/{packet_id}` — fetch one stored raw packet by row ID for on-demand inspection
- `POST /packets/decrypt/historical`
- `POST /packets/maintenance`

### Read state
- `GET /read-state/unreads` — counts, mention flags, `last_message_times`, `last_read_ats`, and `first_unread_ids`
- `POST /read-state/mark-all-read`

### Settings
- `GET /settings`
- `PATCH /settings`
- `POST /settings/favorites/toggle`
- `POST /settings/blocked-keys/toggle`
- `POST /settings/blocked-names/toggle`
- `POST /settings/tracked-telemetry/toggle`
- `GET /settings/tracked-telemetry/schedule` — current telemetry scheduling derivation, interval options, and next-run-at timestamp
- `GET /settings/tracked-telemetry/latest` — newest stored telemetry snapshot per tracked repeater, keyed by public key (sidebar power/temperature display)
- `POST /settings/tracked-telemetry-contacts/toggle` — toggle tracked LPP telemetry for any contact (max 8)
- `GET /settings/tracked-telemetry-contacts/schedule` — contact telemetry scheduling (shared ceiling with repeaters)
- `POST /settings/muted-channels/toggle`
- `GET /settings/spam-run` — spam run block state (`enabled`, `active`, `since`, `fast_now`, `slow_now`, `runs`, `dropped`); in memory, resets on restart
- `POST /settings/map-import` — fetch repeater locations from the MeshCore map now (400 without a geofence centre, 502 when the map API fails)
- `GET /settings/map-import/locations` — imported map repeater locations (empty while the import is off); the frontend route map merges them into hop resolution (`mergeImportedRepeaterLocations`)

### Fanout
- `GET /fanout` — list all fanout configs
- `POST /fanout` — create new fanout config
- `PATCH /fanout/{id}` — update fanout config (triggers module reload)
- `DELETE /fanout/{id}` — delete fanout config (stops module)
- `POST /fanout/bots/disable-until-restart` — stop bot modules and keep bots disabled until restart

### Statistics
- `GET /statistics` — aggregated mesh network stats (entity counts, message/packet splits, activity windows, busiest channels, `region_scope_24h` regional adoption)

### Push
- `GET /push/vapid-public-key` — VAPID public key for browser `PushManager.subscribe()`
- `POST /push/subscribe` — register/upsert push subscription (keyed by endpoint URL)
- `GET /push/subscriptions` — list all push subscriptions
- `PATCH /push/subscriptions/{id}` — update label or filter preferences
- `DELETE /push/subscriptions/{id}` — delete subscription
- `POST /push/subscriptions/{id}/test` — send test notification
- `GET /push/conversations` — global list of push-enabled conversation state keys
- `POST /push/conversations/toggle` — add or remove a conversation from the global push list

### WebSocket
- `WS /ws`

## WebSocket Events

- `health` — radio connection status (broadcast on change, personal on connect)
- `contact` — single contact upsert (from advertisements and radio sync)
- `contact_resolved` — prefix contact reconciled to a full contact row (payload: `{ previous_public_key, contact }`)
- `message` — new message (channel or DM, from packet processor or send endpoints)
- `message_acked` — ACK/echo update for existing message (ack count + paths)
- `raw_packet` — every incoming RF packet (for real-time packet feed UI). `filtered_reason` (malformed / one_byte / repeated_hop / age / replay / geofence) is set when a channel filter hid the decrypted message: `services/messages.py` notes it in the `channel_filter_reason` ContextVar at each drop, and `_process_group_text` resets it before storing and reads it after. Live broadcasts only; not stored.
- `contact_deleted` — contact removed from database (payload: `{ public_key }`)
- `channel` — single channel upsert/update (payload: full `Channel`)
- `channel_deleted` — channel removed from database (payload: `{ key }`)
- `error` — toast notification (reconnect failure, missing private key, stuck radio startup, etc.)
- `success` — toast notification (historical decrypt complete, etc.)

Backend WS sends go through typed serialization in `events.py`. Initial WS connect sends `health` only. Contacts/channels are loaded by REST.
Client sends `"ping"` text; server replies `{"type":"pong"}`.

## Data Model Notes

Main tables:
- `contacts` (includes `first_seen` for contact age tracking and `direct_path_hash_mode` / `route_override_*` for DM routing)
- `channels`
  Includes optional `flood_scope_override` for channel-specific regional sends and optional `path_hash_mode_override` for per-channel path hop width.
  Also per-channel spam filter overrides (`filter_geofence`, `filter_replay_hours`, `filter_age_minutes`, `filter_malformed`), resolved against the global settings in `services/channel_filters.py`.
- `messages` (includes `sender_name`, `sender_key` for per-contact channel message attribution)
- `raw_packets`
- `contact_advert_paths` (recent unique advertisement paths per contact, keyed by contact + path bytes + hop count)
- `contact_name_history` (tracks name changes over time)
- `repeater_telemetry_history` (time-series telemetry snapshots for tracked repeaters)
- `contact_telemetry_history` (time-series LPP telemetry snapshots for tracked contacts; same schema as repeater table)
- `fanout_configs` (MQTT, bot, webhook, Apprise, Pushbullet, Pushover, SQS integration configs)
- `push_subscriptions` (Web Push browser subscriptions with delivery metadata; UNIQUE on endpoint)
- `auth_sessions` (fork migration 011: session-login sessions; `token_hash` = SHA-256 of the cookie value, never the cookie itself; `id` is a short public id for listing/revoking; expired rows are purged on each login)
- `repeater_lan_settings` (fork migration 012: per-repeater LAN switch, default off, deleted with the contact)
- `server_passwords` (fork migration 010: saved repeater/room passwords, one row per contact, deleted with the contact. `ciphertext` is a PyNaCl SecretBox under BLAKE2b(contact key, key = radio private key, person `remoteterm-pw-v1`), so the database alone reveals nothing; `radio_public_key` only explains why a password saved under another radio identity no longer decrypts. Logins can't use a hash because the real password must be sent to the server. Passwords never go back to the frontend.)
- `app_settings` (includes `vapid_private_key` and `vapid_public_key` for Web Push VAPID signing)

Contact route state is canonicalized on the backend:
- stored route inputs: `direct_path`, `direct_path_len`, `direct_path_hash_mode`, `direct_path_updated_at`, plus optional `route_override_*`
- computed route surface: `effective_route`, `effective_route_source`, `direct_route`, `route_override`
- removed legacy names: `last_path`, `last_path_len`, `out_path_hash_mode`

Frontend and send paths should consume the canonical route surface rather than reconstructing precedence from raw fields.

Repository writes should prefer typed models such as `ContactUpsert` over ad hoc dict payloads when adding or updating schema-coupled data.

`max_radio_contacts` is the configured radio contact capacity baseline. Favorites reload first, the app refills non-favorite working-set contacts to about 80% of that capacity, and periodic offload triggers once occupancy reaches about 95%.

`app_settings` fields in active model:
- `max_radio_contacts`
- `auto_decrypt_dm_on_advert`
- `last_message_times`
- `advert_interval`
- `last_advert_time`
- `flood_scope`
- `known_regions`
- `blocked_keys`, `blocked_names`, `discovery_blocked_types`
- `tracked_telemetry_repeaters`, `tracked_telemetry_contacts`
- `auto_resend_channel`
- `auto_resend_ignore_repeaters` (repeater key prefixes whose echoes don't count as heard for auto-resend; an echo counts if any hop in its path is not on the list)
- `telemetry_interval_hours`
- `send_gap_seconds`
- `replay_filter_hours` (0 = off; incoming channel messages with the same channel + text as one received within N hours, differing in sender timestamp or exact text, are not stored; their raw packet is linked to the original. Text is compared with `normalize_replay_text` (`repository/messages.py`): invisible format characters, runs of whitespace, leading/trailing whitespace and whitespace before a colon are ignored, because spammers pad replays, e.g. `WKP A    : Kliko    `; an exact text + timestamp match is still an echo)
- `geofence_lat`, `geofence_lon`, `geofence_radius_km` (0 = off), `geofence_channels` (legacy; fork migration 007 moved it to `channels.filter_geofence`, which now decides where the geofence applies), `geofence_reply_window_minutes` (see `services/geofence.py`: an incoming channel message on a listed channel is not stored when a majority of the first three placed hops lie inside the circle (a hop is placed when all its located candidates are inside, or all outside; an ambiguous hop is resolved to the candidate nearest the closest hop with a single location, within 80 km and at least 2x nearer than the others; failing that, hop 1 votes inside if any candidate is inside, other ambiguous and unlocated hops don't vote; a tie keeps the message; exception: a 3-byte hop 1 that matches exactly one located repeater decides on its own; a majority "outside" is overruled when the first voting hop is inside and the next two each lie further from the centre, each on a single location (`heads_out_of_circle`, `PathOrigin.heading_out`, shown as "heading out from inside"); a hash that occurs more than once in the path (a forged prefix) counts only at its first occurrence and only with its inside candidates, and never decides alone as hop 1); `@[radio name]` mentions, messages within the reply window after our own post on that channel, and echoes of an already-stored message always pass; the raw packet stays undecrypted)
- `geofence_jump_km` (0 = off, else 10–300; fork migration 014): a path the geofence would keep is judged again from the hop behind every step between consecutive located hops longer than this per hop (nearest candidates, at least 2 hops before it, 2+ byte hashes only) and dropped when it then starts inside (`classify_with_jump`, `PathOrigin.jump_hop_index` / `jump_km`; explain: `jump_hop` 1-based). Same rule as the repeater firmware's `filter geo jump`; counted as `geofence`
- `one_byte_filter` (off): hide channel messages whose path uses 1-byte hop hashes (checked with the malformed filter; counted as `one_byte`; per-channel `channels.filter_one_byte`)
- `repeated_hop_filter` (off): hide channel messages whose route (2+ byte hashes) contains the same hop hash twice (`repeated_hop_hashes` in `path_utils.py`; a repeater forwards a packet only once, so this marks a forged start or a replay that kept its original route); checked with the malformed filter, counted as `repeated_hop`, per-channel `channels.filter_repeated_hop` (fork migration 009)
- `made_up_hops_filter` (off), `made_up_hops_list` (≤128 2/3-byte hex hashes, JSON), `made_up_hops_run` (2–8, default 3): hide channel messages whose first `run` hops are all on the list, like the repeater's `filter forged` (`made_up_hops_start` / `normalize_made_up_hops` in `path_utils.py`; same-width matching only). Only on channels with the geofence on, no per-channel override; checked with the basic filters (before the geofence), counted as `made_up_hops` (fork migration 013). The explain endpoint marks listed hops (`ExplainHop.made_up`)
- `blocked_hops_list` (≤32 2/3-byte hex hashes, JSON; empty = off): hide channel messages with a listed hash anywhere in the path (`blocked_hop_in_path` / `hop_matches_blocked` in `path_utils.py`, matching on the bytes both have; never 1-byte paths). Only on channels with the geofence on; the geofence's exemptions apply (`geofence_exemption()` in `services/geofence.py`: @-mention, reply window); an echo of a stored message is never dropped. `drop_by_blocked_hop()` runs after the basic filters, before replay and the geofence; counted as `blocked_hop` (fork migration 015). The explain endpoint reports `blocked` and marks the hop (`ExplainHop.blocked`)
- `geofence_run_enabled` (off), `geofence_run_fast_count` / `geofence_run_fast_minutes` (10 / 10), `geofence_run_slow_count` / `geofence_run_slow_minutes` (20 / 30), `geofence_run_channels` (channel keys, default Public; fork migration 016): spam run block, as the firmware's `filter geo run` (`services/run_block.py`, in memory only). Fast = hits by `FAST_REASONS` (+ `replay` on run channels) noted in `_record_filtered` via the `_live_ingest` ContextVar; slow = live messages on run channels with a hop inside the circle (`hop_through_circle`), noted before any filter runs. Both keyed by packet hash, so a packet's other routes don't count again. Count 0 = trigger off, else 3–100. While active, `drop_by_run_block()` (after the geofence) hides live run-channel messages through the circle as `run_block`, with the geofence's exemptions; its own drops count for slow, not fast. It also hides live run-channel messages from the radio's queue that have no path (`path_unknown`, over the RX-log limit; not at 0 hops), which count for neither trigger. Historical decryption (`realtime=False`) neither counts nor hides. `GET /settings/spam-run` reports the state; HA gets a `spam_run` binary sensor in the radio health payload
- `log_channel_repeats` (off; fork migration 017): an INFO line `Heard again: [own ]channel message "…" for '…' (msg ID N) via …` for every live arrival of an already-stored channel message (`_log_repeat_arrival` in `services/messages.py`); per channel `channels.log_repeats` (null = default, resolved in `ChannelFilters.log_repeats`). Independently, every channel log line (stored, dropped, replay) ends in `via <last hop> (<name>)` from `describe_last_hop()` (repeater contacts, then the map import; `via direct` without a path; 1-byte hops unnamed)
- `message_age_limit_minutes` (0 = off) and `malformed_filter` (see `drop_by_basic_filters` in `services/messages.py`: checked first, on both channel ingest paths; the sender timestamp is compared with `received_at`, so historical decryption judges by the original receive time; malformed = zero timestamp, more than a week off, or no text; invalid UTF-8 is already rejected by the decoder). Hidden messages are counted as `age` / `malformed` in `channel_filtered_messages`.
- `map_import_enabled`, `map_import_radius_km`, `map_import_last_at`, `map_import_count` (see `services/map_import.py`: once a day, and on `POST /settings/map-import`, repeaters/room servers within the radius of the geofence centre and on our radio frequency are fetched from `map.meshcore.io/api/v1/nodes` into `map_repeater_locations`; that table only fills in hop locations for the geofence, never contacts, and heard-advert locations win)
- `room_keepalive_minutes`
- `reach_analyzer`, `reach_corescope_url` (opt-in Check Reach: `GET /api/packets/{id}/reach` sends only the packet hash to MeshCore Analyzer and/or a CoreScope instance; `app/services/reach.py`)

Note: MQTT, community MQTT, and bot configs were migrated to the `fanout_configs` table (migrations 36-38).

## Migrations (fork)

Two tracks, run in this order by `Database.connect()` (`database.py`):

1. `convert_legacy_numbering` (`migrations/fork/__init__.py`): once, for databases from before the split, which used one shared number (fork migrations at 70 – 78 and 81 – 83; upstream's 70 – 72 renumbered to 79, 80, 84). Recognised by `app_settings.auto_resend_ignore_repeaters` without a `fork_schema_version` table; maps the old number to (upstream `user_version`, fork version) without running anything.
2. Upstream's `run_migrations` over `migrations/_NNN_*.py`: unchanged from upstream, same numbers, progress in `user_version`.
3. `run_fork_migrations` over `migrations/fork/_NNN_*.py`: progress in the one-row `fork_schema_version` table.

Rules: never renumber upstream migrations; merge them in as they are. New fork schema changes go in `migrations/fork/` with the next fork number and must be idempotent (check for the column/table first), because upstream migrations can land between them. `tests/test_migrations/conftest.py` stays identical to upstream (`LATEST_SCHEMA_VERSION` = upstream's latest); the fork's track is covered by `tests/test_migrations/test_fork_migrations.py` (fresh, from upstream, from the original repo, back to upstream, legacy conversion).

## Logging

`setup_logging()` (`config.py`) applies `MESHCORE_LOG_LEVEL` to everything, including the `meshcore` library: the library resets its logger to INFO whenever a `MeshCore` instance is created, so a level *filter* on that logger (`_MinLevel`) enforces the setting. Two more filters there: `_DropDeliberateHints` drops the library's "consider using send_login_sync" hint (see "Server login route escalation" for why `send_login` is used), and `_RepeatSquelch` collapses identical lines repeated within 60 s into a "(repeated N times)" summary, with the serial-port contention hint only for "Serial Connection started" bursts.

## Security Posture (intentional)

- No per-user authn/authz model; optionally, operators may enable app-wide HTTP Basic auth, or a session login for that one account (`MESHCORE_AUTH_MODE=session`), for both HTTP and WS entrypoints.
- No CORS restriction (`*`).
- Bot code executes user-provided Python via `exec()`.

These are product decisions for trusted-network deployments; do not flag as accidental vulnerabilities.

## Testing

Run backend tests:

```bash
PYTHONPATH=. uv run pytest tests/ -v
```

Test suites:

```text
tests/
├── conftest.py                 # Shared fixtures
├── test_ack_tracking_wiring.py # DM ACK tracking extraction and wiring
├── test_api.py                 # REST endpoint integration tests
├── test_block_lists.py         # Blocked keys/names filtering across list/search surfaces
├── test_bot.py                 # Bot execution and sandboxing
├── test_channel_sender_backfill.py # Sender-key backfill uniqueness rules for channel messages
├── test_channels_router.py     # Channels router endpoints
├── test_community_mqtt.py      # Community MQTT publisher (JWT, packet format, hash, broadcast)
├── test_config.py              # Configuration validation
├── test_contact_reconciliation_service.py # Prefix/contact reconciliation service helpers
├── test_contacts_router.py     # Contacts router endpoints
├── test_decoder.py             # Packet parsing/decryption
├── test_disable_bots.py        # MESHCORE_DISABLE_BOTS=true feature
├── test_echo_dedup.py          # Echo/repeat deduplication (incl. concurrent)
├── test_fanout.py              # Fanout bus CRUD, scope matching, manager dispatch
├── test_fanout_hitlist.py      # Fanout-related hitlist regression tests
├── test_fanout_integration.py  # Fanout integration tests
├── test_event_handlers.py      # ACK tracking, event registration, cleanup
├── test_frontend_static.py     # Frontend static file serving
├── test_health_mqtt_status.py  # Health endpoint MQTT status field
├── test_http_quality.py        # Cache-control / gzip / basic-auth HTTP quality checks
├── test_key_normalization.py   # Public key normalization
├── test_keystore.py            # Ephemeral keystore
├── test_main_startup.py        # App startup and lifespan
├── test_map_upload.py          # Map upload fanout module
├── test_message_pagination.py  # Cursor-based message pagination
├── test_message_prefix_claim.py # Message prefix claim logic
├── test_mqtt.py                # MQTT publisher topic routing and lifecycle
├── test_messages_search.py     # Message search, around, forward pagination
├── test_mqtt_ha.py             # Home Assistant MQTT Discovery fanout module
├── test_packet_pipeline.py     # End-to-end packet processing
├── test_packets_router.py      # Packets router endpoints (decrypt, maintenance)
├── test_path_utils.py          # Path hex rendering helpers
├── test_radio.py               # RadioManager, serial detection
├── test_radio_cli.py            # CLI commands on the connected radio
├── test_radio_commands_service.py # Radio config/private-key service workflows
├── test_radio_lifecycle_service.py # Reconnect/setup orchestration helpers
├── test_radio_operation.py     # radio_operation() context manager
├── test_radio_router.py        # Radio router endpoints
├── test_radio_runtime_service.py # radio_runtime seam behavior and helpers
├── test_radio_sync.py          # Polling, sync, advertisement
├── test_real_crypto.py         # Real cryptographic operations
├── test_repeater_lan.py        # LAN access via web config: parsing, connect/disconnect, fallback, fake portal
├── test_repeater_routes.py     # Repeater command/telemetry/trace + granular pane endpoints
├── test_repository.py          # Data access layer
├── test_room_routes.py         # Room-server login/status/telemetry/ACL endpoints
├── test_rx_log_data.py         # on_rx_log_data event handler integration
├── test_security.py            # Optional Basic Auth middleware / config behavior
├── test_session_auth.py        # Session login: middleware, login/logout/throttle, sessions API
├── test_send_messages.py       # Outgoing messages, bot triggers, concurrent sends
├── test_settings_router.py     # Settings endpoints, advert validation
├── test_push_send.py           # Web Push send/dispatch
├── test_radio_stats.py         # Radio stats sampling and noise-floor history
├── test_repeater_telemetry.py  # Repeater telemetry history recording
├── test_service_installer.py   # Service installer script behavior
├── test_sqs_fanout.py          # SQS fanout module
├── test_statistics.py          # Statistics aggregation
├── test_telemetry_interval.py  # Telemetry interval scheduling math
├── test_version_info.py        # Version/build metadata resolution
├── test_websocket.py           # WS manager broadcast/cleanup
└── test_websocket_route.py     # WS endpoint lifecycle
```

## Errata & Known Non-Issues

### Sender timestamps are 1-second resolution (protocol constraint)

The MeshCore radio protocol encodes `sender_timestamp` as a 4-byte little-endian integer (Unix seconds). This is a firmware-level wire format — the radio, the Python library (`commands/messaging.py`), and the decoder (`decoder.py`) all read/write exactly 4 bytes. Millisecond Unix timestamps would overflow 4 bytes, so higher resolution is not possible without a firmware change.

**Consequence:** Message dedup still operates at 1-second granularity because the radio protocol only provides second-resolution `sender_timestamp`. Do not attempt to fix this by switching to millisecond timestamps — it will break echo dedup (the echo's 4-byte timestamp won't match the stored value) and overflow `to_bytes(4, "little")`. Incoming DMs now share the same second-resolution content identity tradeoff as channel echoes: same-contact same-text same-second observations collapse onto one stored row.

### Outgoing DM echoes remain undecrypted

When our own outgoing DM is heard back via `RX_LOG_DATA` (self-echo, loopback), `_process_direct_message` passes `our_public_key=None` for the outgoing direction, disabling the outbound hash check in the decoder. The decoder's inbound check (`src_hash == their_first_byte`) fails because the source is us, not the contact — so decryption returns `None`. This is by design: outgoing DMs are stored directly by the send endpoint, so no message is lost.

### Infinite setup retry on connection monitor

When `post_connect_setup()` fails (e.g. `export_and_store_private_key` raises `RuntimeError` because the radio didn't respond), `_setup_complete` is never set to `True`. The connection monitor sees `connected and not setup_complete` and retries every 5 seconds — indefinitely. This is intentional: the radio may be rebooting, waking from sleep, or otherwise temporarily unresponsive. We keep retrying so that setup completes automatically once the radio becomes available, without requiring manual intervention.

### DELETE channel returns 200 for non-existent keys

`DELETE /api/channels/{key}` returns `{"status": "ok"}` even if the key didn't exist. This is intentional — the postcondition is "channel doesn't exist," which is satisfied regardless of whether it existed before. No 404 needed.

### Contact lat/lon 0.0 vs NULL

MeshCore uses `0.0` as the sentinel for "no GPS coordinates" (see `models.py` `to_radio_dict`). The upsert SQL uses `COALESCE(excluded.lat, contacts.lat)`, which preserves existing values when the new value is `NULL` — but `0.0` is not `NULL`, so it overwrites previously valid coordinates. This is intentional: we always want the most recent location data. If a device stops broadcasting GPS, the old coordinates are presumably stale/wrong, so overwriting with "not available" (`0.0`) is the correct behavior.

## Editing Checklist

When changing backend behavior:
1. Update/add router and repository tests.
2. Confirm WS event contracts when payload shape changes.
3. Run `PYTHONPATH=. uv run pytest tests/ -v`.
4. If API contract changed, update frontend types and AGENTS docs.
