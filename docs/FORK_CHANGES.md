# Changes in the meshdevelop fork

This fork ([meshdevelop/remoteterm-meshcore](https://github.com/meshdevelop/remoteterm-meshcore)) is based on
[statico/remoteterm-meshcore](https://github.com/statico/remoteterm-meshcore) **3.31.0**. It adds a set of
client-side spam filters for channel messages, a few Home Assistant improvements, a session login, LAN access to
repeaters and some smaller features.

The changes came out of daily use on the Dutch MeshCore network, where a few nodes flood the Public channel
with spam and replays. Everything is meant to be offered upstream; since upstream accepts issues rather than
pull requests, each section below is written so it can be used as the body of an upstream issue on its own.

## Overview

| # | Change | Default | Section |
|---|--------|---------|---------|
| 1 | Auto-resend: ignore echoes from selected repeaters | off (empty list) | [→](#1-auto-resend-ignore-echoes-from-selected-repeaters) |
| 2 | Replay filter (same text, different sender timestamp) | off | [→](#2-replay-filter) |
| 3 | Message-age limit and malformed-message filter | off | [→](#3-message-age-limit-and-malformed-message-filter) |
| 4 | 1-byte-path filter and repeated-hop filter | off | [→](#4-1-byte-path-filter-and-repeated-hop-filter) |
| 5 | Geofence filter for channel messages | off (radius 0) | [→](#5-geofence-filter) |
| 6 | Repeater locations imported from the MeshCore map | off | [→](#6-repeater-locations-from-the-meshcore-map) |
| 7 | Per-channel filter settings | follows global | [→](#7-per-channel-filter-settings) |
| 8 | Visibility: hidden-message counters, "Why was this kept?", filter shield | on when filters hide something | [→](#8-seeing-what-the-filters-do) |
| 9 | Home Assistant: per-channel counters, entities kept across restarts | counters opt-in; restart behaviour always | [→](#9-home-assistant) |
| 10 | Queued/history messages coming back on the wrong channel | always on | [→](#10-queued-messages-on-the-wrong-channel) |
| 11 | `meshcore://` contact link field in New Contact | always on | [→](#11-meshcore-contact-link-field) |
| 12 | Repeater/room passwords saved encrypted on the server instead of in the browser | always on | [→](#12-saved-repeater-and-room-passwords) |
| 13 | Packet Filter pane in the repeater dashboard (DMC firmware) | loaded on demand | [→](#13-packet-filter-pane) |
| 14 | Login page with sessions instead of the browser's Basic auth dialog | off (`MESHCORE_AUTH_MODE=basic`) | [→](#14-session-login) |
| 15 | Service worker only while web push is in use | always on | [→](#15-service-worker-only-for-web-push) |
| 16 | LNA status in Radio Settings and next to the noise floor | boards with a switchable LNA | [→](#16-lna-status) |
| 17 | Repeater CLI over the LAN (web config portal) instead of LoRa | off, per repeater | [→](#17-repeater-cli-over-the-lan) |
| 18 | Visualizer legend as its own option | on | [→](#18-visualizer-legend-option) |
| 19 | Quieter, more accurate meshcore log lines | always on | [→](#19-meshcore-log-lines) |
| 20 | Fixes after merging upstream 3.31.0 | always on | [→](#20-fixes-after-merging-upstream-3310) |
| 21 | Switching between this fork and upstream: separate migration track | always on | [→](#21-switching-between-this-fork-and-upstream) |
| 22 | Debug flags in the Telemetry pane spelled out | always on | [→](#22-debug-flags-spelled-out) |
| 23 | Messages read in the open conversation stay read after a refresh | always on | [→](#23-messages-read-in-the-open-conversation) |
| 24 | No CSS containment on scroll areas (Safari drifting sidebar) | always on | [→](#24-no-css-containment-on-scroll-areas) |
| 25 | Message box sized by the browser (Safari sidebar creeping while typing) | browsers with `field-sizing` | [→](#25-message-box-sized-by-the-browser) |
| 26 | Safari: sidebar redrawn after window switches and scrolling | Safari only | [→](#26-safari-sidebar-redrawn-after-window-switches-and-scrolling) |
| 27 | Made-up hops filter (the repeater's `filter forged` list, applied by RemoteTerm) | off | [→](#27-made-up-hops-filter) |
| 28 | Blocked repeaters: hide channel messages that came through one of them | off (empty list) | [→](#28-blocked-repeaters) |
| 29 | Spam run block: during a spam run, hide what comes through the circle | off | [→](#29-spam-run-block) |
| 30 | Service log names the repeater each channel message came from; optional line per repeat arrival | `via` always, repeats off | [→](#30-which-repeater-a-channel-message-came-from) |
| 31 | Home Assistant: repeater telemetry in parts (LAN status without LPP, LPP fetch without status) | always | [→](#31-home-assistant-repeater-telemetry-in-parts) |

All filters only affect **incoming channel messages**. Direct messages and outgoing sends are never filtered.
With all settings at their defaults the fork behaves like upstream, apart from sections 9 (restart behaviour),
10 – 13, 15, 16, 18 – 20 and 22 – 31.

### Fit with upstream's guiding principles

- **No automated radio traffic is added.** Item 1 only changes *when* the existing single auto-resend
  triggers; it never sends more than upstream does.
- **No internet traffic enters the mesh.** Item 6 downloads repeater locations into the local database to help
  the geofence, the route map, the visualizer and the Neighbors pane. Nothing from it is transmitted.
- Filtered messages are not stored, broadcast, pushed or fanned out, but their raw packets stay in the packet
  feed, so nothing disappears without a trace.

### Notes for merging

- **Migrations: a separate track for the fork.** Upstream's migrations stay in `app/migrations/` with upstream's
  numbers (now up to `_072`) and record progress in SQLite's `user_version`, exactly as upstream. This fork's own
  migrations live in `app/migrations/fork/` as `_001` – `_014` and record progress in a one-row table,
  `fork_schema_version`; they run after upstream's on every start (`app/database.py`). So a database coming from
  upstream (or from jkingsman's original) gets all fork migrations on its first start here; a database going back to
  upstream has an upstream-correct `user_version` and the fork's extra tables and columns are ignored there; and new
  upstream migrations merge in with their own numbers, without renumbering. Fork migrations must check whether a
  column or table exists before adding it. Databases from before this split used one shared numbering (fork migrations
  at 70 – 78 and 81 – 83, upstream's 70 – 72 renumbered to 79, 80 and 84); they are converted once, on the first start,
  without running anything again (`convert_legacy_numbering`, recognised by `app_settings.auto_resend_ignore_repeaters`).
  If upstream takes a fork feature, its migration moves to upstream's track at upstream's next number.
- Every feature has backend and frontend tests; `./scripts/quality/all_quality.sh` passes.
- `scripts/explain_geofence.py` is a read-only diagnostic CLI over the same code as "Why was this kept?".

---

## 1. Auto-resend: ignore echoes from selected repeaters

**Problem.** The channel echo watchdog resends a message once when it hears no echo. A nearby repeater that
echoes your messages but doesn't get them any further (bad location, poor links onward) makes every message
look "heard", so the resend never happens.

**What it does.** New setting `auto_resend_ignore_repeaters`: a list of hex public-key prefixes (1–32 whole
bytes). The watchdog treats a message as unheard when *every* echo's path consists only of ignored repeaters,
and then resends it once, as before. An echo still counts as heard when any hop is not on the list, when it has
no hops, or when no path was stored. Empty list = upstream behaviour.

**Where.** Settings → Radio, "Ignore Echoes From Repeaters" under the auto-resend toggle.

**Commit.** `d7ba6e8` · fork migration `_001`.

## 2. Replay filter

**Problem.** Spam nodes re-transmit channel messages they heard earlier as new packets (same text, new sender
timestamp), sometimes hours later. These show up as fresh duplicates and as unread messages.

**What it does.** Setting `replay_filter_hours` (0 = off, max 168). An incoming channel message whose text
(sender name included) matches a message on the same channel received within that window, but with a
different sender timestamp, is hidden. Echoes with the same timestamp still go through the normal duplicate
path. The window applies on both sides of `received_at`, so historical decryption in any order keeps the first
copy. A replay of one of your own messages is hidden too.

The comparison ignores invisible format characters (zero-width spaces/joiners, BOM, word joiner), runs of
whitespace, leading/trailing whitespace and whitespace before a colon, because replays were seen with padding
added (`"WKP A    : Kliko    "` vs `"WKP A: Kliko"`). Case, punctuation and emoji still count.

The raw packet is linked to the original message, so it stays traceable and isn't re-decrypted later.

**Where.** Settings → Radio, "Hide Replayed Channel Messages"; per channel, see section 7.

**Commits.** `db5554c`, `5b90b10` · fork migration `_002`.

## 3. Message-age limit and malformed-message filter

**Problem.** Late replays and spam stamped in the future (to stay at the top of the list) have sender
timestamps far from the time they arrive. Some packets carry no text or a zero timestamp.

Both ideas come from the Dutch-MeshCore repeater packet filter, applied here on the client.

**What it does.**

- `message_age_limit_minutes` (0 = off): hide channel messages whose sender timestamp is more than N minutes
  before or after the time they were received.
- `malformed_filter` (off): hide channel messages with a zero timestamp, a timestamp more than a week off, or no
  text. (Invalid UTF-8 is already rejected by the decoder.)

Both are judged against `received_at`, so historical decryption gives the same verdict.

**Where.** Settings → Radio, "Message Age Limit" and "Hide Malformed Channel Messages"; per channel, see
section 7.

**Commit.** `bf21641` · fork migration `_006`.

## 4. 1-byte-path filter and repeated-hop filter

**1-byte paths.** Paths with 1-byte hop hashes (old firmware or default settings) are too short to tell
repeaters apart, so the geofence can hardly judge them. `one_byte_filter` (off) hides channel messages with a
1-byte path. Zero-hop messages are not affected.

**Repeated hop.** A repeater forwards a packet only once, so the same 2- or 3-byte hash appearing twice in one
route means a forged path: a spammer's made-up start (e.g. `77A8 → 8888 → A299 → 8888`) or a replay that kept
its original route and travelled back over it. In this fork's database, all ~1,300 stored routes with a repeated
hop were spam and none were genuine. `repeated_hop_filter` (off) hides them. 1-byte paths are not judged here
(collisions are common).

**Where.** Settings → Radio, "Hide Messages with 1-Byte Paths" and "Hide Messages with a Repeated Hop"; per
channel, see section 7.

**Commits.** `7677c44`, `cd7c77c` · fork migrations `_008`, `_009`.

## 5. Geofence filter

**Problem.** Spam often comes from one area. Filtering by hop count would also hide genuine long-distance
messages, which for many users is the fun part of the mesh. What matters is *where a message entered the
mesh*.

**What it does.** Hide incoming channel messages that enter the mesh inside a circle (`geofence_lat`,
`geofence_lon`, `geofence_radius_km`; radius 0 = off). The origin is decided from the start of the path, using
repeaters with a known location:

- Each hop resolves to the repeaters matching its hash that have a known location (from heard adverts, and
  optionally from the MeshCore map, section 6).
- **A unique 3-byte hop 1** with exactly one located match decides on its own (hop 1 heard the sender
  directly, and a 3-byte hash practically never collides).
- Otherwise **the first three hops that can be placed vote**; the message is hidden when most are inside. A tie
  keeps it.
- **Ambiguous hops** (a short hash matching repeaters inside and outside) are resolved to the candidate nearest
  the closest hop with a single known location (within 80 km and at least twice as near as the others). If that
  fails and it is hop 1, it votes inside as soon as one candidate is inside.
- **A repeated hash** (see section 4) counts once, at its first occurrence, and only with its inside
  candidates: it can point to the circle but never help a message escape it.
- Hops without a located match don't vote. With no decisive hop the message is kept.
- **Heading out from inside.** A majority "outside" is overruled when the route visibly leaves the circle: the
  first voting hop is inside and each of the next two is further from the centre than the one before (each placed
  on a single location; a hop with several candidates gives no direction). Unknown first hops (repeaters without a
  location, or made-up hashes) otherwise shift the vote window to where the packet has already left a small
  circle. Seen on 22 Dec: two unknown hops, then Amsterdam-Rijnbuurt 2.9 km, Almere 21.7 km, 63.9 km: 1 of 3
  inside, but heading out → dropped. A route that only passes the circle comes from outside first and is kept.
  "Why was this kept?" and the drop log say "heading out from inside". The same rule belongs in the repeater
  firmware's geofence (`GeoFenceFilter.h`).
- **Impossible jump** (`geofence_jump_km`, 0 = off, otherwise 10 – 300 km). Spam since 29 Dec starts with 3 to 5
  made-up hops from one random area, followed by the real path from Amsterdam: `9A71 2BE4 75AF` (over 100 km away),
  then `C337 D2AF 64D4`. Those hops outvote the real start. A path that would be kept is therefore judged again from
  the hop behind every step longer than this distance; when it then starts inside, it is hidden. The step is measured
  between two consecutive located hops, taking the nearest of their candidates, and each hop without a location in
  between allows the distance once more. At least two hops come before the jump. Only for 2- and 3-byte paths. The
  rule only turns a "keep" into a drop. On 583 messages of 28/29 Dec, 25 km hid all 12 spam messages, 18 ordinary
  ones with the same kind of made-up path (probably resent by the spammer), and none of the other 553; 20 km hid 12
  of those too. It needs the locations of the made-up hops, so the map import (section 6). Same rule as `filter geo
  jump` in the repeater firmware (`classifyWithJump()` in `GeoFence.h`, since v1.19.0.11). "Why was this kept?" and
  the drop log name the jump ("behind a jump of 106 km to hop 4").

Always let through:

- messages that `@[mention]` this radio,
- messages within `geofence_reply_window_minutes` (default 10) after your own post on that channel, so
  conversations with people inside the circle still work,
- echoes of a message that is already stored, so its paths keep being added.

Each rule came from a real spam path that got through an earlier version; the commit messages describe them.

**Where.** Settings → Radio, "Geofence Channel Messages" (centre, radius, reply window, impossible jump). Which channels are
geofenced is set per channel (section 7).

**Commits.** `89a2ee3`, `5bc5b49`, `551f3b3`, `fbd17ef`, `5fdd71a`, `a1a3231`, `23c58c4` · fork migrations `_003`, `_014` (impossible jump).

## 6. Repeater locations from the MeshCore map

**Problem.** Many hops in spam paths are repeaters your radio never heard advertising with a location, so the
geofence skipped them and only found a located hop far down the path, outside the circle.

**What it does.** `map_import_enabled` (off) and `map_import_radius_km` (default 300). Once a day, and on
demand, the server fetches `map.meshcore.io/api/v1/nodes` and keeps repeaters and room servers within the
radius of the geofence centre and on the radio's frequency. They are stored in a separate
`map_repeater_locations` table, not in contacts. Locations from heard adverts always win.

- The geofence uses them for 2- and 3-byte paths only. With ~1,500 imported repeaters a 1-byte hash matches
  about six per hop, which would make the result random.
- The route map shows them too: a contact without a heard location takes the map location, and map-only
  repeaters appear as `<name> (map)`. 1-byte paths resolve against heard contacts only.
- The mesh visualizer names 2- and 3-byte hops that match no contact from them: one matching map repeater is
  shown as `<name> (map)`; with several, the one nearest the neighbouring hop (previous, else next, else our own
  radio) is shown as `<name>? (map)` when it is within 80 km and at least 2× nearer than the others; otherwise
  the hop ID stays. 1-byte hops keep their ID.
- The repeater dashboard's Neighbors pane uses them the same way: a neighbour whose advert never reached us
  shows as `<name> (map)` with a distance, instead of a bare key prefix; a heard contact's own name and location win.

**Where.** Settings → Radio, "Repeater Locations from the MeshCore Map" (checkbox, radius, "Import now", last
import status). API: `POST /settings/map-import`, `GET /settings/map-import/locations`.

**Commits.** `0f9741c`, `83189bd`, `3ab9a54` · fork migration `_004`.

## 7. Per-channel filter settings

**Problem.** Spam is mostly a Public-channel problem; a local channel may want different rules or none.

**What it does.** Each channel can override the filters: geofence on/off (centre and radius stay global),
replay window and age limit (default / off / custom), and malformed, 1-byte and repeated-hop filters (default /
hide / show). "Default" follows the global value. Resolution lives in `services/channel_filters.py`.

**Where.** Channel header → filter button ("Spam filters for this channel"). API: `POST /channels/{key}/filters`.

**Commit.** `eecadff` · fork migration `_007` (moves the earlier global geofence channel list into the channels
table).

## 8. Seeing what the filters do

Filters drop messages silently, so the fork adds three ways to see what they catch:

- **Hidden-message counters.** One row per distinct hidden message (hash of text + sender timestamp), so
  echoes via other routes and historical re-decryption count once. The channel info pane shows a "Hidden by
  filters" table (1h / 24h / 7d / all) once anything was hidden, with its rows in the order the filters are
  applied and a Total row that sums each column. Commits `f87be8f`, `27ad5ff` · fork migration `_005`.
- **"Why was this kept?"** In the route dialog of an incoming channel message: the message id (click to copy)
  and a button that re-runs every filter on the stored message with the current settings and locations. It
  shows each filter's verdict, the earlier copy for a replay, and per route the hops with their located
  candidates, distances, votes and the geofence verdict. API: `GET /messages/{id}/filter-explain`. CLI:
  `scripts/explain_geofence.py`. Commits `a12a3b5`, `c72fd0f`.
- **Filter shield.** `raw_packet` broadcasts carry a `filtered_reason`. In the visualizer a translucent shield
  around the self node flashes in the reason's colour and the packet bounces back ("Show filter shield", on by
  default). The packet feed shows a "Hidden: <filter>" badge. Commit `530b127`.

## 9. Home Assistant

- **Per-channel counters.** The HA MQTT Discovery module gets a "Channel Counters" picker. Each selected channel
  becomes an HA device with running totals (`total_increasing`) and last-hour values for messages and for each
  filter (Replays Hidden, Geofenced, Age Hidden, Malformed, 1-Byte Hidden, Repeated Hop Hidden, Hidden).
  Published on `{prefix}/ch_<key12>/stats` at most once a minute. Commits `34fd6c8`, `6a1a3c2`.
- **Entities kept across restarts.** Upstream publishes empty retained discovery configs on every stop of the
  HA module, so HA deletes all devices and entities and recreates them a minute or two later; entity
  customisations can get lost. The fork leaves the configs in place and publishes a retained `offline` on an
  availability topic instead (also as MQTT last will, `online` on connect). Entities are only removed when the
  integration is deleted or disabled, via a new `FanoutModule.retire()` hook. Commit `eb3f2c1`.

## 10. Queued messages on the wrong channel

The companion reports queued channel messages by slot number. After a restart they are resolved against the
slots as they are then; if a slot was reloaded with another channel since (TCP radios reload a slot before
every send), old messages came back as path-less copies on the wrong channel. With meshcomod firmware the same
happens when a reconnect lands on another TCP client slot: its 128-entry history ring is handed out again.

A fallback (slot-number) message is now skipped when its exact text + sender timestamp is already stored on
another channel, when (with the replay filter on) its text is stored on another channel within the replay
window, or when it was recorded as filtered. Commits `28788aa`, `1d87079`, `d1e0f9f`.

## 11. `meshcore://` contact link field

The New Contact tab gets a field for pasting a link from a MeshCore contact QR code
(`meshcore://contact/add?name=...&public_key=...&type=...`), which fills in name, public key and type. Invalid
links and unsupported types show an inline error. Commit `1faf8e7`.

## 12. Saved repeater and room passwords

**Problem.** "Remember password" kept repeater and room-server passwords in plain text in the browser's local
storage: readable by anyone with access to that browser profile, and only available in that one browser.

**What it does.** Remembered passwords are stored on the server instead, in a `server_passwords` table, after a
confirmed login. A login has to send the real password, so it can't be hashed; it is encrypted with PyNaCl's
SecretBox (XSalsa20-Poly1305, already a dependency). The key is derived per contact from the radio's private key,
which RemoteTerm reads from the companion at every connect and keeps in memory only:

    key = BLAKE2b(contact public key, key = radio private key, person = "remoteterm-pw-v1")

So a copy of the database, or a `SELECT` on it, reveals nothing without the radio. A password saved under
another radio identity no longer decrypts; RemoteTerm says so and the next login with the password replaces it.

- The password never goes back to the browser. The login form shows "A password is saved for this server" with
  "Login with Saved Password" and "Forget saved password"; typing a password uses (and, with "Remember" ticked,
  replaces) that one instead.
- Room servers auto-login with the saved password. The repeater dashboard logs in with it once when it opens,
  at most once per repeater per page load; a failed attempt is not repeated and no panes are loaded.
- Passwords remembered by older versions are moved from the browser to the server on the next confirmed login
  and then deleted from local storage.
- A saved password is deleted with its contact.
- Anyone who can open RemoteTerm can *use* a saved password to log in (not read it). Enable the optional HTTP
  Basic auth (`MESHCORE_BASIC_AUTH_USERNAME` / `MESHCORE_BASIC_AUTH_PASSWORD`) if others can reach the web UI.

**API.** Login bodies gain `use_saved_password` and `remember_password`; responses gain `password_saved` /
`password_note`. `GET` / `DELETE /contacts/{key}/server-password` report or forget a saved password.

**Fork migration.** `_010`.

## 13. Packet Filter pane

**Problem.** DutchMeshCore (DMC) repeater firmware can refuse to forward packets (hop limits, rate limits,
1-byte paths, malformed packets, a loop check since 18 Dec 2026, ...), and this fork's firmware adds a geofence. Their
counters were only visible by typing `filter` commands in the console.

**What it does.** A "Packet Filter" pane in the repeater dashboard shows the airtime the filter saved and, per
rule, how many packets were dropped since boot (or would have been, under dry run), including the geofence on
the fork's firmware and the loop check (with its drops per packet type) wherever the firmware has one.

- Fetched over the mesh like the other panes, with a fixed set of read-only `filter` commands (admin login).
  `filter` goes first; on other firmware the pane stops there and says so, so other repeaters cost one request.
- Load All fetches the basic set (10 commands: `filter`, `filter stats air`, `filter stats hops`, `filter geo`,
  `filter geo jump`, `filter stats loop`, `filter stats forged`, `filter stats air gate`, `filter geo run`,
  `filter stats path`); the "Packet Filter details" sub-section (own
  refresh icon, like Advert Intervals) fetches limits, per-rule breakdowns, the geofence statistics and the airtime
  per neighbour on demand. With a LAN session (section 17) all of these go over Wi-Fi.
- **Loop check, two reply formats.** The loop check was this fork's until DMC built its own (18 Dec 2026); the fork
  uses DMC's since then. The pane reads `filter stats loop` in both formats: DMC's (`Filter: loop check on, no loops
  dropped`, or `Loop check on: dropped 61` with a `Types: 05:40, 04:15, 02:6` line) and the fork's older one
  (`Loop stats: on, dropped 12, top 05:9 04:3`). The loop row shows on stock DMC too, independent of the geofence.
  Not `filter loop`: DMC's reply to it has no count.
- **Prefix-list builds.** On builds without the full location list (the SenseCAP, and the plain Heltec V4 repeater
  without Wi-Fi) `filter geo` says `Geo: on prefix list, list 40, …`; the Geofence row then says "prefix list 40"
  instead of "list 40". Their `filter geo jump` answers "not supported on this build", so the jump part stays away.
- **Made-up hops and airtime gate** (DMC, 25 and 26 Dec 2026). Two rows from `filter stats forged`
  (`Forged: 52 hashes, run 3, dropped 17`, or `Filter: forged list empty, inactive`; since DMC's `filter forged dm`
  of 30 Dec 2026 a second line `Direct messages: on, dropped 4`, whose drops the row adds to the total and names as
  "of which 4 DM", with "DMs on/off" in the detail) and `filter stats air gate`
  (`Air gate: on, limit 10%, dropped 17, over limit 2: A1B2, C3D4`), shown only when the firmware has them; the
  neighbours over the limit are named where a known repeater's key starts with the 2-byte hash (a `?` when several
  do). The details add **Airtime per neighbour** from `filter air` (the past hour, busiest first) and the **Made-up
  hops list** (`filter forged list`, read in pages that end in `more: <n>`). The list comes with the details only
  over a LAN session, where the pages cost no airtime; over LoRa a "Load list" button reads it on request
  (`POST /contacts/{key}/repeater/filter-forged-list`, which uses the LAN too when connected). Nothing in the pane
  changes these rules.
- **Impossible jump** (fork firmware from v1.19.0.11). The Geofence row adds `made-up start: 12 (jump over 25 km)` from
  `filter geo jump`, or `jump check off`. These drops are part of the geofence's count, so they have no row of their
  own. Nothing is shown on firmware without the rule.
- **Rows in the firmware's order.** The rules are listed in the order `Filter::allowPacketForward()` applies them, so
  a packet stops at the first row that drops it: 1-byte path, Loop, Blocked path, Made-up hops, Airtime gate, Hop
  limit, Rate limit, Channel, Geofence, Spam run, Malformed. Two rows are approximate, explained in their tooltip: channel messages and
  group data are rate-limited last, after the channel rules; and the Malformed count also holds channel messages too
  short to be real, which are caught just before the channel rules.
- **Spam run and blocked path.** "Spam run" (below Geofence) comes from `filter geo run` (fork firmware after
  v1.19.0.11): its drops, a state badge (`active 12m`, `idle`, `inactive` = the geofence is off or has no list, or
  Off), both triggers (`18 recognised in 10 min (from 10) · 41 through the area in 30 min (from 20)`, `fast off`,
  `100+`), the number of runs and the channels (`…` when the list was cut off). Its drops are **not** part of the
  geofence's count, unlike the jump check. "Blocked path" (below Loop) comes from DMC's `filter stats path`
  (`C337: 412, 8BF0: 88`): the total and the drops per prefix, named where a known repeater's key starts with it;
  hidden when the reply is `None`. Both rows are hidden on firmware without the command. `filter geo run <value>`,
  `filter path add` and `filter path remove` are never sent.
- Replies are parsed leniently; unmatched replies are shown raw, cut-off replies are flagged, and a missing reply
  shows "no reply" for that row only.
- There is no total row: under dry run one packet can be counted by several rules.

**API.** `POST /contacts/{key}/repeater/filter`, `POST /contacts/{key}/repeater/filter-details`,
`POST /contacts/{key}/repeater/filter-forged-list`.

## 14. Session login

**Problem.** HTTP Basic auth relies on the browser's own login dialog. Safari saves the password from that dialog
but doesn't reliably fill it in again, so it has to be typed after every browser restart; there is no way to log
out, or to see which devices have access.

**What it does.** With `MESHCORE_AUTH_MODE=session` (same `MESHCORE_BASIC_AUTH_USERNAME` / `_PASSWORD`),
RemoteTerm shows its own login page. A successful login sets a session cookie (HttpOnly, SameSite=Strict, Secure on
HTTPS) that stays valid for `MESHCORE_AUTH_SESSION_DAYS` (default 30) after the last use.

- Sessions are stored server-side (`auth_sessions`), only as a SHA-256 of the cookie value.
- Settings → Login & Sessions lists the active sessions (browser, address, last used, expiry) with "Log out" per
  session and "Log out all other sessions".
- After 5 failed logins from one address in 15 minutes, that address has to wait.
- The page shell stays public (it holds no data); the API and WebSocket need a session. A correct Basic
  Authorization header is still accepted for scripts, but browsers never get the Basic auth dialog.
- `basic` (the default) keeps upstream behaviour.

**API.** `/api/auth/login`, `/logout`, `/status`, `/sessions`, `DELETE /sessions/{id}`,
`/sessions/revoke-others`. **Fork migration.** `_011`.

## 15. Service worker only for web push

With any registered service worker, Safari restores a tab after a browser restart without showing the Basic auth
dialog and displays the bare 401 body instead. The service worker is now registered only while the browser has a web
push subscription, and removed otherwise; its no-op `fetch` handler is gone too.

## 16. LNA status

The Radio Settings batch also sends `get radio.fem.rxgain`. On boards whose firmware can switch the LNA (e.g. Heltec
V4) it replies `on` or `off`, shown as an **LNA** row below TX Power. Because the LNA raises the measured noise floor,
the Telemetry pane then shows `(LNA on)` / `(LNA off)` in grey next to Noise Floor. Boards without a switchable LNA
(`Error: unsupported`) and older firmware (`Unknown command`) show neither. The state is read only; nothing changes it.

## 17. Repeater CLI over the LAN

Repeaters with Wi-Fi or Ethernet firmware (the MQTT observer builds) serve a web config portal with a CLI endpoint.
The repeater dashboard has a switch **Use LAN when the repeater has it**, off by default and remembered per repeater:
a repeater can report a network link that RemoteTerm cannot reach.

When it is on, RemoteTerm after each login asks the repeater over LoRa for `get link.status`, looks whether the portal
already answers on that address (then no start is needed), otherwise sends `start webconfig` (once more
after 3 s if a stop is still finishing), checks that `http://<ip>/api/status` answers with this repeater's node id in
LAN mode, and only then logs in with the admin password
(the one of the last confirmed login, kept in memory, or the saved password). After that the CLI-based panes (Radio
Settings, Advert Intervals, Node Info, Owner Info, Regions, Packet Filter) and the console run over HTTP: about a second
per pane, no airtime. Telemetry also comes over the LAN, from the `stats-core`, `stats-radio` and `stats-packets`
commands (they only answer local callers, never the mesh); they have no duplicate counts, so Duplicates shows "—" then,
and no LPP sensors are attached to that history snapshot. Neighbors, ACL and LPP telemetry are binary mesh requests
without a usable CLI equivalent (a CLI reply is at most 160 characters) and stay on LoRa, as do
`clock sync`, `get acl`, `log` and `start ota`, which the portal refuses. Any failure falls back to LoRa.

While the session is being opened ("Connecting (over LoRa)…"), and while a login retry from the banner runs, the panes,
console and actions below the bar are greyed out and can't be clicked, and Load All is disabled: a click would only wait
behind that LoRa round trip. Results from before stay readable. In the moment before the switch's setting has been read
from the server, clicks wait too but nothing greys, so repeaters with the switch off don't flicker.

The session is closed on logout, on leaving the dashboard or closing the page, and after 20 minutes without use.
`stop webconfig` is then sent over LoRa, also when the portal was already running (with the switch on, RemoteTerm
manages the portal; a portal page open in a browser stops with it). Typing `start ota` in the console (it needs port 80,
which the portal holds) closes the session, sends `stop webconfig` over LoRa (also when the portal was already running:
you asked for OTA) and waits up to 5 s until the portal no longer answers; only then `start ota` goes out. If the stop
got lost or the portal keeps answering, the console says so and `start ota` is not sent. Typing `stop webconfig` closes
the session too. The dashboard then stays on LoRa until **Connect** is clicked. Notes: the portal has one login at a time, so a
browser on the portal page gets logged out (RemoteTerm logs in again when it is the one thrown out); the traffic is
plain HTTP, so only private addresses are used. **Fork migration.** `_012`.


## 18. Visualizer legend option

The mesh visualizer showed its legend (packet types, node types, filter shield; bottom left) only while
**Show controls** was ticked, so hiding the controls also hid the legend. A separate **Show legend** checkbox,
below "Show packet feed sidebar" in the always-visible box, now switches the legend on its own; it is remembered
per browser with the other visualizer settings (default on).

---

## 19. Meshcore log lines

The `meshcore` library logs through RemoteTerm's logging, with three changes (`app/config.py`):

- **Follows `MESHCORE_LOG_LEVEL`.** The library sets its own logger to INFO each time a connection is made, so its
  INFO lines ("TCP Connection started") showed even at `WARNING` while RemoteTerm's own INFO lines were hidden. A
  level filter on the `meshcore` logger now applies the configured level.
- **No `send_login` hint.** The library warns "please consider using send_login_sync instead of send_login" on every
  login. RemoteTerm uses `send_login` on purpose: it waits for both LOGIN_SUCCESS and LOGIN_FAILED (so a wrong
  password is reported at once instead of as a timeout) and retries an unanswered login once as flood. Only that
  exact hint is dropped.
- **Repeat summary only for real bursts.** Identical lines in a row were counted regardless of time, so three TCP
  reconnects hours apart produced "repeated 3 times — possible serial port contention". Repeats now count only
  within 60 seconds of the previous identical line, and the serial-port hint is only added to repeated
  "Serial Connection started" lines.

Tip: a "TCP Connection started" without "Radio connection lost" before it is the library's own silent reconnect
after the companion closed the TCP connection (for a Wi-Fi companion, usually a Wi-Fi drop).

## 20. Fixes after merging upstream 3.31.0

- **No login banner after a reload.** Upstream 3.31.0 reopens the repeater dashboard after a page reload by
  remembering the login, but not the login attempt, so the banner showed "No server login attempt has been
  recorded in this view yet." with retry buttons. With no attempt in this view the banner is now hidden, as after
  a confirmed login. This also happens upstream.
- **One status request per room login with keep-alive on.** In this fork the room auto-login first waits for the
  saved-password status; upstream's keep-alive saw the room as open in that moment and sent a status request,
  and the login then made another one due. The keep-alive now waits for the saved-password status too.

## 21. Switching between this fork and upstream

You can switch an existing RemoteTerm installation between upstream ([statico](https://github.com/statico/remoteterm-meshcore)
or the original [jkingsman](https://github.com/jkingsman/Remote-Terminal-for-MeshCore) repository) and this fork, in
either direction, and keep your database:

- **From upstream to this fork:** the first start adds this fork's tables and columns. Everything you had stays.
- **From this fork back to upstream:** upstream starts as usual and applies its own newer migrations, if any. This
  fork's extra tables and columns stay in the database unused, so switching back again later keeps those settings.
- **Before you switch,** stop RemoteTerm and copy the database file, as with any upgrade.

How it works: the database records how far upstream's migrations have run in one number (SQLite's `user_version`).
This fork keeps that number exactly as upstream, and keeps its own migrations on a separate track with its own
counter (table `fork_schema_version`), run after upstream's. Earlier versions of this fork shared upstream's number,
which made a database from statico's RemoteTerm skip some of the fork's migrations; such databases are converted once
on the first start, without running anything again. Details for developers: "Notes for merging" above and
`app/migrations/fork/__init__.py`.

## 22. Debug flags spelled out

The Telemetry pane's last row, **Debug Flags**, is the firmware's set of error bits (`err_events`, which RemoteTerm
calls `full_events` after its old name). A bit stays set until the repeater reboots or gets `clear stats`, so the row
says that something happened since then, not how often. Upstream shows only the number; this fork adds the meaning of
each set bit, e.g. `8 (radio watchdog)`, with a tooltip explaining each one. The bits (MeshCore's `src/Dispatcher.h`):

| Bit | Shown as | Meaning |
|-----|----------|---------|
| 1 | pool full | a packet was dropped: no packet buffer free |
| 2 | channel busy | the channel stayed busy too long before a send (CAD timeout) |
| 4 | RX start timeout | the radio was out of receive mode for over 8 s |
| 8 | watchdog | firmware from late December 2026: the node was restarted by its watchdog (nRF52 only; not cleared by `clear stats`). Older firmware: the radio watchdog |
| 16 | radio watchdog | no radio activity for longer than the watchdog time (5 min by default, observer builds only), so the radio was restarted; a quiet night can do this. It was 8 before upstream MeshCore added the watchdog reboot |
| 256 | role-specific | repeater: an admin CLI message with invalid text |

Other bits show as `bit N`. Code: `frontend/src/utils/repeaterErrorFlags.ts`.

## 23. Messages read in the open conversation

The server keeps a "read until" time per channel and contact, and counts everything after it as unread. Upstream sends
"mark as read" only when a conversation is opened, so messages that arrived while it was already open (shown as read,
without a badge) came back as unread after a refresh. Now a new incoming message in the open conversation also marks it
read on the server: at most one call every 3 s per conversation, plus one after the last message of a burst. Own
messages, messages in other conversations and muted channels are left alone. Code: `markReadOnServer` in
`frontend/src/hooks/useUnreadCounts.ts`.

## 24. No CSS containment on scroll areas

Upstream gives seven scroll areas the performance hint `contain: layout paint` (Tailwind `[contain:layout_paint]`): the
sidebar, the `AppShell` panel, Settings, and the raw packet list, feed and detail views. In Safari on macOS the sidebar
then drifted: after scrolling, and with every character typed in a chat, the list was drawn a little higher while the
clickable rows stayed where they were, so the hover highlight landed further and further from the pointer until a
refresh. Removing the hint in Safari's inspector stopped it. The hint is removed in all seven places. Other browsers
draw the same; they just lose a small layout saving that lists of this size don't need. Nothing positioned inside these
areas relied on the containment.

## 25. Message box sized by the browser

The message box grows with its text up to 160 px. Upstream does this with a script that, on every keystroke, sets the
box to `height: auto`, measures it and sets the height again. In Safari that moved the sidebar's scroll position by a
pixel on every keystroke (back and forth), and the sidebar's contents crept upwards as you typed. Browsers that support
CSS `field-sizing: content` (Safari 26.2+, Chrome 123+, Firefox 152+) now size the box themselves, within the same
40–160 px, and the script only runs in older browsers. Tested in Safari: with the browser sizing the box, the sidebar's
scroll position no longer changes while typing. Code: `supportsFieldSizing()` in
`frontend/src/components/MessageInput.tsx`.

## 26. Safari: sidebar redrawn after window switches and scrolling

Sections 24 and 25 removed two triggers of the drifting sidebar in Safari, but it still happened, for example after
switching between windows a few times: the hover highlight ended up rows away from the pointer until a reload. The cause
is still unknown, so this is a workaround for the symptom. In Safari only, the sidebar's list is redrawn from scratch
when the window becomes active or visible again, and 250 ms after scrolling stops: its scroll position is moved by a
pixel and back, and it gets its own compositing layer (`will-change: transform`) for one frame. That should snap the
drawing back under the pointer, as a reload does. Other browsers are left alone. Code:
`frontend/src/hooks/useSafariScrollResync.ts`, used in `Sidebar.tsx`.

## 27. Made-up hops filter

**Problem.** A spam generator puts real repeaters' hashes from one fixed list in front of its path, so its messages
look relayed. Those hops can't be placed, or are placed wrongly, so the geofence can keep the message: on 28 Dec a
message starting `B464 -> 8364 -> FB74` was kept because B464 had no known location. DMC repeater firmware drops
these floods with `filter forged` (section 13): a path whose first `run` hops are all on the list.

**What it does.** RemoteTerm applies the same rule itself, on the channels the geofence is on for, as a filter of
its own (`made_up_hops`, counted and shown in the packet feed like the others). It's checked before the geofence,
as in the firmware. Settings → Messaging: on/off (off by default), the number of hops (2 – 8, default 3) and the
list (up to 128 2- or 3-byte hashes; the repeater's reply can be pasted as it is). A 3-byte hop only matches a
3-byte entry, 1-byte paths never match. In the repeater's Packet Filter details, "Use in RemoteTerm's filter" copies
the repeater's list and run; it's disabled for an incomplete list. "Why was this kept?" lists the rule with the hops
it matched, and marks every listed hop in the route ("on the made-up hops list").

The listed hashes don't count as inside the circle: they belong to real repeaters, often elsewhere (FB74 in that
message is also a repeater 51 km away), so treating them as locations would swing real routes' votes.

**Settings.** `app_settings.made_up_hops_filter`, `made_up_hops_list` (JSON), `made_up_hops_run` (fork migration 13).
Code: `made_up_hops_start()` and `normalize_made_up_hops()` in `app/path_utils.py`, the check in
`services/channel_filters.py`.

## 28. Blocked repeaters

**Problem.** From 29 Dec 23:30 to 30 Dec 15:45, 17 spam messages still got past the geofence and the jump check:
their made-up start lay close to Amsterdam. 16 of the 17 passed `C337` or `8BF0`, the spammer's real entry point.
Blocking those on the repeater (`filter path add`) doesn't help the companion, which hears the messages from other
repeaters too. Over two days (1,063 spam, 1,367 genuine), blocking these two would have left 1 spam message and lost
31 genuine ones, against 26 / 27 with the geofence, jump and repeated hop alone.

**What it does.** Settings → Messaging, "Blocked repeaters": a list of 2- or 3-byte hashes (at most 32; empty =
off). On the channels the geofence is on for, a message with a listed hash anywhere in its path is hidden
(`blocked_hop`, "Blocked repeater", with the hop in the log: `blocked_hop (hop 4 c337)`). A hop matches an entry on
the bytes both have, so `C337` also matches the 3-byte hop `C337A1`; 1-byte paths are never judged. As with the
geofence, a message that @-mentions this radio or arrives within the reply window is kept (shared code:
`geofence_exemption()`), and an echo of a message already stored is never dropped. Checked after the basic filters
(made-up hops included), before the replay check and the geofence. "Why was this kept?" says so and marks the hop.

**Settings.** `app_settings.blocked_hops_list` (JSON, fork migration 15). Code: `blocked_hop_in_path()` in
`app/path_utils.py`, `drop_by_blocked_hop()` in `app/services/messages.py`.

## 29. Spam run block

**Problem.** A spammer can find another entry point than the blocked repeaters (section 28), and his made-up start
can lie close enough to the circle for the geofence and the jump check to keep the message. During a spam run that
is visible as a burst: many drops by the spam rules, or many messages coming through the circle in a short time.

**What it does.** The same rule as `filter geo run` in the fork's repeater firmware. A run is on while either
trigger holds:
- **Fast:** 10 or more messages hidden by a spam rule in the last 10 minutes (`repeated_hop`, `made_up_hops`,
  `blocked_hop`, `geofence`, and `replay` on the run channels only: people really do repeat "Test" on #mc-radar).
- **Slow:** 20 or more channel messages through the circle on the run channels in the last 30 minutes, hidden or not.

While it is on, a live message on a run channel that came through the circle (at least one hop whose candidates
all lie inside) is hidden as `run_block` ("Spam run"; log: `run_block (fast 18 in 10 min, hop 6 c337 inside)`),
after the geofence. @-mentions and the reply window still get through, and an echo of a stored message is never
dropped.

Messages without a path are hidden too during a run. A packet over 173 bytes (long text, many hops) reaches
RemoteTerm only through the radio's queue, with a hop count but no hops, so whether it came through the circle can't
be told (log: `run_block (fast 18 in 10 min, path unknown)`). Not hidden: messages heard directly (0 hops), old or
startup backlog messages, and the exemptions above. They count for neither trigger.

Differences from the firmware, because RemoteTerm sees things differently:
- **Counted once per packet** (packet hash): RemoteTerm processes a packet again for every route it arrives by.
- **Only live messages**: historical decryption neither counts nor hides.
- **Its own drops** count for slow, never for fast.
- **In memory only**: after a restart it starts at zero.

Settings → Messaging, "Spam Run Block" (off by default): the two triggers (count 0 = that trigger off, otherwise
3 – 100; fast window 1 – 60 min, slow window 1 – 120 min) and the run channels (Public by default). Next to it,
"Spam run since 23:47" while a run is on (`GET /api/settings/spam-run`, polled every 30 s), so missing messages
on Public can be explained. Home Assistant: a binary sensor "Spam run" on the radio device and a "Spam Run
Hidden" count per tracked channel.

**Settings.** `geofence_run_enabled`, `geofence_run_fast_count` / `_minutes`, `geofence_run_slow_count` /
`_minutes`, `geofence_run_channels` (fork migration 16). Code: `app/services/run_block.py` (no database access),
`drop_by_run_block()` and `_start_live_ingest()` in `app/services/messages.py`, `hop_through_circle()` in
`app/services/geofence.py`.

## 30. Which repeater a channel message came from

**Problem.** To see whether your own repeater stops spam that other repeaters pass on, you need to know which
repeater handed each copy to the companion: the last hop of its path.

**What it does.**
- Every channel log line ends in `via <hop> (<name>)`: "Stored channel message", every "Dropped channel message"
  (all filters) and "Dropped replayed channel message". The name is the repeater contact whose key starts with the
  hop; several: the first with a `?`; none: the map import's name as `<name> (map)`, else just the hash. A message
  heard straight from the sender says `via direct`; a 1-byte hop gets no name (too many repeaters share it).
  A dropped message is judged again on every arrival, so each copy already got a line; now each line also says
  where it came from.
- **Repeat arrivals of stored messages** (off by default): a copy of a message that was already stored only adds
  a path. With "Log Every Arrival of a Stored Channel Message" (Settings → Messaging) each copy also gets an INFO
  line: `Heard again: channel message "Ron: test" for 'Public' (msg ID 5012) via 3DD6 (RAK NL-NTO)`; your own
  messages heard back say `own channel message`. Per channel overridable in the channel's filter settings ("Log
  every arrival": Default / On / Off). Historical decryption logs no repeats.

**Settings.** `app_settings.log_channel_repeats`, `channels.log_repeats` (NULL = default; fork migration 17;
`POST /channels/{key}/filters` leaves it unchanged when `log_repeats` isn't sent). Code: `describe_last_hop()` and
`_log_repeat_arrival()` in `app/services/messages.py` (the `via` text is set per ingest in the `_log_via`
ContextVar).

## 31. Home Assistant: repeater telemetry in parts

**Problem.** A repeater's sensors in the Home Assistant MQTT integration all read one state topic. A status read
over a LAN session (§ LAN access) has no LPP sensors, so its message had no `lpp_…` keys: Home Assistant logged a
template warning per LPP sensor ("'dict object' has no attribute 'lpp_voltage_ch1'"), and the stored snapshot had no
LPP sensors either, so the next discovery (a restart) cleared their retained configs and removed the entities until
the hourly collection brought them back. The LPP refresh button, always over LoRa, sent nothing at all.

**What it does.**
- Every repeater status and LPP sensor (contacts' LPP sensors too) gets the template
  `{% if 'lpp_voltage_ch1' in value_json %}{{ value_json.lpp_voltage_ch1 }}{% endif %}`: a message without the key
  renders empty, which Home Assistant ignores for a numeric sensor, so the entity keeps its value, without a warning.
- The repeater payload only holds the status fields the snapshot has (no `null` for missing ones).
- The LPP refresh button sends an LPP-only message for a tracked repeater (scalar sensors; GPS left out, as when
  collecting). It isn't stored in the telemetry history, whose graphs show status reads.
- Discovery takes a repeater's LPP sensors from the newest snapshot that has them
  (`RepeaterTelemetryRepository.get_latest_with_lpp`) when the newest snapshot has none, and replays their last
  values with the newest status.

Code: `_value_template()`, `_repeater_telemetry_payload()` and `_publish_discovery()` in `app/fanout/mqtt_ha.py`;
`repeater_lpp_telemetry` in `app/routers/repeaters.py`. Every message on the topic also resets the 10-hour
`expire_after` of all its sensors, the ignored ones included.

## Suggested upstream issues

Upstream prefers small, comprehensible changes, so these could be filed as separate issues, roughly in this
order (later ones build on earlier ones):

1. Auto-resend: ignore echoes from selected repeaters (section 1)
2. Queued messages on the wrong channel (section 10) — a bug fix, independent of the filters
3. Home Assistant: keep entities across restarts (section 9, second part) — a bug fix
4. `meshcore://` contact link field (section 11)
5. Channel spam filters: replay, age, malformed, 1-byte, repeated hop, with per-channel settings and counters
   (sections 2, 3, 4, 7, 8 counters)
6. Geofence filter with map-imported repeater locations (sections 5, 6)
7. Filter diagnostics: "Why was this kept?" and the filter shield (section 8)
8. Home Assistant per-channel counters (section 9, first part)
9. Saved repeater and room passwords (section 12) — independent of everything else
10. Packet Filter pane (section 13) — useful for anyone running DMC repeater firmware
11. Session login (section 14) and the service worker change (section 15)
12. The meshcore log level and repeat summary (section 19) and the login banner after a reload (section 20,
    first part) — bug fixes that apply to upstream as it is
13. Visualizer legend as its own option (section 18)
14. LNA status (section 16) and repeater CLI over the LAN (section 17) — only useful with repeater firmware that
    has `get radio.fem.rxgain` or the web config portal
15. Messages read in the open conversation coming back unread after a refresh (section 23) — a bug fix
16. Safari drifting sidebar: drop `contain: layout paint` from the scroll areas (section 24), and let the browser size
    the message box (section 25) — bug fixes

Each issue can link to the relevant commits in this fork as a reference implementation.
