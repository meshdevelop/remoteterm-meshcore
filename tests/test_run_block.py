"""Spam run block: while a spam run is on, hide what comes through the circle."""

from unittest.mock import patch

import pytest
from fastapi import HTTPException

from app.models import CONTACT_TYPE_REPEATER, AppSettings, ContactUpsert
from app.repository import (
    AppSettingsRepository,
    ChannelRepository,
    ContactRepository,
    MessageRepository,
    RawPacketRepository,
)
from app.services.run_block import RunBlock, run_block

PUBLIC = "8B3387E9C5CDEA6AC9E5EDBAA115CD72"
OTHER = "0123456789ABCDEF0123456789ABCDEF"
T0 = 1_800_000_000
MINUTE = 60

AMSTERDAM = (52.37, 4.90)
DIEMEN = (52.34, 4.96)  # ~5 km
GRONINGEN = (53.22, 6.57)  # ~146 km
INSIDE_KEY = "c337" + "11" * 30
OUTSIDE_KEY = "9a71" + "22" * 30
THROUGH_PATH = "9a71c337"  # outside, then a hop inside: came through the circle
OUTSIDE_PATH = "9a719a71"


def _settings(**overrides) -> AppSettings:
    base = {
        "geofence_run_enabled": True,
        "geofence_run_fast_count": 3,
        "geofence_run_fast_minutes": 10,
        "geofence_run_slow_count": 5,
        "geofence_run_slow_minutes": 30,
        "geofence_run_channels": [PUBLIC],
    }
    base.update(overrides)
    return AppSettings(**base)


class TestRunBlockCounts:
    def test_fast_below_and_at_the_threshold(self):
        rb = RunBlock()
        settings = _settings()
        rb.note_hit(T0, "a")
        rb.note_hit(T0 + 1, "b")
        assert not rb.active(T0 + 2, settings)
        rb.note_hit(T0 + 2, "c")
        assert rb.active(T0 + 2, settings)
        assert rb.status(T0 + 2, settings).since == T0 + 2

    def test_expired_times_drop_out_and_the_run_ends(self):
        rb = RunBlock()
        settings = _settings()
        for i, key in enumerate("abc"):
            rb.note_hit(T0 + i, key)
        assert rb.active(T0 + 5, settings)
        assert not rb.active(T0 + 10 * MINUTE + 1, settings)
        assert rb.status(T0 + 10 * MINUTE + 1, settings).since is None
        assert rb.runs == 1

    def test_same_packet_by_three_routes_counts_once(self):
        rb = RunBlock()
        settings = _settings()
        for _ in range(3):
            rb.note_hit(T0, "same-packet")
            rb.note_through(T0, "same-packet")
        assert rb.counts(T0, settings) == (1, 1)
        assert not rb.active(T0, settings)

    def test_slow_trigger(self):
        rb = RunBlock()
        settings = _settings()
        for i in range(4):
            rb.note_through(T0 + i * MINUTE, f"p{i}")
        assert not rb.active(T0 + 5 * MINUTE, settings)
        rb.note_through(T0 + 5 * MINUTE, "p5")
        assert rb.active(T0 + 5 * MINUTE, settings)

    def test_a_trigger_at_zero_is_off(self):
        rb = RunBlock()
        settings = _settings(geofence_run_fast_count=0)
        for i, key in enumerate("abcdef"):
            rb.note_hit(T0 + i, key)
        assert not rb.active(T0 + 10, settings)

    def test_switched_off(self):
        rb = RunBlock()
        for i, key in enumerate("abc"):
            rb.note_hit(T0 + i, key)
        assert not rb.active(T0 + 5, _settings(geofence_run_enabled=False))
        assert not rb.active(T0 + 5, _settings(geofence_run_channels=[]))


async def _send(
    mock_broadcast,
    text: str,
    path: str,
    *,
    key: str = PUBLIC,
    at: int = T0,
    packet_hash: str | None = None,
    realtime: bool = True,
):
    from app.packet_processor import create_message_from_decrypted

    packet_id, _ = await RawPacketRepository.create(f"pkt-{key}-{text}-{path}".encode(), at)
    with patch("app.packet_processor.broadcast_event", mock_broadcast):
        return await create_message_from_decrypted(
            packet_id=packet_id,
            channel_key=key,
            sender="Bassie",
            message_text=text,
            timestamp=at,
            received_at=at,
            path=path,
            path_len=len(path) // 4,
            channel_name="Public",
            packet_hash=packet_hash or f"h-{text}",
            realtime=realtime,
        )


