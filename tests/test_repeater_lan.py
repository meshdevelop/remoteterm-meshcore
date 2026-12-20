"""LAN access to repeaters through the firmware's web config portal."""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.models import CommandResponse, Contact
from app.repository.repeater_lan_settings import RepeaterLanSettingsRepository
from app.services import repeater_lan

KEY = "ab" * 32
IP = "192.168.18.58"
PASSWORD = "secret"


def _contact() -> Contact:
    return Contact(public_key=KEY, name="Repeater", type=2)


class FakePortal:
    """Just enough of WebConfigServer: status, login, cli + result, logout."""

    def __init__(self, node_id: str = KEY[:16], password: str = PASSWORD):
        self.node_id = node_id
        self.password = password
        self.token: str | None = None
        self.batches: list[list[str]] = []
        self.pending: dict[str, list[str]] = {}
        self.busy_once = False
        self.expire_once = False
        self.down = False
        self.logged_out = False
        self.replies: dict[str, str] = {}
        self.running = False  # web config off until `start webconfig`

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("down", request=request)
        path = request.url.path
        authed = request.headers.get("cookie") == f"wcs={self.token}" and self.token
        if not self.running:
            raise httpx.ConnectError("connection refused", request=request)
        if path == "/api/status":
            return httpx.Response(200, json={"mode": "lan", "node_id": self.node_id})
        if path == "/api/login":
            if json.loads(request.content)["password"] != self.password:
                return httpx.Response(401, json={"error": "wrong password"})
            self.token = "f" * 32 if self.token != "f" * 32 else "e" * 32
            return httpx.Response(
                200, json={"ok": True}, headers={"Set-Cookie": f"wcs={self.token}; Path=/"}
            )
        if path == "/api/logout":
            self.logged_out = True
            self.token = None
            return httpx.Response(200, json={"ok": True})
        if path == "/api/cli":
            if self.expire_once:
                self.expire_once = False
                self.token = "0" * 32  # someone else logged in on the portal
            if not authed or request.headers.get("cookie") != f"wcs={self.token}":
                return httpx.Response(401, json={"error": "auth"})
            if self.busy_once:
                self.busy_once = False
                return httpx.Response(409, json={"error": "busy"})
            body = json.loads(request.content)
            self.batches.append(body["cmds"])
            self.pending[body["reqid"]] = [
                "> " + self.replies.get(c, f"reply to {c}") for c in body["cmds"]
            ]
            return httpx.Response(202, json={"state": "running", "total": len(body["cmds"])})
        if path == "/api/cli/result":
            if not authed:
                return httpx.Response(401, json={"error": "auth"})
            reqid = request.url.params["reqid"]
            start = int(request.url.params.get("from", "0"))
            replies = self.pending[reqid]
            # Hand them out one per poll, like a draining batch.
            page = replies[start : start + 1]
            done = start + len(page) >= len(replies)
            return httpx.Response(
                200,
                json={
                    "state": "done" if done else "running",
                    "total": len(replies),
                    "results": [{"ok": True, "reply": r} for r in page],
                },
            )
        return httpx.Response(404)


@pytest.fixture(autouse=True)
def _reset():
    repeater_lan.reset_for_tests()
    yield
    repeater_lan.reset_for_tests()


@pytest.fixture
def portal():
    fake = FakePortal()
    _PORTALS.append(fake)

    def client():
        return httpx.AsyncClient(transport=httpx.MockTransport(fake.handler), trust_env=False)

    with (
        patch.object(repeater_lan, "_client", client),
        patch.object(repeater_lan, "STATUS_RETRY_DELAY_S", 0),
        patch.object(repeater_lan, "RESULT_POLL_S", 0),
        patch.object(repeater_lan, "PORTAL_GONE_TIMEOUT_S", 0.2),
        patch.object(repeater_lan, "PORTAL_RELEASE_GRACE_S", 0),
    ):
        yield fake
    _PORTALS.remove(fake)


_PORTALS: list[FakePortal] = []


