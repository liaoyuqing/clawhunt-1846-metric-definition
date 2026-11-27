"""Dashboard panel endpoint: the public common layer."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps.dash_scope import DashScope, require_dash_scope
from app.services.cache import DashCache
from app.services.dash_envelope import build_panel
from app.services.errors import ValidationFailed

router = APIRouter(prefix="/api/dash", tags=["dash-panel"])


def get_cache(request: Request) -> DashCache:
    return request.app.state.dash_cache


@router.get("/panel")
def get_panel(
    request: Request,
    panel: str = Query(default="network_overview", max_length=64),
    codes: str = Query(default="network.active_companies", description="comma separated codes"),
    site_id: str | None = Query(default=None, description="ignored for site-scoped roles"),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    scope: DashScope = Depends(require_dash_scope),
    session: Session = Depends(get_db),
    cache: DashCache = Depends(get_cache),
):
    requested = [item.strip() for item in codes.split(",") if item.strip()]
    if not requested:
        raise ValidationFailed("at least one metric code is required")
    if len(requested) > 20:
        raise ValidationFailed("at most 20 metrics per panel request")

    filters: dict[str, Any] = {}
    if date_from:
        filters["date_from"] = date_from
    if date_to:
        filters["date_to"] = date_to
    # A caller-supplied site_id never widens the caller's scope: it is only
    # accepted for group roles and ignored (with an echo of the true scope) for
    # site roles.
    if site_id and scope.kind == "group":
        filters["site_id"] = site_id

    envelope = build_panel(
        session,
        panel=panel,
        codes=requested,
        filters=filters,
        scope=scope,
        cache=cache,
    )
    envelope["scope"] = scope.describe()
    envelope["requested_site_id"] = site_id
    return envelope


@router.get("/health")
def dash_health(scope: DashScope = Depends(require_dash_scope)):
    return {"ok": True, "scope": scope.describe()}
