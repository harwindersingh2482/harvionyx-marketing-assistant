"""Background jobs. Every job is recorded in job_runs and guarded against overlap.

Rules that keep the desktop app responsive and honest:

* Jobs run one at a time (a global gate), so two jobs never fight over the SQLite write lock.
* Each job commits between its phases, so the write lock is released before the next round of
  network or AI calls and the owner's own clicks (save profile, mark published) are not blocked.
* A finished run stores a short plain-English summary in ``JobRun.message`` (for example
  "Found 12 new trends (3 blocked as unsafe) and made 4 post ideas."). A failed or skipped run
  stores the reason there instead.
* The desktop app is opened and closed daily, so on start the scheduler catches up: any job
  whose last successful run is older than its interval runs a minute or two after launch
  (staggered, never all at once). Runs left "running" by a previous session are marked failed.
"""

from __future__ import annotations

import logging
import threading
import time
import traceback
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.connectors.hub import Hub, get_hub
from app.db import session_factory
from app.llm.router import LLMRouter, get_llm
from app.models import JobRun, Trend, Workspace
from app.services import analytics, competitors, learning, news, own_posts, scoring, trends
from app.services.common import now

log = logging.getLogger(__name__)

JobFn = Callable[[Session, int, Hub, LLMRouter], dict]

INTERRUPTED_MESSAGE = "The app was closed while this was running."
ALREADY_RUNNING_MESSAGE = "This is already running."
BUSY_MESSAGE = "Another background task took too long, so this one was skipped. It will try again later."
DB_BUSY_MESSAGE = "The app's data was busy, so this stopped early. It will try again later."

# How long a run waits for another job to finish before giving up (seconds).
GATE_WAIT_SECONDS = 300.0
SCHEDULED_GATE_WAIT_SECONDS = 1800.0

# Desktop catch-up: first overdue job starts this long after launch, the next ones follow
# one by one with this gap in between.
CATCH_UP_FIRST_DELAY = timedelta(seconds=45)
CATCH_UP_GAP = timedelta(seconds=60)
# Most useful first: fresh research, then numbers, then the slower weekly work.
CATCH_UP_ORDER = (
    "trends", "news", "metrics", "competitor_monitor", "learning",
    "competitor_discovery", "learning_ideas",
)

# Captured when the module is imported (= when the app process starts). Runs still marked
# "running" that began before this belong to a previous session and can never finish.
PROCESS_STARTED_AT = now()


def _trends(db, ws, hub, llm):
    collected = trends.collect_trends(db, ws, hub, llm)
    db.commit()  # release the write lock before the AI fusion step
    fused = trends.fuse_trends(db, ws, llm)
    db.commit()
    scored = scoring.score_new_ideas(db, ws, llm)
    return {"collect": collected, "fusion": fused, "scoring": scored}


def _news(db, ws, hub, llm):
    collected = news.collect_news(db, ws, hub)
    db.commit()
    return {"collect": collected, "scoring": scoring.score_new_ideas(db, ws, llm)}


def _monitor(db, ws, hub, llm):
    result = competitors.monitor_competitors(db, ws, hub, llm)
    db.commit()
    return {"monitor": result, "scoring": scoring.score_new_ideas(db, ws, llm)}


def _discover(db, ws, hub, llm):
    return competitors.discover_competitors(db, ws, hub, llm)


def _metrics(db, ws, hub, llm):
    imported = own_posts.import_own_posts(db, ws, hub)
    db.commit()  # release the write lock before fetching the numbers
    refreshed = analytics.refresh_metrics(db, ws, hub)
    db.commit()
    return {"own_posts": imported, "metrics": refreshed,
            "outcomes": analytics.compute_outcomes(db, ws)}


def _learn(db, ws, hub, llm):
    outcomes = analytics.compute_outcomes(db, ws)
    db.commit()
    return {"outcomes": outcomes, "learnings": learning.generate_learnings(db, ws, llm)}


def _learning_ideas(db, ws, hub, llm):
    created = learning.ideas_from_learnings(db, ws, llm)
    db.commit()
    return {"ideas": created, "scoring": scoring.score_new_ideas(db, ws, llm)}


