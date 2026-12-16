"""Settings (quota, retention, wipe-all, wipe-logs) & Billing (boss-pay, CN invoice, MoR HMAC webhook)."""

from __future__ import annotations

import datetime
import json
import re
import secrets
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings, utc_now
from app.deps import AuthContext, get_auth_context, get_raw_db, require_admin
from app.models import (
    AuditRun,
    BillingWebhookEvent,
    BossPayLink,
    CnInvoiceRequest,
    RuleFinding,
    UpgradeReservation,
    WipeReceiptLog,
    Workspace,
)
from app.security import reject_dangerous_html, sanitize_search_query, verify_mor_hmac_signature
from app.services.quota_service import PLAN_CATALOG, apply_plan_upgrade, effective_audit_cap, get_or_create_quota
from app.services.wipe_service import wipe_all_workspace_audits
from doc_core.l2_adapters import l2_runtime_status

router = APIRouter(tags=["settings_billing"])

_CN_USCC_RE = re.compile(r"^[0-9A-HJ-NPQRTUWXY]{18}$")
_CN_PLANS = {"EXPORTER_CNY", "FORWARDER_CNY", "ENTERPRISE_CNY"}
_USD_PLANS = {"EXPORTER_USD", "FORWARDER_USD", "ENTERPRISE_USD"}
_BOSS_PAY_PLAN_NAMES: dict[str, str] = {
    "EXPORTER": "Exporter",
    "FORWARDER": "Forwarder",
    "ENTERPRISE": "Enterprise",
}


def _as_utc(dt: datetime.datetime) -> datetime.datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def _boss_pay_plan_meta(target_plan: str, billing_region: str) -> tuple[str, int, str]:
    tier = target_plan.strip().upper()
    spec = PLAN_CATALOG.get(tier, PLAN_CATALOG["EXPORTER"])
    currency = "USD" if billing_region == "INTL_USD" else "CNY"
    price = int(spec["intl_usd_price"] if billing_region == "INTL_USD" else spec["cn_cny_price"])
    name = _BOSS_PAY_PLAN_NAMES.get(tier, tier.title())
    return name, price, currency


class RetentionUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    retention_days: Literal[1, 7, 30, 60]


class WipeAllRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm_text: str
    acknowledged: Literal[True]

    @field_validator("confirm_text")
    @classmethod
    def _v_exact(cls, v: str) -> str:
        if v != "WIPE ALL":
            raise ValueError("Confirmation phrase must be exact 'WIPE ALL'")
        return v


class BossPayCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_plan: Literal["EXPORTER", "FORWARDER", "ENTERPRISE"] = "EXPORTER"


class CnInvoiceRequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company_name: str = Field(..., min_length=2, max_length=180)
    tax_id: str = Field(..., min_length=18, max_length=18)
    invoice_type: Literal["VAT_SPECIAL", "VAT_NORMAL"] = "VAT_SPECIAL"
    plan_code: Literal["EXPORTER_CNY", "FORWARDER_CNY", "ENTERPRISE_CNY"]
    contact_name: str = Field(..., min_length=1, max_length=80)
    contact_phone: str = Field(..., min_length=6, max_length=32)

    @field_validator("tax_id")
    @classmethod
    def _v_tax_id(cls, v: str) -> str:
        up = v.strip().upper()
        if not _CN_USCC_RE.match(up):
            raise ValueError("tax_id must be a valid 18-character Unified Social Credit Code")
        return up

    @field_validator("company_name", "contact_name", "contact_phone")
    @classmethod
    def _v_safe(cls, v: str) -> str:
        return reject_dangerous_html(v)


class CheckoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_code: str = Field(..., max_length=32)
    contact_email: str | None = Field(default=None, max_length=180)


def _validate_region_plan(billing_region: str, plan_code: str) -> str:
    pc = plan_code.strip().upper()
    if billing_region == "INTL_USD":
        if pc in _CN_PLANS or pc.endswith("_CNY"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "CROSS_REGION_PLAN_FORBIDDEN", "message": "Selected plan does not match workspace billing region"},
            )
    elif billing_region == "CN_CNY":
        if pc in _USD_PLANS or pc.endswith("_USD"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "CROSS_REGION_PLAN_FORBIDDEN", "message": "Selected plan does not match workspace billing region"},
            )
    return pc


