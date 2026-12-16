"""Subscription plan catalog, billing-region pricing isolation, and atomic quota deduction."""

from __future__ import annotations

from typing import Any

from sqlalchemy import case, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import utc_now
from app.models import SubscriptionQuota, Workspace

PLAN_CATALOG: dict[str, dict[str, Any]] = {
    "FREE": {
        "audits_limit": 10,
        "l2_pages_limit": 10,
        "seats_limit": 1,
        "elastic_buffer_pct": 0,
        "intl_usd_price": 0,
        "cn_cny_price": 0,
    },
    "EXPORTER": {
        "audits_limit": 30,
        "l2_pages_limit": 30,
        "seats_limit": 2,
        "elastic_buffer_pct": 10,
        "intl_usd_price": 9,
        "cn_cny_price": 29,
    },
    "FORWARDER": {
        "audits_limit": 150,
        "l2_pages_limit": 150,
        "seats_limit": 5,
        "elastic_buffer_pct": 10,
        "intl_usd_price": 29,
        "cn_cny_price": 129,
    },
    "ENTERPRISE": {
        "audits_limit": 500,
        "l2_pages_limit": 500,
        "seats_limit": 20,
        "elastic_buffer_pct": 10,
        "intl_usd_price": 99,
        "cn_cny_price": 499,
    },
}


def current_period_ym() -> str:
    return utc_now().strftime("%Y-%m")


def effective_audit_cap(plan_tier: str, audits_limit: int) -> int:
    """FREE has strict 0% buffer (10/10 hard stop); paid plans get +10% elastic buffer (e.g. 30 -> 33)."""
    spec = PLAN_CATALOG.get(plan_tier.upper(), PLAN_CATALOG["FREE"])
    buf = spec["elastic_buffer_pct"]
    if buf <= 0:
        return audits_limit
    return audits_limit + (audits_limit * buf) // 100


def get_or_create_quota(
    db: Session,
    workspace: Workspace,
    *,
    period_ym: str | None = None,
) -> SubscriptionQuota:
    ym = period_ym or current_period_ym()
    q = db.execute(
        select(SubscriptionQuota).where(
            SubscriptionQuota.workspace_id == workspace.id,
            SubscriptionQuota.period_ym == ym,
        )
    ).scalars().first()
    if q is None:
        spec = PLAN_CATALOG.get(workspace.plan_tier.upper(), PLAN_CATALOG["FREE"])
        try:
            with db.begin_nested():
                q = SubscriptionQuota(
                    workspace_id=workspace.id,
                    period_ym=ym,
                    audits_used=0,
                    audits_limit=spec["audits_limit"],
                    l2_pages_used=0,
                    l2_pages_limit=spec["l2_pages_limit"],
                    seats_limit=spec["seats_limit"],
                )
                db.add(q)
                db.flush()
        except IntegrityError:
            # Concurrent worker created this period's quota row first; fetch it cleanly.
            q = db.execute(
                select(SubscriptionQuota).where(
                    SubscriptionQuota.workspace_id == workspace.id,
                    SubscriptionQuota.period_ym == ym,
                )
            ).scalars().first()
            if q is None:
                raise
    return q


def consume_audit_quota_atomic(
    db: Session,
    workspace: Workspace,
    *,
    period_ym: str | None = None,
) -> bool:
    """Atomically increment audits_used by 1 iff strictly below effective cap (prevents TOCTOU race)."""
    q = get_or_create_quota(db, workspace, period_ym=period_ym)
    cap = effective_audit_cap(workspace.plan_tier, q.audits_limit)
    res = db.execute(
        update(SubscriptionQuota)
        .where(
            SubscriptionQuota.id == q.id,
            SubscriptionQuota.workspace_id == workspace.id,
            SubscriptionQuota.audits_used < cap,
        )
        .values(audits_used=SubscriptionQuota.audits_used + 1, updated_at=utc_now())
    )
    return (res.rowcount or 0) == 1


def refund_audit_quota(
    db: Session,
    workspace: Workspace,
    *,
    period_ym: str | None = None,
) -> bool:
    """Atomically refund 1 audit credit to the EXACT period_ym originally charged."""
    ym = (period_ym or "").strip() or current_period_ym()
    res = db.execute(
        update(SubscriptionQuota)
        .where(
            SubscriptionQuota.workspace_id == workspace.id,
            SubscriptionQuota.period_ym == ym,
            SubscriptionQuota.audits_used > 0,
        )
        .values(audits_used=SubscriptionQuota.audits_used - 1, updated_at=utc_now())
    )
    return (res.rowcount or 0) == 1


def refund_audit_quota_atomic(
    db: Session,
    workspace: Workspace,
    *,
    period_ym: str | None = None,
) -> None:
    refund_audit_quota(db, workspace, period_ym=period_ym)


def consume_l2_pages_atomic(
    db: Session,
    workspace: Workspace,
    pages: int,
    *,
    period_ym: str | None = None,
) -> bool:
    """Atomically increment l2_pages_used by `pages` iff l2_pages_used + pages <= l2_pages_limit."""
    if pages <= 0:
        return True
    q = get_or_create_quota(db, workspace, period_ym=period_ym)
    res = db.execute(
        update(SubscriptionQuota)
        .where(
            SubscriptionQuota.id == q.id,
            SubscriptionQuota.workspace_id == workspace.id,
            SubscriptionQuota.l2_pages_used + pages <= SubscriptionQuota.l2_pages_limit,
        )
        .values(l2_pages_used=SubscriptionQuota.l2_pages_used + pages, updated_at=utc_now())
    )
    return (res.rowcount or 0) == 1


def refund_l2_pages_atomic(
    db: Session,
    workspace: Workspace,
    pages: int,
    *,
    period_ym: str | None = None,
) -> bool:
    """Atomically refund `pages` L2 OCR credits to the exact period_ym, safely clamped at 0."""
    if pages <= 0:
        return True
    ym = (period_ym or "").strip() or current_period_ym()
    res = db.execute(
        update(SubscriptionQuota)
        .where(
            SubscriptionQuota.workspace_id == workspace.id,
            SubscriptionQuota.period_ym == ym,
            SubscriptionQuota.l2_pages_used > 0,
        )
        .values(
            l2_pages_used=case(
                (SubscriptionQuota.l2_pages_used > pages, SubscriptionQuota.l2_pages_used - pages),
                else_=0,
            ),
            updated_at=utc_now(),
        )
    )
    return (res.rowcount or 0) == 1


def apply_plan_upgrade(
    db: Session,
    workspace: Workspace,
    *,
    plan_tier: str,
    provider_customer_id: str | None = None,
) -> SubscriptionQuota:
    tier = plan_tier.upper()
    if tier not in PLAN_CATALOG:
        raise ValueError(f"Unknown plan_tier: {plan_tier}")
    spec = PLAN_CATALOG[tier]
    workspace.plan_tier = tier
    q = get_or_create_quota(db, workspace)
    q.audits_limit = spec["audits_limit"]
    q.l2_pages_limit = spec["l2_pages_limit"]
    q.seats_limit = spec["seats_limit"]
    if provider_customer_id:
        q.provider_customer_id = provider_customer_id
    q.updated_at = utc_now()
    db.flush()
    return q
