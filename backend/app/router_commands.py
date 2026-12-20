"""Per-router signing keys, request/command signatures, and the signed command queue.

Wire format (used by the router agent too):
  request signature = HMAC-SHA256(key, "METHOD\nPATH\nTIMESTAMP\nNONCE\nSHA256(body)")  (hex)
  command signature = HMAC-SHA256(key, "ID\nROUTER_ID\nTYPE\nPAYLOAD_JSON\nEXPIRES_EPOCH") (hex)
The key is derived from a server-side master key and never stored; it is shown once when a
router is enrolled or its key is rotated.
"""

import hashlib
import hmac
import json
from datetime import timedelta
from uuid import uuid4

from sqlalchemy.orm import Session

from app.config import settings
from app.models import RouterCommand, RouterDevice
from app.timeutil import utcnow

COMMAND_TYPES = {"authorize_session", "deauthorize_session", "reboot"}


def router_key(router_id: int, key_version: int) -> bytes:
    master = settings.router_master_key or settings.jwt_secret_key
    return hmac.new(master.encode("utf-8"), f"sb-router-key:{router_id}:{key_version}".encode("utf-8"), hashlib.sha256).digest()


def request_signature(key: bytes, method: str, path: str, timestamp: int, nonce: str, body: bytes) -> str:
    message = f"{method.upper()}\n{path}\n{timestamp}\n{nonce}\n{hashlib.sha256(body).hexdigest()}"
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).hexdigest()


def command_signature(key: bytes, command_id: str, router_id: int, command_type: str, payload_json: str, expires_epoch: int) -> str:
    message = f"{command_id}\n{router_id}\n{command_type}\n{payload_json}\n{expires_epoch}"
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).hexdigest()


def queue_command(db: Session, router: RouterDevice, command_type: str, payload: dict, ttl_minutes: int = 60) -> RouterCommand:
    if command_type not in COMMAND_TYPES:
        raise ValueError(f"Unsupported command type: {command_type}")
    now = utcnow()
    expires = now + timedelta(minutes=ttl_minutes)
    command_id = str(uuid4())
    payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    signature = command_signature(
        router_key(router.id, router.key_version), command_id, router.id, command_type, payload_json, int(expires.timestamp())
    )
    command = RouterCommand(
        id=command_id, router_id=router.id, command_type=command_type, payload=payload_json,
        signature=signature, issued_at=now, expires_at=expires,
    )
    db.add(command)
    return command
