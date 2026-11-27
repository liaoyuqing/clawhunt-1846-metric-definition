"""metric_definition, metric_fact, metric_audit_log

Revision ID: 0001_metric_definition
Revises:
Create Date: 2026-11-27

The two invariants of this ticket live in the schema:
  * uq_metric_definition_code_version        -> UNIQUE (code, version)
  * uq_metric_definition_code_active         -> UNIQUE (code) WHERE status = 'active'
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_metric_definition"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "metric_definition",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("code", sa.String(length=120), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("layer", sa.String(length=32), nullable=False),
        sa.Column("definition", sa.Text(), nullable=False),
        sa.Column("numerator", sa.Text(), nullable=False),
        sa.Column("denominator", sa.Text(), nullable=False),
        sa.Column("filters", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("grain", sa.String(length=16), nullable=False),
        sa.Column("dimensions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("unit", sa.String(length=16), nullable=False),
        sa.Column("calc_ref", sa.String(length=120), nullable=False),
        sa.Column("owner_role", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=True),
        sa.Column("change_note", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_metric_definition"),
        sa.UniqueConstraint("code", "version", name="uq_metric_definition_code_version"),
        sa.CheckConstraint("version >= 1", name="ck_metric_definition_version_positive"),
        sa.CheckConstraint(
            "status in ('draft','active','retired')", name="ck_metric_definition_status_known"
        ),
    )
    op.create_index("ix_metric_definition_org_id", "metric_definition", ["org_id"])
    op.create_index("ix_metric_definition_site_id", "metric_definition", ["site_id"])
    op.create_index("ix_metric_definition_code", "metric_definition", ["code"])
    op.create_index(
        "ix_metric_definition_code_status_version",
        "metric_definition",
        ["code", "status", "version"],
    )
    # At most one active version per code - enforced by PostgreSQL itself, so a
    # hand-written UPDATE that bypasses the service layer still fails.
    op.execute(
        "CREATE UNIQUE INDEX uq_metric_definition_code_active "
        "ON metric_definition (code) WHERE status = 'active'"
    )

    op.create_table(
        "metric_fact",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("code", sa.String(length=120), nullable=False),
        sa.Column("metric_version", sa.Integer(), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("value", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("dimensions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_metric_fact"),
    )
    op.create_index("ix_metric_fact_org_id", "metric_fact", ["org_id"])
    op.create_index("ix_metric_fact_site_id", "metric_fact", ["site_id"])
    op.create_index("ix_metric_fact_code", "metric_fact", ["code"])
    op.create_index("ix_metric_fact_as_of", "metric_fact", ["as_of"])
    op.create_index("ix_metric_fact_code_site_asof", "metric_fact", ["code", "site_id", "as_of"])

    op.create_table(
        "metric_audit_log",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("actor_role", sa.String(length=64), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("code", sa.String(length=120), nullable=False),
        sa.Column("version", sa.Integer(), nullable=True),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_metric_audit_log"),
    )
    op.create_index("ix_metric_audit_log_org_id", "metric_audit_log", ["org_id"])
    op.create_index("ix_metric_audit_log_code", "metric_audit_log", ["code"])


def downgrade() -> None:
    op.drop_index("ix_metric_audit_log_code", table_name="metric_audit_log")
    op.drop_index("ix_metric_audit_log_org_id", table_name="metric_audit_log")
    op.drop_table("metric_audit_log")

    op.drop_index("ix_metric_fact_code_site_asof", table_name="metric_fact")
    op.drop_index("ix_metric_fact_as_of", table_name="metric_fact")
    op.drop_index("ix_metric_fact_code", table_name="metric_fact")
    op.drop_index("ix_metric_fact_site_id", table_name="metric_fact")
    op.drop_index("ix_metric_fact_org_id", table_name="metric_fact")
    op.drop_table("metric_fact")

    op.execute("DROP INDEX IF EXISTS uq_metric_definition_code_active")
    op.drop_index("ix_metric_definition_code_status_version", table_name="metric_definition")
    op.drop_index("ix_metric_definition_code", table_name="metric_definition")
    op.drop_index("ix_metric_definition_site_id", table_name="metric_definition")
    op.drop_index("ix_metric_definition_org_id", table_name="metric_definition")
    op.drop_table("metric_definition")
