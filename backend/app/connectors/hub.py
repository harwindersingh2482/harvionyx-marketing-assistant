"""Connector hub: picks live or demo implementations and reports status."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.config import get_settings
from app.connectors import demo
from app.connectors.public_feeds import PublicFeeds
from app.connectors.social import InstagramClient, LinkedInClient, WebSearchClient
from app.connectors.web import WebClient
from app.connectors.youtube import YouTubeClient


@dataclass
class Hub:
    feeds: Any
    youtube: Any
    instagram: Any
    linkedin: Any
    search: Any
    web: Any
    demo: bool = False

    def status(self) -> dict[str, dict[str, Any]]:
        s = get_settings()
        if self.demo:
            mode = {"mode": "demo", "configured": True}
            return {k: dict(mode) for k in
                    ("news_trends", "youtube", "instagram", "linkedin", "web_search")}
        return {
            "news_trends": {"mode": "live", "configured": True},
            "youtube": {"mode": "live", "configured": bool(s.youtube_api_key)},
            "instagram": {
                "mode": "live",
                "configured": bool(s.meta_access_token and s.instagram_business_account_id),
            },
            "linkedin": {
                "mode": "live", "configured": bool(s.linkedin_access_token and s.linkedin_org_id),
            },
            "web_search": {"mode": "live", "configured": bool(s.tavily_api_key or s.serper_api_key)},
        }


_override: Hub | None = None


def set_hub_override(hub: Hub | None) -> None:
    global _override
    _override = hub


def demo_hub() -> Hub:
    return Hub(
        feeds=demo.DemoFeeds(), youtube=demo.DemoYouTube(), instagram=demo.DemoInstagram(),
        linkedin=demo.DemoLinkedIn(), search=demo.DemoSearch(), web=demo.DemoWeb(), demo=True,
    )


def get_hub() -> Hub:
    if _override is not None:
        return _override
    s = get_settings()
    if s.demo_mode:
        return demo_hub()
    return Hub(
        feeds=PublicFeeds(),
        youtube=YouTubeClient(s.youtube_api_key),
        instagram=InstagramClient(
            s.meta_access_token, s.instagram_business_account_id, s.meta_graph_version
        ),
        linkedin=LinkedInClient(s.linkedin_access_token, s.linkedin_org_id, s.linkedin_version),
        search=WebSearchClient(s.tavily_api_key, s.serper_api_key),
        web=WebClient(),
    )
