"""Read and parse a DMC-based repeater's packet filter over the CLI.

The DutchMeshCore (DMC) repeater firmware has a packet filter with a `filter`
admin CLI; the meshdevelop fork adds `filter geo`. `filter loop` (the loop check)
was the fork's until DMC built its own on 18 Dec 2026; the fork uses DMC's since
then. Both reply formats are parsed, as repeaters on older firmware stay around.
This module
holds the fixed, read-only command sets the Packet Filter pane sends and turns
the replies into typed responses.

Only the commands listed here are ever sent: nothing from a request decides the
command text. Several `filter ...` commands look like reads but change settings
or reset counters (`filter on`, `filter dryrun on`, `filter geo update`,
`clear stats`, any command with a value); ``FORBIDDEN_PREFIXES`` documents them and
a test checks the sets against it.

Parsing is lenient: one regex per field, a field that doesn't match stays None,
and every reply is also returned raw. The reply formats are DMC's (stable, parsed
by other tools) plus the fork's additions.
"""

import re
from collections.abc import Awaitable, Callable

from app.models import (
    FilterAirGateState,
    FilterAirNeighbour,
    FilterForgedState,
    FilterGeoJumpState,
    FilterGeoRunState,
    FilterGeoState,
    FilterHashStats,
    FilterLoopState,
    FilterPathCount,
    FilterPathStats,
    FilterRunTrigger,
    FilterTotals,
    FilterTypeCount,
    RepeaterFilterDetailsResponse,
    RepeaterFilterForgedListResponse,
    RepeaterFilterResponse,
)

# The basic set, fetched when the pane loads. `filter` comes first and alone
# decides whether the rest is sent (see FILTER_PROBE).
FILTER_PROBE: tuple[str, str] = ("filter", "filter")
FILTER_BASIC_COMMANDS: list[tuple[str, str]] = [
    ("filter stats air", "filter stats air"),
    ("filter stats hops", "filter stats hops"),
    ("filter geo", "filter geo"),
    # Fork firmware from v1.19.0.11; its count is part of the geofence's.
    ("filter geo jump", "filter geo jump"),
    # Not `filter loop`: DMC's reply to that has no count. `filter stats loop` has
    # on/off, the total and the types on every firmware.
    ("filter stats loop", "filter stats loop"),
    # DMC, 25 and 26 Dec 2026; older firmware answers with help text or another
    # stats reply, which doesn't parse, and the row stays hidden.
    ("filter stats forged", "filter stats forged"),
    ("filter stats air gate", "filter stats air gate"),
    # Fork firmware after v1.19.0.11 (`filter geo run`) and DMC's blocked path prefixes.
    ("filter geo run", "filter geo run"),
    ("filter stats path", "filter stats path"),
]
# Fetched only when the user asks for more details.
FILTER_DETAIL_COMMANDS: list[tuple[str, str]] = [
    ("filter hash", "filter hash"),
    ("filter hops", "filter hops"),
    ("filter stats hash", "filter stats hash"),
    ("filter rate", "filter rate"),
    ("filter stats rate", "filter stats rate"),
    ("filter stats geo", "filter stats geo"),
    ("filter geo channel", "filter geo channel"),
    ("filter geo list", "filter geo list"),
    ("filter air", "filter air"),
]

# `filter forged list [from]`: up to 128 hashes, a page per reply. The start of
# the next page comes from the previous reply; MAX pages bounds a confused reply.
FORGED_LIST_COMMAND = "filter forged list"
FORGED_LIST_MAX_PAGES = 12

# Commands that change the repeater. Never part of the sets above.
FORBIDDEN_PREFIXES: tuple[str, ...] = (
    "filter on",
    "filter off",
    "filter reset",
    "filter dryrun on",
    "filter dryrun off",
    "filter geo on",
    "filter geo off",
    "filter geo update",
    "filter geo url",
    "filter geo jump ",  # with any value; the bare command reads
    "filter geo run ",  # with any value; the bare command reads
    "filter path add",
    "filter path remove",
    "filter loop on",
    "filter loop off",
    "filter advert clear",
    "filter forged add",
    "filter forged remove",
    "filter forged clear",
    "filter forged run",
    "filter forged dm ",  # with a value; the bare command reads
    "filter air gate on",
    "filter air gate off",
    "filter air limit",
    "filter air clear",
    "clear stats",
)
FORBIDDEN_WORDS: tuple[str, ...] = ("add", "remove", "clear", "set", "on", "off", "update", "url")

