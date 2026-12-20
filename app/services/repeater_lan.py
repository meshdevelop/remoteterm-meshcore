"""Reach a repeater's CLI over the LAN through its web config portal.

Repeaters built with the MQTT bridge (ESP32 "observer" firmware, e.g. the DMC /
meshdevelop builds) can join Wi-Fi or Ethernet and serve a web config portal with a
CLI endpoint. When the user switched this on for a repeater (off by default: a
remote repeater can report a link RemoteTerm cannot reach), RemoteTerm:

1. asks the repeater over LoRa for ``get link.status`` (``wifi: connected, IP: …``),
2. asks ``GET http://<ip>/api/status`` whether the portal already runs; only if not,
   sends ``start webconfig`` over LoRa (``still stopping`` is retried once),
3. checks that ``/api/status`` answers with this repeater's ``node_id`` in LAN mode
   before it sends any password there,
4. logs in with the admin password (``POST /api/login``, cookie ``wcs``),
5. then runs CLI batches with ``POST /api/cli`` + polling ``/api/cli/result``.

Anything that fails falls back to LoRa for that batch. The session is closed when
the dashboard is left or logged out, and after ``IDLE_TIMEOUT_S`` without use; the
portal is stopped again (over LoRa), also when it was already running: with LAN
access switched on, RemoteTerm manages the portal (an open portal page in a
browser goes with it).

The admin password used for the LAN login is the one of the last confirmed repeater
login, kept in memory only (``PASSWORD_TTL_S``), or else the saved password.

The firmware has one portal session at a time: logging in here logs out a browser
on the portal page, and the other way round. A 401 makes RemoteTerm log in again.
Traffic is plain HTTP, so only private (RFC 1918 / ULA) addresses are used.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import httpx

if TYPE_CHECKING:
    from app.models import Contact, RepeaterStatusResponse

logger = logging.getLogger(__name__)

IDLE_TIMEOUT_S = 20 * 60  # matches the firmware's sliding session TTL
PASSWORD_TTL_S = 12 * 60 * 60
REAPER_INTERVAL_S = 60.0
HTTP_TIMEOUT_S = 5.0
STATUS_ATTEMPTS = 4  # the portal needs a moment to bind after `start webconfig`
STATUS_RETRY_DELAY_S = 1.0
STOPPING_RETRY_DELAY_S = 3.0
PORTAL_GONE_TIMEOUT_S = 5.0  # wait for the portal to stop before `start ota`
PORTAL_RELEASE_GRACE_S = 0.5  # `Err: webconfig still stopping, retry shortly`
RESULT_POLL_S = 0.15
MAX_BATCH = 24  # firmware WebConfigBatch::kMaxBatch
BUSY_RETRIES = 3

# Commands the portal refuses or cannot answer meaningfully; they always go over LoRa.
_LORA_ONLY_EXACT = {"log", "get acl"}
_LORA_ONLY_PREFIXES = ("start ota", "clock sync", "start webconfig", "stop webconfig")

_LINK_RE = re.compile(
    r"(?:(?P<medium>[a-z]+):\s*)?connected, IP: (?P<ip>\d{1,3}(?:\.\d{1,3}){3})",
    re.IGNORECASE,
)
_STARTED_RE = re.compile(r"WebConfig started: http://(?P<ip>[^/\s]+)/", re.IGNORECASE)


class LanError(Exception):
    """A LAN step failed; the message is shown to the user."""


class _AuthExpired(Exception):
    pass


class _Busy(Exception):
    pass


@dataclass
class LanSession:
    public_key: str
    ip: str
    medium: str | None
    token: str
    password: str
    started_by_us: bool
    last_used: float = field(default_factory=time.monotonic)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


_sessions: dict[str, LanSession] = {}
_passwords: dict[str, tuple[str, float]] = {}
_details: dict[str, str] = {}
_connect_locks: dict[str, asyncio.Lock] = {}
_reaper_task: asyncio.Task | None = None


# ---------------------------------------------------------------------------
# Parsing (pure)
# ---------------------------------------------------------------------------


def parse_link_status(reply: str | None) -> tuple[str | None, str] | None:
    """``(medium, ip)`` from a ``get link.status`` / ``get wifi.status`` reply, else None."""
    if not reply:
        return None
    match = _LINK_RE.search(reply)
    if match is None:
        return None
    medium = match.group("medium")
    return (medium.lower() if medium else None), match.group("ip")


def parse_start_reply(reply: str | None) -> tuple[str, str | None]:
    """Classify a ``start webconfig`` reply.

    ``("started", ip)``, ``("running", None)`` (already running), ``("stopping", None)``
    (a stop is still finishing), ``("setup", None)`` (first-run setup mode: the login
    is a one-time code, not the admin password) or ``("error", message)``.
    """
    if not reply:
        return "error", "no reply to start webconfig"
    text = reply.strip()
    lower = text.lower()
    if "already running" in lower:
        return "running", None
    if "still stopping" in lower:
        return "stopping", None
    match = _STARTED_RE.search(text)
    if match:
        return "started", match.group("ip")
    if "setup" in lower and "http://" in lower:
        return "setup", None
    return "error", text


def is_lan_address(ip: str) -> bool:
    """Private, non-loopback address: the only kind RemoteTerm sends a password to."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return addr.is_private and not addr.is_loopback and not addr.is_unspecified


