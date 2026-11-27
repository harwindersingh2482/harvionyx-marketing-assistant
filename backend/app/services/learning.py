"""The learning loop: past performance for new ideas, learnings, and ideas from what worked."""

from __future__ import annotations

import logging
import math
import re
import zlib
from collections import defaultdict
from dataclasses import dataclass

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.llm.router import LLMRouter, LLMUnavailable, untrusted
from app.models import Action, Idea, Learning, Outcome, Trend
from app.services.common import PLATFORMS, brand_context, get_profile, now
from app.services.embeddings import cosine
from app.services.trends import rule_safety

log = logging.getLogger(__name__)

FORMAT_LABELS = {
    "text_post": "text posts", "carousel": "carousels", "reel": "Reels", "short": "Shorts",
    "long_video": "long videos", "video": "videos",
}
SOURCE_LABELS = {
    "trend_fusion": "Trend-fusion ideas", "news": "News-based ideas",
    "competitor": "Ideas from competitor breakouts", "manual": "Your own ideas",
    "ai_learning": "Ideas generated from past wins",
    "own_post": "Posts brought in from your accounts",
}


@dataclass
class _Row:
    action: Action
    idea: Idea
    outcome: Outcome


def _rows(db: Session, workspace_id: int) -> list[_Row]:
    result = db.execute(
        select(Action, Idea, Outcome)
        .join(Idea, Idea.id == Action.idea_id)
        .join(Outcome, Outcome.action_id == Action.id)
        .where(Action.workspace_id == workspace_id)
    ).all()
    return [_Row(a, i, o) for a, i, o in result]


def past_performance(db: Session, workspace_id: int, embedding: bytes | None) -> tuple[float, list[dict]]:
    """Score 0-100 (50 = neutral / no evidence) from similar content you already published."""
    if not embedding:
        return 50.0, []
    threshold = get_settings().past_performance_similarity
    matches = []
    for row in _rows(db, workspace_id):
        sim = cosine(embedding, row.idea.embedding)
        if sim >= threshold:
            matches.append((sim, row))
    if not matches:
        return 50.0, []
    matches.sort(key=lambda m: -m[0])
    total_w = sum(sim for sim, _ in matches)
    log_ratio = sum(sim * math.log2(max(r.outcome.ratio, 0.05)) for sim, r in matches) / total_w
    raw = 50 + 25 * log_ratio
    n = len(matches)
    score = 50 + (max(0.0, min(100.0, raw)) - 50) * (n / (n + 2))
    evidence = [
        {
            "action_id": r.action.id,
            "title": r.idea.title,
            "platform": r.action.platform,
            "format": r.action.format,
            "label": r.outcome.label,
            "ratio": round(r.outcome.ratio, 2),
            "similarity": round(sim, 2),
            "published_url": r.action.published_url,
            "published_at": r.action.published_at.isoformat() + "Z" if r.action.published_at else None,
            "repeat": sim >= 0.9,
        }
        for sim, r in matches[:5]
    ]
    return score, evidence


def _geo_mean(values: list[float]) -> float:
    return 2 ** (sum(math.log2(max(v, 0.05)) for v in values) / len(values))


def _polarity(ratio: float) -> int:
    return 1 if ratio >= 1.2 else (-1 if ratio <= 0.8 else 0)


def _statement(label: str, ratio: float, n: int) -> str:
    if ratio >= 1.2:
        verdict = f"perform {ratio:.1f}x your average"
    elif ratio <= 0.8:
        verdict = f"underperform at {ratio:.1f}x your average"
    else:
        verdict = f"perform around your average ({ratio:.1f}x)"
    return f"{label} {verdict} (based on {n} post{'s' if n != 1 else ''})."


class Explanation(BaseModel):
    key: str
    explanation: str


class ExplanationBatch(BaseModel):
    items: list[Explanation] = Field(default_factory=list)


