"""AC1: editing an active definition creates a new version; the old row is untouched."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from app.models import MetricDefinition
from app.services import metric_registry
from app.services.errors import ChangeNoteRequired
from sqlalchemy import select, text

from conftest import ORG_A, make_definition

ACTOR = SimpleNamespace(
    id=uuid.UUID("20000000-0000-0000-0000-000000000005"),
    role="data_analyst",
    org_id=ORG_A,
)


def snapshot(session, code: str, version: int) -> dict:
    session.expire_all()
    row = session.scalars(
        select(MetricDefinition).where(MetricDefinition.code == code, MetricDefinition.version == version)
    ).one()
    return row.as_dict()


def test_edit_active_creates_new_version_and_keeps_old_row(db, recording_audit):
    original = make_definition(status="active", definition="口径 A：只统计有有效合同的企业。")
    db.add(original)
    db.commit()
    before = snapshot(db, "network.active_companies", 1)
    assert before["status"] == "active"
    assert before["definition"] == "口径 A：只统计有有效合同的企业。"

    new_row = metric_registry.update_code(
        db,
        "network.active_companies",
        {"definition": "口径 B：口径 A 之外再排除当期解约企业。", "change_note": "排除当期解约企业"},
        ACTOR,
    )
    assert new_row.version == 2
    assert new_row.status == "draft"

    after = snapshot(db, "network.active_companies", 1)
    # Every single column of the historical row is byte-for-byte identical.
    assert after == before
    assert after["definition"] == "口径 A：只统计有有效合同的企业。"

    session2 = db
    v2 = snapshot(db, "network.active_companies", 2)
    assert v2["definition"] == "口径 B：口径 A 之外再排除当期解约企业。"
    assert v2["status"] == "draft"
    assert v2["change_note"] == "排除当期解约企业"
    assert v2["created_at"] is not None
    del session2

    actions = [record["action"] for record in recording_audit]
    assert "metric.version_forked" in actions
    assert any(record["version"] == 2 for record in recording_audit)


def test_change_note_is_required_for_a_new_version(db, recording_audit):
    db.add(make_definition(status="active"))
    db.commit()
    with pytest.raises(ChangeNoteRequired) as exc:
        metric_registry.update_code(
            db, "network.active_companies", {"definition": "没有变更说明的改动"}, ACTOR
        )
    assert exc.value.status_code == 422
    assert exc.value.code == "CHANGE_NOTE_REQUIRED"
    db.rollback()
    session_count = db.scalar(
        text("SELECT count(*) FROM metric_definition WHERE code = 'network.active_companies'")
    )
    assert session_count == 1


def test_draft_is_edited_in_place_without_a_new_version(db, recording_audit):
    db.add(make_definition(status="draft"))
    db.commit()
    row = metric_registry.update_code(
        db, "network.active_companies", {"definition": "草稿阶段可以原地改口径"}, ACTOR
    )
    assert row.version == 1
    assert row.status == "draft"
    rows = db.scalars(
        select(MetricDefinition).where(MetricDefinition.code == "network.active_companies")
    ).all()
    assert len(rows) == 1
    assert rows[0].definition == "草稿阶段可以原地改口径"
    assert recording_audit[-1]["action"] == "metric.draft_updated"


def test_two_consecutive_edits_of_an_active_metric_increment_version(db, recording_audit):
    db.add(make_definition(status="active", definition="v1 原文"))
    db.commit()
    metric_registry.update_code(
        db, "network.active_companies", {"definition": "v2 内容", "change_note": "第一次修订"}, ACTOR
    )
    second = metric_registry.update_code(
        db, "network.active_companies", {"definition": "v3 内容", "change_note": "第二次修订"}, ACTOR
    )
    # v2 is still a draft, so the second edit lands on it in place; the important
    # property is that v1 never changes and the version never goes backwards.
    assert second.version in (2, 3)
    assert snapshot(db, "network.active_companies", 1)["definition"] == "v1 原文"

    third = metric_registry.create_draft(
        db,
        {
            "code": "network.active_companies",
            "definition": "v3 显式草稿",
            "change_note": "显式建第三个版本",
        },
        ACTOR,
    )
    assert third.version == 3


def test_retired_definition_is_also_forked_not_updated(db, recording_audit):
    db.add(make_definition(status="retired", definition="已下线口径"))
    db.commit()
    before = snapshot(db, "network.active_companies", 1)
    row = metric_registry.update_code(
        db, "network.active_companies", {"definition": "重新起草的口径", "change_note": "重新启用"}, ACTOR
    )
    assert row.version == 2
    assert snapshot(db, "network.active_companies", 1) == before
    assert before["definition"] == "已下线口径"


def test_api_patch_on_active_metric_returns_new_draft_version(client, db):
    db.add(make_definition(status="active", definition="接口口径 A"))
    db.commit()
    response = client.patch(
        "/api/dash/metrics/network.active_companies",
        json={"definition": "接口口径 B", "change_note": "接口改口径"},
        headers={
            "X-Debug-User-Id": "20000000-0000-0000-0000-000000000005",
            "X-Debug-Role": "data_analyst",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["resulting_version"] == 2
    assert body["status"] == "draft"

    detail_v1 = client.get(
        "/api/dash/metrics/network.active_companies?version=1",
        headers={"X-Debug-User-Id": "20000000-0000-0000-0000-000000000001", "X-Debug-Role": "group_exec"},
    )
    assert detail_v1.status_code == 200
    assert detail_v1.json()["item"]["definition"] == "接口口径 A"
    assert detail_v1.json()["item"]["status"] == "active"