def lora_only(command: str) -> bool:
    cmd = command.strip()
    return cmd in _LORA_ONLY_EXACT or cmd.startswith(_LORA_ONLY_PREFIXES)


# Telemetry over the LAN. These answer only to local callers (serial, web config),
# never over the mesh, so they exist only on this path.
LAN_STATUS_COMMANDS = ("stats-core", "stats-radio", "stats-packets")


def parse_lan_status(replies: list[str] | None) -> RepeaterStatusResponse | None:
    """The Telemetry pane's numbers from the three ``stats-*`` JSON replies.

    Duplicate counts are not in them and stay None. None when anything is missing
    or not JSON (older firmware answers ``Unknown command``); the caller then uses
    the binary status request over LoRa.
    """
    from app.models import RepeaterStatusResponse

    if not replies or len(replies) != len(LAN_STATUS_COMMANDS):
        return None
    try:
        core, radio, packets = (json.loads(reply) for reply in replies)
        if not all(isinstance(part, dict) for part in (core, radio, packets)):
            return None
        return RepeaterStatusResponse(
            battery_volts=core["battery_mv"] / 1000.0,
            tx_queue_len=core["queue_len"],
            uptime_seconds=core["uptime_secs"],
            full_events=core["errors"],
            noise_floor_dbm=radio["noise_floor"],
            last_rssi_dbm=radio["last_rssi"],
            last_snr_db=radio["last_snr"],
            airtime_seconds=radio["tx_air_secs"],
            rx_airtime_seconds=radio["rx_air_secs"],
            packets_received=packets["recv"],
            packets_sent=packets["sent"],
            sent_flood=packets["flood_tx"],
            sent_direct=packets["direct_tx"],
            recv_flood=packets["flood_rx"],
            recv_direct=packets["direct_rx"],
            recv_errors=packets.get("recv_errors"),
        )
    except (ValueError, KeyError, TypeError):
        return None


def _strip_prompt(reply: str) -> str:
    return reply[2:] if reply.startswith("> ") else reply


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------


def remember_password(public_key: str, password: str) -> None:
    """Keep the password of a confirmed login in memory for the LAN login."""
    if not password:
        return
    key = public_key.lower()
    _passwords[key] = (password, time.monotonic())
    session = _sessions.get(key)
    if session is not None:
        session.password = password


def _stashed_password(public_key: str) -> str | None:
    entry = _passwords.get(public_key)
    if entry is None:
        return None
    password, stored_at = entry
    if time.monotonic() - stored_at > PASSWORD_TTL_S:
        _passwords.pop(public_key, None)
        return None
    return password


def get_session(public_key: str) -> LanSession | None:
    return _sessions.get(public_key.lower())


def get_detail(public_key: str) -> str | None:
    return _details.get(public_key.lower())


def reset_for_tests() -> None:
    global _reaper_task
    _sessions.clear()
    _passwords.clear()
    _details.clear()
    _connect_locks.clear()
    if _reaper_task is not None:
        _reaper_task.cancel()
    _reaper_task = None


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


def _client() -> httpx.AsyncClient:
    # trust_env=False: never route a LAN call (with a password) through a proxy.
    return httpx.AsyncClient(timeout=HTTP_TIMEOUT_S, trust_env=False)


def _cookie(token: str) -> dict[str, str]:
    return {"Cookie": f"wcs={token}"}


