"""Master Parties & HS Codes CRUD endpoints with strict tenant isolation, XSS rejection, and uniqueness."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import utc_now
from app.deps import AuthContext, get_auth_context, get_raw_db
from app.models import MasterHsCode, MasterParty
from app.security import reject_dangerous_html, sanitize_search_query
from trade_domain.normalizers import normalize_hs_digits

router = APIRouter(prefix="/api/v1/masters", tags=["masters"])


class PartyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    party_role: Literal["SHIPPER", "CONSIGNEE", "NOTIFY"]
    canonical_name: str = Field(..., min_length=2, max_length=240)
    canonical_address: str = Field(default="", max_length=1000)

    @field_validator("canonical_name", "canonical_address")
    @classmethod
    def _v_no_html(cls, v: str) -> str:
        return reject_dangerous_html(v)


class PartyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    party_role: Literal["SHIPPER", "CONSIGNEE", "NOTIFY"] | None = None
    canonical_name: str | None = Field(default=None, min_length=2, max_length=240)
    canonical_address: str | None = Field(default=None, max_length=1000)
    verified: bool | None = None

    @field_validator("canonical_name", "canonical_address")
    @classmethod
    def _v_no_html(cls, v: str | None) -> str | None:
        return reject_dangerous_html(v) if v is not None else None


class HsCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hs_code: str = Field(..., min_length=6, max_length=20)
    description: str = Field(default="", max_length=480)

    @field_validator("hs_code")
    @classmethod
    def _v_hs(cls, v: str) -> str:
        ok, cleaned = normalize_hs_digits(v)
        if not ok:
            raise ValueError("HS code must contain 6 to 10 digits after removing dots")
        return cleaned

    @field_validator("description")
    @classmethod
    def _v_desc(cls, v: str) -> str:
        return reject_dangerous_html(v, "description")


class HsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hs_code: str | None = Field(default=None, min_length=6, max_length=20)
    description: str | None = Field(default=None, max_length=480)
    verified: bool | None = None

    @field_validator("hs_code")
    @classmethod
    def _v_hs(cls, v: str | None) -> str | None:
        if v is None:
            return None
        ok, cleaned = normalize_hs_digits(v)
        if not ok:
            raise ValueError("HS code must contain 6 to 10 digits after removing dots")
        return cleaned

    @field_validator("description")
    @classmethod
    def _v_desc(cls, v: str | None) -> str | None:
        return reject_dangerous_html(v, "description") if v is not None else None


def _party_dto(p: MasterParty) -> dict:
    return {
        "id": p.id,
        "party_role": p.party_role,
        "canonical_name": p.canonical_name,
        "canonical_address": p.canonical_address,
        "source": p.source,
        "source_audit_id": p.source_audit_id,
        "source_audit_ref": p.source_audit_ref,
        "verified": bool(p.verified),
        "reviewed_at": p.reviewed_at.isoformat() if p.reviewed_at else None,
        "created_at": p.created_at.isoformat(),
    }


def _hs_dto(h: MasterHsCode) -> dict:
    return {
        "id": h.id,
        "hs_code": h.hs_code,
        "description": h.description,
        "source": h.source,
        "source_audit_id": h.source_audit_id,
        "source_audit_ref": h.source_audit_ref,
        "verified": bool(h.verified),
        "reviewed_at": h.reviewed_at.isoformat() if h.reviewed_at else None,
        "created_at": h.created_at.isoformat(),
    }


@router.get("/parties")
def list_parties(
    q: str | None = Query(default=None),
    party_role: str | None = Query(default=None),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict:
    db.info["workspace_id"] = ctx.workspace.id
    stmt = select(MasterParty).where(MasterParty.workspace_id == ctx.workspace.id)
    if party_role in ("SHIPPER", "CONSIGNEE", "NOTIFY"):
        stmt = stmt.where(MasterParty.party_role == party_role)
    clean_q = sanitize_search_query(q)
    if clean_q:
        like = f"%{clean_q.lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(MasterParty.canonical_name).like(like),
                func.lower(MasterParty.canonical_address).like(like),
            )
        )
    stmt = stmt.order_by(MasterParty.created_at.desc())
    items = list(db.execute(stmt).scalars().all())
    return {"items": [_party_dto(p) for p in items], "total": len(items)}


@router.post("/parties", status_code=status.HTTP_201_CREATED)
def create_party(
    body: PartyCreate,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict:
    db.info["workspace_id"] = ctx.workspace.id
    norm = " ".join(body.canonical_name.upper().split())
    now = utc_now()
    p = MasterParty(
        workspace_id=ctx.workspace.id,
        party_role=body.party_role,
        canonical_name=body.canonical_name,
        normalized_name=norm,
        canonical_address=body.canonical_address,
        source="MANUAL",
        verified=True,
        reviewed_at=now,
    )
    db.add(p)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "DUPLICATE_MASTER_PARTY", "message": "Party with this role and name already exists"},
        )
    return _party_dto(p)


@router.patch("/parties/{party_id}")
def update_party(
    party_id: str,
    body: PartyUpdate,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict:
    db.info["workspace_id"] = ctx.workspace.id
    p = db.execute(
        select(MasterParty).where(MasterParty.id == party_id, MasterParty.workspace_id == ctx.workspace.id)
    ).scalars().first()
    if p is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Master party not found")
    if body.party_role is not None:
        p.party_role = body.party_role
    if body.canonical_name is not None:
        p.canonical_name = body.canonical_name
        p.normalized_name = " ".join(body.canonical_name.upper().split())
    if body.canonical_address is not None:
        p.canonical_address = body.canonical_address
    if body.verified is not None:
        p.verified = body.verified
        p.reviewed_at = utc_now() if body.verified else p.reviewed_at
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "DUPLICATE_MASTER_PARTY"})
    return _party_dto(p)


@router.delete("/parties/{party_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_party(
    party_id: str,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> None:
    db.info["workspace_id"] = ctx.workspace.id
    p = db.execute(
        select(MasterParty).where(MasterParty.id == party_id, MasterParty.workspace_id == ctx.workspace.id)
    ).scalars().first()
    if p is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Master party not found")
    db.delete(p)
    db.commit()


@router.get("/hs-codes")
def list_hs_codes(
    q: str | None = Query(default=None),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict:
    db.info["workspace_id"] = ctx.workspace.id
    stmt = select(MasterHsCode).where(MasterHsCode.workspace_id == ctx.workspace.id)
    clean_q = sanitize_search_query(q)
    if clean_q:
        like = f"%{clean_q.lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(MasterHsCode.hs_code).like(like),
                func.lower(MasterHsCode.description).like(like),
            )
        )
    stmt = stmt.order_by(MasterHsCode.created_at.desc())
    items = list(db.execute(stmt).scalars().all())
    return {"items": [_hs_dto(h) for h in items], "total": len(items)}


@router.post("/hs-codes", status_code=status.HTTP_201_CREATED)
def create_hs_code(
    body: HsCreate,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict:
    db.info["workspace_id"] = ctx.workspace.id
    now = utc_now()
    h = MasterHsCode(
        workspace_id=ctx.workspace.id,
        hs_code=body.hs_code,
        description=body.description,
        source="MANUAL",
        verified=True,
        reviewed_at=now,
    )
    db.add(h)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "DUPLICATE_HS_CODE", "message": "HS code already exists in this workspace"},
        )
    return _hs_dto(h)


@router.patch("/hs-codes/{hs_id}")
def update_hs_code(
    hs_id: str,
    body: HsUpdate,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict:
    db.info["workspace_id"] = ctx.workspace.id
    h = db.execute(
        select(MasterHsCode).where(MasterHsCode.id == hs_id, MasterHsCode.workspace_id == ctx.workspace.id)
    ).scalars().first()
    if h is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Master HS code not found")
    if body.hs_code is not None:
        h.hs_code = body.hs_code
    if body.description is not None:
        h.description = body.description
    if body.verified is not None:
        h.verified = body.verified
        h.reviewed_at = utc_now() if body.verified else h.reviewed_at
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "DUPLICATE_HS_CODE"})
    return _hs_dto(h)


@router.delete("/hs-codes/{hs_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_hs_code(
    hs_id: str,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> None:
    db.info["workspace_id"] = ctx.workspace.id
    h = db.execute(
        select(MasterHsCode).where(MasterHsCode.id == hs_id, MasterHsCode.workspace_id == ctx.workspace.id)
    ).scalars().first()
    if h is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Master HS code not found")
    db.delete(h)
    db.commit()
