"""Blocked repeaters: hide channel messages that came through one of them."""

from unittest.mock import patch

import pytest
from fastapi import HTTPException

from app.path_utils import blocked_hop_in_path, hop_matches_blocked
from app.repository import (
    AppSettingsRepository,
    ChannelRepository,
    MessageRepository,
    RawPacketRepository,
)

CHANNEL_KEY = "8B3387E9C5CDEA6AC9E5EDBAA115CD72"
OTHER_KEY = "11112222333344445555666677778888"
T0 = 1_800_000_000
MINUTE = 60
# 30 Dec: made-up start, then the spammer's entry point C337
SPAM_PATH = "9a712be475afc337d2af64d4"


class TestMatching:
    @pytest.mark.parametrize(
        "path,hop_count,expected",
        [
            ("c3379a712be4", 3, (1, "c337")),  # first hop
            (SPAM_PATH, 6, (4, "c337")),  # middle
            ("9a712be4c337", 3, (3, "c337")),  # last
            ("9a712be475af", 3, None),
        ],
    )
    def test_where_in_the_path(self, path, hop_count, expected):
        assert blocked_hop_in_path(path, hop_count, ["C337", "8BF0"]) == expected

    def test_two_byte_entry_matches_three_byte_hop(self):
        assert blocked_hop_in_path("9a71aac337a1", 2, ["C337"]) == (2, "c337a1")

    def test_three_byte_entry_matches_two_byte_hop(self):
        assert blocked_hop_in_path("9a71c337", 2, ["C337A1"]) == (2, "c337")
        # but not another 3-byte repeater with the same first two bytes
        assert blocked_hop_in_path("9a71aac337b2", 2, ["C337A1"]) is None

    def test_never_on_one_byte_paths(self):
        assert blocked_hop_in_path("c38b9a", 3, ["C337"]) is None
        assert not hop_matches_blocked("c3", ["C337"])

    def test_empty_list_or_path(self):
        assert blocked_hop_in_path(SPAM_PATH, 6, []) is None
        assert blocked_hop_in_path("", 0, ["C337"]) is None


async def _send(mock_broadcast, text: str, path: str, path_len: int, *, key=CHANNEL_KEY, at=T0):
    from app.packet_processor import create_message_from_decrypted

    packet_id, _ = await RawPacketRepository.create(f"pkt-{text}-{path}".encode(), at)
    with patch("app.packet_processor.broadcast_event", mock_broadcast):
        return await create_message_from_decrypted(
            packet_id=packet_id,
            channel_key=key,
            sender="Bassie",
            message_text=text,
            timestamp=at,
            received_at=at,
            path=path,
            path_len=path_len,
            channel_name="Public",
        )


@pytest.fixture
async def public_with_geofence(test_db):
    await ChannelRepository.upsert(key=CHANNEL_KEY, name="Public")
    await ChannelRepository.upsert(key=OTHER_KEY, name="#test")
    await ChannelRepository.update_filters(
        CHANNEL_KEY, geofence=True, replay_hours=None, age_minutes=None, malformed=None
    )
    await AppSettingsRepository.update(blocked_hops_list=["C337", "8BF0"])


@pytest.mark.asyncio
async def test_hidden_on_geofenced_channels_only(public_with_geofence, captured_broadcasts):
    _, mock_broadcast = captured_broadcasts
    assert await _send(mock_broadcast, "spam", SPAM_PATH, 6) is None
    assert await _send(mock_broadcast, "real", "9a712be475af", 3) is not None
    assert await _send(mock_broadcast, "other channel", SPAM_PATH, 6, key=OTHER_KEY) is not None
    counts = await MessageRepository.get_filtered_channel_counts(CHANNEL_KEY)
    assert counts["blocked_hop"]["all_time"] == 1


@pytest.mark.asyncio
async def test_empty_list_is_off(public_with_geofence, captured_broadcasts):
    _, mock_broadcast = captured_broadcasts
    await AppSettingsRepository.update(blocked_hops_list=[])
    assert await _send(mock_broadcast, "spam", SPAM_PATH, 6) is not None


@pytest.mark.asyncio
async def test_mention_is_kept(public_with_geofence, captured_broadcasts):
    _, mock_broadcast = captured_broadcasts
    with patch("app.services.geofence._current_radio_name", return_value="TenBoer"):
        assert await _send(mock_broadcast, "hoi @[TenBoer]", SPAM_PATH, 6) is not None


@pytest.mark.asyncio
async def test_reply_window(public_with_geofence, captured_broadcasts):
    _, mock_broadcast = captured_broadcasts
    await MessageRepository.create(
        msg_type="CHAN",
        text="TenBoer: test",
        conversation_key=CHANNEL_KEY,
        sender_timestamp=T0,
        received_at=T0,
        outgoing=True,
    )
    assert await _send(mock_broadcast, "answer", SPAM_PATH, 6, at=T0 + 2 * MINUTE) is not None
    assert await _send(mock_broadcast, "later", SPAM_PATH, 6, at=T0 + 40 * MINUTE) is None


@pytest.mark.asyncio
async def test_echo_of_a_stored_message_is_not_dropped(public_with_geofence, captured_broadcasts):
    _, mock_broadcast = captured_broadcasts
    assert await _send(mock_broadcast, "hello", "9a712be475af", 3) is not None
    await _send(mock_broadcast, "hello", SPAM_PATH, 6)
    counts = await MessageRepository.get_filtered_channel_counts(CHANNEL_KEY)
    assert "blocked_hop" not in counts


@pytest.mark.asyncio
async def test_settings_router(test_db):
    from app.routers.settings import AppSettingsUpdate, update_settings

    saved = await update_settings(AppSettingsUpdate(blocked_hops_list=["c337, 8bf0", "C337"]))
    assert saved.blocked_hops_list == ["C337", "8BF0"]

    for bad in (["C3"], ["C337,XYZW"], [f"{i:04X}" for i in range(33)]):
        with pytest.raises(HTTPException) as exc:
            await update_settings(AppSettingsUpdate(blocked_hops_list=bad))
        assert exc.value.status_code == 400
    assert (await AppSettingsRepository.get()).blocked_hops_list == ["C337", "8BF0"]

    assert (await update_settings(AppSettingsUpdate(blocked_hops_list=[]))).blocked_hops_list == []


@pytest.mark.asyncio
async def test_explanation(public_with_geofence, captured_broadcasts):
    from app.services.filter_explain import explain_channel_message

    msg_id = await MessageRepository.create(
        msg_type="CHAN",
        text="Bassie: spam",
        conversation_key=CHANNEL_KEY,
        sender_timestamp=T0,
        received_at=T0,
        path=SPAM_PATH,
        path_len=6,
    )
    assert msg_id is not None
    e = await explain_channel_message(msg_id)
    assert e is not None
    assert e.summary == "Would now be hidden: blocked repeater (hop 4 C337)."
    assert e.blocked.hop_index == 4
    assert [h.blocked for h in e.routes[0].hops] == [False, False, False, True, False, False]
