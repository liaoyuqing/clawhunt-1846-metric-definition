"""The only place where a metric value can be produced.

The calc_ref column on a metric definition holds the *name* of a function
registered here. Nothing else - in particular no SQL text - is accepted from
configuration or from the API. The registry is validated at import time and on
every write.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.metric import MetricFact
from app.services.errors import CalcRefNotAllowed, CalcRefNotRegistered

# Anything that even looks like a statement or a comment is rejected outright.
SQL_PATTERN = re.compile(
    r"(select|insert|update|delete|drop|union|alter|truncate|--|/\*|;)",
    re.IGNORECASE,
)
NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


@dataclass(frozen=True)
class CalcResult:
    value: Decimal
    sample_size: int


def validate_calc_ref(calc_ref: str) -> str:
    """Reject SQL-ish payloads and unknown names before anything else happens."""
    if not isinstance(calc_ref, str) or not NAME_PATTERN.match(calc_ref):
        raise CalcRefNotAllowed(
            "calc_ref must be a registered function name",
            extra={"calc_ref": str(calc_ref)[:120]},
        )
    if SQL_PATTERN.search(calc_ref):
        raise CalcRefNotAllowed(
            "calc_ref must be a registered function name; SQL is not accepted",
            extra={"calc_ref": calc_ref[:120]},
        )
    if calc_ref not in CALC_REGISTRY:
        raise CalcRefNotRegistered(
            "calc_ref is not registered on the server",
            extra={"known": sorted(CALC_REGISTRY)},
        )
    return calc_ref


def _fact_filter(session: Session, code: str, version: int, scope: dict[str, Any], filters: dict):
    stmt = select(MetricFact).where(
        MetricFact.code == code,
        MetricFact.metric_version == version,
        MetricFact.deleted_at.is_(None),
    )
    if "site_id" in scope:
        stmt = stmt.where(MetricFact.site_id == scope["site_id"])
    if "org_id" in scope:
        stmt = stmt.where(MetricFact.org_id == scope["org_id"])
    date_from = _as_date(filters.get("date_from"))
    date_to = _as_date(filters.get("date_to"))
    if date_from:
        stmt = stmt.where(MetricFact.as_of >= date_from)
    if date_to:
        stmt = stmt.where(MetricFact.as_of <= date_to)
    return stmt


def _as_date(value: Any) -> date | None:
    """Accept ISO strings straight from a query parameter."""
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def parse_filter_date(value: str | None) -> date | None:
    from app.services.errors import ValidationFailed

    try:
        return _as_date(value)
    except ValueError as exc:
        raise ValidationFailed("date filters must be ISO dates (YYYY-MM-DD)") from exc


def _sum_scan(session, code, version, scope, filters) -> CalcResult:
    rows = session.scalars(_fact_filter(session, code, version, scope, filters)).all()
    total = sum((row.value for row in rows), Decimal("0"))
    return CalcResult(value=Decimal(total).quantize(Decimal("0.0001")), sample_size=len(rows))


def _count_sites(session, code, version, scope, filters) -> CalcResult:
    rows = session.scalars(_fact_filter(session, code, version, scope, filters)).all()
    sites = {row.site_id for row in rows if row.value > 0}
    return CalcResult(value=Decimal(len(sites)), sample_size=len(rows))


def _avg_site_value(session, code, version, scope, filters) -> CalcResult:
    rows = session.scalars(_fact_filter(session, code, version, scope, filters)).all()
    if not rows:
        return CalcResult(value=Decimal("0"), sample_size=0)
    total = sum((row.value for row in rows), Decimal("0"))
    mean = total / Decimal(len(rows))
    return CalcResult(value=mean.quantize(Decimal("0.0001")), sample_size=len(rows))


CALC_REGISTRY: dict[str, Callable[..., CalcResult]] = {
    "sum_scan": _sum_scan,
    "count_sites": _count_sites,
    "avg_site_value": _avg_site_value,
}


def assert_registry_healthy() -> None:
    """Called at start-up so a broken deployment fails loudly."""
    for name, func_ in CALC_REGISTRY.items():
        if not NAME_PATTERN.match(name):
            raise CalcRefNotAllowed("registered calc_ref has an invalid name: " + name)
        if not callable(func_):
            raise CalcRefNotRegistered("registered calc_ref is not callable: " + name)


def evaluate(session, calc_ref, code, version, scope, filters) -> CalcResult:
    validate_calc_ref(calc_ref)
    return CALC_REGISTRY[calc_ref](session, code, version, scope, filters)


def series_for(session: Session, code: str, version: int, scope: dict[str, Any], filters: dict):
    """Daily series using the same scope and filter rules as the scalar value."""
    stmt = _fact_filter(session, code, version, scope, filters).order_by(MetricFact.as_of)
    rows = session.scalars(stmt).all()
    buckets: dict[str, Decimal] = {}
    for row in rows:
        key = row.as_of.isoformat()
        buckets[key] = buckets.get(key, Decimal("0")) + row.value
    return [{"date": key, "value": float(value)} for key, value in sorted(buckets.items())]


def fact_count(session: Session) -> int:
    return int(session.scalar(select(func.count()).select_from(MetricFact)) or 0)
