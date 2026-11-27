"""Competitor handles and keyless ideas, CSV metric import, UTC timestamps (jobs group)."""

from __future__ import annotations

import re
import sqlite3

import pytest
from sqlalchemy import select

from app.connectors.base import PostStats
from app.connectors.demo import DEMO_COMPETITORS
from app.connectors.hub import demo_hub
from app.llm.router import LLMRouter
from app.models import Brief, Competitor, CompetitorPost, CompetitorSnapshot, Idea
from app.services import analytics, briefs, competitors
from app.services.common import get_profile
from tests.test_learning import publish


@pytest.mark.parametrize("raw, expected", [
    ("https://www.youtube.com/channel/UCabcdefghijklmnopqrstuv", "UCabcdefghijklmnopqrstuv"),
    ("https://youtube.com/channel/UCabcdefghijklmnopqrstuv/videos", "UCabcdefghijklmnopqrstuv"),
    ("https://www.youtube.com/@SomeCreator", "@SomeCreator"),
    ("https://m.youtube.com/@SomeCreator/shorts?si=x", "@SomeCreator"),
    ("youtube.com/@SomeCreator", "@SomeCreator"),
    ("https://www.youtube.com/c/SomeCreator", "@SomeCreator"),
    ("https://www.youtube.com/user/oldname", "@oldname"),
    ("@SomeCreator", "@SomeCreator"),
    ("SomeCreator", "@SomeCreator"),
    ("UCabcdefghijklmnopqrstuv", "UCabcdefghijklmnopqrstuv"),
    ("https://www.youtube.com/watch?v=abcdefghijk", ""),
    ("https://youtu.be/abcdefghijk", ""),
    ("https://www.youtube.com/channel/", ""),
])
def test_youtube_handle_from_any_link(raw, expected):
    assert competitors._clean_handle(raw, prefix="@") == expected


@pytest.mark.parametrize("raw, expected", [
    ("https://www.instagram.com/acme.ai/", "acme.ai"),
    ("instagram.com/acme.ai?igsh=1", "acme.ai"),
    ("@acme.ai", "acme.ai"),
    ("acme.ai", "acme.ai"),
])
def test_instagram_username_from_any_link(raw, expected):
    assert competitors._clean_handle(raw) == expected


def test_manual_competitor_from_channel_link(db, workspace):
    comp = competitors.add_manual_competitor(
        db, workspace.id, demo_hub(), name="Rival",
        youtube="https://www.youtube.com/channel/UCabcdefghijklmnopqrstuv")
    assert comp.youtube_channel_id == "UCabcdefghijklmnopqrstuv" and comp.youtube_handle == ""


def _breakout(db, ws, title, media_type="reel", platform="instagram"):
    comp = Competitor(workspace_id=ws, name="Rival")
    db.add(comp)
    db.flush()
    post = CompetitorPost(competitor_id=comp.id, platform=platform, external_id=f"x{len(title)}",
                          title=title, url="https://www.instagram.com/p/AA/", media_type=media_type,
                          views=90000, likes=5000, is_breakout=True, breakout_ratio=6.0)
    db.add(post)
    db.flush()
    return comp, post


EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿]")


def test_keyless_competitor_idea_is_natural_and_original(db, workspace):
    comp, post = _breakout(
        db, workspace.id,
        "ChatGPT prompts for viral LinkedIn posts \U0001F680\U0001F525 #ai #marketing @someone\nmore text")
    profile = get_profile(db, workspace.id)
    assert competitors._breakouts_to_ideas(db, workspace.id, LLMRouter([]), profile, [(comp, post)]) == 1
    idea = db.scalars(select(Idea).where(Idea.source == "competitor")).one()
    assert "Our take on" not in idea.title
    assert "#" not in idea.title and "@" not in idea.title and not EMOJI.search(idea.title)
    assert "ChatGPT prompts for viral LinkedIn posts" in idea.title
    assert idea.title[0].isupper() and "more text" not in idea.title
    assert "Competitor signal" not in idea.description and "Do not copy" in idea.description
    assert post.analysis  # the competitor signal is kept on the post


def test_keyless_title_strips_channel_suffix_and_handles_empty_titles(db, workspace):
    profile = get_profile(db, workspace.id)
    _, post = _breakout(db, workspace.id, "10 AI tools that replace a marketing team | Rival Academy")
    assert "Rival Academy" not in competitors.keyless_idea_title(post, profile)
    _, empty = _breakout(db, workspace.id, "#ai #tools \U0001F525")
    title = competitors.keyless_idea_title(empty, profile)
    assert "AI tools" in title and "#" not in title  # falls back to the owner's niche


def test_growth_summary_time_is_marked_utc(db, workspace):
    comp = Competitor(workspace_id=workspace.id, name="Rival")
    db.add(comp)
    db.flush()
    db.add(CompetitorSnapshot(competitor_id=comp.id, platform="youtube", followers=10))
    db.flush()
    assert competitors.growth_summary(db, comp)["youtube"]["captured_at"].endswith("Z")


