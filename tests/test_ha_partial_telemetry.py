"""Fork: repeater telemetry that reaches Home Assistant in parts.

A status read over the LAN has no LPP sensors, and the LPP fetch has no status. The value
templates leave an entity alone when its key is missing, the LPP fetch sends an LPP-only
message, and discovery keeps the LPP entities after a LAN read.
"""

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.fanout.mqtt_ha import (
    MqttHaModule,
    _device_payload,
    _lpp_discovery_configs,
    _node_id,
    _repeater_discovery_configs,
    _repeater_telemetry_payload,
    _value_template,
)
from app.radio import radio_manager
from app.repository import RepeaterTelemetryRepository
from app.routers.repeaters import repeater_lpp_telemetry
from tests.test_mqtt_ha import _base_config
from tests.test_repeater_routes import KEY_A, _insert_contact, _mock_mc

REP = "ccdd11223344"


class TestValueTemplates:
    def test_template_checks_the_key(self):
        assert _value_template("battery_volts") == (
            "{% if 'battery_volts' in value_json %}{{ value_json.battery_volts }}{% endif %}"
        )

    def test_status_and_lpp_sensors_use_it(self):
        for _, cfg in _repeater_discovery_configs("mc", REP, "Rep1", None):
            assert cfg["value_template"].startswith("{% if '")
        device = _device_payload(REP, "Rep1", "Repeater")
        sensors = [{"channel": 1, "type_name": "voltage", "value": 4.0}]
        [(_, cfg)] = _lpp_discovery_configs("mc", REP, device, sensors, "mc/x/telemetry")
        assert cfg["value_template"] == _value_template("lpp_voltage_ch1")


class TestPayload:
    def test_lpp_only_snapshot_has_no_status_keys(self):
        payload = _repeater_telemetry_payload(
            {"lpp_sensors": [{"channel": 1, "type_name": "voltage", "value": 4.03}]}
        )
        assert payload == {"lpp_voltage_ch1": 4.03}

    def test_status_without_lpp_has_no_lpp_keys(self):
        payload = _repeater_telemetry_payload({"battery_volts": 4.1, "noise_floor_dbm": None})
        assert payload == {"battery_volts": 4.1, "noise_floor_dbm": None}

    @pytest.mark.asyncio
    async def test_on_telemetry_publishes_lpp_only(self):
        mod = MqttHaModule("test", _base_config(tracked_repeaters=[REP]))
        mod._publisher = MagicMock()
        mod._publisher.connected = True
        mod._publisher.publish = AsyncMock()
        mod._discovery_topics = [
            f"homeassistant/sensor/meshcore_{_node_id(REP)}/lpp_voltage_ch1/config"
        ]

        await mod.on_telemetry(
            {
                "public_key": REP,
                "lpp_sensors": [{"channel": 1, "type_name": "voltage", "value": 4.03}],
            }
        )

        topic, payload = mod._publisher.publish.call_args.args[:2]
        assert topic == f"meshcore/{_node_id(REP)}/telemetry"
        assert payload == {"lpp_voltage_ch1": 4.03}