@pytest.fixture
async def run_on(test_db):
    await AppSettingsRepository.update(
        geofence_lat=AMSTERDAM[0],
        geofence_lon=AMSTERDAM[1],
        geofence_radius_km=15,
        geofence_reply_window_minutes=5,
        geofence_run_enabled=True,
        geofence_run_fast_count=3,
        geofence_run_fast_minutes=10,
        geofence_run_slow_count=0,
        geofence_run_slow_minutes=30,
        geofence_run_channels=[PUBLIC],
        # A hit for the fast trigger: messages through a blocked repeater
        blocked_hops_list=["BBBB"],
    )
    for key, name in ((PUBLIC, "Public"), (OTHER, "#test")):
        await ChannelRepository.upsert(key=key, name=name)
        await ChannelRepository.update_filters(
            key, geofence=True, replay_hours=None, age_minutes=None, malformed=None
        )
    for key, name, loc in (
        (INSIDE_KEY, "C337 Amsterdam", DIEMEN),
        (OUTSIDE_KEY, "9A71 Groningen", GRONINGEN),
    ):
        await ContactRepository.upsert(
            ContactUpsert(
                public_key=key, name=name, type=CONTACT_TYPE_REPEATER, lat=loc[0], lon=loc[1]
            )
        )


async def _start_run(mock_broadcast, at: int = T0) -> None:
    for i in range(3):
        await _send(mock_broadcast, f"spam {i}", "9a71bbbb", at=at + i)
    assert run_block.active(at + 3, await AppSettingsRepository.get())


@pytest.mark.asyncio
async def test_hides_messages_through_the_circle_during_a_run(run_on, captured_broadcasts):
    _, mock_broadcast = captured_broadcasts
    assert await _send(mock_broadcast, "before", THROUGH_PATH, at=T0 - 60) is not None
    await _start_run(mock_broadcast)

    assert await _send(mock_broadcast, "during", THROUGH_PATH, at=T0 + 5) is None
    assert await _send(mock_broadcast, "not through", OUTSIDE_PATH, at=T0 + 6) is not None
    assert await _send(mock_broadcast, "other channel", THROUGH_PATH, key=OTHER, at=T0 + 7)
    counts = await MessageRepository.get_filtered_channel_counts(PUBLIC)
    assert counts["run_block"]["all_time"] == 1
    assert run_block.dropped == 1


@pytest.mark.asyncio
async def test_run_drops_do_not_count_for_fast(run_on, captured_broadcasts):
    _, mock_broadcast = captured_broadcasts
    await _start_run(mock_broadcast)
    for i in range(5):
        await _send(mock_broadcast, f"during {i}", THROUGH_PATH, at=T0 + 10 + i)
    fast, _ = run_block.counts(T0 + 20, await AppSettingsRepository.get())
    assert fast == 3


@pytest.mark.asyncio
async def test_same_packet_by_three_routes_counts_once(run_on, captured_broadcasts):
    _, mock_broadcast = captured_broadcasts
    for path in ("9a71bbbb", "bbbb9a71", "9a719a71bbbb"):
        await _send(mock_broadcast, "spam", path, packet_hash="one-packet")
    fast, _ = run_block.counts(T0 + 1, await AppSettingsRepository.get())
    assert fast == 1


@pytest.mark.asyncio
async def test_mention_and_reply_window_get_through(run_on, captured_broadcasts):
    _, mock_broadcast = captured_broadcasts
    await _start_run(mock_broadcast)
    with patch("app.services.geofence._current_radio_name", return_value="TenBoer"):
        assert await _send(mock_broadcast, "hoi @[TenBoer]", THROUGH_PATH, at=T0 + 5)
    await MessageRepository.create(
        msg_type="CHAN",
        text="TenBoer: test",
        conversation_key=PUBLIC,
        sender_timestamp=T0 + 6,
        received_at=T0 + 6,
        outgoing=True,
    )
    assert await _send(mock_broadcast, "answer", THROUGH_PATH, at=T0 + 7) is not None


@pytest.mark.asyncio
async def test_historical_decryption_neither_counts_nor_hides(run_on, captured_broadcasts):
    _, mock_broadcast = captured_broadcasts
    for i in range(3):
        await _send(mock_broadcast, f"old spam {i}", "9a71bbbb", at=T0 + i, realtime=False)
    assert not run_block.active(T0 + 3, await AppSettingsRepository.get())

    await _start_run(mock_broadcast, at=T0 + 10)
    assert await _send(mock_broadcast, "old", THROUGH_PATH, at=T0 + 14, realtime=False)


@pytest.mark.asyncio
async def test_slow_counts_messages_through_the_circle(run_on, captured_broadcasts):
    _, mock_broadcast = captured_broadcasts
    await AppSettingsRepository.update(geofence_run_fast_count=0, geofence_run_slow_count=3)
    for i in range(2):
        assert await _send(mock_broadcast, f"m{i}", THROUGH_PATH, at=T0 + i) is not None
    # The third message through the circle starts the run, and is the first one hidden
    assert await _send(mock_broadcast, "third", THROUGH_PATH, at=T0 + 2) is None
    assert await _send(mock_broadcast, "fourth", THROUGH_PATH, at=T0 + 3) is None
    # The run block's own drops still count as messages through the circle
    _, slow = run_block.counts(T0 + 3, await AppSettingsRepository.get())
    assert slow == 4


