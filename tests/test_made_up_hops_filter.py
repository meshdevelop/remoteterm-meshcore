"""Made-up hops: hide channel messages whose path starts with hops from a fixed list."""

from unittest.mock import patch

import pytest
from fastapi import HTTPException

from app.path_utils import made_up_hops_start, normalize_made_up_hops
from app.repository import (
    AppSettingsRepository,
    ChannelRepository,
    MessageRepository,
    RawPacketRepository,
)

CHANNEL_KEY = "8B3387E9C5CDEA6AC9E5EDBAA115CD72"
OTHER_KEY = "11112222333344445555666677778888"
T0 = 1_800_000_000
LISTED = ["B464", "8364", "FB74", "011E", "AABBCC"]
# 28 Dec: B464 -> 8364 -> FB74 -> 3336
MADE_UP_PATH = "b4648364fb743336"


class TestMadeUpHopsStart:
    def test_first_run_hops_listed(self):
        assert made_up_hops_start(MADE_UP_PATH, 4, LISTED, 3) == ["b464", "8364", "fb74"]

    def test_one_unlisted_hop_in_the_run(self):
        assert made_up_hops_start("b4643336fb74", 3, LISTED, 3) == []

    def test_listed_hops_later_in_the_path_do_not_count(self):
        assert made_up_hops_start("3336b4648364fb74", 4, LISTED, 3) == []

    def test_shorter_path_than_the_run(self):
        assert made_up_hops_start("b4648364", 2, LISTED, 3) == []

    def test_run_of_two(self):
        assert made_up_hops_start("b4648364ffff", 3, LISTED, 2) == ["b464", "8364"]

    def test_three_byte_hops_only_match_three_byte_entries(self):
        assert made_up_hops_start("aabbccb46483", 2, LISTED, 2) == []
        assert made_up_hops_start("aabbccaabbcc", 2, LISTED, 2) == ["aabbcc", "aabbcc"]

    def test_one_byte_paths_never_match(self):
        assert made_up_hops_start("b48301", 3, ["B4", "83", "01"], 3) == []

    def test_direct_and_empty_list(self):
        assert made_up_hops_start("", 0, LISTED, 3) == []
        assert made_up_hops_start(MADE_UP_PATH, 4, [], 3) == []


class TestNormalize:
    def test_reply_pasted_as_it_is(self):
        assert normalize_made_up_hops(["011e,01C8, 0490", "aabbcc 011E"]) == [
            "011E",
            "01C8",
            "0490",
            "AABBCC",
        ]

    @pytest.mark.parametrize("bad", ["01", "0123456", "XYZW", "more: 30"])
    def test_bad_entries(self, bad):
        with pytest.raises(ValueError):
            normalize_made_up_hops([bad])

    def test_at_most_128(self):
        with pytest.raises(ValueError):
            normalize_made_up_hops([f"{i:04X}" for i in range(129)])
        assert len(normalize_made_up_hops([f"{i:04X}" for i in range(128)])) == 128


async def _send(mock_broadcast, text: str, path: str, path_len: int, key: str = CHANNEL_KEY):
    from app.packet_processor import create_message_from_decrypted

    packet_id, _ = await RawPacketRepository.create(f"pkt-{text}".encode(), T0)
    with patch("app.packet_processor.broadcast_event", mock_broadcast):
        return await create_message_from_decrypted(
            packet_id=packet_id,
            channel_key=key,
            sender="Bassie",
            message_text=text,
            timestamp=T0,
            received_at=T0,
            path=path,
            path_len=path_len,
            channel_name="Public",
        )


@pytest.mark.asyncio
async def test_hidden_only_where_the_geofence_is_on(test_db, captured_broadcasts):
    _, mock_broadcast = captured_broadcasts
    await ChannelRepository.upsert(key=CHANNEL_KEY, name="Public")
    await ChannelRepository.upsert(key=OTHER_KEY, name="#test")
    await ChannelRepository.update_filters(
        CHANNEL_KEY, geofence=True, replay_hours=None, age_minutes=None, malformed=None
    )
    await AppSettingsRepository.update(made_up_hops_list=LISTED)

    assert await _send(mock_broadcast, "filter off", MADE_UP_PATH, 4) is not None

    await AppSettingsRepository.update(made_up_hops_filter=True)
    assert await _send(mock_broadcast, "made-up start", MADE_UP_PATH, 4) is None
    assert await _send(mock_broadcast, "real route", "3336b4648364", 3) is not None
    assert await _send(mock_broadcast, "no geofence here", MADE_UP_PATH, 4, OTHER_KEY) is not None
    counts = await MessageRepository.get_filtered_channel_counts(CHANNEL_KEY)
    assert counts["made_up_hops"]["all_time"] == 1


@pytest.mark.asyncio
async def test_settings_router(test_db):
    from app.routers.settings import AppSettingsUpdate, update_settings

    settings = await update_settings(
        AppSettingsUpdate(
            made_up_hops_filter=True,
            made_up_hops_list=["011e,01c8,more: 3"[:9]],
            made_up_hops_run=4,
        )
    )
    assert settings.made_up_hops_filter is True
    assert settings.made_up_hops_list == ["011E", "01C8"]
    assert settings.made_up_hops_run == 4

    with pytest.raises(HTTPException) as exc:
        await update_settings(AppSettingsUpdate(made_up_hops_list=["01C8,XYZW"]))
    assert exc.value.status_code == 400
    assert (await AppSettingsRepository.get()).made_up_hops_list == ["011E", "01C8"]

    cleared = await update_settings(AppSettingsUpdate(made_up_hops_list=[]))
    assert cleared.made_up_hops_list == []
