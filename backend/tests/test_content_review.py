"""Reviewer checks for the content group: calls to action, links in short text, old titles."""

from __future__ import annotations

import pytest

from app.llm.router import LLMRouter, get_llm, set_llm_override
from app.models import Idea
from app.services import briefs
from app.services.common import get_profile
from tests.conftest import FakeProvider
from tests.test_content_engines import ALL_FORMATS, _trend_idea

NO_LLM = LLMRouter([])


def _all_text(brief) -> str:
    parts = [brief.title, brief.hook, brief.body, brief.cta]
    parts += [s["headline"] + " " + s["body"] for s in brief.carousel_slides]
    parts += [s["voiceover"] + " " + s["on_screen_text"] for s in (brief.video_brief or {}).get("scenes", [])]
    return "\n".join(parts)


@pytest.mark.parametrize("platform,fmt", ALL_FORMATS)
@pytest.mark.parametrize("website", ["", "harvionyx.example.org"])
def test_cta_never_repeats_follow_when_offerings_blank(db, workspace, platform, fmt, website):
    p = get_profile(db, workspace.id)
    p.offerings = ""
    p.website_url = website
    brief = briefs.generate_brief(db, workspace.id, _trend_idea(db, workspace.id), platform, fmt, NO_LLM)
    assert brief.cta.count("Follow") <= 1, brief.cta
    for slide in brief.carousel_slides:
        assert slide["body"].count("Follow") <= 1, slide["body"]
    assert brief.cta.strip()


def test_cta_with_website_but_no_offerings_still_leads_somewhere(db, workspace):
    p = get_profile(db, workspace.id)
    p.offerings = ""
    p.website_url = "https://harvionyx.co"
    brief = briefs.generate_brief(db, workspace.id, _trend_idea(db, workspace.id), "linkedin", "text_post",
                                  NO_LLM)
    assert brief.cta.startswith("Learn more from")
    assert "https://harvionyx.co" in brief.cta


def test_old_news_title_entities_are_decoded(db, workspace):
    idea = Idea(workspace_id=workspace.id, title="OpenAI launches new &amp; improved agent tools",
                source="news", author="The Verge")
    db.add(idea)
    db.flush()
    for platform, fmt in ALL_FORMATS:
        brief = briefs.generate_brief(db, workspace.id, idea, platform, fmt, NO_LLM)
        assert "&amp;" not in _all_text(brief)
        assert "new & improved" in brief.hook


def test_long_video_does_not_repeat_why_it_matters(db, workspace):
    idea = Idea(workspace_id=workspace.id, title="Google updates its search ranking rules", source="news")
    db.add(idea)
    db.flush()
    brief = briefs.generate_brief(db, workspace.id, idea, "youtube", "long_video", NO_LLM)
    screens = [s["on_screen_text"] for s in brief.video_brief["scenes"]]
    assert screens.count("Why it matters") == 1, screens
    assert "What happened" not in screens


def test_ai_link_placeholder_removed_from_hook_and_slides(db, workspace, fake_llm):
    fake_llm({"BriefDraft": lambda user: {
        "title": "Five quick wins", "hook": "Grab the guide: {link}",
        "body": "Some body text.", "cta": "Get it here: {link}", "hashtags": ["#a", "#b", "#c", "#d", "#e"],
        "carousel_slides": [{"headline": f"Slide {i}", "body": "Read more at {link} or https://example.com/x",
                             "image_prompt": "p"} for i in range(6)],
    }})
    get_profile(db, workspace.id).website_url = ""
    idea = Idea(workspace_id=workspace.id, title="Quick wins", source="manual")
    db.add(idea)
    db.flush()
    brief = briefs.generate_brief(db, workspace.id, idea, "instagram", "carousel", get_llm())
    text = _all_text(brief)
    assert "{link}" not in text and "example.com" not in text


def test_ai_failure_warning_does_not_blame_missing_key(db, workspace):
    set_llm_override(LLMRouter([FakeProvider(fail=True)]))
    idea = Idea(workspace_id=workspace.id, title="Quick wins", source="manual")
    db.add(idea)
    db.flush()
    brief = briefs.generate_brief(db, workspace.id, idea, "linkedin", "text_post", get_llm())
    assert brief.generated_by == "template"
    assert not any("no AI key" in w for w in brief.warnings)
    assert any("could not be reached" in w for w in brief.warnings)


def test_multi_word_avoid_topic_blocks_joined_hashtag(db, workspace):
    p = get_profile(db, workspace.id)
    p.keywords = ["crypto trading", "budgeting"]
    p.avoid_topics = ["Crypto Trading"]
    idea = Idea(workspace_id=workspace.id, title="Budget basics", source="manual")
    db.add(idea)
    db.flush()
    brief = briefs.generate_brief(db, workspace.id, idea, "instagram", "carousel", NO_LLM)
    assert "#CryptoTrading" not in brief.hashtags