@pytest.mark.asyncio
async def test_replay_counts_on_run_channels_only(run_on, captured_broadcasts):
    _, mock_broadcast = captured_broadcasts
    await AppSettingsRepository.update(replay_filter_hours=1)
    await _send(mock_broadcast, "Test", OUTSIDE_PATH, key=OTHER, at=T0)
    await _send(mock_broadcast, "Test", OUTSIDE_PATH, key=OTHER, at=T0 + 1, packet_hash="r2")
    settings = await AppSettingsRepository.get()
    assert run_block.counts(T0 + 2, settings)[0] == 0
    await _send(mock_broadcast, "Spam", OUTSIDE_PATH, at=T0 + 3)
    await _send(mock_broadcast, "Spam", OUTSIDE_PATH, at=T0 + 4, packet_hash="r4")
    assert run_block.counts(T0 + 5, settings)[0] == 1


@pytest.mark.asyncio
async def test_status_endpoint(run_on, captured_broadcasts):
    from app.routers.settings import get_spam_run_status

    status = await get_spam_run_status()
    assert status.enabled is True
    assert status.active is False


@pytest.mark.asyncio
async def test_settings_limits(test_db):
    from pydantic import ValidationError

    from app.routers.settings import AppSettingsUpdate, update_settings

    saved = await update_settings(
        AppSettingsUpdate(
            geofence_run_enabled=True,
            geofence_run_fast_count=0,
            geofence_run_slow_count=100,
            geofence_run_channels=[PUBLIC.lower(), PUBLIC],
        )
    )
    assert saved.geofence_run_fast_count == 0
    assert saved.geofence_run_channels == [PUBLIC]
    for bad in (
        {"geofence_run_fast_count": 2},
        {"geofence_run_slow_count": 101},
        {"geofence_run_fast_minutes": 61},
        {"geofence_run_slow_minutes": 0},
        {"geofence_run_channels": ["Public"]},
    ):
        with pytest.raises((ValidationError, HTTPException)):
            await update_settings(AppSettingsUpdate(**bad))


async def _queued(mock_broadcast, text: str, *, key: str = PUBLIC, at: int, hops: int = 30, **kw):
    """A message over the RX-log limit: from the radio's queue, hop count but no path."""
    from app.services.messages import create_fallback_channel_message

    return await create_fallback_channel_message(
        conversation_key=key,
        message_text=text,
        sender_timestamp=at,
        received_at=at,
        path=None,
        path_len=hops,
        txt_type=0,
        sender_name="Bassie",
        channel_name="Public",
        broadcast_fn=mock_broadcast,
        **kw,
    )


@pytest.mark.asyncio
async def test_hides_messages_without_a_path_during_a_run(run_on, captured_broadcasts):
    _, mock_broadcast = captured_broadcasts
    assert await _queued(mock_broadcast, "before", at=T0 - 60) is not None
    await _start_run(mock_broadcast)
    before = run_block.counts(T0 + 9, await AppSettingsRepository.get())

    assert await _queued(mock_broadcast, "during", at=T0 + 5) is None
    counts = await MessageRepository.get_filtered_channel_counts(PUBLIC)
    assert counts["run_block"]["all_time"] == 1
    assert run_block.counts(T0 + 9, await AppSettingsRepository.get()) == before

    # A copy that does have a path, by a route outside the circle, is still shown
    assert await _send(mock_broadcast, "during", OUTSIDE_PATH, at=T0 + 5) is not None
    assert await _queued(mock_broadcast, "after", at=T0 + 11 * MINUTE) is not None


@pytest.mark.asyncio
async def test_messages_without_a_path_that_are_kept(run_on, captured_broadcasts):
    _, mock_broadcast = captured_broadcasts
    await _start_run(mock_broadcast)
    assert await _queued(mock_broadcast, "other channel", key=OTHER, at=T0 + 5) is not None
    assert await _queued(mock_broadcast, "heard directly", at=T0 + 5, hops=0) is not None
    assert await _queued(mock_broadcast, "backlog", at=T0 + 5, live=False) is not None
    with patch("app.services.geofence._current_radio_name", return_value="TenBoer"):
        assert await _queued(mock_broadcast, "hoi @[TenBoer]", at=T0 + 6) is not None
    await MessageRepository.create(
        msg_type="CHAN",
        text="TenBoer: test",
        conversation_key=PUBLIC,
        sender_timestamp=T0 + 7,
        received_at=T0 + 7,
        outgoing=True,
    )
    assert await _queued(mock_broadcast, "answer", at=T0 + 8) is not None
    await AppSettingsRepository.update(geofence_run_enabled=False)
    assert await _queued(mock_broadcast, "switched off", at=T0 + 9 * MINUTE) is not None
