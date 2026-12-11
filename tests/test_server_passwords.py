"""Saved repeater / room-server passwords: encryption at rest and the login API."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from meshcore import EventType

from app import keystore
from app.models import RepeaterLoginRequest
from app.radio import radio_manager
from app.repository import ContactRepository
from app.repository import server_passwords as server_passwords_repo
from app.repository.server_passwords import ServerPasswordRepository
from app.routers.repeaters import (
    delete_server_password,
    get_server_password_status,
    repeater_login,
)
from app.routers.rooms import room_login
from app.services import server_passwords

REPEATER_KEY = "ab" * 32
OTHER_REPEATER_KEY = "cd" * 32
ROOM_KEY = "ef" * 32
RADIO_KEY_A = bytes(range(64))
RADIO_KEY_B = bytes(range(64, 128))


@pytest.fixture(autouse=True)
def _radio_key():
    prev_mc = radio_manager._meshcore
    keystore.set_private_key(RADIO_KEY_A)
    yield
    keystore.clear_keys()
    radio_manager._meshcore = prev_mc


async def _insert_contact(public_key: str, contact_type: int, name: str = "Server") -> None:
    await ContactRepository.upsert(
        {
            "public_key": public_key,
            "name": name,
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


def _radio_result(event_type, payload=None):
    result = MagicMock()
    result.type = event_type
    result.payload = payload or {}
    return result


def _mock_mc(reply: EventType | None):
    """A radio whose login draws ``reply`` (LOGIN_SUCCESS / LOGIN_FAILED)."""
    mc = MagicMock()
    subscriptions = {}

    def _subscribe(event_type, callback, attribute_filters=None):
        subscriptions[event_type] = callback
        return MagicMock(unsubscribe=MagicMock())

    async def _send_login(public_key, password):
        mc.sent_passwords.append(password)
        if reply is not None:
            subscriptions[reply](_radio_result(reply))
        return _radio_result(EventType.MSG_SENT)

    mc.sent_passwords = []
    mc.subscribe = MagicMock(side_effect=_subscribe)
    mc.commands.send_login = AsyncMock(side_effect=_send_login)
    mc.commands.add_contact = AsyncMock(return_value=_radio_result(EventType.OK))
    mc.commands.get_msg = AsyncMock()
    mc.stop_auto_message_fetching = AsyncMock()
    mc.start_auto_message_fetching = AsyncMock()
    return mc


async def _login(router_fn, router_module, public_key, request, reply=EventType.LOGIN_SUCCESS):
    mc = _mock_mc(reply)
    with (
        patch(f"app.routers.{router_module}.radio_manager.require_connected", return_value=mc),
        patch.object(radio_manager, "_meshcore", mc),
    ):
        response = await router_fn(public_key, request)
    return response, mc.sent_passwords


class TestEncryption:
    @pytest.mark.asyncio
    async def test_round_trip_and_no_plaintext_in_database(self, test_db):
        await server_passwords.save_password(REPEATER_KEY, "s3cret-pass")

        assert await server_passwords.load_password(REPEATER_KEY) == "s3cret-pass"
        async with server_passwords_repo.db.readonly() as conn:
            async with conn.execute("SELECT * FROM server_passwords") as cursor:
                rows = [tuple(row) for row in await cursor.fetchall()]
        assert len(rows) == 1
        assert b"s3cret-pass" not in repr(rows).encode()
        assert b"s3cret-pass" not in rows[0][1]

    @pytest.mark.asyncio
    async def test_same_password_gives_different_ciphertext(self, test_db):
        await server_passwords.save_password(REPEATER_KEY, "same")
        first = (await ServerPasswordRepository.get(REPEATER_KEY)).ciphertext
        await server_passwords.save_password(REPEATER_KEY, "same")
        second = (await ServerPasswordRepository.get(REPEATER_KEY)).ciphertext
        assert first != second  # random nonce

    @pytest.mark.asyncio
    async def test_other_radio_identity_cannot_decrypt(self, test_db):
        await server_passwords.save_password(REPEATER_KEY, "s3cret")
        keystore.set_private_key(RADIO_KEY_B)

        with pytest.raises(server_passwords.SavedPasswordUnavailable, match="different radio"):
            await server_passwords.load_password(REPEATER_KEY)
        saved, usable, detail = await server_passwords.password_status(REPEATER_KEY)
        assert (saved, usable) == (True, False)
        assert "different radio" in detail

    @pytest.mark.asyncio
    async def test_blob_copied_to_another_contact_does_not_decrypt(self, test_db):
        await server_passwords.save_password(REPEATER_KEY, "s3cret")
        stored = await ServerPasswordRepository.get(REPEATER_KEY)
        await ServerPasswordRepository.upsert(
            OTHER_REPEATER_KEY, stored.ciphertext, stored.radio_public_key
        )

        with pytest.raises(server_passwords.SavedPasswordUnavailable, match="decrypted"):
            await server_passwords.load_password(OTHER_REPEATER_KEY)

    @pytest.mark.asyncio
    async def test_without_radio_key(self, test_db):
        await server_passwords.save_password(REPEATER_KEY, "s3cret")
        keystore.clear_keys()

        with pytest.raises(server_passwords.SavedPasswordUnavailable, match="private key"):
            await server_passwords.save_password(OTHER_REPEATER_KEY, "x")
        saved, usable, detail = await server_passwords.password_status(REPEATER_KEY)
        assert (saved, usable) == (True, False)
        assert "private key" in detail
        # Nothing saved needs no key to report.
        assert await server_passwords.password_status(OTHER_REPEATER_KEY) == (False, False, None)


class TestLoginApi:
    @pytest.mark.asyncio
    async def test_remember_saves_after_confirmed_login(self, test_db):
        await _insert_contact(REPEATER_KEY, contact_type=2)

        response, sent = await _login(
            repeater_login,
            "repeaters",
            REPEATER_KEY,
            RepeaterLoginRequest(password="s3cret", remember_password=True),
        )

        assert response.authenticated is True
        assert response.password_saved is True
        assert sent == ["s3cret"]
        assert await server_passwords.load_password(REPEATER_KEY) == "s3cret"

    @pytest.mark.asyncio
    async def test_unconfirmed_login_does_not_save(self, test_db):
        await _insert_contact(REPEATER_KEY, contact_type=2)
        await server_passwords.save_password(REPEATER_KEY, "good")

        response, _sent = await _login(
            repeater_login,
            "repeaters",
            REPEATER_KEY,
            RepeaterLoginRequest(password="typo", remember_password=True),
            reply=EventType.LOGIN_FAILED,
        )

        assert response.authenticated is False
        assert response.password_saved is False
        assert response.password_note
        assert await server_passwords.load_password(REPEATER_KEY) == "good"

    @pytest.mark.asyncio
    async def test_use_saved_password(self, test_db):
        await _insert_contact(REPEATER_KEY, contact_type=2)
        await server_passwords.save_password(REPEATER_KEY, "s3cret")

        response, sent = await _login(
            repeater_login,
            "repeaters",
            REPEATER_KEY,
            RepeaterLoginRequest(use_saved_password=True),
        )

        assert response.authenticated is True
        assert response.password_saved is None
        assert sent == ["s3cret"]

    @pytest.mark.asyncio
    async def test_typed_password_wins_over_saved(self, test_db):
        await _insert_contact(REPEATER_KEY, contact_type=2)
        await server_passwords.save_password(REPEATER_KEY, "old")

        _response, sent = await _login(
            repeater_login,
            "repeaters",
            REPEATER_KEY,
            RepeaterLoginRequest(password="new", use_saved_password=True),
        )

        assert sent == ["new"]
        assert await server_passwords.load_password(REPEATER_KEY) == "old"

    @pytest.mark.asyncio
    async def test_use_saved_without_saved_password_is_409(self, test_db):
        await _insert_contact(REPEATER_KEY, contact_type=2)

        with pytest.raises(HTTPException) as exc:
            await _login(
                repeater_login,
                "repeaters",
                REPEATER_KEY,
                RepeaterLoginRequest(use_saved_password=True),
            )
        assert exc.value.status_code == 409

    @pytest.mark.asyncio
    async def test_remember_false_forgets(self, test_db):
        await _insert_contact(REPEATER_KEY, contact_type=2)
        await server_passwords.save_password(REPEATER_KEY, "s3cret")

        await _login(
            repeater_login,
            "repeaters",
            REPEATER_KEY,
            RepeaterLoginRequest(password="s3cret", remember_password=False),
        )

        assert await server_passwords.load_password(REPEATER_KEY) is None

    @pytest.mark.asyncio
    async def test_guest_login_leaves_saved_password_alone(self, test_db):
        await _insert_contact(REPEATER_KEY, contact_type=2)
        await server_passwords.save_password(REPEATER_KEY, "s3cret")

        _response, sent = await _login(
            repeater_login,
            "repeaters",
            REPEATER_KEY,
            RepeaterLoginRequest(password="", remember_password=False),
        )

        assert sent == [""]
        assert await server_passwords.load_password(REPEATER_KEY) == "s3cret"

    @pytest.mark.asyncio
    async def test_room_login_saves_and_reuses(self, test_db):
        await _insert_contact(ROOM_KEY, contact_type=3)

        response, _sent = await _login(
            room_login,
            "rooms",
            ROOM_KEY,
            RepeaterLoginRequest(password="room-pw", remember_password=True),
        )
        assert response.password_saved is True

        _response, sent = await _login(
            room_login, "rooms", ROOM_KEY, RepeaterLoginRequest(use_saved_password=True)
        )
        assert sent == ["room-pw"]


class TestStatusApi:
    @pytest.mark.asyncio
    async def test_status_and_delete_never_return_the_password(self, test_db):
        await _insert_contact(REPEATER_KEY, contact_type=2)
        await server_passwords.save_password(REPEATER_KEY, "s3cret")

        status = await get_server_password_status(REPEATER_KEY)
        assert status.saved is True
        assert status.usable is True
        assert "s3cret" not in status.model_dump_json()

        await delete_server_password(REPEATER_KEY)
        status = await get_server_password_status(REPEATER_KEY)
        assert (status.saved, status.usable) == (False, False)

    @pytest.mark.asyncio
    async def test_status_rejects_non_server_contact(self, test_db):
        await _insert_contact(REPEATER_KEY, contact_type=1)
        with pytest.raises(HTTPException) as exc:
            await get_server_password_status(REPEATER_KEY)
        assert exc.value.status_code == 400

    @pytest.mark.asyncio
    async def test_deleting_contact_deletes_saved_password(self, test_db):
        await _insert_contact(REPEATER_KEY, contact_type=2)
        await server_passwords.save_password(REPEATER_KEY, "s3cret")

        await ContactRepository.delete(REPEATER_KEY)

        assert await ServerPasswordRepository.get(REPEATER_KEY) is None
