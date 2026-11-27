"""Automatic competitor discovery, daily monitoring, growth tracking and breakout detection."""

from __future__ import annotations

import logging
import re
import statistics
import zlib
from dataclasses import dataclass, field
from datetime import timedelta
from urllib.parse import urlparse

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.connectors.base import ChannelInfo, ConnectorError, NotConfigured
from app.connectors.hub import Hub
from app.llm.router import LLMRouter, LLMUnavailable, untrusted
from app.models import Competitor, CompetitorPost, CompetitorSnapshot, Idea
from app.services.common import brand_context, get_profile, now, profile_keywords

log = logging.getLogger(__name__)

SKIP_DOMAINS = {
    "wikipedia.org", "youtube.com", "instagram.com", "linkedin.com", "facebook.com",
    "twitter.com", "x.com", "reddit.com", "medium.com", "quora.com", "amazon.com", "forbes.com",
    "g2.com", "capterra.com", "github.com", "google.com", "apple.com", "tiktok.com",
    "pinterest.com", "nytimes.com", "bbc.co.uk", "cnn.com", "techcrunch.com", "theverge.com",
    "producthunt.com", "udemy.com", "coursera.org", "substack.com",
}
BIG_FOLLOWERS = 500_000


def domain_of(url: str) -> str:
    host = (urlparse(url if "://" in url else f"https://{url}").hostname or "").lower()
    return host.removeprefix("www.")


def _skip(domain: str) -> bool:
    return not domain or any(domain == d or domain.endswith("." + d) for d in SKIP_DOMAINS)


# --------------------------------------------------------------------------- discovery


class QueryPlan(BaseModel):
    web_queries: list[str] = Field(default_factory=list, max_length=8)
    youtube_queries: list[str] = Field(default_factory=list, max_length=4)


class CandidateVerdict(BaseModel):
    index: int
    is_competitor: bool
    tier: str = Field(pattern="^(direct|big|inspiration)$")
    reason: str = ""


class CandidateBatch(BaseModel):
    items: list[CandidateVerdict] = Field(default_factory=list)


@dataclass
class Candidate:
    name: str
    website: str = ""
    description: str = ""
    instagram: str = ""
    youtube_id: str = ""
    youtube_handle: str = ""
    linkedin: str = ""
    followers: int = 0
    evidence: list[str] = field(default_factory=list)


def _plan_queries(llm: LLMRouter, profile) -> QueryPlan:
    kws = profile_keywords(profile)
    fallback = QueryPlan(
        web_queries=[f"best {k} course" for k in kws[:2]]
        + [f"top {k} creators" for k in kws[:2]]
        + [f"{profile.niche} company"],
        youtube_queries=kws[:3],
    )
    if not llm.available:
        return fallback
    try:
        plan, _ = llm.generate_json(
            task="competitor_queries",
            system=(
                "You plan competitor research for a brand. Write web search queries that find "
                "companies, creators and educators competing for the same worldwide English-"
                "speaking audience (include the biggest players), and YouTube channel search "
                "queries for the niche."
            ),
            user=brand_context(profile),
            schema=QueryPlan,
            temperature=0.3,
        )
        return plan if plan.web_queries or plan.youtube_queries else fallback
    except LLMUnavailable:
        return fallback


def _existing_identity(db: Session, workspace_id: int) -> tuple[set, set, set]:
    rows = db.scalars(select(Competitor).where(Competitor.workspace_id == workspace_id)).all()
    return (
        {domain_of(c.website) for c in rows if c.website},
        {c.youtube_channel_id for c in rows if c.youtube_channel_id}
        | {c.youtube_handle.lower() for c in rows if c.youtube_handle},
        {c.instagram_username.lower() for c in rows if c.instagram_username},
    )


