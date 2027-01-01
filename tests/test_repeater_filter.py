"""Packet Filter pane: read-only command sets, reply parsing, and the endpoints.

Replies are the firmware's own, from DMC's filter and the meshdevelop fork
(release rmb-v1.19.0.3), as RemoteTerm returns them (leading `> ` stripped).
"""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from app.repository import ContactRepository
from app.routers.repeaters import (
    repeater_filter_details,
    repeater_filter_forged_list,
    repeater_filter_status,
)
from app.services import repeater_filter as rf

REPEATER_KEY = "ab" * 32

# The shed repeater after its first hour (dry run), 11 Dec 2026.
SHED = {
    "filter": "Filter on: Blocked [ Hops: 50 | Rate: 0 | Channel: 0 | Hash: 7 | Malformed: 0 ]"
    " (dry-run)",
    "filter hops": "[TYPE: MAX_HOPS]\n00: 8\n01: 8\n02: 8\n05: 16",
    "filter geo": "Geo: on 52.37000,4.90000 15km, list 6071, dropped 4 of 6, ch Public",
    "filter stats hash": "Blocked 7 [1B:7 2B:0 3B:0]\n  Top types: 05:5 00:1 04:1",
    "filter stats hops": "[TYPE: DROPS(MAX)]\n00: 32(8)\n01: 3(8)\n02: 9(8)\n03: 1(8)\n07: 2(8)"
    "\n08: 4(8)",
    "filter stats geo": "Geo stats: active, checked 6, judged 6, would drop 4, list 6071, "
    "checked 51m ago, unchanged",
    "filter stats loop": "Loop stats: on, would drop 3, top 05:3",
    "filter stats air": "Filter: saved airtime 52310 ms (52s)",
}


class TestCommandSets:
    def test_only_read_commands_are_sent(self):
        commands = [rf.FILTER_PROBE[0]] + [
            cmd for cmd, _ in rf.FILTER_BASIC_COMMANDS + rf.FILTER_DETAIL_COMMANDS
        ]
        for cmd in commands:
            assert cmd.startswith("filter"), cmd
            assert not any(cmd.startswith(prefix) for prefix in rf.FORBIDDEN_PREFIXES), cmd
            words = cmd.split()[1:]
            assert not set(words) & set(rf.FORBIDDEN_WORDS), cmd
            assert not any(word.isdigit() for word in words), cmd  # no values

    def test_geo_jump_is_only_read(self):
        assert ("filter geo jump", "filter geo jump") in rf.FILTER_BASIC_COMMANDS
        for cmd in ("filter geo jump on", "filter geo jump off", "filter geo jump 25"):
            assert any(cmd.startswith(prefix) for prefix in rf.FORBIDDEN_PREFIXES), cmd

    def test_fields_are_the_commands(self):
        for cmd, field in [rf.FILTER_PROBE] + rf.FILTER_BASIC_COMMANDS + rf.FILTER_DETAIL_COMMANDS:
            assert cmd == field


class TestGeoRun:
    """`filter geo run`: fork firmware after v1.19.0.11 (commit 56e94e3)."""

    def test_off(self):
        run = rf.parse_geo_run("> Geo: run off")
        assert run is not None
        assert (run.enabled, run.state, run.fast, run.dropped) == (False, "off", None, None)

    def test_idle(self):
        run = rf.parse_geo_run(
            "Geo: run idle, fast 10/10m now 2, slow 20/30m now 7, dropped 0, runs 0, ch Public"
        )
        assert run is not None
        assert (run.enabled, run.state, run.active_minutes) == (True, "idle", None)
        assert run.fast is not None and (run.fast.count, run.fast.minutes, run.fast.now) == (
            10,
            10,
            2,
        )
        assert run.slow is not None and run.slow.now == 7
        assert (run.dropped, run.runs, run.channels) == (0, 0, ["Public"])

    def test_active(self):
        run = rf.parse_geo_run(
            "Geo: run ACTIVE 12m, fast 10/10m now 18, slow 20/30m now 41, dropped 23, runs 2,"
            " ch Public,#nl"
        )
        assert run is not None
        assert (run.state, run.active_minutes, run.dropped, run.runs) == ("active", 12, 23, 2)
        assert run.channels == ["Public", "#nl"]

    def test_active_for_hours(self):
        run = rf.parse_geo_run("Geo: run ACTIVE 2h, fast 10/10m now 3, slow off, dropped 9")
        assert run is not None
        assert run.active_minutes == 120
        assert run.slow is None

    def test_inactive_with_a_trigger_off_and_100_plus(self):
        run = rf.parse_geo_run(
            "Geo: run inactive, fast off, slow 20/30m now 100+, dropped 0, runs 0, ch Public"
        )
        assert run is not None
        assert run.state == "inactive"
        assert run.fast is None
        assert run.slow is not None and (run.slow.now, run.slow.now_capped) == (100, True)

    def test_cut_off_channel_list(self):
        run = rf.parse_geo_run(
            "Geo: run idle, fast 10/10m now 0, slow 20/30m now 0, dropped 0, runs 0,"
            " ch Public,#mc-radar,#nl +"
        )
        assert run is not None
        assert run.channels == ["Public", "#mc-radar", "#nl"]
        assert run.channels_cut is True

    @pytest.mark.parametrize(
        "reply",
        [None, "Filter: command error", "filter geo [on|off|update|url|channel|list|jump]"],
    )
    def test_firmware_without_the_rule(self, reply):
        assert rf.parse_geo_run(reply) is None