def _lora(replies: dict[str, str | None]):
    """batch_cli_fetch stand-in for the LoRa steps; records the commands.

    `start webconfig` / `stop webconfig` switch the current fake portal on and off.
    """
    sent: list[str] = []

    async def fake(contact, op, commands):
        out = {}
        for cmd, field in commands:
            sent.append(cmd)
            reply = replies.get(cmd)
            out[field] = reply
            if _PORTALS and cmd == "start webconfig" and reply and "started" in reply:
                _PORTALS[-1].running = True
            if _PORTALS and cmd == "stop webconfig":
                _PORTALS[-1].running = False
        return out

    return fake, sent


LINK_OK = "wifi: connected, IP: 192.168.18.58, RSSI: -67 dBm, uptime: 8h 29m 31s"
STARTED = "WebConfig started: http://192.168.18.58/ (admin password login)"


class TestParsing:
    def test_link_status(self):
        assert repeater_lan.parse_link_status(LINK_OK) == ("wifi", IP)
        assert repeater_lan.parse_link_status("connected, IP: 10.0.0.5, RSSI: -50 dBm") == (
            None,
            "10.0.0.5",
        )
        assert repeater_lan.parse_link_status("ethernet: connected, IP: 10.1.2.3") == (
            "ethernet",
            "10.1.2.3",
        )
        assert repeater_lan.parse_link_status("wifi: disconnected (reason: 201)") is None
        assert repeater_lan.parse_link_status("Unknown command") is None
        assert repeater_lan.parse_link_status(None) is None

    def test_start_reply(self):
        assert repeater_lan.parse_start_reply(STARTED) == ("started", IP)
        assert repeater_lan.parse_start_reply("Err: webconfig already running") == (
            "running",
            None,
        )
        assert repeater_lan.parse_start_reply(
            "WebConfig Ethernet setup: http://10.0.0.2/ code 123456"
        ) == ("setup", None)
        assert repeater_lan.parse_start_reply("Err: port 80 is in use by ota")[0] == "error"
        assert repeater_lan.parse_start_reply(None)[0] == "error"

    def test_lan_address(self):
        assert repeater_lan.is_lan_address("192.168.18.58")
        assert repeater_lan.is_lan_address("10.0.0.1")
        assert not repeater_lan.is_lan_address("8.8.8.8")
        assert not repeater_lan.is_lan_address("127.0.0.1")
        assert not repeater_lan.is_lan_address("nonsense")

    def test_lora_only(self):
        assert repeater_lan.lora_only("clock sync")
        assert repeater_lan.lora_only("get acl")
        assert repeater_lan.lora_only("stop webconfig")
        assert not repeater_lan.lora_only("get radio")


