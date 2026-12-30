import aiosqlite


async def migrate(conn: aiosqlite.Connection) -> None:
    """Blocked repeaters: app_settings.blocked_hops_list (JSON list of hex hashes).

    A channel message that came through one of these repeaters is hidden on the
    channels the geofence is on for, for example the repeater a spammer enters
    the mesh at. Empty = off. Same idea as the repeater firmware's `filter path add`.
    """
    tables_cursor = await conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    if "app_settings" not in {row[0] for row in await tables_cursor.fetchall()}:
        await conn.commit()
        return
    col_cursor = await conn.execute("PRAGMA table_info(app_settings)")
    if "blocked_hops_list" not in {row[1] for row in await col_cursor.fetchall()}:
        await conn.execute(
            "ALTER TABLE app_settings ADD COLUMN blocked_hops_list TEXT DEFAULT '[]'"
        )
    await conn.commit()
