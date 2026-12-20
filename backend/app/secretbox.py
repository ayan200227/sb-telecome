"""Encryption of secrets stored in the database (currently TOTP seeds), using Fernet from `cryptography`."""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings


def _fernet() -> Fernet:
    if settings.mfa_encryption_key:
        return Fernet(settings.mfa_encryption_key.encode("ascii"))
    # Development and test only: production configuration refuses to start without MFA_ENCRYPTION_KEY.
    digest = hashlib.sha256(b"sb-telecome-dev-mfa-key:" + settings.jwt_secret_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(ciphertext: str) -> str | None:
    """Return the plaintext, or None if it cannot be decrypted (for example after the key was rotated)."""
    try:
        return _fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return None
