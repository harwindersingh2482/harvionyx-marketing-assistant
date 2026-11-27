"""Model -> JSON-safe dict."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import inspect

HIDDEN = {"embedding", "password_hash"}


def to_dict(obj, exclude: set[str] | None = None, **extra) -> dict:
    exclude = (exclude or set()) | HIDDEN
    out = {}
    for col in inspect(obj).mapper.column_attrs:
        if col.key in exclude:
            continue
        value = getattr(obj, col.key)
        if isinstance(value, datetime):
            value = value.isoformat() + "Z"
        out[col.key] = value
    out.update(extra)
    return out