async def _check_portal(
    client: httpx.AsyncClient, ip: str, public_key: str, attempts: int = STATUS_ATTEMPTS
) -> None:
    """Wait for the portal and make sure it is this repeater before any password goes there."""
    last_error = "no answer"
    for attempt in range(attempts):
        if attempt:
            await asyncio.sleep(STATUS_RETRY_DELAY_S)
        try:
            response = await client.get(f"http://{ip}/api/status")
        except httpx.HTTPError as exc:
            last_error = type(exc).__name__
            continue
        if response.status_code != 200:
            last_error = f"HTTP {response.status_code}"
            continue
        data = response.json()
        node_id = str(data.get("node_id", "")).lower()
        if node_id != public_key[:16]:
            raise LanError(f"{ip} is a different node ({node_id or 'unknown'}); not logging in")
        if data.get("mode") != "lan":
            raise LanError(f"web config on {ip} is in {data.get('mode')} mode, not LAN mode")
        return
    raise LanError(f"web config on {ip} not reachable ({last_error})")


async def _portal_running(ip: str, public_key: str) -> bool:
    """One quick look whether this repeater's portal already serves on ``ip`` in LAN mode.

    A different node or a non-LAN mode still raises LanError: no password goes there.
    """
    async with _client() as client:
        try:
            await _check_portal(client, ip, public_key, attempts=1)
        except LanError as exc:
            if "not reachable" in str(exc):
                return False
            raise
    return True


async def _login(client: httpx.AsyncClient, ip: str, password: str) -> str:
    try:
        response = await client.post(f"http://{ip}/api/login", json={"password": password})
    except httpx.HTTPError as exc:
        raise LanError(f"login on {ip} failed ({type(exc).__name__})") from exc
    if response.status_code == 401:
        raise LanError("web config refused the admin password")
    if response.status_code == 429:
        raise LanError("web config login locked after failed attempts; try again in 30 s")
    if response.status_code != 200:
        raise LanError(f"web config login failed (HTTP {response.status_code})")
    token = response.cookies.get("wcs")
    if not token:
        raise LanError("web config login gave no session cookie")
    return token


async def _run_chunk(client: httpx.AsyncClient, session: LanSession, cmds: list[str]) -> list[str]:
    reqid = secrets.token_hex(8)
    base = f"http://{session.ip}/api/cli"
    response = await client.post(
        base, json={"reqid": reqid, "cmds": cmds}, headers=_cookie(session.token)
    )
    if response.status_code == 401:
        raise _AuthExpired
    if response.status_code == 409:
        raise _Busy
    if response.status_code != 202:
        raise LanError(f"CLI request refused (HTTP {response.status_code}: {response.text[:120]})")

    replies: list[str] = []
    deadline = time.monotonic() + 10.0 + 2.0 * len(cmds)
    while time.monotonic() < deadline:
        result = await client.get(
            f"{base}/result",
            params={"reqid": reqid, "from": len(replies)},
            headers=_cookie(session.token),
        )
        if result.status_code == 401:
            raise _AuthExpired
        if result.status_code != 200:
            raise LanError(f"CLI result failed (HTTP {result.status_code})")
        data: dict[str, Any] = result.json()
        if data.get("state") == "idle":
            raise LanError("CLI request was lost by the repeater")
        for item in data.get("results", []):
            replies.append(_strip_prompt(str(item.get("reply", ""))))
        if data.get("state") == "done" and len(replies) >= int(data.get("total", len(cmds))):
            return replies
        await asyncio.sleep(RESULT_POLL_S)
    raise LanError("CLI results timed out")


async def _run_batch(session: LanSession, cmds: list[str]) -> list[str]:
    replies: list[str] = []
    async with _client() as client:
        for start in range(0, len(cmds), MAX_BATCH):
            chunk = cmds[start : start + MAX_BATCH]
            relogged = False
            busy = 0
            while True:
                try:
                    replies.extend(await _run_chunk(client, session, chunk))
                    break
                except _AuthExpired:
                    # Someone else logged in on the portal (one session at a time).
                    if relogged:
                        raise LanError("web config keeps refusing the session") from None
                    session.token = await _login(client, session.ip, session.password)
                    relogged = True
                except _Busy:
                    busy += 1
                    if busy > BUSY_RETRIES:
                        raise LanError("web config is busy with another CLI batch") from None
                    await asyncio.sleep(1.0)
    return replies