class TestPathStats:
    def test_two_prefixes(self):
        stats = rf.parse_path_stats("> C337: 412, 8BF0: 88")
        assert stats is not None
        assert stats.total == 500
        assert [(p.hash, p.count) for p in stats.prefixes] == [("C337", 412), ("8BF0", 88)]

    def test_second_line_is_ignored(self):
        stats = rf.parse_path_stats("C337: 12\n  first hop only")
        assert stats is not None and stats.total == 12

    @pytest.mark.parametrize("reply", [None, "None", "> None", "Filter: command error"])
    def test_nothing_blocked(self, reply):
        assert rf.parse_path_stats(reply) is None

    def test_in_the_basic_set_and_response(self):
        assert ("filter geo run", "filter geo run") in rf.FILTER_BASIC_COMMANDS
        assert ("filter stats path", "filter stats path") in rf.FILTER_BASIC_COMMANDS
        raw = dict(SHED)
        raw["filter geo run"] = "Geo: run off"
        raw["filter stats path"] = "C337: 4"
        result = rf.build_filter_response(raw)
        assert result.geo_run is not None and result.geo_run.state == "off"
        assert result.path_block is not None and result.path_block.total == 4

    @pytest.mark.parametrize(
        "command", ["filter geo run on", "filter geo run fast 5 10", "filter path add c337"]
    )
    def test_changing_commands_are_forbidden(self, command):
        assert any(command.startswith(p) for p in rf.FORBIDDEN_PREFIXES)


class TestGeoJump:
    """`filter geo jump`, fork firmware from v1.19.0.11."""

    @pytest.mark.parametrize(
        ("reply", "expected"),
        [
            ("> Geo: jump 25km, dropped 3", {"enabled": True, "km": 25, "dropped": 3}),
            ("Geo: jump 27.5km, dropped 0", {"enabled": True, "km": 27.5, "dropped": 0}),
            ("Geo: jump off", {"enabled": False, "km": None, "dropped": None}),
        ],
    )
    def test_replies(self, reply, expected):
        state = rf.parse_geo_jump(reply)
        assert state is not None and state.model_dump() == expected

    @pytest.mark.parametrize(
        "reply",
        [
            None,
            "Geo: jump not supported on this build",
            "filter geo [on|off|<lat,lon km>|channel|list|url|update]",
            "Filter: command error",
        ],
    )
    def test_firmware_without_the_rule(self, reply):
        assert rf.parse_geo_jump(reply) is None

    def test_is_part_of_the_geofence_count(self):
        result = rf.build_filter_response(
            {**SHED, "filter geo jump": "> Geo: jump 25km, dropped 3"}
        )
        assert result.geo.dropped == 4
        assert result.geo_jump.dropped == 3
        assert rf.build_filter_response(SHED).geo_jump is None


