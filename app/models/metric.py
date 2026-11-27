from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, BusinessMixin

STATUSES = ("draft", "active", "retired")

# Layers fixed by the requirement document.
LAYERS = (
    "网络规模",
    "网络质量",
    "流动性",
    "成交与履约",
    "留存与扩展",
    "组织效率",
    "Agent",
    "财务",
    "运营执行",
)

GRAINS = ("day", "week", "month", "quarter")
UNITS = ("个", "%", "天", "分")


class MetricDefinition(BusinessMixin, Base):
    """A versioned metric definition.

    The two invariants are enforced by the database, not by the application:
      * UNIQUE (code, version) - exactly one row per version of a code.
      * UNIQUE INDEX on (code) WHERE status = 'active' - at most one active
        version per code, even for a hand-written SQL statement that bypasses
        the service layer.
    """

    __tablename__ = "metric_definition"

    code: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    layer: Mapped[str] = mapped_column(String(32), nullable=False)
    definition: Mapped[str] = mapped_column(Text, nullable=False)
    numerator: Mapped[str] = mapped_column(Text, nullable=False, default="")
    denominator: Mapped[str] = mapped_column(Text, nullable=False, default="")
    filters: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    grain: Mapped[str] = mapped_column(String(16), nullable=False)
    dimensions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    calc_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    owner_role: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    change_note: Mapped[str] = mapped_column(Text, nullable=False, default="")

    __table_args__ = (
        UniqueConstraint("code", "version", name="uq_metric_definition_code_version"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("status in ('draft','active','retired')", name="status_known"),
        Index(
            "uq_metric_definition_code_active",
            "code",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index("ix_metric_definition_code_status_version", "code", "status", "version"),
    )

    def as_dict(self) -> dict:
        return {
            "id": str(self.id),
            "org_id": str(self.org_id),
            "site_id": str(self.site_id) if self.site_id else None,
            "code": self.code,
            "name": self.name,
            "layer": self.layer,
            "definition": self.definition,
            "numerator": self.numerator,
            "denominator": self.denominator,
            "filters": self.filters,
            "grain": self.grain,
            "dimensions": self.dimensions,
            "unit": self.unit,
            "calc_ref": self.calc_ref,
            "owner_role": self.owner_role,
            "version": self.version,
            "status": self.status,
            "effective_from": self.effective_from.isoformat() if self.effective_from else None,
            "change_note": self.change_note,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "created_by": str(self.created_by) if self.created_by else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "deleted_at": self.deleted_at.isoformat() if self.deleted_at else None,
        }


class MetricFact(BusinessMixin, Base):
    """A daily observation of one metric for one site.

    Facts are keyed by the definition version that produced them so the panel can
    show which definition a number came from.
    """

    __tablename__ = "metric_fact"

    code: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    metric_version: Mapped[int] = mapped_column(Integer, nullable=False)
    as_of: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    value: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    dimensions: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="seed")

    __table_args__ = (Index("ix_metric_fact_code_site_asof", "code", "site_id", "as_of"),)


class MetricAuditLog(BusinessMixin, Base):
    """Audit sink of the default (stub) S2-AUDIT adapter.

    In production the S2-AUDIT service receives these records; the adapter is
    injected through app.services.audit.get_audit_sink().
    """

    __tablename__ = "metric_audit_log"

    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    actor_role: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    code: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detail: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
