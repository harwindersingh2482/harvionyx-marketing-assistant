"""Auth: first user registers (owner), then login. Sign-up stays closed unless ALLOW_SIGNUP.

Recovery for the single-owner desktop app: the owner gets a one-time code on their own PC
(tray menu or ``--reset-code``) and enters it on the login page with a new password.
"""

from __future__ import annotations

import math
import re
import threading
import time
from collections import deque

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import Ctx, get_ctx
from app.config import get_settings
from app.db import get_db
from app.models import Membership, User, Workspace
from app.security import create_access_token, hash_password, new_tracking_key, verify_password
from app.services import recovery
from app.services.common import get_profile
from app.services.plans import workspace_plan

router = APIRouter(prefix="/auth", tags=["auth"])
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_BEARER = "bearer"

LOGIN_MAX_FAILS = 10
RESET_MAX_FAILS = 5
CHANGE_MAX_FAILS = 5
WINDOW_SECONDS = 10 * 60
MIN_LENGTH_HELP = "Your password needs at least 8 characters."


class _FailureLimiter:
    """Counts failed tries per key inside a sliding window. In memory: a restart clears it."""

    def __init__(self, max_fails: int, window: float = WINDOW_SECONDS, clock=time.monotonic):
        self.max_fails = max_fails
        self.window = window
        self.clock = clock
        self._fails: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str) -> deque[float]:
        now = self.clock()
        q = self._fails.setdefault(key, deque())
        while q and now - q[0] >= self.window:
            q.popleft()
        return q

    def wait_seconds(self, key: str) -> int:
        """0 when the key may try again, else seconds until the oldest failure expires."""
        with self._lock:
            q = self._recent(key)
            if len(q) < self.max_fails:
                return 0
            return max(1, math.ceil(self.window - (self.clock() - q[0])))

    def fail(self, key: str) -> None:
        with self._lock:
            self._recent(key).append(self.clock())

    def clear(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)


def _limiters(request: Request) -> dict[str, _FailureLimiter]:
    state = request.app.state
    limiters = getattr(state, "auth_limiters", None)
    if limiters is None:
        limiters = {"login": _FailureLimiter(LOGIN_MAX_FAILS), "reset": _FailureLimiter(RESET_MAX_FAILS),
                    "change": _FailureLimiter(CHANGE_MAX_FAILS)}
        state.auth_limiters = limiters
    return limiters


def _client(request: Request) -> str:
    return request.client.host if request.client else "local"


def _too_many(wait: int, extra: str = "") -> HTTPException:
    minutes = max(1, math.ceil(wait / 60))
    unit = "minute" if minutes == 1 else "minutes"
    msg = f"Too many wrong tries. Please wait {minutes} {unit} and try again." + (f" {extra}" if extra else "")
    return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, msg, headers={"Retry-After": str(wait)})


def _clean_email(v: str) -> str:
    v = (v or "").strip().lower()
    if not EMAIL_RE.match(v):
        raise ValueError("please enter a valid email address, like you@example.com")
    return v


def _check_new_password(v: str) -> str:
    if len(v) < 8:
        raise ValueError(MIN_LENGTH_HELP)
    return v


class RegisterIn(BaseModel):
    email: str
    password: str = Field(max_length=200)
    name: str = Field(default="", max_length=120)
    workspace_name: str = Field(default="Harvionyx", max_length=120)

    _email = field_validator("email")(_clean_email)
    _password = field_validator("password")(_check_new_password)


class LoginIn(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=1000)


class ResetIn(BaseModel):
    email: str
    code: str = Field(max_length=40)
    new_password: str = Field(max_length=200)

    _email = field_validator("email")(_clean_email)
    _password = field_validator("new_password")(_check_new_password)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(max_length=200)

    _password = field_validator("new_password")(_check_new_password)


def _token_response(user: User, ws: Workspace) -> dict:
    return {
        "access_token": create_access_token(user.id, ws.id, user.password_hash),
        "token_type": _BEARER,
        "user": {"id": user.id, "email": user.email, "name": user.name},
        "workspace": {"id": ws.id, "name": ws.name, "plan": ws.plan_code},
    }


