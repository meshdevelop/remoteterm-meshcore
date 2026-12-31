import logging
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from app.models import Message, MessagePath
from app.repository import (
    AppSettingsRepository,
    ContactRepository,
    MapRepeaterLocationRepository,
    MessageRepository,
    RawPacketRepository,
)

if TYPE_CHECKING:
    from app.decoder import DecryptedDirectMessage

logger = logging.getLogger(__name__)

# Which channel filter dropped the message being ingested in this task, if any.
# The packet processor resets it before storing a decrypted channel message and
# reads it afterwards, so the raw_packet broadcast can say why the message was
# hidden (packet feed label, visualizer shield).
channel_filter_reason: ContextVar[str | None] = ContextVar("channel_filter_reason", default=None)


@dataclass(frozen=True)
class _LiveIngest:
    """A live channel message being ingested: what the spam run block needs to know."""

    key: str  # packet hash (the same for every route a packet arrives by)
    run_channel: bool


# `via <hop> (<name>)` for the channel message being ingested in this task: appended
# to its log lines. Empty outside packet ingest (the radio's fallback event has no path).
_log_via: ContextVar[str] = ContextVar("_log_via", default="")


def _via() -> str:
    via = _log_via.get()
    return f" {via}" if via else ""


# Set while a live (not historical) channel message is ingested; None otherwise.
_live_ingest: ContextVar[_LiveIngest | None] = ContextVar("_live_ingest", default=None)


async def _record_filtered(**kwargs: Any) -> None:
    """Count a hidden channel message and note the reason for this ingest.

    A live drop by a spam rule also counts for the run block's fast trigger.
    """
    from app.services.run_block import FAST_REASONS, run_block

    reason = kwargs["reason"]
    channel_filter_reason.set(reason)
    await MessageRepository.record_filtered_channel_message(**kwargs)
    live = _live_ingest.get()
    if live is not None and (reason in FAST_REASONS or (reason == "replay" and live.run_channel)):
        run_block.note_hit(kwargs["received_at"], live.key)


BroadcastFn = Callable[..., Any]
LOG_MESSAGE_PREVIEW_LEN = 32


def truncate_for_log(text: str, max_chars: int = LOG_MESSAGE_PREVIEW_LEN) -> str:
    """Return a compact single-line message preview for log output."""
    normalized = " ".join(text.split())
    if len(normalized) <= max_chars:
        return normalized
    return f"{normalized[:max_chars].rstrip()}..."


def _format_channel_log_target(channel_name: str | None, channel_key: str) -> str:
    """Return a human-friendly channel label for logs."""
    return channel_name or channel_key


async def describe_last_hop(path: str | None, path_len: int | None) -> str:
    """`via <hop> (<name>)` for log lines: the repeater this copy was heard from.

    The name comes from repeater contacts whose key starts with the hop (several:
    the first with a `?`), else from the map import as `<name> (map)`. A 1-byte hop
    gets no name: too many repeaters share it. No path: heard straight from the sender.
    """
    from app.path_utils import path_hops

    hops = path_hops(path, path_len) if path else []
    if not hops:
        return "via direct"
    hop = hops[-1]
    label = hop.upper()
    if len(hop) < 4:
        return f"via {label}"
    try:
        names = await ContactRepository.get_repeater_names_by_prefix(hop, limit=2)
        if not names:
            imported = (await MapRepeaterLocationRepository.get_by_prefixes([hop])).get(
                hop.lower(), []
            )
            names = [f"{c.name} (map)" for c in imported[:2] if c.name]
    except Exception:  # a log decoration must never break ingest
        logger.debug("last hop lookup failed", exc_info=True)
        return f"via {label}"
    if not names:
        return f"via {label}"
    if len(names) > 1:
        return f"via {label} ({names[0]}?)"
    return f"via {label} ({names[0]})"


def format_contact_log_target(contact_name: str | None, public_key: str) -> str:
    """Return a human-friendly DM target label for logs."""
    return contact_name or public_key[:12]


def build_message_paths(
    path: str | None,
    received_at: int,
    path_len: int | None = None,
    rssi: int | None = None,
    snr: float | None = None,
) -> list[MessagePath] | None:
    """Build the single-path list used by message payloads."""
    return (
        [
            MessagePath(
                path=path or "", received_at=received_at, path_len=path_len, rssi=rssi, snr=snr
            )
        ]
        if path is not None
        else None
    )


