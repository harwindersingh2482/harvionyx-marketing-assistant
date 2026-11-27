"""World-trend collection, brand-safety filtering and trend fusion."""

from __future__ import annotations

import logging
import math
import re
import zlib
from collections import defaultdict
from datetime import timedelta

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.connectors.base import ConnectorError, TrendItem
from app.connectors.hub import Hub
from app.llm.router import LLMRouter, LLMUnavailable, untrusted
from app.models import Idea, Trend
from app.services.common import (
    brand_context,
    get_profile,
    niche_label,
    normalize_key,
    now,
    target_markets,
)

log = logging.getLogger(__name__)

UNSAFE_PATTERNS = [
    r"\bdeath", r"\bdead\b", r"\bdies\b", r"\bdied\b", r"\bkill", r"\bmurder", r"\bshooting",
    r"\bshot\b", r"\bterror", r"\bwar\b", r"\battack", r"\bbomb", r"\bearthquake", r"\bflood",
    r"\bhurricane", r"\bwildfire", r"\bcrash", r"\btragedy", r"\bfuneral", r"\bsuicide",
    r"\babuse", r"\brape", r"\bhostage", r"\belection", r"\bvote", r"\bpresident", r"\bminister",
    r"\bparliament", r"\bprotest", r"\briot", r"\bgenocide", r"\bmissile", r"\bpandemic",
    r"\boutbreak", r"\bobituary", r"\barrest", r"\bcourt\b", r"\blawsuit", r"\bscandal",
    r"\bporn", r"\bnude", r"\bcasino", r"\bbetting\b",
    # Crime and courts.
    r"\bstole\b", r"\bfraud", r"\bsentenced\b", r"-year sentence", r"\bjail", r"\bprison",
    r"\bconvicted\b", r"\bguilty\b", r"\btakes the stand\b", r"\blandmark trial\b", r"\bon trial\b",
    # Storms, accidents and other disasters.
    r"\btornado", r"\bcyclone", r"\btyphoon", r"\bevacuat", r"\bdetonat", r"\bexplosion", r"\btoxic",
    r"\bdamaging winds", r"\bpower outage", r"\bknocking out power",
    # Adult content.
    r"\bxxx\b", r"\bsex\b", r"\badult film",
]
# Hard news / politics. Brands should not trend-jack these, with or without an LLM.
POLITICS_WORDS = [
    "politic", "trump", "biden", "white house", "kremlin", "putin", "judge", "senat", "congress",
    "government", "federal", "brexit", "tariff", "sanction", "migrant", "immigra", "deport", "police",
    "gaza", "ukrain", "israel", "nato", "prime minister", "mp", "party leader", "campaign trail",
    "supreme court", "impeach", "democrat", "republican", "conservative party", "labour party",
    "military", "troops", "strike", "ceasefire", "election", "vote", "president", "minister", "parliament",
    "candidate", "liberals", "conservatives", "le pen", "macron", "far-right", "far right", "mayor",
    "governor", "legislat", "lawmaker", "referendum", "eu deal",
]
TRAGEDY_WORDS = [
    "death", "dead", "dies", "died", "kill", "murder", "shooting", "terror", "attack", "bomb",
    "earthquake", "flood", "hurricane", "wildfire", "crash", "tragedy", "funeral", "suicide",
]


def _words_re(words: list[str]) -> re.Pattern:
    return re.compile(r"\b(?:" + "|".join(re.escape(w) for w in words) + ")", re.I)


POLITICS_RE = _words_re(POLITICS_WORDS)
_UNSAFE_RE = re.compile("|".join(UNSAFE_PATTERNS), re.I)
# Avoid-list words that stand for a whole category, not a literal substring.
AVOID_CATEGORIES = {
    "politics": POLITICS_RE, "political": POLITICS_RE,
    "tragedies": _words_re(TRAGEDY_WORDS), "tragedy": _words_re(TRAGEDY_WORDS),
}


def rule_safety(text: str, avoid: list[str]) -> tuple[bool, str]:
    text = text or ""
    m = _UNSAFE_RE.search(text) or POLITICS_RE.search(text)
    if m:
        return False, f"sensitive topic ({m.group(0).strip()})"
    for topic in avoid or []:
        topic = (topic or "").strip()
        if not topic:
            continue
        category = AVOID_CATEGORIES.get(topic.lower())
        if (category and category.search(text)) or _words_re([topic]).search(text):
            return False, f"brand avoid-list ({topic})"
    return True, ""


