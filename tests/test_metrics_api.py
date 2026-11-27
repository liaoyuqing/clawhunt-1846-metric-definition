"""The five management endpoints, their audit trail and their permissions."""

from __future__ import annotations

from app.models import MetricAuditLog
from sqlalchemy import select

from conftest import H_ANALYST, H_SPECIALIST, make_definition

CODE = "org.efficiency_index"

NEW_METRIC = {
    "code": CODE,
    "name": "组织效率指数",
    "layer": "组织效率",
    "definition": "会员企业人均完成的资源对接次数，按自然月汇总。",
    "numerator": "有效资源对接次数",
    "denominator": "会员企业数",
    "filters": {"exclude_test_accounts": True, "exclude_deleted": True},
    "grain": "month",
    "dimensions": ["site", "industry"],
    "unit": "分",
    "calc_ref": "avg_site_value",
    "owner_role": "data_analyst",
    "change_note": "首个版本",
}


def test_create_list_detail_publish_retire_flow(client, db):
    created = client.post("/api/dash/metrics", json=NEW_METRIC, headers=H_ANALYST)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["created_version"] == 1
    assert body["status"] == "draft"

    listed = client.get("/api/dash/metrics", headers=H_ANALYST)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["code"] == CODE
    assert "组织效率" in listed.json()["layers"]

    published = client.post(f"/api/dash/metrics/{CODE}/publish", json={"version": 1}, headers=H_ANALYST)
    assert published.status_code == 200, published.text
    assert published.json()["active_version"] == 1

    detail = client.get(f"/api/dash/metrics/{CODE}", headers=H_ANALYST)
    assert detail.status_code == 200
    assert detail.json()["active_version"] == 1
    assert len(detail.json()["versions"]) == 1

    retired = client.post(f"/api/dash/metrics/{CODE}/retire", json={"version": 1}, headers=H_ANALYST)
    assert retired.status_code == 200
    assert retired.json()["item"]["status"] == "retired"


def test_only_analysis_or_management_may_publish(client, db):
    client.post("/api/dash/metrics", json=NEW_METRIC, headers=H_ANALYST)
    forbidden = client.post(f"/api/dash/metrics/{CODE}/publish", json={"version": 1}, headers=H_SPECIALIST)
    assert forbidden.status_code == 403
    assert forbidden.json()["detail"]["code"] == "METRIC_PUBLISH_FORBIDDEN"


def test_audit_records_are_written_for_every_mutation(client, db):
    client.post("/api/dash/metrics", json=NEW_METRIC, headers=H_ANALYST)
    client.post(f"/api/dash/metrics/{CODE}/publish", json={"version": 1}, headers=H_ANALYST)
    client.post(f"/api/dash/metrics/{CODE}/retire", json={"version": 1}, headers=H_ANALYST)

    rows = db.scalars(select(MetricAuditLog).order_by(MetricAuditLog.occurred_at)).all()
    actions = [row.action for row in rows]
    assert actions == ["metric.created", "metric.published", "metric.retired"]
    assert all(row.code == CODE for row in rows)
    assert rows[0].version == 1


def test_detail_returns_a_specific_version(client, db):
    db.add(make_definition(code=CODE, status="active", version=1, definition="v1 口径"))
    db.add(make_definition(code=CODE, status="draft", version=2, definition="v2 口径", change_note="第二版"))
    db.commit()
    response = client.get(f"/api/dash/metrics/{CODE}?version=2", headers=H_ANALYST)
    assert response.status_code == 200
    assert response.json()["item"]["definition"] == "v2 口径"
    assert response.json()["item"]["version"] == 2


def test_unknown_version_returns_404(client, db):
    db.add(make_definition(code=CODE, status="active", version=1))
    db.commit()
    response = client.get(f"/api/dash/metrics/{CODE}?version=9", headers=H_ANALYST)
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "METRIC_VERSION_NOT_FOUND"


def test_list_can_filter_by_status_and_show_all_versions(client, db):
    db.add(make_definition(code=CODE, status="active", version=1))
    db.add(make_definition(code=CODE, status="draft", version=2, change_note="第二版"))
    db.commit()
    latest = client.get("/api/dash/metrics", headers=H_ANALYST)
    assert latest.json()["total"] == 1
    everywhere = client.get("/api/dash/metrics?all_versions=true", headers=H_ANALYST)
    assert everywhere.json()["total"] == 2
    drafts = client.get("/api/dash/metrics?status=draft", headers=H_ANALYST)
    assert drafts.json()["total"] == 1
    assert drafts.json()["items"][0]["version"] == 2


def test_health_endpoint_is_behind_the_scope_dependency(client, db):
    assert client.get("/api/dash/health", headers=H_SPECIALIST).status_code == 403
    assert client.get("/healthz").status_code == 200
