"""Repository for the auth_sessions table (MESHCORE_AUTH_MODE=session)."""

from typing import NamedTuple

from app.database import db


class AuthSessionRow(NamedTuple):
    id: str
    created_at: int
    last_seen_at: int
    expires_at: int
    user_agent: str | None
    ip: str | None


_COLUMNS = "id, created_at, last_seen_at, expires_at, user_agent, ip"


class AuthSessionRepository:
    @staticmethod
    async def create(
        session_id: str,
        token_hash: str,
        *,
        now: int,
        expires_at: int,
        user_agent: str | None,
        ip: str | None,
    ) -> None:
        async with db.tx() as conn:
            await conn.execute(
                "INSERT INTO auth_sessions "
                "(id, token_hash, created_at, last_seen_at, expires_at, user_agent, ip) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (session_id, token_hash, now, now, expires_at, user_agent, ip),
            )

    @staticmethod
    async def get_active(token_hash: str, now: int) -> AuthSessionRow | None:
        async with db.readonly() as conn:
            async with conn.execute(
                f"SELECT {_COLUMNS} FROM auth_sessions WHERE token_hash = ? AND expires_at > ?",
                (token_hash, now),
            ) as cursor:
                row = await cursor.fetchone()
        return AuthSessionRow(*row) if row else None

    @staticmethod
    async def touch(
        session_id: str, *, now: int, expires_at: int, user_agent: str | None, ip: str | None
    ) -> None:
        """Record use and slide the expiry forward."""
        async with db.tx() as conn:
            await conn.execute(
                "UPDATE auth_sessions SET last_seen_at = ?, expires_at = ?, "
                "user_agent = COALESCE(?, user_agent), ip = COALESCE(?, ip) WHERE id = ?",
                (now, expires_at, user_agent, ip, session_id),
            )

    @staticmethod
    async def list_active(now: int) -> list[AuthSessionRow]:
        async with db.readonly() as conn:
            async with conn.execute(
                f"SELECT {_COLUMNS} FROM auth_sessions WHERE expires_at > ? "
                "ORDER BY last_seen_at DESC",
                (now,),
            ) as cursor:
                rows = await cursor.fetchall()
        return [AuthSessionRow(*row) for row in rows]

    @staticmethod
    async def delete(session_id: str) -> bool:
        async with db.tx() as conn:
            async with conn.execute(
                "DELETE FROM auth_sessions WHERE id = ?", (session_id,)
            ) as cursor:
                return cursor.rowcount > 0

    @staticmethod
    async def delete_all_except(session_id: str | None) -> int:
        async with db.tx() as conn:
            async with conn.execute(
                "DELETE FROM auth_sessions WHERE id IS NOT ?", (session_id,)
            ) as cursor:
                return cursor.rowcount

    @staticmethod
    async def delete_expired(now: int) -> int:
        async with db.tx() as conn:
            async with conn.execute(
                "DELETE FROM auth_sessions WHERE expires_at <= ?", (now,)
            ) as cursor:
                return cursor.rowcount