def is_topic(trend: Trend) -> bool:
    """Short named topics ('GTA 6', 'World Cup final') fuse well; full news headlines do not."""
    headline_only = set(trend.sources or []) <= {"google_news"}
    return not headline_only and len(trend.title.split()) <= 6


def item_strength(item: TrendItem) -> float:
    if item.source == "google_trends":
        return min(90.0, math.log10(max(item.traffic, 1) + 10) * 12)
    if item.source == "wikipedia":
        return min(80.0, math.log10(max(item.traffic, 1) + 10) * 10)
    if item.source == "youtube_trending":
        return max(30.0, 65 - item.rank * 1.2)
    return max(25.0, 55 - item.rank * 1.5)  # google_news


def _fetch_all(hub: Hub, markets: list[str]) -> tuple[list[TrendItem], list[str]]:
    items: list[TrendItem] = []
    errors: list[str] = []

    def attempt(label: str, fn, *args) -> None:
        try:
            items.extend(fn(*args))
        except ConnectorError as exc:
            errors.append(f"{label}: {exc}")
        except Exception as exc:  # a bad response from one source must not sink the whole run
            log.exception("trend source %s failed", label)
            errors.append(f"{label}: unexpected error ({type(exc).__name__})")

    for cc in markets[:8]:
        attempt(f"google_trends:{cc}", hub.feeds.google_trends, cc)
    for cc in markets[:4]:
        attempt(f"youtube_trending:{cc}", lambda c: _youtube_items(hub, c), cc)
    for cc in markets[:3]:
        attempt(f"google_news:{cc}", hub.feeds.google_news_top, cc)
    attempt("wikipedia", hub.feeds.wikipedia_top)
    return items, errors


def _youtube_items(hub: Hub, country: str) -> list[TrendItem]:
    geo = "US" if country.upper() == "GLOBAL" else country.upper()
    return [
        TrendItem(title=v.title, source="youtube_trending", country=geo, url=v.url,
                  description=f"{v.channel_title}: {v.description[:200]}".strip(": "),
                  traffic=v.views, rank=rank + 1)
        for rank, v in enumerate(hub.youtube.trending(country))
        if v.title
    ]


class SafetyVerdict(BaseModel):
    id: int
    safe: bool
    reason: str = ""


class SafetyBatch(BaseModel):
    items: list[SafetyVerdict] = Field(default_factory=list)


def collect_trends(db: Session, workspace_id: int, hub: Hub, llm: LLMRouter) -> dict:
    profile = get_profile(db, workspace_id)
    markets = target_markets(profile, get_settings().global_market_list)
    items, errors = _fetch_all(hub, markets)

    grouped: dict[str, list[TrendItem]] = defaultdict(list)
    for it in items:
        key = normalize_key(it.title)
        if key:
            grouped[key].append(it)

    created = updated = 0
    recent_cutoff = now() - timedelta(hours=72)
    new_trends: list[Trend] = []
    for key, group in grouped.items():
        sources = sorted({g.source for g in group})
        countries = sorted({g.country for g in group})
        strength = max(item_strength(g) for g in group)
        strength += 8 * (len(sources) - 1) + 3 * (len(countries) - 1)
        strength = round(min(100.0, strength), 1)
        best = max(group, key=item_strength)
        description = next((g.description for g in group if g.description), "")

        trend = db.scalar(
            select(Trend).where(
                Trend.workspace_id == workspace_id, Trend.key == key,
                Trend.last_seen >= recent_cutoff,
            )
        )
        if trend:
            trend.sources = sorted(set(trend.sources) | set(sources))
            trend.countries = sorted(set(trend.countries) | set(countries))
            trend.strength = max(trend.strength, strength)
            trend.last_seen = now()
            updated += 1
            continue
        safe, reason = rule_safety(f"{best.title} {description}", profile.avoid_topics)
        trend = Trend(
            workspace_id=workspace_id, key=key, title=best.title[:300], description=description,
            url=best.url, sources=sources, countries=countries, strength=strength,
            is_safe=safe, safety_reason=reason,
        )
        db.add(trend)
        new_trends.append(trend)
        created += 1
    # Save before the slow AI call so the app stays usable (SQLite allows one writer at a time).
    db.commit() if llm.available else db.flush()

    llm_checked = _llm_safety(llm, profile, [t for t in new_trends if t.is_safe])
    return {"fetched": len(items), "created": created, "updated": updated,
            "llm_safety_checked": llm_checked, "errors": errors}