def discover_competitors(db: Session, workspace_id: int, hub: Hub, llm: LLMRouter) -> dict:
    profile = get_profile(db, workspace_id)
    db.commit()  # release the write lock (a new profile) before the network and AI calls below
    plan = _plan_queries(llm, profile)
    errors: list[str] = []
    candidates: list[Candidate] = []

    # 1) web search -> competitor websites -> social profiles
    domains: dict[str, str] = {}
    if getattr(hub.search, "configured", False):
        for q in plan.web_queries[:6]:
            try:
                for r in hub.search.search(q, limit=8):
                    d = domain_of(r.url)
                    if not _skip(d) and d not in domains:
                        domains[d] = r.url
            except ConnectorError as exc:
                errors.append(f"search: {exc}")
    for d, url in list(domains.items())[:15]:
        try:
            site = hub.web.profile(f"https://{d}/")
        except ConnectorError as exc:
            errors.append(f"web:{d}: {exc}")
            continue
        yt = site.youtube
        candidates.append(Candidate(
            name=(site.title or d).split("|")[0].split(" - ")[0].strip()[:200] or d,
            website=f"https://{d}", description=site.description or site.text[:300],
            instagram=site.instagram, linkedin=site.linkedin,
            youtube_id=yt if yt.startswith("UC") else "",
            youtube_handle=yt if yt.startswith("@") else "",
            evidence=[f"Found via web search: {url}"],
        ))

    # 2) YouTube channel search
    channels: list[ChannelInfo] = []
    for q in plan.youtube_queries[:3]:
        try:
            channels.extend(hub.youtube.search_channels(q, limit=8))
        except NotConfigured:
            break
        except ConnectorError as exc:
            errors.append(f"youtube: {exc}")
    for ch in channels:
        match = next(
            (c for c in candidates
             if c.youtube_id == ch.channel_id
             or (c.youtube_handle and c.youtube_handle.lower() == ch.handle.lower())),
            None,
        )
        if match:
            match.youtube_id, match.youtube_handle = ch.channel_id, ch.handle
            match.followers = max(match.followers, ch.subscribers)
        elif not any(c.youtube_id == ch.channel_id for c in candidates):
            candidates.append(Candidate(
                name=ch.title, description=ch.description[:300], youtube_id=ch.channel_id,
                youtube_handle=ch.handle, followers=ch.subscribers,
                evidence=[f"YouTube channel, {ch.subscribers:,} subscribers"],
            ))

    # 3) drop already-known (including ignored ones the user removed)
    known_domains, known_yt, known_ig = _existing_identity(db, workspace_id)
    fresh = [
        c for c in candidates
        if not (c.website and domain_of(c.website) in known_domains)
        and not (c.youtube_id and c.youtube_id in known_yt)
        and not (c.youtube_handle and c.youtube_handle.lower() in known_yt)
        and not (c.instagram and c.instagram.lower() in known_ig)
    ]

    # 4) verify Instagram audience size for the ones that list an account
    for c in fresh:
        if c.instagram:
            try:
                ig = hub.instagram.business_discovery(c.instagram, media_limit=1)
                if ig:
                    c.followers = max(c.followers, ig.followers)
            except ConnectorError:
                pass

    verdicts = _classify(llm, profile, fresh)
    limit_new = get_settings().max_new_competitors_per_run
    created = 0
    for idx, c in enumerate(fresh):
        verdict = verdicts.get(idx)
        if verdict is not None and not verdict.is_competitor:
            continue
        tier = verdict.tier if verdict else ("big" if c.followers >= BIG_FOLLOWERS else "direct")
        reason = verdict.reason if verdict else "; ".join(c.evidence)
        db.add(Competitor(
            workspace_id=workspace_id, name=c.name, website=c.website, tier=tier, source="ai",
            reason=reason[:1000], youtube_channel_id=c.youtube_id, youtube_handle=c.youtube_handle,
            instagram_username=c.instagram, linkedin_url=c.linkedin,
        ))
        created += 1
        if created >= limit_new:
            break
    db.flush()
    return {"candidates": len(candidates), "new": created, "errors": errors,
            "queries": plan.web_queries + plan.youtube_queries}