def build_message_model(
    *,
    message_id: int,
    msg_type: str,
    conversation_key: str,
    text: str,
    sender_timestamp: int | None,
    received_at: int,
    paths: list[MessagePath] | None = None,
    txt_type: int = 0,
    signature: str | None = None,
    sender_key: str | None = None,
    outgoing: bool = False,
    acked: int = 0,
    sender_name: str | None = None,
    channel_name: str | None = None,
    packet_id: int | None = None,
    transport_code: int | None = None,
    region: str | None = None,
) -> Message:
    """Build a Message model with the canonical backend payload shape."""
    return Message(
        id=message_id,
        type=msg_type,
        conversation_key=conversation_key,
        text=text,
        sender_timestamp=sender_timestamp,
        received_at=received_at,
        paths=paths,
        txt_type=txt_type,
        signature=signature,
        sender_key=sender_key,
        outgoing=outgoing,
        acked=acked,
        sender_name=sender_name,
        channel_name=channel_name,
        packet_id=packet_id,
        transport_code=transport_code,
        region=region,
    )


def broadcast_message(
    *,
    message: Message,
    broadcast_fn: BroadcastFn,
    realtime: bool | None = None,
    packet_hash: str | None = None,
) -> None:
    """Broadcast a message payload, preserving the caller's broadcast signature."""
    payload = message.model_dump()
    if packet_hash is not None:
        payload["packet_hash"] = packet_hash
    if realtime is None:
        broadcast_fn("message", payload)
    else:
        broadcast_fn("message", payload, realtime=realtime)


async def build_stored_outgoing_channel_message(
    *,
    message_id: int,
    conversation_key: str,
    text: str,
    sender_timestamp: int,
    received_at: int,
    sender_name: str | None,
    sender_key: str | None,
    channel_name: str | None,
) -> Message:
    """Build the current payload for a stored outgoing channel message."""
    acked_count, paths = await MessageRepository.get_ack_and_paths(message_id)
    return build_message_model(
        message_id=message_id,
        msg_type="CHAN",
        conversation_key=conversation_key,
        text=text,
        sender_timestamp=sender_timestamp,
        received_at=received_at,
        paths=paths,
        outgoing=True,
        acked=acked_count,
        sender_name=sender_name,
        sender_key=sender_key,
        channel_name=channel_name,
    )


def broadcast_message_acked(
    *,
    message_id: int,
    ack_count: int,
    paths: list[MessagePath] | None,
    packet_id: int | None,
    broadcast_fn: BroadcastFn,
) -> None:
    """Broadcast a message_acked payload."""
    broadcast_fn(
        "message_acked",
        {
            "message_id": message_id,
            "ack_count": ack_count,
            "paths": [path.model_dump() for path in paths] if paths else [],
            "packet_id": packet_id,
        },
    )


async def increment_ack_and_broadcast(
    *,
    message_id: int,
    broadcast_fn: BroadcastFn,
) -> int:
    """Increment a message's ACK count and broadcast the update."""
    ack_count = await MessageRepository.increment_ack_count(message_id)
    broadcast_fn("message_acked", {"message_id": message_id, "ack_count": ack_count})
    return ack_count


async def reconcile_duplicate_message(
    *,
    existing_msg: Message,
    packet_id: int | None,
    path: str | None,
    received_at: int,
    path_len: int | None,
    rssi: int | None = None,
    snr: float | None = None,
    broadcast_fn: BroadcastFn,
) -> None:
    logger.debug(
        "Duplicate %s for %s (msg_id=%d, outgoing=%s) - adding path",
        existing_msg.type,
        existing_msg.conversation_key[:12],
        existing_msg.id,
        existing_msg.outgoing,
    )

    if path is not None:
        paths = await MessageRepository.add_path(
            existing_msg.id, path, received_at, path_len, rssi=rssi, snr=snr
        )
    else:
        paths = existing_msg.paths or []

    if existing_msg.outgoing and existing_msg.type == "CHAN":
        ack_count = await MessageRepository.increment_ack_count(existing_msg.id)
    else:
        ack_count = existing_msg.acked

    representative_packet_id = (
        existing_msg.packet_id if existing_msg.packet_id is not None else packet_id
    )

    if existing_msg.outgoing or path is not None:
        broadcast_message_acked(
            message_id=existing_msg.id,
            ack_count=ack_count,
            paths=paths,
            packet_id=representative_packet_id,
            broadcast_fn=broadcast_fn,
        )

    if packet_id is not None:
        await RawPacketRepository.mark_decrypted(packet_id, existing_msg.id)