def _score(db, ws, hub, llm):
    return scoring.score_new_ideas(db, ws, llm)


JOBS: dict[str, dict] = {
    "trends": {"fn": _trends, "hours": 3, "label": "World trends + trend fusion"},
    "news": {"fn": _news, "hours": 6, "label": "Niche news"},
    "competitor_monitor": {"fn": _monitor, "hours": 24, "label": "Competitor monitoring"},
    "competitor_discovery": {"fn": _discover, "hours": 24 * 7, "label": "Competitor discovery"},
    "metrics": {"fn": _metrics, "hours": 12, "label": "Your posts + their numbers"},
    "learning": {"fn": _learn, "hours": 24, "label": "Outcomes + learnings"},
    "learning_ideas": {"fn": _learning_ideas, "hours": 24 * 7, "label": "Ideas from learnings"},
    "score": {"fn": _score, "hours": None, "label": "Score new ideas"},
}

_locks: dict[tuple[str, int], threading.Lock] = {}
_locks_guard = threading.Lock()
# Only one job touches the database at a time (SQLite allows one writer).
_gate = threading.Lock()


def _lock(job: str, ws: int) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault((job, ws), threading.Lock())


# --------------------------------------------------------------------------- summaries


def _n(count: int, word: str, plural: str | None = None) -> str:
    return f"{count} {word if count == 1 else (plural or word + 's')}"


def _num(stats: dict, *path: str) -> int:
    value = stats
    for key in path:
        value = value.get(key) if isinstance(value, dict) else None
    if isinstance(value, list):
        return len(value)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _problems(stats: dict, *paths: tuple[str, ...]) -> str:
    total = sum(_num(stats, *p) for p in paths)
    if not total:
        return ""
    return f" {_n(total, 'source')} could not be reached."


def _scored(stats: dict) -> str:
    scored = _num(stats, "scoring", "scored")
    dupes = _num(stats, "scoring", "duplicates")
    if not scored and not dupes:
        return ""
    text = f" Ranked {_n(scored, 'idea')}"
    if dupes:
        text += f" and set aside {_n(dupes, 'repeat')}"
    return text + "."


def summarize(job: str, stats: dict, *, blocked_trends: int = 0) -> str:
    """One or two short sentences the owner can read on the Jobs/Settings screens."""
    s = stats if isinstance(stats, dict) else {}
    if job == "trends":
        new = _num(s, "collect", "created")
        text = f"Found {_n(new, 'new trend')}"
        if blocked_trends:
            text += f" ({blocked_trends} blocked as unsafe)"
        made = _num(s, "fusion", "ideas")
        text += f" and made {_n(made, 'post idea')} from them." if made else "."
        return text + _scored(s) + _problems(s, ("collect", "errors"))
    if job == "news":
        new = _num(s, "collect", "created")
        text = f"Found {_n(new, 'new news story', 'new news stories')}." if new else "No new news stories."
        return text + _scored(s) + _problems(s, ("collect", "errors"))
    if job == "competitor_monitor":
        checked = _num(s, "monitor", "competitors")
        if not checked:
            return "No competitors to check yet. Add some on the Competitors page."
        hits = _num(s, "monitor", "breakouts")
        text = f"Checked {_n(checked, 'competitor')}"
        text += (f" and spotted {_n(hits, 'post')} doing far better than usual"
                 f" ({_n(_num(s, 'monitor', 'ideas'), 'new idea')})." if hits
                 else ". Nothing stood out this time.")
        return text + _scored(s) + _problems(s, ("monitor", "errors"))
    if job == "competitor_discovery":
        new = _num(s, "new")
        looked = _num(s, "candidates")
        text = (f"Looked at {_n(looked, 'possible competitor')} and added {_n(new, 'new one')}."
                if looked else "No possible competitors found this time.")
        return text + _problems(s, ("errors",))
    if job == "metrics":
        own = s.get("own_posts") if isinstance(s.get("own_posts"), dict) else {}
        new = _num(own, "imported")
        text = f"Brought in {_n(new, 'new post')} from your accounts. " if new else ""
        checked = _num(s, "metrics", "checked")
        if not checked:
            text += "No published posts to update yet."
        else:
            updated = _num(s, "metrics", "updated")
            text += f"Updated the numbers for {updated} of {_n(checked, 'published post')}."
            rated = _num(s, "outcomes", "labelled")
            if rated:
                text += f" Rated {_n(rated, 'post')} as a win or a miss."
        missing = [own_posts.PLATFORM_NAMES[p] for p in own.get("not_connected") or []
                   if p in own_posts.PLATFORM_NAMES]
        if missing:
            text += (" Not connected yet, so your posts are not fetched from: "
                     + ", ".join(missing) + ". Connect them in Settings.")
        if _num(own, "errors"):
            text += f" {_n(_num(own, 'errors'), 'account')} could not be read this time."
        return text
    if job == "learning":
        rated = _num(s, "outcomes", "labelled")
        lessons = _num(s, "learnings", "learnings")
        if not rated and not lessons:
            return "Not enough results yet to learn from. Publish posts and add their links."
        return f"Rated {_n(rated, 'post')} and updated {_n(lessons, 'learning')}."
    if job == "learning_ideas":
        made = _num(s, "ideas", "created")
        if not made:
            return "No winning posts yet, so no new ideas from learnings."
        return f"Made {_n(made, 'idea')} from what worked before." + _scored(s)
    if job == "score":
        scored, dupes = _num(s, "scored"), _num(s, "duplicates")
        if not scored and not dupes:
            return "No new ideas to score."
        return f"Ranked {_n(scored, 'idea')}" + (
            f" and set aside {_n(dupes, 'repeat')}." if dupes else ".")
    return "Finished."


