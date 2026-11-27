"""Content-to-Commerce: UTM tracking links, a public event endpoint and the funnel."""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Action, CommerceEvent
from app.services.common import now

FUNNEL_EVENTS = ("visit", "signup", "lead", "purchase")
ALLOWED_EVENTS = set(FUNNEL_EVENTS)


def build_tracking_url(base: str, platform: str, fmt: str, idea_id: int) -> str:
    """UTM link to the brand's website, or "" when no website is set (never a placeholder)."""
    base = (base or "").strip()
    if not base:
        return ""
    if not base.startswith(("http://", "https://")):
        base = "https://" + base
    parts = urlsplit(base)
    query = dict(parse_qsl(parts.query))
    query.update({
        "utm_source": platform,
        "utm_medium": "social",
        "utm_campaign": "harvionyx",
        "utm_content": f"idea{idea_id}-{fmt}",
    })
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", urlencode(query), ""))


def parse_utm_content(value: str) -> tuple[int | None, str]:
    """'idea12-carousel' -> (12, 'carousel')."""
    if not value.startswith("idea"):
        return None, ""
    head, _, fmt = value[4:].partition("-")
    return (int(head), fmt) if head.isdigit() else (None, "")


def record_event(db: Session, workspace_id: int, payload: dict) -> CommerceEvent:
    event = str(payload.get("event", "")).lower()
    if event not in ALLOWED_EVENTS:
        raise ValueError(f"event must be one of {sorted(ALLOWED_EVENTS)}")
    try:
        value = float(payload.get("value") or 0)
    except (TypeError, ValueError):
        value = 0.0
    row = CommerceEvent(
        workspace_id=workspace_id, event=event,
        utm_source=str(payload.get("utm_source") or "")[:100],
        utm_medium=str(payload.get("utm_medium") or "")[:100],
        utm_campaign=str(payload.get("utm_campaign") or "")[:200],
        utm_content=str(payload.get("utm_content") or "")[:200],
        value=max(0.0, min(value, 1_000_000.0)),
    )
    db.add(row)
    db.flush()
    return row


def funnel(db: Session, workspace_id: int, days: int = 90) -> dict:
    since = now() - timedelta(days=days)
    events = db.scalars(
        select(CommerceEvent).where(
            CommerceEvent.workspace_id == workspace_id, CommerceEvent.occurred_at >= since
        )
    ).all()
    totals = {e: 0 for e in FUNNEL_EVENTS}
    revenue = 0.0
    by_platform: dict[str, dict] = defaultdict(lambda: {**{e: 0 for e in FUNNEL_EVENTS}, "revenue": 0.0})
    by_idea: dict[int, dict] = defaultdict(lambda: {**{e: 0 for e in FUNNEL_EVENTS}, "revenue": 0.0})
    for ev in events:
        totals[ev.event] += 1
        plat = ev.utm_source or "direct"
        by_platform[plat][ev.event] += 1
        idea_id, _ = parse_utm_content(ev.utm_content)
        if idea_id:
            by_idea[idea_id][ev.event] += 1
        if ev.event == "purchase":
            revenue += ev.value
            by_platform[plat]["revenue"] += ev.value
            if idea_id:
                by_idea[idea_id]["revenue"] += ev.value
    published = db.scalars(
        select(Action).where(Action.workspace_id == workspace_id, Action.status == "published")
    ).all()
    titles = {a.idea_id: a for a in published}
    top = sorted(by_idea.items(), key=lambda kv: (-kv[1]["revenue"], -kv[1]["visit"]))[:10]
    conv = {
        "visit_to_signup": _rate(totals["signup"] + totals["lead"], totals["visit"]),
        "signup_to_purchase": _rate(totals["purchase"], totals["signup"] + totals["lead"]),
        "visit_to_purchase": _rate(totals["purchase"], totals["visit"]),
    }
    return {
        "days": days,
        "totals": totals,
        "revenue": round(revenue, 2),
        "conversion": conv,
        "published_posts": len(published),
        "by_platform": [{"platform": k, **v} for k, v in sorted(by_platform.items())],
        "top_ideas": [
            {"idea_id": k, "platform": titles[k].platform if k in titles else "", **v}
            for k, v in top
        ],
    }


def _rate(a: int, b: int) -> float:
    return round(100 * a / b, 1) if b else 0.0


def tracking_snippet(api_base: str, tracking_key: str) -> str:
    api_base = api_base.rstrip("/")
    return f"""<!-- Harvionyx Marketing Assistant tracking -->
<script>
(function () {{
  var KEY = "{tracking_key}", API = "{api_base}/t/event";
  var p = new URLSearchParams(location.search), s = sessionStorage;
  ["utm_source","utm_medium","utm_campaign","utm_content"].forEach(function (k) {{
    if (p.get(k)) s.setItem("hx_" + k, p.get(k));
  }});
  window.harvionyx = function (event, value) {{
    if (!s.getItem("hx_utm_source")) return;
    var body = {{ key: KEY, event: event, value: value || 0 }};
    ["utm_source","utm_medium","utm_campaign","utm_content"].forEach(function (k) {{
      body[k] = s.getItem("hx_" + k) || "";
    }});
    navigator.sendBeacon
      ? navigator.sendBeacon(API, new Blob([JSON.stringify(body)], {{ type: "text/plain" }}))
      : fetch(API, {{ method: "POST", body: JSON.stringify(body), keepalive: true }});
  }};
  if (p.get("utm_source")) window.harvionyx("visit");
}})();
</script>
<!-- Call harvionyx("signup") on sign-up and harvionyx("purchase", 49) on purchase. -->"""