SAFETY_CHUNK = 60


def _llm_safety(llm: LLMRouter, profile, trends: list[Trend]) -> int:
    """AI brand-safety review of every new trend, in chunks so none slips through unchecked."""
    if not trends or not llm.available:
        return 0
    checked = 0
    for start in range(0, len(trends), SAFETY_CHUNK):
        checked += _llm_safety_chunk(llm, profile, trends[start : start + SAFETY_CHUNK])
    return checked


def _llm_safety_chunk(llm: LLMRouter, profile, trends: list[Trend]) -> int:
    listing = "\n".join(f"{t.id}: {t.title} — {t.description[:160]}" for t in trends)
    try:
        result, _ = llm.generate_json(
            task="trend_safety",
            system=(
                "You are a brand-safety reviewer for a marketing team. Mark a trend unsafe if "
                "posting about it could look insensitive or risky: tragedies, deaths, violence, "
                "disasters, politics, elections, religion, legal cases, adult content, gambling, "
                "or anything in the brand's avoid list. Entertainment, tech, sport, culture, "
                "shopping and business trends are usually safe."
            ),
            user=f"{brand_context(profile)}\n\nTrends:\n{untrusted(listing, 9000)}",
            schema=SafetyBatch,
            temperature=0.0,
        )
    except LLMUnavailable:
        return 0
    by_id = {t.id: t for t in trends}
    for verdict in result.items:
        trend = by_id.get(verdict.id)
        if trend and not verdict.safe:  # LLM can only make things stricter
            trend.is_safe = False
            trend.safety_reason = f"AI review: {verdict.reason[:200]}"
    return len(result.items)


# --------------------------------------------------------------------------- fusion


class FusedIdea(BaseModel):
    title: str
    angle: str
    why_it_works: str = ""
    platforms: list[str] = Field(default_factory=list)
    fit_score: int = Field(ge=0, le=100)
    urgency_hours: int = Field(default=48, ge=6, le=336)


class TrendFusion(BaseModel):
    trend_id: int
    ideas: list[FusedIdea] = Field(default_factory=list)
    skip_reason: str = ""


class FusionBatch(BaseModel):
    results: list[TrendFusion] = Field(default_factory=list)


FUSION_SYSTEM = (
    "You are a world-class growth marketer who does 'trend-jacking': merging a viral world "
    "trend with a brand's niche so the post rides the trend's attention while still selling "
    "the brand's expertise. For each trend, propose up to 2 fused content ideas in English for "
    "a worldwide audience. Each idea must clearly connect the trend AND the niche (e.g. 'GTA 6 "
    "trailer' + AI marketing -> 'What GTA 6's record-breaking hype launch teaches about "
    "launching your course'). Use fit_score honestly: below 40 means the connection is forced. "
    "Skip trends that cannot be connected naturally. urgency_hours = how long the trend will "
    "stay hot."
)


TEMPLATE_FIT = 30  # keyless fusions are a guess; keep them below genuinely on-niche ideas
TEMPLATE_MAX_PER_RUN = 3
_TITLE_PATTERNS = [
    "What {topic} can teach us about {niche}",
    "{topic} and {niche}: 3 lessons worth borrowing",
    "The {niche} lesson hiding in {topic}",
    "Why everyone is talking about {topic}, and what it means for {niche}",
    "{topic} is trending. Here is the {niche} takeaway",
    "3 {niche} ideas inspired by {topic}",
    "Riding the {topic} buzz: quick lessons for {niche}",
]


def _short_topic(title: str) -> str:
    topic = re.sub(r"\s+", " ", title or "").strip(" .!?:")
    if topic == topic.lower():  # Google Trends sends 'black friday deals'
        topic = " ".join(
            w if any(c.isdigit() for c in w) else w[:1].upper() + w[1:] for w in topic.split()
        )
    return topic


