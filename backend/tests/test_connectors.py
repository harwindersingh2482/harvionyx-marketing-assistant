"""Connector contract tests: success, auth errors, rate limits, timeouts, malformed data, SSRF."""

from __future__ import annotations

import socket

import httpx
import pytest
import respx

from app.connectors import web
from app.connectors.base import ConnectorError, NotConfigured, http_get, parse_dt, to_int
from app.connectors.public_feeds import PublicFeeds, parse_rss
from app.connectors.social import (
    InstagramClient,
    LinkedInClient,
    WebSearchClient,
    instagram_shortcode,
    linkedin_post_urn,
)
from app.connectors.youtube import YouTubeClient, extract_video_id, parse_iso8601_duration

RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Feed</title>
<item><title>AI agents are here - The Verge</title><link>https://news.example.com/a</link>
<description>&lt;b&gt;Big&lt;/b&gt; news</description><pubDate>Tue, 17 Nov 2026 10:00:00 GMT</pubDate>
<source url="https://theverge.com">The Verge</source></item>
<item><title></title><link>https://news.example.com/empty</link></item>
</channel></rss>"""

TRENDS_RSS = b"""<?xml version="1.0"?><rss xmlns:ht="https://trends.google.com/trending/rss" version="2.0">
<channel><item><title>gta 6</title><ht:approx_traffic>2,000,000+</ht:approx_traffic>
<ht:news_item><ht:news_item_title>Trailer breaks records</ht:news_item_title>
<ht:news_item_url>https://news.example.com/gta</ht:news_item_url></ht:news_item></item></channel></rss>"""


def test_helpers():
    assert parse_iso8601_duration("PT1H2M3S") == 3723
    assert parse_iso8601_duration("PT45S") == 45
    assert extract_video_id("https://www.youtube.com/watch?v=abcdefghijk&t=1") == "abcdefghijk"
    assert extract_video_id("https://youtu.be/abcdefghijk") == "abcdefghijk"
    assert extract_video_id("https://youtube.com/shorts/abcdefghijk") == "abcdefghijk"
    assert extract_video_id("https://example.com") is None
    assert instagram_shortcode("https://www.instagram.com/p/Cx1abc_D/") == "Cx1abc_D"
    assert instagram_shortcode("https://www.instagram.com/reel/Zz9/") == "Zz9"
    assert linkedin_post_urn("https://www.linkedin.com/feed/update/urn:li:share:7123/") == "urn:li:share:7123"
    assert linkedin_post_urn("https://www.linkedin.com/posts/someone-activity-1") is None
    assert to_int("2,000,000+") == 2_000_000 and to_int(None) == 0
    assert parse_dt("2026-11-17T10:00:00Z").tzinfo is None
    assert parse_dt("2026-11-17T12:00:00+02:00").hour == 10  # normalised to UTC
    assert parse_dt("garbage") is None


def test_parse_rss_skips_bad_entries_and_strips_html():
    items = parse_rss(RSS)
    assert len(items) == 1
    assert items[0].summary == "Big news" and items[0].source == "The Verge"
    assert items[0].published_at.year == 2026


@respx.mock
def test_google_news_and_trends():
    respx.get(url__startswith="https://news.google.com/rss/search").mock(return_value=httpx.Response(200, content=RSS))
    respx.get(url__regex=r"https://news\.google\.com/rss\?").mock(return_value=httpx.Response(200, content=RSS))
    respx.get(url__startswith="https://trends.google.com/trending/rss").mock(
        return_value=httpx.Response(200, content=TRENDS_RSS))
    feeds = PublicFeeds()
    news = feeds.google_news_search("AI tools", "GB")
    assert news[0].url == "https://news.example.com/a"
    top = feeds.google_news_top("US")
    assert top[0].title == "AI agents are here" and top[0].rank == 1  # publisher suffix stripped
    trends = feeds.google_trends("GLOBAL")
    assert trends[0].traffic == 2_000_000 and trends[0].country == "US"
    assert trends[0].url == "https://news.example.com/gta"
    assert "gl=GB" in str(respx.calls[0].request.url)


@respx.mock
def test_wikipedia_falls_back_and_filters_noise():
    respx.get(url__startswith="https://wikimedia.org/").mock(side_effect=[
        httpx.Response(404),
        httpx.Response(200, json={"items": [{"articles": [
            {"article": "Main_Page", "views": 9, "rank": 1},
            {"article": "Special:Search", "views": 9, "rank": 2},
            {"article": "Grand_Theft_Auto_VI", "views": 500000, "rank": 3},
        ]}]}),
    ])
    items = PublicFeeds().wikipedia_top()
    assert [i.title for i in items] == ["Grand Theft Auto VI"]


