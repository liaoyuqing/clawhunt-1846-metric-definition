"""Metric definition management endpoints (five operations)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps.identity import Principal, current_principal
from app.models.metric import LAYERS
from app.schemas.metric import MetricCreateRequest, MetricUpdateRequest, PublishRequest
from app.services import metric_registry

router = APIRouter(prefix="/api/dash/metrics", tags=["dash-metrics"])


@router.get("")
def list_metrics(
    status: str | None = Query(default=None, description="draft | active | retired"),
    code_prefix: str | None = Query(default=None, description="e.g. network."),
    all_versions: bool = Query(default=False),
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
):
    rows = metric_registry.list_definitions(
        session,
        principal.org_id,
        status=status,
        code_prefix=code_prefix,
        all_versions=all_versions,
    )
    return {"total": len(rows), "layers": list(LAYERS), "items": [row.as_dict() for row in rows]}


@router.get("/{code}")
def get_metric_definition(
    code: str,
    version: int | None = Query(default=None, ge=1),
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
):
    row = metric_registry.resolve(session, code, version)
    active = metric_registry.get_active(session, code)
    return {
        "item": row.as_dict(),
        "active_version": active.version if active else None,
        "versions": [
            item.as_dict()
            for item in session.scalars(metric_registry.select_all_versions(session, code)).all()
        ],
    }


@router.post("", status_code=201)
def create_metric_draft(
    payload: MetricCreateRequest,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
):
    row = metric_registry.create_draft(session, payload.model_dump(), principal)
    return {"item": row.as_dict(), "created_version": row.version, "status": row.status}


@router.patch("/{code}")
def update_metric(
    code: str,
    payload: MetricUpdateRequest,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
):
    row = metric_registry.update_code(session, code, payload.provided(), principal)
    return {"item": row.as_dict(), "resulting_version": row.version, "status": row.status}


@router.post("/{code}/publish")
def publish_metric(
    code: str,
    payload: PublishRequest,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
):
    row = metric_registry.publish(session, code, payload.version, principal)
    return {"item": row.as_dict(), "active_version": row.version}


@router.post("/{code}/retire")
def retire_metric(
    code: str,
    payload: PublishRequest,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
):
    row = metric_registry.retire(session, code, payload.version, principal)
    return {"item": row.as_dict(), "retired_version": row.version}
