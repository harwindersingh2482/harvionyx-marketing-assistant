"""Deterministic demo connectors (DEMO_MODE=true). Same interfaces as the live clients.

Lets the whole product run end to end with zero API keys, and powers the E2E tests.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

from app.connectors.base import (
    ChannelInfo,
    IGMedia,
    IGProfile,
    NewsItem,
    PostStats,
    SearchResult,
    TrendItem,
    VideoInfo,
)
from app.connectors.web import SiteProfile


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _h(text: str) -> int:
    return int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)


DEMO_TRENDS = [
    ("GTA 6", "google_trends", "US", 2_000_000, "New GTA 6 trailer breaks YouTube records"),
    ("GTA 6", "youtube_trending", "GB", 0, "GTA 6 Trailer 3 reaction"),
    ("OpenAI new model launch", "google_trends", "US", 500_000, "OpenAI announces new model"),
    ("Champions League", "google_trends", "GB", 1_000_000, "Champions League results"),
    ("Taylor Swift tour", "wikipedia", "GLOBAL", 900_000, ""),
    ("Black Friday deals", "google_trends", "US", 1_000_000, "Best Black Friday deals 2026"),
    ("Earthquake death toll rises", "google_news", "GLOBAL", 0, "Rescue efforts continue"),
    ("Apple Vision launch", "google_news", "US", 0, "Apple unveils new headset"),
    ("Remote work study", "google_news", "GB", 0, "Study: 4-day week boosts output"),
    ("Election results", "google_trends", "IN", 2_000_000, "Election counting live"),
]

DEMO_NEWS = [
    ("Google launches new AI agent features for Workspace", "The Verge"),
    ("Study finds 70% of marketers now use generative AI weekly", "MarTech"),
    ("Instagram tests new carousel format with up to 20 slides", "Social Media Today"),
    ("LinkedIn reports video posts get 3x more engagement", "Business Insider"),
    ("New open-source model rivals GPT-class performance", "TechCrunch"),
    ("YouTube expands Shorts monetisation to more creators", "Tubefilter"),
    ("How small businesses use AI automation to save 10 hours a week", "Forbes"),
    ("AI course market expected to triple by 2030", "Reuters"),
]

DEMO_COMPETITORS = {
    "UCdemoAIExplained00000001": ("AI Explained Daily", "@aiexplaineddaily", 1_250_000,
                                  "aiexplained.example.com", "aiexplaineddaily"),
    "UCdemoGrowthLab0000000002": ("Growth Lab Academy", "@growthlabacademy", 185_000,
                                  "growthlab.example.com", "growthlabacademy"),
    "UCdemoAutomateIt000000003": ("Automate It Pro", "@automateitpro", 64_000,
                                  "automateit.example.com", "automateitpro"),
}

_VIDEO_TOPICS = [
    "I automated my entire week with AI agents",
    "10 AI tools that replace a marketing team",
    "ChatGPT prompts for viral LinkedIn posts",
    "Build an AI chatbot in 15 minutes (no code)",
    "The AI workflow that 10x'd my content",
    "Why most AI courses are a waste of money",
    "Make faceless YouTube videos with AI",
    "AI email marketing: full beginner guide",
    "How I grew to 100k followers using AI",
    "The only 3 AI tools you need in 2026",
]


class DemoFeeds:
    name = "demo_feeds"

    def google_news_search(self, query: str, country: str = "GLOBAL", limit: int = 20):
        return [
            NewsItem(
                title=t, url=f"https://news.example.com/{_h(t + query) % 99999}",
                source=s, summary=f"{t}. Coverage relevant to {query}.",
                published_at=_now() - timedelta(hours=6 * (i + 1)),
            )
            for i, (t, s) in enumerate(DEMO_NEWS)
        ][:limit]

    def google_news_top(self, country: str = "GLOBAL", limit: int = 25):
        return [
            TrendItem(title=t, source="google_news", country=c, description=d,
                      url=f"https://news.example.com/top/{i}", rank=i + 1)
            for i, (t, src, c, _tr, d) in enumerate(DEMO_TRENDS) if src == "google_news"
        ][:limit]

    def rss(self, url: str, limit: int = 20):
        return self.google_news_search("rss", limit=limit)

    def google_trends(self, country: str):
        geo = "US" if country.upper() == "GLOBAL" else country.upper()
        return [
            TrendItem(title=t, source="google_trends", country=geo, traffic=tr, description=d,
                      url=f"https://trends.example.com/{i}", rank=i + 1)
            for i, (t, src, c, tr, d) in enumerate(DEMO_TRENDS)
            if src == "google_trends" and (c == geo or geo == "US")
        ]

    def wikipedia_top(self, limit: int = 40):
        return [
            TrendItem(title=t, source="wikipedia", country="GLOBAL", traffic=tr, rank=i + 1,
                      url=f"https://en.wikipedia.org/wiki/{t.replace(' ', '_')}")
            for i, (t, src, _c, tr, _d) in enumerate(DEMO_TRENDS) if src == "wikipedia"
        ][:limit]


class DemoYouTube:
    name = "youtube"

    def _channel(self, cid: str) -> ChannelInfo:
        title, handle, subs, *_ = DEMO_COMPETITORS[cid]
        return ChannelInfo(
            channel_id=cid, title=title, handle=handle, description=f"{title}: AI and growth.",
            subscribers=subs, video_count=200 + _h(cid) % 300, view_count=subs * 90,
            uploads_playlist=f"UU{cid[2:]}",
        )

    def channels_by_ids(self, ids):
        return [self._channel(i) for i in ids if i in DEMO_COMPETITORS]

    def channel_by_handle(self, handle: str):
        for cid, (_t, h, *_r) in DEMO_COMPETITORS.items():
            if handle.lower().lstrip("@") == h.lstrip("@") or handle == cid:
                return self._channel(cid)
        return None

    def search_channels(self, query: str, limit: int = 10):
        return [self._channel(c) for c in DEMO_COMPETITORS][:limit]

    def recent_videos(self, uploads_playlist: str, limit: int = 20):
        cid = "UC" + uploads_playlist[2:]
        if cid not in DEMO_COMPETITORS:
            return []
        title, _h2, subs, *_ = DEMO_COMPETITORS[cid]
        base = max(subs // 40, 800)
        out = []
        for i, topic in enumerate(_VIDEO_TOPICS[:limit]):
            factor = 4.2 if i == 1 else 0.7 + (_h(cid + topic) % 60) / 100
            views = int(base * factor)
            out.append(VideoInfo(
                video_id=f"{cid[-6:]}v{i}", title=topic, channel_title=title, channel_id=cid,
                published_at=_now() - timedelta(days=2 + i * 3), views=views,
                likes=views // 25, comments=views // 300, duration_seconds=60 if i % 3 == 0 else 720,
            ))
        return out

    def trending(self, region: str, limit: int = 25):
        return [
            VideoInfo(video_id=f"trend{i}", title=t, channel_title="Trending Channel",
                      published_at=_now() - timedelta(hours=10 * (i + 1)),
                      views=3_000_000 - i * 200_000, likes=90_000, comments=8_000)
            for i, (t, src, *_r) in enumerate(DEMO_TRENDS) if src == "youtube_trending"
        ][:limit]

    def video_stats(self, url: str):
        h = _h(url)
        views = 400 + h % 9000
        return PostStats(views=views, likes=views // (15 + h % 20), comments=views // 150)


class DemoInstagram:
    name = "instagram"

    def business_discovery(self, username: str, media_limit: int = 25):
        for _cid, (title, _h2, subs, _site, ig) in DEMO_COMPETITORS.items():
            if username.lower().lstrip("@") == ig:
                base = max(subs // 60, 300)
                media = []
                for i, topic in enumerate(_VIDEO_TOPICS[:media_limit]):
                    factor = 3.5 if i == 2 else 0.7 + (_h(ig + topic) % 60) / 100
                    likes = int(base * factor)
                    media.append(IGMedia(
                        id=f"{ig}-{i}", caption=f"{topic} #ai #marketing", like_count=likes,
                        comments_count=likes // 20, timestamp=_now() - timedelta(days=1 + i * 2),
                        permalink=f"https://www.instagram.com/p/{ig[:4]}{i}/",
                        media_type="CAROUSEL_ALBUM" if i % 2 else "VIDEO",
                    ))
                return IGProfile(username=ig, name=title, biography=f"{title} on Instagram",
                                 followers=int(subs * 0.6), media_count=400, media=media)
        return None

    def post_stats(self, url: str):
        h = _h(url)
        views = 300 + h % 6000
        return PostStats(views=views, likes=views // 12, comments=views // 120,
                         saves=views // 60, shares=views // 90)


class DemoLinkedIn:
    name = "linkedin"

    def post_stats(self, url: str):
        h = _h(url)
        views = 500 + h % 12000
        return PostStats(views=views, likes=views // 40, comments=views // 300,
                         shares=views // 500, clicks=views // 80)


class DemoSearch:
    name = "web_search"
    configured = True

    def search(self, query: str, limit: int = 8):
        results = [
            SearchResult(title=v[0], url=f"https://{v[3]}/", snippet=f"{v[0]}: AI courses and tools")
            for v in DEMO_COMPETITORS.values()
        ]
        results.append(SearchResult("Top 10 AI tools list - Wikipedia",
                                    "https://en.wikipedia.org/wiki/AI_tools", "list article"))
        return results[:limit]


class DemoWeb:
    name = "web"

    def profile(self, url: str) -> SiteProfile:
        for cid, (title, _handle, _subs, site, ig) in DEMO_COMPETITORS.items():
            if site in url:
                return SiteProfile(
                    url=url, title=title,
                    description=f"{title} teaches AI tools, automation and marketing online.",
                    text=f"{title}. Courses, workshops and newsletters about AI for creators.",
                    instagram=ig, youtube=cid,
                    linkedin=f"https://www.linkedin.com/company/{ig}",
                )
        return SiteProfile(url=url, title="Unknown site")
