"""Automatic import of the owner's own posts (YouTube, Instagram, LinkedIn)."""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
import respx
from sqlalchemy import func, select

from app.connectors.base import (
    ChannelInfo,
    ConnectorError,
    IGMedia,
    NotConfigured,
    PostStats,
    VideoInfo,
)
from app.connectors.hub import Hub, demo_hub
from app.connectors.social import InstagramClient, LinkedInClient
from app.jobs import scheduler
from app.models import Action, Brief, Idea, PostMetric
from app.services import analytics, own_posts
from app.services.common import get_profile, now


class FakeYouTube:
    def __init__(self, videos=None, found=True, error=None):
        self.videos, self.found, self.error = videos or [], found, error

    def channel_by_handle(self, handle):
        if self.error:
            raise self.error
        if not self.found:
            return None
        return ChannelInfo(channel_id="UCme", title="Me", handle=handle, description="",
                           subscribers=10, video_count=2, view_count=5, uploads_playlist="UUme")

    def recent_videos(self, uploads_playlist, limit=20):
        assert uploads_playlist == "UUme"
        return self.videos[:limit]

    def video_stats(self, url):
        return PostStats(views=111, likes=11, comments=1)


class FakeInstagram:
    def __init__(self, media=None, error=None):
        self.media, self.error = media or [], error

    def own_media(self, limit=50):
        if self.error:
            raise self.error
        return self.media[:limit]

    def post_stats(self, url):
        return PostStats(views=222, likes=22, comments=2, saves=3)


class FakeLinkedIn:
    def __init__(self, posts=None, error=None):
        self.posts, self.error = posts or [], error

    def own_posts(self, limit=50):
        if self.error:
            raise self.error
        return self.posts[:limit]

    def post_stats(self, url):
        return PostStats(views=333, likes=33, comments=3, clicks=4)


def make_hub(youtube=None, instagram=None, linkedin=None) -> Hub:
    return Hub(feeds=None, youtube=youtube or FakeYouTube(), instagram=instagram or FakeInstagram(),
               linkedin=linkedin or FakeLinkedIn(), search=None, web=None)


def sample_hub() -> Hub:
    day = now() - timedelta(days=5)
    return make_hub(
        youtube=FakeYouTube([
            VideoInfo(video_id="abcdefghijk", title="My long video", description="About AI",
                      published_at=day, views=900, likes=40, comments=6, duration_seconds=600),
            VideoInfo(video_id="shortshort1", title="My short", published_at=day, views=5000,
                      likes=300, comments=20, duration_seconds=45),
        ]),
        instagram=FakeInstagram([
            IGMedia(id="m1", caption="\nFirst line of caption\nmore text #ai", like_count=70,
                    comments_count=5, timestamp=day, permalink="https://www.instagram.com/reel/Rr1/",
                    media_type="VIDEO"),
            IGMedia(id="m2", caption="", like_count=10, comments_count=0, timestamp=day,
                    permalink="https://www.instagram.com/p/Pp2/", media_type="CAROUSEL_ALBUM"),
            IGMedia(id="m3", caption="no link"),
        ]),
        linkedin=FakeLinkedIn([
            {"url": "https://www.linkedin.com/feed/update/urn:li:share:7001/", "text": "Company news\nbody",
             "format": "text_post", "published_at": day},
        ]),
    )


def set_channel(db, workspace, channel="@me"):
    profile = get_profile(db, workspace.id)
    profile.own_youtube_channel = channel
    db.commit()


def test_post_key_ignores_link_shape():
    assert own_posts.post_key("youtube", "https://youtu.be/abcdefghijk") == own_posts.post_key(
        "youtube", "https://www.youtube.com/watch?v=abcdefghijk&t=3")
    assert own_posts.post_key("instagram", "https://instagram.com/p/Pp2") == own_posts.post_key(
        "instagram", "https://www.instagram.com/p/Pp2/?igsh=1")
    assert own_posts.post_key("linkedin", "https://www.linkedin.com/posts/x-activity-1/") == (
        "linkedin:https://www.linkedin.com/posts/x-activity-1")