def _classify(llm: LLMRouter, profile, cands: list[Candidate]) -> dict[int, CandidateVerdict]:
    if not cands or not llm.available:
        return {}
    listing = "\n".join(
        f"[{i}] {c.name} | site={c.website or '-'} | youtube={c.youtube_handle or c.youtube_id or '-'}"
        f" | instagram={c.instagram or '-'} | audience={c.followers:,} | {c.description[:200]}"
        for i, c in enumerate(cands)
    )
    try:
        batch, _ = llm.generate_json(
            task="competitor_classify",
            system=(
                "Decide which candidates compete with the brand for the same audience's "
                "attention. tier: 'direct' = same niche and similar scale, 'big' = market leader "
                "with a large audience, 'inspiration' = adjacent niche whose content style is "
                "worth tracking. Reject news outlets, marketplaces, directories and unrelated "
                "sites. Give a one-sentence reason."
            ),
            user=f"{brand_context(profile)}\n\nCandidates:\n{untrusted(listing, 8000)}",
            schema=CandidateBatch,
            temperature=0.1,
        )
    except LLMUnavailable:
        return {}
    return {v.index: v for v in batch.items}


# --------------------------------------------------------------------------- monitoring


class BreakoutInsight(BaseModel):
    post_id: int
    why_it_worked: str
    our_idea_title: str
    our_idea_angle: str


class BreakoutBatch(BaseModel):
    items: list[BreakoutInsight] = Field(default_factory=list)


def _upsert_post(db: Session, competitor: Competitor, platform: str, **data) -> CompetitorPost:
    post = db.scalar(
        select(CompetitorPost).where(
            CompetitorPost.competitor_id == competitor.id,
            CompetitorPost.platform == platform,
            CompetitorPost.external_id == data["external_id"],
        )
    )
    if post is None:
        post = CompetitorPost(competitor_id=competitor.id, platform=platform, **data)
        db.add(post)
    else:
        for key in ("views", "likes", "comments", "title"):
            setattr(post, key, data[key])
        post.captured_at = now()
    return post


def _post_metric(post: CompetitorPost) -> float:
    if post.platform == "youtube" and post.views:
        return float(post.views)
    return float(post.likes + post.comments * 3)


def detect_breakouts(db: Session, competitor: Competitor, ratio_threshold: float) -> list[CompetitorPost]:
    new_breakouts: list[CompetitorPost] = []
    cutoff = now() - timedelta(days=60)
    for platform in ("youtube", "instagram"):
        posts = db.scalars(
            select(CompetitorPost).where(
                CompetitorPost.competitor_id == competitor.id,
                CompetitorPost.platform == platform,
                CompetitorPost.published_at >= cutoff,
            )
        ).all()
        if len(posts) < 5:
            continue
        median = statistics.median(_post_metric(p) for p in posts) or 1.0
        for p in posts:
            ratio = round(_post_metric(p) / median, 2)
            p.breakout_ratio = ratio
            recent = p.published_at and p.published_at >= now() - timedelta(days=30)
            if ratio >= ratio_threshold and recent and not p.is_breakout:
                p.is_breakout = True
                new_breakouts.append(p)
    return new_breakouts


def monitor_competitors(db: Session, workspace_id: int, hub: Hub, llm: LLMRouter) -> dict:
    profile = get_profile(db, workspace_id)
    competitors = db.scalars(
        select(Competitor).where(
            Competitor.workspace_id == workspace_id, Competitor.status == "active"
        )
    ).all()
    errors: list[str] = []
    breakouts: list[tuple[Competitor, CompetitorPost]] = []
    db.commit()  # get_profile may have created the profile; never hold the write lock while fetching
    for comp in competitors:
        name = comp.name
        try:
            _monitor_youtube(db, comp, hub, errors)
            db.commit()  # save the YouTube results before the Instagram fetch goes out
            _monitor_instagram(db, comp, hub, errors)
            db.flush()
            for post in detect_breakouts(db, comp, get_settings().breakout_ratio):
                breakouts.append((comp, post))
            comp.last_checked_at = now()
            # Save each competitor straight away: the next one is fetched over the network, and
            # the owner's own clicks must not wait for that.
            db.commit()
        except Exception as exc:  # one odd reply must not stop the check of every other competitor
            db.rollback()
            log.warning("Competitor check failed for %s", name, exc_info=True)
            errors.append(f"{name}: could not be checked ({type(exc).__name__})")
    ideas = _breakouts_to_ideas(db, workspace_id, llm, profile, breakouts)
    return {"competitors": len(competitors), "breakouts": len(breakouts), "ideas": ideas,
            "errors": errors}


