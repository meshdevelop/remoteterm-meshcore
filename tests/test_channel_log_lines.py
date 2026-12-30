"""Channel message log lines: the repeater each copy came from, and repeat arrivals."""

import logging
from unittest.mock import patch

import pytest

from app.models import CONTACT_TYPE_REPEATER, ContactUpsert
from app.repository import (
    AppSettingsRepository,
    ChannelRepository,
    ContactRepository,
    MessageRepository,
    RawPacketRepository,
)
from app.services.messages import describe_last_hop

PUBLIC = "8B3387E9C5CDEA6AC9E5EDBAA115CD72"
OTHER = "0123456789ABCDEF0123456789ABCDEF"
T0 = 1_800_000_000


async def _repeater(key_prefix: str, name: str, fill: str) -> None:
    await ContactRepository.upsert(
        ContactUpsert(
            public_key=key_prefix + fill * ((64 - len(key_prefix)) // 2),
            name=name,
            type=CONTACT_TYPE_REPEATER,
        )
    )


class TestDescribeLastHop:
    @pytest.mark.asyncio
    async def test_named_unknown_and_ambiguous(self, test_db):
        await _repeater("3dd6", "RAK NL-NTO", "11")
        await _repeater("6925", "NL-ZRP-RP01", "22")
        await _repeater("6925", "Another 6925", "33")
        assert await describe_last_hop("9a713dd6", 2) == "via 3DD6 (RAK NL-NTO)"
        assert await describe_last_hop("3dd69a71", 2) == "via 9A71"
        assert await describe_last_hop("6925", 1) == "via 6925 (Another 6925?)"

    @pytest.mark.asyncio
    async def test_direct_and_one_byte(self, test_db):
        await _repeater("3d", "One byte", "44")
        assert await describe_last_hop(None, 0) == "via direct"
        assert await describe_last_hop("", 0) == "via direct"
        assert await describe_last_hop("9a3d", 2) == "via 3D"

    @pytest.mark.asyncio
    async def test_three_byte_hop(self, test_db):
        await _repeater("3dd6aa", "Three", "55")
        assert await describe_last_hop("9a71bb3dd6aa", 2) == "via 3DD6AA (Three)"


async def _send(mock_broadcast, text, path, *, key=PUBLIC, at=T0, realtime=True):
    from app.packet_processor import create_message_from_decrypted

    packet_id, _ = await RawPacketRepository.create(f"pkt-{key}-{text}-{path}".encode(), at)
    with patch("app.packet_processor.broadcast_event", mock_broadcast):
        return await create_message_from_decrypted(
            packet_id=packet_id,
            channel_key=key,
            sender="Ron",
            message_text=text,
            timestamp=T0,
            received_at=at,
            path=path,
            path_len=len(path) // 4,
            channel_name="Public" if key == PUBLIC else "#test",
            realtime=realtime,
        )


@pytest.fixture
async def channels(test_db):
    await ChannelRepository.upsert(key=PUBLIC, name="Public")
    await ChannelRepository.upsert(key=OTHER, name="#test")
    await _repeater("3dd6", "RAK NL-NTO", "11")


def _lines(caplog, start: str) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith(start)]


@pytest.mark.asyncio
async def test_stored_line_says_via(channels, captured_broadcasts, caplog):
    _, mock_broadcast = captured_broadcasts
    caplog.set_level(logging.INFO, logger="app.services.messages")
    await _send(mock_broadcast, "test", "9a713dd6")
    (line,) = _lines(caplog, "Stored channel message")
    assert line.endswith("via 3DD6 (RAK NL-NTO)")


@pytest.mark.asyncio
async def test_dropped_line_says_via(channels, captured_broadcasts, caplog):
    _, mock_broadcast = captured_broadcasts
    caplog.set_level(logging.INFO, logger="app.services.messages")
    await AppSettingsRepository.update(repeated_hop_filter=True)
    assert await _send(mock_broadcast, "spam", "9a719a713dd6") is None
    (line,) = _lines(caplog, "Dropped channel message")
    assert "repeated_hop" in line
    assert line.endswith("via 3DD6 (RAK NL-NTO)")