class TestConnect:
    @pytest.mark.asyncio
    async def test_connect_and_run(self, portal):
        repeater_lan.remember_password(KEY, PASSWORD)
        fake, sent = _lora({"get link.status": LINK_OK, "start webconfig": STARTED})
        with patch("app.routers.server_control.batch_cli_fetch", fake):
            session = await repeater_lan.connect(_contact())
        assert sent == ["get link.status", "start webconfig"]
        assert (session.ip, session.medium, session.started_by_us) == (IP, "wifi", True)

        replies = await repeater_lan.run_commands(_contact(), ["ver", "get radio"])
        assert replies == ["reply to ver", "reply to get radio"]
        assert portal.batches == [["ver", "get radio"]]

    @pytest.mark.asyncio
    async def test_wrong_node_gets_no_password(self, portal):
        portal.node_id = "cd" * 8
        repeater_lan.remember_password(KEY, PASSWORD)
        fake, sent = _lora({"get link.status": LINK_OK, "start webconfig": STARTED})
        with patch("app.routers.server_control.batch_cli_fetch", fake):
            with pytest.raises(repeater_lan.LanError, match="different node"):
                await repeater_lan.connect(_contact())
        assert portal.token is None
        assert sent[-1] == "stop webconfig"  # we started it, so we stop it
        assert "different node" in (repeater_lan.get_detail(KEY) or "")

    @pytest.mark.asyncio
    async def test_no_password(self, portal):
        fake, sent = _lora({})
        with (
            patch("app.routers.server_control.batch_cli_fetch", fake),
            patch("app.services.server_passwords.load_password", AsyncMock(return_value=None)),
        ):
            with pytest.raises(repeater_lan.LanError, match="admin password"):
                await repeater_lan.connect(_contact())
        assert sent == []

    @pytest.mark.asyncio
    async def test_no_link(self, portal):
        repeater_lan.remember_password(KEY, PASSWORD)
        fake, sent = _lora({"get link.status": "Unknown command"})
        with patch("app.routers.server_control.batch_cli_fetch", fake):
            with pytest.raises(repeater_lan.LanError, match="no network link"):
                await repeater_lan.connect(_contact())
        assert sent == ["get link.status"]

    @pytest.mark.asyncio
    async def test_public_address_refused(self, portal):
        repeater_lan.remember_password(KEY, PASSWORD)
        fake, sent = _lora({"get link.status": "wifi: connected, IP: 8.8.8.8"})
        with patch("app.routers.server_control.batch_cli_fetch", fake):
            with pytest.raises(repeater_lan.LanError, match="not a private"):
                await repeater_lan.connect(_contact())

    @pytest.mark.asyncio
    async def test_unreachable_stops_portal(self, portal):
        portal.down = True
        repeater_lan.remember_password(KEY, PASSWORD)
        fake, sent = _lora({"get link.status": LINK_OK, "start webconfig": STARTED})
        with patch("app.routers.server_control.batch_cli_fetch", fake):
            with pytest.raises(repeater_lan.LanError, match="not reachable"):
                await repeater_lan.connect(_contact())
        assert sent == ["get link.status", "start webconfig", "stop webconfig"]

    @pytest.mark.asyncio
    async def test_already_running_is_used_and_stopped_on_close(self, portal):
        """A running portal needs no start, and is stopped on close all the same:
        RemoteTerm may have started it before a restart and lost track of that."""
        portal.running = True
        repeater_lan.remember_password(KEY, PASSWORD)
        fake, sent = _lora({"get link.status": LINK_OK, "stop webconfig": "OK"})
        with patch("app.routers.server_control.batch_cli_fetch", fake):
            session = await repeater_lan.connect(_contact())
            assert session.started_by_us is False
            await repeater_lan.disconnect(_contact())
        assert sent == ["get link.status", "stop webconfig"]  # no start, but a stop
        assert portal.logged_out
        assert repeater_lan.get_session(KEY) is None

    @pytest.mark.asyncio
    async def test_disconnect_stops_what_we_started(self, portal):
        repeater_lan.remember_password(KEY, PASSWORD)
        fake, sent = _lora({"get link.status": LINK_OK, "start webconfig": STARTED})
        with patch("app.routers.server_control.batch_cli_fetch", fake):
            await repeater_lan.connect(_contact())
            await repeater_lan.disconnect(_contact())
        assert sent[-1] == "stop webconfig"


class TestRunCommands:
    async def _connected(self, portal):
        portal.running = True
        repeater_lan.remember_password(KEY, PASSWORD)
        fake, _ = _lora({"get link.status": LINK_OK})
        with patch("app.routers.server_control.batch_cli_fetch", fake):
            await repeater_lan.connect(_contact())

    @pytest.mark.asyncio
    async def test_no_session_means_lora(self, portal):
        assert await repeater_lan.run_commands(_contact(), ["ver"]) is None

    @pytest.mark.asyncio
    async def test_lora_only_commands(self, portal):
        await self._connected(portal)
        assert await repeater_lan.run_commands(_contact(), ["clock sync"]) is None
        assert portal.batches == []

    @pytest.mark.asyncio
    async def test_relogin_after_portal_session_taken(self, portal):
        await self._connected(portal)
        portal.expire_once = True
        assert await repeater_lan.run_commands(_contact(), ["ver"]) == ["reply to ver"]

    @pytest.mark.asyncio
    async def test_busy_retried(self, portal):
        await self._connected(portal)
        portal.busy_once = True
        with patch("app.services.repeater_lan.asyncio.sleep", AsyncMock()):
            assert await repeater_lan.run_commands(_contact(), ["ver"]) == ["reply to ver"]

    @pytest.mark.asyncio
    async def test_chunks_of_24(self, portal):
        await self._connected(portal)
        cmds = [f"get x{i}" for i in range(30)]
        replies = await repeater_lan.run_commands(_contact(), cmds)
        assert replies is not None and len(replies) == 30
        assert [len(b) for b in portal.batches] == [24, 6]

    @pytest.mark.asyncio
    async def test_connection_lost_drops_session(self, portal):
        await self._connected(portal)
        portal.down = True
        assert await repeater_lan.run_commands(_contact(), ["ver"]) is None
        assert repeater_lan.get_session(KEY) is None
        assert "LAN connection lost" in (repeater_lan.get_detail(KEY) or "")

    @pytest.mark.asyncio
    async def test_batch_cli_fetch_uses_lan(self, portal):
        from app.routers.server_control import batch_cli_fetch

        await self._connected(portal)
        result = await batch_cli_fetch(_contact(), "test", [("ver", "fw"), ("get tx", "tx")])
        assert result == {"fw": "reply to ver", "tx": "reply to get tx"}


