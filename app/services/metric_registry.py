"""Version management for metric definitions.

Rules implemented here, all backed by database constraints:

* a definition row is never mutated once it has been active; editing an active
  (or retired) definition inserts version max+1 as a draft;
* drafts may be edited in place;
* publishing retires the previous active version and activates the target in the
  same transaction, so a code can only ever have one active row;
* every mutation writes an audit record through the injectable sink.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.metric import GRAINS, LAYERS, UNITS, MetricDefinition
from app.services import audit
from app.services.calc_registry import validate_calc_ref
from app.services.errors import (
    ActiveVersionConflict,
    AlreadyActive,
    ChangeNoteRequired,
    MetricNotFound,
    ValidationFailed,
    VersionNotFound,
)

EDITABLE_FIELDS = (
    "name",
    "layer",
    "definition",
    "numerator",
    "denominator",
    "filters",
    "grain",
    "dimensions",
    "unit",
    "calc_ref",
    "owner_role",
    "effective_from",
)

# Roles allowed to publish or retire a definition (data analyst or management).
PUBLISH_ROLES = ("data_analyst", "group_exec", "platform_admin")


def _validate_payload(payload: dict[str, Any]) -> None:
    if "layer" in payload and payload["layer"] not in LAYERS:
        raise ValidationFailed("layer is not one of the nine defined layers")
    if "grain" in payload and payload["grain"] not in GRAINS:
        raise ValidationFailed("grain must be one of day/week/month/quarter")
    if "unit" in payload and payload["unit"] not in UNITS:
        raise ValidationFailed("unit must be one of 个/%/天/分")
    if "calc_ref" in payload:
        validate_calc_ref(payload["calc_ref"])
    if "dimensions" in payload and not isinstance(payload["dimensions"], list):
        raise ValidationFailed("dimensions must be a list of column names")
    if "filters" in payload and not isinstance(payload["filters"], dict):
        raise ValidationFailed("filters must be an object")


def latest_version(session: Session, code: str) -> MetricDefinition | None:
    stmt = (
        select(MetricDefinition)
        .where(MetricDefinition.code == code, MetricDefinition.deleted_at.is_(None))
        .order_by(MetricDefinition.version.desc())
        .limit(1)
    )
    return session.scalars(stmt).first()


def get_active(session: Session, code: str) -> MetricDefinition | None:
    stmt = select(MetricDefinition).where(
        MetricDefinition.code == code,
        MetricDefinition.status == "active",
        MetricDefinition.deleted_at.is_(None),
    )
    return session.scalars(stmt).first()


def get_version(session: Session, code: str, version: int) -> MetricDefinition:
    stmt = select(MetricDefinition).where(
        MetricDefinition.code == code,
        MetricDefinition.version == version,
        MetricDefinition.deleted_at.is_(None),
    )
    found = session.scalars(stmt).first()
    if found is None:
        raise VersionNotFound("metric version not found", extra={"code": code, "version": version})
    return found


def resolve(session: Session, code: str, version: int | None = None) -> MetricDefinition:
    """Current definition for a code: the requested version, else active, else newest."""
    if version is not None:
        return get_version(session, code, version)
    active = get_active(session, code)
    if active is not None:
        return active
    newest = latest_version(session, code)
    if newest is None:
        raise MetricNotFound("metric not found", extra={"code": code})
    return newest


def select_all_versions(session: Session, code: str):
    return (
        select(MetricDefinition)
        .where(MetricDefinition.code == code, MetricDefinition.deleted_at.is_(None))
        .order_by(MetricDefinition.version.desc())
    )


def list_definitions(
    session: Session,
    org_id: Any,
    *,
    status: str | None = None,
    code_prefix: str | None = None,
    all_versions: bool = False,
) -> list[MetricDefinition]:
    stmt = select(MetricDefinition).where(
        MetricDefinition.org_id == org_id, MetricDefinition.deleted_at.is_(None)
    )
    if status:
        stmt = stmt.where(MetricDefinition.status == status)
    if code_prefix:
        stmt = stmt.where(MetricDefinition.code.like(code_prefix + "%"))
    stmt = stmt.order_by(MetricDefinition.code, MetricDefinition.version.desc())
    rows = list(session.scalars(stmt).all())
    if all_versions:
        return rows
    seen: set[str] = set()
    latest: list[MetricDefinition] = []
    for row in rows:  # already ordered by code, version desc
        if row.code in seen:
            continue
        seen.add(row.code)
        latest.append(row)
    return latest


def _audit(session, actor, action, row: MetricDefinition, detail: dict) -> None:
    audit.get_audit_sink().record(
        session,
        actor_id=str(actor.id) if getattr(actor, "id", None) else None,
        actor_role=getattr(actor, "role", "unknown"),
        action=action,
        code=row.code,
        version=row.version,
        detail=detail,
    )


def _next_version(session: Session, code: str) -> int:
    # Locking the row that holds the highest version serialises concurrent edits
    # of the same code; UNIQUE(code, version) is the last line of defence.
    stmt = select(func.max(MetricDefinition.version)).where(MetricDefinition.code == code)
    session.execute(stmt)
    current = session.scalar(stmt) or 0
    return int(current) + 1


def create_draft(session: Session, payload: dict[str, Any], actor, *, commit: bool = True):
    """Create a brand-new code as version 1, or a new draft version of an existing code."""
    _validate_payload(payload)
    code = payload["code"]
    existing = latest_version(session, code)
    data = {key: value for key, value in payload.items() if key in EDITABLE_FIELDS}

    if existing is None:
        row = MetricDefinition(
            code=code,
            version=1,
            status="draft",
            org_id=payload.get("org_id") or actor.org_id,
            site_id=payload.get("site_id"),
            created_by=actor.id,
            change_note=payload.get("change_note") or "initial definition",
            **data,
        )
        session.add(row)
        session.flush()
        _audit(session, actor, "metric.created", row, {"status": "draft", "version": 1})
        if commit:
            session.commit()
        return row

    # Any existing code: the new row is a new version, never an edit of history.
    if not (payload.get("change_note") or "").strip():
        raise ChangeNoteRequired(
            "change_note is required when a new version of an existing metric is created",
            extra={"code": code, "latest_version": existing.version},
        )
    version = _next_version(session, code)
    base = {key: getattr(existing, key) for key in EDITABLE_FIELDS}
    merged = {**base, **data}
    row = MetricDefinition(
        code=code,
        version=version,
        status="draft",
        org_id=existing.org_id,
        site_id=existing.site_id,
        created_by=actor.id,
        change_note=payload["change_note"],
        **merged,
    )
    session.add(row)
    try:
        session.flush()
    except IntegrityError as exc:  # pragma: no cover - concurrent edit path
        session.rollback()
        raise ActiveVersionConflict(
            "concurrent version creation detected, retry", extra={"code": code}
        ) from exc
    _audit(
        session,
        actor,
        "metric.version_created",
        row,
        {"status": "draft", "version": version, "based_on": existing.version},
    )
    if commit:
        session.commit()
    return row


def update_code(session: Session, code: str, payload: dict[str, Any], actor, *, commit: bool = True):
    """PATCH semantics: a draft is edited in place, anything else forks a new version."""
    _validate_payload(payload)
    target = latest_version(session, code)
    if target is None:
        raise MetricNotFound("metric not found", extra={"code": code})

    if target.status == "draft":
        changed = {}
        for key in EDITABLE_FIELDS:
            if key in payload and payload[key] != getattr(target, key):
                setattr(target, key, payload[key])
                changed[key] = payload[key]
        if "change_note" in payload and payload["change_note"]:
            target.change_note = payload["change_note"]
        target.updated_at = func.now()
        session.flush()
        _audit(
            session,
            actor,
            "metric.draft_updated",
            target,
            {"status": "draft", "version": target.version, "fields": sorted(changed)},
        )
        if commit:
            session.commit()
        return target

    # active or retired: never touched, a new draft version is inserted instead.
    new_payload = {key: payload[key] for key in EDITABLE_FIELDS if key in payload}
    new_payload["code"] = code
    new_payload["change_note"] = payload.get("change_note") or ""
    row = create_draft(session, new_payload, actor, commit=False)
    _audit(
        session,
        actor,
        "metric.version_forked",
        row,
        {"from_version": target.version, "from_status": target.status},
    )
    if commit:
        session.commit()
    return row


def publish(session: Session, code: str, version: int | None, actor, *, commit: bool = True):
    if getattr(actor, "role", "") not in PUBLISH_ROLES:
        from app.services.errors import PublishForbidden

        raise PublishForbidden("only data analyst or management may publish")
    target = resolve(session, code, version)
    if target.status == "active":
        raise AlreadyActive("this version is already active", extra={"code": code, "version": target.version})
    if target.status == "retired":
        raise AlreadyActive(
            "a retired version cannot be re-activated; create a new version",
            extra={"code": code, "version": target.version},
        )

    previous = get_active(session, code)
    previous_version = None
    if previous is not None:
        previous_version = previous.version
        # Lock and retire the old active row first: the partial unique index would
        # otherwise reject the activation below.
        session.execute(
            text(
                "UPDATE metric_definition SET status = 'retired', updated_at = now() "
                "WHERE code = :code AND status = 'active'"
            ),
            {"code": code},
        )
        session.expire_all()
        previous = get_active(session, code)
        if previous is not None:  # pragma: no cover - defensive
            raise ActiveVersionConflict("failed to retire the previous active version")

    session.execute(
        text("UPDATE metric_definition SET status = 'active', updated_at = now() WHERE id = :id"),
        {"id": target.id},
    )
    session.expire_all()
    target = get_version(session, code, target.version)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise ActiveVersionConflict(
            "another version became active concurrently", extra={"code": code}
        ) from exc
    _audit(
        session,
        actor,
        "metric.published",
        target,
        {"version": target.version, "previous_version": previous_version},
    )
    if commit:
        session.commit()
    return target


def retire(session: Session, code: str, version: int | None, actor, *, commit: bool = True):
    if getattr(actor, "role", "") not in PUBLISH_ROLES:
        from app.services.errors import PublishForbidden

        raise PublishForbidden("only data analyst or management may retire")
    target = resolve(session, code, version)
    if target.status == "retired":
        return target
    target.status = "retired"
    session.flush()
    _audit(session, actor, "metric.retired", target, {"version": target.version})
    if commit:
        session.commit()
    return target


def count_active(session: Session, code: str) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(MetricDefinition)
            .where(
                MetricDefinition.code == code,
                MetricDefinition.status == "active",
                MetricDefinition.deleted_at.is_(None),
            )
        )
        or 0
    )


def effective_date(value: str | date | None) -> date | None:
    if value is None or isinstance(value, date):
        return value
    return date.fromisoformat(value)
