"""Shared helpers for services."""

from __future__ import annotations

import re
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BrandProfile

DEFAULT_KEYWORDS = [
    "AI tools",
    "AI automation",
    "ChatGPT",
    "generative AI",
    "digital marketing",
    "content creation",
    "productivity",
]

DEFAULT_WEIGHTS = {
    "relevance": 0.25,
    "search_demand": 0.20,
    "engagement": 0.20,
    "commercial": 0.15,
    "freshness": 0.10,
    "evergreen": 0.10,
    "past_performance": 0.15,
}

PLATFORMS = ("youtube", "instagram", "linkedin")
DEFAULT_NICHE = "AI tools, automation and marketing"


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def naive_utc(value: datetime) -> datetime:
    """Stored times are UTC without a zone. "10:00+05:30" from the browser becomes 04:30, not 10:00."""
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def normalize_key(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower())).strip()[:200]


def get_profile(db: Session, workspace_id: int) -> BrandProfile:
    profile = db.scalar(select(BrandProfile).where(BrandProfile.workspace_id == workspace_id))
    if profile is None:
        profile = BrandProfile(workspace_id=workspace_id, keywords=list(DEFAULT_KEYWORDS))
        db.add(profile)
        db.flush()
    return profile


def _niche_parts(niche: str) -> list[str]:
    parts = re.split(r"[,/;]| and | for ", niche or "")
    return [p.strip() for p in parts if p.strip()]


def profile_keywords(profile: BrandProfile) -> list[str]:
    """Keywords that drive research and scoring.

    New workspaces start with AI-themed starter keywords that match the default niche. Once the
    owner sets their own niche, those starter keywords no longer apply: they are replaced by
    keywords taken from the niche, while any keyword the owner typed is kept.
    """
    keywords = [k.strip() for k in (profile.keywords or []) if k and k.strip()]
    niche = (profile.niche or "").strip()
    own_niche = bool(niche) and niche.lower() != DEFAULT_NICHE.lower()
    defaults = {k.lower() for k in DEFAULT_KEYWORDS}
    if own_niche and defaults <= {k.lower() for k in keywords}:
        typed = [k for k in keywords if k.lower() not in defaults]
        return list(dict.fromkeys(typed + _niche_parts(niche)))
    if keywords:
        return keywords
    return _niche_parts(niche) or list(DEFAULT_KEYWORDS)


def lower_first(text: str) -> str:
    """'Creators' -> 'creators' but keep 'AI tools' and 'SaaS founders' as they are."""
    if len(text) > 1 and text[0].isupper() and text[1].islower():
        return text[0].lower() + text[1:]
    return text


def niche_label(niche: str) -> str:
    """A short label for the niche: 'digital marketing for small businesses' -> 'digital marketing'."""
    label = re.split(r"[,;(/]| for | to | in | with ", niche or "", maxsplit=1)[0].strip()
    words = label.split()
    if len(words) > 4:
        label = " ".join(words[:3])
    return lower_first(label) or "your niche"


def audience_label(audience: str) -> str:
    """'Creators, marketers, founders and professionals worldwide' -> 'creators and marketers'."""
    text = re.sub(r"\b(worldwide|globally|around the world)\b", "", audience or "", flags=re.I)
    parts = [lower_first(p.strip()) for p in re.split(r",| and | & ", text) if p.strip()]
    if not parts:
        return "people like you"
    return " and ".join(parts[:2]) if len(parts) > 1 else parts[0]


def scoring_weights(profile: BrandProfile) -> dict[str, float]:
    weights = {**DEFAULT_WEIGHTS, **(profile.scoring_weights or {})}
    weights = {k: max(0.0, float(v)) for k, v in weights.items() if k in DEFAULT_WEIGHTS}
    total = sum(weights.values()) or 1.0
    return {k: v / total for k, v in weights.items()}


def target_markets(profile: BrandProfile, global_markets: list[str]) -> list[str]:
    countries = [c.upper() for c in (profile.target_countries or ["GLOBAL"])]
    if "GLOBAL" in countries or not countries:
        rest = [c for c in countries if c != "GLOBAL"]
        return list(dict.fromkeys(global_markets + rest))
    return countries


def brand_context(profile: BrandProfile) -> str:
    countries = ", ".join(profile.target_countries or ["GLOBAL"])
    return (
        f"Brand: {profile.brand_name}\n"
        f"Niche: {profile.niche}\n"
        f"Offerings: {profile.offerings}\n"
        f"Audience: {profile.audience}\n"
        f"Target markets: {countries} (GLOBAL = worldwide English-speaking audience)\n"
        f"Language: English\n"
        f"Tone: {profile.tone}\n"
        f"Topics to avoid: {', '.join(profile.avoid_topics or []) or 'none'}\n"
        f"Platforms: {', '.join(profile.platforms or PLATFORMS)}"
    )