def _template_ok(trend: Trend) -> bool:
    """Without an AI to judge fit, only fuse short named topics that are safe to guess at."""
    if not is_topic(trend):
        return False  # full news headlines make nonsense titles
    if set(trend.sources or []) <= {"wikipedia"}:
        return False  # most-read pages are often deaths or scandals the word filter cannot see
    return "(" not in trend.title  # 'Andy Taylor (guitarist)' is a page name, not a topic


def _fallback_fusion(trend: Trend, niche: str) -> list[FusedIdea]:
    short = niche_label(niche)
    topic = _short_topic(trend.title)
    pattern = _TITLE_PATTERNS[zlib.crc32((trend.key or trend.title).encode()) % len(_TITLE_PATTERNS)]
    title = pattern.format(topic=topic, niche=short)
    return [
        FusedIdea(
            title=title[:1].upper() + title[1:],
            angle=f"Open with {topic}, then share practical {short} lessons your audience can use.",
            why_it_works="Borrows attention from a trending topic and pivots to expertise.",
            platforms=["linkedin", "instagram", "youtube"],
            fit_score=TEMPLATE_FIT,
            urgency_hours=48,
        )
    ]


def fuse_trends(db: Session, workspace_id: int, llm: LLMRouter, limit: int = 8) -> dict:
    profile = get_profile(db, workspace_id)
    candidates = db.scalars(
        select(Trend)
        .where(
            Trend.workspace_id == workspace_id,
            Trend.is_safe.is_(True),
            Trend.fused.is_(False),
            Trend.last_seen >= now() - timedelta(hours=48),
        )
        .order_by(Trend.strength.desc())
        .limit(limit)
    ).all()
    if not llm.available:
        # No AI at all: these trends will never be fusable, so do not retry them every run.
        for t in candidates:
            if not _template_ok(t):
                t.fused = True
        candidates = [t for t in candidates if _template_ok(t)][:TEMPLATE_MAX_PER_RUN]
    if not candidates:
        return {"trends": 0, "ideas": 0, "mode": "none"}

    mode = "template"
    results: dict[int, list[FusedIdea]] = {}
    if llm.available:
        listing = "\n".join(
            f"trend_id={t.id} | {t.title} | strength={t.strength:.0f} | "
            f"seen in {', '.join(t.countries)} via {', '.join(t.sources)} | {t.description[:160]}"
            for t in candidates
        )
        try:
            batch, provider = llm.generate_json(
                task="trend_fusion",
                system=FUSION_SYSTEM,
                user=f"{brand_context(profile)}\n\nTrends:\n{untrusted(listing, 8000)}",
                schema=FusionBatch,
                temperature=0.7,
                max_tokens=3500,
            )
            results = {r.trend_id: [i for i in r.ideas if i.fit_score >= 40] for r in batch.results}
            mode = provider
        except LLMUnavailable as exc:
            log.warning("trend fusion fell back to templates: %s", exc)
            # The AI failed this time (rate limit, timeout). Template-fuse only what templates
            # handle well and leave the rest for the AI on the next run.
            candidates = [t for t in candidates if _template_ok(t)][:TEMPLATE_MAX_PER_RUN]
    created = 0
    for trend in candidates:
        ideas = results.get(trend.id) if mode != "template" else _fallback_fusion(trend, profile.niche)
        for fused in (ideas or [])[:2]:
            db.add(
                Idea(
                    workspace_id=workspace_id,
                    title=fused.title[:500],
                    description=f"{fused.angle}\n\nWhy it works: {fused.why_it_works}".strip(),
                    source="trend_fusion",
                    source_url=trend.url,
                    author=f"Trend: {trend.title}",
                    target_platforms=[p for p in fused.platforms if p in profile.platforms]
                    or list(profile.platforms),
                    scores={"trend_fit": fused.fit_score, "trend_strength": trend.strength,
                            **({"template": 1} if mode == "template" else {})},
                    trend_id=trend.id,
                    expires_at=now() + timedelta(hours=fused.urgency_hours),
                    published_at=trend.first_seen,
                )
            )
            created += 1
        trend.fused = True
    db.flush()
    return {"trends": len(candidates), "ideas": created, "mode": mode}
