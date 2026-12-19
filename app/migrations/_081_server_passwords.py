import aiosqlite


async def migrate(conn: aiosqlite.Connection) -> None:
    """Saved repeater / room-server passwords, encrypted.

    One row per server contact. ``ciphertext`` is a PyNaCl SecretBox (nonce +
    ciphertext + MAC) under a key derived from the radio's private key and the
    contact's public key, so the database alone does not reveal the password.
    ``radio_public_key`` records which radio identity the key came from, only to
    explain why a password can no longer be decrypted.
    """
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS server_passwords (
            public_key TEXT PRIMARY KEY,
            ciphertext BLOB NOT NULL,
            radio_public_key TEXT NOT NULL,
            updated_at INTEGER NOT NULL
        )
        """
    )
    await conn.commit()
