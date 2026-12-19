"""Repository for repeater_lan_settings (per-repeater "use the LAN" switch)."""

import time

from app.database import db


class RepeaterLanSettingsRepository:
    @staticmethod
    async def is_enabled(public_key: str) -> bool:
        async with db.readonly() as conn:
            async with conn.execute(
                "SELECT enabled FROM repeater_lan_settings WHERE public_key = ?",
                (public_key.lower(),),
            ) as cursor:
                row = await cursor.fetchone()
        return bool(row and row[0])

    @staticmethod
    async def set_enabled(public_key: str, enabled: bool) -> None:
        async with db.tx() as conn:
            await conn.execute(
                """
                INSERT INTO repeater_lan_settings (public_key, enabled, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(public_key) DO UPDATE SET
                    enabled = excluded.enabled,
                    updated_at = excluded.updated_at
                """,
                (public_key.lower(), 1 if enabled else 0, int(time.time())),
            )