@router.get("/api/v1/settings/quota")
def get_quota_settings(
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict:
    db.info["workspace_id"] = ctx.workspace.id
    q = get_or_create_quota(db, ctx.workspace)
    db.commit()

    cap = effective_audit_cap(ctx.workspace.plan_tier, q.audits_limit)
    usage_pct = round((q.audits_used / q.audits_limit) * 100, 1) if q.audits_limit > 0 else 100.0
    # Checkout mode is 'mor' ONLY when BOTH mor_api_key AND mor_checkout_base_url are configured (P0-15)
    mor_ready = bool(settings.mor_api_key.strip() and settings.mor_checkout_base_url.strip())
    l2_cfg = settings.l2_vision_config()
    l2_stat = l2_runtime_status(
        api_key=l2_cfg["api_key"],
        endpoint=l2_cfg["endpoint"],
        model=l2_cfg["model"],
        protocol=l2_cfg["protocol"],
        enable_local_tesseract=l2_cfg["enable_local_tesseract"],
    )

    region = ctx.workspace.billing_region
    currency = "USD" if region == "INTL_USD" else "CNY"
    plans = [
        {
            "tier": tier,
            "plan_code": f"{tier}_{currency}",
            "currency": currency,
            "monthly_price": spec["intl_usd_price"] if region == "INTL_USD" else spec["cn_cny_price"],
            "audits_limit": spec["audits_limit"],
            "l2_pages_limit": spec["l2_pages_limit"],
            "seats_limit": spec["seats_limit"],
        }
        for tier, spec in PLAN_CATALOG.items()
    ]

    return {
        "workspace_id": ctx.workspace.id,
        "workspace_name": ctx.workspace.name,
        "role": ctx.user.role,
        "billing_region": region,
        "currency": currency,
        "plan_tier": ctx.workspace.plan_tier,
        "retention_days": ctx.workspace.retention_days,
        "period_ym": q.period_ym,
        "audits_used": q.audits_used,
        "audits_limit": q.audits_limit,
        "effective_audit_cap": cap,
        "usage_pct": usage_pct,
        "in_elastic_buffer": q.audits_used >= q.audits_limit and q.audits_used < cap,
        "quota_exhausted": q.audits_used >= cap,
        "l2_pages_used": q.l2_pages_used,
        "l2_pages_limit": q.l2_pages_limit,
        "seats_limit": q.seats_limit,
        "checkout_mode": "mor" if mor_ready else "reservation",
        "l2_available": bool(l2_stat["available"]),
        "l2_engine": str(l2_stat["engine"]),
        "plans": plans,
    }


@router.get("/api/v1/settings/retention-impact")
def preview_retention_impact(
    retention_days: int = Query(...),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict:
    """Compute exact count of active audits that would immediately become eligible for TTL wipe."""
    if retention_days not in (1, 7, 30, 60):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "INVALID_RETENTION_DAYS", "message": "retention_days must be one of 1, 7, 30, 60"},
        )
    db.info["workspace_id"] = ctx.workspace.id
    active = list(
        db.execute(
            select(AuditRun).where(
                AuditRun.workspace_id == ctx.workspace.id,
                AuditRun.status != "WIPED",
            )
        ).scalars().all()
    )
    now = utc_now()
    delta = datetime.timedelta(days=retention_days)
    eligible = sum(1 for a in active if (_as_utc(a.created_at) + delta) <= now)
    return {
        "retention_days": retention_days,
        "eligible_immediately_count": eligible,
        "total_active_audits": len(active),
    }


@router.patch("/api/v1/settings/retention")
def update_retention(
    body: RetentionUpdateRequest,
    ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_raw_db),
) -> dict:
    db.info["workspace_id"] = ctx.workspace.id
    ws = db.execute(select(Workspace).where(Workspace.id == ctx.workspace.id)).scalars().first()
    assert ws is not None
    ws.retention_days = body.retention_days

    # Recalculate expires_at on all non-wiped audits of this workspace
    audits = list(
        db.execute(
            select(AuditRun).where(
                AuditRun.workspace_id == ctx.workspace.id,
                AuditRun.status != "WIPED",
            )
        ).scalars().all()
    )
    for a in audits:
        a.expires_at = a.created_at + datetime.timedelta(days=body.retention_days)
    db.commit()
    return {"retention_days": ws.retention_days, "updated_audits": len(audits)}


@router.post("/api/v1/settings/wipe-all")
def wipe_all_endpoint(
    body: WipeAllRequest,
    ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_raw_db),
) -> dict:
    db.info["workspace_id"] = ctx.workspace.id
    return wipe_all_workspace_audits(db, workspace_id=ctx.workspace.id, wiped_by=ctx.user.id)


