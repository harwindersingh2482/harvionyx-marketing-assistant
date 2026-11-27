"""Small fixes that tie the review groups together: feeds, competitor checks and time zones."""

from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.connectors import public_feeds
from app.connectors.base import ConnectorError
from app.llm.router import LLMRouter
from app.models import Competitor
from app.services import competitors
from app.services.common import naive_utc


def _serve(monkeypatch, body: bytes):
    monkeypatch.setattr(public_feeds, "http_get", lambda url, **k: SimpleNamespace(content=body))


def test_rss_rejects_a_web_page(monkeypatch):
    _serve(monkeypatch, b"<html><body>Not found</body></html>")
    with pytest.raises(ConnectorError, match="not a news feed"):
        public_feeds.PublicFeeds().rss("https://example.com/page")


def test_rss_accepts_an_empty_but_real_feed(monkeypatch):
    _serve(monkeypatch, b'<?xml version="1.0"?><rss version="2.0"><channel><title>t</title></channel></rss>')
    assert public_feeds.PublicFeeds().rss("https://example.com/feed") == []


def test_one_broken_competitor_does_not_stop_the_others(db, workspace, monkeypatch):
    db.add_all([Competitor(workspace_id=workspace.id, name="Broken", youtube_handle="@broken"),
                Competitor(workspace_id=workspace.id, name="Fine", youtube_handle="@fine")])
    db.commit()
    seen = []

    def channel_by_handle(ref):
        seen.append(ref)
        if ref == "@broken":
            raise KeyError("odd reply")
        return None

    hub = SimpleNamespace(youtube=SimpleNamespace(channel_by_handle=channel_by_handle),
                          instagram=SimpleNamespace(business_discovery=lambda *a, **k: None))
    result = competitors.monitor_competitors(db, workspace.id, hub, LLMRouter([]))
    assert seen == ["@broken", "@fine"]
    assert result["competitors"] == 2
    assert any("Broken: could not be checked" in e for e in result["errors"])


def test_browser_times_are_stored_as_utc():
    india = timezone(timedelta(hours=5, minutes=30))
    assert naive_utc(datetime(2026, 1, 1, 10, 0, tzinfo=india)) == datetime(2026, 1, 1, 4, 30)
    assert naive_utc(datetime(2026, 1, 1, 10, 0, tzinfo=UTC)) == datetime(2026, 1, 1, 10, 0)
    assert naive_utc(datetime(2026, 1, 1, 10, 0)) == datetime(2026, 1, 1, 10, 0)


def test_template_topic_keeps_whole_names():
    from app.services import briefs

    title = ("Calgary-Based Alpha Seed Inc. Expands AI Automation Services Across Canada and "
             "the United States")
    assert briefs._clip_topic(title) == title
    cut = briefs._clip_topic("word " * 40 + "and the end")
    assert not cut.endswith((" and", " the")) and len(cut) <= 120
    assert briefs._clip_topic("Apple unveils new chips for laptops and phones, " + "x" * 90) == (
        "Apple unveils new chips for laptops and phones")
