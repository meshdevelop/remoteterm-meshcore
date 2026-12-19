"""Session login (MESHCORE_AUTH_MODE=session): middleware, login flow and sessions."""

from __future__ import annotations

import base64
import time

import httpx
import pytest
from fastapi import FastAPI

from app import security
from app.config import Settings
from app.repository.auth_sessions import AuthSessionRepository
from app.routers import auth

USER = "mesh"
PASSWORD = "s3cret pw"


def _settings(**overrides) -> Settings:
    values = {
        "serial_port": "",
        "tcp_host": "",
        "ble_address": "",
        "basic_auth_username": USER,
        "basic_auth_password": PASSWORD,
        "auth_mode": "session",
        "auth_session_days": 30,
    }
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
def session_app(test_db):
    """An app with session auth, the auth router, an API route and a page route."""
    previous = security.current_auth_config()
    security.login_throttle.reset()
    app = FastAPI()
    security.add_optional_basic_auth_middleware(app, _settings())
    app.include_router(auth.router, prefix="/api")

    @app.get("/api/protected")
    async def protected():
        return {"ok": True}

    @app.get("/")
    async def page():
        return {"page": True}

    @app.get("/assets/app.js")
    async def asset():
        return {"asset": True}

    yield app
    security._configure(previous)
    security.login_throttle.reset()


def _client(app: FastAPI, *, https: bool = True) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app, client=("10.0.0.5", 1234))
    base = "https://rt.test" if https else "http://rt.test"
    return httpx.AsyncClient(transport=transport, base_url=base, headers={"user-agent": "TestUA"})


async def _login(client: httpx.AsyncClient, password: str = PASSWORD) -> httpx.Response:
    return await client.post("/api/auth/login", json={"username": USER, "password": password})


class TestConfig:
    def test_session_mode_needs_credentials(self):
        with pytest.raises(ValueError, match="AUTH_MODE=session"):
            _settings(basic_auth_username="", basic_auth_password="")

    def test_session_days_bounds(self):
        with pytest.raises(ValueError):
            _settings(auth_session_days=0)
        assert _settings(auth_session_days=7).auth_session_days == 7

    def test_default_is_basic(self):
        assert _settings(auth_mode="basic").session_auth_enabled is False
        assert _settings().session_auth_enabled is True


class TestPublicPaths:
    @pytest.mark.parametrize(
        "path,public",
        [
            ("/", True),
            ("/assets/app.js", True),
            ("/site.webmanifest", True),
            ("/api/auth/login", True),
            ("/api/auth/status", True),
            ("/api/auth/logout", True),
            ("/api/auth/sessions", False),
            ("/api/settings", False),
            ("/api/ws", False),
            ("/api", False),
            ("/docs", False),
            ("/openapi.json", False),
        ],
    )
    def test_is_public_path(self, path, public):
        assert security.is_public_path(path) is public


