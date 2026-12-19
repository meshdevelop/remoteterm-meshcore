import aiosqlite


async def migrate(conn: aiosqlite.Connection) -> None:
    """Per-repeater opt-in for reaching the repeater's web config over the LAN.

    Off unless the user switched it on: a repeater can report a network link that
    RemoteTerm cannot reach (a remote repeater on someone else's network).
    """
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS repeater_lan_settings (
            public_key TEXT PRIMARY KEY,
            enabled INTEGER NOT NULL DEFAULT 0,
            updated_at INTEGER NOT NULL
        )
        """
    )
    await conn.commit()
