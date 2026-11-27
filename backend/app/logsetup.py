"""Logging helpers shared by the server and the desktop launcher.

- Secrets never reach a log: API keys and tokens sent as URL parameters (YouTube ``key=``, Meta
  ``access_token=``) or as ``Bearer`` headers are masked in every message and traceback.
- Chatty libraries (httpx request lines, APScheduler job bookkeeping) are kept at WARNING.
- The harmless Windows "connection reset by the browser" tracebacks from asyncio are dropped.
"""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

_SECRET_PARAM = re.compile(
    r"(?i)((?:api[_-]?key|key|access[_-]?token|refresh[_-]?token|id[_-]?token|token|client[_-]?secret"
    r"|secret|password|passwd|signature|sig)=)[^&\s'\"<>]+"
)
_BEARER = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+")
MASK = "***"

QUIET_LOGGERS = ("httpx", "httpcore", "apscheduler", "multipart", "PIL")


def redact(text: str) -> str:
    """Mask secret values in a log line, e.g. ``?key=abc123&q=x`` becomes ``?key=***&q=x``."""
    return _BEARER.sub(rf"\g<1>{MASK}", _SECRET_PARAM.sub(rf"\g<1>{MASK}", text))


class RedactSecretsFilter(logging.Filter):
    """Handler filter: rewrites each record's message and traceback with secrets masked."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # a broken format string must not hide the record
            message = str(record.msg)
        record.msg, record.args = redact(message), None
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = redact(record.exc_text)
        if record.stack_info:
            record.stack_info = redact(record.stack_info)
        return True


class DropConnectionResetFilter(logging.Filter):
    """asyncio on Windows logs a scary traceback whenever the browser drops a connection. It is harmless."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name == "asyncio" and record.exc_info:
            exc = record.exc_info[1]
            if isinstance(exc, ConnectionResetError | ConnectionAbortedError | BrokenPipeError):
                return False
        return True


FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def _add_filters(handler: logging.Handler) -> None:
    for cls in (DropConnectionResetFilter, RedactSecretsFilter):
        if not any(isinstance(f, cls) for f in handler.filters):
            handler.addFilter(cls())


def quiet_noisy_loggers() -> None:
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


def configure_basic(level: str | int = "INFO") -> None:
    """Console logging for the dev server (no-op for handlers if the launcher already set them up)."""
    logging.basicConfig(level=level, format=FORMAT)
    quiet_noisy_loggers()
    for handler in logging.getLogger().handlers:
        _add_filters(handler)


def configure_file_logging(log_dir: Path, level: str | int = "INFO") -> Path:
    """Desktop app: write to ``<data>/logs/harvionyx.log`` (1 MB, 3 old copies kept). Returns the log path."""
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / "harvionyx.log"
    root = logging.getLogger()
    for handler in list(root.handlers):
        if isinstance(handler, RotatingFileHandler) and Path(handler.baseFilename) == path.resolve():
            return path
    handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8", delay=True)
    handler.setFormatter(logging.Formatter(FORMAT))
    _add_filters(handler)
    root.addHandler(handler)
    root.setLevel(level)
    quiet_noisy_loggers()
    return path