class TestEndpoints:
    @pytest.mark.asyncio
    async def test_switch_defaults_off_and_persists(self, test_db):
        assert await RepeaterLanSettingsRepository.is_enabled(KEY) is False
        await RepeaterLanSettingsRepository.set_enabled(KEY, True)
        assert await RepeaterLanSettingsRepository.is_enabled(KEY) is True
        await RepeaterLanSettingsRepository.set_enabled(KEY, False)
        assert await RepeaterLanSettingsRepository.is_enabled(KEY) is False

    @pytest.mark.asyncio
    async def test_connect_refused_while_off(self, test_db):
        from fastapi import HTTPException

        from app.routers.repeaters import connect_repeater_lan

        with patch(
            "app.routers.repeaters._resolve_contact_or_404", AsyncMock(return_value=_contact())
        ):
            with pytest.raises(HTTPException) as exc:
                await connect_repeater_lan(KEY)
        assert exc.value.status_code == 409

    @pytest.mark.asyncio
    async def test_switching_off_disconnects(self, test_db, portal):
        from app.models import RepeaterLanUpdate
        from app.routers.repeaters import get_repeater_lan, set_repeater_lan

        await TestRunCommands()._connected(portal)
        with (
            patch(
                "app.routers.repeaters._resolve_contact_or_404",
                AsyncMock(return_value=_contact()),
            ),
        ):
            status = await get_repeater_lan(KEY)
            assert status.connected and status.ip == IP and status.enabled is False
            status = await set_repeater_lan(KEY, RepeaterLanUpdate(enabled=False))
        assert status.connected is False
        assert portal.logged_out


STATS = {
    "stats-core": '{"battery_mv":4174,"uptime_secs":57270,"errors":0,"queue_len":0}',
    "stats-radio": (
        '{"noise_floor":-111,"last_rssi":-112,"last_snr":-0.25,'
        '"tx_air_secs":553,"rx_air_secs":5348}'
    ),
    "stats-packets": (
        '{"recv":17517,"sent":1765,"flood_tx":1511,"direct_tx":254,'
        '"flood_rx":17047,"direct_rx":458,"recv_errors":3124}'
    ),
}


class TestLanTelemetry:
    def test_parse(self):
        status = repeater_lan.parse_lan_status([STATS[c] for c in repeater_lan.LAN_STATUS_COMMANDS])
        assert status is not None
        assert status.battery_volts == pytest.approx(4.174)
        assert (status.uptime_seconds, status.tx_queue_len, status.full_events) == (57270, 0, 0)
        assert (status.noise_floor_dbm, status.last_rssi_dbm) == (-111, -112)
        assert status.last_snr_db == pytest.approx(-0.25)
        assert (status.airtime_seconds, status.rx_airtime_seconds) == (553, 5348)
        assert (status.packets_received, status.packets_sent) == (17517, 1765)
        assert (status.sent_flood, status.sent_direct) == (1511, 254)
        assert (status.recv_flood, status.recv_direct, status.recv_errors) == (17047, 458, 3124)
        assert status.flood_dups is None and status.direct_dups is None

    def test_parse_rejects_unknown_or_partial(self):
        good = [STATS[c] for c in repeater_lan.LAN_STATUS_COMMANDS]
        assert repeater_lan.parse_lan_status(["Unknown command", *good[1:]]) is None
        assert repeater_lan.parse_lan_status([good[0], '{"noise_floor":-111}', good[2]]) is None
        assert repeater_lan.parse_lan_status(good[:2]) is None
        assert repeater_lan.parse_lan_status(None) is None

    @pytest.mark.asyncio
    async def test_status_endpoint_uses_lan(self, test_db, portal):
        from app.routers.repeaters import repeater_status
        from tests.test_repeater_routes import _insert_contact

        await _insert_contact(KEY, name="Repeater", contact_type=2)
        portal.replies = dict(STATS)
        await TestRunCommands()._connected(portal)
        radio = AsyncMock(side_effect=AssertionError("LoRa must not be used"))
        with (
            patch("app.routers.repeaters.radio_manager.require_connected"),
            patch(
                "app.routers.repeaters._resolve_contact_or_404",
                AsyncMock(return_value=_contact()),
            ),
            patch("app.routers.repeaters.radio_manager.radio_operation", radio),
        ):
            response = await repeater_status(KEY)
        assert response.noise_floor_dbm == -111
        assert response.flood_dups is None
        assert portal.batches[-1] == list(repeater_lan.LAN_STATUS_COMMANDS)
        # Recorded like a LoRa fetch, so history and fanout keep working.
        assert len(response.telemetry_history) == 1


