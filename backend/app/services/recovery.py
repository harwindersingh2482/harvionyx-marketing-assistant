"""One-time password reset codes for the single-owner desktop app.

The owner asks for a code on their own PC (tray menu "Get password reset code", or
``"Harvionyx Marketing Assistant.exe" --reset-code``). Only a hash and an expiry time are kept,
in ``DATA_DIR/reset.json``, so the file alone cannot be used to reset the password. A code works
once and for 30 minutes; asking for a new code replaces the old one.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path

from app import config

CODE_TTL_SECONDS = 30 * 60
# No 0/O, 1/I/L, so the code is easy to read aloud and type.
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
_GROUP = 4
_GROUPS = 2
_now = time.time  # replaced in tests
_consume_lock = threading.Lock()


def _store_path() -> Path:
    return Path(config.DATA_DIR) / "reset.json"


def _normalize(code: str) -> str:
    return "".join(ch for ch in (code or "").upper() if ch.isalnum())


def _hash(normalized: str) -> str:
    return hashlib.sha256(("harvionyx-reset:" + normalized).encode()).hexdigest()


def _clear() -> None:
    try:
        _store_path().unlink()
    except FileNotFoundError:
        pass


def issue_reset_code() -> str:
    """Create a fresh code like ``K7Q4-M2XD``, replacing any earlier one, and return it."""
    raw = "".join(secrets.choice(ALPHABET) for _ in range(_GROUP * _GROUPS))
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"hash": _hash(raw), "expires_at": _now() + CODE_TTL_SECONDS}),
                   encoding="utf-8")
    os.replace(tmp, path)
    return "-".join(raw[i:i + _GROUP] for i in range(0, len(raw), _GROUP))


def _load() -> dict | None:
    try:
        data = json.loads(_store_path().read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("hash"), str):
        return None
    return data


def reset_code_is_valid(code: str) -> bool:
    """True when ``code`` matches the current, unexpired code. Does not use it up."""
    data = _load()
    if data is None:
        return False
    try:
        expires_at = float(data.get("expires_at", 0))
    except (TypeError, ValueError):
        return False
    if _now() > expires_at:
        _clear()
        return False
    normalized = _normalize(code)
    if len(normalized) != _GROUP * _GROUPS:
        return False
    return hmac.compare_digest(_hash(normalized), data["hash"])


def consume_reset_code(code: str) -> bool:
    """Check ``code`` and, when it is right, use it up so it cannot work a second time."""
    with _consume_lock:  # two requests at once must not both use the same code
        if not reset_code_is_valid(code):
            return False
        _clear()
        return True
