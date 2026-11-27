"""AC2: a code can never hold two active versions - the constraint lives in PostgreSQL."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from app.models import MetricDefinition
from app.services import metric_registry
from app.services.errors import AlreadyActive
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from conftest import ORG_A, make_definition

ACTOR = SimpleNamespace(
    id=uuid.UUID("20000000-0000-0000-0000-000000000005"),
    role="data_analyst",
    org_id=ORG_A,
)


def active_count(session, code: str) -> int:
    return int(
        session.scalar(
            text("SELECT count(*) FROM metric_definition WHERE code = :code AND status = 'active'"),
            {"code": code},
        )
    )


def test_publishing_a_new_version_retires_the_old_one(db, recording_audit):
    db.add(make_definition(status="active", version=1, definition="v1"))
    db.add(make_definition(status="draft", version=2, definition="v2", change_note="第二版"))
    db.commit()

    published = metric_registry.publish(db, "network.active_companies", 2, ACTOR)
    assert published.status == "active"
    assert published.version == 2
    assert active_count(db, "network.active_companies") == 1

    row_v1 = db.scalars(select(MetricDefinition).where(MetricDefinition.version == 1)).one()
    assert row_v1.status == "retired"
    assert row_v1.definition == "v1"
    assert [record["action"] for record in recording_audit].count("metric.published") == 1


def test_database_rejects_a_second_active_row_written_with_raw_sql(db):
    """The guard is in the schema: a bypass of the service layer still fails."""
    db.add(make_definition(status="active", version=1, definition="v1"))
    db.add(make_definition(status="draft", version=2, definition="v2", change_note="第二版"))
    db.commit()

    with pytest.raises(IntegrityError) as exc:
        db.execute(text("UPDATE metric_definition SET status = 'active' WHERE version = 2"))
        db.flush()
    assert "uq_metric_definition_code_active" in str(exc.value)
    db.rollback()
    assert active_count(db, "network.active_companies") == 1


def test_unique_code_version_is_enforced_by_the_database(db):
    db.add(make_definition(status="draft", version=1))
    db.commit()
    db.add(make_definition(status="retired", version=1, change_note="重复版本"))
    with pytest.raises(IntegrityError) as exc:
        db.flush()
    assert "uq_metric_definition_code_version" in str(exc.value)
    db.rollback()


def test_publishing_an_already_active_version_is_rejected(db, recording_audit):
    db.add(make_definition(status="active", version=1))
    db.commit()
    with pytest.raises(AlreadyActive) as exc:
        metric_registry.publish(db, "network.active_companies", 1, ACTOR)
    assert exc.value.status_code == 409
    assert exc.value.code == "ALREADY_ACTIVE"


def test_publish_permission_is_limited_to_analysis_and_management(db, recording_audit):
    db.add(make_definition(status="draft", version=1))
    db.commit()
    specialist = SimpleNamespace(id=uuid.uuid4(), role="ops_specialist", org_id=ORG_A)
    with pytest.raises(Exception) as exc:
        metric_registry.publish(db, "network.active_companies", 1, specialist)
    assert getattr(exc.value, "code", "") == "METRIC_PUBLISH_FORBIDDEN"


def test_future_effective_from_is_allowed_and_keeps_a_single_active(db, recording_audit):
    db.add(make_definition(status="active", version=1))
    db.commit()
    row = make_definition(status="draft", version=2, change_note="下一季度生效")
    row.effective_from = __import__("datetime").date(2027, 1, 1)
    db.add(row)
    db.commit()
    published = metric_registry.publish(db, "network.active_companies", 2, ACTOR)
    assert published.effective_from.isoformat() == "2027-01-01"
    assert active_count(db, "network.active_companies") == 1


def test_a_code_with_no_active_version_is_allowed(db, recording_audit):
    db.add(make_definition(status="retired", version=1))
    db.commit()
    assert active_count(db, "network.active_companies") == 0
    # Publishing a fresh draft into a code with no active version must work.
    db.add(make_definition(status="draft", version=2, change_note="重新启用"))
    db.commit()
    published = metric_registry.publish(db, "network.active_companies", 2, ACTOR)
    assert published.status == "active"
    assert active_count(db, "network.active_companies") == 1


def test_api_publish_returns_conflict_when_already_active(client, db):
    db.add(make_definition(status="active", version=1))
    db.commit()
    response = client.post(
        "/api/dash/metrics/network.active_companies/publish",
        json={"version": 1},
        headers={
            "X-Debug-User-Id": "20000000-0000-0000-0000-000000000005",
            "X-Debug-Role": "data_analyst",
        },
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "ALREADY_ACTIVE"
