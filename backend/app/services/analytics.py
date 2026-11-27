"""Analytics: record manual publishing, collect post metrics, label outcomes, dashboard."""

from __future__ import annotations

import csv
import io
import logging
import statistics
from collections import defaultdict
from datetime import timedelta
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.base import ConnectorError, PostStats
from app.connectors.hub import Hub
from app.models import Action, Competitor, Idea, Outcome, PostMetric
from app.services.common import now

log = logging.getLogger(__name__)

WORKED = 1.3
FLOP = 0.7
MIN_BASELINE = 3
MIN_AGE_HOURS = 48

PLATFORM_HOSTS = {
    "youtube": ("youtube.com", "youtu.be"),
    "instagram": ("instagram.com",),
    "linkedin": ("linkedin.com",),
}


def validate_post_url(platform: str, url: str) -> str:
    url = (url or "").strip()
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ValueError("Paste the full post URL (https://...)")
    host = parts.netloc.lower().split(":")[0]
    if not any(host == h or host.endswith("." + h) for h in PLATFORM_HOSTS[platform]):
        raise ValueError(f"That does not look like a {platform} URL")
    return url


def record_publish(db: Session, action: Action, url: str, published_at=None) -> Action:
    action.published_url = validate_post_url(action.platform, url)
    action.published_at = published_at or now()
    action.status = "published"
    idea = db.get(Idea, action.idea_id)
    if idea:
        idea.status = "published"
    db.flush()
    return action


def add_metric(db: Session, action: Action, stats: PostStats | dict, source: str = "manual") -> PostMetric:
    data = stats if isinstance(stats, dict) else stats.__dict__
    metric = PostMetric(
        action_id=action.id, source=source,
        **{k: max(0, int(data.get(k) or 0)) for k in
           ("views", "likes", "comments", "shares", "saves", "clicks")},
    )
    db.add(metric)
    db.flush()
    return metric


def _fetch_stats(hub: Hub, action: Action) -> PostStats | None:
    client = {"youtube": hub.youtube, "instagram": hub.instagram, "linkedin": hub.linkedin}[action.platform]
    fn = getattr(client, "video_stats", None) or client.post_stats
    return fn(action.published_url)


def refresh_metrics(db: Session, workspace_id: int, hub: Hub, max_age_days: int = 60) -> dict:
    actions = db.scalars(
        select(Action).where(
            Action.workspace_id == workspace_id, Action.status == "published",
            Action.published_at >= now() - timedelta(days=max_age_days),
        )
    ).all()
    updated, skipped, errors = 0, 0, []
    # Fetch everything first, then write: no database write is open while we wait on the network.
    fetched = []
    for action in actions:
        try:
            stats = _fetch_stats(hub, action)
        except ConnectorError as exc:  # includes NotConfigured -> manual entry needed
            skipped += 1
            errors.append(f"{action.platform}#{action.id}: {exc}")
            continue
        if stats is None:
            skipped += 1
            continue
        fetched.append((action, stats))
    for action, stats in fetched:
        add_metric(db, action, stats, source="api")
        updated += 1
    return {"checked": len(actions), "updated": updated, "skipped": skipped, "errors": errors[:20]}


CSV_COLUMNS = ("url", "views", "likes", "comments", "shares", "saves", "clicks")