class TestPortalFreeingCommands:
    @pytest.mark.asyncio
    async def test_start_ota_closes_session_and_stops_portal_first(self, portal):
        from app.routers.server_control import send_contact_cli_command

        repeater_lan.remember_password(KEY, PASSWORD)
        fake, sent = _lora({"get link.status": LINK_OK, "start webconfig": STARTED})
        with patch("app.routers.server_control.batch_cli_fetch", fake):
            await repeater_lan.connect(_contact())
            lora = MagicMock(side_effect=RuntimeError("LoRa path reached"))
            with patch("app.routers.server_control.radio_manager.radio_operation", lora):
                with pytest.raises(RuntimeError, match="LoRa path reached"):
                    await send_contact_cli_command(_contact(), "start ota", operation_name="t")
        assert sent[-1] == "stop webconfig"
        assert portal.logged_out
        assert repeater_lan.get_session(KEY) is None
        assert "start ota" in (repeater_lan.get_detail(KEY) or "")
        # Panes now use LoRa.
        assert await repeater_lan.run_commands(_contact(), ["ver"]) is None

    @pytest.mark.asyncio
    async def test_stop_webconfig_closes_session_without_second_stop(self, portal):
        repeater_lan.remember_password(KEY, PASSWORD)
        fake, sent = _lora({"get link.status": LINK_OK, "start webconfig": STARTED})
        with patch("app.routers.server_control.batch_cli_fetch", fake):
            await repeater_lan.connect(_contact())
            await repeater_lan.release_for_command(_contact(), "stop webconfig")
        assert "stop webconfig" not in sent
        assert repeater_lan.get_session(KEY) is None

    @pytest.mark.asyncio
    async def test_other_commands_keep_session(self, portal):
        await TestRunCommands()._connected(portal)
        await repeater_lan.release_for_command(_contact(), "get radio")
        assert repeater_lan.get_session(KEY) is not None


class TestStartFlow:
    @pytest.mark.asyncio
    async def test_running_portal_of_other_node_is_refused(self, portal):
        portal.running = True
        portal.node_id = "cd" * 8
        repeater_lan.remember_password(KEY, PASSWORD)
        fake, sent = _lora({"get link.status": LINK_OK})
        with patch("app.routers.server_control.batch_cli_fetch", fake):
            with pytest.raises(repeater_lan.LanError, match="different node"):
                await repeater_lan.connect(_contact())
        assert sent == ["get link.status"] and portal.token is None

    @pytest.mark.asyncio
    async def test_still_stopping_is_retried_once(self, portal):
        repeater_lan.remember_password(KEY, PASSWORD)
        replies = iter(["Err: webconfig still stopping, retry shortly", STARTED])
        sent: list[str] = []

        async def fake(contact, op, commands):
            out = {}
            for cmd, field in commands:
                sent.append(cmd)
                if cmd == "get link.status":
                    out[field] = LINK_OK
                elif cmd == "start webconfig":
                    out[field] = next(replies)
                    if out[field] == STARTED:
                        portal.running = True
                else:
                    out[field] = None
            return out

        with (
            patch("app.routers.server_control.batch_cli_fetch", fake),
            patch.object(repeater_lan, "STOPPING_RETRY_DELAY_S", 0),
        ):
            session = await repeater_lan.connect(_contact())
        assert sent == ["get link.status", "start webconfig", "start webconfig"]
        assert session.started_by_us is True

    @pytest.mark.asyncio
    async def test_still_stopping_twice_gives_up(self, portal):
        repeater_lan.remember_password(KEY, PASSWORD)
        fake, sent = _lora(
            {
                "get link.status": LINK_OK,
                "start webconfig": "Err: webconfig still stopping, retry shortly",
            }
        )
        with (
            patch("app.routers.server_control.batch_cli_fetch", fake),
            patch.object(repeater_lan, "STOPPING_RETRY_DELAY_S", 0),
        ):
            with pytest.raises(repeater_lan.LanError, match="still stopping"):
                await repeater_lan.connect(_contact())
        assert sent.count("start webconfig") == 2

    def test_parse_stopping(self):
        assert repeater_lan.parse_start_reply("Err: webconfig still stopping, retry shortly") == (
            "stopping",
            None,
        )


