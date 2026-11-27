"""Instagram Graph API, LinkedIn (own organisation analytics) and web search APIs."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from urllib.parse import unquote

from app.connectors.base import (
    ConnectorError,
    IGMedia,
    IGProfile,
    NotConfigured,
    PostStats,
    SearchResult,
    http_get,
    http_request,
    parse_dt,
    to_int,
)

_IG_FIELDS = (
    "username,name,biography,followers_count,media_count,"
    "media.limit({n}){{id,caption,like_count,comments_count,timestamp,permalink,media_type}}"
)


def instagram_shortcode(url: str) -> str | None:
    m = re.search(r"instagram\.com/(?:[A-Za-z0-9_.]+/)?(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)", url)
    return m.group(1) if m else None


class InstagramClient:
    """Uses the official Instagram Graph API.

    * Competitors: `business_discovery` reads public Business/Creator accounts.
    * Own analytics: media + insights for your own Business/Creator account.
    """

    name = "instagram"

    def __init__(self, token: str | None, ig_user_id: str | None, version: str) -> None:
        self.token, self.ig_user_id, self.version = token, ig_user_id, version
        self._own_media: tuple[int, list[IGMedia]] | None = None

    def _get(self, path: str, **params) -> dict:
        if not (self.token and self.ig_user_id):
            raise NotConfigured("META_ACCESS_TOKEN and INSTAGRAM_BUSINESS_ACCOUNT_ID are not set")
        url = f"https://graph.facebook.com/{self.version}/{path}"
        return http_get(url, params={**params, "access_token": self.token}).json()

    @staticmethod
    def _media(item: dict) -> IGMedia:
        return IGMedia(
            id=str(item.get("id", "")),
            caption=(item.get("caption") or "")[:1500],
            like_count=to_int(item.get("like_count")),
            comments_count=to_int(item.get("comments_count")),
            timestamp=parse_dt(item.get("timestamp")),
            permalink=item.get("permalink", ""),
            media_type=item.get("media_type", ""),
        )

    def business_discovery(self, username: str, media_limit: int = 25) -> IGProfile | None:
        username = username.strip().lstrip("@")
        if not re.fullmatch(r"[A-Za-z0-9_.]{1,30}", username):
            return None
        fields = f"business_discovery.username({username}){{{_IG_FIELDS.format(n=media_limit)}}}"
        try:
            data = self._get(self.ig_user_id or "", fields=fields).get("business_discovery")
        except ConnectorError as exc:
            if isinstance(exc, NotConfigured):
                raise
            return None  # personal/private account or not found
        if not data:
            return None
        return IGProfile(
            username=data.get("username", username),
            name=data.get("name", ""),
            biography=data.get("biography", ""),
            followers=to_int(data.get("followers_count")),
            media_count=to_int(data.get("media_count")),
            media=[self._media(m) for m in (data.get("media") or {}).get("data", [])],
        )

    def own_media(self, limit: int = 50) -> list[IGMedia]:
        # A job asks for this list once per post: fetch it once per client.
        if self._own_media is not None and self._own_media[0] >= limit:
            return self._own_media[1][:limit]
        data = self._get(
            f"{self.ig_user_id}/media",
            fields="id,caption,like_count,comments_count,timestamp,permalink,media_type",
            limit=limit,
        )
        media = [self._media(m) for m in data.get("data", [])]
        self._own_media = (limit, media)
        return media

    def post_stats(self, url: str) -> PostStats | None:
        code = instagram_shortcode(url)
        if not code:
            return None
        media = next((m for m in self.own_media() if code in m.permalink), None)
        if media is None:
            return None
        stats = PostStats(likes=media.like_count, comments=media.comments_count)
        try:
            insights = self._get(f"{media.id}/insights", metric="reach,saved,shares,views")
        except ConnectorError:
            return stats
        for row in insights.get("data", []):
            value = row.get("total_value", {}).get("value")
            if value is None:
                value = (row.get("values") or [{}])[0].get("value", 0)
            name = row.get("name")
            if name in {"views", "reach"}:
                stats.views = max(stats.views, to_int(value))
            elif name == "saved":
                stats.saves = to_int(value)
            elif name == "shares":
                stats.shares = to_int(value)
        return stats


def linkedin_post_urn(url: str) -> str | None:
    m = re.search(r"(urn:li:(?:share|ugcPost):\d+)", unquote(url))
    return m.group(1) if m else None


class LinkedInClient:
    """Own company-page analytics only (Community Management API, needs approval)."""

    name = "linkedin"

    def __init__(self, token: str | None, org_id: str | None, version: str) -> None:
        self.token, self.org_id, self.version = token, org_id, version

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.token}",
            "LinkedIn-Version": self.version,
            "X-Restli-Protocol-Version": "2.0.0",
        }

    def own_posts(self, limit: int = 50) -> list[dict]:
        """Latest posts of the company page: [{url, text, format, published_at}]."""
        if not (self.token and self.org_id):
            raise NotConfigured("LINKEDIN_ACCESS_TOKEN and LINKEDIN_ORG_ID are not set")
        data = http_get(
            "https://api.linkedin.com/rest/posts",
            params={
                "q": "author", "author": f"urn:li:organization:{self.org_id}",
                "count": min(limit, 100), "sortBy": "LAST_MODIFIED",
            },
            headers=self._headers(),
        ).json()
        out = []
        for item in data.get("elements") or []:
            urn = str(item.get("id") or "")
            if not linkedin_post_urn(urn) or item.get("lifecycleState", "PUBLISHED") != "PUBLISHED":
                continue
            millis = item.get("publishedAt") or item.get("createdAt")
            when = None
            if isinstance(millis, int | float) and millis > 0:
                when = datetime.fromtimestamp(millis / 1000, tz=UTC).replace(tzinfo=None)
            content = item.get("content") or {}
            out.append({
                "url": f"https://www.linkedin.com/feed/update/{urn}/",
                "text": str(item.get("commentary") or "")[:3000],
                "format": "carousel" if "multiImage" in content else "text_post",
                "published_at": when,
            })
        return out

    def post_stats(self, url: str) -> PostStats | None:
        if not (self.token and self.org_id):
            raise NotConfigured("LINKEDIN_ACCESS_TOKEN and LINKEDIN_ORG_ID are not set")
        urn = linkedin_post_urn(url)
        if not urn:
            return None  # activity URLs cannot be mapped; use manual entry
        kind = "shares" if ":share:" in urn else "ugcPosts"
        data = http_get(
            "https://api.linkedin.com/rest/organizationalEntityShareStatistics",
            params={
                "q": "organizationalEntity",
                "organizationalEntity": f"urn:li:organization:{self.org_id}",
                kind: f"List({urn})",
            },
            headers=self._headers(),
        ).json()
        elements = data.get("elements") or []
        if not elements:
            return None
        s = elements[0].get("totalShareStatistics", {})
        return PostStats(
            views=to_int(s.get("impressionCount")),
            likes=to_int(s.get("likeCount")),
            comments=to_int(s.get("commentCount")),
            shares=to_int(s.get("shareCount")),
            clicks=to_int(s.get("clickCount")),
        )


class WebSearchClient:
    """Tavily (preferred) or Serper. Both have free monthly tiers."""

    name = "web_search"

    def __init__(self, tavily_key: str | None, serper_key: str | None) -> None:
        self.tavily_key, self.serper_key = tavily_key, serper_key

    @property
    def configured(self) -> bool:
        return bool(self.tavily_key or self.serper_key)

    def search(self, query: str, limit: int = 8) -> list[SearchResult]:
        if self.tavily_key:
            data = http_request(
                "POST",
                "https://api.tavily.com/search",
                headers={"Authorization": f"Bearer {self.tavily_key}"},
                json={"query": query, "max_results": limit, "search_depth": "basic"},
            ).json()
            return [
                SearchResult(r.get("title", ""), r.get("url", ""), r.get("content", "")[:500])
                for r in data.get("results", [])
                if r.get("url")
            ]
        if self.serper_key:
            data = http_request(
                "POST",
                "https://google.serper.dev/search",
                headers={"X-API-KEY": self.serper_key},
                json={"q": query, "num": limit},
            ).json()
            return [
                SearchResult(r.get("title", ""), r.get("link", ""), r.get("snippet", ""))
                for r in data.get("organic", [])
                if r.get("link")
            ]
        raise NotConfigured("TAVILY_API_KEY or SERPER_API_KEY is not set")
