"""Optional app-wide authentication: HTTP Basic auth or a session login.

Two modes, both using MESHCORE_BASIC_AUTH_USERNAME / MESHCORE_BASIC_AUTH_PASSWORD:

- ``basic`` (default, upstream behaviour): every HTTP and WebSocket request needs
  an Authorization header; browsers show their own login dialog.
- ``session`` (MESHCORE_AUTH_MODE=session): the page shell is public and shows a
  login page; the API and WebSocket need a session cookie, set by
  ``POST /api/auth/login`` and valid for MESHCORE_AUTH_SESSION_DAYS (sliding).
  Only a SHA-256 of the cookie value is stored (``auth_sessions``). A correct
  Basic Authorization header is still accepted (scripts, curl), but 401s never
  carry WWW-Authenticate, so browsers don't show their dialog.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import secrets
import time
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from starlette.datastructures import Headers
from starlette.requests import cookie_parser

from app.repository.auth_sessions import AuthSessionRepository, AuthSessionRow

logger = logging.getLogger(__name__)

_AUTH_REALM = "RemoteTerm"
_UNAUTHORIZED_BODY = json.dumps({"detail": "Unauthorized"}).encode("utf-8")
_NOT_LOGGED_IN_BODY = json.dumps({"detail": "Not logged in"}).encode("utf-8")

SESSION_COOKIE = "remoteterm_session"
# Reachable without a session in session mode: the login flow itself.
PUBLIC_API_PATHS = frozenset({"/api/auth/login", "/api/auth/status", "/api/auth/logout"})
# Outside /api but not part of the page shell.
PROTECTED_NON_API_PATHS = frozenset({"/docs", "/openapi.json"})
# Record use (and slide the expiry) at most this often per session.
SESSION_TOUCH_INTERVAL_SECONDS = 60


def check_basic_credentials(authorization: str | None, username: str, password: str) -> bool:
    """True when an Authorization header carries these Basic credentials."""
    if not authorization:
        return False

    scheme, _, token = authorization.partition(" ")
    if not token or scheme.lower() != "basic":
        return False

    token = token.strip()
    try:
        decoded = base64.b64decode(token, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        logger.debug("Rejecting malformed basic auth header")
        return False

    given_user, sep, given_password = decoded.partition(":")
    if not sep:
        return False

    return check_login(given_user, given_password, username, password)


def check_login(given_user: str, given_password: str, username: str, password: str) -> bool:
    """Constant-time check of credentials (login form and Basic auth).

    compare_digest raises TypeError on non-ASCII str, so it compares UTF-8 bytes,
    and both are evaluated so timing doesn't reveal whether the username matched.
    """
    user_ok = secrets.compare_digest(given_user.encode("utf-8"), username.encode("utf-8"))
    password_ok = secrets.compare_digest(given_password.encode("utf-8"), password.encode("utf-8"))
    return user_ok and password_ok


def hash_session_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def session_token_from_headers(headers: Headers) -> str | None:
    cookie = headers.get("cookie")
    if not cookie:
        return None
    return cookie_parser(cookie).get(SESSION_COOKIE) or None


def is_public_path(path: str) -> bool:
    """Page shell and login flow: reachable without a session in session mode."""
    if path in PUBLIC_API_PATHS:
        return True
    is_api = path == "/api" or path.startswith("/api/")
    return not is_api and path not in PROTECTED_NON_API_PATHS


@dataclass(frozen=True)
class AuthConfig:
    mode: str  # "none" | "basic" | "session"
    username: str = ""
    password: str = ""
    session_days: int = 30

    @property
    def session_seconds(self) -> int:
        return self.session_days * 86400


_auth_config = AuthConfig(mode="none")


def current_auth_config() -> AuthConfig:
    return _auth_config


def _configure(config: AuthConfig) -> None:
    global _auth_config
    _auth_config = config


def _clip(value: str | None, limit: int = 300) -> str | None:
    return value[:limit] if value else None


async def create_session(user_agent: str | None, ip: str | None) -> tuple[str, AuthSessionRow]:
    """New session; returns the cookie value (only its hash is stored) and the row."""
    config = current_auth_config()
    user_agent, ip = _clip(user_agent), _clip(ip, 64)
    now = int(time.time())
    await AuthSessionRepository.delete_expired(now)
    token = secrets.token_urlsafe(32)
    session_id = secrets.token_hex(8)
    expires_at = now + config.session_seconds
    await AuthSessionRepository.create(
        session_id,
        hash_session_token(token),
        now=now,
        expires_at=expires_at,
        user_agent=user_agent,
        ip=ip,
    )
    return token, AuthSessionRow(session_id, now, now, expires_at, user_agent, ip)


async def resolve_session(
    token: str | None, *, user_agent: str | None = None, ip: str | None = None
) -> AuthSessionRow | None:
    """The active session for a cookie value; records use and slides its expiry."""
    if not token:
        return None
    now = int(time.time())
    session = await AuthSessionRepository.get_active(hash_session_token(token), now)
    if session is None:
        return None
    if now - session.last_seen_at >= SESSION_TOUCH_INTERVAL_SECONDS:
        await AuthSessionRepository.touch(
            session.id,
            now=now,
            expires_at=now + current_auth_config().session_seconds,
            user_agent=_clip(user_agent),
            ip=_clip(ip, 64),
        )
    return session


class LoginThrottle:
    """Slow down password guessing: too many failures from one address lock it out a while."""

    def __init__(self, max_failures: int = 5, window_seconds: int = 900) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._failures: dict[str, deque[float]] = {}

    def _recent(self, key: str, now: float) -> deque[float]:
        failures = self._failures.setdefault(key, deque())
        while failures and now - failures[0] > self.window_seconds:
            failures.popleft()
        return failures

    def retry_after(self, key: str, now: float | None = None) -> int:
        """Seconds until this address may try again; 0 when it may try now."""
        now = time.monotonic() if now is None else now
        failures = self._recent(key, now)
        if len(failures) < self.max_failures:
            return 0
        return max(1, int(self.window_seconds - (now - failures[0])) + 1)

    def record_failure(self, key: str, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        self._recent(key, now).append(now)

    def reset(self, key: str | None = None) -> None:
        if key is None:
            self._failures.clear()
        else:
            self._failures.pop(key, None)


login_throttle = LoginThrottle()


def client_ip(scope: Mapping[str, Any]) -> str | None:
    client = scope.get("client")
    return client[0] if client else None


class BasicAuthMiddleware:
    """Protect all HTTP and WebSocket entrypoints with HTTP Basic auth."""

    def __init__(self, app, *, username: str, password: str, realm: str = _AUTH_REALM) -> None:
        self.app = app
        self.username = username
        self.password = password
        self.realm = realm
        self._challenge_value = f'Basic realm="{realm}", charset="UTF-8"'.encode("latin-1")

    def _is_authorized(self, scope: dict[str, Any]) -> bool:
        headers = Headers(scope=scope)
        return check_basic_credentials(headers.get("authorization"), self.username, self.password)

    async def _send_unauthorized(self, send, event_prefix: str) -> None:
        """Send a 401; event_prefix is "http" or "websocket.http" (WS denial response)."""
        await send(
            {
                "type": f"{event_prefix}.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"cache-control", b"no-store"),
                    (b"content-length", str(len(_UNAUTHORIZED_BODY)).encode("ascii")),
                    (b"www-authenticate", self._challenge_value),
                ],
            }
        )
        await send({"type": f"{event_prefix}.response.body", "body": _UNAUTHORIZED_BODY})

    async def __call__(self, scope, receive, send) -> None:
        scope_type = scope["type"]
        if scope_type not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return

        if self._is_authorized(scope):
            await self.app(scope, receive, send)
            return

        await self._send_unauthorized(send, "http" if scope_type == "http" else "websocket.http")


class SessionAuthMiddleware:
    """Session login: public page shell, session cookie (or Basic header) for the rest."""

    def __init__(self, app, *, username: str, password: str) -> None:
        self.app = app
        self.username = username
        self.password = password

    async def _send_not_logged_in(self, send, event_prefix: str) -> None:
        # Deliberately no WWW-Authenticate: browsers must not show their own dialog.
        await send(
            {
                "type": f"{event_prefix}.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"cache-control", b"no-store"),
                    (b"content-length", str(len(_NOT_LOGGED_IN_BODY)).encode("ascii")),
                ],
            }
        )
        await send({"type": f"{event_prefix}.response.body", "body": _NOT_LOGGED_IN_BODY})

    async def __call__(self, scope, receive, send) -> None:
        scope_type = scope["type"]
        if scope_type not in {"http", "websocket"} or is_public_path(scope.get("path", "")):
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        session = await resolve_session(
            session_token_from_headers(headers),
            user_agent=headers.get("user-agent"),
            ip=client_ip(scope),
        )
        if session is not None:
            scope.setdefault("state", {})["auth_session_id"] = session.id
            await self.app(scope, receive, send)
            return

        if check_basic_credentials(headers.get("authorization"), self.username, self.password):
            await self.app(scope, receive, send)
            return

        await self._send_not_logged_in(send, "http" if scope_type == "http" else "websocket.http")


def add_optional_basic_auth_middleware(app, settings) -> None:
    """Enable app-wide authentication when configured via environment variables."""
    if not settings.basic_auth_enabled:
        _configure(AuthConfig(mode="none"))
        return

    if settings.session_auth_enabled:
        _configure(
            AuthConfig(
                mode="session",
                username=settings.basic_auth_username,
                password=settings.basic_auth_password,
                session_days=settings.auth_session_days,
            )
        )
        app.add_middleware(
            SessionAuthMiddleware,
            username=settings.basic_auth_username,
            password=settings.basic_auth_password,
        )
        return

    _configure(AuthConfig(mode="basic"))
    app.add_middleware(
        BasicAuthMiddleware,
        username=settings.basic_auth_username,
        password=settings.basic_auth_password,
    )