async def handle_duplicate_message(
    *,
    packet_id: int | None,
    msg_type: str,
    conversation_key: str,
    text: str,
    sender_timestamp: int,
    outgoing: bool | None = None,
    path: str | None,
    received_at: int,
    path_len: int | None = None,
    rssi: int | None = None,
    snr: float | None = None,
    broadcast_fn: BroadcastFn,
) -> Message | None:
    """Handle a duplicate message by updating paths/acks on the existing record.

    Returns the stored message it duplicates, or None when it can't be found.
    """
    existing_msg = await MessageRepository.get_by_content(
        msg_type=msg_type,
        conversation_key=conversation_key,
        text=text,
        sender_timestamp=sender_timestamp,
        outgoing=outgoing,
    )
    if not existing_msg:
        label = "message" if msg_type == "CHAN" else "DM"
        logger.warning(
            "Duplicate %s for %s but couldn't find existing",
            label,
            conversation_key[:12],
        )
        return None

    await reconcile_duplicate_message(
        existing_msg=existing_msg,
        packet_id=packet_id,
        path=path,
        received_at=received_at,
        path_len=path_len,
        rssi=rssi,
        snr=snr,
        broadcast_fn=broadcast_fn,
    )
    return existing_msg


async def find_channel_replay(
    *,
    conversation_key: str,
    text: str,
    sender_timestamp: int | None,
    received_at: int,
    channel_name: str | None,
) -> int | None:
    """Return the id of the message an incoming channel message replays, if any.

    Off unless a replay window applies to this channel (global
    ``replay_filter_hours`` or the channel's own). Sender names in channel messages
    are unsigned, so a replay can't be told apart by sender; it is matched on
    channel + exact text + a different sender timestamp within the window.
    """
    from app.services.channel_filters import channel_filters

    hours = (await channel_filters(conversation_key)).replay_hours
    if hours <= 0:
        return None
    original_id = await MessageRepository.find_channel_replay_original(
        conversation_key=conversation_key,
        text=text,
        sender_timestamp=sender_timestamp,
        received_at=received_at,
        window_seconds=hours * 3600,
    )
    if original_id is not None:
        await _record_filtered(
            conversation_key=conversation_key,
            reason="replay",
            text=text,
            sender_timestamp=sender_timestamp,
            received_at=received_at,
        )
        logger.info(
            'Dropped replayed channel message "%s" for %r (replays msg ID %d)%s',
            truncate_for_log(text),
            _format_channel_log_target(channel_name, conversation_key),
            original_id,
            _via(),
        )
    return original_id


async def drop_by_basic_filters(
    *,
    conversation_key: str,
    channel_name: str | None,
    text: str,
    message_text: str,
    sender_timestamp: int | None,
    received_at: int,
    path: str | None = None,
    path_len: int | None = None,
) -> bool:
    """Malformed, 1-byte-path, repeated-hop and message-age checks for an incoming channel message.

    Both compare the sender timestamp with ``received_at`` (the time we heard
    the packet; for historical decryption the original receive time), so a
    re-run judges a message the same way. Invalid UTF-8 never gets here: the
    decoder rejects it.
    """
    from app.services.channel_filters import basic_filter_checks, channel_filters

    filters = await channel_filters(conversation_key)
    checks = basic_filter_checks(
        filters,
        message_text=message_text,
        sender_timestamp=sender_timestamp,
        received_at=received_at,
        path=path,
        path_len=path_len,
    )
    hit = next((check for check in checks if check.hides), None)
    reason = hit.reason if hit else None
    detail = hit.detail if hit else ""
    if reason is None:
        return False
    await _record_filtered(
        conversation_key=conversation_key,
        reason=reason,
        text=text,
        sender_timestamp=sender_timestamp,
        received_at=received_at,
    )
    logger.info(
        'Dropped channel message "%s" for %r: %s (%s)%s',
        truncate_for_log(text),
        _format_channel_log_target(channel_name, conversation_key),
        reason,
        detail,
        _via(),
    )
    return True


