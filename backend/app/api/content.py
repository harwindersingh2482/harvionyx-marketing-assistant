"""Ideas (content funnel), Top 10, briefs and the Pending Actions queue."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import Ctx, feature, get_ctx, not_found
from app.api.serialize import to_dict
from app.llm.router import get_llm
from app.models import Action, Brief, Idea, Outcome, PostMetric, Trend
from app.services import analytics, briefs, scoring
from app.services.common import PLATFORMS, naive_utc
from app.services.plans import limit

router = APIRouter(tags=["content"])
IDEA_STATUSES = {"new", "scored", "in_progress", "published", "rejected", "duplicate", "expired"}


def _idea_out(ctx: Ctx, idea: Idea, full: bool = False) -> dict:
    extra = {}
    if full:
        trend = ctx.db.get(Trend, idea.trend_id) if idea.trend_id else None
        extra["trend"] = to_dict(trend) if trend else None
        extra["actions"] = [to_dict(a) for a in ctx.db.scalars(
            select(Action).where(Action.idea_id == idea.id).order_by(Action.id))]
    return to_dict(idea, **extra)


def _own_idea(ctx: Ctx, idea_id: int) -> Idea:
    idea = ctx.db.get(Idea, idea_id)
    if not idea or idea.workspace_id != ctx.ws:
        raise not_found("Idea")
    return idea


@router.get("/ideas")
def list_ideas(
    ctx: Ctx = Depends(get_ctx),
    status: str | None = None,
    source: str | None = None,
    q: str | None = Query(None, max_length=200),
    limit_: int = Query(100, alias="limit", ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> dict:
    query = select(Idea).where(Idea.workspace_id == ctx.ws)
    if status:
        query = query.where(Idea.status.in_(status.split(",")))
    if source:
        query = query.where(Idea.source.in_(source.split(",")))
    if q:
        query = query.where(Idea.title.ilike(f"%{q}%"))
    total = ctx.db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = ctx.db.scalars(query.order_by(Idea.priority_score.desc(), Idea.created_at.desc())
                          .offset(offset).limit(limit_)).all()
    return {"total": total, "items": [_idea_out(ctx, i) for i in rows]}


@router.get("/ideas/top")
def top_ten(ctx: Ctx = Depends(get_ctx), limit_: int = Query(10, alias="limit", ge=1, le=50)) -> list[dict]:
    rows = scoring.top_ideas(ctx.db, ctx.ws, limit_)
    ctx.db.commit()
    return [_idea_out(ctx, i) for i in rows]


class IdeaIn(BaseModel):
    title: str = Field(min_length=3, max_length=500)
    description: str = Field(default="", max_length=5000)
    source_url: str = Field(default="", max_length=500)
    target_platforms: list[str] = Field(default_factory=list)
    score_now: bool = True


@router.post("/ideas", status_code=201)
def create_idea(body: IdeaIn, ctx: Ctx = Depends(get_ctx)) -> dict:
    idea = Idea(
        workspace_id=ctx.ws, title=body.title.strip(), description=body.description.strip(),
        source="manual", source_url=body.source_url, author=ctx.user.name or ctx.user.email,
        target_platforms=[p for p in body.target_platforms if p in PLATFORMS],
    )
    ctx.db.add(idea)
    ctx.db.flush()
    if body.score_now:
        scoring.score_new_ideas(ctx.db, ctx.ws, get_llm())
    ctx.db.commit()
    return _idea_out(ctx, idea, full=True)


@router.get("/ideas/{idea_id}")
def idea_detail(idea_id: int, ctx: Ctx = Depends(get_ctx)) -> dict:
    return _idea_out(ctx, _own_idea(ctx, idea_id), full=True)


class IdeaPatch(BaseModel):
    status: str | None = None
    title: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=5000)
    target_platforms: list[str] | None = None


@router.patch("/ideas/{idea_id}")
def patch_idea(idea_id: int, body: IdeaPatch, ctx: Ctx = Depends(get_ctx)) -> dict:
    idea = _own_idea(ctx, idea_id)
    if body.status is not None:
        if body.status not in IDEA_STATUSES:
            raise HTTPException(422, f"status must be one of {sorted(IDEA_STATUSES)}")
        idea.status = body.status
    if body.title is not None:
        idea.title = body.title
    if body.description is not None:
        idea.description = body.description
    if body.target_platforms is not None:
        idea.target_platforms = [p for p in body.target_platforms if p in PLATFORMS]
    ctx.db.commit()
    return _idea_out(ctx, idea, full=True)


class Target(BaseModel):
    platform: str
    format: str | None = None


class BriefsIn(BaseModel):
    targets: list[Target] = Field(default_factory=list)


@router.post("/ideas/{idea_id}/briefs", status_code=201)
def make_briefs(idea_id: int, body: BriefsIn, ctx: Ctx = Depends(feature("briefs"))) -> dict:
    idea = _own_idea(ctx, idea_id)
    if idea.status in {"rejected", "duplicate"}:
        raise HTTPException(422, f"Idea is {idea.status}")
    targets = None
    if body.targets:
        targets = []
        for t in body.targets:
            if t.platform not in briefs.FORMATS:
                raise HTTPException(422, f"Unknown platform {t.platform}")
            fmt = t.format or briefs.default_format(t.platform)
            if fmt not in briefs.FORMATS[t.platform]:
                raise HTTPException(422, f"{fmt} is not a {t.platform} format; use {briefs.FORMATS[t.platform]}")
            targets.append((t.platform, fmt))
    n = len(targets) if targets else max(1, len(idea.target_platforms or PLATFORMS))
    if briefs.briefs_today(ctx.db, ctx.ws) + n > limit(ctx.db, ctx.workspace, "briefs_per_day", 100):
        raise HTTPException(429, "Daily brief limit reached for your plan")
    actions = briefs.create_actions_for_idea(ctx.db, ctx.ws, idea, get_llm(), targets)
    ctx.db.commit()
    return {"idea": _idea_out(ctx, idea), "actions": [_action_out(ctx, a) for a in actions]}


# --------------------------------------------------------------------------- actions


def _action_out(ctx: Ctx, a: Action) -> dict:
    brief = ctx.db.get(Brief, a.brief_id)
    idea = ctx.db.get(Idea, a.idea_id)
    metric = analytics.latest_metric(ctx.db, a.id)
    outcome = ctx.db.scalar(select(Outcome).where(Outcome.action_id == a.id))
    return to_dict(
        a,
        brief=to_dict(brief) if brief else None,
        idea={"id": idea.id, "title": idea.title, "source": idea.source,
              "priority_score": idea.priority_score, "past_evidence": idea.past_evidence} if idea else None,
        latest_metric=to_dict(metric) if metric else None,
        outcome=to_dict(outcome) if outcome else None,
    )


def _own_action(ctx: Ctx, action_id: int) -> Action:
    a = ctx.db.get(Action, action_id)
    if not a or a.workspace_id != ctx.ws:
        raise not_found("Action")
    return a


@router.get("/actions")
def list_actions(ctx: Ctx = Depends(get_ctx), status: str | None = None, platform: str | None = None) -> list[dict]:
    q = select(Action).where(Action.workspace_id == ctx.ws)
    if status:
        q = q.where(Action.status.in_(status.split(",")))
    if platform:
        q = q.where(Action.platform == platform)
    rows = ctx.db.scalars(q.order_by(Action.status, Action.priority.desc(), Action.id.desc()).limit(300)).all()
    return [_action_out(ctx, a) for a in rows]


@router.get("/actions/{action_id}")
def action_detail(action_id: int, ctx: Ctx = Depends(get_ctx)) -> dict:
    a = _own_action(ctx, action_id)
    out = _action_out(ctx, a)
    out["metrics"] = [to_dict(m) for m in ctx.db.scalars(
        select(PostMetric).where(PostMetric.action_id == a.id).order_by(PostMetric.captured_at))]
    return out


class ActionPatch(BaseModel):
    status: str | None = None
    notes: str | None = Field(default=None, max_length=5000)
    due_at: datetime | None = None


@router.patch("/actions/{action_id}")
def patch_action(action_id: int, body: ActionPatch, ctx: Ctx = Depends(get_ctx)) -> dict:
    a = _own_action(ctx, action_id)
    if body.status is not None:
        if body.status not in {"to_create", "ready", "skipped"}:
            raise HTTPException(422, "Use /publish to mark an action published")
        a.status = body.status
    if body.notes is not None:
        a.notes = body.notes
    if body.due_at is not None:
        a.due_at = naive_utc(body.due_at)
    ctx.db.commit()
    return _action_out(ctx, a)


# --------------------------------------------------------------------------- brief text edits


class BriefPatch(BaseModel):
    """Owner edits to a draft's text before copying it. Only the text fields can change."""

    title: str | None = Field(default=None, max_length=300)
    hook: str | None = Field(default=None, max_length=5000)
    body: str | None = Field(default=None, max_length=20000)
    cta: str | None = Field(default=None, max_length=5000)
    hashtags: list[str] | None = Field(default=None, max_length=60)


