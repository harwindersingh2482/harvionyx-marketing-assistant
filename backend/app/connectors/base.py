"""Shared connector types and a retrying HTTP helper."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx

from app.config import get_settings

RETRYABLE = {429, 500, 502, 503, 504}
MAX_REDIRECTS = 5
_sleep = time.sleep  # patched in tests


def user_agent() -> str:
    # Wikimedia (and polite crawling generally) requires a contact URL in the User-Agent.
    contact = get_settings().bot_contact_url or "https://www.mediawiki.org/wiki/API:Etiquette"
    return f"HarvionyxMarketingAssistant/1.0 (self-hosted; +{contact})"


class ConnectorError(RuntimeError):
    """A data source failed; callers log it and continue with other sources."""


class NotConfigured(ConnectorError):
    """The connector needs credentials that are not set."""


def http_request(
    method: str,
    url: str,
    *,
    params: dict | None = None,
    headers: dict | None = None,
    json: dict | None = None,
    retries: int = 2,
    timeout: float | None = None,
    follow_redirects: bool | None = None,
) -> httpx.Response:
    """Send a request with retries on network errors and temporary server errors.

    Redirects: plain public fetches (no query params, no extra headers, e.g. RSS feeds that
    moved from http to https or from /feed to /feed/) follow up to MAX_REDIRECTS hops by
    default. Calls that carry API keys in params or headers do not follow redirects unless
    the caller asks for it; a redirect there raises a clear ConnectorError instead of
    silently returning an empty body.
    """
    hdrs = {"User-Agent": user_agent(), **(headers or {})}
    timeout = timeout or get_settings().http_timeout_seconds
    if follow_redirects is None:
        follow_redirects = method.upper() == "GET" and not params and not headers
    last_error = "unknown error"
    for attempt in range(retries + 1):
        try:
            with httpx.Client(
                timeout=timeout, follow_redirects=follow_redirects, max_redirects=MAX_REDIRECTS
            ) as client:
                resp = client.request(method, url, params=params, headers=hdrs, json=json)
        except httpx.TooManyRedirects:
            raise ConnectorError(
                f"{method} {httpx.URL(url).host}: too many redirects (the address keeps moving)"
            ) from None
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_error = f"{type(exc).__name__}"
        else:
            if 300 <= resp.status_code < 400:
                raise ConnectorError(
                    f"{method} {httpx.URL(url).host}: moved to a new address "
                    f"(HTTP {resp.status_code})"
                )
            if resp.status_code < 400:
                return resp
            last_error = f"HTTP {resp.status_code}"
            if resp.status_code not in RETRYABLE:
                break
        if attempt < retries:
            _sleep(min(6.0, 0.5 * 2**attempt))
    raise ConnectorError(f"{method} {httpx.URL(url).host}: {last_error}")


def http_get(url: str, **kw) -> httpx.Response:
    return http_request("GET", url, **kw)


@dataclass
class NewsItem:
    title: str
    url: str
    source: str = ""
    summary: str = ""
    published_at: datetime | None = None


@dataclass
class TrendItem:
    title: str
    source: str  # google_trends | youtube_trending | google_news | wikipedia
    country: str = "GLOBAL"
    url: str = ""
    description: str = ""
    traffic: int = 0
    rank: int = 0


@dataclass
class ChannelInfo:
    channel_id: str
    title: str
    handle: str = ""
    description: str = ""
    subscribers: int = 0
    video_count: int = 0
    view_count: int = 0
    uploads_playlist: str = ""


@dataclass
class VideoInfo:
    video_id: str
    title: str
    channel_title: str = ""
    channel_id: str = ""
    description: str = ""
    published_at: datetime | None = None
    views: int = 0
    likes: int = 0
    comments: int = 0
    duration_seconds: int = 0

    @property
    def url(self) -> str:
        return f"https://www.youtube.com/watch?v={self.video_id}"


@dataclass
class IGMedia:
    id: str
    caption: str = ""
    like_count: int = 0
    comments_count: int = 0
    views: int = 0
    timestamp: datetime | None = None
    permalink: str = ""
    media_type: str = ""


@dataclass
class IGProfile:
    username: str
    name: str = ""
    biography: str = ""
    followers: int = 0
    media_count: int = 0
    media: list[IGMedia] = field(default_factory=list)


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str = ""


@dataclass
class PostStats:
    views: int = 0
    likes: int = 0
    comments: int = 0
    shares: int = 0
    saves: int = 0
    clicks: int = 0


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = datetime.strptime(value[:24], "%Y-%m-%dT%H:%M:%S%z")
        except ValueError:
            return None
    return dt if dt.tzinfo is None else dt.astimezone(UTC).replace(tzinfo=None)


def to_int(value) -> int:
    try:
        return int(str(value).replace(",", "").replace("+", "").strip())
    except (TypeError, ValueError):
        return 0