async def drop_by_blocked_hop(
    *,
    conversation_key: str,
    channel_name: str | None,
    text: str,
    sender_timestamp: int | None,
    path: str | None,
    path_len: int | None,
    received_at: int,
) -> bool:
    """True when an incoming channel message came through a blocked repeater.

    Only on the channels the geofence is on for. Like the geofence, a message that
    mentions us or arrives within the reply window is kept, and an echo of a message
    we already stored is never dropped (its path still gets recorded).
    """
    from app.path_utils import blocked_hop_in_path
    from app.services.channel_filters import channel_filters
    from app.services.geofence import geofence_exemption

    settings = await AppSettingsRepository.get()
    if not settings.blocked_hops_list or not path:
        return False
    hit = blocked_hop_in_path(path, path_len, settings.blocked_hops_list)
    if hit is None or not (await channel_filters(conversation_key)).geofence:
        return False
    index, hop = hit
    exempt = await geofence_exemption(conversation_key, text, received_at, settings)
    if exempt:
        logger.info(
            "Blocked repeater: kept message through hop %d %s because %s", index, hop, exempt
        )
        return False
    existing = await MessageRepository.get_by_content(
        msg_type="CHAN",
        conversation_key=conversation_key,
        text=text,
        sender_timestamp=sender_timestamp,
    )
    if existing is not None:
        return False
    await _record_filtered(
        conversation_key=conversation_key,
        reason="blocked_hop",
        text=text,
        sender_timestamp=sender_timestamp,
        received_at=received_at,
    )
    logger.info(
        'Dropped channel message "%s" for %r: blocked_hop (hop %d %s)%s',
        truncate_for_log(text),
        _format_channel_log_target(channel_name, conversation_key),
        index,
        hop,
        _via(),
    )
    return True


async def drop_by_geofence(
    *,
    conversation_key: str,
    channel_name: str | None,
    text: str,
    sender_timestamp: int | None,
    path: str | None,
    path_len: int | None,
    received_at: int,
) -> bool:
    """True when an incoming channel message comes from inside the geofence.

    An echo of a message we already stored (ours, or one that came in by a
    route that passed) is never dropped, so its path still gets recorded.
    """
    from app.services.geofence import check_channel_geofence

    origin = await check_channel_geofence(
        conversation_key=conversation_key,
        channel_name=channel_name,
        text=text,
        path=path,
        path_len=path_len,
        received_at=received_at,
    )
    if origin is None:
        return False
    existing = await MessageRepository.get_by_content(
        msg_type="CHAN",
        conversation_key=conversation_key,
        text=text,
        sender_timestamp=sender_timestamp,
    )
    if existing is not None:
        return False
    await _record_filtered(
        conversation_key=conversation_key,
        reason="geofence",
        text=text,
        sender_timestamp=sender_timestamp,
        received_at=received_at,
    )
    logger.info(
        'Dropped channel message "%s" for %r: origin inside the geofence (%d of %d: %s)%s',
        truncate_for_log(text),
        _format_channel_log_target(channel_name, conversation_key),
        origin.inside_votes,
        len(origin.votes),
        origin.describe(),
        _via(),
    )
    return True


async def _log_repeat_arrival(
    existing: Message, channel_name: str | None, conversation_key: str
) -> None:
    """One INFO line per live arrival of a stored channel message, when switched on."""
    from app.services.channel_filters import channel_filters

    if not (await channel_filters(conversation_key)).log_repeats:
        return
    logger.info(
        'Heard again: %schannel message "%s" for %r (msg ID %d)%s',
        "own " if existing.outgoing else "",
        truncate_for_log(existing.text),
        _format_channel_log_target(channel_name, conversation_key),
        existing.id,
        _via(),
    )


async def drop_by_run_block(
    *,
    conversation_key: str,
    channel_name: str | None,
    text: str,
    sender_timestamp: int | None,
    received_at: int,
    through: tuple[int, str] | None,
    path_unknown: bool = False,
) -> bool:
    """True while a spam run is on and this live message came through the circle.

    Only for live messages on the run channels (``through`` is None otherwise).
    ``path_unknown`` is for a message on a run channel that arrived without its path:
    whether it came through the circle can't be told, so it is hidden too. The
    geofence's exemptions apply, and an echo of a stored message is never dropped.
    Its own drops don't count for the fast trigger.
    """
    from app.services.geofence import geofence_exemption
    from app.services.run_block import run_block

    if through is None and not path_unknown:
        return False
    settings = await AppSettingsRepository.get()
    if not run_block.active(received_at, settings):
        return False
    route = f"hop {through[0]} {through[1]}" if through else "path unknown"
    exempt = await geofence_exemption(conversation_key, text, received_at, settings)
    if exempt:
        logger.info("Spam run: kept message (%s) because %s", route, exempt)
        return False
    existing = await MessageRepository.get_by_content(
        msg_type="CHAN",
        conversation_key=conversation_key,
        text=text,
        sender_timestamp=sender_timestamp,
    )
    if existing is not None:
        return False
    fast, slow = run_block.counts(received_at, settings)
    if settings.geofence_run_fast_count and fast >= settings.geofence_run_fast_count:
        cause = f"fast {fast} in {settings.geofence_run_fast_minutes} min"
    else:
        cause = f"slow {slow} in {settings.geofence_run_slow_minutes} min"
    await _record_filtered(
        conversation_key=conversation_key,
        reason="run_block",
        text=text,
        sender_timestamp=sender_timestamp,
        received_at=received_at,
    )
    run_block.note_dropped()
    logger.info(
        'Dropped channel message "%s" for %r: run_block (%s, %s)%s',
        truncate_for_log(text),
        _format_channel_log_target(channel_name, conversation_key),
        cause,
        f"{route} inside" if through else route,
        _via(),
    )
    return True