def _monitor_youtube(db: Session, comp: Competitor, hub: Hub, errors: list[str]) -> None:
    ref = comp.youtube_channel_id or comp.youtube_handle
    if not ref:
        return
    try:
        channel = hub.youtube.channel_by_handle(ref)
        if channel is None:
            return
        # Fetch everything first; writes come after, so no write is open during the fetch.
        try:
            videos = list(hub.youtube.recent_videos(channel.uploads_playlist, limit=15))
        except NotConfigured:
            raise
        except ConnectorError as exc:  # keep the channel numbers even if the video list fails
            errors.append(f"youtube:{comp.name}: {exc}")
            videos = []
        comp.youtube_channel_id = channel.channel_id
        comp.youtube_handle = comp.youtube_handle or channel.handle
        db.add(CompetitorSnapshot(
            competitor_id=comp.id, platform="youtube", followers=channel.subscribers,
            posts_count=channel.video_count, total_views=channel.view_count,
        ))
        for v in videos:
            _upsert_post(
                db, comp, "youtube", external_id=v.video_id, title=v.title, url=v.url,
                media_type="short" if 0 < v.duration_seconds <= 180 else "video",
                published_at=v.published_at, views=v.views, likes=v.likes, comments=v.comments,
            )
    except NotConfigured:
        return
    except ConnectorError as exc:
        errors.append(f"youtube:{comp.name}: {exc}")


def _monitor_instagram(db: Session, comp: Competitor, hub: Hub, errors: list[str]) -> None:
    if not comp.instagram_username:
        return
    try:
        profile = hub.instagram.business_discovery(comp.instagram_username, media_limit=20)
    except NotConfigured:
        return
    except ConnectorError as exc:
        errors.append(f"instagram:{comp.name}: {exc}")
        return
    if profile is None:
        return
    db.add(CompetitorSnapshot(
        competitor_id=comp.id, platform="instagram", followers=profile.followers,
        posts_count=profile.media_count,
    ))
    for m in profile.media:
        _upsert_post(
            db, comp, "instagram", external_id=m.id, title=m.caption[:500], url=m.permalink,
            media_type=m.media_type.lower(), published_at=m.timestamp, views=m.views,
            likes=m.like_count, comments=m.comments_count,
        )


def _breakouts_to_ideas(db, workspace_id, llm, profile, breakouts) -> int:
    if not breakouts:
        return 0
    insights: dict[int, BreakoutInsight] = {}
    if llm.available:
        listing = "\n".join(
            f"post_id={p.id} | {c.name} ({p.platform}, {p.media_type}) | {p.breakout_ratio}x "
            f"their median | views={p.views} likes={p.likes} comments={p.comments} | {p.title[:300]}"
            for c, p in breakouts
        )
        try:
            batch, _ = llm.generate_json(
                task="breakout_analysis",
                system=(
                    "You analyse competitor posts that performed far above that competitor's "
                    "normal level. Explain in one or two sentences why it likely worked (hook, "
                    "format, topic, timing). Then propose an ORIGINAL idea for our brand that "
                    "captures the same demand without copying."
                ),
                user=f"{brand_context(profile)}\n\nBreakout posts:\n{untrusted(listing, 8000)}",
                schema=BreakoutBatch,
                temperature=0.6,
            )
            insights = {i.post_id: i for i in batch.items}
        except LLMUnavailable:
            pass
    for comp, post in breakouts:
        ins = insights.get(post.id)
        why = ins.why_it_worked if ins else (
            f"Performed {post.breakout_ratio}x above {comp.name}'s usual {post.platform} results."
        )
        post.analysis = why  # the competitor signal lives on the post, shown on its own
        db.add(Idea(
            workspace_id=workspace_id,
            title=(ins.our_idea_title if ins else keyless_idea_title(post, profile))[:500],
            description=(
                f"{ins.our_idea_angle}\n\nWhy a similar post did well: {why}" if ins
                else keyless_idea_angle(post, profile)
            ),
            source="competitor",
            source_url=post.url,
            author=comp.name,
            views=post.views, likes=post.likes, comments=post.comments,
            published_at=post.published_at,
            competitor_post_id=post.id,
            scores={"breakout_ratio": post.breakout_ratio},
            target_platforms=[post.platform],
        ))
    db.flush()
    return len(breakouts)