def import_csv(db: Session, workspace_id: int, content: str) -> dict:
    """CSV with header url,views,likes,comments,shares,saves,clicks (url = published URL)."""
    reader = csv.DictReader(io.StringIO(content))
    if not reader.fieldnames or "url" not in [f.strip().lower() for f in reader.fieldnames]:
        raise ValueError("CSV needs a 'url' column plus any of views, likes, comments, shares, saves, clicks")
    by_url = {
        a.published_url.rstrip("/"): a for a in db.scalars(
            select(Action).where(Action.workspace_id == workspace_id, Action.status == "published")
        )
    }
    imported, unmatched, skipped_rows, bad_cells = 0, [], [], []
    for line_no, raw in enumerate(reader, start=2):  # line 1 is the header
        # DictReader puts extra cells (e.g. an unquoted 1,234) in a list under the key None.
        extra = raw.get(None)
        row = {
            k.strip().lower(): (v if isinstance(v, str) else "").strip()
            for k, v in raw.items() if isinstance(k, str)
        }
        if not any(row.values()) and not extra:
            continue  # blank line
        if extra:
            skipped_rows.append({
                "line": line_no, "url": row.get("url", ""),
                "reason": "This row has more cells than the header. A number like 1,234 "
                          "probably needs quotes or no comma (1234).",
            })
            continue
        action = by_url.get(row.get("url", "").rstrip("/"))
        if not action:
            unmatched.append(row.get("url", ""))
            continue
        stats = {}
        for k in CSV_COLUMNS[1:]:
            cell = row.get(k, "")
            value = _parse_count(cell)
            if value is None:
                bad_cells.append({"line": line_no, "column": k, "value": cell[:40]})
                value = 0
            stats[k] = value
        add_metric(db, action, stats, source="csv")
        imported += 1
    return {"imported": imported, "unmatched": unmatched[:50],
            "skipped_rows": skipped_rows[:50], "unreadable_cells": bad_cells[:50]}


def _parse_count(cell: str) -> int | None:
    """'1234', '1,234', '1 234', '12.0' -> int; '' -> 0; anything else -> None."""
    text = (cell or "").replace(",", "").replace(" ", "").replace(" ", "").strip()
    if not text:
        return 0
    try:
        return max(0, int(float(text)))
    except (ValueError, OverflowError):
        return None


def latest_metric(db: Session, action_id: int) -> PostMetric | None:
    return db.scalar(
        select(PostMetric).where(PostMetric.action_id == action_id)
        .order_by(PostMetric.captured_at.desc(), PostMetric.id.desc()).limit(1)
    )


def engagement(m: PostMetric) -> int:
    return m.likes + 2 * m.comments + 3 * m.shares + 2 * m.saves + m.clicks


def compute_outcomes(db: Session, workspace_id: int) -> dict:
    """Label each published post worked / average / flop against the platform's own median."""
    actions = db.scalars(
        select(Action).where(Action.workspace_id == workspace_id, Action.status == "published")
    ).all()
    latest: dict[int, PostMetric] = {}
    for a in actions:
        m = latest_metric(db, a.id)
        if m:
            latest[a.id] = m
    by_platform: dict[str, list[Action]] = defaultdict(list)
    for a in actions:
        if a.id in latest:
            by_platform[a.platform].append(a)

    labelled = 0
    waiting = 0
    for _platform, group in by_platform.items():
        if len(group) < MIN_BASELINE:
            waiting += len(group)
            continue
        med_views = statistics.median(latest[a.id].views for a in group) or 1
        med_eng = statistics.median(engagement(latest[a.id]) for a in group) or 1
        for a in group:
            age_h = (now() - a.published_at).total_seconds() / 3600 if a.published_at else 0
            if age_h < MIN_AGE_HOURS:
                waiting += 1
                continue
            m = latest[a.id]
            ratio = 0.6 * (m.views / med_views) + 0.4 * (engagement(m) / med_eng)
            label = "worked" if ratio >= WORKED else ("flop" if ratio <= FLOP else "average")
            out = db.scalar(select(Outcome).where(Outcome.action_id == a.id))
            if out is None:
                out = Outcome(action_id=a.id, workspace_id=workspace_id, label=label, ratio=0)
                db.add(out)
            out.label, out.ratio, out.baseline_size, out.computed_at = label, round(ratio, 3), len(group), now()
            labelled += 1
    db.flush()
    return {"labelled": labelled, "waiting_for_data": waiting}


# --------------------------------------------------------------------------- dashboard


def _week(dt) -> str:
    start = (dt - timedelta(days=dt.weekday())).date()
    return start.isoformat()