@router.get("/api/v1/settings/wipe-logs")
def list_wipe_logs(
    q: str | None = Query(default=None),
    trigger_mode: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_raw_db),
) -> dict:
    db.info["workspace_id"] = ctx.workspace.id
    stmt = select(WipeReceiptLog).where(WipeReceiptLog.workspace_id == ctx.workspace.id)
    if trigger_mode in ("MANUAL_SINGLE", "MANUAL_ALL", "SCHEDULED_TTL"):
        stmt = stmt.where(WipeReceiptLog.trigger_mode == trigger_mode)
    stmt = stmt.order_by(WipeReceiptLog.wiped_at.desc())
    all_rows = list(db.execute(stmt).scalars().all())

    clean_q = sanitize_search_query(q).lower()
    if clean_q:
        filtered = []
        for row in all_rows:
            if clean_q in row.audit_id.lower() or any(
                clean_q in (h.get("sha256_hash", "").lower()) for h in (row.document_hashes_json or [])
            ):
                filtered.append(row)
        all_rows = filtered

    total = len(all_rows)
    start = (page - 1) * page_size
    page_items = all_rows[start : start + page_size]

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [
            {
                "id": r.id,
                "audit_id": r.audit_id,
                "trigger_mode": r.trigger_mode,
                "document_hashes": r.document_hashes_json,
                "wiped_at": r.wiped_at.isoformat(),
                "receipt_expires_at": r.receipt_expires_at.isoformat(),
            }
            for r in page_items
        ],
    }


@router.post("/api/v1/billing/boss-pay-link")
def create_boss_pay_link(
    body: BossPayCreateRequest | None = None,
    ctx: AuthContext = Depends(get_auth_context),  # Both MEMBER and ADMIN allowed!
    db: Session = Depends(get_raw_db),
) -> dict:
    db.info["workspace_id"] = ctx.workspace.id
    target_plan = (body.target_plan if body else "EXPORTER").upper()
    p0_count = len(
        db.execute(
            select(RuleFinding).where(
                RuleFinding.workspace_id == ctx.workspace.id,
                RuleFinding.severity == "P0",
            )
        ).scalars().all()
    )
    # P1-23: Zero discrepancies must NEVER produce fictional intercepted savings
    if p0_count == 0:
        est = ""
    else:
        low_usd = p0_count * 100
        high_usd = p0_count * 350
        est = (
            f"${low_usd:,} - ${high_usd:,}"
            if ctx.workspace.billing_region == "INTL_USD"
            else f"¥{low_usd * 7:,} - ¥{high_usd * 7:,}"
        )

    plan_name, monthly_price, currency = _boss_pay_plan_meta(target_plan, ctx.workspace.billing_region)
    now = utc_now()
    expires = now + datetime.timedelta(days=7)
    token = secrets.token_urlsafe(36)

    link = BossPayLink(
        workspace_id=ctx.workspace.id,
        token=token,
        billing_region=ctx.workspace.billing_region,
        target_plan=target_plan,
        p0_intercepted_count=p0_count,
        estimated_savings_range=est,
        expires_at=expires,
    )
    db.add(link)
    db.commit()
    return {
        "token": token,
        "url_path": f"/api/v1/billing/boss-pay/{token}",
        "billing_region": link.billing_region,
        "target_plan": link.target_plan,
        "plan_name": plan_name,
        "monthly_price": monthly_price,
        "currency": currency,
        "p0_intercepted_count": link.p0_intercepted_count,
        "estimated_savings_range": link.estimated_savings_range,
        "expires_at": link.expires_at.isoformat(),
    }


@router.get("/api/v1/billing/boss-pay/{token}")
def read_boss_pay_link(token: str, db: Session = Depends(get_raw_db)) -> dict:
    """Public read-only desensitized summary for boss payment approval (expires in 7 days)."""
    link = db.execute(
        select(BossPayLink)
        .where(BossPayLink.token == token)
        .execution_options(allow_system_bypass=True)
    ).scalars().first()
    if link is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment link not found")
    exp = _as_utc(link.expires_at)
    if utc_now() > exp:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="Payment link expired")
    plan_name, monthly_price, currency = _boss_pay_plan_meta(link.target_plan, link.billing_region)
    savings = "" if link.p0_intercepted_count == 0 else link.estimated_savings_range
    return {
        "billing_region": link.billing_region,
        "target_plan": link.target_plan,
        "plan_name": plan_name,
        "monthly_price": monthly_price,
        "currency": currency,
        "p0_intercepted_count": link.p0_intercepted_count,
        "estimated_savings_range": savings,
        "expires_at": link.expires_at.isoformat(),
    }


