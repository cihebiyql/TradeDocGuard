"""audit_hardening

Revision ID: 0002_audit_hardening
Revises: 1331679058f7
Create Date: 2026-12-15 12:00:00.000000
"""

from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_audit_hardening"
down_revision: Union[str, None] = "1331679058f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()

    with op.batch_alter_table("audit_runs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("exported_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("quota_charged_period", sa.String(length=7), nullable=True))
        batch_op.add_column(sa.Column("parsing_started_at", sa.DateTime(timezone=True), nullable=True))

    # D-05 & P0-07: Backfill legacy audit_runs rows with status='EXPORTED':
    # set exported_at = COALESCE(exported_at, human_verified_at, created_at) and restore truthful audit status!
    bind.execute(
        sa.text(
            "UPDATE audit_runs "
            "SET exported_at = COALESCE(exported_at, human_verified_at, created_at) "
            "WHERE status = 'EXPORTED'"
        )
    )
    exported_rows = bind.execute(
        sa.text("SELECT id, summary_json FROM audit_runs WHERE status = 'EXPORTED'")
    ).fetchall()
    for a_id, raw_summary in exported_rows:
        summary: dict[str, object] = {}
        if isinstance(raw_summary, dict):
            summary = raw_summary
        elif isinstance(raw_summary, str) and raw_summary.strip():
            try:
                parsed = json.loads(raw_summary)
                if isinstance(parsed, dict):
                    summary = parsed
            except Exception:
                summary = {}
        p0_cnt = int(summary.get("p0_count") or 0)  # type: ignore[arg-type]
        p1_cnt = int(summary.get("p1_count") or 0)  # type: ignore[arg-type]
        overall_st = str(summary.get("overall_status") or "").upper()
        if p0_cnt > 0 or overall_st == "FAIL":
            restored_status = "AUDITED_FAIL"
        elif p1_cnt > 0 or overall_st in ("WARN", "REVIEW_REQUIRED"):
            restored_status = "AUDITED_WARN"
        else:
            restored_status = "AUDITED_PASS"
        bind.execute(
            sa.text("UPDATE audit_runs SET status = :st WHERE id = :aid"),
            {"st": restored_status, "aid": str(a_id)},
        )

    with op.batch_alter_table("extracted_payloads", schema=None) as batch_op:
        batch_op.add_column(sa.Column("calibration_map_json", sa.JSON(), nullable=True))

    # D-05: Deterministically deduplicate legacy (workspace_id, audit_id) rows in wipe_receipt_logs
    # retaining the latest row by (wiped_at DESC, id DESC) BEFORE creating uq_wipe_receipt_ws_audit!
    receipt_rows = bind.execute(
        sa.text(
            "SELECT id, workspace_id, audit_id, wiped_at "
            "FROM wipe_receipt_logs "
            "ORDER BY workspace_id, audit_id, wiped_at DESC, id DESC"
        )
    ).fetchall()
    seen_pairs: set[tuple[str, str]] = set()
    dup_ids: list[str] = []
    for r_id, ws_id, a_id, _wiped_at in receipt_rows:
        pair = (str(ws_id), str(a_id))
        if pair in seen_pairs:
            dup_ids.append(str(r_id))
        else:
            seen_pairs.add(pair)
    for dup_id in dup_ids:
        bind.execute(sa.text("DELETE FROM wipe_receipt_logs WHERE id = :rid"), {"rid": dup_id})

    with op.batch_alter_table("wipe_receipt_logs", schema=None) as batch_op:
        batch_op.create_unique_constraint("uq_wipe_receipt_ws_audit", ["workspace_id", "audit_id"])

    with op.batch_alter_table("master_parties", schema=None) as batch_op:
        batch_op.add_column(sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("source_audit_ref", sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))

    with op.batch_alter_table("master_hs_codes", schema=None) as batch_op:
        batch_op.add_column(sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("source_audit_ref", sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        "upgrade_reservations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("reservation_no", sa.String(length=32), nullable=False),
        sa.Column("plan_code", sa.String(length=32), nullable=False),
        sa.Column("contact_email", sa.String(length=180), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reservation_no"),
    )
    op.create_index(op.f("ix_upgrade_reservations_workspace_id"), "upgrade_reservations", ["workspace_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_upgrade_reservations_workspace_id"), table_name="upgrade_reservations")
    op.drop_table("upgrade_reservations")

    with op.batch_alter_table("master_hs_codes", schema=None) as batch_op:
        batch_op.drop_column("reviewed_at")
        batch_op.drop_column("source_audit_ref")
        batch_op.drop_column("verified")

    with op.batch_alter_table("master_parties", schema=None) as batch_op:
        batch_op.drop_column("reviewed_at")
        batch_op.drop_column("source_audit_ref")
        batch_op.drop_column("verified")

    with op.batch_alter_table("wipe_receipt_logs", schema=None) as batch_op:
        batch_op.drop_constraint("uq_wipe_receipt_ws_audit", type_="unique")

    with op.batch_alter_table("extracted_payloads", schema=None) as batch_op:
        batch_op.drop_column("calibration_map_json")

    with op.batch_alter_table("audit_runs", schema=None) as batch_op:
        batch_op.drop_column("parsing_started_at")
        batch_op.drop_column("quota_charged_period")
        batch_op.drop_column("exported_at")