def _own_brief(ctx: Ctx, brief_id: int) -> Brief:
    b = ctx.db.get(Brief, brief_id)
    if not b or b.workspace_id != ctx.ws:
        raise not_found("Post draft")
    return b


@router.get("/briefs/{brief_id}")
def brief_detail(brief_id: int, ctx: Ctx = Depends(get_ctx)) -> dict:
    return to_dict(_own_brief(ctx, brief_id))


@router.patch("/briefs/{brief_id}")
@router.put("/briefs/{brief_id}")
def update_brief(brief_id: int, body: BriefPatch, ctx: Ctx = Depends(get_ctx)) -> dict:
    """Save the owner's edited post text. Fields left out are kept as they are."""
    b = _own_brief(ctx, brief_id)
    data = body.model_dump(exclude_none=True)
    if "title" in data:
        b.title = data["title"].strip() or b.title
    for k in ("hook", "body", "cta"):
        if k in data:
            setattr(b, k, data[k].strip())
    if "hashtags" in data:
        tags = []
        for t in data["hashtags"]:
            t = t.strip().lstrip("#").strip()
            if t and t not in tags:
                tags.append(t[:80])
        b.hashtags = tags
    ctx.db.commit()
    return to_dict(b)


class PublishIn(BaseModel):
    url: str = Field(max_length=800)
    published_at: datetime | None = None


