import aiosqlite


async def migrate(conn: aiosqlite.Connection) -> None:
    """Made-up hops: channel messages whose path starts with hops from a fixed list.

    A spam generator puts hops from one list (real repeaters' 2- or 3-byte hashes)
    in front of its path, so its floods look relayed; DMC repeater firmware drops
    them with `filter forged` (since 25 Dec 2026). RemoteTerm applies the same rule
    on the channels the geofence is on for. app_settings.made_up_hops_filter (off),
    made_up_hops_list (JSON list of hex hashes), made_up_hops_run (how many hops from
    the start must all be listed, 3).
    """
    tables_cursor = await conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    if "app_settings" not in {row[0] for row in await tables_cursor.fetchall()}:
        await conn.commit()
        return
    col_cursor = await conn.execute("PRAGMA table_info(app_settings)")
    columns = {row[1] for row in await col_cursor.fetchall()}
    for column, definition in (
        ("made_up_hops_filter", "INTEGER DEFAULT 0"),
        ("made_up_hops_list", "TEXT DEFAULT '[]'"),
        ("made_up_hops_run", "INTEGER DEFAULT 3"),
    ):
        if column not in columns:
            await conn.execute(f"ALTER TABLE app_settings ADD COLUMN {column} {definition}")
    await conn.commit()
