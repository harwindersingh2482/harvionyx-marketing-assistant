"""Shared API dependencies: auth context, feature gates."""

from __future__ import annotations

import hmac
from dataclasses import dataclass

import jwt
from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Membership, User, Workspace
from app.security import decode_access_token, password_stamp
from app.services.plans import has_feature


@dataclass
class Ctx:
    db: Session
    user: User
    workspace: Workspace

    @property
    def ws(self) -> int:
        return self.workspace.id


def _unauthorized(detail: str = "Not authenticated") -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})


def get_ctx(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> Ctx:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise _unauthorized()
    try:
        payload = decode_access_token(authorization.split(" ", 1)[1].strip())
        user_id, ws_id = int(payload["sub"]), int(payload["ws"])
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise _unauthorized("Invalid or expired token") from exc
    user = db.get(User, user_id)
    member = db.scalar(
        select(Membership).where(Membership.user_id == user_id, Membership.workspace_id == ws_id)
    )
    workspace = db.get(Workspace, ws_id)
    if not user or not member or not workspace:
        raise _unauthorized("Invalid or expired token")
    # Tokens made before this check existed carry no "pw" and stay valid until they expire.
    stamp = payload.get("pw")
    if stamp is not None and not hmac.compare_digest(str(stamp), password_stamp(user.password_hash)):
        raise _unauthorized("Your password was changed. Please sign in again.")
    return Ctx(db=db, user=user, workspace=workspace)


def feature(name: str):
    def check(ctx: Ctx = Depends(get_ctx)) -> Ctx:
        if not has_feature(ctx.db, ctx.workspace, name):
            raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, f"Your plan does not include {name}")
        return ctx

    return check


def not_found(what: str = "Item") -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found")
