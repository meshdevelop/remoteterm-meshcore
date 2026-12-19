"""Saved repeater / room-server passwords, encrypted at rest.

A login has to send the real password to the server, so it cannot be hashed;
it is encrypted instead. The key is derived from the radio's private key (held in
memory only, see ``app.keystore``) and the server contact's public key:

    key = BLAKE2b(data=contact public key, key=radio private key,
                  person="remoteterm-pw-v1", digest_size=32)

and the password is sealed with PyNaCl's SecretBox (XSalsa20-Poly1305, random
nonce). The database therefore holds nothing that reveals a password without
the radio, every contact gets its own key, and a blob copied to another row does
not decrypt there. A new radio identity makes saved passwords unreadable; the
user then logs in with the password once more, which replaces them.

Passwords never leave the backend: the API only reports whether one is saved.
"""

import logging

import nacl.encoding
import nacl.exceptions
import nacl.hash
import nacl.secret

from app import keystore
from app.repository.server_passwords import ServerPasswordRepository

logger = logging.getLogger(__name__)

_KEY_PERSONALIZATION = b"remoteterm-pw-v1"  # BLAKE2b person: exactly 16 bytes


class SavedPasswordUnavailable(Exception):
    """A saved password exists (or was asked for) but cannot be used right now."""


def _box_for(contact_public_key: str) -> tuple[nacl.secret.SecretBox, str]:
    private_key = keystore.get_private_key()
    public_key = keystore.get_public_key()
    if private_key is None or public_key is None:
        raise SavedPasswordUnavailable(
            "The radio's private key is not available (radio not connected, or key export "
            "is disabled in its firmware), so saved passwords cannot be used."
        )
    key = nacl.hash.blake2b(
        bytes.fromhex(contact_public_key.lower()),
        key=private_key,
        person=_KEY_PERSONALIZATION,
        digest_size=nacl.secret.SecretBox.KEY_SIZE,
        encoder=nacl.encoding.RawEncoder,
    )
    return nacl.secret.SecretBox(key), public_key.hex()


async def save_password(contact_public_key: str, password: str) -> None:
    """Encrypt and store ``password`` for this server contact (replacing any old one)."""
    if not password:
        raise ValueError("Refusing to save an empty password")
    box, radio_public_key = _box_for(contact_public_key)
    ciphertext = bytes(box.encrypt(password.encode("utf-8")))
    await ServerPasswordRepository.upsert(contact_public_key, ciphertext, radio_public_key)
    logger.info("Saved encrypted password for server %s", contact_public_key[:12])


async def load_password(contact_public_key: str) -> str | None:
    """Return the saved password, ``None`` if there is none.

    Raises ``SavedPasswordUnavailable`` when one is saved but cannot be decrypted.
    """
    stored = await ServerPasswordRepository.get(contact_public_key)
    if stored is None:
        return None
    box, radio_public_key = _box_for(contact_public_key)
    if stored.radio_public_key != radio_public_key:
        raise SavedPasswordUnavailable(
            "The saved password was stored with a different radio identity. "
            "Log in with the password once to save it again."
        )
    try:
        return box.decrypt(stored.ciphertext).decode("utf-8")
    except (nacl.exceptions.CryptoError, UnicodeDecodeError) as exc:
        raise SavedPasswordUnavailable(
            "The saved password could not be decrypted. Log in with the password once to "
            "save it again."
        ) from exc


async def password_status(contact_public_key: str) -> tuple[bool, bool, str | None]:
    """``(saved, usable, detail)`` for the API; never exposes the password."""
    try:
        password = await load_password(contact_public_key)
    except SavedPasswordUnavailable as exc:
        return True, False, str(exc)
    return password is not None, password is not None, None


async def forget_password(contact_public_key: str) -> bool:
    return await ServerPasswordRepository.delete(contact_public_key)