def _safe_summary(db: Session, job: str, workspace_id: int, stats: dict, started: datetime) -> str:
    try:
        blocked = 0
        if job == "trends":
            blocked = db.scalar(
                select(func.count(Trend.id)).where(
                    Trend.workspace_id == workspace_id, Trend.is_safe.is_(False),
                    Trend.first_seen >= started,
                )
            ) or 0
        return summarize(job, stats, blocked_trends=int(blocked))
    except Exception:  # a summary must never turn a good run into a failed one
        log.warning("could not summarise job %s", job, exc_info=True)
        return "Finished."


def _failure_message(exc: BaseException) -> str:
    if isinstance(exc, OperationalError) and "locked" in str(exc).lower():
        return DB_BUSY_MESSAGE
    detail = str(exc).strip() or type(exc).__name__
    return f"Stopped with an error: {detail}"[:2000]


# --------------------------------------------------------------------------- run records


def _with_retry(fn: Callable[[], JobRun], attempts: int = 4, pause: float = 1.5) -> JobRun:
    """Run a small DB write, retrying briefly if SQLite is busy."""
    for attempt in range(attempts):
        try:
            return fn()
        except OperationalError:
            if attempt == attempts - 1:
                raise
            time.sleep(pause * (attempt + 1))
    raise RuntimeError("unreachable")  # pragma: no cover


def _record(job: str, workspace_id: int, status: str, message: str) -> JobRun:
    """Write a finished JobRun (used for skipped runs). Never raises."""
    def write() -> JobRun:
        with session_factory()() as db:
            run = JobRun(job=job, workspace_id=workspace_id, status=status, message=message,
                         stats={}, started_at=now(), finished_at=now())
            db.add(run)
            db.commit()
            db.refresh(run)
            db.expunge(run)
            return run

    try:
        return _with_retry(write)
    except Exception:
        log.error("could not record %s run of %s: %s", status, job, traceback.format_exc())
        return JobRun(job=job, workspace_id=workspace_id, status=status, message=message,
                      stats={}, started_at=now(), finished_at=now())


def _start_record(job: str, workspace_id: int, started: datetime) -> int:
    def write() -> int:
        with session_factory()() as db:
            run = JobRun(job=job, workspace_id=workspace_id, status="running", started_at=started)
            db.add(run)
            db.commit()
            return run.id

    return _with_retry(write)


