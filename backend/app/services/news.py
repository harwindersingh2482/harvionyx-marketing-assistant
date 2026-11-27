"""Niche news collection: Google News RSS per brand keyword + custom RSS feeds."""

from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.base import ConnectorError, NewsItem
from app.connectors.hub import Hub
from app.models import Idea
from app.services.common import get_profile, normalize_key, now, profile_keywords
from app.services.trends import rule_safety

log = logging.getLogger(__name__)

MAX_PER_RUN = 40
MAX_AGE_DAYS = 7


def _fetch(label: str, fn, errors: list[str], *args, **kwargs) -> list[NewsItem]:
    """One source failing (bad network, odd response) must not lose the other sources."""
    try:
        return list(fn(*args, **kwargs))
    except ConnectorError as exc:
        errors.append(f"{label}: {exc}")
    except Exception as exc:
        log.exception("news source %s failed", label)
        errors.append(f"{label}: unexpected error ({type(exc).__name__})")
    return []


def collect_news(db: Session, workspace_id: int, hub: Hub) -> dict:
    profile = get_profile(db, workspace_id)
    countries = [c for c in (profile.target_countries or []) if c.upper() != "GLOBAL"]
    country = countries[0] if countries else "GLOBAL"

    items: list[NewsItem] = []
    errors: list[str] = []
    for kw in profile_keywords(profile)[:6]:
        items += _fetch(f"news:{kw}", hub.feeds.google_news_search, errors, kw, country, limit=10)
    for feed in (profile.rss_feeds or [])[:15]:
        items += _fetch(f"rss:{feed}", hub.feeds.rss, errors, feed, limit=10)

    cutoff = now() - timedelta(days=MAX_AGE_DAYS)
    existing_urls = set(
        db.scalars(select(Idea.source_url).where(Idea.workspace_id == workspace_id)).all()
    )
    seen_titles: set[str] = {
        normalize_key(t) for t in db.scalars(
            select(Idea.title).where(
                Idea.workspace_id == workspace_id, Idea.created_at >= now() - timedelta(days=30)
            )
        )
    }
    created = blocked = 0
    for item in items:
        title_key = normalize_key(item.title)
        if item.url in existing_urls or title_key in seen_titles:
            continue
        if item.published_at and item.published_at < cutoff:
            continue
        seen_titles.add(title_key)
        existing_urls.add(item.url)
        # Same brand-safety rules as world trends, plus the owner's "Topics to avoid".
        safe, _reason = rule_safety(f"{item.title} {item.summary}", profile.avoid_topics)
        if not safe:
            blocked += 1
            continue
        db.add(
            Idea(
                workspace_id=workspace_id,
                title=item.title[:500],
                description=item.summary,
                source="news",
                source_url=item.url,
                author=item.source[:200],
                published_at=item.published_at,
            )
        )
        created += 1
        if created >= MAX_PER_RUN:
            break
    db.flush()
    return {"fetched": len(items), "created": created, "blocked": blocked, "errors": errors}
