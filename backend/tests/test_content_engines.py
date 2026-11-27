"""Content group: keyless briefs that are ready to post, safe research, no placeholder links."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.connectors import public_feeds
from app.connectors.base import NewsItem
from app.connectors.hub import demo_hub
from app.llm.router import LLMRouter
from app.models import Idea, Trend
from app.services import briefs, learning, news, scoring, trends
from app.services.common import (
    DEFAULT_KEYWORDS,
    audience_label,
    get_profile,
    niche_label,
    now,
    profile_keywords,
)
from tests.conftest import FakeProvider

NO_LLM = LLMRouter([])
ALL_FORMATS = [(p, f) for p, fs in briefs.FORMATS.items() for f in fs]


def _idea(db, ws, title, source="manual", **kw):
    idea = Idea(workspace_id=ws, title=title, source=source, **kw)
    db.add(idea)
    db.flush()
    return idea


def _trend_idea(db, ws, topic="GTA 6"):
    trend = Trend(workspace_id=ws, key=topic.lower(), title=topic, sources=["google_trends"],
                  strength=90, is_safe=True)
    db.add(trend)
    db.flush()
    trends.fuse_trends(db, ws, NO_LLM)
    return db.scalars(select(Idea).where(Idea.trend_id == trend.id)).one()


def _brief_json(brief) -> str:
    return json.dumps({
        "title": brief.title, "hook": brief.hook, "body": brief.body, "cta": brief.cta,
        "hashtags": brief.hashtags, "image_prompts": brief.image_prompts,
        "carousel_slides": brief.carousel_slides, "video_brief": brief.video_brief,
        "tracking_url": brief.tracking_url,
    })


# --------------------------------------------------------------------------- links


@pytest.mark.parametrize("platform,fmt", ALL_FORMATS)
def test_no_placeholder_link_when_website_empty(db, workspace, platform, fmt):
    assert get_profile(db, workspace.id).website_url == ""
    idea = _trend_idea(db, workspace.id)
    brief = briefs.generate_brief(db, workspace.id, idea, platform, fmt, NO_LLM)
    text = _brief_json(brief)
    assert "example.com" not in text and "http" not in brief.cta + brief.body + brief.hook
    assert brief.tracking_url == ""
    assert any("No website set in Settings" in w for w in brief.warnings)
    assert brief.cta.strip()  # still a call to action, just without a URL
    for scene in (brief.video_brief or {}).get("scenes", []):
        assert "http" not in scene["voiceover"]


def test_ai_brief_without_website_drops_link_placeholder(db, workspace, fake_llm):
    idea = _idea(db, workspace.id, "AI agents explained")
    fake_llm({"BriefDraft": lambda user: {
        "title": "T", "hook": "H", "body": "See https://example.com/x for more.",
        "cta": "Join the workshop: {link}", "hashtags": ["#A", "#B", "#C"],
        "video_brief": {"scenes": [{"voiceover": "Go to https://example.com now"}]},
    }})
    from app.llm.router import get_llm

    brief = briefs.generate_brief(db, workspace.id, idea, "youtube", "short", get_llm())
    assert "example.com" not in _brief_json(brief) and "{link}" not in brief.cta
    assert brief.cta == "Join the workshop" and brief.tracking_url == ""


@pytest.mark.parametrize("platform,fmt", [("linkedin", "text_post"), ("youtube", "short"),
                                          ("youtube", "long_video"), ("instagram", "reel")])
def test_link_present_when_website_set(db, workspace, platform, fmt):
    get_profile(db, workspace.id).website_url = "harvionyx.com/courses"
    idea = _trend_idea(db, workspace.id)
    brief = briefs.generate_brief(db, workspace.id, idea, platform, fmt, NO_LLM)
    assert brief.tracking_url.startswith("https://harvionyx.com/courses?utm_source=" + platform)
    assert not any("No website" in w for w in brief.warnings)
    if platform == "instagram":
        assert "http" not in brief.cta and "link in bio" in brief.cta.lower()
    else:
        assert brief.tracking_url in f"{brief.cta}\n{brief.body}"
    if fmt != "text_post":
        spoken = " ".join(s["voiceover"] for s in brief.video_brief["scenes"])
        assert "http" not in spoken  # the URL is never read aloud
        assert ("link in bio" if platform == "instagram" else "link in the description") in spoken


# --------------------------------------------------------------------------- template quality


def test_platform_variants_differ(db, workspace):
    idea = _trend_idea(db, workspace.id)
    li = briefs.generate_brief(db, workspace.id, idea, "linkedin", "text_post", NO_LLM)
    ig = briefs.generate_brief(db, workspace.id, idea, "instagram", "carousel", NO_LLM)
    yt = briefs.generate_brief(db, workspace.id, idea, "youtube", "short", NO_LLM)
    assert len({li.hook, ig.hook, yt.hook}) == 3
    assert len({li.body, ig.body, yt.body}) == 3
    assert len({li.title, ig.title, yt.title}) == 3
    assert len(li.hashtags) == 3 and 8 <= len(ig.hashtags) <= 12 and "#Shorts" in yt.hashtags
    assert "\n\n" in li.body and li.body.count("→") >= 3  # line breaks, scannable
    assert len(yt.title) <= 100 and yt.video_brief["duration"] == "30-45 seconds"


def test_template_reads_like_a_finished_post(db, workspace):
    idea = _idea(db, workspace.id, "Our take on: 10 AI tools that replace a marketing team",
                 source="competitor", author="AI Explained Daily",
                 description="Create an original, better version.\n\nCompetitor signal: Performed "
                             "4.02x above AI Explained Daily's usual youtube results.")
    for platform, fmt in ALL_FORMATS:
        brief = briefs.generate_brief(db, workspace.id, idea, platform, fmt, NO_LLM)
        text = _brief_json(brief)
        for leak in ("Competitor signal", "Why it works", "AI Explained Daily", "Our take on",
                     "Step 1", "plain English"):
            assert leak not in text, (platform, fmt, leak)
        copy = f"{brief.title} {brief.hook} {brief.body} {brief.cta}"
        copy += " ".join(f"{s['headline']} {s['body']}" for s in brief.carousel_slides)
        assert "[" not in copy and "{" not in copy, (platform, fmt)  # no unfilled placeholders
        assert brief.generated_by == "template"
        assert any("built-in template" in w for w in brief.warnings)
        body_lines = [ln for ln in brief.body.splitlines() if ln.strip()]
        assert len(body_lines) >= 4


def test_carousel_slides_have_headline_and_body(db, workspace):
    idea = _trend_idea(db, workspace.id, "Champions League")
    for platform in ("linkedin", "instagram"):
        brief = briefs.generate_brief(db, workspace.id, idea, platform, "carousel", NO_LLM)
        slides = brief.carousel_slides
        assert 6 <= len(slides) <= 8
        assert all(s["headline"] and s["body"] and s["image_prompt"] for s in slides)
        assert len({s["image_prompt"] for s in slides}) == len(slides)  # slide-specific prompts


def test_video_text_is_never_cut_mid_word(db, workspace):
    long_title = "How small businesses use AI automation to save ten hours every single week in 2026"
    idea = _idea(db, workspace.id, long_title, source="news")
    for fmt in ("short", "long_video"):
        brief = briefs.generate_brief(db, workspace.id, idea, "youtube", fmt, NO_LLM)
        words = set(re.findall(r"\w+", long_title + " " + brief.body + " " + " ".join(
            s["voiceover"] for s in brief.video_brief["scenes"])))
        words |= set(re.findall(r"\w+", " ".join(h for h, _ in briefs._LESSONS["news"])))
        for scene in brief.video_brief["scenes"]:
            assert len(scene["on_screen_text"]) <= 40
            for w in re.findall(r"\w+", scene["on_screen_text"]):
                assert w in words or w in {"Link", "in", "the", "description", "Follow", "Harvionyx"}, w
        assert not brief.title.endswith(("for", "the", "to", "in"))


def test_hashtags_follow_the_niche(db, workspace):
    p = get_profile(db, workspace.id)
    p.niche = "Fitness coaching for busy parents"
    p.audience = "Busy parents worldwide"
    idea = _idea(db, workspace.id, "Simple home workouts", source="manual")
    brief = briefs.generate_brief(db, workspace.id, idea, "instagram", "carousel", NO_LLM)
    assert "#FitnessCoaching" in brief.hashtags and 8 <= len(brief.hashtags) <= 12
    assert not {"#AI", "#Automation", "#ChatGPT"} & set(brief.hashtags)
    assert "fitness coaching" in brief.body.lower() or "busy parents" in brief.body.lower()


def test_cta_matches_offerings(db, workspace):
    p = get_profile(db, workspace.id)
    p.offerings = "1:1 consulting and done-for-you services"
    idea = _idea(db, workspace.id, "Better client onboarding")
    brief = briefs.generate_brief(db, workspace.id, idea, "linkedin", "text_post", NO_LLM)
    assert "Book a free call" in brief.cta


def test_labels():
    assert niche_label("digital marketing for small businesses") == "digital marketing"
    assert niche_label("AI tools, automation and marketing") == "AI tools"
    assert audience_label("Creators, marketers, founders and professionals worldwide") == \
        "creators and marketers"
    assert briefs._clip("one two three four", 9) == "one two"


# --------------------------------------------------------------------------- trend titles + scoring


def test_template_trend_titles_vary_and_use_short_niche(db, workspace):
    get_profile(db, workspace.id).niche = "digital marketing for small businesses"
    topics = ["GTA 6", "World Cup final", "Black Friday deals", "Champions League", "iPhone 18",
              "Avengers Doomsday", "Miss Universe", "Diwali sales"]
    titles = [trends._fallback_fusion(Trend(key=t.lower(), title=t), get_profile(db, workspace.id).niche)[0].title
              for t in topics]
    assert len({re.sub("|".join(map(re.escape, topics)), "X", t) for t in titles}) >= 4
    assert all("small businesses" not in t and "digital marketing" in t for t in titles)
    assert all("What the " not in t and "hype teaches" not in t for t in titles)
    # Stable: the same trend gets the same title on every run.
    again = trends._fallback_fusion(Trend(key="gta 6", title="GTA 6"), "digital marketing")[0].title
    assert again == titles[0]


def test_template_fusion_skips_wikipedia_and_page_names(db, workspace):
    db.add_all([
        Trend(workspace_id=workspace.id, key="a", title="Andy Taylor (guitarist)",
              sources=["google_trends"], strength=99, is_safe=True),
        Trend(workspace_id=workspace.id, key="b", title="Some Person", sources=["wikipedia"],
              strength=98, is_safe=True),
        Trend(workspace_id=workspace.id, key="c", title="GTA 6", sources=["google_trends"],
              strength=50, is_safe=True),
    ])
    db.flush()
    result = trends.fuse_trends(db, workspace.id, NO_LLM)
    assert result["ideas"] == 1
    idea = db.scalars(select(Idea)).one()
    assert "GTA 6" in idea.title and idea.scores["template"] == 1
    assert idea.scores["trend_fit"] == trends.TEMPLATE_FIT


def test_llm_failure_does_not_template_fuse_headlines(db, workspace):
    db.add_all([
        Trend(workspace_id=workspace.id, key="h", title="Company announces quarterly results beat forecasts",
              sources=["google_news"], strength=95, is_safe=True),
        Trend(workspace_id=workspace.id, key="w", title="World Cup final", sources=["google_trends"],
              strength=80, is_safe=True),
    ])
    db.flush()
    failing = LLMRouter([FakeProvider(fail=True)])
    result = trends.fuse_trends(db, workspace.id, failing)
    assert result["mode"] == "template" and result["ideas"] == 1
    assert "World Cup final" in db.scalars(select(Idea)).one().title
    headline = db.scalar(select(Trend).where(Trend.key == "h"))
    assert not headline.fused  # left for the AI on the next run


def test_keyless_scoring_keeps_on_niche_news_above_template_trends(db, workspace):
    news_idea = _idea(db, workspace.id, "How small businesses use AI automation for content creation",
                      source="news", published_at=now() - timedelta(hours=6))
    fused = []
    for n, topic in enumerate(["GTA 6", "World Cup final", "Black Friday deals", "Champions League",
                               "Miss Universe"]):
        db.add(Trend(workspace_id=workspace.id, key=f"t{n}", title=topic, sources=["google_trends"],
                     strength=100, is_safe=True))
    db.flush()
    for _ in range(3):
        trends.fuse_trends(db, workspace.id, NO_LLM)
    fused = db.scalars(select(Idea).where(Idea.source == "trend_fusion")).all()
    assert len(fused) == 5
    scoring.score_new_ideas(db, workspace.id, NO_LLM)
    assert all(news_idea.priority_score > f.priority_score for f in fused)
    top = scoring.top_ideas(db, workspace.id)
    assert top[0].id == news_idea.id
    assert sum(1 for i in top if i.source == "trend_fusion") <= scoring.MAX_TEMPLATE_IN_TOP


def test_niche_change_replaces_default_keywords(db, workspace):
    p = get_profile(db, workspace.id)
    assert profile_keywords(p) == DEFAULT_KEYWORDS
    p.niche = "digital marketing for small businesses"
    kws = profile_keywords(p)
    assert "ChatGPT" not in kws and "digital marketing" in kws and "small businesses" in kws
    p.keywords = [*DEFAULT_KEYWORDS, "local SEO"]  # owner added one of their own
    assert profile_keywords(p)[0] == "local SEO" and "AI tools" not in profile_keywords(p)
    p.keywords = ["Google Ads", "AI tools"]  # owner's own list: kept exactly
    assert profile_keywords(p) == ["Google Ads", "AI tools"]


# --------------------------------------------------------------------------- safety


class _Feeds:
    def __init__(self, items):
        self.items = items

    def google_news_search(self, query, country="GLOBAL", limit=20):
        return self.items

    def rss(self, url, limit=20):
        raise KeyError("items")  # unexpected response shape


def _news_items():
    t = now() - timedelta(hours=2)
    return [
        NewsItem("Big lawsuit filed against marketing agency", "https://n.test/1", "X", "", t),
        NewsItem("New crypto marketing tool launches", "https://n.test/2", "X", "", t),
        NewsItem("New email marketing tool launches", "https://n.test/3", "X", "", t),
    ]


def test_news_ideas_pass_safety_and_avoid_list(db, workspace):
    p = get_profile(db, workspace.id)
    p.avoid_topics = ["crypto"]
    p.rss_feeds = ["https://feed.test/rss"]
    hub = demo_hub()
    hub.feeds = _Feeds(_news_items())
    result = news.collect_news(db, workspace.id, hub)
    titles = [i.title for i in db.scalars(select(Idea).where(Idea.source == "news"))]
    assert titles == ["New email marketing tool launches"]
    assert result["blocked"] == 2
    assert any(e.startswith("rss:") for e in result["errors"])  # one bad source, not the whole job


def test_scoring_rejects_unsafe_outside_ideas_but_not_owner_ideas(db, workspace):
    get_profile(db, workspace.id).avoid_topics = ["crypto"]
    comp = _idea(db, workspace.id, "Our take on: why the crypto crash matters", source="competitor")
    learn = _idea(db, workspace.id, "Election week content plan", source="ai_learning")
    mine = _idea(db, workspace.id, "My crypto story", source="manual")
    result = scoring.score_new_ideas(db, workspace.id, NO_LLM)
    assert comp.status == "rejected" and learn.status == "rejected" and result["blocked"] == 2
    assert "safety filter" in comp.ai_summary
    assert mine.status == "scored"


def test_trend_source_crash_fails_only_that_source(db, workspace):
    hub = demo_hub()

    def boom():
        raise ValueError("not JSON")

    hub.feeds.wikipedia_top = boom
    stats = trends.collect_trends(db, workspace.id, hub, NO_LLM)
    assert stats["created"] > 0 and any(e.startswith("wikipedia") for e in stats["errors"])


def test_llm_safety_reviews_every_trend_in_chunks(db, workspace, fake_llm):
    rows = [Trend(workspace_id=workspace.id, key=f"k{n}", title=f"Topic {n}", is_safe=True)
            for n in range(130)]
    db.add_all(rows)
    db.flush()

    def verdicts(user):
        ids = [int(m) for m in re.findall(r"^(\d+):", user, re.M)]
        return {"items": [{"id": i, "safe": i != rows[-1].id, "reason": "r"} for i in ids]}

    provider = fake_llm({"SafetyBatch": verdicts})
    from app.llm.router import get_llm

    checked = trends._llm_safety(get_llm(), get_profile(db, workspace.id), rows)
    assert checked == 130 and len(provider.calls) == 3
    assert not rows[-1].is_safe  # the last trend was reviewed too


# --------------------------------------------------------------------------- learning loop


def test_keyless_learning_ideas_are_varied_follow_ups(db, workspace):
    def row(i, title, source="manual"):
        return SimpleNamespace(
            idea=SimpleNamespace(id=i, title=title, source=source),
            action=SimpleNamespace(platform="linkedin", format="text_post"),
            outcome=SimpleNamespace(ratio=3.0, label="worked"),
        )

    winners = [row(1, "How I plan a week of posts in one hour"),
               row(2, "Riding the GTA 6 buzz: quick lessons for AI tools", source="trend_fusion"),
               row(3, "Email newsletters that people actually open")]
    ideas = learning._template_follow_ups(db, workspace.id, winners, 6)
    assert len(ideas) == 2  # the stale trend idea is skipped
    assert all("Part 2" not in i.title and "GTA" not in i.title for i in ideas)
    assert ideas[0].title.startswith("How I plan a week of posts in one hour: ")
    # A follow-up of a follow-up does not nest.
    nested = learning._follow_up_topic(ideas[0].title)
    assert nested == "How I plan a week of posts in one hour"


# --------------------------------------------------------------------------- feeds


RSS = b"""<?xml version="1.0"?><rss><channel><title>Feed</title>
<item><title>Ads &amp; AI: what&#39;s next - The Daily Paper</title><link>https://n.test/a</link>
<description>&lt;p&gt;Big&amp;nbsp;&amp;nbsp;news &amp;amp; more&lt;/p&gt;</description></item>
</channel></rss>"""


def test_feed_text_is_decoded_and_publisher_removed(monkeypatch):
    items = public_feeds.parse_rss(RSS)
    assert items[0].title == "Ads & AI: what's next - The Daily Paper"
    assert items[0].summary == "Big news & more"
    monkeypatch.setattr(public_feeds, "http_get", lambda url, **kw: SimpleNamespace(content=RSS))
    found = public_feeds.PublicFeeds().google_news_search("ai")
    assert found[0].title == "Ads & AI: what's next"


def test_wikipedia_odd_shape_is_a_connector_error(monkeypatch):
    from app.connectors.base import ConnectorError

    monkeypatch.setattr(public_feeds, "http_get",
                        lambda url, **kw: SimpleNamespace(json=lambda: ["unexpected"]))
    assert public_feeds.PublicFeeds().wikipedia_top() == []
    monkeypatch.setattr(public_feeds, "http_get", lambda url, **kw: SimpleNamespace(
        json=lambda: (_ for _ in ()).throw(ValueError("html page"))))
    with pytest.raises(ConnectorError):
        public_feeds.PublicFeeds().wikipedia_top()
