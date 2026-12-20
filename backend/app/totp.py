"""RFC 6238 time-based one-time passwords, implemented with the standard library only."""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

TOTP_STEP_SECONDS = 30
TOTP_DIGITS = 6
# Accept one time step either side of "now" to tolerate clock drift between phone and server.
TOTP_WINDOW = 1


def new_totp_secret() -> str:
    """Return a random 160-bit secret in base32, as authenticator apps expect."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii")


def _decode_secret(secret: str) -> bytes:
    padded = secret.strip().upper()
    padded += "=" * (-len(padded) % 8)
    return base64.b32decode(padded)


def totp_at(secret: str, counter: int) -> str:
    """Compute the code for a given time-step counter."""
    digest = hmac.new(_decode_secret(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(value % (10 ** TOTP_DIGITS)).zfill(TOTP_DIGITS)


def current_counter(now: float | None = None) -> int:
    return int((time.time() if now is None else now) // TOTP_STEP_SECONDS)


def verify_totp(secret: str, code: str, *, last_used_counter: int | None = None, now: float | None = None) -> int | None:
    """Return the matched time-step counter, or None if the code is wrong or already used.

    Counters at or below ``last_used_counter`` are rejected so one code cannot be replayed.
    """
    code = (code or "").strip()
    if len(code) != TOTP_DIGITS or not code.isdigit():
        return None
    base = current_counter(now)
    for counter in range(base - TOTP_WINDOW, base + TOTP_WINDOW + 1):
        if last_used_counter is not None and counter <= last_used_counter:
            continue
        if hmac.compare_digest(totp_at(secret, counter), code):
            return counter
    return None


def provisioning_uri(secret: str, account: str, issuer: str = "SB TELECOME") -> str:
    label = quote(f"{issuer}:{account}")
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}"
        f"&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_STEP_SECONDS}"
    )
