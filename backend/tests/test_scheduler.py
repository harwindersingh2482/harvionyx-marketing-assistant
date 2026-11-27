"""Background jobs: run records, failure capture, overlap lock, summaries, desktop catch-up."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app import config
from app.db import session_factory
from app.jobs import scheduler
from app.models import JobRun, Trend
from app.services import news, scoring
from app.services.common import now


def test_run_job_records_success(db, workspace):
    run = scheduler.run_job("trends", workspace.id)
    assert run.status == "success" and run.finished_at and isinstance(run.stats, dict)
    assert db.scalars(select(JobRun)).one().job == "trends"


def test_failing_job_is_recorded_not_raised(db, workspace, monkeypatch):
    def boom(*_a):
        raise RuntimeError("connector exploded")

    monkeypatch.setitem(scheduler.JOBS, "news", {**scheduler.JOBS["news"], "fn": boom})
    run = scheduler.run_job("news", workspace.id)
    assert run.status == "failed" and "connector exploded" in run.message
    assert run.message.startswith("Stopped with an error")
    stored = db.scalars(select(JobRun)).one()
    assert stored.status == "failed" and stored.finished_at is not None


def test_overlapping_run_is_skipped(db, workspace):
    lock = scheduler._lock("metrics", workspace.id)
    lock.acquire()
    try:
        run = scheduler.run_job("metrics", workspace.id)
    finally:
        lock.release()
    assert run.status == "skipped" and run.message == scheduler.ALREADY_RUNNING_MESSAGE
    assert scheduler.run_job("metrics", workspace.id).status == "success"


def test_every_job_runs_on_demo_data(db, workspace):
    for name in scheduler.JOBS:
        run = scheduler.run_job(name, workspace.id)
        assert run.status == "success", (name, run.message)
        # Every finished run explains itself in plain words, for the Jobs screen.
        assert run.message and run.message == run.stats["summary"], name
        assert "Error" not in run.message and "{" not in run.message, run.message


def test_scheduler_disabled_in_tests():
    scheduler.start_scheduler()
    assert scheduler.next_runs() == {}
    scheduler.stop_scheduler()


# --------------------------------------------------------------------------- summaries


def test_summaries_read_naturally():
    trends_stats = {"collect": {"created": 12, "errors": ["a", "b"]}, "fusion": {"ideas": 4},
                    "scoring": {"scored": 5, "duplicates": 1}}
    text = scheduler.summarize("trends", trends_stats, blocked_trends=3)
    assert text == ("Found 12 new trends (3 blocked as unsafe) and made 4 post ideas from them. "
                    "Ranked 5 ideas and set aside 1 repeat. 2 sources could not be reached.")
    assert scheduler.summarize("news", {"collect": {"created": 1}}) == "Found 1 new news story."
    assert "Add some" in scheduler.summarize("competitor_monitor", {"monitor": {"competitors": 0}})
    assert scheduler.summarize("metrics", {"metrics": {"checked": 0}}) == "No published posts to update yet."
    assert scheduler.summarize("metrics", {"metrics": {"checked": 5, "updated": 3}}) == (
        "Updated the numbers for 3 of 5 published posts.")
    assert scheduler.summarize("score", {}) == "No new ideas to score."
    assert scheduler.summarize("unknown", {}) == "Finished."
    assert scheduler.summarize("trends", "not a dict") == "Found 0 new trends."  # never crashes


def test_trend_summary_counts_unsafe_trends(db, workspace, monkeypatch):
    def fake_trends(db_, ws, hub, llm):
        db_.add_all([
            Trend(workspace_id=ws, key="a", title="A"),
            Trend(workspace_id=ws, key="b", title="B", is_safe=False, safety_reason="tragedy"),
        ])
        return {"collect": {"created": 2}, "fusion": {"ideas": 0}, "scoring": {}}

    monkeypatch.setitem(scheduler.JOBS, "trends", {**scheduler.JOBS["trends"], "fn": fake_trends})
    run = scheduler.run_job("trends", workspace.id)
    assert run.message == "Found 2 new trends (1 blocked as unsafe)."


# --------------------------------------------------------------------------- SQLite write lock


def test_jobs_commit_between_phases(db, workspace, monkeypatch):
    """The next phase (often a slow AI call) must not start inside an open write transaction."""
    seen: list[bool] = []

    def collect(db_, ws, hub):
        db_.add(Trend(workspace_id=ws, key="k", title="T"))  # any write
        db_.flush()
        return {"created": 1}

    def score(db_, ws, llm):
        seen.append(db_.in_transaction())
        return {"scored": 0}

    monkeypatch.setattr(news, "collect_news", collect)
    monkeypatch.setattr(scoring, "score_new_ideas", score)
    assert scheduler.run_job("news", workspace.id).status == "success"
    assert seen == [False]


def test_jobs_run_one_at_a_time(db, workspace):
    scheduler._gate.acquire()
    try:
        run = scheduler.run_job("news", workspace.id, wait_seconds=0)
    finally:
        scheduler._gate.release()
    assert run.status == "skipped" and run.message == scheduler.BUSY_MESSAGE
    assert scheduler.run_job("news", workspace.id).status == "success"


def test_setup_failure_still_finishes_the_run(db, workspace, monkeypatch):
    def broken_hub():
        raise RuntimeError("no hub")

    monkeypatch.setattr(scheduler, "get_hub", broken_hub)
    from app.connectors.hub import set_hub_override

    set_hub_override(None)
    run = scheduler.run_job("news", workspace.id)
    assert run.status == "failed" and "no hub" in run.message
    assert db.scalars(select(JobRun.status)).all() == ["failed"]  # never left 'running'


# --------------------------------------------------------------------------- start-up


def _run(db, job, ws, status, finished_ago=None, started_ago=0.0):
    run = JobRun(job=job, workspace_id=ws, status=status,
                 started_at=now() - timedelta(hours=started_ago),
                 finished_at=now() - timedelta(hours=finished_ago) if finished_ago is not None else None)
    db.add(run)
    db.commit()
    return run


def test_interrupted_runs_are_marked_failed_on_start(db, workspace, monkeypatch):
    old = _run(db, "trends", workspace.id, "running", started_ago=2)
    monkeypatch.setattr(scheduler, "PROCESS_STARTED_AT", now())
    current = _run(db, "news", workspace.id, "running")  # started by this session: untouched
    scheduler.start_scheduler()  # disabled in tests, but still tidies up
    scheduler.stop_scheduler()
    db.expire_all()
    assert db.get(JobRun, old.id).status == "failed"
    assert db.get(JobRun, old.id).message == scheduler.INTERRUPTED_MESSAGE
    assert db.get(JobRun, old.id).finished_at is not None
    assert db.get(JobRun, current.id).status == "running"


def test_catch_up_plan_runs_overdue_jobs_soon_and_staggered(db, workspace):
    _run(db, "trends", workspace.id, "success", finished_ago=5)  # 3 h interval: overdue
    _run(db, "competitor_monitor", workspace.id, "success", finished_ago=1)  # 24 h: fresh
    _run(db, "news", workspace.id, "failed", finished_ago=0.5)  # a failure does not count
    t0 = now()
    plan = scheduler.plan_first_runs(t0)
    assert set(plan) == {n for n, s in scheduler.JOBS.items() if s["hours"]}
    assert plan["trends"] == t0 + scheduler.CATCH_UP_FIRST_DELAY  # first in line
    assert plan["news"] == t0 + scheduler.CATCH_UP_FIRST_DELAY + scheduler.CATCH_UP_GAP
    soon = sorted(v for k, v in plan.items() if k != "competitor_monitor")
    assert len(set(soon)) == len(soon)  # never all at once
    assert all(v - t0 < timedelta(minutes=10) for v in soon)
    expected = db.scalar(select(JobRun.finished_at).where(JobRun.job == "competitor_monitor"))
    assert plan["competitor_monitor"] == expected + timedelta(hours=24)


def test_catch_up_plan_without_workspaces_keeps_normal_rhythm():
    t0 = now()
    plan = scheduler.plan_first_runs(t0)
    assert plan["trends"] == t0 + timedelta(hours=3)


def test_enabled_scheduler_schedules_catch_up(db, workspace, monkeypatch):
    monkeypatch.setenv("SCHEDULER_ENABLED", "true")
    config.get_settings.cache_clear()
    try:
        scheduler.start_scheduler()
        runs = scheduler.next_runs()
        assert "trends" in runs and "score" not in runs
        job = scheduler._scheduler.get_job("trends")
        assert job.next_run_time is not None
        from datetime import UTC, datetime

        delay = job.next_run_time - datetime.now(UTC)
        assert timedelta(0) < delay < timedelta(minutes=10)
        assert job.misfire_grace_time == 3 * 3600
    finally:
        scheduler.stop_scheduler()
        config.get_settings.cache_clear()


def test_scheduled_run_skips_recently_refreshed_workspace(db, workspace):
    _run(db, "news", workspace.id, "success", finished_ago=0.1)
    scheduler.run_for_all("news")
    assert len(db.scalars(select(JobRun).where(JobRun.job == "news")).all()) == 1
    with session_factory()() as other:
        other.query(JobRun).delete()
        other.commit()
    scheduler.run_for_all("news")
    db.expire_all()
    assert db.scalars(select(JobRun.status).where(JobRun.job == "news")).all() == ["success"]


def test_run_now_can_use_short_ai_limits(db, workspace, monkeypatch):
    asked: list[bool] = []
    real = scheduler.get_llm

    def spy(interactive=True):
        asked.append(interactive)
        return real(interactive)

    monkeypatch.setattr(scheduler, "get_llm", spy)
    scheduler.run_job("score", workspace.id)
    scheduler.run_job("score", workspace.id, interactive=True)
    assert asked == [False, True]
