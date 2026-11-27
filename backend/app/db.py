"""SQLite engine, sessions and initialisation."""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import Column, DefaultClause, create_engine, event, inspect, literal, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.schema import CreateColumn

from app.config import get_settings

log = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def _sqlite_pragmas(dbapi_conn, _record) -> None:  # pragma: no cover - driver hook
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA busy_timeout=30000")
    cur.close()


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite:///") and ":memory:" not in url:
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, connect_args={"check_same_thread": False}, future=True)
    if url.startswith("sqlite"):
        event.listen(engine, "connect", _sqlite_pragmas)
    return engine


def get_engine() -> Engine:
    global _engine, _SessionLocal
    if _engine is None:
        _engine = make_engine(get_settings().database_url)
        _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def reset_engine() -> None:
    """Drop the cached engine (used by tests when DATABASE_URL changes)."""
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionLocal = None


def session_factory() -> sessionmaker[Session]:
    get_engine()
    if _SessionLocal is None:  # pragma: no cover - get_engine always sets it
        raise RuntimeError("database not initialised")
    return _SessionLocal


def get_db() -> Iterator[Session]:
    db = session_factory()()
    try:
        yield db
    finally:
        db.close()


# --------------------------------------------------------------------------- schema upgrades
#
# New tables are created by create_all. New *columns* on existing tables are added automatically by
# add_missing_columns (give them a server_default or make them nullable). Anything else (renames,
# data changes) goes in MIGRATIONS as (version, [SQL, ...]); bump SCHEMA_VERSION to the last version.
# A copy of the database is saved in <data>/backups before any change is made to an existing database.

SCHEMA_VERSION = 1
MIGRATIONS: list[tuple[int, list[str]]] = []
KEEP_BACKUPS = 5


def _create_all_tolerant(engine: Engine) -> None:
    """create_all, tolerating a second process creating the same tables at the same moment."""
    for attempt in range(3):
        try:
            Base.metadata.create_all(engine)
            return
        except OperationalError as exc:
            if "already exists" not in str(exc).lower() or attempt == 2:
                raise
            log.info("Another process created the tables at the same time; checking again")
            time.sleep(0.2 * (attempt + 1))


def _column_ddl(column: Column, dialect, plain: bool = False) -> str:
    """Column definition SQLite accepts in ALTER TABLE ADD COLUMN (keeps the default and NOT NULL
    when it can). ``plain`` drops both, for defaults SQLite refuses there (e.g. CURRENT_TIMESTAMP)."""
    col = column._copy()
    col.primary_key = col.unique = col.index = False
    if plain:
        col.server_default, col.nullable = None, True
    elif not col.nullable and col.server_default is None:
        default = column.default
        if default is not None and getattr(default, "is_scalar", False):
            col.server_default = DefaultClause(text(literal(default.arg).compile(
                dialect=dialect, compile_kwargs={"literal_binds": True}).string))
        else:
            col.nullable = True  # SQLite cannot add NOT NULL without a default; old rows get NULL
    return str(CreateColumn(col).compile(dialect=dialect)).strip()


def pending_columns(engine: Engine) -> list[tuple[str, Column]]:
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    missing = []
    for table in Base.metadata.sorted_tables:
        if table.name not in tables:
            continue
        have = {c["name"] for c in insp.get_columns(table.name)}
        missing += [(table.name, c) for c in table.columns if c.name not in have]
    return missing


def add_missing_columns(engine: Engine, missing: list[tuple[str, Column]]) -> list[str]:
    added = []
    preparer = engine.dialect.identifier_preparer
    for table_name, column in missing:
        for plain in (False, True):
            sql = f"ALTER TABLE {preparer.quote(table_name)} ADD COLUMN {_column_ddl(column, engine.dialect, plain)}"
            try:
                with engine.begin() as conn:
                    conn.execute(text(sql))
                added.append(f"{table_name}.{column.name}")
                break
            except OperationalError as exc:
                if "duplicate column" in str(exc).lower():  # added by a concurrent process: fine
                    break
                if plain:
                    raise
                log.warning("Adding %s.%s with its default failed (%s); adding it without", table_name,
                            column.name, exc.orig)
    if added:
        log.info("Database upgraded: added columns %s", ", ".join(added))
    return added


def _create_missing_indexes(engine: Engine) -> None:
    """create_all only adds indexes together with a new table; add new ones on existing tables too."""
    for table in Base.metadata.sorted_tables:
        for index in table.indexes:
            try:
                index.create(engine, checkfirst=True)
            except (OperationalError, IntegrityError) as exc:
                log.warning("Could not create index %s: %s", index.name, exc.orig)


def _schema_version(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(conn.exec_driver_sql("PRAGMA user_version").scalar() or 0)


def _set_schema_version(engine: Engine, version: int) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(f"PRAGMA user_version = {int(version)}")


def backup_database(engine: Engine, label: str) -> Path | None:
    """Copy the SQLite file to <db folder>/backups (keeps the newest KEEP_BACKUPS). Never raises."""
    db_path = engine.url.database
    if not db_path or db_path == ":memory:" or not Path(db_path).is_file():
        return None
    try:
        folder = Path(db_path).parent / "backups"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{Path(db_path).stem}-{label}-{time.strftime('%Y%m%d-%H%M%S')}.db"
        src, dst = sqlite3.connect(db_path), sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        old = sorted(folder.glob(f"{Path(db_path).stem}-*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
        for extra in old[KEEP_BACKUPS:]:
            extra.unlink(missing_ok=True)
        return target
    except (OSError, sqlite3.Error):
        log.exception("Could not back up the database before upgrading it")
        return None


def upgrade_schema(engine: Engine) -> None:
    """Bring an existing database up to the current models. New databases are just stamped."""
    if engine.dialect.name != "sqlite":
        return
    existed = bool(inspect(engine).get_table_names())
    version = _schema_version(engine) if existed else 0
    missing = pending_columns(engine) if existed else []
    # Databases made before versions were recorded (user_version 0) match version 1.
    todo = [(v, stmts) for v, stmts in MIGRATIONS if v > max(version, 1)] if existed else []
    if missing or todo:
        backup_database(engine, f"v{version}")
    _create_all_tolerant(engine)
    if missing:
        add_missing_columns(engine, missing)
    if existed:
        _create_missing_indexes(engine)
    for v, stmts in todo:
        # The version is recorded after each step, so if a later step fails, the finished steps
        # are not run a second time on the next start.
        with engine.begin() as conn:
            for stmt in stmts:
                conn.execute(text(stmt))
            if v > version:
                conn.exec_driver_sql(f"PRAGMA user_version = {int(v)}")
        version = max(version, v)
        log.info("Database upgraded to version %s", v)
    if version < SCHEMA_VERSION:  # never stamp a newer database down (an older EXE opened it)
        _set_schema_version(engine, SCHEMA_VERSION)


def init_db() -> None:
    """Create tables (idempotent), upgrade an older database, and seed reference data."""
    from app import models  # noqa: F401  (register models)
    from app.services.plans import seed_plans

    engine = get_engine()
    if engine.dialect.name == "sqlite":
        upgrade_schema(engine)
    else:  # pragma: no cover - SQLite is the supported database
        _create_all_tolerant(engine)
    for attempt in range(2):
        try:
            with session_factory()() as db:
                seed_plans(db)
                db.commit()
            return
        except IntegrityError:  # another process seeded the same rows first
            if attempt:
                raise