@router.post("/actions/{action_id}/publish")
def publish_action(action_id: int, body: PublishIn, ctx: Ctx = Depends(get_ctx)) -> dict:
    a = _own_action(ctx, action_id)
    try:
        analytics.record_publish(ctx.db, a, body.url,
                                 naive_utc(body.published_at) if body.published_at else None)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    ctx.db.commit()
    return _action_out(ctx, a)


class MetricIn(BaseModel):
    views: int = Field(default=0, ge=0)
    likes: int = Field(default=0, ge=0)
    comments: int = Field(default=0, ge=0)
    shares: int = Field(default=0, ge=0)
    saves: int = Field(default=0, ge=0)
    clicks: int = Field(default=0, ge=0)


@router.post("/actions/{action_id}/metrics", status_code=201)
def add_metric(action_id: int, body: MetricIn, ctx: Ctx = Depends(feature("analytics"))) -> dict:
    a = _own_action(ctx, action_id)
    if a.status != "published":
        raise HTTPException(422, "Publish the action (paste its URL) before adding metrics")
    m = analytics.add_metric(ctx.db, a, body.model_dump(), source="manual")
    analytics.compute_outcomes(ctx.db, ctx.ws)
    ctx.db.commit()
    return to_dict(m)


@router.post("/metrics/import")
async def import_metrics(file: UploadFile = File(...), ctx: Ctx = Depends(feature("analytics"))) -> dict:
    raw = await file.read(2_000_001)
    if len(raw) > 2_000_000:
        raise HTTPException(413, "CSV too large (max 2 MB)")
    try:
        result = analytics.import_csv(ctx.db, ctx.ws, raw.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    analytics.compute_outcomes(ctx.db, ctx.ws)
    ctx.db.commit()
    return result
