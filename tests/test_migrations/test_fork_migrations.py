"""The fork's separate migration track (app/migrations/fork/).

Upstream's migrations keep upstream's numbers in SQLite's user_version; the
fork's own run after them with their own counter. Covered: a fresh database,
a database coming from upstream, the one-time conversion of the old shared
numbering, and a database going back to upstream.
"""

import aiosqlite
import pytest

from app.database import Database
from app.migrations import get_version, run_migrations, set_version
from app.migrations.fork import get_fork_version
from tests.test_migrations.conftest import LATEST_SCHEMA_VERSION

LATEST_FORK_VERSION = 17

# A column or table from each fork migration, to check the fork schema is complete.
FORK_SCHEMA = [
    ("app_settings", "auto_resend_ignore_repeaters"),  # fork 1
    ("app_settings", "replay_filter_hours"),  # fork 2
    ("app_settings", "geofence_radius_km"),  # fork 3
    ("map_repeater_locations", None),  # fork 4
    ("channel_filtered_messages", None),  # fork 5
    ("app_settings", "malformed_filter"),  # fork 6
    ("channels", "filter_geofence"),  # fork 7
    ("app_settings", "one_byte_filter"),  # fork 8
    ("app_settings", "repeated_hop_filter"),  # fork 9
    ("server_passwords", None),  # fork 10
    ("auth_sessions", None),  # fork 11
    ("repeater_lan_settings", None),  # fork 12
    ("app_settings", "made_up_hops_list"),  # fork 13
    ("app_settings", "geofence_jump_km"),  # fork 14
    ("app_settings", "blocked_hops_list"),  # fork 15
    ("app_settings", "geofence_run_channels"),  # fork 16
    ("channels", "log_repeats"),  # fork 17
]
# Upstream's 070 – 072.
UPSTREAM_SCHEMA = [
    ("app_settings", "reach_analyzer"),
    ("app_settings", "room_keepalive_minutes"),
]


async def _start(path: str) -> None:
    """A full RemoteTerm database start-up: base schema, both migration tracks."""
    db = Database(path)
    await db.connect()
    await db.disconnect()


async def _schema(path: str) -> dict[str, set[str]]:
    async with aiosqlite.connect(path) as conn:
        cursor = await conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = [row[0] for row in await cursor.fetchall()]
        result = {}
        for table in tables:
            cols = await conn.execute(f"PRAGMA table_info({table})")
            result[table] = {row[1] for row in await cols.fetchall()}
        return result


def _missing(schema: dict[str, set[str]], wanted: list[tuple[str, str | None]]) -> list:
    return [
        (table, column)
        for table, column in wanted
        if table not in schema or (column is not None and column not in schema[table])
    ]


async def _versions(path: str) -> tuple[int, int]:
    async with aiosqlite.connect(path) as conn:
        return await get_version(conn), await get_fork_version(conn)


async def _upstream_only_database(path: str) -> None:
    """What statico's RemoteTerm leaves behind: base schema + upstream migrations only."""
    from app.database import SCHEMA_TABLES

    async with aiosqlite.connect(path) as conn:
        conn.row_factory = aiosqlite.Row  # as Database.connect sets it
        await conn.executescript(SCHEMA_TABLES)
        await run_migrations(conn)
        await conn.commit()