class TestParsing:
    def test_shed_example(self):
        result = rf.build_filter_response(SHED)

        assert result.supported is True
        assert result.enabled is True
        assert result.dry_run is True
        assert result.totals.model_dump() == {
            "hops": 50,
            "rate": 0,
            "channel": 0,
            "hash": 7,
            "malformed": 0,
        }
        assert [(t.name, t.count, t.limit) for t in result.hop_drops] == [
            ("REQ", 32, 8),
            ("RESPONSE", 3, 8),
            ("TXT_MSG", 9, 8),
            ("ACK", 1, 8),
            ("ANON_REQ", 2, 8),
            ("PATH", 4, 8),
        ]
        assert result.saved_airtime_ms == 52310
        assert result.fork_available is True
        geo = result.geo
        assert geo.enabled is True
        assert geo.active is None  # from `filter stats geo`, a details command
        assert (geo.lat, geo.lon, geo.radius_km) == (52.37, 4.9, 15.0)
        assert (geo.list_size, geo.judged, geo.dropped) == (6071, 6, 4)
        assert geo.channels == "Public"
        loop = result.loop
        assert (loop.enabled, loop.dropped) == (True, 3)
        assert [(t.name, t.count) for t in loop.top_types] == [("GRP_TXT", 3)]
        assert result.truncated == []
        assert result.raw["filter stats loop"] == SHED["filter stats loop"]

    def test_prompt_is_stripped_from_every_line(self):
        enabled, dry_run, totals = rf.parse_summary(
            "> Filter off: Blocked [ Hops: 1 | Rate: 2 | Channel: 3 | Hash: 4 | Malformed: 5 ]"
        )
        assert (enabled, dry_run) == (False, False)
        assert totals.malformed == 5

    def test_dmc_firmware_before_its_loop_check(self):
        """DMC before 18 Dec: no geofence, and `filter stats loop` gives the help text."""
        replies = {
            **SHED,
            "filter": "Filter on: Blocked [ Hops: 1 | Rate: 0 | Channel: 0 | Hash: 0 | "
            "Malformed: 0 ]",
            "filter geo": "Filter: command error",
            "filter stats loop": "filter stats [hash|hops|rate|air]",
        }
        result = rf.build_filter_response(replies)

        assert result.dry_run is False
        assert result.fork_available is False
        assert result.geo is None
        assert result.loop is None

    def test_dmc_firmware_with_its_loop_check(self):
        """DMC since 18 Dec: no geofence, but the loop check is there."""
        replies = {
            **SHED,
            "filter geo": "Filter: command error",
            "filter stats loop": "> Loop check on: dropped 61\n  Types: 05:40, 04:15, 02:6",
        }
        result = rf.build_filter_response(replies)

        assert result.fork_available is False
        assert result.geo is None
        assert (result.loop.enabled, result.loop.dropped) == (True, 61)
        assert [(t.name, t.count) for t in result.loop.top_types] == [
            ("GRP_TXT", 40),
            ("ADVERT", 15),
            ("TXT_MSG", 6),
        ]

    def test_geofence_on_a_prefix_list_build(self):
        # nRF52, and ESP32 without Wi-Fi (heltec_v4_repeater): no circle, the prefixes are the list
        geo = rf.parse_geo(
            "> Geo: on prefix list, list 40, dropped 12 of 80, ch Public",
            "> Geo stats: active, checked 90, judged 80, dropped 12, list 40",
        )
        assert geo is not None
        assert (geo.enabled, geo.prefix_list, geo.list_size, geo.lat) == (True, True, 40, None)
        assert (geo.dropped, geo.judged, geo.channels) == (12, 80, "Public")

    def test_full_list_build_is_no_prefix_list(self):
        geo = rf.parse_geo(
            "Geo: on 52.37000,4.90000 15km, list 6124 (prefix list 3), dropped 1 of 2, ch *", None
        )
        assert geo is not None and geo.prefix_list is False and geo.list_size == 6124

    def test_geofence_off_and_loop_without_drops(self):
        geo = rf.parse_geo(
            "Geo: off no circle, list none, dropped 0 of 0, ch *",
            "Geo stats: inactive, checked 0, judged 0, dropped 0, list none",
        )
        assert (geo.enabled, geo.active, geo.lat, geo.list_size) == (False, False, None, None)
        assert (geo.dropped, geo.judged, geo.channels) == (0, 0, "*")
        assert geo.prefix_list is False

        loop = rf.parse_loop("Loop stats: on, dropped 0")
        assert (loop.enabled, loop.dropped, loop.top_types) == (True, 0, [])

    @pytest.mark.parametrize(
        "reply,enabled,dropped,types",
        [
            # DMC since 18 Dec 2026, and the fork from 217acca on
            ("> Filter: loop check on, no loops dropped", True, 0, []),
            ("> Filter: loop check off", False, 0, []),
            ("> Filter: loop check on", True, 0, []),
            (
                "> Loop check on: dropped 61\n  Types: 05:40, 04:15, 02:6",
                True,
                61,
                [(5, 40), (4, 15), (2, 6)],
            ),
            ("> Loop check off: dropped 61\n  Types: 05:40", False, 61, [(5, 40)]),
            ("> Loop check on: dropped 7", True, 7, []),
            # the fork up to rmb-v1.19.0.6 / 43fad02
            ("> Loop stats: on, dropped 0", True, 0, []),
            ("> Loop stats: on, dropped 12, top 05:9 04:3", True, 12, [(5, 9), (4, 3)]),
            ("> Loop stats: off, would drop 3, top 05:3", False, 3, [(5, 3)]),
        ],
    )
    def test_loop_reply_formats(self, reply, enabled, dropped, types):
        loop = rf.parse_loop(reply)
        assert loop is not None
        assert (loop.enabled, loop.dropped) == (enabled, dropped)
        assert [(t.type, t.count) for t in loop.top_types] == types

    @pytest.mark.parametrize(
        "reply",
        [
            None,
            "> Filter: command error",
            "> filter stats [hash|hops|rate|air]",
            "Something new",
        ],
    )
    def test_no_loop_check(self, reply):
        assert rf.parse_loop(reply) is None

    def test_cut_off_types_line_keeps_what_arrived(self):
        loop = rf.parse_loop("Loop check on: dropped 99\n  Types: 05:40, 04:15, 02..")
        assert loop is not None and loop.dropped == 99
        assert [(t.type, t.count) for t in loop.top_types] == [(5, 40), (4, 15)]

    @pytest.mark.parametrize(
        "reply,expected",
        [
            (None, None),
            ("Unknown command", False),
            ("Error: unknown command", False),
            ("Filter: command error", False),
            ("Filter on: Blocked [ Hops: 0 ]", True),
        ],
    )
    def test_support_detection(self, reply, expected):
        assert rf.is_filter_supported(reply) is expected

    def test_missing_replies_leave_fields_empty(self):
        result = rf.build_filter_response({"filter": SHED["filter"], "filter stats air": None})

        assert result.supported is True
        assert result.saved_airtime_ms is None
        assert result.hop_drops == []
        assert result.fork_available is None
        assert result.geo is None

    def test_unmatched_reply_is_kept_raw(self):
        result = rf.build_filter_response({**SHED, "filter stats air": "Something new"})

        assert result.saved_airtime_ms is None
        assert result.raw["filter stats air"] == "Something new"

    def test_no_airtime_saved_yet(self):
        result = rf.build_filter_response(
            {**SHED, "filter stats air": "Filter: no airtime saved yet"}
        )
        assert result.saved_airtime_ms == 0

    def test_truncated_reply_is_flagged(self):
        result = rf.build_filter_response(
            {**SHED, "filter stats hops": "[TYPE: DROPS(MAX)]\n00: 32(8)\n01: 3.."}
        )

        assert result.truncated == ["filter stats hops"]
        assert [(t.type, t.count) for t in result.hop_drops] == [(0, 32)]

    def test_details(self):
        result = rf.build_filter_details(
            {
                "filter hash": "Filter: minimal 2 bytes path hash size",
                "filter hops": SHED["filter hops"],
                "filter stats hash": SHED["filter stats hash"],
                "filter stats geo": SHED["filter stats geo"],
                "filter rate": "[TYPE: LIMIT,SECS,SOFT]\n04: 2,3600,1\n05: 20,60,0",
                "filter stats rate": "[TYPE: DROPS(LIMIT/SECS)]\n05: 3(20/60)",
                "filter geo channel": "Geo: channels * (all group texts), kept: Public",
                "filter geo list": "Geo: list 6071, built 2026-12-10 14:39Z, checked 6m ago, "
                "unchanged",
            }
        )

        assert result.min_hash_bytes == 2
        assert [(t.name, t.limit) for t in result.hop_limits][-1] == ("GRP_TXT", 16)
        assert (result.hash.blocked, result.hash.one_byte, result.hash.two_byte) == (7, 7, 0)
        assert [(t.name, t.count) for t in result.hash.top_types] == [
            ("GRP_TXT", 5),
            ("REQ", 1),
            ("ADVERT", 1),
        ]
        geo = result.geo_stats
        assert (geo.active, geo.checked, geo.judged, geo.dropped) == (True, 6, 6, 4)
        assert [(t.name, t.limit, t.secs, t.soft) for t in result.rate_limits] == [
            ("ADVERT", 2, 3600, "1"),
            ("GRP_TXT", 20, 60, "0"),
        ]
        assert [(t.name, t.count, t.limit, t.secs) for t in result.rate_drops] == [
            ("GRP_TXT", 3, 20, 60)
        ]
        assert result.rate_drops_none is False
        assert result.geo_channels == "* (all group texts), kept: Public"
        assert result.geo_list.startswith("list 6071, built 2026-12-10 14:39Z")

    def test_details_empty_states(self):
        result = rf.build_filter_details(
            {
                "filter stats rate": "Filter: no rate drops recorded",
                "filter stats geo": "Filter: command error",
                "filter geo channel": "Filter: command error",
                "filter hash": None,
            }
        )

        assert result.rate_drops == []
        assert result.rate_drops_none is True
        assert result.geo_stats is None
        assert result.geo_channels is None
        assert result.min_hash_bytes is None


