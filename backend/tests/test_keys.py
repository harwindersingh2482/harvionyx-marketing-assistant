"""API keys entered in Settings: saved locally, applied at once, never echoed back in full."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app import config
from app.db import session_factory
from app.llm.router import set_llm_override
from app.main import create_app
from app.models import Membership
from app.services import keys

GROQ = "gsk_test_0123456789abcdefWXYZ"


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    path = tmp_path / "data" / ".env"
    monkeypatch.setattr(keys, "env_path", lambda: path)
    monkeypatch.setattr(config.Settings, "model_config", {**config.Settings.model_config, "env_file": (path,)})
    for name in ("GROQ_API_KEY", "YOUTUBE_API_KEY", "LINKEDIN_ORG_ID"):
        monkeypatch.delenv(name, raising=False)
    config.get_settings.cache_clear()
    return path


@pytest.fixture
def client():
    with TestClient(create_app()) as c:
        yield c


@pytest.fixture
def owner(client):
    r = client.post("/api/auth/register", json={"email": "o@example.com", "password": "correct-horse-9"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def item(payload: dict, name: str) -> dict:
    return next(i for i in payload["items"] if i["name"] == name)


def test_save_applies_immediately_and_masks(client, owner, env_file):
    set_llm_override(None)  # use the real router so the saved key is picked up
    before = client.get("/api/system/status", headers=owner).json()
    assert before["llm"]["available"] is False

    values = {"GROQ_API_KEY": GROQ, "LINKEDIN_ORG_ID": "12345"}
    r = client.put("/api/system/keys", headers=owner, json={"values": values})
    assert r.status_code == 200, r.text
    groq = item(r.json(), "GROQ_API_KEY")
    assert groq["set"] and groq["source"] == "app"
    assert groq["preview"] == "••••WXYZ" and GROQ not in r.text  # never sent back in full
    assert item(r.json(), "LINKEDIN_ORG_ID")["preview"] == "12345"  # IDs are not secret
    assert f"GROQ_API_KEY={GROQ}" in env_file.read_text(encoding="utf-8")

    after = client.get("/api/system/status", headers=owner).json()
    assert "groq" in after["llm"]["providers"]  # no restart needed


def test_blank_removes_and_other_lines_kept(client, owner, env_file):
    env_file.parent.mkdir(parents=True)
    env_file.write_text("# my notes\nLOG_LEVEL=DEBUG\nYOUTUBE_API_KEY=old-key-123456\n", encoding="utf-8")
    r = client.put("/api/system/keys", headers=owner, json={"values": {"YOUTUBE_API_KEY": ""}})
    assert r.status_code == 200
    text = env_file.read_text(encoding="utf-8")
    assert "YOUTUBE_API_KEY" not in text and "# my notes" in text and "LOG_LEVEL=DEBUG" in text
    assert item(r.json(), "YOUTUBE_API_KEY")["set"] is False


def test_system_environment_wins(client, owner, env_file, monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", "from-the-system-123456")
    config.get_settings.cache_clear()
    yt = item(client.get("/api/system/keys", headers=owner).json(), "YOUTUBE_API_KEY")
    assert yt["source"] == "system" and yt["set"]


@pytest.mark.parametrize("payload", [
    {"NOT_A_KEY": "x"},
    {"DATABASE_URL": "sqlite:///elsewhere.db"},
    {"GROQ_API_KEY": "two words"},
    {"GROQ_API_KEY": "abc\nSECRET_KEY=evil"},
    {"GROQ_API_KEY": 'quote"d'},
])
def test_rejects_bad_input(client, owner, env_file, payload):
    r = client.put("/api/system/keys", headers=owner, json={"values": payload})
    assert r.status_code == 422
    assert not env_file.exists()


def test_owner_only(client, owner, env_file):
    assert client.get("/api/system/keys").status_code == 401
    with session_factory()() as db:
        db.execute(update(Membership).values(role="member"))
        db.commit()
    assert client.get("/api/system/keys", headers=owner).status_code == 403


def test_can_be_disabled(client, owner, env_file, monkeypatch):
    monkeypatch.setenv("KEYS_EDITABLE", "false")
    config.get_settings.cache_clear()
    assert client.put("/api/system/keys", headers=owner, json={"values": {}}).status_code == 403