PACKET_TYPE_NAMES: dict[int, str] = {
    0: "REQ",
    1: "RESPONSE",
    2: "TXT_MSG",
    3: "ACK",
    4: "ADVERT",
    5: "GRP_TXT",
    6: "GRP_DATA",
    7: "ANON_REQ",
    8: "PATH",
    9: "TRACE",
    10: "MULTIPART",
    11: "CONTROL",
}

COMMAND_ERROR = "command error"


def type_name(type_number: int) -> str:
    return PACKET_TYPE_NAMES.get(type_number, f"TYPE {type_number:02d}")


def _clean(reply: str | None) -> str | None:
    """Strip a leftover `> ` prompt (on any line) and surrounding whitespace."""
    if reply is None:
        return None
    lines = [re.sub(r"^\s*>\s?", "", line).rstrip() for line in reply.splitlines()]
    text = "\n".join(line for line in lines if line.strip())
    return text.strip() or None


def _int(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def _type_pairs(text: str) -> list[FilterTypeCount]:
    """`05:5 00:1` → per-type counts."""
    return [
        FilterTypeCount(type=int(t), name=type_name(int(t)), count=int(c))
        for t, c in re.findall(r"\b(\d{2}):(\d+)\b", text)
    ]


def is_truncated(reply: str | None) -> bool:
    return reply is not None and reply.rstrip().endswith("..")


def is_command_error(reply: str | None) -> bool:
    return reply is not None and COMMAND_ERROR in reply.lower()


def is_filter_supported(reply: str | None) -> bool | None:
    """True when `filter` answered like DMC firmware, False for anything else, None for no reply."""
    text = _clean(reply)
    if text is None:
        return None
    return re.match(r"^Filter\b", text) is not None and not is_command_error(text)


# --- Basic set ---------------------------------------------------------------


def parse_summary(reply: str | None) -> tuple[bool | None, bool | None, FilterTotals | None]:
    """`Filter on: Blocked [ Hops: 50 | Rate: 0 | ... ] (dry-run)` → (enabled, dry_run, totals)."""
    text = _clean(reply)
    if text is None:
        return None, None, None
    state = re.match(r"^Filter (on|off)\b", text, re.IGNORECASE)
    enabled = state.group(1).lower() == "on" if state else None
    dry_run = "dry-run" in text.lower() if state else None
    bracket = re.search(r"\[(.*)\]", text)
    totals = None
    if bracket:
        found = {k.lower(): int(v) for k, v in re.findall(r"(\w+):\s*(\d+)", bracket.group(1))}
        totals = FilterTotals(
            hops=found.get("hops"),
            rate=found.get("rate"),
            channel=found.get("channel"),
            hash=found.get("hash"),
            malformed=found.get("malformed"),
        )
    return enabled, dry_run, totals


def parse_hop_limits(reply: str | None) -> list[FilterTypeCount]:
    """`[TYPE: MAX_HOPS]` + `05: 8` lines."""
    text = _clean(reply) or ""
    return [
        FilterTypeCount(type=int(t), name=type_name(int(t)), limit=int(limit))
        for t, limit in re.findall(r"^(\d{2}):\s*(\d+)\s*$", text, re.MULTILINE)
    ]


def parse_hop_drops(reply: str | None) -> list[FilterTypeCount]:
    """`[TYPE: DROPS(MAX)]` + `00: 32(8)` lines."""
    text = _clean(reply) or ""
    return [
        FilterTypeCount(type=int(t), name=type_name(int(t)), count=int(drops), limit=int(limit))
        for t, drops, limit in re.findall(r"^(\d{2}):\s*(\d+)\((\d+)\)", text, re.MULTILINE)
    ]


def parse_hash_stats(reply: str | None) -> FilterHashStats | None:
    """`Blocked 7 [1B:7 2B:0 3B:0]` + `Top types: 05:5 00:1 04:1`."""
    text = _clean(reply)
    if text is None:
        return None
    blocked = re.search(r"Blocked (\d+)", text)
    if not blocked:
        return None
    sizes = re.search(r"1B:(\d+)\s+2B:(\d+)\s+3B:(\d+)", text)
    top = re.search(r"Top types:(.*)$", text, re.MULTILINE)
    return FilterHashStats(
        blocked=int(blocked.group(1)),
        one_byte=int(sizes.group(1)) if sizes else None,
        two_byte=int(sizes.group(2)) if sizes else None,
        three_byte=int(sizes.group(3)) if sizes else None,
        top_types=_type_pairs(top.group(1)) if top else [],
    )


def parse_geo(status_reply: str | None, stats_reply: str | None) -> FilterGeoState | None:
    """`filter geo` + `filter stats geo` (fork firmware)."""
    status = _clean(status_reply)
    stats = _clean(stats_reply)
    geo = FilterGeoState()
    matched = False

    if status and (m := re.match(r"^Geo: (on|off)\b", status)):
        matched = True
        geo.enabled = m.group(1) == "on"
        # A build with the prefix list only: `Geo: on prefix list, list 40, …`.
        geo.prefix_list = bool(re.match(r"^Geo: (?:on|off) prefix list\b", status))
        if c := re.search(r"(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?) (\d+(?:\.\d+)?)km", status):
            geo.lat, geo.lon, geo.radius_km = float(c[1]), float(c[2]), float(c[3])
        if lst := re.search(r"\blist (\d+)", status):
            geo.list_size = int(lst[1])
        if d := re.search(r"dropped (\d+) of (\d+)", status):
            geo.dropped, geo.judged = int(d[1]), int(d[2])
        if ch := re.search(r", ch (.+)$", status):
            geo.channels = ch[1].strip()

    if stats and (m := re.match(r"^Geo stats: (active|inactive)\b", stats)):
        matched = True
        geo.active = m.group(1) == "active"
        if c := re.search(r"\bchecked (\d+),", stats):
            geo.checked = int(c[1])
        if j := re.search(r"\bjudged (\d+)", stats):
            geo.judged = int(j[1])
        if d := re.search(r"(?:would drop|dropped) (\d+)", stats):
            geo.dropped = int(d[1])
        if lst := re.search(r"\blist (\d+)", stats):
            geo.list_size = int(lst[1])

    return geo if matched else None


def parse_geo_jump(reply: str | None) -> FilterGeoJumpState | None:
    """`Geo: jump 25km, dropped 3`; `Geo: jump off` (fork firmware from v1.19.0.11)."""
    text = _clean(reply)
    if text is None:
        return None
    if re.match(r"^Geo: jump off\s*$", text):
        return FilterGeoJumpState(enabled=False)
    if m := re.match(r"^Geo: jump (\d+(?:\.\d+)?)km, dropped (\d+)", text):
        return FilterGeoJumpState(enabled=True, km=float(m[1]), dropped=int(m[2]))
    return None


def _run_trigger(text: str, name: str) -> tuple[bool, FilterRunTrigger | None]:
    """(found, trigger) for `fast 10/10m now 18` / `fast off`; trigger None when off."""
    if re.search(rf"\b{name} off\b", text):
        return True, None
    if m := re.search(rf"\b{name} (\d+)/(\d+)m now (\d+)(\+)?", text):
        return True, FilterRunTrigger(
            count=int(m[1]), minutes=int(m[2]), now=int(m[3]), now_capped=bool(m[4])
        )
    return False, None


def parse_geo_run(reply: str | None) -> FilterGeoRunState | None:
    """`Geo: run off`; `Geo: run idle|inactive|ACTIVE 12m, fast 10/10m now 2, slow …, ch Public`.

    Fork firmware after v1.19.0.11. Help text or a command error on older firmware
    doesn't match, so the row stays hidden.
    """
    text = _clean(reply)
    if text is None:
        return None
    if re.match(r"^Geo: run off\s*$", text):
        return FilterGeoRunState(enabled=False, state="off")
    m = re.match(r"^Geo: run (idle|inactive|ACTIVE)(?: (\d+)([mh]))?", text)
    if not m:
        return None
    run = FilterGeoRunState(enabled=True, state=m[1].lower())
    if m[2]:
        run.active_minutes = int(m[2]) * (60 if m[3] == "h" else 1)
    _, run.fast = _run_trigger(text, "fast")
    _, run.slow = _run_trigger(text, "slow")
    if d := re.search(r"\bdropped (\d+)", text):
        run.dropped = int(d[1])
    if r := re.search(r"\bruns (\d+)", text):
        run.runs = int(r[1])
    if c := re.search(r"\bch (.*)$", text):
        channels = c[1].strip()
        if channels.endswith(" +") or channels == "+":
            run.channels_cut = True
            channels = channels[:-1].strip()
        run.channels = [ch.strip() for ch in channels.split(",") if ch.strip()]
    return run


def parse_path_stats(reply: str | None) -> FilterPathStats | None:
    """`C337: 412, 8BF0: 88` (DMC `filter stats path`); None for `None` or no match."""
    text = _clean(reply)
    if text is None or text == "None":
        return None
    first = text.splitlines()[0]
    pairs = re.findall(r"(?:^|,)\s*([0-9A-Fa-f]{2,6}): (\d+)", first)
    if not pairs:
        return None
    prefixes = [FilterPathCount(hash=h.upper(), count=int(n)) for h, n in pairs]
    return FilterPathStats(total=sum(p.count for p in prefixes), prefixes=prefixes)


def parse_loop(reply: str | None) -> FilterLoopState | None:
    """`filter stats loop`, in DMC's format (since 18 Dec 2026) or the older fork's.

    None when nothing matches: firmware without a loop check answers with a command
    error or, for `filter stats loop`, with the `filter stats` help text.
    """
    text = _clean(reply)
    if text is None:
        return None
    # DMC, and the fork from 217acca on
    if m := re.match(r"^Filter: loop check (on|off)(?:, no loops dropped)?\s*$", text):
        return FilterLoopState(enabled=m[1] == "on", dropped=0)
    if m := re.match(r"^Loop check (on|off): dropped (\d+)", text):
        types = re.search(r"^\s*Types:(.*)$", text, re.MULTILINE)
        return FilterLoopState(
            enabled=m[1] == "on",
            dropped=int(m[2]),
            top_types=_type_pairs(types[1]) if types else [],
        )
    # fork up to rmb-v1.19.0.6 / 43fad02
    if m := re.match(r"^Loop stats: (on|off), (?:would drop|dropped) (\d+)(?:, top (.*))?", text):
        return FilterLoopState(
            enabled=m[1] == "on", dropped=int(m[2]), top_types=_type_pairs(m[3] or "")
        )
    return None


def parse_forged(reply: str | None) -> FilterForgedState | None:
    """`Forged: 52 hashes, run 3, dropped 17`; `Filter: forged list empty, inactive`.

    Since DMC's `filter forged dm` (30 Dec 2026) a second line follows a non-empty
    list: `Direct messages: on, dropped 4`. Those drops are not in the first line's.
    """
    text = _clean(reply)
    if text is None:
        return None
    if re.match(r"^Filter: forged list empty", text):
        return FilterForgedState(active=False, hashes=0)
    if m := re.match(r"^Forged: (\d+) hash(?:es)?, run (\d+), dropped (\d+)", text):
        state = FilterForgedState(active=True, hashes=int(m[1]), run=int(m[2]), dropped=int(m[3]))
        if dm := re.search(r"^\s*Direct messages: (on|off), dropped (\d+)", text, re.MULTILINE):
            state.dm_enabled = dm[1] == "on"
            state.dm_dropped = int(dm[2])
        return state
    return None


def parse_air_gate(reply: str | None) -> FilterAirGateState | None:
    """`Air gate: on, limit 10%, dropped 17, over limit 2: A1B2, C3D4`."""
    text = _clean(reply)
    if text is None:
        return None
    m = re.match(
        r"^Air gate: (on|off), limit (\S+?), dropped (\d+), over limit (\d+)(?::\s*(.*))?$", text
    )
    if not m:
        return None
    return FilterAirGateState(
        enabled=m[1] == "on",
        limit=m[2],
        dropped=int(m[3]),
        over_count=int(m[4]),
        over_limit=re.findall(r"\b([0-9A-Fa-f]{4})\b", m[5] or ""),
    )


def parse_air(reply: str | None) -> tuple[str | None, bool | None, list[FilterAirNeighbour] | None]:
    """`Air: limit 10%, gate off` + `A1B2 11.4% over, C3D4 4.1%` → (limit, gate, neighbours)."""
    text = _clean(reply)
    if text is None:
        return None, None, None
    m = re.match(r"^Air: limit (\S+?), gate (on|off)\b", text)
    if not m:
        return None, None, None
    neighbours = [
        FilterAirNeighbour(hash=h.upper(), percent=float(p), over=bool(over))
        for h, p, over in re.findall(r"\b([0-9A-Fa-f]{4}) (\d+(?:\.\d+)?)%( over)?", text)
    ]
    return m[1], m[2] == "on", neighbours


def parse_forged_page(reply: str | None) -> tuple[list[str], int | None] | None:
    """One `filter forged list` reply → (hashes, start of the next page or None).

    `011E,01C8,0490,more: 30`; `None` for an empty list. None when it doesn't parse
    (no reply, a command error, firmware without the rule).
    """
    text = _clean(reply)
    if text is None:
        return None
    if text == "None":
        return [], None
    more = re.search(r",?\s*more: (\d+)\s*$", text)
    body = text[: more.start()] if more else text
    parts = [p.strip() for p in body.split(",") if p.strip()]
    if not parts or not all(re.fullmatch(r"[0-9A-Fa-f]{4}|[0-9A-Fa-f]{6}", p) for p in parts):
        return None
    return [p.upper() for p in parts], int(more[1]) if more else None


def forged_page_command(start: int) -> str:
    return FORGED_LIST_COMMAND if start <= 1 else f"{FORGED_LIST_COMMAND} {int(start)}"


async def fetch_forged_list(
    fetch_page: Callable[[str], Awaitable[str | None]], *, via_lan: bool
) -> RepeaterFilterForgedListResponse:
    """Read the whole list page by page with ``fetch_page(command) -> reply``."""
    hashes: list[str] = []
    start = 1
    for _ in range(FORGED_LIST_MAX_PAGES):
        page = parse_forged_page(await fetch_page(forged_page_command(start)))
        if page is None:
            return RepeaterFilterForgedListResponse(hashes=hashes, complete=False, via_lan=via_lan)
        found, next_start = page
        hashes.extend(found)
        if next_start is None:
            return RepeaterFilterForgedListResponse(hashes=hashes, complete=True, via_lan=via_lan)
        if next_start <= start:
            break
        start = next_start
    return RepeaterFilterForgedListResponse(hashes=hashes, complete=False, via_lan=via_lan)


def parse_saved_airtime(reply: str | None) -> int | None:
    """`Filter: saved airtime 52310 ms (52s)` → 52310; `no airtime saved yet` → 0."""
    text = _clean(reply) or ""
    if air := re.search(r"saved airtime (\d+) ms", text):
        return int(air[1])
    if "no airtime saved" in text.lower():
        return 0
    return None


def build_filter_response(raw: dict[str, str | None]) -> RepeaterFilterResponse:
    """Parse the replies of FILTER_PROBE (+ FILTER_BASIC_COMMANDS when sent)."""
    cleaned = {cmd: _clean(reply) for cmd, reply in raw.items()}
    truncated = [cmd for cmd, reply in raw.items() if is_truncated(reply)]
    supported = is_filter_supported(raw.get("filter"))
    if not supported:
        return RepeaterFilterResponse(supported=supported, raw=cleaned, truncated=truncated)

    enabled, dry_run, totals = parse_summary(raw.get("filter"))
    # The geofence is the fork's own; the loop check is DMC's too since 18 Dec 2026.
    geo_reply = raw.get("filter geo")
    if is_command_error(geo_reply):
        fork_available: bool | None = False
    elif geo_reply is not None:
        fork_available = True
    else:
        fork_available = None

    return RepeaterFilterResponse(
        supported=True,
        enabled=enabled,
        dry_run=dry_run,
        totals=totals,
        saved_airtime_ms=parse_saved_airtime(raw.get("filter stats air")),
        hop_drops=parse_hop_drops(raw.get("filter stats hops")),
        fork_available=fork_available,
        geo=None if fork_available is False else parse_geo(raw.get("filter geo"), None),
        geo_jump=parse_geo_jump(raw.get("filter geo jump")),
        geo_run=parse_geo_run(raw.get("filter geo run")),
        path_block=parse_path_stats(raw.get("filter stats path")),
        loop=parse_loop(raw.get("filter stats loop")),
        forged=parse_forged(raw.get("filter stats forged")),
        air_gate=parse_air_gate(raw.get("filter stats air gate")),
        raw=cleaned,
        truncated=truncated,
    )


# --- On-demand details -------------------------------------------------------


def parse_rate_limits(reply: str | None) -> list[FilterTypeCount]:
    """`[TYPE: LIMIT,SECS,SOFT]` + `05: 20,60,1` lines."""
    text = _clean(reply) or ""
    return [
        FilterTypeCount(
            type=int(t), name=type_name(int(t)), limit=int(limit), secs=int(secs), soft=soft
        )
        for t, limit, secs, soft in re.findall(
            r"^(\d{2}):\s*(\d+)\s*,\s*(\d+)\s*,\s*(\S+)\s*$", text, re.MULTILINE
        )
    ]


def parse_rate_drops(reply: str | None) -> list[FilterTypeCount]:
    """`[TYPE: DROPS(LIMIT/SECS)]` + `05: 3(20/60)` lines."""
    text = _clean(reply) or ""
    return [
        FilterTypeCount(
            type=int(t), name=type_name(int(t)), count=int(d), limit=int(limit), secs=int(secs)
        )
        for t, d, limit, secs in re.findall(r"^(\d{2}):\s*(\d+)\((\d+)/(\d+)\)", text, re.MULTILINE)
    ]


def build_filter_details(raw: dict[str, str | None]) -> RepeaterFilterDetailsResponse:
    cleaned = {cmd: _clean(reply) for cmd, reply in raw.items()}
    hash_reply = cleaned.get("filter hash") or ""
    min_hash = re.search(r"minimal (\d+) bytes?", hash_reply)
    channels = re.match(r"^Geo: channels (.+)$", cleaned.get("filter geo channel") or "")
    geo_list = re.match(r"^Geo: (list .+)$", cleaned.get("filter geo list") or "")
    air_limit, air_gate, air_neighbours = parse_air(raw.get("filter air"))

    return RepeaterFilterDetailsResponse(
        min_hash_bytes=_int(min_hash[1]) if min_hash else None,
        hop_limits=parse_hop_limits(raw.get("filter hops")),
        hash=parse_hash_stats(raw.get("filter stats hash")),
        rate_limits=parse_rate_limits(raw.get("filter rate")),
        rate_drops=parse_rate_drops(raw.get("filter stats rate")),
        rate_drops_none="no rate drops" in (cleaned.get("filter stats rate") or "").lower(),
        geo_stats=parse_geo(None, raw.get("filter stats geo")),
        geo_channels=channels[1].strip() if channels else None,
        geo_list=geo_list[1].strip() if geo_list else None,
        air_limit=air_limit,
        air_gate_enabled=air_gate,
        air_neighbours=air_neighbours,
        raw=cleaned,
        truncated=[cmd for cmd, reply in raw.items() if is_truncated(reply)],
    )
