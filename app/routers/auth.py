"""Session login (MESHCORE_AUTH_MODE=session): log in, log out, status, sessions.

See ``app/security.py`` for the middleware and the session model.
"""

import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.repository.auth_sessions import AuthSessionRepository
from app.security import (
    SESSION_COOKIE,
    check_login,
    client_ip,
    create_session,
    current_auth_config,
    login_throttle,
    resolve_session,
    session_token_from_headers,
)

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(max_length=256)
    password: str = Field(max_length=1024)


class AuthStatus(BaseModel):
    mode: str = Field(description='"none", "basic" or "session"')
    authenticated: bool
    username: str | None = None
    session_days: int | None = None


class AuthSessionInfo(BaseModel):
    id: str
    created_at: int
    last_seen_at: int
    expires_at: int
    user_agent: str | None
    ip: str | None
    current: bool = Field(description="The session making this request")


def _is_https(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-proto", "")
    return request.url.scheme == "https" or forwarded.split(",")[0].strip() == "https"


def _set_session_cookie(response: JSONResponse, request: Request, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=current_auth_config().session_seconds,
        path="/",
        httponly=True,
        secure=_is_https(request),
        samesite="strict",
    )


def _clear_session_cookie(response: JSONResponse, request: Request) -> None:
    response.delete_cookie(
        SESSION_COOKIE, path="/", httponly=True, secure=_is_https(request), samesite="strict"
    )


def _require_session_mode() -> None:
    if current_auth_config().mode != "session":
        raise HTTPException(status_code=404, detail="Session login is not enabled")


def _current_session_id(request: Request) -> str | None:
    return getattr(request.state, "auth_session_id", None)


@router.post("/login")
async def login(request: Request, body: LoginRequest) -> JSONResponse:
    """Check the credentials and start a session (sets the session cookie)."""
    _require_session_mode()
    config = current_auth_config()
    ip = client_ip(request.scope) or "unknown"

    retry_after = login_throttle.retry_after(ip)
    if retry_after:
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed logins. Try again in {max(1, retry_after // 60)} min.",
            headers={"Retry-After": str(retry_after)},
        )
    if not check_login(body.username, body.password, config.username, config.password):
        login_throttle.record_failure(ip)
        raise HTTPException(status_code=401, detail="Wrong username or password")

    login_throttle.reset(ip)
    token, session = await create_session(request.headers.get("user-agent"), ip)
    response = JSONResponse({"ok": True, "expires_at": session.expires_at})
    _set_session_cookie(response, request, token)
    return response


@router.post("/logout")
async def logout(request: Request) -> JSONResponse:
    """End this browser's session and clear its cookie."""
    token = session_token_from_headers(request.headers)
    session = await resolve_session(token) if token else None
    if session is not None:
        await AuthSessionRepository.delete(session.id)
    response = JSONResponse({"ok": True})
    _clear_session_cookie(response, request)
    return response


@router.get("/status", response_model=AuthStatus)
async def status(request: Request) -> AuthStatus:
    """Which login the server uses and whether this browser is logged in."""
    config = current_auth_config()
    if config.mode != "session":
        # No auth, or Basic auth (which the middleware already enforced).
        return AuthStatus(mode=config.mode, authenticated=True)
    session = await resolve_session(
        session_token_from_headers(request.headers),
        user_agent=request.headers.get("user-agent"),
        ip=client_ip(request.scope),
    )
    return AuthStatus(
        mode="session",
        authenticated=session is not None,
        username=config.username if session is not None else None,
        session_days=config.session_days,
    )


@router.get("/sessions", response_model=list[AuthSessionInfo])
async def list_sessions(request: Request) -> list[AuthSessionInfo]:
    """Active sessions, most recently used first."""
    _require_session_mode()
    current = _current_session_id(request)
    rows = await AuthSessionRepository.list_active(int(time.time()))
    return [AuthSessionInfo(**row._asdict(), current=row.id == current) for row in rows]


@router.delete("/sessions/{session_id}")
async def revoke_session(session_id: str) -> dict:
    """Log out one session (it is asked to log in again on its next request)."""
    _require_session_mode()
    if not await AuthSessionRepository.delete(session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    return {"ok": True}


@router.post("/sessions/revoke-others")
async def revoke_other_sessions(request: Request) -> dict:
    """Log out every session except the one making this request."""
    _require_session_mode()
    removed = await AuthSessionRepository.delete_all_except(_current_session_id(request))
    return {"ok": True, "removed": removed}
