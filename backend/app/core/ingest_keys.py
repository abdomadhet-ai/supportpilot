"""Per-channel ingest keys. Only a SHA-256 hash is stored, in channels.config.

Keys are 256-bit random tokens, so a fast hash is enough (no brute-force risk).
"""

import hashlib
import hmac
import secrets

from app.db.models import Channel

CONFIG_FIELD = "ingest_key_hash"


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_key() -> str:
    return "spk_" + secrets.token_urlsafe(32)


def set_key(channel: Channel, key: str) -> None:
    channel.config = {**(channel.config or {}), CONFIG_FIELD: _hash(key)}


def verify(channel: Channel, key: str | None) -> bool:
    stored = (channel.config or {}).get(CONFIG_FIELD)
    if not key or not stored:
        return False
    return hmac.compare_digest(stored, _hash(key))
