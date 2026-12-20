"""One-time MFA recovery codes. Only SHA-256 hashes are stored; the plaintext is shown once."""

import hashlib
import json
import secrets

RECOVERY_CODE_COUNT = 10
# Excludes easily confused characters (0/O, 1/I/L).
_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"


def new_recovery_codes() -> list[str]:
    def group() -> str:
        return "".join(secrets.choice(_ALPHABET) for _ in range(5))

    return [f"{group()}-{group()}" for _ in range(RECOVERY_CODE_COUNT)]


def _normalize(code: str) -> str:
    return code.strip().upper().replace("-", "").replace(" ", "")


def hash_recovery_code(code: str) -> str:
    return hashlib.sha256(_normalize(code).encode("utf-8")).hexdigest()


def encode_hashes(codes: list[str]) -> str:
    return json.dumps([hash_recovery_code(c) for c in codes])


def consume_recovery_code(stored: str | None, code: str) -> str | None:
    """Return the updated stored JSON with the code removed, or None if the code is not valid."""
    hashes = json.loads(stored) if stored else []
    digest = hash_recovery_code(code)
    if digest not in hashes:
        return None
    hashes.remove(digest)
    return json.dumps(hashes)
