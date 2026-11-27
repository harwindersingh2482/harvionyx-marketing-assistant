"""Password reset codes, reset / change-password endpoints, and wrong-try limits."""

from __future__ import annotations

import json
import re

import pytest
from fastapi.testclient import TestClient

from app import config
from app.api import auth as auth_api
from app.main import create_app
from app.services import recovery

PASSWORD = "password123"  # test-only value
NEW_PASSWORD = "brand-new-pass-1"  # test-only value
EMAIL = "owner@example.com"


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    return tmp_path


@pytest.fixture
def clock(monkeypatch):
    now = {"t": 1_000_000.0}
    monkeypatch.setattr(recovery, "_now", lambda: now["t"])
    return now


@pytest.fixture
def client():
    with TestClient(create_app()) as c:
        yield c


@pytest.fixture
def owner(client):
    r = client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def login(client, password, email=EMAIL):
    return client.post("/api/auth/login", json={"email": email, "password": password})


# --------------------------------------------------------------------------- codes


def test_code_format_and_only_hash_stored(_data_dir):
    code = recovery.issue_reset_code()
    assert re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}", code)
    assert not set(code) & set("01OIL")
    stored = (_data_dir / "reset.json").read_text(encoding="utf-8")
    assert code.replace("-", "") not in stored
    assert set(json.loads(stored)) == {"hash", "expires_at"}


def test_code_single_use_and_forgiving_input():
    code = recovery.issue_reset_code()
    assert not recovery.consume_reset_code("AAAA-AAAA")
    assert recovery.consume_reset_code(" " + code.lower().replace("-", " ") + " ")
    assert not recovery.consume_reset_code(code)


def test_new_code_replaces_old():
    old = recovery.issue_reset_code()
    new = recovery.issue_reset_code()
    assert old != new
    assert not recovery.consume_reset_code(old)
    assert recovery.consume_reset_code(new)


def test_code_expires_after_30_minutes(clock, _data_dir):
    code = recovery.issue_reset_code()
    clock["t"] += 29 * 60
    assert recovery.reset_code_is_valid(code)
    clock["t"] += 2 * 60
    assert not recovery.consume_reset_code(code)
    assert not (_data_dir / "reset.json").exists()


def test_no_code_or_broken_file(_data_dir):
    assert not recovery.consume_reset_code("ABCD-EFGH")
    assert not recovery.consume_reset_code("")
    (_data_dir / "reset.json").write_text("not json", encoding="utf-8")
    assert not recovery.consume_reset_code("ABCD-EFGH")


# --------------------------------------------------------------------------- reset endpoint


def test_reset_with_valid_code_signs_in_and_changes_password(client, owner):
    code = recovery.issue_reset_code()
    r = client.post("/api/auth/reset", json={"email": "Owner@Example.com ", "code": code,
                                             "new_password": NEW_PASSWORD})
    assert r.status_code == 200, r.text
    assert r.json()["access_token"]
    assert login(client, PASSWORD).status_code == 401
    assert login(client, NEW_PASSWORD).status_code == 200
    # the code is used up
    r = client.post("/api/auth/reset", json={"email": EMAIL, "code": code, "new_password": "another-pass-2"})
    assert r.status_code == 400


def test_reset_wrong_code_or_email(client, owner):
    code = recovery.issue_reset_code()
    r = client.post("/api/auth/reset", json={"email": EMAIL, "code": "AAAA-AAAA", "new_password": NEW_PASSWORD})
    assert r.status_code == 400
    assert "reset code is not right" in r.json()["detail"]
    r = client.post("/api/auth/reset", json={"email": "someone@else.com", "code": code,
                                             "new_password": NEW_PASSWORD})
    assert r.status_code == 400
    # a wrong email does not burn the code
    r = client.post("/api/auth/reset", json={"email": EMAIL, "code": code, "new_password": NEW_PASSWORD})
    assert r.status_code == 200
    assert login(client, NEW_PASSWORD).status_code == 200


def test_reset_short_password_is_explained(client, owner):
    code = recovery.issue_reset_code()
    r = client.post("/api/auth/reset", json={"email": EMAIL, "code": code, "new_password": "short"})
    assert r.status_code == 422
    assert "at least 8 characters" in r.text
    assert recovery.reset_code_is_valid(code)


def test_reset_rate_limited(client, owner):
    code = recovery.issue_reset_code()
    for _ in range(auth_api.RESET_MAX_FAILS):
        r = client.post("/api/auth/reset", json={"email": EMAIL, "code": "AAAA-AAAA", "new_password": NEW_PASSWORD})
        assert r.status_code == 400
    r = client.post("/api/auth/reset", json={"email": EMAIL, "code": code, "new_password": NEW_PASSWORD})
    assert r.status_code == 429
    assert "wait" in r.json()["detail"] and r.headers["Retry-After"]


# --------------------------------------------------------------------------- change password


def test_change_password(client, owner):
    r = client.post("/api/auth/change-password", headers=owner,
                    json={"current_password": "not-my-password", "new_password": NEW_PASSWORD})
    assert r.status_code == 400
    assert "current password" in r.json()["detail"]
    r = client.post("/api/auth/change-password", headers=owner,
                    json={"current_password": PASSWORD, "new_password": "short"})
    assert r.status_code == 422
    r = client.post("/api/auth/change-password", headers=owner,
                    json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    assert login(client, PASSWORD).status_code == 401
    assert login(client, NEW_PASSWORD).status_code == 200


def test_change_password_needs_sign_in(client, owner):
    r = client.post("/api/auth/change-password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
    assert r.status_code == 401


def test_change_password_rate_limited(client, owner):
    for _ in range(auth_api.CHANGE_MAX_FAILS):
        client.post("/api/auth/change-password", headers=owner,
                    json={"current_password": "nope-nope", "new_password": NEW_PASSWORD})
    r = client.post("/api/auth/change-password", headers=owner,
                    json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
    assert r.status_code == 429


# --------------------------------------------------------------------------- login limit


def test_login_rate_limit_and_success_clears(client, owner):
    for _ in range(auth_api.LOGIN_MAX_FAILS - 1):
        assert login(client, "wrong-pass").status_code == 401
    assert login(client, PASSWORD).status_code == 200  # success clears the count
    for _ in range(auth_api.LOGIN_MAX_FAILS):
        assert login(client, "wrong-pass").status_code == 401
    r = login(client, PASSWORD)
    assert r.status_code == 429
    assert "Forgot password?" in r.json()["detail"]
    # other emails are not blocked
    assert login(client, "x-wrong-pass", email="other@example.com").status_code == 401


def test_limiter_window_expires():
    t = {"now": 0.0}
    lim = auth_api._FailureLimiter(2, window=60, clock=lambda: t["now"])
    lim.fail("k")
    lim.fail("k")
    assert lim.wait_seconds("k") == 60
    t["now"] = 30
    assert lim.wait_seconds("k") == 30
    t["now"] = 61
    assert lim.wait_seconds("k") == 0


def test_register_messages(client, owner):
    r = client.post("/api/auth/register", json={"email": "two@example.com", "password": PASSWORD})
    assert r.status_code == 403
    assert "sign in" in r.json()["detail"].lower()
