import aiosqlite

_PUBLIC = "8B3387E9C5CDEA6AC9E5EDBAA115CD72"


async def migrate(conn: aiosqlite.Connection) -> None:
    """Spam run block: settings for hiding what comes through the circle during a run.

    Same rule as `filter geo run` in the fork's repeater firmware. Off by default;
    fast trigger 10 spam drops in 10 min, slow trigger 20 messages through the
    circle in 30 min; run channels default to Public.
    """
    tables_cursor = await conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    if "app_settings" not in {row[0] for row in await tables_cursor.fetchall()}:
        await conn.commit()
        return
    col_cursor = await conn.execute("PRAGMA table_info(app_settings)")
    columns = {row[1] for row in await col_cursor.fetchall()}
    for column, definition in (
        ("geofence_run_enabled", "INTEGER DEFAULT 0"),
        ("geofence_run_fast_count", "INTEGER DEFAULT 10"),
        ("geofence_run_fast_minutes", "INTEGER DEFAULT 10"),
        ("geofence_run_slow_count", "INTEGER DEFAULT 20"),
        ("geofence_run_slow_minutes", "INTEGER DEFAULT 30"),
        ("geofence_run_channels", f"TEXT DEFAULT '[\"{_PUBLIC}\"]'"),
    ):
        if column not in columns:
            await conn.execute(f"ALTER TABLE app_settings ADD COLUMN {column} {definition}")
    await conn.commit()
