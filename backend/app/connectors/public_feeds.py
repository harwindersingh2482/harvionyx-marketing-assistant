"""Free, key-less sources: Google News RSS, Google Trends RSS, Wikipedia pageviews, custom RSS."""

from __future__ import annotations

import html
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import quote_plus

import feedparser

from app.connectors.base import (
    ConnectorError,
    NewsItem,
    TrendItem,
    http_get,
    to_int,
)

WIKI_NOISE_PREFIXES = (
    "Special:", "Wikipedia:", "File:", "Portal:", "Help:", "Talk:", "Template:", "Category:",
    "User:", "Main_Page",
)
WIKI_NOISE_EXACT = {"-", "Main_Page", "Cleopatra", "XXX", "Search", "Undefined"}


def _locale(country: str) -> tuple[str, str, str]:
    cc = "US" if country.upper() in {"GLOBAL", ""} else country.upper()
    return f"en-{cc}", cc, f"{cc}:en"


def _entry_datetime(entry) -> datetime | None:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if not parsed:
        return None
    return datetime(*parsed[:6])


def parse_rss(content: bytes, source: str = "") -> list[NewsItem]:
    feed = feedparser.parse(content)
    items: list[NewsItem] = []
    for entry in feed.entries:
        title = _clean_text(entry.get("title") or "")
        link = (entry.get("link") or "").strip()
        if not title or not link:
            continue
        src = source
        if not src:
            src = (entry.get("source") or {}).get("title", "") if entry.get("source") else ""
        items.append(
            NewsItem(
                title=title,
                url=link,
                source=src or (feed.feed.get("title", "") if feed.get("feed") else ""),
                summary=_strip_html(entry.get("summary", ""))[:600],
                published_at=_entry_datetime(entry),
            )
        )
    return items


def _clean_text(text: str) -> str:
    """Decode entities (&amp; &nbsp; &#39;) and collapse whitespace."""
    return re.sub(r"\s+", " ", html.unescape(text or "").replace("\xa0", " ")).strip()


def _strip_html(text: str) -> str:
    return _clean_text(re.sub(r"<[^>]+>", " ", text or ""))


class PublicFeeds:
    """Live implementation hitting the real public endpoints."""

    name = "public_feeds"

    def google_news_search(self, query: str, country: str = "GLOBAL", limit: int = 20) -> list[NewsItem]:
        hl, gl, ceid = _locale(country)
        url = (
            f"https://news.google.com/rss/search?q={quote_plus(query + ' when:7d')}"
            f"&hl={hl}&gl={gl}&ceid={ceid}"
        )
        items = parse_rss(http_get(url).content)[:limit]
        for item in items:  # the publisher is kept in item.source
            item.title = _clean_news_title(item.title)
        return items

    def google_news_top(self, country: str = "GLOBAL", limit: int = 25) -> list[TrendItem]:
        hl, gl, ceid = _locale(country)
        url = f"https://news.google.com/rss?hl={hl}&gl={gl}&ceid={ceid}"
        items = parse_rss(http_get(url).content)[:limit]
        return [
            TrendItem(
                title=_clean_news_title(i.title), source="google_news", country=country,
                url=i.url, description=i.summary, rank=rank + 1,
            )
            for rank, i in enumerate(items)
        ]

    def rss(self, url: str, limit: int = 20) -> list[NewsItem]:
        content = http_get(url).content
        parsed = feedparser.parse(content)
        if not parsed.entries and not parsed.get("version"):
            # A web page or error text, not a feed: tell the owner the address is wrong.
            raise ConnectorError(f"rss: {url[:120]} is not a news feed (RSS/Atom)")
        return parse_rss(content)[:limit]

    def google_trends(self, country: str) -> list[TrendItem]:
        geo = "US" if country.upper() == "GLOBAL" else country.upper()
        feed = feedparser.parse(http_get(f"https://trends.google.com/trending/rss?geo={geo}").content)
        out: list[TrendItem] = []
        for rank, entry in enumerate(feed.entries):
            title = _clean_text(entry.get("title") or "")
            if not title:
                continue
            out.append(
                TrendItem(
                    title=title,
                    source="google_trends",
                    country=geo,
                    url=entry.get("ht_news_item_url", "") or entry.get("link", ""),
                    description=_clean_text(entry.get("ht_news_item_title", "") or ""),
                    traffic=to_int(entry.get("ht_approx_traffic", "0")),
                    rank=rank + 1,
                )
            )
        return out

    def wikipedia_top(self, limit: int = 40) -> list[TrendItem]:
        for days_back in (1, 2):
            day = datetime.now(UTC) - timedelta(days=days_back)
            url = (
                "https://wikimedia.org/api/rest_v1/metrics/pageviews/top/en.wikipedia.org/"
                f"all-access/{day:%Y/%m/%d}"
            )
            try:
                data = http_get(url, retries=1).json()
            except (ConnectorError, ValueError):  # ValueError: not JSON (error page)
                continue
            items = data.get("items") if isinstance(data, dict) else None
            first = items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else {}
            articles = first.get("articles") or []
            out = []
            for art in articles:
                if not isinstance(art, dict):
                    continue
                name = str(art.get("article", ""))
                if name in WIKI_NOISE_EXACT or name.startswith(WIKI_NOISE_PREFIXES):
                    continue
                out.append(
                    TrendItem(
                        title=name.replace("_", " "),
                        source="wikipedia",
                        country="GLOBAL",
                        url=f"https://en.wikipedia.org/wiki/{name}",
                        traffic=to_int(art.get("views")),
                        rank=to_int(art.get("rank")),
                    )
                )
                if len(out) >= limit:
                    break
            return out
        raise ConnectorError("wikipedia: no pageview data available")


def _clean_news_title(title: str) -> str:
    # Google News titles end with " - Publisher"
    title = _clean_text(title)
    return title.rsplit(" - ", 1)[0].strip() if " - " in title else title
