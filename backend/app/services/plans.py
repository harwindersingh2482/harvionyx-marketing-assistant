"""Plans and feature flags. Memberships/billing later only add rows here + a webhook."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import Plan, Workspace

ALL_FEATURES = [
    "trends",
    "news",
    "competitors",
    "trend_fusion",
    "briefs",
    "analytics",
    "learning_loop",
    "commerce",
]

DEFAULT_PLANS = [
    {
        "code": "free",
        "name": "Free",
        "limits": {"competitors": 50, "briefs_per_day": 100, "countries": 15},
        "features": ALL_FEATURES,
    },
]


def seed_plans(db: Session) -> None:
    for spec in DEFAULT_PLANS:
        plan = db.get(Plan, spec["code"])
        if plan is None:
            db.add(Plan(**spec))
        else:
            plan.name, plan.limits, plan.features = spec["name"], spec["limits"], spec["features"]


def workspace_plan(db: Session, workspace: Workspace) -> Plan:
    plan = db.get(Plan, workspace.plan_code)
    if plan is None:
        seed_plans(db)
        plan = db.get(Plan, "free")
    if plan is None:  # pragma: no cover - seed_plans always creates it
        raise RuntimeError("free plan missing")
    return plan


def has_feature(db: Session, workspace: Workspace, feature: str) -> bool:
    return feature in (workspace_plan(db, workspace).features or [])


def limit(db: Session, workspace: Workspace, name: str, default: int = 0) -> int:
    return int((workspace_plan(db, workspace).limits or {}).get(name, default))
