"""Brand profile, world trends and competitors."""

from __future__ import annotations

import re
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from app.api.deps import Ctx, feature, get_ctx, not_found
from app.api.serialize import to_dict
from app.connectors.hub import get_hub
from app.models import Competitor, CompetitorPost, CompetitorSnapshot, Trend
from app.services.common import DEFAULT_WEIGHTS, PLATFORMS, get_profile, now
from app.services.competitors import add_manual_competitor, growth_summary
from app.services.plans import limit

router = APIRouter(tags=["research"])
COUNTRY_RE = re.compile(r"^[A-Z]{2}$")


# --------------------------------------------------------------------------- profile


class ProfileIn(BaseModel):
    brand_name: str | None = Field(default=None, max_length=120)
    niche: str | None = Field(default=None, max_length=255)
    offerings: str | None = Field(default=None, max_length=4000)
    audience: str | None = Field(default=None, max_length=4000)
    keywords: list[str] | None = None
    target_countries: list[str] | None = None
    tone: str | None = Field(default=None, max_length=255)
    avoid_topics: list[str] | None = None
    platforms: list[str] | None = None
    rss_feeds: list[str] | None = None
    website_url: str | None = Field(default=None, max_length=255)
    own_youtube_channel: str | None = Field(default=None, max_length=120)
    own_instagram_username: str | None = Field(default=None, max_length=120)
    scoring_weights: dict[str, float] | None = None

    @field_validator("target_countries")
    @classmethod
    def _countries(cls, v):
        if v is None:
            return v
        out = []
        for c in v:
            c = c.strip().upper()
            if c != "GLOBAL" and not COUNTRY_RE.match(c):
                raise ValueError(f"'{c}' is not GLOBAL or a 2-letter country code")
            if c not in out:
                out.append(c)
        return out or ["GLOBAL"]

    @field_validator("platforms")
    @classmethod
    def _platforms(cls, v):
        if v is None:
            return v
        bad = [p for p in v if p not in PLATFORMS]
        if bad:
            raise ValueError(f"unknown platforms {bad}; use {list(PLATFORMS)}")
        return list(dict.fromkeys(v)) or list(PLATFORMS)

    @field_validator("rss_feeds")
    @classmethod
    def _feeds(cls, v):
        if v is None:
            return v
        for f in v:
            if not f.startswith(("http://", "https://")):
                raise ValueError(f"feed '{f}' must be an http(s) URL")
        return v[:30]

    @field_validator("scoring_weights")
    @classmethod
    def _weights(cls, v):
        if v is None:
            return v
        bad = [k for k in v if k not in DEFAULT_WEIGHTS]
        if bad:
            raise ValueError(f"unknown weights {bad}")
        if any(x < 0 for x in v.values()):
            raise ValueError("weights must be >= 0")
        return v

    @field_validator("keywords", "avoid_topics")
    @classmethod
    def _list(cls, v):
        if v is None:
            return v
        return [s.strip()[:100] for s in v if s.strip()][:40]


@router.get("/profile")
def get_brand_profile(ctx: Ctx = Depends(get_ctx)) -> dict:
    p = get_profile(ctx.db, ctx.ws)
    ctx.db.commit()
    return to_dict(p, default_weights=DEFAULT_WEIGHTS)


@router.put("/profile")
def update_brand_profile(body: ProfileIn, ctx: Ctx = Depends(get_ctx)) -> dict:
    p = get_profile(ctx.db, ctx.ws)
    data = body.model_dump(exclude_none=True)
    countries = [c for c in data.get("target_countries", []) if c != "GLOBAL"]
    if len(countries) > limit(ctx.db, ctx.workspace, "countries", 15):
        raise HTTPException(422, "Too many countries for your plan")
    for k, v in data.items():
        setattr(p, k, v)
    ctx.db.commit()
    return to_dict(p, default_weights=DEFAULT_WEIGHTS)


# --------------------------------------------------------------------------- trends


@router.get("/trends")
def list_trends(
    ctx: Ctx = Depends(feature("trends")),
    hours: int = Query(72, ge=1, le=24 * 30),
    safe: bool | None = None,
    limit_: int = Query(100, alias="limit", ge=1, le=500),
) -> list[dict]:
    q = select(Trend).where(Trend.workspace_id == ctx.ws, Trend.last_seen >= now() - timedelta(hours=hours))
    if safe is not None:
        q = q.where(Trend.is_safe.is_(safe))
    rows = ctx.db.scalars(q.order_by(Trend.strength.desc()).limit(limit_)).all()
    return [to_dict(t) for t in rows]


class TrendPatch(BaseModel):
    is_safe: bool


@router.patch("/trends/{trend_id}")
def patch_trend(trend_id: int, body: TrendPatch, ctx: Ctx = Depends(feature("trends"))) -> dict:
    t = ctx.db.get(Trend, trend_id)
    if not t or t.workspace_id != ctx.ws:
        raise not_found("Trend")
    t.is_safe = body.is_safe
    t.safety_reason = "Marked by you" if body.is_safe else "Blocked by you"
    if body.is_safe:
        t.fused = False  # allow fusion on next run
    ctx.db.commit()
    return to_dict(t)


