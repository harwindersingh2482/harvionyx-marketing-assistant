"""Test fixtures: isolated SQLite per test, demo connectors, scriptable fake LLM."""

from __future__ import annotations

import json
import re
from collections.abc import Callable

import pytest

from app import config
from app import db as dbmod
from app.connectors import base as connector_base
from app.connectors.hub import demo_hub, set_hub_override
from app.llm import providers as llm_providers
from app.llm.router import LLMRouter, set_llm_override
from app.services import embeddings


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    for key in ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
                "YOUTUBE_API_KEY", "META_ACCESS_TOKEN", "INSTAGRAM_BUSINESS_ACCOUNT_ID",
                "LINKEDIN_ACCESS_TOKEN", "LINKEDIN_ORG_ID", "TAVILY_API_KEY", "SERPER_API_KEY"):
        monkeypatch.setenv(key, "")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    monkeypatch.setenv("SCHEDULER_ENABLED", "false")
    monkeypatch.setenv("SECRET_KEY", "test-secret-key-for-unit-tests-only-0123456789")
    monkeypatch.setenv("DEMO_MODE", "false")
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("EMBEDDINGS_PROVIDER", "hashing")
    monkeypatch.setattr(connector_base, "_sleep", lambda _s: None)
    monkeypatch.setattr(llm_providers, "_sleep", lambda _s: None, raising=False)
    config.get_settings.cache_clear()
    embeddings.get_embedder.cache_clear()
    dbmod.reset_engine()
    dbmod.init_db()
    set_hub_override(demo_hub())
    set_llm_override(LLMRouter([]))  # no LLM unless a test installs one
    yield
    set_hub_override(None)
    set_llm_override(None)
    dbmod.reset_engine()
    config.get_settings.cache_clear()


@pytest.fixture
def db():
    session = dbmod.session_factory()()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def workspace(db):
    from app.models import Membership, User, Workspace
    from app.security import hash_password, new_tracking_key
    from app.services.common import get_profile

    user = User(email="owner@example.com", name="Owner", password_hash=hash_password("password123"))
    ws = Workspace(name="Test", plan_code="free", tracking_key=new_tracking_key())
    db.add_all([user, ws])
    db.flush()
    db.add(Membership(user_id=user.id, workspace_id=ws.id))
    get_profile(db, ws.id)
    db.commit()
    return ws


# --------------------------------------------------------------------------- fake LLM


class FakeProvider:
    """Scriptable provider. Handlers are keyed by the top-level schema title in the prompt."""

    def __init__(self, name: str = "fake", handlers: dict[str, Callable[[str], dict | str]] | None = None,
                 fail: bool = False):
        self.name = name
        self.handlers = handlers or {}
        self.fail = fail
        self.calls: list[dict] = []

    def complete(self, system: str, user: str, temperature: float, max_tokens: int) -> str:
        self.calls.append({"system": system, "user": user})
        if self.fail:
            raise llm_providers.ProviderError(f"{self.name}: HTTP 503", retryable=True)
        for title, handler in self.handlers.items():
            if self._schema_title(system) == title:
                out = handler(user)
                return out if isinstance(out, str) else json.dumps(out)
        return "{}"

    @staticmethod
    def _schema_title(system: str) -> str:
        hint = system.split("JSON schema:\n", 1)[-1]
        try:
            return json.loads(hint).get("title", "")
        except json.JSONDecodeError:
            return ""


def ids_in(user: str, key: str = "id") -> list[int]:
    return [int(x) for x in re.findall(rf"{key}=(\d+)", user)]


@pytest.fixture
def fake_llm():
    def install(handlers: dict | None = None, *providers: FakeProvider) -> FakeProvider:
        main = FakeProvider(handlers=handlers or {})
        set_llm_override(LLMRouter([*providers, main]))
        return main

    return install
