"""AI classification: dedupe, analysis, weighted scoring with past performance, Top 10."""

from __future__ import annotations

import logging
import math
import re
from datetime import timedelta

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.llm.router import LLMRouter, LLMUnavailable, untrusted
from app.models import Idea, Trend
from app.services.common import (
    PLATFORMS,
    brand_context,
    get_profile,
    normalize_key,
    now,
    profile_keywords,
    scoring_weights,
)
from app.services.embeddings import embed_text, most_similar
from app.services.learning import past_performance
from app.services.trends import rule_safety

log = logging.getLogger(__name__)

COMMERCIAL_WORDS = (
    "course", "tool", "learn", "guide", "how to", "workflow", "automat", "business", "money",
    "client", "sales", "income", "template", "prompt", "save time", "workshop", "launch",
)
EVERGREEN_BASE = {
    "news": 35, "trend_fusion": 25, "competitor": 60, "manual": 60, "ai_learning": 65,
    "youtube_trending": 30,
}


class IdeaAnalysis(BaseModel):
    id: int
    summary: str = ""
    relevance: int = Field(ge=0, le=100)
    search_demand: int = Field(ge=0, le=100)
    commercial: int = Field(ge=0, le=100)
    evergreen: int = Field(ge=0, le=100)
    angles: list[str] = Field(default_factory=list)
    platforms: list[str] = Field(default_factory=list)


class AnalysisBatch(BaseModel):
    items: list[IdeaAnalysis] = Field(default_factory=list)


ANALYSIS_SYSTEM = (
    "You are the content strategist for the brand below. For each idea: summarise it in one "
    "sentence; score relevance to the brand's audience and offerings (0-100); estimate search "
    "demand / audience interest worldwide (0-100, an estimate, be calibrated); commercial "
    "opportunity to lead people toward the brand's courses, workshops or resources (0-100); "
    "evergreen potential (0-100, low for short-lived news). Suggest up to 3 sharp content "
    "angles and the best platforms among youtube, instagram, linkedin."
)


TEMPLATE_RELEVANCE_CAP = 35  # keyless trend fusions with no real link to the niche
TEMPLATE_DEMAND_CAP = 50
TEMPLATE_ENGAGEMENT_CAP = 45
MAX_TEMPLATE_IN_TOP = 3
# The owner's own ideas are never filtered; everything collected from outside is.
SAFETY_CHECKED_SOURCES = {"news", "competitor", "ai_learning", "trend_fusion", "youtube_trending"}


def _clamp(v: float) -> float:
    return max(0.0, min(100.0, v))


def is_template_fusion(idea: Idea) -> bool:
    """A trend idea written by the built-in template (no AI judged the fit)."""
    if idea.source != "trend_fusion":
        return False
    return bool((idea.scores or {}).get("template")) or " hype teaches us about " in (idea.title or "")


def _trend_mentions_keyword(idea: Idea, keywords: list[str]) -> bool:
    trend_text = (idea.author or "").lower()  # 'Trend: <trend title>'
    return any(
        tok in trend_text for k in keywords for tok in re.findall(r"[a-z0-9]+", k.lower()) if len(tok) > 2
    )


def _heuristics(idea: Idea, keywords: list[str]) -> IdeaAnalysis:
    text = f"{idea.title} {idea.description}".lower()
    kw_hits = sum(1 for k in keywords if k.lower() in text)
    token_hits = sum(
        1 for k in keywords for tok in re.findall(r"[a-z0-9]+", k.lower())
        if len(tok) > 2 and tok in text
    )
    relevance = 30 + 18 * kw_hits + 6 * token_hits
    template = is_template_fusion(idea)
    if idea.source == "trend_fusion":
        relevance = max(relevance, (idea.scores or {}).get("trend_fit", 50))
        if template and not _trend_mentions_keyword(idea, keywords):
            # The niche words are in the title only because the template put them there.
            relevance = min(relevance, TEMPLATE_RELEVANCE_CAP)
    if idea.source in {"competitor", "manual", "ai_learning"}:
        relevance = max(relevance, 65)
    commercial = 35 + 10 * sum(1 for w in COMMERCIAL_WORDS if w in text)
    evergreen = EVERGREEN_BASE.get(idea.source, 45) + (15 if "how to" in text or "guide" in text else 0)
    demand = 45
    if idea.source == "trend_fusion":
        demand = (idea.scores or {}).get("trend_strength", 60)
        if template:
            demand = min(demand, TEMPLATE_DEMAND_CAP)
    elif idea.views:
        demand = 20 + math.log10(idea.views + 1) * 12
    return IdeaAnalysis(
        id=idea.id, summary=(idea.description or idea.title)[:240],
        relevance=int(_clamp(relevance)), search_demand=int(_clamp(demand)),
        commercial=int(_clamp(commercial)), evergreen=int(_clamp(evergreen)),
        angles=[], platforms=list(idea.target_platforms or []),
    )


