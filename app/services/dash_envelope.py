"""Dashboard common layer: metric(code) + the unified response envelope.

Every metric in the envelope carries code and version (acceptance criterion 3),
and every cache key carries the definition version (acceptance criterion 5).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.deps.dash_scope import DashScope
from app.models.metric import MetricDefinition
from app.services import calc_registry, metric_registry
from app.services.cache import DashCache, cache_key
from app.services.errors import MetricNotFound

ENVELOPE_KEYS = ("panel", "filters", "data_as_of", "metrics", "series", "generated_at")


def metric(session: Session, code: str, version: int | None = None) -> MetricDefinition:
    """metric(code) - the definition to use, plus its registered calculation."""
    try:
        found = metric_registry.resolve(session, code, version)
    except MetricNotFound:
        raise
    calc_registry.validate_calc_ref(found.calc_ref)
    return found


def _metric_entry(
    session: Session,
    definition: MetricDefinition,
    scope: DashScope,
    filters: dict[str, Any],
    cache: DashCache,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    key = cache_key(definition.code, definition.version, filters, scope.as_cache_part())
    cached = cache.get(key)
    if cached is not None:
        # The cached payload holds the numbers; the lifecycle fields are always
        # read from the live definition so a retire is visible immediately.
        entry = dict(cached["metric"])
        entry["status"] = definition.status
        entry["stale"] = definition.status != "active"
        return entry, cached.get("series", [])

    result = calc_registry.evaluate(
        session,
        definition.calc_ref,
        definition.code,
        definition.version,
        scope.as_filter(),
        filters,
    )
    points = calc_registry.series_for(
        session, definition.code, definition.version, scope.as_filter(), filters
    )
    entry = {
        "code": definition.code,
        "version": definition.version,
        "name": definition.name,
        "unit": definition.unit,
        "value": float(result.value),
        "sample_size": result.sample_size,
        "calc_ref": definition.calc_ref,
        "status": definition.status,
        "stale": definition.status != "active",
    }
    cache.set(key, {"metric": entry, "series": points})
    return entry, points


def build_panel(
    session: Session,
    *,
    panel: str,
    codes: list[str],
    filters: dict[str, Any],
    scope: DashScope,
    cache: DashCache,
) -> dict[str, Any]:
    metrics: list[dict[str, Any]] = []
    series: list[dict[str, Any]] = []
    as_of: str | None = None
    for code in codes:
        definition = metric(session, code)
        entry, points = _metric_entry(session, definition, scope, filters, cache)
        metrics.append(entry)
        for point in points:
            series.append({"code": entry["code"], "version": entry["version"], **point})
            if as_of is None or point["date"] > as_of:
                as_of = point["date"]

    return {
        "panel": panel,
        "filters": dict(filters),
        "data_as_of": as_of,
        "metrics": metrics,
        "series": series,
        "generated_at": datetime.now(UTC).isoformat(),
    }
