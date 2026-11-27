"""End-to-end API tests: auth, tenancy, the full discover -> idea -> brief -> publish -> learn loop."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import create_app
from app.version import __version__

PASSWORD = "password123"  # test-only value


@pytest.fixture
def client():
    with TestClient(create_app()) as c:
        yield c


def register(client, email="owner@example.com", **extra):
    r = client.post("/api/auth/register", json={"email": email, "password": PASSWORD, **extra})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def auth(client):
    headers = register(client, workspace_name="Harvionyx")
    r = client.put("/api/profile", headers=headers, json={
        "brand_name": "Harvionyx", "niche": "AI automation for small businesses",
        "keywords": ["AI agents", "automation", "small business"],
        "target_countries": ["GLOBAL"], "website_url": "https://harvionyx.com",
    })
    assert r.status_code == 200, r.text
    return headers


# --------------------------------------------------------------------------- auth


def test_setup_register_login_me(client):
    assert client.get("/api/auth/setup").json() == {"needs_setup": True, "signup_open": True}
    headers = register(client, name="Owner")
    assert client.get("/api/auth/setup").json() == {"needs_setup": False, "signup_open": False}
    r = client.post("/api/auth/register", json={"email": "two@example.com", "password": PASSWORD})
    assert r.status_code == 403  # single-owner install: signup closes after the first user
    wrong = {"email": "owner@example.com", "password": "wrong-pass"}
    assert client.post("/api/auth/login", json=wrong).status_code == 401
    r = client.post("/api/auth/login", json={"email": "OWNER@example.com ", "password": PASSWORD})
    assert r.status_code == 200 and r.json()["access_token"]
    me = client.get("/api/auth/me", headers=headers).json()
    assert me["user"]["email"] == "owner@example.com" and me["workspace"]["plan"] == "free"
    assert "learning_loop" in me["workspace"]["features"]
    assert "password_hash" not in str(me)


def test_auth_required_and_bad_tokens(client):
    assert client.get("/api/ideas").status_code == 401
    assert client.get("/api/ideas", headers={"Authorization": "Bearer nonsense"}).status_code == 401
    assert client.post("/api/auth/register", json={"email": "bad", "password": PASSWORD}).status_code == 422
    assert client.post("/api/auth/register", json={"email": "a@b.co", "password": "short"}).status_code == 422


def test_duplicate_email(client, monkeypatch):
    register(client)
    monkeypatch.setenv("ALLOW_SIGNUP", "true")
    get_settings.cache_clear()
    r = client.post("/api/auth/register", json={"email": "owner@example.com", "password": PASSWORD})
    assert r.status_code == 409


def test_profile_validation(client, auth):
    profile = client.get("/api/profile", headers=auth).json()
    assert profile["target_countries"] == ["GLOBAL"] and profile["default_weights"]
    for bad in ({"target_countries": ["India"]}, {"platforms": ["tiktok"]}, {"rss_feeds": ["file:///etc/passwd"]},
                {"scoring_weights": {"magic": 1}}, {"scoring_weights": {"relevance": -1}}):
        assert client.put("/api/profile", headers=auth, json=bad).status_code == 422, bad
    r = client.put("/api/profile", headers=auth, json={"target_countries": ["us", "GB", "us"]})
    assert r.json()["target_countries"] == ["US", "GB"]


# --------------------------------------------------------------------------- full loop


def run(client, auth, job):
    r = client.post(f"/api/jobs/{job}/run?wait=true", headers=auth)
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "success", r.json()
    return r.json()["stats"]


def test_full_content_loop(client, auth):
    # Discovery
    assert run(client, auth, "trends")
    run(client, auth, "news")
    run(client, auth, "competitor_discovery")
    run(client, auth, "competitor_monitor")
    run(client, auth, "score")
    trends = client.get("/api/trends", headers=auth).json()
    assert trends and all("embedding" not in t for t in trends)
    comps = client.get("/api/competitors", headers=auth).json()
    assert comps and "growth" in comps[0]
    assert client.get(f"/api/competitors/{comps[0]['id']}/posts", headers=auth).status_code == 200
    assert client.get("/api/breakouts", headers=auth).status_code == 200

    # Funnel + Top 10
    ideas = client.get("/api/ideas?limit=200", headers=auth).json()
    assert ideas["total"] > 0
    assert {i["source"] for i in ideas["items"]} & {"trend_fusion", "news", "competitor"}
    top = client.get("/api/ideas/top", headers=auth).json()
    assert 0 < len(top) <= 10
    assert [i["priority_score"] for i in top] == sorted((i["priority_score"] for i in top), reverse=True)

    # Manual idea
    r = client.post("/api/ideas", headers=auth, json={"title": "How we cut onboarding time with AI agents",
                                                       "target_platforms": ["linkedin"]})
    assert r.status_code == 201, r.text
    manual = r.json()
    assert manual["status"] == "scored" and manual["priority_score"] > 0

    # Briefs -> Pending Actions
    r = client.post(f"/api/ideas/{manual['id']}/briefs", headers=auth,
                    json={"targets": [{"platform": "linkedin"}, {"platform": "instagram", "format": "carousel"},
                                      {"platform": "youtube", "format": "short"}]})
    assert r.status_code == 201, r.text
    actions = r.json()["actions"]
    assert {a["platform"] for a in actions} == {"linkedin", "instagram", "youtube"}
    bad = client.post(f"/api/ideas/{manual['id']}/briefs", headers=auth,
                      json={"targets": [{"platform": "instagram", "format": "long_video"}]})
    assert bad.status_code == 422
    pending = client.get("/api/actions?status=to_create", headers=auth).json()
    assert len(pending) == 3
    li = next(a for a in actions if a["platform"] == "linkedin")
    detail = client.get(f"/api/actions/{li['id']}", headers=auth).json()
    assert detail["brief"]["body"] and "utm_source=linkedin" in detail["brief"]["cta"]

    # Manual publish
    assert client.patch(f"/api/actions/{li['id']}", headers=auth, json={"status": "published"}).status_code == 422
    assert client.post(f"/api/actions/{li['id']}/metrics", headers=auth, json={"views": 5}).status_code == 422
    r = client.post(f"/api/actions/{li['id']}/publish", headers=auth, json={"url": "https://www.instagram.com/p/x"})
    assert r.status_code == 422
    r = client.post(f"/api/actions/{li['id']}/publish", headers=auth,
                    json={"url": "https://www.linkedin.com/feed/update/urn:li:activity:1/"})
    assert r.status_code == 200 and r.json()["status"] == "published"
    r = client.post(f"/api/actions/{li['id']}/metrics", headers=auth, json={"views": 1200, "likes": 80})
    assert r.status_code == 201, r.text

    # CSV import for the others
    ig = next(a for a in actions if a["platform"] == "instagram")
    client.post(f"/api/actions/{ig['id']}/publish", headers=auth, json={"url": "https://www.instagram.com/p/abc/"})
    csv = b"url,views,likes\nhttps://www.instagram.com/p/abc/,900,40\n"
    r = client.post("/api/metrics/import", headers=auth, files={"file": ("m.csv", csv, "text/csv")})
    assert r.status_code == 200 and r.json()["imported"] == 1

    # Analytics + learning
    overview = client.get("/api/analytics/overview", headers=auth).json()
    assert overview["totals"]["published"] == 2 and "competitors" in overview
    run(client, auth, "metrics")
    run(client, auth, "learning")
    assert isinstance(client.get("/api/learnings", headers=auth).json(), list)
    jobs = client.get("/api/jobs", headers=auth).json()
    assert {j["name"] for j in jobs["jobs"]} >= {"trends", "news", "learning"} and jobs["runs"]
    assert client.post("/api/jobs/nope/run", headers=auth).status_code == 404


def test_idea_rules(client, auth):
    idea = client.post("/api/ideas", headers=auth, json={"title": "Reject me please", "score_now": False}).json()
    assert idea["status"] == "new"
    assert client.patch(f"/api/ideas/{idea['id']}", headers=auth, json={"status": "rejected"}).status_code == 200
    r = client.post(f"/api/ideas/{idea['id']}/briefs", headers=auth, json={"targets": [{"platform": "linkedin"}]})
    assert r.status_code == 422
    assert client.get("/api/ideas?status=rejected", headers=auth).json()["total"] == 1
    assert client.get("/api/ideas?q=reject", headers=auth).json()["total"] == 1
    assert client.get("/api/ideas/999999", headers=auth).status_code == 404


def test_manual_competitor(client, auth):
    r = client.post("/api/competitors", headers=auth, json={"name": "Rival", "website": "rival.example.com",
                                                            "instagram": "@rival"})
    assert r.status_code == 201, r.text
    comp = r.json()
    assert comp["website"].startswith("https://") and comp["instagram_username"] == "rival"
    assert client.patch(f"/api/competitors/{comp['id']}", headers=auth, json={"tier": "big"}).json()["tier"] == "big"
    assert client.delete(f"/api/competitors/{comp['id']}", headers=auth).status_code == 204
    assert all(c["id"] != comp["id"] for c in client.get("/api/competitors", headers=auth).json())


# --------------------------------------------------------------------------- commerce


def test_tracking_endpoint_and_funnel(client, auth):
    snippet = client.get("/api/commerce/snippet", headers=auth).json()
    key = snippet["tracking_key"]
    assert key in snippet["snippet"] and "/t/event" in snippet["snippet"]
    assert client.post("/t/event", content='{"key":"nope","event":"visit"}').status_code == 404
    assert client.post("/t/event", content=f'{{"key":"{key}","event":"hack"}}').status_code == 422
    assert client.post("/t/event", content="not json").status_code == 400
    assert client.post("/t/event", content="x" * 5000).status_code == 413
    for ev in ("visit", "visit", "signup"):
        r = client.post("/t/event", content=f'{{"key":"{key}","event":"{ev}","utm_source":"youtube"}}',
                        headers={"content-type": "text/plain"})
        assert r.status_code == 202
    f = client.get("/api/commerce/funnel", headers=auth).json()
    assert f["totals"]["visit"] == 2 and f["totals"]["signup"] == 1


def test_snippet_says_when_website_cannot_reach_this_pc(client, auth, monkeypatch):
    # The test client talks to "http://testserver", which a website could reach in principle.
    assert client.get("/api/commerce/snippet", headers=auth).json()["reachable"] is True
    local = TestClient(client.app, base_url="http://127.0.0.1:8765")
    snippet = local.get("/api/commerce/snippet", headers=auth).json()
    assert snippet["reachable"] is False and "only on this PC" in snippet["message"]
    assert "127.0.0.1:8765/t/event" in snippet["snippet"]  # still available for the "show anyway" view
    monkeypatch.setenv("PUBLIC_API_URL", "https://tracking.harvionyx.example")
    get_settings.cache_clear()
    snippet = local.get("/api/commerce/snippet", headers=auth).json()
    assert snippet["reachable"] is True and snippet["message"] == ""
    assert "https://tracking.harvionyx.example/t/event" in snippet["snippet"]


def test_funnel_names_the_idea(client, auth):
    idea = client.post("/api/ideas", headers=auth, json={"title": "Ideas that sell get a real name",
                                                          "score_now": False}).json()
    key = client.get("/api/commerce/snippet", headers=auth).json()["tracking_key"]
    body = (f'{{"key":"{key}","event":"purchase","value":49,"utm_source":"linkedin",'
            f'"utm_content":"idea{idea["id"]}-text_post"}}')
    assert client.post("/t/event", content=body).status_code == 202
    top = client.get("/api/commerce/funnel", headers=auth).json()["top_ideas"]
    assert top[0]["idea_id"] == idea["id"] and top[0]["title"] == "Ideas that sell get a real name"


# --------------------------------------------------------------------------- brief edits


def _one_brief(client, auth):
    idea = client.post("/api/ideas", headers=auth, json={"title": "Edit the post text before copying it",
                                                          "target_platforms": ["linkedin"]}).json()
    r = client.post(f"/api/ideas/{idea['id']}/briefs", headers=auth, json={"targets": [{"platform": "linkedin"}]})
    assert r.status_code == 201, r.text
    return r.json()["actions"][0]


def test_owner_can_edit_post_text(client, auth):
    action = _one_brief(client, auth)
    bid = action["brief_id"]
    before = client.get(f"/api/briefs/{bid}", headers=auth).json()
    r = client.patch(f"/api/briefs/{bid}", headers=auth,
                     json={"body": "  My own words.  ", "hashtags": ["#ai", "ai", " automation "]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["body"] == "My own words." and out["hashtags"] == ["ai", "automation"]
    assert out["hook"] == before["hook"] and out["cta"] == before["cta"]  # untouched fields are kept
    assert out["tracking_url"] == before["tracking_url"] and out["platform"] == "linkedin"
    r = client.put(f"/api/briefs/{bid}", headers=auth, json={"hook": "New opening", "cta": "", "title": " "})
    assert r.status_code == 200 and r.json()["hook"] == "New opening" and r.json()["cta"] == ""
    assert r.json()["title"] == before["title"]  # a blank title is ignored, not wiped
    detail = client.get(f"/api/actions/{action['id']}", headers=auth).json()
    assert detail["brief"]["body"] == "My own words." and detail["brief"]["hook"] == "New opening"
    assert client.patch(f"/api/briefs/{bid}", headers=auth, json={"body": "x" * 20001}).status_code == 422
    assert client.patch("/api/briefs/999999", headers=auth, json={"body": "x"}).status_code == 404


def test_brief_edits_are_workspace_scoped(client, auth, monkeypatch):
    bid = _one_brief(client, auth)["brief_id"]
    monkeypatch.setenv("ALLOW_SIGNUP", "true")
    get_settings.cache_clear()
    other = register(client, email="intruder@example.com", workspace_name="Other")
    assert client.get(f"/api/briefs/{bid}", headers=other).status_code == 404
    assert client.patch(f"/api/briefs/{bid}", headers=other, json={"body": "hijack"}).status_code == 404
    assert client.patch(f"/api/briefs/{bid}", json={"body": "anon"}).status_code == 401
    assert client.get(f"/api/briefs/{bid}", headers=auth).json()["body"] != "hijack"


# --------------------------------------------------------------------------- tenancy + misc


def test_workspace_isolation(client, auth, monkeypatch):
    idea = client.post("/api/ideas", headers=auth, json={"title": "Private idea of workspace one"}).json()
    monkeypatch.setenv("ALLOW_SIGNUP", "true")
    get_settings.cache_clear()
    other = register(client, email="other@example.com", workspace_name="Other")
    assert client.get(f"/api/ideas/{idea['id']}", headers=other).status_code == 404
    assert client.patch(f"/api/ideas/{idea['id']}", headers=other, json={"status": "rejected"}).status_code == 404
    assert client.get("/api/ideas", headers=other).json()["total"] == 0
    assert client.get("/api/ideas", headers=auth).json()["total"] == 1


def test_health_and_status(client, auth):
    assert client.get("/health").json() == {"status": "ok", "app": "harvionyx", "version": __version__}
    assert client.get("/api/health").json() == {"status": "ok", "app": "harvionyx", "version": __version__}
    status = client.get("/api/system/status", headers=auth).json()
    assert status["llm"]["available"] is False and "connectors" in status
    assert isinstance(status["version"], str) and status["version"]


def test_status_version_falls_back_to_dev(client, auth, monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "app.version", None)  # makes "from app.version import ..." fail
    assert client.get("/api/system/status", headers=auth).json()["version"] == "dev"
    fake = type(sys)("app.version")
    fake.__version__ = "9.8.7"
    monkeypatch.setitem(sys.modules, "app.version", fake)
    assert client.get("/api/system/status", headers=auth).json()["version"] == "9.8.7"


@pytest.mark.parametrize("secret", ["dev-only-change-me", "", "   ", "too-short-secret"])
def test_production_refuses_weak_secret(monkeypatch, secret):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", secret)
    get_settings.cache_clear()
    with pytest.raises(RuntimeError), TestClient(create_app()):
        pass