# ---------------------------------------------------------------------------
# Public workflows
# ---------------------------------------------------------------------------


async def run_commands(contact: Contact, commands: list[str]) -> list[str] | None:
    """Replies over the LAN, one per command; None means "use LoRa"."""
    session = get_session(contact.public_key)
    if session is None or not commands:
        return None
    if any(lora_only(cmd) for cmd in commands):
        return None
    async with session.lock:
        if _sessions.get(session.public_key) is not session:
            return None
        try:
            replies = await _run_batch(session, commands)
        except (LanError, httpx.HTTPError, ValueError) as exc:
            message = str(exc) or type(exc).__name__
            logger.warning(
                "LAN CLI to %s failed, back to LoRa: %s", contact.public_key[:12], message
            )
            _details[session.public_key] = f"LAN connection lost ({message}); using LoRa"
            _sessions.pop(session.public_key, None)
            asyncio.create_task(_stop_over_lora(contact))
            return None
        session.last_used = time.monotonic()
    if len(replies) != len(commands):
        return None
    logger.debug("LAN CLI to %s: %d commands", contact.public_key[:12], len(commands))
    return replies


async def connect(contact: Contact) -> LanSession:
    """Open (or reuse) the LAN session; LoRa is used for discovery and start. Raises LanError."""
    from app.services import server_passwords

    key = contact.public_key.lower()
    lock = _connect_locks.setdefault(key, asyncio.Lock())
    async with lock:
        existing = _sessions.get(key)
        if existing is not None:
            existing.last_used = time.monotonic()
            return existing
        try:
            session = await _connect(contact, key, server_passwords)
        except LanError as exc:
            _details[key] = str(exc)
            logger.warning("LAN connect to repeater %s failed: %s", key[:12], exc)
            raise
        _details.pop(key, None)
        _sessions[key] = session
        _ensure_reaper()
        logger.info(
            "LAN session to repeater %s at %s (%s)", key[:12], session.ip, session.medium or "?"
        )
        return session


async def _connect(contact: Contact, key: str, server_passwords: Any) -> LanSession:
    from app.routers.server_control import batch_cli_fetch

    password = _stashed_password(key)
    if password is None:
        try:
            password = await server_passwords.load_password(key)
        except server_passwords.SavedPasswordUnavailable:
            password = None
    if not password:
        raise LanError("log in with the admin password again to use the LAN")

    link_reply = (
        await batch_cli_fetch(contact, "repeater_lan_link", [("get link.status", "link")])
    )["link"]
    link = parse_link_status(link_reply)
    if link is None:
        raise LanError(f"repeater has no network link ({link_reply or 'no reply'})")
    medium, ip = link
    if not is_lan_address(ip):
        raise LanError(f"{ip} is not a private LAN address")

    started_by_us = False
    if await _portal_running(ip, key):
        logger.info("Web config already running on repeater %s at %s", key[:12], ip)
    else:
        kind, value = await _start_portal(contact, batch_cli_fetch)
        if kind == "error":
            raise LanError(f"start webconfig failed: {value}")
        if kind == "setup":
            await _stop_over_lora(contact)
            raise LanError("web config is in first-run setup; finish that in a browser first")
        started_by_us = kind == "started"
        if kind == "started" and value and is_lan_address(value):
            ip = value

    try:
        async with _client() as client:
            await _check_portal(client, ip, key)
            token = await _login(client, ip, password)
    except LanError:
        if started_by_us:
            await _stop_over_lora(contact)
        raise
    return LanSession(
        public_key=key,
        ip=ip,
        medium=medium,
        token=token,
        password=password,
        started_by_us=started_by_us,
    )


def frees_portal(command: str) -> bool:
    """Commands that take port 80 from the portal or stop it (sent over LoRa)."""
    cmd = command.strip()
    return cmd.startswith(("start ota", "stop webconfig"))