class TestMiddleware:
    @pytest.mark.asyncio
    async def test_page_shell_is_public_and_api_is_not(self, session_app):
        async with _client(session_app) as client:
            assert (await client.get("/")).status_code == 200
            assert (await client.get("/assets/app.js")).status_code == 200
            response = await client.get("/api/protected")

        assert response.status_code == 401
        assert response.json() == {"detail": "Not logged in"}
        # No browser login dialog in session mode.
        assert "www-authenticate" not in response.headers

    @pytest.mark.asyncio
    async def test_login_sets_secure_cookie_and_unlocks_api(self, session_app):
        async with _client(session_app) as client:
            response = await _login(client)
            assert response.status_code == 200
            cookie = response.headers["set-cookie"]
            assert cookie.startswith(f"{security.SESSION_COOKIE}=")
            for flag in ("HttpOnly", "Secure", "SameSite=strict", "Path=/"):
                assert flag.lower() in cookie.lower(), flag
            assert f"Max-Age={30 * 86400}" in cookie

            assert (await client.get("/api/protected")).json() == {"ok": True}

    @pytest.mark.asyncio
    async def test_cookie_is_not_secure_over_plain_http(self, session_app):
        async with _client(session_app, https=False) as client:
            response = await _login(client)
        assert "secure" not in response.headers["set-cookie"].lower()

    @pytest.mark.asyncio
    async def test_only_a_hash_of_the_token_is_stored(self, session_app):
        async with _client(session_app) as client:
            await _login(client)
            token = client.cookies[security.SESSION_COOKIE]

        from app.repository import auth_sessions as repo

        async with repo.db.readonly() as conn:
            async with conn.execute("SELECT token_hash FROM auth_sessions") as cursor:
                stored = [row[0] for row in await cursor.fetchall()]
        assert stored == [security.hash_session_token(token)]
        assert token not in stored

    @pytest.mark.asyncio
    async def test_basic_header_still_works_for_scripts(self, session_app):
        token = base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
        async with _client(session_app) as client:
            response = await client.get(
                "/api/protected", headers={"Authorization": f"Basic {token}"}
            )
        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_unknown_or_expired_cookie_is_refused(self, session_app):
        async with _client(session_app) as client:
            client.cookies.set(security.SESSION_COOKIE, "not-a-session")
            assert (await client.get("/api/protected")).status_code == 401

        async with _client(session_app) as client:
            await _login(client)
            token = client.cookies[security.SESSION_COOKIE]
        # Expire it.
        from app.repository import auth_sessions as repo

        async with repo.db.tx() as conn:
            await conn.execute("UPDATE auth_sessions SET expires_at = ?", (int(time.time()) - 1,))
        async with _client(session_app) as client:
            client.cookies.set(security.SESSION_COOKIE, token)
            assert (await client.get("/api/protected")).status_code == 401

    @pytest.mark.asyncio
    async def test_websocket_without_session_is_refused(self, session_app):
        sent: list[dict] = []

        async def send(message):
            sent.append(message)

        async def inner(scope, receive, send):  # pragma: no cover - must not be reached
            raise AssertionError("websocket reached the app")

        middleware = security.SessionAuthMiddleware(inner, username=USER, password=PASSWORD)
        scope = {"type": "websocket", "path": "/api/ws", "headers": [], "client": ("1.2.3.4", 1)}
        await middleware(scope, None, send)

        assert sent[0]["type"] == "websocket.http.response.start"
        assert sent[0]["status"] == 401

    @pytest.mark.asyncio
    async def test_websocket_with_session_passes(self, session_app):
        token, _ = await security.create_session("UA", "1.2.3.4")
        reached = []

        async def inner(scope, receive, send):
            reached.append(scope["state"]["auth_session_id"])

        middleware = security.SessionAuthMiddleware(inner, username=USER, password=PASSWORD)
        cookie = f"{security.SESSION_COOKIE}={token}".encode()
        scope = {
            "type": "websocket",
            "path": "/api/ws",
            "headers": [(b"cookie", cookie)],
            "client": ("1.2.3.4", 1),
        }
        await middleware(scope, None, None)
        assert len(reached) == 1


