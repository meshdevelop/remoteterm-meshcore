"""Repository for the server_passwords table (encrypted repeater/room passwords).

Only stores and fetches the encrypted blobs; encryption lives in
``app.services.server_passwords``.
"""

import time
from typing import NamedTuple

from app.database import db


class StoredServerPassword(NamedTuple):
    ciphertext: bytes
    radio_public_key: str
    updated_at: int


class ServerPasswordRepository:
    @staticmethod
    async def get(public_key: str) -> StoredServerPassword | None:
        async with db.readonly() as conn:
            async with conn.execute(
                "SELECT ciphertext, radio_public_key, updated_at FROM server_passwords "
                "WHERE public_key = ?",
                (public_key.lower(),),
            ) as cursor:
                row = await cursor.fetchone()
        if row is None:
            return None
        return StoredServerPassword(bytes(row[0]), row[1], row[2])

    @staticmethod
    async def upsert(public_key: str, ciphertext: bytes, radio_public_key: str) -> None:
        async with db.tx() as conn:
            await conn.execute(
                """
                INSERT INTO server_passwords (public_key, ciphertext, radio_public_key, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(public_key) DO UPDATE SET
                    ciphertext = excluded.ciphertext,
                    radio_public_key = excluded.radio_public_key,
                    updated_at = excluded.updated_at
                """,
                (public_key.lower(), ciphertext, radio_public_key.lower(), int(time.time())),
            )

    @staticmethod
    async def delete(public_key: str) -> bool:
        async with db.tx() as conn:
            async with conn.execute(
                "DELETE FROM server_passwords WHERE public_key = ?", (public_key.lower(),)
            ) as cursor:
                return cursor.rowcount > 0
