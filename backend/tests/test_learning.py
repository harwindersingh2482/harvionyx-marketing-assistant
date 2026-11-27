"""Analytics, outcome labelling, the learning loop and Content-to-Commerce."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.connectors.hub import demo_hub
from app.llm.router import LLMRouter, get_llm
from app.models import Action, Brief, Idea, Learning, Outcome
from app.services import analytics, commerce, learning, scoring
from app.services.common import now
from app.services.embeddings import embed_text

NO_LLM = LLMRouter([])


def publish(db, ws, title, platform="linkedin", fmt="text_post", views=1000, likes=50,
            days_ago=5, source="news"):
    idea = Idea(workspace_id=ws, title=title, source=source, status="published",
                embedding=embed_text(f"{title}. "))
    db.add(idea)
    db.flush()
    brief = Brief(workspace_id=ws, idea_id=idea.id, platform=platform, format=fmt)
    db.add(brief)
    db.flush()
    host = {"linkedin": "www.linkedin.com", "instagram": "www.instagram.com", "youtube": "youtu.be"}[platform]
    action = Action(workspace_id=ws, idea_id=idea.id, brief_id=brief.id, platform=platform, format=fmt,
                    status="published", published_url=f"https://{host}/post/{idea.id}",
                    published_at=now() - timedelta(days=days_ago))
    db.add(action)
    db.flush()
    analytics.add_metric(db, action, {"views": views, "likes": likes, "comments": likes // 10})
    return action


# --------------------------------------------------------------------------- publishing


def test_record_publish_validates_platform_url(db, workspace):
    a = publish(db, workspace.id, "x")
    a.status = "to_create"
    with pytest.raises(ValueError):
        analytics.record_publish(db, a, "https://www.instagram.com/p/abc/")  # wrong platform
    with pytest.raises(ValueError):
        analytics.record_publish(db, a, "javascript:alert(1)")
    with pytest.raises(ValueError):
        analytics.record_publish(db, a, "https://evil-linkedin.com/x")
    analytics.record_publish(db, a, "https://www.linkedin.com/feed/update/urn:li:share:1/")
    assert a.status == "published" and a.published_at and db.get(Idea, a.idea_id).status == "published"


def test_refresh_metrics_uses_platform_apis(db, workspace):
    publish(db, workspace.id, "a", platform="youtube", fmt="short")
    publish(db, workspace.id, "b", platform="instagram", fmt="reel")
    publish(db, workspace.id, "c", platform="linkedin")
    result = analytics.refresh_metrics(db, workspace.id, demo_hub())
    assert result == {"checked": 3, "updated": 3, "skipped": 0, "errors": []}


def test_refresh_metrics_without_keys_skips_gracefully(db, workspace, monkeypatch):
    from app.connectors.hub import get_hub, set_hub_override

    set_hub_override(None)  # live hub with no keys configured
    publish(db, workspace.id, "a", platform="linkedin")
    result = analytics.refresh_metrics(db, workspace.id, get_hub())
    assert result["updated"] == 0 and result["skipped"] == 1 and "not set" in result["errors"][0]


def test_csv_import(db, workspace):
    a = publish(db, workspace.id, "csv post")
    content = f"URL,Views,Likes,comments\n{a.published_url}/,5000,300,12\nhttps://x.com/unknown,1,1,1\n"
    result = analytics.import_csv(db, workspace.id, content)
    assert result["imported"] == 1 and result["unmatched"] == ["https://x.com/unknown"]
    assert analytics.latest_metric(db, a.id).views == 5000
    with pytest.raises(ValueError):
        analytics.import_csv(db, workspace.id, "views,likes\n1,2\n")


def test_outcomes_need_baseline_and_age(db, workspace):
    publish(db, workspace.id, "one", views=1000)
    publish(db, workspace.id, "two", views=1000)
    assert analytics.compute_outcomes(db, workspace.id)["labelled"] == 0  # < 3 posts on platform
    publish(db, workspace.id, "three", views=5000, likes=300)
    publish(db, workspace.id, "four", views=100, likes=2)
    publish(db, workspace.id, "fresh", views=999999, days_ago=0)  # too new to judge
    result = analytics.compute_outcomes(db, workspace.id)
    assert result["labelled"] == 4 and result["waiting_for_data"] == 1
    labels = {db.get(Idea, o.action_id and db.get(Action, o.action_id).idea_id).title: o.label
              for o in db.scalars(select(Outcome))}
    assert labels["three"] == "worked" and labels["four"] == "flop"
    assert labels["one"] in {"average", "worked", "flop"}
    analytics.compute_outcomes(db, workspace.id)  # idempotent: updates, no duplicates
    assert len(db.scalars(select(Outcome)).all()) == 4


def test_dashboard_overview(db, workspace):
    for i, v in enumerate([1000, 3000, 200, 1500]):
        publish(db, workspace.id, f"post {i}", views=v, platform="linkedin" if i % 2 else "instagram",
                fmt="text_post" if i % 2 else "carousel")
    publish(db, workspace.id, "more", views=900, platform="instagram", fmt="carousel")
    publish(db, workspace.id, "more2", views=1100, platform="linkedin")
    analytics.compute_outcomes(db, workspace.id)
    data = analytics.overview(db, workspace.id)
    assert data["totals"]["published"] == 6 and data["totals"]["views"] == 7700
    assert {g["key"] for g in data["by_platform"]} == {"instagram", "linkedin"}
    assert data["top_posts"][0]["ratio"] >= data["top_posts"][-1]["ratio"]
    assert data["weekly"] and data["outcomes"]


# --------------------------------------------------------------------------- learning loop


def seed_history(db, ws):
    """LinkedIn posts about AI agents win; Instagram posts about crypto flop."""
    for i in range(3):
        publish(db, ws, f"AI agents for small business automation part {i}", views=4000, likes=200)
        publish(db, ws, f"Crypto trading bot hype story {i}", platform="instagram", fmt="carousel",
                views=100, likes=3)
    for i in range(3):
        publish(db, ws, f"Weekly productivity tips {i}", views=1000, likes=50)
        publish(db, ws, f"Weekly productivity tips insta {i}", platform="instagram", fmt="carousel",
                views=1000, likes=50)
    analytics.compute_outcomes(db, ws)


def test_past_performance_lowers_repeat_of_flop_and_raises_repeat_of_win(db, workspace):
    seed_history(db, workspace.id)
    neutral, ev0 = learning.past_performance(db, workspace.id, embed_text("Gardening for beginners. "))
    assert neutral == 50.0 and ev0 == []
    win, ev_win = learning.past_performance(db, workspace.id,
                                            embed_text("AI agents for small business automation. "))
    flop, ev_flop = learning.past_performance(db, workspace.id, embed_text("Crypto trading bot hype story. "))
    assert win > 60 and flop < 40
    assert ev_win[0]["label"] == "worked" and ev_flop[0]["label"] == "flop"
    assert ev_win[0]["repeat"] is True and ev_win[0]["published_url"]


def test_scoring_uses_past_performance(db, workspace):
    seed_history(db, workspace.id)
    good = Idea(workspace_id=workspace.id, title="Small business automation with AI agents in 2027", source="manual")
    bad = Idea(workspace_id=workspace.id, title="Crypto bot hype story for traders", source="manual")
    db.add_all([good, bad])
    db.flush()
    scoring.score_new_ideas(db, workspace.id, NO_LLM)
    assert good.scores["past_performance"] > 50 > bad.scores["past_performance"]
    assert good.priority_score > bad.priority_score
    assert bad.past_evidence and bad.past_evidence[0]["label"] == "flop"


def test_generate_learnings_and_explanations(db, workspace, fake_llm):
    seed_history(db, workspace.id)

    def explain(user):
        keys = [line.split("|")[0].split("=", 1)[1].strip() for line in user.splitlines() if line.startswith("key=")]
        return {"items": [{"key": k, "explanation": f"because {k}"} for k in keys]}

    fake_llm({"ExplanationBatch": explain})
    result = learning.generate_learnings(db, workspace.id, get_llm())
    assert result["learnings"] > 0
    rows = {lr.key: lr for lr in db.scalars(select(Learning))}
    assert rows["pf:instagram:carousel"].polarity == -1 or rows["pf:linkedin:text_post"].polarity == 1
    topic = [lr for lr in rows.values() if lr.dimension == "topic"]
    assert any(lr.polarity == 1 for lr in topic) and any(lr.polarity == -1 for lr in topic)
    assert all(0 < lr.confidence < 1 for lr in rows.values())
    assert any(lr.explanation.startswith("because") for lr in rows.values())
    # re-run updates in place (unique per key)
    learning.generate_learnings(db, workspace.id, NO_LLM)
    assert len(db.scalars(select(Learning)).all()) == len(rows)
    assert "No performance learnings" not in learning.learning_context(db, workspace.id)


def test_ideas_from_learnings(db, workspace, fake_llm):
    assert learning.ideas_from_learnings(db, workspace.id, NO_LLM)["created"] == 0  # no wins yet
    seed_history(db, workspace.id)
    learning.generate_learnings(db, workspace.id, NO_LLM)
    templ = learning.ideas_from_learnings(db, workspace.id, NO_LLM)
    assert templ["mode"] == "template" and templ["created"] >= 1
    provider = fake_llm({"NewIdeaBatch": lambda u: {"ideas": [
        {"title": "AI agents x GTA 6 launch lessons", "angle": "a", "based_on": "wins",
         "platforms": ["linkedin", "x"]}]}})
    out = learning.ideas_from_learnings(db, workspace.id, get_llm())
    assert out == {"created": 1, "mode": "fake"}
    idea = db.scalars(select(Idea).where(Idea.title == "AI agents x GTA 6 launch lessons")).one()
    assert idea.source == "ai_learning" and idea.target_platforms == ["linkedin"]
    assert "What flopped" in provider.calls[0]["user"]


# --------------------------------------------------------------------------- commerce


def test_tracking_url():
    url = commerce.build_tracking_url("harvionyx.com/course?ref=a", "instagram", "reel", 12)
    assert url.startswith("https://harvionyx.com/course?")
    assert "ref=a" in url and "utm_source=instagram" in url and "utm_content=idea12-reel" in url
    assert commerce.parse_utm_content("idea12-reel") == (12, "reel")
    assert commerce.parse_utm_content("other") == (None, "")
    # No website set means no link at all, never a placeholder like example.com.
    assert commerce.build_tracking_url("", "youtube", "short", 1) == ""


def test_funnel(db, workspace):
    a = publish(db, workspace.id, "sales post", platform="instagram", fmt="reel")
    base = {"utm_source": "instagram", "utm_content": f"idea{a.idea_id}-reel"}
    for ev in ["visit"] * 10 + ["signup"] * 3:
        commerce.record_event(db, workspace.id, {**base, "event": ev})
    commerce.record_event(db, workspace.id, {**base, "event": "purchase", "value": "49.5"})
    commerce.record_event(db, workspace.id, {"event": "purchase", "value": -5})
    with pytest.raises(ValueError):
        commerce.record_event(db, workspace.id, {"event": "hack"})
    f = commerce.funnel(db, workspace.id)
    assert f["totals"] == {"visit": 10, "signup": 3, "lead": 0, "purchase": 2}
    assert f["revenue"] == 49.5 and f["conversion"]["visit_to_signup"] == 30.0
    assert f["top_ideas"][0]["idea_id"] == a.idea_id and f["top_ideas"][0]["platform"] == "instagram"
    snippet = commerce.tracking_snippet("https://api.example.com/", workspace.tracking_key)
    assert "https://api.example.com/t/event" in snippet and workspace.tracking_key in snippet