async def _start_live_ingest(
    *,
    conversation_key: str,
    text: str,
    sender_timestamp: int | None,
    received_at: int,
    path: str | None,
    path_len: int | None,
    packet_hash: str | None,
) -> tuple[_LiveIngest, tuple[int, str] | None]:
    """Note a live message for the run block: through the circle on a run channel?"""
    from app.services.geofence import hop_through_circle
    from app.services.run_block import run_block, run_settings_on

    key = packet_hash or MessageRepository._filtered_hash(text, sender_timestamp)
    settings = await AppSettingsRepository.get()
    run_channel = run_settings_on(settings) and conversation_key in {
        k.upper() for k in settings.geofence_run_channels
    }
    through = None
    if run_channel:
        through = await hop_through_circle(path, path_len, settings)
        if through is not None:
            run_block.note_through(received_at, key)
    return _LiveIngest(key=key, run_channel=run_channel), through


async def create_message_from_decrypted(
    *,
    packet_id: int,
    channel_key: str,
    sender: str | None,
    message_text: str,
    timestamp: int,
    received_at: int | None = None,
    path: str | None = None,
    path_len: int | None = None,
    rssi: int | None = None,
    snr: float | None = None,
    channel_name: str | None = None,
    realtime: bool = True,
    broadcast_fn: BroadcastFn,
    packet_hash: str | None = None,
    transport_code: int | None = None,
    region: str | None = None,
) -> int | None:
    """Store and broadcast a decrypted channel message."""
    received = received_at or int(time.time())
    text = f"{sender}: {message_text}" if sender else message_text
    channel_key_normalized = channel_key.upper()

    # Historical decryption neither counts for the spam run block nor is hidden by it.
    through: tuple[int, str] | None = None
    live: _LiveIngest | None = None
    if realtime:
        live, through = await _start_live_ingest(
            conversation_key=channel_key_normalized,
            text=text,
            sender_timestamp=timestamp,
            received_at=received,
            path=path,
            path_len=path_len,
            packet_hash=packet_hash,
        )
    live_token = _live_ingest.set(live)
    via_token = _log_via.set(await describe_last_hop(path, path_len))
    try:
        return await _ingest_channel_message(
            packet_id=packet_id,
            channel_key_normalized=channel_key_normalized,
            sender=sender,
            message_text=message_text,
            text=text,
            timestamp=timestamp,
            received=received,
            path=path,
            path_len=path_len,
            rssi=rssi,
            snr=snr,
            channel_name=channel_name,
            realtime=realtime,
            broadcast_fn=broadcast_fn,
            packet_hash=packet_hash,
            transport_code=transport_code,
            region=region,
            through=through if live is not None and live.run_channel else None,
        )
    finally:
        _log_via.reset(via_token)
        _live_ingest.reset(live_token)