def _finish_record(run_id: int | None, job: str, workspace_id: int, started: datetime,
                   status: str, message: str, stats: dict) -> JobRun:
    """Store the final status. Retries if the database is busy; never raises."""
    clean_stats = _jsonable(stats)

    def write() -> JobRun:
        with session_factory()() as db:
            run = db.get(JobRun, run_id) if run_id is not None else None
            if run is None:
                run = JobRun(job=job, workspace_id=workspace_id, started_at=started)
                db.add(run)
            run.status, run.message, run.stats, run.finished_at = status, message, clean_stats, now()
            db.commit()
            db.refresh(run)
            db.expunge(run)
            return run

    try:
        return _with_retry(write)
    except Exception:
        log.error("could not save the result of job %s: %s", job, traceback.format_exc())
        return JobRun(id=run_id, job=job, workspace_id=workspace_id, status=status,
                      message=message, stats=clean_stats, started_at=started, finished_at=now())


def _execute(job: str, workspace_id: int, hub: Hub | None, llm: LLMRouter | None,
             interactive: bool = False) -> JobRun:
    started = now()
    run_id: int | None = None
    # Pessimistic defaults: if anything (even a shutdown) interrupts us, this is what is stored.
    status, message, stats = "failed", INTERRUPTED_MESSAGE, {}
    try:
        run_id = _start_record(job, workspace_id, started)
        hub = hub or get_hub()
        llm = llm or get_llm(interactive=interactive)
        with session_factory()() as db:
            try:
                stats = JOBS[job]["fn"](db, workspace_id, hub, llm) or {}
                db.commit()
                status = "success"
                message = _safe_summary(db, job, workspace_id, stats, started)
                if isinstance(stats, dict):
                    stats = {**stats, "summary": message}
            except Exception as exc:  # job failures are recorded, never crash the scheduler
                db.rollback()
                log.error("job %s ws=%s failed: %s", job, workspace_id, traceback.format_exc())
                stats, status, message = {}, "failed", _failure_message(exc)
    except Exception as exc:  # could not even start (database busy, hub/LLM set-up failed)
        log.error("job %s ws=%s could not run: %s", job, workspace_id, traceback.format_exc())
        stats, status, message = {}, "failed", _failure_message(exc)
    finally:
        run = _finish_record(run_id, job, workspace_id, started, status, message, stats)
    return run


def run_job(job: str, workspace_id: int, hub: Hub | None = None, llm: LLMRouter | None = None,
            *, wait_seconds: float = GATE_WAIT_SECONDS, interactive: bool = False) -> JobRun:
    """Run one job for one workspace in its own session. Returns the JobRun (detached).

    The run's ``message`` holds a short plain-English summary of what it found (or why it
    failed / was skipped); ``stats`` keeps the raw numbers plus the same ``summary``.
    ``interactive=True`` (the owner is waiting on screen) uses the short AI time limits.
    """
    if job not in JOBS:
        raise KeyError(job)
    lock = _lock(job, workspace_id)
    if not lock.acquire(blocking=False):
        return _record(job, workspace_id, "skipped", ALREADY_RUNNING_MESSAGE)
    try:
        if not _gate.acquire(timeout=max(0.0, wait_seconds)):
            return _record(job, workspace_id, "skipped", BUSY_MESSAGE)
        try:
            return _execute(job, workspace_id, hub, llm, interactive)
        finally:
            _gate.release()
    finally:
        lock.release()


def _jsonable(value):
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value]
    if isinstance(value, str | int | float | bool) or value is None:
        return value
    return str(value)


# --------------------------------------------------------------------------- start-up


def recover_interrupted_runs(before: datetime | None = None) -> int:
    """Mark runs left 'running' by a previous app session as failed. Returns how many."""
    cutoff = before or PROCESS_STARTED_AT
    try:
        with session_factory()() as db:
            result = db.execute(
                update(JobRun)
                .where(JobRun.status == "running", JobRun.started_at < cutoff)
                .values(status="failed", message=INTERRUPTED_MESSAGE, finished_at=now())
            )
            db.commit()
            count = result.rowcount or 0
    except Exception:
        log.error("could not tidy up interrupted job runs: %s", traceback.format_exc())
        return 0
    if count:
        log.info("marked %d interrupted job run(s) as failed", count)
    return count