async def _insert_repeater(contact_type: int = 2) -> None:
    await ContactRepository.upsert(
        {
            "public_key": REPEATER_KEY,
            "name": "Shed",
            "type": contact_type,
            "flags": 0,
            "direct_path": None,
            "direct_path_len": -1,
            "direct_path_hash_mode": -1,
            "last_advert": None,
            "lat": None,
            "lon": None,
            "last_seen": None,
            "on_radio": False,
            "last_contacted": None,
            "first_seen": None,
        }
    )


def _fake_fetch(replies: dict[str, str | None]):
    async def fetch(contact, operation_name, commands):
        return {field: replies.get(cmd) for cmd, field in commands}

    return AsyncMock(side_effect=fetch)


class TestForgedAndAir:
    """`filter forged` (25 Dec 2026) and `filter air` (26 Dec 2026), DMC firmware."""

    def test_forged_stats(self):
        state = rf.parse_forged("> Forged: 52 hashes, run 3, dropped 17")
        assert state is not None
        assert (state.active, state.hashes, state.run, state.dropped) == (True, 52, 3, 17)

    def test_forged_stats_with_direct_messages(self):
        # DMC's `filter forged dm` (30 Dec 2026): a second line, not in the first's count
        state = rf.parse_forged(
            "> Forged: 52 hashes, run 3, dropped 17\n  Direct messages: on, dropped 4"
        )
        assert state is not None
        assert (state.dropped, state.dm_enabled, state.dm_dropped) == (17, True, 4)
        off = rf.parse_forged(
            "Forged: 52 hashes, run 3, dropped 17\n  Direct messages: off, dropped 0"
        )
        assert off is not None and (off.dm_enabled, off.dm_dropped) == (False, 0)

    def test_forged_stats_before_the_dm_option(self):
        state = rf.parse_forged("Forged: 52 hashes, run 3, dropped 17")
        assert state is not None and (state.dm_enabled, state.dm_dropped) == (None, None)

    def test_forged_empty(self):
        state = rf.parse_forged("> Filter: forged list empty, inactive")
        assert state is not None
        assert (state.active, state.hashes, state.dropped) == (False, 0, None)

    @pytest.mark.parametrize(
        "reply",
        [
            None,
            "Filter: forged not supported on this board",
            # older firmware: `filter stats` help text
            "filter stats [hops|rate|channel|hash|malformed|top|air|...]",
        ],
    )
    def test_no_forged_rule(self, reply):
        assert rf.parse_forged(reply) is None

    def test_air_gate(self):
        gate = rf.parse_air_gate("> Air gate: on, limit 10%, dropped 17, over limit 2: A1B2, C3D4")
        assert gate is not None
        assert gate.enabled is True
        assert gate.limit == "10%"
        assert gate.dropped == 17
        assert gate.over_count == 2
        assert gate.over_limit == ["A1B2", "C3D4"]

    def test_air_gate_off_nobody_over(self):
        gate = rf.parse_air_gate("Air gate: off, limit none, dropped 0, over limit 0")
        assert gate is not None
        assert (gate.enabled, gate.limit, gate.over_limit) == (False, "none", [])

    def test_older_firmware_answers_gate_with_saved_airtime(self):
        # `filter stats air gate` reads as `filter stats air` there
        assert rf.parse_air_gate("Filter: saved airtime 52310 ms (52s)") is None

    def test_air_neighbours(self):
        limit, gate, neighbours = rf.parse_air(
            "> Air: limit 10%, gate off\nA1B2 11.4% over, C3D4 4.1%, 0E1F 0.6%"
        )
        assert (limit, gate) == ("10%", False)
        assert neighbours is not None
        assert [(n.hash, n.percent, n.over) for n in neighbours] == [
            ("A1B2", 11.4, True),
            ("C3D4", 4.1, False),
            ("0E1F", 0.6, False),
        ]

    def test_air_no_neighbours(self):
        limit, gate, neighbours = rf.parse_air("> Air: limit 0.1%, gate on\nno neighbours heard")
        assert (limit, gate, neighbours) == ("0.1%", True, [])

    def test_air_unknown(self):
        assert rf.parse_air("Filter: command error") == (None, None, None)

    def test_both_in_the_basic_response(self):
        raw = dict(SHED)
        raw["filter stats forged"] = "Forged: 52 hashes, run 3, dropped 17"
        raw["filter stats air gate"] = "Air gate: off, limit 10%, dropped 0, over limit 1: A1B2"
        result = rf.build_filter_response(raw)
        assert result.forged is not None and result.forged.dropped == 17
        assert result.air_gate is not None and result.air_gate.over_limit == ["A1B2"]

    def test_neighbours_in_the_details(self):
        details = rf.build_filter_details({"filter air": "Air: limit 10%, gate on\nA1B2 2.0%"})
        assert details.air_limit == "10%"
        assert details.air_gate_enabled is True
        assert details.air_neighbours is not None and details.air_neighbours[0].hash == "A1B2"
        assert details.forged_list is None

    @pytest.mark.parametrize(
        "reply,expected",
        [
            ("011E,01C8,0490", (["011E", "01C8", "0490"], None)),
            ("011e,01C8,0490AB,more: 30", (["011E", "01C8", "0490AB"], 30)),
            ("None", ([], None)),
            ("> 011E", (["011E"], None)),
            (None, None),
            ("Filter: command error", None),
            ("011E,XYZW", None),
        ],
    )
    def test_forged_page(self, reply, expected):
        assert rf.parse_forged_page(reply) == expected

    def test_page_commands(self):
        assert rf.forged_page_command(1) == "filter forged list"
        assert rf.forged_page_command(30) == "filter forged list 30"
        for cmd in (rf.forged_page_command(1), rf.forged_page_command(30)):
            assert not any(cmd.startswith(prefix) for prefix in rf.FORBIDDEN_PREFIXES), cmd
            assert not set(cmd.split()[1:]) & set(rf.FORBIDDEN_WORDS), cmd

    @pytest.mark.asyncio
    async def test_fetches_every_page(self):
        pages = {
            "filter forged list": "011E,01C8,more: 3",
            "filter forged list 3": "0490,055F,more: 5",
            "filter forged list 5": "0990",
        }
        sent: list[str] = []

        async def fetch(cmd: str) -> str | None:
            sent.append(cmd)
            return pages.get(cmd)

        result = await rf.fetch_forged_list(fetch, via_lan=True)
        assert sent == list(pages)
        assert result.hashes == ["011E", "01C8", "0490", "055F", "0990"]
        assert result.complete is True

    @pytest.mark.asyncio
    async def test_lost_page_keeps_what_arrived(self):
        async def fetch(cmd: str) -> str | None:
            return "011E,more: 2" if cmd == "filter forged list" else None

        result = await rf.fetch_forged_list(fetch, via_lan=False)
        assert result.hashes == ["011E"]
        assert result.complete is False

    @pytest.mark.asyncio
    async def test_page_that_does_not_advance_stops(self):
        calls = 0

        async def fetch(cmd: str) -> str | None:
            nonlocal calls
            calls += 1
            return "011E,more: 1"

        result = await rf.fetch_forged_list(fetch, via_lan=True)
        assert calls == 1
        assert result.complete is False


