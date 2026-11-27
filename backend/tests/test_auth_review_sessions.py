"""Review follow-ups: a password change or reset signs out older sessions; codes are single-use under races."""

from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient

from app import config
from app.main import create_app
from app.security import create_access_token
from app.services import recovery

PASSWORD = "password123"  # test-only value
NEW_PASSWORD = "brand-new-pass-1"  # test-only value
EMAIL = "owner@example.com"


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    return tmp_path


@pytest.fixture
def client():
    with TestClient(create_app()) as c:
        yield c


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _register(client) -> dict:
    r = client.post("/api/auth/register", json={"email": EMAIL, "password": PASSWORD})
    assert r.status_code == 201, r.text
    return r.json()


def test_change_password_signs_out_other_sessions_but_keeps_this_one(client):
    old = _register(client)["access_token"]
    other = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD}).json()["access_token"]
    r = client.post("/api/auth/change-password", headers=_bearer(old),
                    json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
    assert r.status_code == 200, r.text
    fresh = r.json()["access_token"]
    assert client.get("/api/auth/me", headers=_bearer(fresh)).status_code == 200
    for stale in (old, other):
        r = client.get("/api/auth/me", headers=_bearer(stale))
        assert r.status_code == 401
        assert "password was changed" in r.json()["detail"]


def test_reset_signs_out_old_sessions(client):
    old = _register(client)["access_token"]
    code = recovery.issue_reset_code()
    r = client.post("/api/auth/reset", json={"email": EMAIL, "code": code, "new_password": NEW_PASSWORD})
    assert r.status_code == 200, r.text
    assert client.get("/api/auth/me", headers=_bearer(r.json()["access_token"])).status_code == 200
    assert client.get("/api/auth/me", headers=_bearer(old)).status_code == 401


def test_tokens_without_password_stamp_still_work(client):
    """Sessions made before this update carry no stamp; they keep working until they expire."""
    body = _register(client)
    legacy = create_access_token(body["user"]["id"], body["workspace"]["id"])
    assert client.get("/api/auth/me", headers=_bearer(legacy)).status_code == 200


def test_code_used_once_even_with_parallel_requests():
    code = recovery.issue_reset_code()
    results: list[bool] = []
    start = threading.Barrier(8)

    def worker():
        start.wait()
        results.append(recovery.consume_reset_code(code))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 1


def test_login_rejects_huge_input(client):
    _register(client)
    r = client.post("/api/auth/login", json={"email": "a" * 5000 + "@x.com", "password": PASSWORD})
    assert r.status_code == 422