async def _ingest_channel_message(
    *,
    packet_id: int,
    channel_key_normalized: str,
    sender: str | None,
    message_text: str,
    text: str,
    timestamp: int,
    received: int,
    path: str | None,
    path_len: int | None,
    rssi: int | None,
    snr: float | None,
    channel_name: str | None,
    realtime: bool,
    broadcast_fn: BroadcastFn,
    packet_hash: str | None,
    transport_code: int | None,
    region: str | None,
    through: tuple[int, str] | None,
) -> int | None:

    resolved_sender_key: str | None = None
    if sender:
        candidates = await ContactRepository.get_by_name(sender)
        if len(candidates) == 1:
            resolved_sender_key = candidates[0].public_key

    if await drop_by_basic_filters(
        conversation_key=channel_key_normalized,
        channel_name=channel_name,
        text=text,
        message_text=message_text,
        sender_timestamp=timestamp,
        received_at=received,
        path=path,
        path_len=path_len,
    ):
        return None

    if await drop_by_blocked_hop(
        conversation_key=channel_key_normalized,
        channel_name=channel_name,
        text=text,
        sender_timestamp=timestamp,
        path=path,
        path_len=path_len,
        received_at=received,
    ):
        return None

    replayed_id = await find_channel_replay(
        conversation_key=channel_key_normalized,
        text=text,
        sender_timestamp=timestamp,
        received_at=received,
        channel_name=channel_name,
    )
    if replayed_id is not None:
        # Link the packet to the original so it isn't re-decrypted later and
        # stays traceable in the packet view; the message itself isn't stored.
        await RawPacketRepository.mark_decrypted(packet_id, replayed_id)
        return None

    if await drop_by_geofence(
        conversation_key=channel_key_normalized,
        channel_name=channel_name,
        text=text,
        sender_timestamp=timestamp,
        path=path,
        path_len=path_len,
        received_at=received,
    ):
        # Not stored, broadcast, pushed or fanned out. The raw packet stays in
        # the packet feed (undecrypted); historical decryption filters it again.
        return None

    if await drop_by_run_block(
        conversation_key=channel_key_normalized,
        channel_name=channel_name,
        text=text,
        sender_timestamp=timestamp,
        received_at=received,
        through=through,
    ):
        return None

    msg_id = await MessageRepository.create(
        msg_type="CHAN",
        text=text,
        conversation_key=channel_key_normalized,
        sender_timestamp=timestamp,
        received_at=received,
        path=path,
        path_len=path_len,
        rssi=rssi,
        snr=snr,
        sender_name=sender,
        sender_key=resolved_sender_key,
        transport_code=transport_code,
        region=region,
    )

    if msg_id is None:
        existing = await handle_duplicate_message(
            packet_id=packet_id,
            msg_type="CHAN",
            conversation_key=channel_key_normalized,
            text=text,
            sender_timestamp=timestamp,
            outgoing=None,
            path=path,
            received_at=received,
            path_len=path_len,
            rssi=rssi,
            snr=snr,
            broadcast_fn=broadcast_fn,
        )
        if existing is not None and realtime:
            await _log_repeat_arrival(existing, channel_name, channel_key_normalized)
        return None

    logger.info(
        'Stored channel message "%s" for %r (msg ID %d in chan ID %s)%s',
        truncate_for_log(text),
        _format_channel_log_target(channel_name, channel_key_normalized),
        msg_id,
        channel_key_normalized,
        _via(),
    )
    await RawPacketRepository.mark_decrypted(packet_id, msg_id)

    broadcast_message(
        message=build_message_model(
            message_id=msg_id,
            msg_type="CHAN",
            conversation_key=channel_key_normalized,
            text=text,
            sender_timestamp=timestamp,
            received_at=received,
            paths=build_message_paths(path, received, path_len, rssi=rssi, snr=snr),
            sender_name=sender,
            sender_key=resolved_sender_key,
            channel_name=channel_name,
            packet_id=packet_id,
            transport_code=transport_code,
            region=region,
        ),
        broadcast_fn=broadcast_fn,
        realtime=realtime,
        packet_hash=packet_hash,
    )

    return msg_id


async def backfill_message_regions(known_regions: list[str]) -> dict[str, int]:
    """Re-resolve region scope for stored channel messages that still have a raw packet.

    Region is normally resolved at ingest, so messages stored before the feature
    existed (or before a region was added to the list) carry no region. This walks
    every CHAN message that still has a retained raw packet, recomputes its
    transport code, and persists the resolved region.

    Messages whose raw packet has been purged cannot be re-evaluated.

    Returns counts: ``scanned`` (messages examined), ``scoped`` (transport-routed),
    and ``named`` (matched a known region).
    """
    from app.path_utils import parse_packet_envelope
    from app.region_resolver import resolve_region

    scanned = scoped = named = 0
    async for message_id, raw_bytes in MessageRepository.stream_chan_messages_with_raw():
        scanned += 1
        env = parse_packet_envelope(raw_bytes)
        if env is None or env.transport_codes is None:
            continue
        scoped += 1
        transport_code = env.transport_codes[0]
        region = resolve_region(int(env.payload_type), env.payload, transport_code, known_regions)
        if region:
            named += 1
        await MessageRepository.set_transport_scope(message_id, transport_code, region)

    logger.info("Region backfill complete: scanned=%d scoped=%d named=%d", scanned, scoped, named)
    return {"scanned": scanned, "scoped": scoped, "named": named}


