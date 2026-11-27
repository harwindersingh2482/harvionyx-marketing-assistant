"""YouTube Data API v3 (REST). Free quota: 10,000 units/day. search.list costs 100 units."""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

from app.connectors.base import (
    ChannelInfo,
    NotConfigured,
    PostStats,
    VideoInfo,
    http_get,
    parse_dt,
    to_int,
)

API = "https://www.googleapis.com/youtube/v3"


def parse_iso8601_duration(value: str) -> int:
    match = re.fullmatch(
        r"P(?:(?P<days>\d+)D)?T?(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?",
        value or "",
    )
    if not match:
        return 0
    p = {k: int(v or 0) for k, v in match.groupdict().items()}
    return p["days"] * 86400 + p["hours"] * 3600 + p["minutes"] * 60 + p["seconds"]


def extract_video_id(url: str) -> str | None:
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    if host.endswith("youtu.be"):
        vid = parsed.path.strip("/").split("/")[0]
        return vid or None
    if "youtube.com" in host:
        if parsed.path == "/watch":
            return (parse_qs(parsed.query).get("v") or [None])[0]
        m = re.match(r"^/(shorts|live|embed)/([A-Za-z0-9_-]{6,})", parsed.path)
        if m:
            return m.group(2)
    return None


class YouTubeClient:
    name = "youtube"

    def __init__(self, api_key: str | None) -> None:
        self.api_key = api_key

    def _get(self, path: str, **params) -> dict:
        if not self.api_key:
            raise NotConfigured("YOUTUBE_API_KEY is not set")
        return http_get(f"{API}/{path}", params={**params, "key": self.api_key}).json()

    # ---- channels
    def _channel(self, item: dict) -> ChannelInfo:
        sn, st = item.get("snippet", {}), item.get("statistics", {})
        return ChannelInfo(
            channel_id=item["id"],
            title=sn.get("title", ""),
            handle=sn.get("customUrl", ""),
            description=sn.get("description", "")[:1000],
            subscribers=to_int(st.get("subscriberCount")),
            video_count=to_int(st.get("videoCount")),
            view_count=to_int(st.get("viewCount")),
            uploads_playlist=item.get("contentDetails", {})
            .get("relatedPlaylists", {})
            .get("uploads", ""),
        )

    def channels_by_ids(self, ids: list[str]) -> list[ChannelInfo]:
        if not ids:
            return []
        data = self._get(
            "channels", part="snippet,statistics,contentDetails", id=",".join(ids[:50])
        )
        return [self._channel(i) for i in data.get("items", [])]

    def channel_by_handle(self, handle: str) -> ChannelInfo | None:
        handle = handle.strip()
        if handle.startswith("UC") and len(handle) >= 20:
            found = self.channels_by_ids([handle])
            return found[0] if found else None
        data = self._get(
            "channels", part="snippet,statistics,contentDetails", forHandle=handle.lstrip("@")
        )
        items = data.get("items", [])
        return self._channel(items[0]) if items else None

    def search_channels(self, query: str, limit: int = 10) -> list[ChannelInfo]:
        data = self._get(
            "search", part="snippet", type="channel", q=query, maxResults=min(limit, 50)
        )
        ids = [i["snippet"]["channelId"] for i in data.get("items", []) if i.get("snippet")]
        return self.channels_by_ids(ids)

    # ---- videos
    def _video(self, item: dict) -> VideoInfo:
        sn, st = item.get("snippet", {}), item.get("statistics", {})
        return VideoInfo(
            video_id=item["id"],
            title=sn.get("title", ""),
            channel_title=sn.get("channelTitle", ""),
            channel_id=sn.get("channelId", ""),
            description=sn.get("description", "")[:800],
            published_at=parse_dt(sn.get("publishedAt")),
            views=to_int(st.get("viewCount")),
            likes=to_int(st.get("likeCount")),
            comments=to_int(st.get("commentCount")),
            duration_seconds=parse_iso8601_duration(
                item.get("contentDetails", {}).get("duration", "")
            ),
        )

    def videos(self, ids: list[str]) -> list[VideoInfo]:
        if not ids:
            return []
        data = self._get("videos", part="snippet,statistics,contentDetails", id=",".join(ids[:50]))
        return [self._video(i) for i in data.get("items", [])]

    def recent_videos(self, uploads_playlist: str, limit: int = 20) -> list[VideoInfo]:
        if not uploads_playlist:
            return []
        data = self._get(
            "playlistItems", part="contentDetails", playlistId=uploads_playlist,
            maxResults=min(limit, 50),
        )
        ids = [
            i["contentDetails"]["videoId"]
            for i in data.get("items", [])
            if i.get("contentDetails", {}).get("videoId")
        ]
        return self.videos(ids)

    def trending(self, region: str, limit: int = 25) -> list[VideoInfo]:
        region = "US" if region.upper() == "GLOBAL" else region.upper()
        data = self._get(
            "videos", part="snippet,statistics,contentDetails", chart="mostPopular",
            regionCode=region, maxResults=min(limit, 50),
        )
        return [self._video(i) for i in data.get("items", [])]

    def video_stats(self, url: str) -> PostStats | None:
        vid = extract_video_id(url)
        if not vid:
            return None
        found = self.videos([vid])
        if not found:
            return None
        v = found[0]
        return PostStats(views=v.views, likes=v.likes, comments=v.comments)
