import aiosqlite


async def migrate(conn: aiosqlite.Connection) -> None:
    """Impossible jump: app_settings.geofence_jump_km (km per hop, 0 = off).

    Spam that puts repeaters from another area in front of its path passes the
    geofence; the step from there to where it really entered is longer than any
    radio link. Same rule as `filter geo jump` in the fork's repeater firmware
    (since v1.19.0.11).
    """
    tables_cursor = await conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    if "app_settings" not in {row[0] for row in await tables_cursor.fetchall()}:
        await conn.commit()
        return
    col_cursor = await conn.execute("PRAGMA table_info(app_settings)")
    if "geofence_jump_km" not in {row[1] for row in await col_cursor.fetchall()}:
        await conn.execute("ALTER TABLE app_settings ADD COLUMN geofence_jump_km REAL DEFAULT 0")
    await conn.commit()
