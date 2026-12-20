"""Verify OpenWrt usign (Ed25519) signatures, such as the release sha256sums.sig file.

usign public key file:   "untrusted comment: ..." line, then base64 of: b"Ed" + key id (8 bytes) + public key (32 bytes)
usign signature file:    "untrusted comment: ..." line, then base64 of: b"Ed" + key id (8 bytes) + signature (64 bytes)
The signed message is the file's exact bytes (the "Ed" variant signs the whole message).
"""

import base64
import binascii

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


class UsignError(ValueError):
    pass


def _payload(text: str) -> bytes:
    lines = [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("untrusted comment:")]
    if len(lines) != 1:
        raise UsignError("expected exactly one base64 payload line")
    try:
        return base64.b64decode(lines[0], validate=True)
    except (binascii.Error, ValueError) as exc:
        raise UsignError("payload is not valid base64") from exc


def _load_public_key(pubkey_text: str) -> tuple[bytes, Ed25519PublicKey]:
    raw = _payload(pubkey_text)
    if len(raw) != 42 or raw[:2] != b"Ed":
        raise UsignError("not a usign public key")
    return raw[2:10], Ed25519PublicKey.from_public_bytes(raw[10:42])


def verify_usign(pubkey_text: str, signature_text: str, message: bytes) -> None:
    """Raise UsignError unless the signature was made by this public key over exactly this message."""
    key_id, public_key = _load_public_key(pubkey_text)
    raw = _payload(signature_text)
    if len(raw) != 74 or raw[:2] != b"Ed":
        raise UsignError("not a usign signature")
    if raw[2:10] != key_id:
        raise UsignError("signature was made by a different key")
    try:
        public_key.verify(raw[10:74], message)
    except InvalidSignature as exc:
        raise UsignError("signature does not match the file") from exc