class TestDiscoveryAfterLanRead:
    def _module(self):
        mod = MqttHaModule("test", _base_config(tracked_repeaters=[REP]))
        mod._publisher = MagicMock()
        mod._publisher.publish = AsyncMock()
        mod._radio_key = "aabbccddeeff"
        mod._radio_name = "MyRadio"
        mod._resolve_contact_name = AsyncMock(return_value="Rep1")
        return mod

    @pytest.mark.asyncio
    async def test_lpp_entities_come_from_the_newest_snapshot_with_lpp(self):
        mod = self._module()
        mod._resolve_latest_telemetry = AsyncMock(
            return_value={"timestamp": 2000, "data": {"battery_volts": 4.1}}
        )
        mod._resolve_latest_lpp_telemetry = AsyncMock(
            return_value={
                "timestamp": 1000,
                "data": {
                    "battery_volts": 3.9,
                    "lpp_sensors": [{"channel": 1, "type_name": "voltage", "value": 4.03}],
                },
            }
        )

        await mod._publish_discovery()

        topics = [c.args[0] for c in mod._publisher.publish.call_args_list]
        assert f"homeassistant/sensor/meshcore_{_node_id(REP)}/lpp_voltage_ch1/config" in topics
        state = [
            c.args[1]
            for c in mod._publisher.publish.call_args_list
            if c.args[0] == f"meshcore/{_node_id(REP)}/telemetry"
        ][-1]
        # the newest status, with the last known LPP values
        assert state["battery_volts"] == 4.1
        assert state["lpp_voltage_ch1"] == 4.03

    @pytest.mark.asyncio
    async def test_snapshot_with_lpp_needs_no_second_lookup(self):
        mod = self._module()
        mod._resolve_latest_telemetry = AsyncMock(
            return_value={
                "timestamp": 2000,
                "data": {"lpp_sensors": [{"channel": 1, "type_name": "voltage", "value": 4.0}]},
            }
        )
        mod._resolve_latest_lpp_telemetry = AsyncMock()

        await mod._publish_discovery()

        mod._resolve_latest_lpp_telemetry.assert_not_called()


class TestLatestWithLpp:
    @pytest.mark.asyncio
    async def test_skips_snapshots_without_lpp(self, test_db):
        await _insert_contact(KEY_A, name="Repeater", contact_type=2)
        now = int(time.time())
        await RepeaterTelemetryRepository.record(
            KEY_A,
            now - 300,
            {"lpp_sensors": [{"channel": 1, "type_name": "voltage", "value": 4.0}]},
        )
        await RepeaterTelemetryRepository.record(KEY_A, now - 200, {"battery_volts": 4.1})
        await RepeaterTelemetryRepository.record(KEY_A, now - 100, {"lpp_sensors": []})

        row = await RepeaterTelemetryRepository.get_latest_with_lpp(KEY_A)

        assert row is not None and row["timestamp"] == now - 300

    @pytest.mark.asyncio
    async def test_none_without_lpp(self, test_db):
        await _insert_contact(KEY_A, name="Repeater", contact_type=2)
        await RepeaterTelemetryRepository.record(KEY_A, int(time.time()), {"battery_volts": 4.1})
        assert await RepeaterTelemetryRepository.get_latest_with_lpp(KEY_A) is None


class TestLppFetchReachesTheFanout:
    async def _fetch(self, readings):
        mc = _mock_mc()
        await _insert_contact(KEY_A, name="Repeater", contact_type=2)
        mc.commands.req_telemetry_sync = AsyncMock(return_value=readings)
        broadcast = AsyncMock()
        with (
            patch("app.routers.repeaters.radio_manager.require_connected", return_value=mc),
            patch.object(radio_manager, "_meshcore", mc),
            patch("app.fanout.manager.fanout_manager.broadcast_telemetry", broadcast),
        ):
            await repeater_lpp_telemetry(KEY_A)
            await asyncio.sleep(0)
        return broadcast

    @pytest.mark.asyncio
    async def test_sends_lpp_only_and_stores_nothing(self, test_db):
        broadcast = await self._fetch(
            [
                {"channel": 1, "type": "voltage", "value": 4.03},
                {"channel": 2, "type": "gps", "value": {"latitude": 53.2, "longitude": 6.7}},
            ]
        )

        broadcast.assert_awaited_once()
        data = broadcast.call_args.args[0]
        assert data["public_key"] == KEY_A
        assert data["lpp_sensors"] == [{"channel": 1, "type_name": "voltage", "value": 4.03}]
        assert "battery_volts" not in data
        assert await RepeaterTelemetryRepository.get_latest(KEY_A) is None

    @pytest.mark.asyncio
    async def test_nothing_sent_without_scalar_readings(self, test_db):
        broadcast = await self._fetch(
            [{"channel": 2, "type": "gps", "value": {"latitude": 53.2, "longitude": 6.7}}]
        )
        broadcast.assert_not_called()