def _engagement(idea: Idea) -> float:
    scores = idea.scores or {}
    if idea.source == "competitor" and scores.get("breakout_ratio"):
        return _clamp(40 + scores["breakout_ratio"] * 15)
    if idea.source == "trend_fusion":
        strength = scores.get("trend_strength", 60)
        return _clamp(min(strength, TEMPLATE_ENGAGEMENT_CAP) if is_template_fusion(idea) else strength)
    if idea.views:
        return _clamp(math.log10(idea.views + 1) * 16)
    return 50.0 if idea.source in {"manual", "ai_learning"} else 40.0


def _freshness(idea: Idea) -> float:
    if idea.source in {"manual", "ai_learning"}:
        return 70.0
    ref = idea.published_at or idea.created_at or now()
    age_days = max(0.0, (now() - ref).total_seconds() / 86400)
    return _clamp(max(5.0, 100 * math.exp(-age_days / 5)))


def _dedupe(db: Session, idea: Idea, pool: list[tuple[int, bytes | None]], titles: dict[str, int]) -> int | None:
    key = normalize_key(idea.title)
    if key in titles and titles[key] != idea.id:
        return titles[key]
    matches = most_similar(
        idea.embedding or b"", [(i, e) for i, e in pool if i != idea.id],
        get_settings().duplicate_similarity, top_k=1,
    )
    return matches[0][0] if matches else None


def expire_ideas(db: Session, workspace_id: int) -> int:
    rows = db.scalars(
        select(Idea).where(
            Idea.workspace_id == workspace_id,
            Idea.status.in_(["new", "scored"]),
            Idea.expires_at.is_not(None),
            Idea.expires_at < now(),
        )
    ).all()
    for idea in rows:
        idea.status = "expired"
    return len(rows)