# --------------------------------------------------------------------------- ideas without AI

_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.I)
_TAG_RE = re.compile(r"(?<!\w)[#@][\w.]+", re.U)
# Emoji, pictographs, dingbats, flags and joiners.
_EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF"
    "\u2190-\u21FF\u2B00-\u2BFF\uFE0F\u200D\u20E3]+"
)
_SUFFIX_RE = re.compile(r"\s+[|\u2022\u00b7]\s+.*$|\s+[-\u2013\u2014]\s+[^-\u2013\u2014]{1,30}$")

_KEYLESS_TITLES = (
    "{topic}: what actually works for {audience}",
    "The simple guide to {topic}",
    "{topic}, explained for {audience}",
    "What most people get wrong about {topic}",
    "{topic}: lessons you can use today",
)


def _topic_from_title(raw: str, max_len: int = 80) -> str:
    """The competitor's subject in plain words, without hashtags, mentions, links or emoji."""
    text = _URL_RE.sub(" ", raw or "")
    text = text.splitlines()[0] if text.strip() else ""
    text = _EMOJI_RE.sub(" ", _TAG_RE.sub(" ", text))
    text = _SUFFIX_RE.sub("", text)
    text = re.sub(r"\s+", " ", text).strip(" .,:;!?-\u2013\u2014|\"'")
    if len(text) > max_len:
        text = text[:max_len].rsplit(" ", 1)[0].rstrip(",:;-")
    return text


def _short_audience(profile) -> str:
    audience = (getattr(profile, "audience", "") or "").split(",")[0].strip()
    words = audience.split()
    return audience.lower() if audience and len(words) <= 4 else "your audience"


def keyless_idea_title(post: CompetitorPost, profile) -> str:
    """A natural, original-sounding idea title when no AI key is set."""
    topic = _topic_from_title(post.title)
    niche = (getattr(profile, "niche", "") or "").split(",")[0].strip()
    if not topic:
        topic = niche or "this topic"
    pick = zlib.crc32(f"{post.id}:{post.external_id}".encode())
    title = _KEYLESS_TITLES[pick % len(_KEYLESS_TITLES)].format(
        topic=topic, audience=_short_audience(profile))
    return title[0].upper() + title[1:]


def keyless_idea_angle(post: CompetitorPost, profile) -> str:
    fmt = {"short": "short video", "video": "video", "reel": "reel",
           "carousel_album": "carousel"}.get((post.media_type or "").lower(), "post")
    return (
        f"A {fmt} on this subject is getting far more attention than usual. "
        f"Make your own version for {_short_audience(profile)}: add your experience, "
        "a real example and one clear takeaway. Do not copy the original wording."
    )