@router.post("/api/v1/billing/cn-invoice-request", status_code=status.HTTP_201_CREATED)
def create_cn_invoice_request(
    body: CnInvoiceRequestBody,
    ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_raw_db),
) -> dict:
    _validate_region_plan(ctx.workspace.billing_region, body.plan_code)
    db.info["workspace_id"] = ctx.workspace.id
    res_no = f"CNINV-{utc_now().strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"
    req = CnInvoiceRequest(
        workspace_id=ctx.workspace.id,
        reservation_no=res_no,
        company_name=body.company_name,
        tax_id=body.tax_id,
        invoice_type=body.invoice_type,
        plan_code=body.plan_code,
        contact_name=body.contact_name,
        contact_phone=body.contact_phone,
        status="PENDING_REVIEW",
    )
    db.add(req)
    db.commit()
    return {
        "id": req.id,
        "reservation_no": req.reservation_no,
        "plan_code": req.plan_code,
        "status": req.status,
        "created_at": req.created_at.isoformat(),
    }


@router.post("/api/v1/billing/checkout")
def initiate_checkout(
    body: CheckoutRequest,
    ctx: AuthContext = Depends(require_admin),
    db: Session = Depends(get_raw_db),
) -> dict:
    plan_code = _validate_region_plan(ctx.workspace.billing_region, body.plan_code)
    mor_ready = bool(settings.mor_api_key.strip() and settings.mor_checkout_base_url.strip())
    if not mor_ready:
        db.info["workspace_id"] = ctx.workspace.id
        res_no = f"RES-{utc_now().strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"
        contact_email = (body.contact_email or ctx.user.email or "").strip()[:180] or None
        if contact_email:
            contact_email = reject_dangerous_html(contact_email, "contact_email")
        rec = UpgradeReservation(
            workspace_id=ctx.workspace.id,
            reservation_no=res_no,
            plan_code=plan_code,
            contact_email=contact_email,
            status="PENDING_REVIEW",
        )
        db.add(rec)
        db.commit()
        return {
            "id": rec.id,
            "checkout_mode": "reservation",
            "plan_code": rec.plan_code,
            "reservation_no": rec.reservation_no,
            "status": rec.status,
            "created_at": rec.created_at.isoformat(),
            "message": "Online checkout is in reservation mode; your upgrade request has been recorded.",
        }
    return {
        "checkout_mode": "mor",
        "plan_code": plan_code,
        "checkout_url": f"{settings.mor_checkout_base_url.strip().rstrip('/')}/{secrets.token_urlsafe(12)}",
    }


@router.post("/api/v1/billing/webhooks/mor")
async def mor_webhook(request: Request, db: Session = Depends(get_raw_db)) -> dict:
    raw_body = await request.body()
    sig = request.headers.get("x-mor-signature") or request.headers.get("paddle-signature")
    if not verify_mor_hmac_signature(raw_body, sig):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid webhook signature")

    try:
        data = json.loads(raw_body.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Malformed webhook JSON")

    event_id = str(data.get("event_id") or "").strip()
    workspace_id = str(data.get("workspace_id") or "").strip()
    plan_tier = str(data.get("plan_tier") or "").strip().upper()
    event_type = str(data.get("event_type") or "subscription.activated")
    provider_cid = data.get("provider_customer_id")

    if not event_id or not workspace_id or plan_tier not in PLAN_CATALOG:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid webhook payload")

    existing_evt = db.execute(
        select(BillingWebhookEvent)
        .where(BillingWebhookEvent.event_id == event_id)
        .execution_options(allow_system_bypass=True)
    ).scalars().first()
    if existing_evt is not None:
        return {"ok": True, "idempotent_replay": True, "event_id": event_id}

    ws = db.execute(select(Workspace).where(Workspace.id == workspace_id)).scalars().first()
    if ws is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")

    db.info["workspace_id"] = ws.id
    q = apply_plan_upgrade(db, ws, plan_tier=plan_tier, provider_customer_id=provider_cid)
    db.add(
        BillingWebhookEvent(
            workspace_id=ws.id,
            event_id=event_id,
            event_type=event_type,
            plan_tier=plan_tier,
        )
    )
    db.commit()
    return {
        "ok": True,
        "idempotent_replay": False,
        "event_id": event_id,
        "plan_tier": ws.plan_tier,
        "audits_limit": q.audits_limit,
        "l2_pages_limit": q.l2_pages_limit,
    }