# --------------------------------------------------------------------------- competitors


def _competitor_out(ctx: Ctx, c: Competitor) -> dict:
    posts = ctx.db.scalar(select(func.count(CompetitorPost.id)).where(CompetitorPost.competitor_id == c.id))
    breakouts = ctx.db.scalar(select(func.count(CompetitorPost.id)).where(
        CompetitorPost.competitor_id == c.id, CompetitorPost.is_breakout.is_(True)))
    return to_dict(c, growth=growth_summary(ctx.db, c), posts=posts or 0, breakouts=breakouts or 0)


@router.get("/competitors")
def list_competitors(ctx: Ctx = Depends(feature("competitors")), status: str = "active") -> list[dict]:
    q = select(Competitor).where(Competitor.workspace_id == ctx.ws)
    if status != "all":
        q = q.where(Competitor.status == status)
    rows = ctx.db.scalars(q.order_by(Competitor.tier, Competitor.name)).all()
    return [_competitor_out(ctx, c) for c in rows]


class CompetitorIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    website: str = Field(default="", max_length=255)
    youtube: str = Field(default="", max_length=200)
    instagram: str = Field(default="", max_length=200)
    linkedin_url: str = Field(default="", max_length=255)
    tier: str = "direct"


@router.post("/competitors", status_code=201)
def create_competitor(body: CompetitorIn, ctx: Ctx = Depends(feature("competitors"))) -> dict:
    count = ctx.db.scalar(select(func.count(Competitor.id)).where(
        Competitor.workspace_id == ctx.ws, Competitor.status == "active")) or 0
    if count >= limit(ctx.db, ctx.workspace, "competitors", 50):
        raise HTTPException(422, "Competitor limit reached for your plan")
    comp = add_manual_competitor(ctx.db, ctx.ws, get_hub(), **body.model_dump())
    ctx.db.commit()
    return _competitor_out(ctx, comp)


class CompetitorPatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    tier: str | None = None
    status: str | None = None
    website: str | None = None
    youtube_channel_id: str | None = None
    youtube_handle: str | None = None
    instagram_username: str | None = None
    linkedin_url: str | None = None

    @field_validator("tier")
    @classmethod
    def _tier(cls, v):
        if v is not None and v not in {"direct", "big", "inspiration"}:
            raise ValueError("tier must be direct, big or inspiration")
        return v

    @field_validator("status")
    @classmethod
    def _status(cls, v):
        if v is not None and v not in {"active", "ignored"}:
            raise ValueError("status must be active or ignored")
        return v


def _own_competitor(ctx: Ctx, cid: int) -> Competitor:
    c = ctx.db.get(Competitor, cid)
    if not c or c.workspace_id != ctx.ws:
        raise not_found("Competitor")
    return c


@router.patch("/competitors/{cid}")
def patch_competitor(cid: int, body: CompetitorPatch, ctx: Ctx = Depends(feature("competitors"))) -> dict:
    c = _own_competitor(ctx, cid)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(c, k, v)
    ctx.db.commit()
    return _competitor_out(ctx, c)


@router.delete("/competitors/{cid}", status_code=204)
def ignore_competitor(cid: int, ctx: Ctx = Depends(feature("competitors"))) -> None:
    """Soft delete: marks ignored so AI discovery never re-adds it."""
    c = _own_competitor(ctx, cid)
    c.status = "ignored"
    ctx.db.commit()


@router.get("/competitors/{cid}/posts")
def competitor_posts(cid: int, ctx: Ctx = Depends(feature("competitors")), breakouts_only: bool = False) -> dict:
    c = _own_competitor(ctx, cid)
    q = select(CompetitorPost).where(CompetitorPost.competitor_id == c.id)
    if breakouts_only:
        q = q.where(CompetitorPost.is_breakout.is_(True))
    posts = ctx.db.scalars(q.order_by(CompetitorPost.published_at.desc()).limit(200)).all()
    snaps = ctx.db.scalars(select(CompetitorSnapshot).where(CompetitorSnapshot.competitor_id == c.id)
                           .order_by(CompetitorSnapshot.captured_at)).all()
    return {"competitor": _competitor_out(ctx, c), "posts": [to_dict(p) for p in posts],
            "snapshots": [to_dict(s) for s in snaps]}


@router.get("/breakouts")
def breakouts(ctx: Ctx = Depends(feature("competitors")), days: int = Query(30, ge=1, le=365)) -> list[dict]:
    rows = ctx.db.execute(
        select(CompetitorPost, Competitor)
        .join(Competitor, Competitor.id == CompetitorPost.competitor_id)
        .where(Competitor.workspace_id == ctx.ws, CompetitorPost.is_breakout.is_(True),
               CompetitorPost.captured_at >= now() - timedelta(days=days))
        .order_by(CompetitorPost.breakout_ratio.desc()).limit(100)
    ).all()
    return [to_dict(p, competitor_name=c.name) for p, c in rows]
