"""Audit adapter.

S2-AUDIT is another team's ticket, so this module defines the seam: a sink
protocol plus a database-backed default. Tests inject a recording stub through
set_audit_sink() and assert exactly what operations were recorded.
"""

from __future__ import annotations

from typing import Any, Protocol

from sqlalchemy.orm import Session

from app.models.metric import MetricAuditLog


class AuditSink(Protocol):
    def record(
        self,
        session: Session,
        *,
        actor_id: str | None,
        actor_role: str,
        action: str,
        code: str,
        version: int | None,
        detail: dict[str, Any],
    ) -> None: ...


class DatabaseAuditSink:
    """Default sink: writes dash_metric_audit rows in the caller's transaction."""

    def record(self, session, *, actor_id, actor_role, action, code, version, detail) -> None:
        import uuid as _uuid

        actor_uuid = None
        if actor_id:
            try:
                actor_uuid = _uuid.UUID(actor_id)
            except ValueError:
                actor_uuid = None
        session.add(
            MetricAuditLog(
                org_id=detail.get("org_id") or "11111111-1111-1111-1111-111111111111",
                actor_id=actor_uuid,
                actor_role=actor_role,
                action=action,
                code=code,
                version=version,
                detail=detail,
            )
        )


_sink: AuditSink = DatabaseAuditSink()


def get_audit_sink() -> AuditSink:
    return _sink


def set_audit_sink(sink: AuditSink | None) -> None:
    global _sink
    _sink = sink or DatabaseAuditSink()