async def create_dm_message_from_decrypted(
    *,
    packet_id: int,
    decrypted: "DecryptedDirectMessage",
    their_public_key: str,
    our_public_key: str | None,
    received_at: int | None = None,
    path: str | None = None,
    path_len: int | None = None,
    rssi: int | None = None,
    snr: float | None = None,
    outgoing: bool = False,
    realtime: bool = True,
    broadcast_fn: BroadcastFn,
    packet_hash: str | None = None,
    transport_code: int | None = None,
    region: str | None = None,
) -> int | None:
    """Store and broadcast a decrypted direct message."""
    from app.services.dm_ingest import ingest_decrypted_direct_message

    message = await ingest_decrypted_direct_message(
        packet_id=packet_id,
        decrypted=decrypted,
        their_public_key=their_public_key,
        received_at=received_at,
        path=path,
        path_len=path_len,
        rssi=rssi,
        snr=snr,
        outgoing=outgoing,
        realtime=realtime,
        broadcast_fn=broadcast_fn,
        packet_hash=packet_hash,
        transport_code=transport_code,
        region=region,
    )
    return message.id if message is not None else None


async def create_fallback_channel_message(
    *,
    conversation_key: str,
    message_text: str,
    sender_timestamp: int,
    received_at: int,
    path: str | None,
    path_len: int | None,
    txt_type: int,
    sender_name: str | None,
    channel_name: str | None,
    broadcast_fn: BroadcastFn,
    live: bool = True,
) -> Message | None:
    """Store and broadcast a CHANNEL_MSG_RECV fallback channel message.

    ``live`` is False for an old or startup backlog message, which the spam run
    block leaves alone.
    """
    conversation_key_normalized = conversation_key.upper()
    text = f"{sender_name}: {message_text}" if sender_name else message_text

    # The companion reports channel messages by slot number only. When a slot
    # was reloaded with another channel since the message was decrypted (TCP
    # radios reload a slot before every send; queued messages are drained at
    # startup), the slot resolves to the wrong channel. A message we already
    # stored on another channel, same text and sender timestamp, is that same
    # message: don't store a copy on the wrong channel.
    twin = await MessageRepository.find_channel_twin_elsewhere(
        conversation_key=conversation_key_normalized,
        text=text,
        sender_timestamp=sender_timestamp,
    )
    if twin is None:
        # Replays the replay filter hid on the right channel have no exact twin
        # (other sender timestamp). With the replay filter on, the same text on
        # another channel within its window is treated the same way.
        hours = (await AppSettingsRepository.get()).replay_filter_hours or 0
        if hours > 0:
            twin = await MessageRepository.find_channel_text_elsewhere(
                conversation_key=conversation_key_normalized,
                text=text,
                around=sender_timestamp,
                window_seconds=hours * 3600,
            )
    if twin is None and await MessageRepository.was_filtered_on_any_channel(
        text=text, sender_timestamp=sender_timestamp
    ):
        # The companion can hand out its message history again (meshcomod keeps a
        # per-client history ring; a new TCP connection slot starts from the oldest
        # entry). Without a path the geofence can't judge such a copy, so a message
        # a filter already hid must not come back this way. Debug level: the radio
        # queues a copy of every message on a loaded channel, so this is routine.
        logger.debug(
            "Skipped fallback channel message for %r: it was already hidden by a filter",
            _format_channel_log_target(channel_name, conversation_key_normalized),
        )
        return None
    if twin is not None:
        logger.warning(
            "Skipped fallback channel message for %r: same message stored as msg ID %d on "
            "channel %s (radio channel slot was reassigned)",
            _format_channel_log_target(channel_name, conversation_key_normalized),
            twin[0],
            twin[1],
        )
        return None

    resolved_sender_key: str | None = None
    if sender_name:
        candidates = await ContactRepository.get_by_name(sender_name)
        if len(candidates) == 1:
            resolved_sender_key = candidates[0].public_key

    if await drop_by_basic_filters(
        conversation_key=conversation_key_normalized,
        channel_name=channel_name,
        text=text,
        message_text=message_text,
        sender_timestamp=sender_timestamp,
        received_at=received_at,
    ):
        return None

    if (
        await find_channel_replay(
            conversation_key=conversation_key_normalized,
            text=text,
            sender_timestamp=sender_timestamp,
            received_at=received_at,
            channel_name=channel_name,
        )
        is not None
    ):
        return None

    if await drop_by_geofence(
        conversation_key=conversation_key_normalized,
        channel_name=channel_name,
        text=text,
        sender_timestamp=sender_timestamp,
        path=path,
        path_len=path_len,
        received_at=received_at,
    ):
        return None

    # A packet too long for the RX log (long text, many hops) arrives only here, with
    # a hop count but no hops. 0 hops: heard from the sender, so not through the circle.
    if live and path is None and path_len != 0:
        run_channels = (await AppSettingsRepository.get()).geofence_run_channels
        if await drop_by_run_block(
            conversation_key=conversation_key_normalized,
            channel_name=channel_name,
            text=text,
            sender_timestamp=sender_timestamp,
            received_at=received_at,
            through=None,
            path_unknown=conversation_key_normalized in {k.upper() for k in run_channels},
        ):
            return None

    msg_id = await MessageRepository.create(
        msg_type="CHAN",
        text=text,
        conversation_key=conversation_key_normalized,
        sender_timestamp=sender_timestamp,
        received_at=received_at,
        path=path,
        path_len=path_len,
        txt_type=txt_type,
        sender_name=sender_name,
        sender_key=resolved_sender_key,
    )
    if msg_id is None:
        if path is None:
            # The RX log already counted this reception; counting the queued copy
            # too would add a false echo to our own messages.
            return None
        await handle_duplicate_message(
            packet_id=None,
            msg_type="CHAN",
            conversation_key=conversation_key_normalized,
            text=text,
            sender_timestamp=sender_timestamp,
            outgoing=None,
            path=path,
            received_at=received_at,
            path_len=path_len,
            broadcast_fn=broadcast_fn,
        )
        return None

    message = build_message_model(
        message_id=msg_id,
        msg_type="CHAN",
        conversation_key=conversation_key_normalized,
        text=text,
        sender_timestamp=sender_timestamp,
        received_at=received_at,
        paths=build_message_paths(path, received_at, path_len),
        txt_type=txt_type,
        sender_name=sender_name,
        sender_key=resolved_sender_key,
        channel_name=channel_name,
    )
    broadcast_message(message=message, broadcast_fn=broadcast_fn)
    return message


