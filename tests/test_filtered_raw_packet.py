"""raw_packet broadcasts say which channel filter hid a decrypted message.

Uses two real Public packets heard on 6 Dec 2026: "WKP A: Kliko" (10:01:10)
and its padded replay "WKP A    : Kliko    " (11:00:55, via Ams Zuidas).
"""

from unittest.mock import patch

import pytest

from app.packet_processor import process_raw_packet
from app.repository import AppSettingsRepository, ChannelRepository

PUBLIC_KEY = "8B3387E9C5CDEA6AC9E5EDBAA115CD72"
ORIGINAL = bytes.fromhex(
    "14847000004be19e82e475e96c1f211987aac1337331a2a01625c0ca11c6efd79a74de1d7ece"
    "3703f8434d16c962d2a10f37a224f5064d772354633c4c1f22"
)
REPLAY = bytes.fromhex(
    "14250e000045b4f538c9fb7488889814111c2f89eca4e1cdff0686bf4e4037a58200cf5fb0"
    "52f83136649b89be07cb8dfdc8d9"
)
T_ORIGINAL = 1796547672
T_REPLAY = 1796551257


def _raw_broadcasts(broadcasts) -> list[dict]:
    return [b["data"] for b in broadcasts if b["type"] == "raw_packet"]


@pytest.fixture
async def public(test_db):
    await ChannelRepository.upsert(key=PUBLIC_KEY, name="Public")


@pytest.mark.asyncio
async def test_replay_is_broadcast_with_its_filter_reason(public, captured_broadcasts):
    await AppSettingsRepository.update(replay_filter_hours=12)
    broadcasts, mock_broadcast = captured_broadcasts
    with patch("app.packet_processor.broadcast_event", mock_broadcast):
        await process_raw_packet(ORIGINAL, timestamp=T_ORIGINAL)
        await process_raw_packet(REPLAY, timestamp=T_REPLAY)

    original, replay = _raw_broadcasts(broadcasts)
    assert original["decrypted"] is True and original["filtered_reason"] is None
    assert replay["decrypted"] is True
    assert replay["decrypted_info"]["sender"] == "WKP A    "
    assert replay["filtered_reason"] == "replay"


@pytest.mark.asyncio
async def test_basic_filter_reason(public, captured_broadcasts):
    # Heard an hour after its 10:01 timestamp, with a 10-minute age limit.
    await AppSettingsRepository.update(message_age_limit_minutes=10)
    broadcasts, mock_broadcast = captured_broadcasts
    with patch("app.packet_processor.broadcast_event", mock_broadcast):
        await process_raw_packet(ORIGINAL, timestamp=T_ORIGINAL + 3600)

    (packet,) = _raw_broadcasts(broadcasts)
    assert packet["filtered_reason"] == "age"


@pytest.mark.asyncio
async def test_kept_message_has_no_reason_and_reason_does_not_leak(public, captured_broadcasts):
    """A later, unfiltered packet in the same task must not inherit a reason."""
    await AppSettingsRepository.update(replay_filter_hours=12)
    broadcasts, mock_broadcast = captured_broadcasts
    with patch("app.packet_processor.broadcast_event", mock_broadcast):
        await process_raw_packet(ORIGINAL, timestamp=T_ORIGINAL)
        await process_raw_packet(REPLAY, timestamp=T_REPLAY)
        await process_raw_packet(ORIGINAL, timestamp=T_ORIGINAL + 5)  # echo

    reasons = [b["filtered_reason"] for b in _raw_broadcasts(broadcasts)]
    assert reasons == [None, "replay", None]