@pytest.mark.asyncio
async def test_repeat_arrivals_off_by_default(channels, captured_broadcasts, caplog):
    _, mock_broadcast = captured_broadcasts
    caplog.set_level(logging.INFO, logger="app.services.messages")
    await _send(mock_broadcast, "test", "9a71")
    await _send(mock_broadcast, "test", "3dd6", at=T0 + 1)
    assert _lines(caplog, "Heard again") == []


@pytest.mark.asyncio
async def test_repeat_arrivals_logged_when_on(channels, captured_broadcasts, caplog):
    _, mock_broadcast = captured_broadcasts
    caplog.set_level(logging.INFO, logger="app.services.messages")
    await AppSettingsRepository.update(log_channel_repeats=True)
    msg_id = await _send(mock_broadcast, "test", "9a71")
    await _send(mock_broadcast, "test", "3dd6", at=T0 + 1)
    await _send(mock_broadcast, "test", "", at=T0 + 2)
    assert _lines(caplog, "Heard again") == [
        f"Heard again: channel message \"Ron: test\" for 'Public' (msg ID {msg_id}) "
        "via 3DD6 (RAK NL-NTO)",
        f"Heard again: channel message \"Ron: test\" for 'Public' (msg ID {msg_id}) via direct",
    ]


@pytest.mark.asyncio
async def test_channel_overrides_the_default(channels, captured_broadcasts, caplog):
    _, mock_broadcast = captured_broadcasts
    caplog.set_level(logging.INFO, logger="app.services.messages")
    await AppSettingsRepository.update(log_channel_repeats=True)
    await ChannelRepository.update_filters(
        OTHER,
        geofence=False,
        replay_hours=None,
        age_minutes=None,
        malformed=None,
        log_repeats=False,
    )
    await ChannelRepository.update_filters(
        PUBLIC, geofence=False, replay_hours=None, age_minutes=None, malformed=None
    )  # log_repeats not given: stays at the default
    for key in (PUBLIC, OTHER):
        await _send(mock_broadcast, "test", "9a71", key=key)
        await _send(mock_broadcast, "test", "3dd6", key=key, at=T0 + 1)
    lines = _lines(caplog, "Heard again")
    assert len(lines) == 1 and "'Public'" in lines[0]

    await AppSettingsRepository.update(log_channel_repeats=False)
    await ChannelRepository.update_filters(
        OTHER,
        geofence=False,
        replay_hours=None,
        age_minutes=None,
        malformed=None,
        log_repeats=True,
    )
    await _send(mock_broadcast, "test", "aaaa", key=OTHER, at=T0 + 2)
    assert "'#test'" in _lines(caplog, "Heard again")[-1]


@pytest.mark.asyncio
async def test_own_message_heard_back(channels, captured_broadcasts, caplog):
    _, mock_broadcast = captured_broadcasts
    caplog.set_level(logging.INFO, logger="app.services.messages")
    await AppSettingsRepository.update(log_channel_repeats=True)
    await MessageRepository.create(
        msg_type="CHAN",
        text="Ron: hello",
        conversation_key=PUBLIC,
        sender_timestamp=T0,
        received_at=T0,
        outgoing=True,
    )
    await _send(mock_broadcast, "hello", "3dd6", at=T0 + 1)
    (line,) = _lines(caplog, "Heard again")
    assert line.startswith('Heard again: own channel message "Ron: hello"')


@pytest.mark.asyncio
async def test_historical_decryption_is_not_logged(channels, captured_broadcasts, caplog):
    _, mock_broadcast = captured_broadcasts
    caplog.set_level(logging.INFO, logger="app.services.messages")
    await AppSettingsRepository.update(log_channel_repeats=True)
    await _send(mock_broadcast, "test", "9a71")
    await _send(mock_broadcast, "test", "3dd6", at=T0 + 1, realtime=False)
    assert _lines(caplog, "Heard again") == []


@pytest.mark.asyncio
async def test_channel_filters_endpoint(channels):
    from app.routers.channels import ChannelFiltersRequest, set_channel_filters

    updated = await set_channel_filters(
        PUBLIC, ChannelFiltersRequest(geofence=True, log_repeats=True)
    )
    assert updated.log_repeats is True
    # Not sent: unchanged
    updated = await set_channel_filters(PUBLIC, ChannelFiltersRequest(geofence=True))
    assert updated.log_repeats is True
    updated = await set_channel_filters(
        PUBLIC, ChannelFiltersRequest(geofence=True, log_repeats=None)
    )
    assert updated.log_repeats is None