def _last_successes(db: Session) -> dict[tuple[str, int], datetime]:
    rows = db.execute(
        select(JobRun.job, JobRun.workspace_id, func.max(JobRun.finished_at))
        .where(JobRun.status == "success", JobRun.finished_at.is_not(None))
        .group_by(JobRun.job, JobRun.workspace_id)
    ).all()
    return {(job, ws): finished for job, ws, finished in rows if ws is not None}


def plan_first_runs(current: datetime | None = None) -> dict[str, datetime]:
    """When each interval job should first run after the app starts (naive UTC).

    A job is due for a workspace when that workspace never ran it successfully or its last
    success is older than the job's interval. Due jobs start soon after launch, staggered in
    CATCH_UP_ORDER; the rest keep their normal rhythm (last success + interval).
    """
    current = current or now()
    with session_factory()() as db:
        workspace_ids = list(db.scalars(select(Workspace.id)))
        last = _last_successes(db)
    plan: dict[str, datetime] = {}
    order = [j for j in CATCH_UP_ORDER if j in JOBS] + [
        j for j in JOBS if j not in CATCH_UP_ORDER
    ]
    slot = 0
    for name in order:
        hours = JOBS[name]["hours"]
        if not hours:
            continue
        interval = timedelta(hours=hours)
        if not workspace_ids:  # nobody has signed up yet: keep the normal rhythm
            plan[name] = current + interval
            continue
        # The workspace that is most behind decides.
        times = [last.get((name, ws)) for ws in workspace_ids]
        due = any(t is None or t + interval <= current for t in times)
        if due:
            plan[name] = current + CATCH_UP_FIRST_DELAY + slot * CATCH_UP_GAP
            slot += 1
        else:
            plan[name] = min(t for t in times if t is not None) + interval
    return plan


def run_for_all(job: str) -> None:
    """Scheduled run for every workspace that is due (skips ones refreshed recently, e.g.
    by a manual "Run now")."""
    hours = JOBS[job]["hours"]
    with session_factory()() as db:
        ids = list(db.scalars(select(Workspace.id)))
        last = _last_successes(db)
    fresh_after = now() - timedelta(hours=hours * 0.9) if hours else None
    for ws in ids:
        done = last.get((job, ws))
        if fresh_after is not None and done is not None and done > fresh_after:
            continue
        run_job(job, ws, wait_seconds=SCHEDULED_GATE_WAIT_SECONDS)


_scheduler = None


def start_scheduler(catch_up: bool = True):
    """Start interval jobs. Always tidies up runs interrupted by a previous session, even when
    the scheduler itself is disabled (tests, some server set-ups)."""
    global _scheduler
    if _scheduler is not None:
        return _scheduler
    recover_interrupted_runs()
    if not get_settings().scheduler_enabled:
        return _scheduler
    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.triggers.interval import IntervalTrigger

    try:
        first = plan_first_runs() if catch_up else {}
    except Exception:
        log.error("could not plan catch-up runs: %s", traceback.format_exc())
        first = {}
    sched = BackgroundScheduler(timezone="UTC", job_defaults={"coalesce": True, "max_instances": 1})
    for name, spec in JOBS.items():
        if not spec["hours"]:
            continue
        kwargs = {}
        if name in first:
            # Stored datetimes are naive UTC; APScheduler needs an aware one.
            kwargs["next_run_time"] = first[name].replace(tzinfo=UTC)
        sched.add_job(
            run_for_all, IntervalTrigger(hours=spec["hours"], timezone="UTC"), args=[name],
            id=name, misfire_grace_time=int(spec["hours"] * 3600), **kwargs,
        )
    sched.start()
    _scheduler = sched
    log.info("scheduler started with %d jobs", len(sched.get_jobs()))
    return sched


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None


def next_runs() -> dict[str, str | None]:
    if _scheduler is None:
        return {}
    return {j.id: j.next_run_time.isoformat() if j.next_run_time else None for j in _scheduler.get_jobs()}