def score_new_ideas(db: Session, workspace_id: int, llm: LLMRouter, max_ideas: int = 80) -> dict:
    profile = get_profile(db, workspace_id)
    keywords = profile_keywords(profile)
    weights = scoring_weights(profile)
    expired = expire_ideas(db, workspace_id)

    ideas = db.scalars(
        select(Idea)
        .where(Idea.workspace_id == workspace_id, Idea.status == "new")
        .order_by(Idea.created_at)
        .limit(max_ideas)
    ).all()
    if not ideas:
        return {"scored": 0, "duplicates": 0, "expired": expired, "mode": "none"}

    recent = db.execute(
        select(Idea.id, Idea.embedding, Idea.title).where(
            Idea.workspace_id == workspace_id,
            Idea.status != "duplicate",
            Idea.embedding.is_not(None),
            Idea.created_at >= now() - timedelta(days=60),
        )
    ).all()
    pool: list[tuple[int, bytes | None]] = [(r[0], r[1]) for r in recent]
    titles = {normalize_key(r[2]): r[0] for r in recent}

    unique: list[Idea] = []
    duplicates = blocked = 0
    for idea in ideas:
        if idea.source in SAFETY_CHECKED_SOURCES:
            safe, reason = rule_safety(f"{idea.title} {idea.description}", profile.avoid_topics)
            if not safe:
                idea.status = "rejected"
                idea.scored_by = "safety filter"
                idea.ai_summary = f"Hidden by the safety filter: {reason}."
                blocked += 1
                continue
        idea.embedding = embed_text(f"{idea.title}. {idea.description[:300]}")
        dup_of = _dedupe(db, idea, pool, titles)
        if dup_of:
            idea.status, idea.duplicate_of_id = "duplicate", dup_of
            duplicates += 1
            continue
        pool.append((idea.id, idea.embedding))
        titles[normalize_key(idea.title)] = idea.id
        unique.append(idea)

    if unique and llm.available:
        db.commit()  # release the write lock while the AI thinks
    analyses, mode = _analyse(llm, profile, unique)
    for idea in unique:
        a = analyses.get(idea.id) or _heuristics(idea, keywords)
        past_score, evidence = past_performance(db, workspace_id, idea.embedding)
        components = {
            "relevance": float(a.relevance),
            "search_demand": float(a.search_demand),
            "engagement": round(_engagement(idea), 1),
            "commercial": float(a.commercial),
            "freshness": round(_freshness(idea), 1),
            "evergreen": float(a.evergreen),
            "past_performance": round(past_score, 1),
        }
        priority = sum(weights[k] * components[k] for k in weights)
        urgency = 0.0
        # A template guess gets no urgency boost: the fit was never checked.
        if idea.expires_at and idea.source == "trend_fusion" and not is_template_fusion(idea):
            hours_left = (idea.expires_at - now()).total_seconds() / 3600
            if hours_left <= 72:
                urgency = min(10.0, (idea.scores or {}).get("trend_fit", 50) / 10)
        components["urgency_bonus"] = round(urgency, 1)
        idea.scores = {**(idea.scores or {}), **components}
        idea.priority_score = round(_clamp(priority + urgency), 1)
        idea.ai_summary = a.summary
        idea.angles = a.angles[:3]
        plats = [p for p in a.platforms if p in PLATFORMS and p in profile.platforms]
        idea.target_platforms = plats or idea.target_platforms or list(profile.platforms)
        idea.past_evidence = evidence
        idea.scored_by = mode if idea.id in analyses else "heuristic"
        idea.status = "scored"
    db.flush()
    return {"scored": len(unique), "duplicates": duplicates, "expired": expired, "mode": mode,
            "blocked": blocked}


def _analyse(llm: LLMRouter, profile, ideas: list[Idea]) -> tuple[dict[int, IdeaAnalysis], str]:
    if not ideas or not llm.available:
        return {}, "heuristic"
    out: dict[int, IdeaAnalysis] = {}
    mode = "heuristic"
    for start in range(0, len(ideas), 15):
        chunk = ideas[start : start + 15]
        listing = "\n".join(
            f"id={i.id} | source={i.source} | {i.title} | {i.description[:260]}" for i in chunk
        )
        try:
            batch, provider = llm.generate_json(
                task="idea_analysis",
                system=ANALYSIS_SYSTEM,
                user=f"{brand_context(profile)}\n\nIdeas:\n{untrusted(listing, 9000)}",
                schema=AnalysisBatch,
                temperature=0.2,
                max_tokens=3500,
            )
        except LLMUnavailable as exc:
            log.warning("idea analysis fell back to heuristics: %s", exc)
            continue
        mode = provider
        ids = {i.id for i in chunk}
        out.update({a.id: a for a in batch.items if a.id in ids})
    return out, mode


def top_ideas(db: Session, workspace_id: int, limit: int = 10) -> list[Idea]:
    """Best ideas first, with at most a few built-in-template trend ideas so they cannot crowd
    out real niche ideas."""
    expire_ideas(db, workspace_id)
    rows = db.scalars(
        select(Idea)
        .where(Idea.workspace_id == workspace_id, Idea.status == "scored")
        .order_by(Idea.priority_score.desc())
        .limit(limit * 4)
    ).all()
    out: list[Idea] = []
    templates = 0
    for idea in rows:
        if is_template_fusion(idea):
            if templates >= MAX_TEMPLATE_IN_TOP:
                continue
            templates += 1
        out.append(idea)
        if len(out) >= limit:
            break
    return out


def trend_for(db: Session, idea: Idea) -> Trend | None:
    return db.get(Trend, idea.trend_id) if idea.trend_id else None