def generate_learnings(db: Session, workspace_id: int, llm: LLMRouter) -> dict:
    rows = _rows(db, workspace_id)
    if not rows:
        return {"outcomes": 0, "learnings": 0}
    groups: dict[str, dict] = {}

    def add(key: str, dimension: str, label: str, row: _Row) -> None:
        g = groups.setdefault(key, {"dimension": dimension, "label": label, "rows": []})
        g["rows"].append(row)

    for r in rows:
        fmt = FORMAT_LABELS.get(r.action.format, r.action.format)
        add(f"pf:{r.action.platform}:{r.action.format}", "platform_format",
            f"{r.action.platform.capitalize()} {fmt}", r)
        add(f"src:{r.idea.source}", "source", SOURCE_LABELS.get(r.idea.source, r.idea.source), r)

    # topic clusters (greedy, on idea embeddings)
    clusters: list[list[_Row]] = []
    for r in sorted(rows, key=lambda x: x.action.id):
        for cluster in clusters:
            if cosine(cluster[0].idea.embedding, r.idea.embedding) >= 0.5:
                cluster.append(r)
                break
        else:
            clusters.append([r])
    for cluster in clusters:
        if len(cluster) >= 2:
            head = cluster[0]
            for r in cluster:
                add(f"topic:{head.idea.id}", "topic", f'Content like "{head.idea.title[:80]}"', r)

    existing = {
        lr.key: lr for lr in db.scalars(select(Learning).where(Learning.workspace_id == workspace_id))
    }
    touched: list[Learning] = []
    for key, g in groups.items():
        n = len(g["rows"])
        if n < 2:
            continue
        ratio = _geo_mean([r.outcome.ratio for r in g["rows"]])
        lr = existing.get(key) or Learning(workspace_id=workspace_id, key=key)
        lr.dimension = g["dimension"]
        lr.statement = _statement(g["label"], ratio, n)
        lr.polarity = _polarity(ratio)
        lr.avg_ratio = round(ratio, 3)
        lr.evidence_count = n
        lr.confidence = round(n / (n + 3), 2)
        lr.action_ids = [r.action.id for r in g["rows"]]
        if key not in existing:
            db.add(lr)
        touched.append(lr)
    db.commit() if llm.available else db.flush()  # release the write lock while the AI thinks
    _explain(db, workspace_id, llm, touched, groups)
    return {"outcomes": len(rows), "learnings": len(touched)}


def _explain(db, workspace_id, llm: LLMRouter, learnings: list[Learning], groups) -> None:
    notable = [lr for lr in learnings if lr.polarity != 0][:12]
    if not notable or not llm.available:
        return
    profile = get_profile(db, workspace_id)
    listing = "\n".join(
        f"key={lr.key} | {lr.statement} | examples: "
        + "; ".join(f"{r.idea.title[:80]} ({r.outcome.label})" for r in groups[lr.key]["rows"][:4])
        for lr in notable
    )
    try:
        batch, _ = llm.generate_json(
            task="learning_explanations",
            system=(
                "You are a content performance analyst. For each pattern, explain in one or two "
                "sentences the most likely reason it works or fails, and what to do next. Be "
                "honest about small sample sizes."
            ),
            user=f"{brand_context(profile)}\n\nPatterns:\n{untrusted(listing, 8000)}",
            schema=ExplanationBatch,
            temperature=0.3,
        )
    except LLMUnavailable:
        return
    by_key = {lr.key: lr for lr in notable}
    for item in batch.items:
        if item.key in by_key:
            by_key[item.key].explanation = item.explanation[:1000]


def learning_context(db: Session, workspace_id: int, limit: int = 6) -> str:
    rows = db.scalars(
        select(Learning)
        .where(Learning.workspace_id == workspace_id, Learning.polarity != 0)
        .order_by(Learning.confidence.desc())
        .limit(limit)
    ).all()
    if not rows:
        return "No performance learnings yet."
    return "\n".join(f"- {lr.statement} {lr.explanation}".strip() for lr in rows)


# --------------------------------------------------------------------------- new ideas


class NewIdea(BaseModel):
    title: str
    angle: str
    based_on: str = ""
    platforms: list[str] = Field(default_factory=list)


class NewIdeaBatch(BaseModel):
    ideas: list[NewIdea] = Field(default_factory=list)