def growth_summary(db: Session, competitor: Competitor) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for platform in ("youtube", "instagram"):
        snaps = db.scalars(
            select(CompetitorSnapshot)
            .where(CompetitorSnapshot.competitor_id == competitor.id,
                   CompetitorSnapshot.platform == platform)
            .order_by(CompetitorSnapshot.captured_at.desc())
        ).all()
        if not snaps:
            continue
        latest = snaps[0]
        week_ago = next(
            (s for s in snaps if s.captured_at <= latest.captured_at - timedelta(days=6)), None
        )
        growth = None
        if week_ago and week_ago.followers:
            growth = round((latest.followers - week_ago.followers) / week_ago.followers * 100, 2)
        out[platform] = {
            "followers": latest.followers,
            "posts": latest.posts_count,
            "weekly_growth_pct": growth,
            "captured_at": latest.captured_at.isoformat() + "Z",  # stored as naive UTC
        }
    return out


_YT_CHANNEL_ID = re.compile(r"UC[A-Za-z0-9_-]{20,}")
_YT_NOT_A_CHANNEL = {"watch", "shorts", "playlist", "results", "feed", "embed", "live", "hashtag"}


def _clean_handle(value: str, prefix: str = "") -> str:
    """Turn a pasted handle or profile link into what the connectors expect.

    YouTube (prefix "@"): "@name", a channel id "UC...", or a link such as
    youtube.com/@name, youtube.com/channel/UC..., youtube.com/c/Name or youtube.com/user/name
    (the last two are older link styles; we try them as handles). Instagram: the username.
    """
    value = (value or "").strip()
    host_path = re.sub(r"^[a-z]+://", "", value, flags=re.I)
    host, _, path = host_path.partition("/")
    host = host.lower().removeprefix("www.").removeprefix("m.")
    is_link = "/" in host_path and "." in host
    if not is_link:
        segments = [host_path.split("?")[0].split("#")[0].strip("/")]
    else:
        segments = [s for s in path.split("?")[0].split("#")[0].split("/") if s]
    if not segments or not segments[0] or host == "youtu.be":
        return ""
    if prefix == "@":
        first = segments[0]
        if is_link and first.lower() in {"channel", "c", "user"} and len(segments) == 1:
            return ""  # the link stops before the channel name
        if is_link and first.lower() == "channel":
            return segments[1] if _YT_CHANNEL_ID.fullmatch(segments[1]) else ""
        if is_link and first.lower() in {"c", "user"}:
            log.info("older YouTube link style /%s/%s; trying it as a handle", first, segments[1])
            first = segments[1]
        elif is_link and first.lower() in _YT_NOT_A_CHANNEL:
            return ""  # a video or search link, not a channel
        if _YT_CHANNEL_ID.fullmatch(first):
            return first
        return first if first.startswith("@") else "@" + first
    value = segments[0]
    if prefix and not value.startswith(prefix):
        value = prefix + value
    return value.lstrip("@") if not prefix else value


def add_manual_competitor(
    db: Session, workspace_id: int, hub: Hub, *, name: str, website: str = "",
    youtube: str = "", instagram: str = "", linkedin_url: str = "", tier: str = "direct",
) -> Competitor:
    """Add a competitor by hand; fills missing social links from the website where possible."""
    website = website.strip()
    if website and not website.startswith(("http://", "https://")):
        website = "https://" + website
    yt = _clean_handle(youtube, prefix="@") if youtube else ""
    ig = _clean_handle(instagram) if instagram else ""
    if website and (not yt or not ig):
        try:
            site = hub.web.profile(website)
            yt = yt or site.youtube
            ig = ig or site.instagram
            linkedin_url = linkedin_url or site.linkedin
        except ConnectorError as exc:
            log.info("could not read competitor website %s: %s", website, exc)
    comp = Competitor(
        workspace_id=workspace_id, name=name.strip()[:200], website=website,
        tier=tier if tier in {"direct", "big", "inspiration"} else "direct", source="manual",
        reason="Added manually",
        youtube_channel_id=yt if yt.startswith("UC") else "",
        youtube_handle=yt if yt.startswith("@") else "",
        instagram_username=ig, linkedin_url=linkedin_url,
    )
    db.add(comp)
    db.flush()
    return comp
