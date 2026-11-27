"""Database upgrades: an owner's existing database keeps working after installing a newer EXE."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import OperationalError

from app import db as dbmod


def _db_path() -> Path:
    return Path(dbmod.get_engine().url.database)


def _make_old_schema() -> Path:
    """Simulate a database from an older version: users has no name / created_at columns."""
    path = _db_path()
    dbmod.reset_engine()
    con = sqlite3.connect(path)
    con.execute("DELETE FROM users")
    con.execute("ALTER TABLE users DROP COLUMN name")
    con.execute("ALTER TABLE users DROP COLUMN created_at")
    con.execute("INSERT INTO users (email, password_hash) VALUES ('old@example.com', 'x')")
    con.execute("PRAGMA user_version = 0")
    con.commit()
    con.close()
    return path


def _user_version(path: Path) -> int:
    con = sqlite3.connect(path)
    try:
        return con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


def test_new_database_is_stamped_with_the_schema_version():
    assert _user_version(_db_path()) == dbmod.SCHEMA_VERSION


def test_missing_columns_are_added_and_old_rows_survive():
    path = _make_old_schema()
    dbmod.init_db()

    cols = {c["name"]: c for c in inspect(dbmod.get_engine()).get_columns("users")}
    assert {"name", "created_at"} <= set(cols)
    con = sqlite3.connect(path)
    try:
        name, created = con.execute("SELECT name, created_at FROM users WHERE email='old@example.com'").fetchone()
    finally:
        con.close()
    assert name == ""  # NOT NULL column got its default
    assert created is None  # callable default: added as nullable
    assert _user_version(path) == dbmod.SCHEMA_VERSION
    backups = list((path.parent / "backups").glob("*.db"))
    assert len(backups) == 1  # a copy was saved before changing anything


def test_new_rows_work_after_upgrade(db):
    _make_old_schema()
    dbmod.init_db()
    from app.models import User

    with dbmod.session_factory()() as s:
        s.add(User(email="new@example.com", password_hash="y"))
        s.commit()
        assert s.query(User).filter_by(email="new@example.com").one().name == ""


def test_upgrade_is_idempotent_and_does_not_back_up_twice():
    path = _make_old_schema()
    dbmod.init_db()
    dbmod.reset_engine()
    dbmod.init_db()
    assert len(list((path.parent / "backups").glob("*.db"))) == 1


def test_ordered_migrations_run_once(monkeypatch):
    path = _db_path()
    monkeypatch.setattr(dbmod, "SCHEMA_VERSION", 2)
    monkeypatch.setattr(dbmod, "MIGRATIONS", [(2, ["CREATE TABLE migration_probe (id INTEGER)"])])
    con = sqlite3.connect(path)
    con.execute("PRAGMA user_version = 1")
    con.commit()
    con.close()
    dbmod.reset_engine()
    dbmod.init_db()
    assert "migration_probe" in inspect(dbmod.get_engine()).get_table_names()
    assert _user_version(path) == 2
    dbmod.reset_engine()
    dbmod.init_db()  # would fail with "table already exists" if it ran again


def test_failed_migration_keeps_the_finished_steps_recorded(monkeypatch):
    path = _db_path()
    monkeypatch.setattr(dbmod, "SCHEMA_VERSION", 3)
    monkeypatch.setattr(dbmod, "MIGRATIONS", [(2, ["CREATE TABLE step_two (id INTEGER)"]),
                                              (3, ["THIS IS NOT SQL"])])
    con = sqlite3.connect(path)
    con.execute("PRAGMA user_version = 1")
    con.commit()
    con.close()
    dbmod.reset_engine()
    with pytest.raises(OperationalError):
        dbmod.init_db()
    assert _user_version(path) == 2  # step 2 is done and will not run again
    monkeypatch.setattr(dbmod, "MIGRATIONS", [(2, ["CREATE TABLE step_two (id INTEGER)"]),
                                              (3, ["CREATE TABLE step_three (id INTEGER)"])])
    dbmod.reset_engine()
    dbmod.init_db()  # would fail with "table step_two already exists" if step 2 ran again
    assert _user_version(path) == 3


def test_newer_database_is_not_stamped_down():
    path = _db_path()
    con = sqlite3.connect(path)
    con.execute("PRAGMA user_version = 99")
    con.commit()
    con.close()
    dbmod.reset_engine()
    dbmod.init_db()
    assert _user_version(path) == 99


def test_old_backups_are_pruned(monkeypatch):
    monkeypatch.setattr(dbmod, "KEEP_BACKUPS", 2)
    engine = dbmod.get_engine()
    times = iter(range(10))
    monkeypatch.setattr(dbmod.time, "strftime", lambda _fmt: f"t{next(times)}")
    for _ in range(4):
        assert dbmod.backup_database(engine, "v1") is not None
    assert len(list((_db_path().parent / "backups").glob("*.db"))) == 2


def test_create_all_tolerates_a_concurrent_creator(monkeypatch):
    calls = []
    real = dbmod.Base.metadata.create_all

    def flaky(engine, *a, **kw):
        calls.append(1)
        if len(calls) == 1:
            raise OperationalError("CREATE TABLE users", {}, Exception("table users already exists"))
        return real(engine, *a, **kw)

    monkeypatch.setattr(dbmod.Base.metadata, "create_all", flaky)
    monkeypatch.setattr(dbmod.time, "sleep", lambda _s: None)
    dbmod._create_all_tolerant(dbmod.get_engine())
    assert len(calls) == 2


def test_create_all_other_errors_are_not_hidden(monkeypatch):
    def broken(*_a, **_kw):
        raise OperationalError("x", {}, Exception("disk I/O error"))

    monkeypatch.setattr(dbmod.Base.metadata, "create_all", broken)
    with pytest.raises(OperationalError):
        dbmod._create_all_tolerant(dbmod.get_engine())