def overview(db: Session, workspace_id: int) -> dict:
    actions = db.scalars(select(Action).where(Action.workspace_id == workspace_id)).all()
    published = [a for a in actions if a.status == "published"]
    ideas = {i.id: i for i in db.scalars(
        select(Idea).where(Idea.id.in_([a.idea_id for a in actions] or [0]))
    )}
    outcomes = {o.action_id: o for o in db.scalars(
        select(Outcome).where(Outcome.workspace_id == workspace_id)
    )}
    metrics = {a.id: latest_metric(db, a.id) for a in published}

    totals = {"views": 0, "likes": 0, "comments": 0, "shares": 0, "saves": 0, "clicks": 0}
    for m in metrics.values():
        if m:
            for k in totals:
                totals[k] += getattr(m, k)

    def group(key_fn) -> list[dict]:
        acc: dict[str, dict] = defaultdict(lambda: {"posts": 0, "views": 0, "engagement": 0,
                                                    "worked": 0, "flop": 0, "ratio_sum": 0.0, "rated": 0})
        for a in published:
            g = acc[key_fn(a)]
            g["posts"] += 1
            m = metrics.get(a.id)
            if m:
                g["views"] += m.views
                g["engagement"] += engagement(m)
            o = outcomes.get(a.id)
            if o:
                g["rated"] += 1
                g["ratio_sum"] += o.ratio
                if o.label in ("worked", "flop"):
                    g[o.label] += 1
        out = []
        for k, g in sorted(acc.items()):
            rated = g.pop("rated")
            ratio_sum = g.pop("ratio_sum")
            out.append({"key": k, **g, "avg_ratio": round(ratio_sum / rated, 2) if rated else None})
        return out

    weekly: dict[str, dict] = defaultdict(lambda: {"posts": 0, "views": 0, "engagement": 0})
    for a in published:
        if not a.published_at:
            continue
        w = weekly[_week(a.published_at)]
        w["posts"] += 1
        m = metrics.get(a.id)
        if m:
            w["views"] += m.views
            w["engagement"] += engagement(m)

    rows = []
    for a in published:
        m = metrics.get(a.id)
        o = outcomes.get(a.id)
        rows.append({
            "action_id": a.id, "title": ideas[a.idea_id].title if a.idea_id in ideas else "",
            "platform": a.platform, "format": a.format, "url": a.published_url,
            # Stored as naive UTC: mark it so browsers do not read it as local time.
            "published_at": a.published_at.isoformat() + "Z" if a.published_at else None,
            "views": m.views if m else 0, "engagement": engagement(m) if m else 0,
            "label": o.label if o else None, "ratio": o.ratio if o else None,
        })
    rated = sorted([r for r in rows if r["ratio"] is not None], key=lambda r: -r["ratio"])

    status_counts: dict[str, int] = defaultdict(int)
    for a in actions:
        status_counts[a.status] += 1
    idea_counts: dict[str, int] = defaultdict(int)
    for status, in db.execute(select(Idea.status).where(Idea.workspace_id == workspace_id)):
        idea_counts[status] += 1
    label_counts: dict[str, int] = defaultdict(int)
    for o in outcomes.values():
        label_counts[o.label] += 1

    return {
        "totals": {**totals, "published": len(published), "engagement": sum(
            engagement(m) for m in metrics.values() if m)},
        "actions": dict(status_counts),
        "ideas": dict(idea_counts),
        "outcomes": dict(label_counts),
        "by_platform": group(lambda a: a.platform),
        "by_format": group(lambda a: f"{a.platform}:{a.format}"),
        "by_source": group(lambda a: ideas[a.idea_id].source if a.idea_id in ideas else "unknown"),
        "weekly": [{"week": k, **v} for k, v in sorted(weekly.items())][-26:],
        "top_posts": rated[:5],
        "bottom_posts": list(reversed(rated[-5:])) if len(rated) > 5 else [],
        "posts": sorted(rows, key=lambda r: r["published_at"] or "", reverse=True)[:100],
    }


def competitor_overview(db: Session, workspace_id: int) -> list[dict]:
    from app.services.competitors import growth_summary

    comps = db.scalars(
        select(Competitor).where(Competitor.workspace_id == workspace_id, Competitor.status == "active")
    ).all()
    return [{"id": c.id, "name": c.name, "tier": c.tier, "growth": growth_summary(db, c)} for c in comps]