@respx.mock
def test_http_retries_on_429_then_raises_without_leaking_query():
    route = respx.get(url__startswith="https://api.example.com/").mock(return_value=httpx.Response(429))
    with pytest.raises(ConnectorError) as err:
        http_get("https://api.example.com/x", params={"key": "SECRET"})
    assert route.call_count == 3
    assert "SECRET" not in str(err.value) and "429" in str(err.value)


@respx.mock
def test_http_timeout_becomes_connector_error():
    respx.get("https://slow.example.com/").mock(side_effect=httpx.ReadTimeout("t"))
    with pytest.raises(ConnectorError, match="ReadTimeout"):
        http_get("https://slow.example.com/", retries=0)


def test_youtube_requires_key():
    with pytest.raises(NotConfigured):
        YouTubeClient(None).trending("US")


@respx.mock
def test_youtube_channel_and_video_stats():
    api = "https://www.googleapis.com/youtube/v3"
    respx.get(f"{api}/channels").mock(return_value=httpx.Response(200, json={"items": [{
        "id": "UC123", "snippet": {"title": "Chan", "customUrl": "@chan"},
        "statistics": {"subscriberCount": "1500", "videoCount": "10"},
        "contentDetails": {"relatedPlaylists": {"uploads": "UU123"}}}]}))
    respx.get(f"{api}/videos").mock(return_value=httpx.Response(200, json={"items": [{
        "id": "abcdefghijk", "snippet": {"title": "V", "publishedAt": "2026-11-01T00:00:00Z"},
        "statistics": {"viewCount": "1000", "likeCount": "50", "commentCount": "5"},
        "contentDetails": {"duration": "PT10M"}}]}))
    yt = YouTubeClient("yt-key")
    ch = yt.channel_by_handle("@chan")
    assert ch.subscribers == 1500 and ch.uploads_playlist == "UU123"
    stats = yt.video_stats("https://youtu.be/abcdefghijk")
    assert (stats.views, stats.likes, stats.comments) == (1000, 50, 5)
    assert respx.calls[0].request.url.params["forHandle"] == "chan"


@respx.mock
def test_youtube_malformed_payload_returns_empty():
    respx.get(url__startswith="https://www.googleapis.com/youtube/v3/videos").mock(
        return_value=httpx.Response(200, json={"unexpected": True}))
    assert YouTubeClient("k").trending("GB") == []


@respx.mock
def test_instagram_business_discovery_and_errors():
    route = respx.get(url__startswith="https://graph.facebook.com/v23.0/1784").mock(side_effect=[
        httpx.Response(200, json={"business_discovery": {
            "username": "brand", "followers_count": 12000, "media_count": 3,
            "media": {"data": [{"id": "1", "caption": "hi", "like_count": 10, "comments_count": 2,
                                "timestamp": "2026-11-01T00:00:00+0000", "permalink": "https://instagram.com/p/AA/"}]}}}),
        httpx.Response(400, json={"error": {"message": "not a business account"}}),
    ])
    ig = InstagramClient("token", "1784", "v23.0")
    profile = ig.business_discovery("@brand")
    assert profile.followers == 12000 and profile.media[0].like_count == 10
    assert ig.business_discovery("personal_user") is None  # 400 -> None, not a crash
    assert ig.business_discovery("bad name!") is None  # invalid username never hits the API
    assert route.call_count == 2
    with pytest.raises(NotConfigured):
        InstagramClient(None, None, "v23.0").business_discovery("brand")


@respx.mock
def test_instagram_own_post_stats_with_insights():
    respx.get("https://graph.facebook.com/v23.0/1784/media").mock(return_value=httpx.Response(200, json={
        "data": [{"id": "m1", "like_count": 40, "comments_count": 4, "permalink": "https://www.instagram.com/p/XYZ/"}]}))
    respx.get("https://graph.facebook.com/v23.0/m1/insights").mock(return_value=httpx.Response(200, json={
        "data": [{"name": "views", "total_value": {"value": 900}}, {"name": "saved", "values": [{"value": 12}]},
                 {"name": "shares", "total_value": {"value": 3}}]}))
    stats = InstagramClient("t", "1784", "v23.0").post_stats("https://www.instagram.com/p/XYZ/")
    assert (stats.views, stats.likes, stats.saves, stats.shares) == (900, 40, 12, 3)


@respx.mock
def test_linkedin_post_stats():
    route = respx.get("https://api.linkedin.com/rest/organizationalEntityShareStatistics").mock(
        return_value=httpx.Response(200, json={"elements": [{"totalShareStatistics": {
            "impressionCount": 5000, "likeCount": 80, "commentCount": 9, "shareCount": 4, "clickCount": 30}}]}))
    li = LinkedInClient("tok", "42", "202510")
    stats = li.post_stats("https://www.linkedin.com/feed/update/urn:li:share:7123/")
    assert (stats.views, stats.clicks) == (5000, 30)
    assert route.calls[0].request.headers["LinkedIn-Version"] == "202510"
    assert li.post_stats("https://www.linkedin.com/posts/x-activity-1") is None
    with pytest.raises(NotConfigured):
        LinkedInClient(None, None, "202510").post_stats("https://www.linkedin.com/feed/update/urn:li:share:1/")