async def create_outgoing_direct_message(
    *,
    conversation_key: str,
    text: str,
    sender_timestamp: int,
    received_at: int,
    broadcast_fn: BroadcastFn,
) -> Message | None:
    """Store and broadcast an outgoing direct message."""
    msg_id = await MessageRepository.create(
        msg_type="PRIV",
        text=text,
        conversation_key=conversation_key,
        sender_timestamp=sender_timestamp,
        received_at=received_at,
        outgoing=True,
    )
    if msg_id is None:
        return None

    message = build_message_model(
        message_id=msg_id,
        msg_type="PRIV",
        conversation_key=conversation_key,
        text=text,
        sender_timestamp=sender_timestamp,
        received_at=received_at,
        outgoing=True,
        acked=0,
    )
    broadcast_message(message=message, broadcast_fn=broadcast_fn)
    return message


async def create_outgoing_channel_message(
    *,
    conversation_key: str,
    text: str,
    sender_timestamp: int,
    received_at: int,
    sender_name: str | None,
    sender_key: str | None,
    channel_name: str | None,
    broadcast_fn: BroadcastFn,
    broadcast: bool = True,
) -> Message | None:
    """Store and broadcast an outgoing channel message."""
    msg_id = await MessageRepository.create(
        msg_type="CHAN",
        text=text,
        conversation_key=conversation_key,
        sender_timestamp=sender_timestamp,
        received_at=received_at,
        outgoing=True,
        sender_name=sender_name,
        sender_key=sender_key,
    )
    if msg_id is None:
        return None

    message = await build_stored_outgoing_channel_message(
        message_id=msg_id,
        conversation_key=conversation_key,
        text=text,
        sender_timestamp=sender_timestamp,
        received_at=received_at,
        sender_name=sender_name,
        sender_key=sender_key,
        channel_name=channel_name,
    )
    if broadcast:
        broadcast_message(message=message, broadcast_fn=broadcast_fn)
    return message