def test_import_creates_published_posts_with_numbers(db, workspace):
    set_channel(db, workspace)
    result = own_posts.import_own_posts(db, workspace.id, sample_hub())
    db.commit()
    assert result["imported"] == 5 and result["found"] == 5
    assert result["by_platform"] == {"youtube": 2, "instagram": 2, "linkedin": 1}
    assert result["not_connected"] == [] and result["errors"] == []

    actions = db.scalars(select(Action).order_by(Action.id)).all()
    assert {a.status for a in actions} == {"published"}
    assert [(a.platform, a.format) for a in actions] == [
        ("youtube", "long_video"), ("youtube", "short"), ("instagram", "reel"),
        ("instagram", "carousel"), ("linkedin", "text_post")]
    ideas = {i.id: i for i in db.scalars(select(Idea))}
    assert {i.source for i in ideas.values()} == {"own_post"}
    assert {i.status for i in ideas.values()} == {"published"}
    titles = [ideas[a.idea_id].title for a in actions]
    assert titles == ["My long video", "My short", "First line of caption", "Instagram post", "Company news"]
    assert db.scalar(select(func.count(Brief.id))) == 5
    # YouTube and Instagram numbers are stored straight away; LinkedIn gets them on refresh.
    first = analytics.latest_metric(db, actions[0].id)
    assert (first.views, first.likes, first.comments, first.source) == (900, 40, 6, "api")
    assert analytics.latest_metric(db, actions[4].id) is None

    overview = analytics.overview(db, workspace.id)
    assert overview["totals"]["published"] == 5
    assert {g["key"] for g in overview["by_source"]} == {"own_post"}


def test_import_twice_adds_nothing_new(db, workspace):
    set_channel(db, workspace)
    hub = sample_hub()
    own_posts.import_own_posts(db, workspace.id, hub)
    db.commit()
    again = own_posts.import_own_posts(db, workspace.id, hub)
    assert again["imported"] == 0 and again["found"] == 5
    assert db.scalar(select(func.count(Action.id))) == 5


def test_post_marked_by_hand_is_not_added_again(db, workspace):
    set_channel(db, workspace)
    idea = Idea(workspace_id=workspace.id, title="Planned", source="manual", status="published")
    db.add(idea)
    db.flush()
    brief = Brief(workspace_id=workspace.id, idea_id=idea.id, platform="youtube", format="long_video")
    db.add(brief)
    db.flush()
    db.add(Action(workspace_id=workspace.id, idea_id=idea.id, brief_id=brief.id, platform="youtube",
                  format="long_video", status="published", published_at=now(),
                  published_url="https://youtu.be/abcdefghijk"))
    db.commit()
    result = own_posts.import_own_posts(db, workspace.id, sample_hub())
    assert result["by_platform"]["youtube"] == 1  # only the short is new
    assert db.scalar(select(func.count(Action.id)).where(Action.platform == "youtube")) == 2


def test_platforms_not_set_up_are_reported_not_fatal(db, workspace):
    hub = make_hub(instagram=FakeInstagram(error=NotConfigured("no token")),
                   linkedin=FakeLinkedIn(error=ConnectorError("LinkedIn said no")))
    result = own_posts.import_own_posts(db, workspace.id, hub)  # no YouTube channel saved
    assert result["imported"] == 0
    assert result["not_connected"] == ["youtube", "instagram"]
    assert result["errors"] == ["LinkedIn: LinkedIn said no"]


def test_unknown_youtube_channel_is_an_error(db, workspace):
    set_channel(db, workspace, "@nobody")
    result = own_posts.import_own_posts(db, workspace.id, make_hub(youtube=FakeYouTube(found=False)))
    assert result["connected"] == ["instagram", "linkedin"]
    assert "was not found" in result["errors"][0]


def test_only_chosen_platforms_are_fetched(db, workspace):
    set_channel(db, workspace)
    profile = get_profile(db, workspace.id)
    profile.platforms = ["youtube"]
    db.commit()
    result = own_posts.import_own_posts(db, workspace.id, sample_hub())
    assert result["by_platform"] == {"youtube": 2}