@respx.mock
def test_web_search_tavily_then_serper():
    respx.post("https://api.tavily.com/search").mock(return_value=httpx.Response(200, json={
        "results": [{"title": "A", "url": "https://a.example.com", "content": "x"}, {"title": "no url"}]}))
    respx.post("https://google.serper.dev/search").mock(return_value=httpx.Response(200, json={
        "organic": [{"title": "B", "link": "https://b.example.com", "snippet": "y"}]}))
    assert [r.url for r in WebSearchClient("tv", None).search("q")] == ["https://a.example.com"]
    assert [r.url for r in WebSearchClient(None, "sp").search("q")] == ["https://b.example.com"]
    assert WebSearchClient(None, None).configured is False


# --------------------------------------------------------------------------- SSRF


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://example.com", "http://localhost/", "http://127.0.0.1/",
    "http://10.0.0.5/", "http://169.254.169.254/latest/meta-data", "http://[::1]/",
    "http://user:pass@example.com/", "http://example.com:8080/", "http://printer.local/",
])
def test_ssrf_blocks_private_and_odd_urls(url):
    with pytest.raises(ConnectorError):
        web.validate_public_url(url)


def test_ssrf_blocks_dns_pointing_to_private(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("192.168.1.10", 0))])
    with pytest.raises(ConnectorError):
        web.validate_public_url("https://evil.example.com/")


@respx.mock
def test_safe_fetch_rechecks_redirect_target(monkeypatch):
    def fake_dns(host, *a, **k):
        ip = "93.184.216.34" if host == "good.example.com" else "127.0.0.1"
        return [(0, 0, 0, "", (ip, 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_dns)
    respx.get("https://good.example.com/").mock(
        return_value=httpx.Response(302, headers={"location": "http://internal.example.com/admin"}))
    with pytest.raises(ConnectorError, match="public"):
        web.safe_fetch("https://good.example.com/")


@respx.mock
def test_safe_fetch_and_extract_profile(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("93.184.216.34", 0))])
    page = """<html><head><title>Acme AI | Courses</title>
    <meta name="description" content="Learn AI automation"></head><body>
    <a href="https://instagram.com/p/xyz">post</a><a href="https://www.instagram.com/acme.ai/">ig</a>
    <a href="https://www.youtube.com/@AcmeAI">yt</a><a href="https://linkedin.com/company/acme-ai">li</a>
    <script>var x = 1;</script></body></html>"""
    respx.get("https://acme.example.com/").mock(
        return_value=httpx.Response(200, html=page))
    profile = web.WebClient().profile("acme.example.com")
    assert profile.title == "Acme AI | Courses" and profile.description == "Learn AI automation"
    assert profile.instagram == "acme.ai"  # reserved path "p" ignored
    assert profile.youtube == "@AcmeAI"
    assert profile.linkedin == "https://www.linkedin.com/company/acme-ai"
    assert "var x" not in profile.text


@respx.mock
def test_safe_fetch_rejects_non_html(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("93.184.216.34", 0))])
    respx.get("https://files.example.com/x.zip").mock(
        return_value=httpx.Response(200, content=b"PK", headers={"content-type": "application/zip"}))
    with pytest.raises(ConnectorError, match="HTML"):
        web.safe_fetch("https://files.example.com/x.zip")


# --------------------------------------------------------------------------- redirects


@respx.mock
def test_public_feed_follows_redirects():
    respx.get("http://blog.example.com/feed").mock(
        return_value=httpx.Response(301, headers={"location": "https://blog.example.com/feed/"}))
    respx.get("https://blog.example.com/feed/").mock(return_value=httpx.Response(200, content=RSS))
    items = PublicFeeds().rss("http://blog.example.com/feed")
    assert [i.url for i in items] == ["https://news.example.com/a"]


@respx.mock
def test_api_redirect_is_a_clear_error_not_an_empty_success():
    respx.get(url__startswith="https://api.example.com/").mock(
        return_value=httpx.Response(302, headers={"location": "https://elsewhere.example.com/"}))
    with pytest.raises(ConnectorError, match="moved to a new address") as err:
        http_get("https://api.example.com/x", params={"key": "SECRET"})
    assert "SECRET" not in str(err.value)


@respx.mock
def test_redirect_loop_is_reported():
    respx.get("https://loop.example.com/a").mock(
        return_value=httpx.Response(302, headers={"location": "https://loop.example.com/a"}))
    with pytest.raises(ConnectorError, match="too many redirects"):
        http_get("https://loop.example.com/a")