class TestEndpoints:
    @pytest.mark.asyncio
    async def test_basic_set_after_probe(self, test_db):
        await _insert_repeater()
        fetch = _fake_fetch(SHED)
        with (
            patch("app.routers.repeaters.radio_manager.require_connected"),
            patch("app.routers.repeaters.batch_cli_fetch", fetch),
        ):
            result = await repeater_filter_status(REPEATER_KEY)

        sent = [cmd for call in fetch.await_args_list for cmd, _ in call.args[2]]
        assert sent == ["filter"] + [cmd for cmd, _ in rf.FILTER_BASIC_COMMANDS]
        assert len(sent) == 10
        assert result.supported is True
        assert result.geo.dropped == 4
        assert result.saved_airtime_ms == 52310

    @pytest.mark.asyncio
    @pytest.mark.parametrize("probe_reply", [None, "Unknown command"])
    async def test_stops_after_probe_on_other_firmware(self, test_db, probe_reply):
        await _insert_repeater()
        fetch = _fake_fetch({"filter": probe_reply})
        with (
            patch("app.routers.repeaters.radio_manager.require_connected"),
            patch("app.routers.repeaters.batch_cli_fetch", fetch),
        ):
            result = await repeater_filter_status(REPEATER_KEY)

        assert fetch.await_count == 1
        assert result.supported is (None if probe_reply is None else False)
        assert result.raw == {"filter": probe_reply}

    @pytest.mark.asyncio
    async def test_details_endpoint(self, test_db):
        await _insert_repeater()
        fetch = _fake_fetch({"filter hash": "Filter: minimal 2 bytes path hash size"})
        with (
            patch("app.routers.repeaters.radio_manager.require_connected"),
            patch("app.routers.repeaters.batch_cli_fetch", fetch),
        ):
            result = await repeater_filter_details(REPEATER_KEY)

        sent = [cmd for cmd, _ in fetch.await_args.args[2]]
        assert sent == [cmd for cmd, _ in rf.FILTER_DETAIL_COMMANDS]
        assert result.min_hash_bytes == 2
        # No LAN session: the made-up hops list waits for the button
        assert result.forged_list is None

    @pytest.mark.asyncio
    async def test_details_read_the_forged_list_over_lan(self, test_db):
        await _insert_repeater()
        fetch = _fake_fetch({})
        lan = AsyncMock(side_effect=lambda contact, cmds: ["011E,01C8"] * len(cmds))
        with (
            patch("app.routers.repeaters.radio_manager.require_connected"),
            patch("app.routers.repeaters.batch_cli_fetch", fetch),
            patch("app.routers.repeaters.repeater_lan.get_session", return_value=object()),
            patch("app.routers.repeaters.repeater_lan.run_commands", lan),
        ):
            result = await repeater_filter_details(REPEATER_KEY)

        assert result.forged_list is not None
        assert result.forged_list.hashes == ["011E", "01C8"]
        assert result.forged_list.via_lan is True
        assert lan.await_args.args[1] == ["filter forged list"]

    @pytest.mark.asyncio
    async def test_details_do_not_page_over_lora_when_lan_drops(self, test_db):
        await _insert_repeater()
        fetch = _fake_fetch({})
        with (
            patch("app.routers.repeaters.radio_manager.require_connected"),
            patch("app.routers.repeaters.batch_cli_fetch", fetch),
            patch("app.routers.repeaters.repeater_lan.get_session", return_value=object()),
            patch("app.routers.repeaters.repeater_lan.run_commands", AsyncMock(return_value=None)),
        ):
            result = await repeater_filter_details(REPEATER_KEY)

        assert fetch.await_count == 1  # the detail batch only
        assert result.forged_list is not None
        assert result.forged_list.complete is False
        assert result.forged_list.via_lan is False

    @pytest.mark.asyncio
    async def test_forged_list_endpoint_over_lora(self, test_db):
        await _insert_repeater()
        fetch = _fake_fetch({"filter forged list": "011E,more: 2", "filter forged list 2": "01C8"})
        with (
            patch("app.routers.repeaters.radio_manager.require_connected"),
            patch("app.routers.repeaters.batch_cli_fetch", fetch),
            patch("app.routers.repeaters.repeater_lan.run_commands", AsyncMock(return_value=None)),
        ):
            result = await repeater_filter_forged_list(REPEATER_KEY)

        assert result.hashes == ["011E", "01C8"]
        assert result.complete is True
        assert result.via_lan is False

    @pytest.mark.asyncio
    async def test_rejects_non_repeater(self, test_db):
        await _insert_repeater(contact_type=1)
        with (
            patch("app.routers.repeaters.radio_manager.require_connected"),
            pytest.raises(HTTPException) as exc,
        ):
            await repeater_filter_status(REPEATER_KEY)
        assert exc.value.status_code == 400