def _first_workspace(db: Session, user: User) -> Workspace:
    member = db.scalar(select(Membership).where(Membership.user_id == user.id).order_by(Membership.id))
    if not member:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account is not linked to a workspace.")
    return db.get(Workspace, member.workspace_id)


@router.get("/setup")
def setup_state(db: Session = Depends(get_db)) -> dict:
    users = db.scalar(select(func.count(User.id))) or 0
    return {"needs_setup": users == 0, "signup_open": users == 0 or get_settings().allow_signup}


@router.post("/register", status_code=201)
def register(body: RegisterIn, db: Session = Depends(get_db)) -> dict:
    users = db.scalar(select(func.count(User.id))) or 0
    if users > 0 and not get_settings().allow_signup:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "The owner account already exists, so new sign-ups are closed. Please sign in.")
    if db.scalar(select(User).where(User.email == body.email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists. Please sign in.")
    user = User(email=body.email, name=body.name.strip(), password_hash=hash_password(body.password))
    ws = Workspace(name=body.workspace_name.strip() or "Harvionyx", plan_code="free",
                   tracking_key=new_tracking_key())
    db.add_all([user, ws])
    db.flush()
    db.add(Membership(user_id=user.id, workspace_id=ws.id, role="owner"))
    get_profile(db, ws.id)
    db.commit()
    return _token_response(user, ws)


@router.post("/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)) -> dict:
    email = body.email.strip().lower()
    limiter = _limiters(request)["login"]
    key = f"{email}|{_client(request)}"
    wait = limiter.wait_seconds(key)
    if wait:
        raise _too_many(wait, "If you forgot your password, use 'Forgot password?'.")
    user = db.scalar(select(User).where(User.email == email))
    if not user or not verify_password(body.password, user.password_hash):
        limiter.fail(key)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
    limiter.clear(key)
    return _token_response(user, _first_workspace(db, user))


@router.post("/reset")
def reset_password(body: ResetIn, request: Request, db: Session = Depends(get_db)) -> dict:
    """Set a new password using a one-time code made on the owner's PC. Signs the owner in."""
    limiter = _limiters(request)["reset"]
    key = "reset"  # one code exists at a time, so every wrong try counts against it
    wait = limiter.wait_seconds(key)
    if wait:
        raise _too_many(wait, "Then get a new reset code and try again.")
    user = db.scalar(select(User).where(User.email == body.email))
    if not user or not recovery.consume_reset_code(body.code):
        limiter.fail(key)
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "That email or reset code is not right. Check both and try again. "
                            "A code works only once and stops working after 30 minutes.")
    limiter.clear(key)
    user.password_hash = hash_password(body.new_password)
    db.commit()
    return _token_response(user, _first_workspace(db, user))


@router.post("/change-password")
def change_password(body: ChangePasswordIn, request: Request, ctx: Ctx = Depends(get_ctx)) -> dict:
    limiter = _limiters(request)["change"]
    key = f"user:{ctx.user.id}"
    wait = limiter.wait_seconds(key)
    if wait:
        raise _too_many(wait)
    if not verify_password(body.current_password, ctx.user.password_hash):
        limiter.fail(key)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Your current password is not right.")
    limiter.clear(key)
    ctx.user.password_hash = hash_password(body.new_password)
    ctx.db.commit()
    # Other signed-in windows are signed out by the new password; this one gets a fresh token.
    return {"ok": True, "message": "Password changed. Use the new password next time you sign in.",
            "access_token": create_access_token(ctx.user.id, ctx.workspace.id, ctx.user.password_hash)}


@router.get("/me")
def me(ctx: Ctx = Depends(get_ctx)) -> dict:
    plan = workspace_plan(ctx.db, ctx.workspace)
    return {
        "user": {"id": ctx.user.id, "email": ctx.user.email, "name": ctx.user.name},
        "workspace": {"id": ctx.workspace.id, "name": ctx.workspace.name, "plan": plan.code,
                      "plan_name": plan.name, "features": plan.features, "limits": plan.limits},
    }