def test_demo_mode_imports_nothing(db, workspace):
    result = own_posts.import_own_posts(db, workspace.id, demo_hub())
    assert result == {"found": 0, "imported": 0, "by_platform": {}, "connected": [],
                      "not_connected": [], "errors": []}


def test_metrics_job_imports_then_refreshes(db, workspace):
    set_channel(db, workspace)
    run = scheduler.run_job("metrics", workspace.id, hub=sample_hub())
    assert run.status == "success", run.message
    assert run.stats["own_posts"]["imported"] == 5
    assert run.stats["metrics"] == {"checked": 5, "updated": 5, "skipped": 0, "errors": []}
    assert run.message.startswith("Brought in 5 new posts from your accounts. Updated the numbers for 5 of 5")
    db.expire_all()
    linkedin = db.scalar(select(Action).where(Action.platform == "linkedin"))
    assert analytics.latest_metric(db, linkedin.id).views == 333
    assert db.scalar(select(func.count(PostMetric.id))) == 9  # 4 at import + 5 on refresh

    second = scheduler.run_job("metrics", workspace.id, hub=sample_hub())
    assert second.stats["own_posts"]["imported"] == 0
    assert second.message.startswith("Updated the numbers for 5 of 5")


def test_metrics_summary_names_what_is_not_connected():
    text = scheduler.summarize("metrics", {
        "own_posts": {"imported": 0, "not_connected": ["youtube", "linkedin"], "errors": ["x"]},
        "metrics": {"checked": 0},
    })
    assert text == ("No published posts to update yet. Not connected yet, so your posts are not "
                    "fetched from: YouTube, LinkedIn. Connect them in Settings. "
                    "1 account could not be read this time.")
    assert scheduler.summarize("metrics", {"own_posts": {"imported": 1}, "metrics": {"checked": 1, "updated": 1}}) == (
        "Brought in 1 new post from your accounts. Updated the numbers for 1 of 1 published post.")


@respx.mock
def test_linkedin_own_posts():
    route = respx.get("https://api.linkedin.com/rest/posts").mock(return_value=httpx.Response(200, json={
        "elements": [
            {"id": "urn:li:share:7001", "commentary": "Hello world", "publishedAt": 1795000000000,
             "lifecycleState": "PUBLISHED"},
            {"id": "urn:li:ugcPost:7002", "commentary": "Slides", "createdAt": 1795000000000,
             "content": {"multiImage": {}}},
            {"id": "urn:li:share:7003", "lifecycleState": "DRAFT"},
            {"id": "not-a-post"},
        ]}))
    posts = LinkedInClient("tok", "42", "202510").own_posts()
    assert [p["url"] for p in posts] == [
        "https://www.linkedin.com/feed/update/urn:li:share:7001/",
        "https://www.linkedin.com/feed/update/urn:li:ugcPost:7002/"]
    assert [p["format"] for p in posts] == ["text_post", "carousel"]
    assert posts[0]["published_at"].year == 2026 and posts[0]["published_at"].tzinfo is None
    request = route.calls[0].request
    assert request.url.params["author"] == "urn:li:organization:42" and request.url.params["q"] == "author"
    assert request.headers["LinkedIn-Version"] == "202510"
    with pytest.raises(NotConfigured):
        LinkedInClient(None, None, "202510").own_posts()


@respx.mock
def test_instagram_own_media_is_fetched_once_per_client():
    route = respx.get("https://graph.facebook.com/v23.0/1784/media").mock(return_value=httpx.Response(200, json={
        "data": [{"id": "m1", "like_count": 4, "permalink": "https://www.instagram.com/p/XYZ/"},
                 {"id": "m2", "like_count": 5, "permalink": "https://www.instagram.com/p/ABC/"}]}))
    ig = InstagramClient("t", "1784", "v23.0")
    assert len(ig.own_media(limit=50)) == 2
    assert len(ig.own_media(limit=1)) == 1
    assert route.call_count == 1
