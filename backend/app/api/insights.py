"""Analytics dashboard, learnings, commerce, jobs and system status."""

from __future__ import annotations

import ipaddress
import json
import threading
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Ctx, feature, get_ctx
from app.api.serialize import to_dict
from app.config import get_settings
from app.connectors.hub import get_hub
from app.db import get_db
from app.jobs import scheduler
from app.llm.router import get_llm
from app.models import Idea, JobRun, Learning, Membership, Workspace
from app.services import analytics, commerce, keys

router = APIRouter(tags=["insights"])
public = APIRouter(tags=["public"])


@router.get("/analytics/overview")
def analytics_overview(ctx: Ctx = Depends(feature("analytics"))) -> dict:
    data = analytics.overview(ctx.db, ctx.ws)
    data["competitors"] = analytics.competitor_overview(ctx.db, ctx.ws)
    return data


@router.get("/learnings")
def list_learnings(ctx: Ctx = Depends(feature("learning_loop"))) -> list[dict]:
    rows = ctx.db.scalars(
        select(Learning).where(Learning.workspace_id == ctx.ws)
        .order_by(Learning.polarity.desc(), Learning.confidence.desc(), Learning.avg_ratio.desc())
    ).all()
    return [to_dict(lr) for lr in rows]


@router.get("/commerce/funnel")
def commerce_funnel(ctx: Ctx = Depends(feature("commerce")), days: int = Query(90, ge=1, le=730)) -> dict:
    data = commerce.funnel(ctx.db, ctx.ws, days)
    ids = [r["idea_id"] for r in data.get("top_ideas", [])]
    titles = dict(ctx.db.execute(
        select(Idea.id, Idea.title).where(Idea.workspace_id == ctx.ws, Idea.id.in_(ids))).all()) if ids else {}
    for r in data.get("top_ideas", []):
        r["title"] = titles.get(r["idea_id"], "")
    return data


LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}  # noqa: S104  # nosec B104 - names to detect, not a bind
UNREACHABLE_MESSAGE = (
    "Website tracking is optional. It only works when your website can reach this app over the internet, "
    "and right now the app runs only on this PC. You can still see which posts bring visitors with the "
    "tracking link in each post and your website's own statistics (for example Google Analytics)."
)


def _is_local(url: str) -> bool:
    """True when visitors on the internet cannot reach this address (this PC or the home network)."""
    host = (urlsplit(url).hostname or "").lower()
    if not host or host in LOCAL_HOSTS or host.endswith((".localhost", ".local", ".lan")):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified


@router.get("/commerce/snippet")
def commerce_snippet(request: Request, ctx: Ctx = Depends(feature("commerce"))) -> dict:
    public_url = (get_settings().public_api_url or "").strip()
    base = public_url or str(request.base_url).rstrip("/")
    reachable = not _is_local(base)
    return {"tracking_key": ctx.workspace.tracking_key,
            "snippet": commerce.tracking_snippet(base, ctx.workspace.tracking_key),
            "reachable": reachable,
            "message": "" if reachable else UNREACHABLE_MESSAGE}


@public.post("/t/event", status_code=202)
async def track_event(request: Request, db: Session = Depends(get_db)) -> dict:
    """Public endpoint for the website snippet (sendBeacon posts text/plain JSON)."""
    raw = await request.body()
    if len(raw) > 4000:
        raise HTTPException(413, "payload too large")
    try:
        payload = json.loads(raw or b"{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(400, "invalid JSON") from exc
    if not isinstance(payload, dict):
        raise HTTPException(400, "invalid payload")
    ws = db.scalar(select(Workspace).where(Workspace.tracking_key == str(payload.get("key", ""))))
    if not ws:
        raise HTTPException(404, "unknown tracking key")
    try:
        commerce.record_event(db, ws.id, payload)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    db.commit()
    return {"ok": True}


# --------------------------------------------------------------------------- jobs


@router.get("/jobs")
def list_jobs(ctx: Ctx = Depends(get_ctx)) -> dict:
    runs = ctx.db.scalars(
        select(JobRun).where(JobRun.workspace_id == ctx.ws).order_by(JobRun.id.desc()).limit(100)
    ).all()
    last: dict[str, dict] = {}
    for r in runs:
        last.setdefault(r.job, to_dict(r))
    nxt = scheduler.next_runs()
    return {
        "jobs": [
            {"name": name, "label": spec["label"], "every_hours": spec["hours"],
             "last_run": last.get(name), "next_run": nxt.get(name)}
            for name, spec in scheduler.JOBS.items()
        ],
        "runs": [to_dict(r) for r in runs[:30]],
    }


@router.post("/jobs/{job}/run", status_code=202)
def run_job_now(job: str, ctx: Ctx = Depends(get_ctx), wait: bool = False) -> dict:
    if job not in scheduler.JOBS:
        raise HTTPException(404, f"Unknown job {job}")
    ws = ctx.ws
    if wait:
        # The owner is watching a spinner: use the short AI limits and don't queue for minutes
        # behind a background run of the same job.
        return to_dict(scheduler.run_job(job, ws, interactive=True, wait_seconds=30))
    threading.Thread(target=scheduler.run_job, args=(job, ws), daemon=True).start()
    return {"job": job, "status": "started"}


@router.get("/system/status")
def system_status(ctx: Ctx = Depends(get_ctx)) -> dict:
    s = get_settings()
    llm = get_llm()
    return {
        "demo_mode": s.demo_mode,
        "llm": {"available": llm.available, "providers": llm.names},
        "connectors": get_hub().status(),
        "embeddings": s.embeddings_provider,
        "scheduler": bool(scheduler.next_runs()),
        "env": s.app_env,
        "version": app_version(),
    }


def app_version() -> str:
    """The app's version (from app/version.py), or "dev" when it is not available."""
    try:
        from app.version import __version__
    except ImportError:
        return "dev"
    return str(__version__ or "dev")


def _owner(ctx: Ctx = Depends(get_ctx)) -> Ctx:
    role = ctx.db.scalar(select(Membership.role).where(
        Membership.user_id == ctx.user.id, Membership.workspace_id == ctx.ws))
    if role != "owner":
        raise HTTPException(403, "Only the workspace owner can change API keys")
    if not get_settings().keys_editable:
        raise HTTPException(403, "API keys are managed by the server's environment variables")
    return ctx


class KeysIn(BaseModel):
    values: dict[str, str]


@router.get("/system/keys")
def get_keys(_ctx: Ctx = Depends(_owner)) -> dict:
    return keys.describe()


@router.put("/system/keys")
def put_keys(body: KeysIn, _ctx: Ctx = Depends(_owner)) -> dict:
    try:
        return keys.save(body.values)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@public.get("/health")
def health(db: Session = Depends(get_db)) -> dict:
    db.execute(select(1))
    return {"status": "ok", "app": "harvionyx", "version": app_version()}