class TestStartOta:
    @pytest.mark.asyncio
    async def test_stops_portal_it_did_not_start(self, portal):
        """Webconfig was running before RemoteTerm connected: start ota still stops it."""
        from app.routers.server_control import send_contact_cli_command

        portal.running = True
        repeater_lan.remember_password(KEY, PASSWORD)
        fake, sent = _lora(
            {"get link.status": LINK_OK, "stop webconfig": "OK - webconfig stopping"}
        )
        lora_reply = AsyncMock(
            return_value=CommandResponse(
                command="start ota", response="Started: http://192.168.18.58/update"
            )
        )
        with (
            patch("app.routers.server_control.batch_cli_fetch", fake),
            patch("app.routers.server_control._send_contact_cli_command_lora", lora_reply),
        ):
            session = await repeater_lan.connect(_contact())
            assert session.started_by_us is False
            result = await send_contact_cli_command(_contact(), "start ota", operation_name="t")
        assert sent == ["get link.status", "stop webconfig"]
        assert result.response.startswith("(RemoteTerm: LAN session closed; web config stopped)")
        assert result.response.endswith("Started: http://192.168.18.58/update")
        lora_reply.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_lost_stop_does_not_send_start_ota(self, portal):
        from app.routers.server_control import send_contact_cli_command

        portal.running = True
        repeater_lan.remember_password(KEY, PASSWORD)
        sent: list[str] = []

        async def lossy(contact, op, commands):
            out = {}
            for cmd, field in commands:
                sent.append(cmd)
                out[field] = LINK_OK if cmd == "get link.status" else None  # stop is lost
            return out

        lora_reply = AsyncMock()
        with (
            patch("app.routers.server_control.batch_cli_fetch", lossy),
            patch("app.routers.server_control._send_contact_cli_command_lora", lora_reply),
        ):
            await repeater_lan.connect(_contact())
            result = await send_contact_cli_command(_contact(), "start ota", operation_name="t")
        lora_reply.assert_not_awaited()
        assert "got no reply over LoRa" in result.response
        assert "`start ota` not sent" in result.response
        assert repeater_lan.get_session(KEY) is None  # dashboard on LoRa now

    @pytest.mark.asyncio
    async def test_portal_still_answering_after_stop_reply(self, portal):
        from app.routers.server_control import send_contact_cli_command

        portal.running = True
        repeater_lan.remember_password(KEY, PASSWORD)

        async def stubborn(contact, op, commands):
            # Replies OK but the fake portal keeps running.
            return {
                field: (LINK_OK if cmd == "get link.status" else "OK - webconfig stopping")
                for cmd, field in commands
            }

        lora_reply = AsyncMock()
        with (
            patch("app.routers.server_control.batch_cli_fetch", stubborn),
            patch("app.routers.server_control._send_contact_cli_command_lora", lora_reply),
        ):
            await repeater_lan.connect(_contact())
            result = await send_contact_cli_command(_contact(), "start ota", operation_name="t")
        lora_reply.assert_not_awaited()
        assert "still answers on 192.168.18.58" in result.response
