"""Bring in the owner's own posts automatically (YouTube channel, Instagram account, LinkedIn page).

Each post found becomes a published Action (with a small Idea and Brief behind it), so it shows up
in Analytics and feeds the learning loop exactly like a post whose link was pasted by hand.
Posts already known (by video id / Instagram shortcode / LinkedIn post id) are never added twice.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.base import ConnectorError, NotConfigured, PostStats
from app.connectors.hub import Hub
from app.connectors.social import instagram_shortcode, linkedin_post_urn
from app.connectors.youtube import extract_video_id
from app.models import Action, Brief, Idea
from app.services.analytics import add_metric
from app.services.common import get_profile, now

log = logging.getLogger(__name__)

SOURCE = "own_post"
PLATFORMS = ("youtube", "instagram", "linkedin")
PLATFORM_NAMES = {"youtube": "YouTube", "instagram": "Instagram", "linkedin": "LinkedIn"}
PER_PLATFORM = 50
SHORT_MAX_SECONDS = 60


@dataclass
class OwnPost:
    platform: str
    url: str
    title: str
    text: str = ""
    format: str = ""
    published_at: datetime | None = None
    stats: PostStats | None = None


def post_key(platform: str, url: str) -> str:
    """Same post, same key, whatever shape of link it was saved with."""
    url = (url or "").strip()
    found = None
    if platform == "youtube":
        found = extract_video_id(url)
    elif platform == "instagram":
        found = instagram_shortcode(url)
    elif platform == "linkedin":
        found = linkedin_post_urn(url)
    return f"{platform}:{found or url.rstrip('/').lower()}"


def _first_line(text: str, fallback: str) -> str:
    for line in (text or "").splitlines():
        line = line.strip()
        if line:
            return line[:140]
    return fallback


def _youtube(hub: Hub, channel: str) -> list[OwnPost] | None:
    if not channel.strip():
        return None
    info = hub.youtube.channel_by_handle(channel)
    if info is None:
        raise ConnectorError(f"YouTube channel '{channel}' was not found. Check the name in Settings.")
    out = []
    for v in hub.youtube.recent_videos(info.uploads_playlist, limit=PER_PLATFORM):
        out.append(OwnPost(
            platform="youtube", url=v.url, title=v.title or "YouTube video", text=v.description,
            format="short" if 0 < v.duration_seconds <= SHORT_MAX_SECONDS else "long_video",
            published_at=v.published_at,
            stats=PostStats(views=v.views, likes=v.likes, comments=v.comments),
        ))
    return out


def _instagram(hub: Hub) -> list[OwnPost] | None:
    fetch = getattr(hub.instagram, "own_media", None)
    if fetch is None:
        return None
    out = []
    for m in fetch(limit=PER_PLATFORM):
        if not m.permalink:
            continue
        out.append(OwnPost(
            platform="instagram", url=m.permalink, title=_first_line(m.caption, "Instagram post"),
            text=m.caption, format="reel" if m.media_type == "VIDEO" else "carousel",
            published_at=m.timestamp,
            stats=PostStats(views=m.views, likes=m.like_count, comments=m.comments_count),
        ))
    return out


def _linkedin(hub: Hub) -> list[OwnPost] | None:
    fetch = getattr(hub.linkedin, "own_posts", None)
    if fetch is None:
        return None
    return [
        OwnPost(platform="linkedin", url=p["url"],
                title=_first_line(p.get("text", ""), "LinkedIn post"), text=p.get("text", ""),
                format=p.get("format") or "text_post", published_at=p.get("published_at"))
        for p in fetch(limit=PER_PLATFORM) if p.get("url")
    ]


def fetch_own_posts(hub: Hub, platform: str, channel: str = "") -> list[OwnPost] | None:
    """Posts for one platform, or None when that platform cannot be read here (nothing to do)."""
    if platform == "youtube":
        return _youtube(hub, channel)
    if platform == "instagram":
        return _instagram(hub)
    return _linkedin(hub)


def _store(db: Session, workspace_id: int, post: OwnPost) -> Action:
    published = post.published_at or now()
    stats = post.stats or PostStats()
    idea = Idea(
        workspace_id=workspace_id, title=post.title[:500], description=(post.text or "")[:4000],
        source=SOURCE, source_url=post.url[:500], author="You", status="published",
        published_at=published, target_platforms=[post.platform],
        views=stats.views, likes=stats.likes, comments=stats.comments,
    )
    db.add(idea)
    db.flush()
    brief = Brief(
        workspace_id=workspace_id, idea_id=idea.id, platform=post.platform, format=post.format,
        title=post.title[:300], body=post.text or "", generated_by="import",
    )
    db.add(brief)
    db.flush()
    action = Action(
        workspace_id=workspace_id, idea_id=idea.id, brief_id=brief.id, platform=post.platform,
        format=post.format, status="published", published_url=post.url[:800],
        published_at=published, notes="Brought in automatically from your account.",
    )
    db.add(action)
    db.flush()
    if post.stats is not None:
        add_metric(db, action, post.stats, source="api")
    return action


def import_own_posts(db: Session, workspace_id: int, hub: Hub) -> dict:
    """Add every own post not seen before. Never raises for a platform that is not set up."""
    profile = get_profile(db, workspace_id)
    wanted = [p for p in PLATFORMS if p in (profile.platforms or PLATFORMS)]
    # Network first, database after: no write is open while we wait on the platforms.
    fetched: dict[str, list[OwnPost]] = {}
    not_connected: list[str] = []
    errors: list[str] = []
    for platform in wanted:
        try:
            posts = fetch_own_posts(hub, platform, profile.own_youtube_channel or "")
        except NotConfigured:
            not_connected.append(platform)
            continue
        except ConnectorError as exc:
            log.warning("own posts: %s could not be read: %s", platform, exc)
            errors.append(f"{PLATFORM_NAMES[platform]}: {exc}"[:300])
            continue
        if posts is None:
            if not hub.demo:
                not_connected.append(platform)
            continue
        fetched[platform] = posts

    known = {
        post_key(platform, url)
        for platform, url in db.execute(
            select(Action.platform, Action.published_url).where(
                Action.workspace_id == workspace_id, Action.published_url != "")
        )
    }
    imported: dict[str, int] = {}
    found = 0
    for platform, posts in fetched.items():
        found += len(posts)
        for post in posts:
            key = post_key(platform, post.url)
            if key in known:
                continue
            known.add(key)
            _store(db, workspace_id, post)
            imported[platform] = imported.get(platform, 0) + 1
    db.flush()
    return {
        "found": found, "imported": sum(imported.values()), "by_platform": imported,
        "connected": sorted(fetched), "not_connected": not_connected, "errors": errors[:10],
    }