class TestLoginFlow:
    @pytest.mark.asyncio
    async def test_wrong_password(self, session_app):
        async with _client(session_app) as client:
            response = await _login(client, password="nope")
        assert response.status_code == 401
        assert "set-cookie" not in response.headers

    @pytest.mark.asyncio
    async def test_too_many_failures_are_throttled(self, session_app):
        async with _client(session_app) as client:
            for _ in range(security.login_throttle.max_failures):
                assert (await _login(client, password="nope")).status_code == 401
            response = await _login(client)  # even the right password waits
        assert response.status_code == 429
        assert int(response.headers["retry-after"]) > 0

    def test_throttle_window_expires(self):
        throttle = security.LoginThrottle(max_failures=2, window_seconds=60)
        throttle.record_failure("ip", now=0)
        throttle.record_failure("ip", now=1)
        assert throttle.retry_after("ip", now=2) > 0
        assert throttle.retry_after("ip", now=62) == 0

    @pytest.mark.asyncio
    async def test_status(self, session_app):
        async with _client(session_app) as client:
            before = (await client.get("/api/auth/status")).json()
            await _login(client)
            after = (await client.get("/api/auth/status")).json()

        assert before == {
            "mode": "session",
            "authenticated": False,
            "username": None,
            "session_days": 30,
        }
        assert after["authenticated"] is True
        assert after["username"] == USER

    @pytest.mark.asyncio
    async def test_logout_ends_the_session(self, session_app):
        async with _client(session_app) as client:
            await _login(client)
            token = client.cookies[security.SESSION_COOKIE]
            response = await client.post("/api/auth/logout")
            assert response.status_code == 200
            assert 'remoteterm_session=""' in response.headers["set-cookie"]

        async with _client(session_app) as client:
            client.cookies.set(security.SESSION_COOKIE, token)
            assert (await client.get("/api/protected")).status_code == 401

    @pytest.mark.asyncio
    async def test_use_slides_the_expiry(self, session_app):
        async with _client(session_app) as client:
            await _login(client)
            from app.repository import auth_sessions as repo

            async with repo.db.tx() as conn:
                await conn.execute(
                    "UPDATE auth_sessions SET last_seen_at = last_seen_at - 3600, "
                    "expires_at = expires_at - 3600"
                )
            before = (await AuthSessionRepository.list_active(int(time.time())))[0]
            await client.get("/api/protected")
            after = (await AuthSessionRepository.list_active(int(time.time())))[0]

        assert after.expires_at >= before.expires_at + 3500
        assert after.last_seen_at > before.last_seen_at


class TestSessionsApi:
    @pytest.mark.asyncio
    async def test_list_and_revoke(self, session_app):
        async with _client(session_app) as other:
            await _login(other)
        async with _client(session_app) as client:
            await _login(client)
            sessions = (await client.get("/api/auth/sessions")).json()
            assert len(sessions) == 2
            assert [s["current"] for s in sessions].count(True) == 1
            assert sessions[0]["user_agent"] == "TestUA"
            assert sessions[0]["ip"] == "10.0.0.5"

            other_id = next(s["id"] for s in sessions if not s["current"])
            assert (await client.delete(f"/api/auth/sessions/{other_id}")).status_code == 200
            assert (await client.delete(f"/api/auth/sessions/{other_id}")).status_code == 404
            assert len((await client.get("/api/auth/sessions")).json()) == 1

    @pytest.mark.asyncio
    async def test_revoke_others_keeps_the_current_one(self, session_app):
        for _ in range(2):
            async with _client(session_app) as other:
                await _login(other)
        async with _client(session_app) as client:
            await _login(client)
            response = await client.post("/api/auth/sessions/revoke-others")
            assert response.json()["removed"] == 2
            sessions = (await client.get("/api/auth/sessions")).json()
        assert len(sessions) == 1 and sessions[0]["current"] is True

    @pytest.mark.asyncio
    async def test_sessions_need_a_session(self, session_app):
        async with _client(session_app) as client:
            assert (await client.get("/api/auth/sessions")).status_code == 401


class TestOtherModes:
    @pytest.mark.asyncio
    async def test_status_in_basic_mode(self, test_db):
        previous = security.current_auth_config()
        app = FastAPI()
        security.add_optional_basic_auth_middleware(app, _settings(auth_mode="basic"))
        app.include_router(auth.router, prefix="/api")
        token = base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
        try:
            async with _client(app) as client:
                status = await client.get(
                    "/api/auth/status", headers={"Authorization": f"Basic {token}"}
                )
                login = await client.post(
                    "/api/auth/login",
                    json={"username": USER, "password": PASSWORD},
                    headers={"Authorization": f"Basic {token}"},
                )
        finally:
            security._configure(previous)
        assert status.json()["mode"] == "basic"
        assert login.status_code == 404
