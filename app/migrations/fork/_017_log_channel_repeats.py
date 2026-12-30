import aiosqlite


async def migrate(conn: aiosqlite.Connection) -> None:
    """Log every arrival of a stored channel message (service log, INFO).

    app_settings.log_channel_repeats is the default (off); channels.log_repeats
    overrides it per channel (NULL = default, 0 = off, 1 = on).
    """
    tables_cursor = await conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = {row[0] for row in await tables_cursor.fetchall()}
    if "app_settings" in tables:
        col_cursor = await conn.execute("PRAGMA table_info(app_settings)")
        if "log_channel_repeats" not in {row[1] for row in await col_cursor.fetchall()}:
            await conn.execute(
                "ALTER TABLE app_settings ADD COLUMN log_channel_repeats INTEGER DEFAULT 0"
            )
    if "channels" in tables:
        col_cursor = await conn.execute("PRAGMA table_info(channels)")
        if "log_repeats" not in {row[1] for row in await col_cursor.fetchall()}:
            await conn.execute("ALTER TABLE channels ADD COLUMN log_repeats INTEGER")
    await conn.commit()