async def release_for_command(contact: Contact, command: str) -> tuple[bool, str | None]:
    """Close the LAN session before a console command that frees the portal.

    Returns ``(send_the_command, note_for_the_console)``.

    ``start ota`` needs port 80, which the portal holds. The user asked for it, so the
    portal is stopped even when RemoteTerm did not start it, and the command is only
    sent once the portal no longer answers (the LoRa stop can get lost, and teardown
    takes a moment). ``stop webconfig`` stops it itself; only the session is closed.
    Either way the dashboard stays on LoRa until the user connects again.
    """
    session = get_session(contact.public_key)
    if not frees_portal(command) or session is None:
        return True, None
    key = contact.public_key.lower()
    cmd = command.strip()
    await disconnect(contact, stop_portal=False)
    _details[key] = f"closed for `{cmd}`; LoRa only until you connect again"
    if cmd.startswith("stop webconfig"):
        return True, "LAN session closed"

    from app.routers.server_control import batch_cli_fetch

    stop_reply = (
        await batch_cli_fetch(contact, "repeater_lan_stop", [("stop webconfig", "stop")])
    )["stop"]
    if await _wait_portal_gone(session.ip):
        return True, "LAN session closed; web config stopped"
    if stop_reply is None:
        return False, (
            "LAN session closed, but `stop webconfig` got no reply over LoRa and web config "
            f"still answers on {session.ip}; `{cmd}` not sent. Try again."
        )
    return False, (
        f"LAN session closed and `stop webconfig` answered `{stop_reply}`, but web config "
        f"still answers on {session.ip} after {PORTAL_GONE_TIMEOUT_S:.0f} s; `{cmd}` not sent."
    )


async def _wait_portal_gone(ip: str) -> bool:
    """True once the portal stops answering (refused, timeout or 503), within a few seconds."""
    deadline = time.monotonic() + PORTAL_GONE_TIMEOUT_S
    async with _client() as client:
        while True:
            try:
                response = await client.get(f"http://{ip}/api/status", timeout=1.0)
                gone = response.status_code == 503
            except httpx.HTTPError:
                gone = True
            if gone:
                # Port 80 is released when teardown finishes, just after the server stops.
                await asyncio.sleep(PORTAL_RELEASE_GRACE_S)
                return True
            if time.monotonic() >= deadline:
                return False
            await asyncio.sleep(0.5)


async def _start_portal(contact: Contact, batch_cli_fetch: Any) -> tuple[str, str | None]:
    """``start webconfig`` over LoRa; once more after a few seconds if a stop is finishing."""
    for attempt in range(2):
        if attempt:
            await asyncio.sleep(STOPPING_RETRY_DELAY_S)
        reply = (
            await batch_cli_fetch(contact, "repeater_lan_start", [("start webconfig", "start")])
        )["start"]
        kind, value = parse_start_reply(reply)
        if kind != "stopping":
            return kind, value
    return "error", "web config is still stopping; try Connect again shortly"


async def disconnect(contact: Contact, *, stop_portal: bool = True) -> None:
    """Log out and stop the portal again (over LoRa), whoever started it.

    ``stop_portal=False`` only when the user's own command already stops it.
    """
    key = contact.public_key.lower()
    session = _sessions.pop(key, None)
    _details.pop(key, None)
    if session is None:
        return
    async with session.lock:
        try:
            async with _client() as client:
                await client.post(f"http://{session.ip}/api/logout", headers=_cookie(session.token))
        except httpx.HTTPError:
            pass
    logger.info("LAN session to repeater %s closed", key[:12])
    if stop_portal:
        await _stop_over_lora(contact)


async def _stop_over_lora(contact: Contact) -> None:
    from app.routers.server_control import batch_cli_fetch

    try:
        await batch_cli_fetch(contact, "repeater_lan_stop", [("stop webconfig", "stop")])
    except Exception as exc:  # radio gone, etc.; the portal keeps running
        logger.warning("Could not stop web config on %s: %s", contact.public_key[:12], exc)


def _ensure_reaper() -> None:
    global _reaper_task
    if _reaper_task is None or _reaper_task.done():
        _reaper_task = asyncio.create_task(_reap_idle_sessions())


async def _reap_idle_sessions() -> None:
    from app.repository import ContactRepository

    while _sessions:
        await asyncio.sleep(REAPER_INTERVAL_S)
        now = time.monotonic()
        for key, session in list(_sessions.items()):
            if now - session.last_used < IDLE_TIMEOUT_S:
                continue
            contact = await ContactRepository.get_by_key(key)
            if contact is None:
                _sessions.pop(key, None)
                continue
            logger.info("LAN session to %s idle for 20 min; closing", key[:12])
            await disconnect(contact)
