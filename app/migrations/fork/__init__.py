"""
This fork's own database migrations, on a track separate from upstream's.

Upstream (statico/remoteterm-meshcore) numbers its migrations ``_NNN_`` in
``app/migrations/`` and records progress in SQLite's ``user_version``. This
fork keeps those files and that number exactly as upstream has them, so a
database's ``user_version`` always means the same as upstream's. The fork's
own migrations live here as ``_NNN_description.py`` and record progress in a
one-row table, ``fork_schema_version``. They run after upstream's, on every
startup, so:

- a database coming from upstream (or the original jkingsman repository) gets
  all fork migrations on its first start here;
- a database going back to upstream has an upstream-correct ``user_version``;
  the fork's extra tables and columns are simply ignored there;
- new upstream migrations merge in unchanged, without renumbering.

Fork migrations must be idempotent (check whether a column/table exists before
adding it): upstream can add its own migrations between them at any time.

Databases created before this split used one shared numbering, with fork
migrations at 70 – 78 and 81 – 83 and upstream's 70 – 72 renumbered to 79, 80
and 84. ``convert_legacy_numbering`` translates that once, on the first start.
"""

import importlib
import logging
import pkgutil
import re

import aiosqlite

from app.migrations import get_version, set_version

logger = logging.getLogger(__name__)

VERSION_TABLE = "fork_schema_version"

# Old shared number -> (upstream user_version, fork version) it stood for.
# 70-78: fork 1-9 on top of upstream 69; 79/80: upstream 70/71; 81-83: fork
# 10-12; 84: upstream 72.
_LEGACY = {
    70: (69, 1),
    71: (69, 2),
    72: (69, 3),
    73: (69, 4),
    74: (69, 5),
    75: (69, 6),
    76: (69, 7),
    77: (69, 8),
    78: (69, 9),
    79: (70, 9),
    80: (71, 9),
    81: (71, 10),
    82: (71, 11),
    83: (71, 12),
    84: (72, 12),
}
# Added by the fork's first migration (old 70); upstream has no such column.
_LEGACY_MARKER = ("app_settings", "auto_resend_ignore_repeaters")


async def _table_exists(conn: aiosqlite.Connection, name: str) -> bool:
    cursor = await conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?", (name,)
    )
    return await cursor.fetchone() is not None


async def _column_exists(conn: aiosqlite.Connection, table: str, column: str) -> bool:
    if not await _table_exists(conn, table):
        return False
    cursor = await conn.execute(f"PRAGMA table_info({table})")
    return column in {row[1] for row in await cursor.fetchall()}


async def get_fork_version(conn: aiosqlite.Connection) -> int:
    if not await _table_exists(conn, VERSION_TABLE):
        return 0
    cursor = await conn.execute(f"SELECT version FROM {VERSION_TABLE} WHERE id = 1")
    row = await cursor.fetchone()
    return row[0] if row else 0


async def set_fork_version(conn: aiosqlite.Connection, version: int) -> None:
    await conn.execute(
        f"CREATE TABLE IF NOT EXISTS {VERSION_TABLE} "
        "(id INTEGER PRIMARY KEY CHECK (id = 1), version INTEGER NOT NULL)"
    )
    await conn.execute(
        f"INSERT INTO {VERSION_TABLE} (id, version) VALUES (1, ?) "
        "ON CONFLICT(id) DO UPDATE SET version = excluded.version",
        (version,),
    )


async def convert_legacy_numbering(conn: aiosqlite.Connection) -> bool:
    """Translate a database from the old shared numbering, once. Run before upstream's.

    Returns True when a conversion happened.
    """
    if await _table_exists(conn, VERSION_TABLE):
        return False
    version = await get_version(conn)
    if version not in _LEGACY or not await _column_exists(conn, *_LEGACY_MARKER):
        return False
    upstream_version, fork_version = _LEGACY[version]
    await set_version(conn, upstream_version)
    await set_fork_version(conn, fork_version)
    await conn.commit()
    logger.info(
        "Converted fork migration numbering: schema %d -> upstream %d + fork %d",
        version,
        upstream_version,
        fork_version,
    )
    return True


async def run_fork_migrations(conn: aiosqlite.Connection) -> int:
    """Run pending fork migrations (after upstream's). Returns the number applied."""
    version = await get_fork_version(conn)
    applied = 0
    for module_info in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):
        match = re.match(r"_(\d+)_", module_info.name)
        if not match:
            continue
        num = int(match.group(1))
        if num <= version:
            continue
        logger.info("Applying fork migration %d: %s", num, module_info.name)
        mod = importlib.import_module(f"{__name__}.{module_info.name}")
        await mod.migrate(conn)
        await set_fork_version(conn, num)
        await conn.commit()
        version = num
        applied += 1
    if applied:
        logger.info("Applied %d fork migration(s), fork schema now at %d", applied, version)
    elif not await _table_exists(conn, VERSION_TABLE):
        await set_fork_version(conn, 0)
        await conn.commit()
    return applied
