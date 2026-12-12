import aiosqlite


async def migrate(conn: aiosqlite.Connection) -> None:
    """Login sessions for MESHCORE_AUTH_MODE=session.

    ``token_hash`` is the SHA-256 of the session cookie value; the cookie itself is
    never stored, so a copy of the database can't be used to log in. ``id`` is a
    short public identifier for listing and revoking sessions.
    """
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS auth_sessions (
            id TEXT PRIMARY KEY,
            token_hash TEXT NOT NULL UNIQUE,
            created_at INTEGER NOT NULL,
            last_seen_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            user_agent TEXT,
            ip TEXT
        )
        """
    )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_auth_sessions_expires ON auth_sessions (expires_at)"
    )
    await conn.commit()
