"""FastAPI dependencies for DB sessions, strict JWT auth, Fail-Closed tenant context, CSRF, and RBAC."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Generator

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import User, Workspace
from app.security import ACCESS_COOKIE, decode_jwt, verify_csrf_and_origin


@dataclass
class AuthContext:
    user: User
    workspace: Workspace


def get_session_factory(request: Request) -> sessionmaker[Session]:
    return request.app.state.session_factory


def get_raw_db(request: Request) -> Generator[Session, None, None]:
    factory: sessionmaker[Session] = request.app.state.session_factory
    db = factory()
    try:
        yield db
    finally:
        db.close()


def get_auth_context(request: Request, db: Session = Depends(get_raw_db)) -> AuthContext:
    """Authenticate solely from verified HttpOnly JWT cookie and DB truth (ignores spoofed headers/body)."""
    token = request.cookies.get(ACCESS_COOKIE)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")

    payload = decode_jwt(token)
    if payload.get("typ") != "access":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token type")

    user_id = str(payload["sub"])
    wid = str(payload["wid"])
    tv = int(payload["tv"])

    # Verify CSRF & Origin on all authenticated write methods
    verify_csrf_and_origin(request)

    user = db.execute(
        select(User)
        .where(User.id == user_id, User.workspace_id == wid)
        .execution_options(allow_system_bypass=True)
    ).scalars().first()
    if user is None or user.token_version != tv:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session revoked or invalid")

    ws = db.execute(select(Workspace).where(Workspace.id == user.workspace_id)).scalars().first()
    if ws is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Workspace not found")

    # Bind Fail-Closed tenant context onto this Session for all downstream queries
    db.info["workspace_id"] = user.workspace_id
    return AuthContext(user=user, workspace=ws)


def require_admin(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
    if ctx.user.role != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "ADMIN_REQUIRED", "message": "Administrator privileges required"},
        )
    return ctx