# --------------------------------------------------------------------------- CSV import


def test_csv_row_with_extra_cells_is_skipped_not_a_crash(db, workspace):
    a = publish(db, workspace.id, "csv post")
    content = (
        "url,views,likes\n"
        f"{a.published_url},1,234,5\n"  # unquoted thousands separator: one cell too many
        f"{a.published_url},\"1,234\",abc\n"
        "\n"
    )
    result = analytics.import_csv(db, workspace.id, content)
    assert result["imported"] == 1
    assert result["skipped_rows"][0]["line"] == 2 and "1,234" in result["skipped_rows"][0]["reason"]
    assert result["unreadable_cells"] == [{"line": 3, "column": "likes", "value": "abc"}]
    metric = analytics.latest_metric(db, a.id)
    assert metric.views == 1234 and metric.likes == 0


def test_parse_count():
    assert analytics._parse_count("1,234") == 1234
    assert analytics._parse_count(" 1 234 ") == 1234
    assert analytics._parse_count("12.0") == 12
    assert analytics._parse_count("") == 0
    assert analytics._parse_count("n/a") is None
    assert analytics._parse_count("inf") is None


def test_overview_post_times_are_marked_utc(db, workspace):
    publish(db, workspace.id, "a post")
    posts = analytics.overview(db, workspace.id)["posts"]
    assert posts and posts[0]["published_at"].endswith("Z")


# --------------------------------------------------------------------------- hashtags + short writes


def test_keyless_competitor_idea_gets_niche_hashtags_not_the_competitors(db, workspace):
    profile = get_profile(db, workspace.id)
    profile.niche, profile.keywords = "Home baking for beginners", []
    db.flush()
    comp, post = _breakout(db, workspace.id, "Best sourdough hack #viral #fyp #rivalbrand")
    competitors._breakouts_to_ideas(db, workspace.id, LLMRouter([]), profile, [(comp, post)])
    idea = db.scalars(select(Idea).where(Idea.source == "competitor")).one()
    briefs.create_actions_for_idea(db, workspace.id, idea, LLMRouter([]))
    brief = db.scalars(select(Brief).where(Brief.idea_id == idea.id)).first()
    tags = {t.lower() for t in brief.hashtags}
    assert "#homebaking" in tags
    assert not {"#viral", "#fyp", "#rivalbrand"} & tags
    assert "#" not in idea.title


def _write_lock_free(db) -> bool:
    """True when another connection can start a write right now (no open write transaction)."""
    path = db.get_bind().url.database
    conn = sqlite3.connect(path, timeout=0.05)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.rollback()
        return True
    except sqlite3.OperationalError:
        return False
    finally:
        conn.close()


def test_monitoring_does_not_hold_the_write_lock_while_fetching(db, workspace, monkeypatch):
    hub = demo_hub()
    handles = [h for (_t, h, *_r) in DEMO_COMPETITORS.values()][:2]
    for i, h in enumerate(handles):
        db.add(Competitor(workspace_id=workspace.id, name=f"Rival {i}", youtube_handle=h))
    db.commit()
    seen: list[bool] = []
    original = hub.youtube.channel_by_handle

    def checking(handle):
        seen.append(_write_lock_free(db))
        return original(handle)

    monkeypatch.setattr(hub.youtube, "channel_by_handle", checking)
    competitors.monitor_competitors(db, workspace.id, hub, LLMRouter([]))
    assert len(seen) == 2 and all(seen)


def test_monitoring_saves_youtube_results_before_the_instagram_fetch(db, workspace, monkeypatch):
    hub = demo_hub()
    handle = [h for (_t, h, *_r) in DEMO_COMPETITORS.values()][0]
    db.add(Competitor(workspace_id=workspace.id, name="Rival", youtube_handle=handle,
                      instagram_username="rival.ig"))
    db.commit()
    seen: dict[str, bool] = {}
    videos = hub.youtube.recent_videos

    def checking_videos(*a, **kw):
        seen["videos"] = _write_lock_free(db)
        return videos(*a, **kw)

    def checking_instagram(*_a, **_kw):
        seen["instagram"] = _write_lock_free(db)
        return None

    monkeypatch.setattr(hub.youtube, "recent_videos", checking_videos)
    monkeypatch.setattr(hub.instagram, "business_discovery", checking_instagram)
    competitors.monitor_competitors(db, workspace.id, hub, LLMRouter([]))
    assert seen == {"videos": True, "instagram": True}
    assert db.scalars(select(CompetitorPost)).first() is not None


def test_metrics_refresh_fetches_before_writing(db, workspace, monkeypatch):
    for i in range(2):
        publish(db, workspace.id, f"post {i}", platform="youtube")
    db.commit()
    seen: list[bool] = []

    def fetch(_hub, _action):
        seen.append(_write_lock_free(db))
        return PostStats(views=10)

    monkeypatch.setattr(analytics, "_fetch_stats", fetch)
    result = analytics.refresh_metrics(db, workspace.id, demo_hub())
    assert result["updated"] == 2 and seen == [True, True]