class TestForkMigrationTrack:
    @pytest.mark.asyncio
    async def test_fresh_database_gets_both_tracks(self, tmp_path):
        path = str(tmp_path / "fresh.db")
        await _start(path)

        assert await _versions(path) == (LATEST_SCHEMA_VERSION, LATEST_FORK_VERSION)
        schema = await _schema(path)
        assert _missing(schema, FORK_SCHEMA) == []
        assert _missing(schema, UPSTREAM_SCHEMA) == []

    @pytest.mark.asyncio
    async def test_database_from_upstream_gets_all_fork_migrations(self, tmp_path):
        path = str(tmp_path / "from_upstream.db")
        await _upstream_only_database(path)
        assert await _versions(path) == (LATEST_SCHEMA_VERSION, 0)
        assert _missing(await _schema(path), FORK_SCHEMA) != []

        await _start(path)

        assert await _versions(path) == (LATEST_SCHEMA_VERSION, LATEST_FORK_VERSION)
        assert _missing(await _schema(path), FORK_SCHEMA) == []

    @pytest.mark.asyncio
    async def test_database_from_original_repository_gets_everything(self, tmp_path):
        """jkingsman's original stopped at migration 063."""
        path = str(tmp_path / "from_original.db")
        await _upstream_only_database(path)
        async with aiosqlite.connect(path) as conn:
            await set_version(conn, 63)
            await conn.commit()

        await _start(path)

        assert await _versions(path) == (LATEST_SCHEMA_VERSION, LATEST_FORK_VERSION)

    @pytest.mark.asyncio
    async def test_back_to_upstream_runs_nothing_and_keeps_its_number(self, tmp_path):
        path = str(tmp_path / "back.db")
        await _start(path)

        async with aiosqlite.connect(path) as conn:
            applied = await run_migrations(conn)  # what statico's start-up does
            assert applied == 0
            assert await get_version(conn) == LATEST_SCHEMA_VERSION

    @pytest.mark.asyncio
    async def test_second_start_changes_nothing(self, tmp_path):
        path = str(tmp_path / "twice.db")
        await _start(path)
        await _start(path)
        assert await _versions(path) == (LATEST_SCHEMA_VERSION, LATEST_FORK_VERSION)


class TestLegacyNumberingConversion:
    async def _legacy_database(self, path: str, old_version: int) -> None:
        """A complete database as the old shared numbering left it."""
        await _start(path)
        async with aiosqlite.connect(path) as conn:
            await conn.execute("DROP TABLE fork_schema_version")
            await set_version(conn, old_version)
            await conn.commit()

    @pytest.mark.asyncio
    async def test_fully_migrated_fork_database_is_converted_without_rerunning(self, tmp_path):
        path = str(tmp_path / "legacy84.db")
        await self._legacy_database(path, 84)
        # A channel whose geofence the user switched off after fork migration 7 moved
        # the old list: re-running that migration would switch it back on.
        async with aiosqlite.connect(path) as conn:
            await conn.execute(
                "INSERT INTO channels (key, name, is_hashtag, on_radio, filter_geofence) "
                "VALUES ('AA', '#test', 1, 0, 0)"
            )
            await conn.execute("UPDATE app_settings SET geofence_channels = '[\"#test\"]'")
            await conn.commit()

        await _start(path)

        # converted to fork 12, then the newer fork migrations run
        assert await _versions(path) == (72, LATEST_FORK_VERSION)
        async with aiosqlite.connect(path) as conn:
            cursor = await conn.execute("SELECT filter_geofence FROM channels WHERE key = 'AA'")
            assert (await cursor.fetchone())[0] == 0

    @pytest.mark.parametrize(
        "old_version, expected",
        [(70, (69, 1)), (78, (69, 9)), (79, (70, 9)), (80, (71, 9)), (83, (71, 12))],
    )
    @pytest.mark.asyncio
    async def test_old_numbers_map_to_both_tracks(self, tmp_path, old_version, expected):
        from app.migrations.fork import convert_legacy_numbering

        path = str(tmp_path / f"legacy{old_version}.db")
        await self._legacy_database(path, old_version)
        async with aiosqlite.connect(path) as conn:
            assert await convert_legacy_numbering(conn) is True
            assert (await get_version(conn), await get_fork_version(conn)) == expected

    @pytest.mark.asyncio
    async def test_partly_migrated_fork_database_finishes_both_tracks(self, tmp_path):
        path = str(tmp_path / "legacy75.db")
        await self._legacy_database(path, 75)

        await _start(path)

        assert await _versions(path) == (LATEST_SCHEMA_VERSION, LATEST_FORK_VERSION)
        assert _missing(await _schema(path), FORK_SCHEMA + UPSTREAM_SCHEMA) == []

    @pytest.mark.asyncio
    async def test_upstream_database_at_70_to_72_is_not_mistaken_for_legacy(self, tmp_path):
        from app.migrations.fork import convert_legacy_numbering

        path = str(tmp_path / "upstream72.db")
        await _upstream_only_database(path)
        async with aiosqlite.connect(path) as conn:
            assert await convert_legacy_numbering(conn) is False
            assert await get_version(conn) == 72