def ideas_from_learnings(db: Session, workspace_id: int, llm: LLMRouter, count: int = 6) -> dict:
    profile = get_profile(db, workspace_id)
    rows = _rows(db, workspace_id)
    winners = sorted([r for r in rows if r.outcome.label == "worked"], key=lambda r: -r.outcome.ratio)
    if not winners:
        return {"created": 0, "mode": "none", "reason": "no winning posts yet"}
    losers = [r for r in rows if r.outcome.label == "flop"][:5]
    trends = db.scalars(
        select(Trend)
        .where(Trend.workspace_id == workspace_id, Trend.is_safe.is_(True))
        .order_by(Trend.last_seen.desc(), Trend.strength.desc())
        .limit(6)
    ).all()

    ideas: list[NewIdea] = []
    mode = "template"
    if llm.available:
        context = (
            "What worked:\n" + "\n".join(
                f"- {r.idea.title} ({r.action.platform} {r.action.format}, {r.outcome.ratio:.1f}x)"
                for r in winners[:8]
            )
            + "\nWhat flopped:\n" + "\n".join(
                f"- {r.idea.title} ({r.action.platform} {r.action.format})" for r in losers
            )
            + "\nLearnings:\n" + learning_context(db, workspace_id)
            + "\nCurrent safe world trends:\n" + "\n".join(f"- {t.title}" for t in trends)
        )
        try:
            batch, provider = llm.generate_json(
                task="ideas_from_learnings",
                system=(
                    f"Generate {count} NEW content ideas in English for a worldwide audience that "
                    "double down on what worked, avoid what flopped, and where natural, fuse with "
                    "a current trend. Each idea must be new (not a reword of a past post). "
                    "based_on explains which win or learning it builds on."
                ),
                user=f"{brand_context(profile)}\n\n{untrusted(context, 9000)}",
                schema=NewIdeaBatch,
                temperature=0.8,
            )
            ideas, mode = batch.ideas[:count], provider
        except LLMUnavailable:
            ideas = []
    if not ideas:
        mode = "template"
        ideas = _template_follow_ups(db, workspace_id, winners, count)
    kept: list[NewIdea] = []
    for item in ideas:
        # Ideas from the learning loop follow the same brand-safety rules as everything else.
        if rule_safety(f"{item.title} {item.angle}", profile.avoid_topics)[0]:
            kept.append(item)
    ideas = kept
    for item in ideas:
        db.add(Idea(
            workspace_id=workspace_id, title=item.title[:500],
            description=f"{item.angle}\n\nBased on: {item.based_on}".strip(),
            source="ai_learning", author="Learning loop",
            target_platforms=[p for p in item.platforms if p in PLATFORMS] or list(profile.platforms),
        ))
    db.flush()
    return {"created": len(ideas), "mode": mode}


_FOLLOW_UPS = [
    ("{topic}: the next step",
     "Pick up where the winning post stopped and show the next practical step."),
    ("{topic}: 3 mistakes to avoid",
     "Same subject that worked, told through the mistakes people make with it."),
    ("{topic}: your questions answered",
     "Answer the questions people are likely to ask after the winning post."),
    ("{topic}: a step-by-step walkthrough",
     "Turn the winning idea into a clear, step-by-step walkthrough."),
]
_FOLLOW_UP_SUFFIX = re.compile(
    r":\s*(the next step|3 mistakes to avoid|your questions answered|a step-by-step walkthrough)\s*$",
    re.I,
)
_TITLE_PREFIX = re.compile(r"^\s*(part \d+|our take on|going deeper on)\s*:?\s*", re.I)


def _follow_up_topic(title: str) -> str:
    topic = _TITLE_PREFIX.sub("", title or "")
    topic = _FOLLOW_UP_SUFFIX.sub("", topic).strip(" \"'“”.!?:")
    if len(topic) > 80:
        topic = topic[:81].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return topic[:1].upper() + topic[1:]


def _template_follow_ups(db: Session, workspace_id: int, winners: list[_Row], count: int) -> list[NewIdea]:
    """Keyless follow-ups to proven winners. Trend ideas are skipped: the trend has moved on."""
    existing = {
        t.lower() for t in db.scalars(
            select(Idea.title).where(Idea.workspace_id == workspace_id, Idea.source == "ai_learning")
        )
    }
    out: list[NewIdea] = []
    seen: set[int] = set()
    for r in winners:
        if len(out) >= count:
            break
        if r.idea.source == "trend_fusion" or r.idea.id in seen:
            continue
        seen.add(r.idea.id)
        topic = _follow_up_topic(r.idea.title)
        if not topic:
            continue
        # Rotate through the patterns; pick the first one not used for this topic yet.
        start = zlib.crc32(topic.lower().encode()) % len(_FOLLOW_UPS)
        for step in range(len(_FOLLOW_UPS)):
            pattern, angle = _FOLLOW_UPS[(start + step) % len(_FOLLOW_UPS)]
            title = pattern.format(topic=topic)
            if title.lower() not in existing:
                break
        else:
            continue  # every follow-up for this winner already exists
        existing.add(title.lower())
        out.append(NewIdea(
            title=title,
            angle=angle,
            based_on=f"{r.action.platform} {r.action.format} that performed {r.outcome.ratio:.1f}x",
            platforms=[r.action.platform],
        ))
    return out


def label_counts(db: Session, workspace_id: int) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for o in db.scalars(select(Outcome).where(Outcome.workspace_id == workspace_id)):
        counts[o.label] += 1
    return dict(counts)


def outcome_age_days(action: Action) -> float:
    if not action.published_at:
        return 0.0
    return (now() - action.published_at).total_seconds() / 86400
