"""SQLAlchemy 2.x portable models (SQLite WAL <-> PostgreSQL 16) for all TradeDocGuard tables."""

from __future__ import annotations

import datetime
import uuid
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.config import utc_now
from app.database import Base, TenantScopedMixin


def _uuid() -> str:
    return str(uuid.uuid4())


class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    billing_region: Mapped[str] = mapped_column(String(16), nullable=False, default="INTL_USD")
    plan_tier: Mapped[str] = mapped_column(String(24), nullable=False, default="FREE")
    retention_days: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class User(TenantScopedMixin, Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="ADMIN")
    locale: Mapped[str] = mapped_column(String(12), nullable=False, default="en")
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class SubscriptionQuota(TenantScopedMixin, Base):
    __tablename__ = "subscription_quotas"
    __table_args__ = (UniqueConstraint("workspace_id", "period_ym", name="uq_quota_ws_period"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    period_ym: Mapped[str] = mapped_column(String(7), nullable=False)
    audits_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    audits_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    l2_pages_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    l2_pages_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    seats_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    provider_customer_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class AuditRun(TenantScopedMixin, Base):
    __tablename__ = "audit_runs"
    __table_args__ = (
        Index("ix_audit_runs_ws_status", "workspace_id", "status"),
        Index("ix_audit_runs_expires", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reference_no: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    trade_mode: Mapped[str] = mapped_column(String(8), nullable=False, default="TT")
    lc_tolerance_pct: Mapped[str] = mapped_column(String(16), nullable=False, default="0")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="UPLOADING")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Decoupled string reference + snapshot so deleting master_parties never cascades or breaks old audits
    bound_master_party_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    bound_master_snapshot_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    summary_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    human_verified_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    exported_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    quota_charged_period: Mapped[str | None] = mapped_column(String(7), nullable=True)
    parsing_started_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    wiped_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_channel: Mapped[str] = mapped_column(String(16), nullable=False, default="WEB")
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class UploadedDocument(TenantScopedMixin, Base):
    __tablename__ = "uploaded_documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    audit_id: Mapped[str] = mapped_column(String(36), ForeignKey("audit_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    doc_type: Mapped[str] = mapped_column(String(16), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sheet_names_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    sheet_selector: Mapped[str | None] = mapped_column(String(120), nullable=True)
    page_range: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parse_tier: Mapped[str] = mapped_column(String(16), nullable=False, default="L1")
    gate_status: Mapped[str] = mapped_column(String(24), nullable=False, default="PASSED_L1")
    gate_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class ExtractedPayload(TenantScopedMixin, Base):
    __tablename__ = "extracted_payloads"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    audit_id: Mapped[str] = mapped_column(String(36), ForeignKey("audit_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    document_id: Mapped[str] = mapped_column(String(36), ForeignKey("uploaded_documents.id", ondelete="CASCADE"), nullable=False, index=True)
    structured_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    anchors_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    confidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    parser_overrides_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    document_defects_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    calibration_map_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class RuleFinding(TenantScopedMixin, Base):
    __tablename__ = "rule_findings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    audit_id: Mapped[str] = mapped_column(String(36), ForeignKey("audit_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    rule_id: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(24), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="OPEN")
    title_key: Mapped[str] = mapped_column(String(120), nullable=False)
    waivable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_human_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    detail_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    anchors_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    source_doc_types_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)


class MasterParty(TenantScopedMixin, Base):
    __tablename__ = "master_parties"
    __table_args__ = (UniqueConstraint("workspace_id", "party_role", "normalized_name", name="uq_master_party_ws_role_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    party_role: Mapped[str] = mapped_column(String(16), nullable=False)
    canonical_name: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(255), nullable=False)
    canonical_address: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source: Mapped[str] = mapped_column(String(24), nullable=False, default="MANUAL")
    source_audit_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_audit_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    reviewed_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class MasterHsCode(TenantScopedMixin, Base):
    __tablename__ = "master_hs_codes"
    __table_args__ = (UniqueConstraint("workspace_id", "hs_code", name="uq_master_hs_ws_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    hs_code: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    source: Mapped[str] = mapped_column(String(24), nullable=False, default="MANUAL")
    source_audit_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_audit_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    reviewed_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class WipeReceiptLog(TenantScopedMixin, Base):
    __tablename__ = "wipe_receipt_logs"
    __table_args__ = (UniqueConstraint("workspace_id", "audit_id", name="uq_wipe_receipt_ws_audit"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    audit_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    document_hashes_json: Mapped[list[dict[str, str]]] = mapped_column(JSON, nullable=False, default=list)
    trigger_mode: Mapped[str] = mapped_column(String(24), nullable=False)
    wiped_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    wiped_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    receipt_expires_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BillingWebhookEvent(TenantScopedMixin, Base):
    __tablename__ = "billing_webhook_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    event_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    plan_tier: Mapped[str] = mapped_column(String(24), nullable=False)
    processed_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class CnInvoiceRequest(TenantScopedMixin, Base):
    __tablename__ = "cn_invoice_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    reservation_no: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    company_name: Mapped[str] = mapped_column(String(200), nullable=False)
    tax_id: Mapped[str] = mapped_column(String(32), nullable=False)
    invoice_type: Mapped[str] = mapped_column(String(32), nullable=False)
    plan_code: Mapped[str] = mapped_column(String(32), nullable=False)
    contact_name: Mapped[str] = mapped_column(String(100), nullable=False)
    contact_phone: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING_REVIEW")
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class BossPayLink(TenantScopedMixin, Base):
    __tablename__ = "boss_pay_links"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    token: Mapped[str] = mapped_column(String(96), nullable=False, unique=True, index=True)
    billing_region: Mapped[str] = mapped_column(String(16), nullable=False)
    target_plan: Mapped[str] = mapped_column(String(32), nullable=False)
    p0_intercepted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_savings_range: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class UpgradeReservation(TenantScopedMixin, Base):
    __tablename__ = "upgrade_reservations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(String(36), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    reservation_no: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    plan_code: Mapped[str] = mapped_column(String(32), nullable=False)
    contact_email: Mapped[str | None] = mapped_column(String(180), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING_REVIEW")
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
