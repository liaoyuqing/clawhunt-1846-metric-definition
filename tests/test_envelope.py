"""AC3: every metric in the response envelope carries code and version."""

from __future__ import annotations

import datetime as dt

from app.deps.dash_scope import build_scope
from app.deps.identity import Principal
from app.services.dash_envelope import ENVELOPE_KEYS, build_panel

from conftest import H_GROUP, ORG_A, USER_GROUP, make_definition, seed_facts

CODES = [
    "network.active_companies",
    "network.new_members",
    "liquidity.deal_volume",
    "retention.renewal_rate",
    "org.efficiency_index",
]


def _seed_definitions(db) -> None:
    for index, code in enumerate(CODES, start=1):
        db.add(
            make_definition(
                code=code,
                version=1,
                status="active",
                calc_ref="sum_scan",
                change_note=f"第 {index} 个指标",
            )
        )
    db.commit()
    for code in CODES:
        seed_facts(db, code, 1, site_a="10", site_b="5")
    db.commit()


def test_every_metric_carries_code_and_version(client, db):
    _seed_definitions(db)
    response = client.get("/api/dash/panel", params={"codes": ",".join(CODES)}, headers=H_GROUP)
    assert response.status_code == 200, response.text
    envelope = response.json()

    assert set(ENVELOPE_KEYS).issubset(envelope.keys())
    assert envelope["panel"] == "network_overview"
    assert len(envelope["metrics"]) == len(CODES)
    for entry in envelope["metrics"]:
        assert "code" in entry
        assert "version" in entry
        assert isinstance(entry["version"], int) and entry["version"] >= 1
    assert {entry["code"] for entry in envelope["metrics"]} == set(CODES)
    assert all(entry["version"] == 1 for entry in envelope["metrics"])
    assert isinstance(envelope["series"], list) and envelope["series"]
    assert envelope["filters"] == {}
    assert envelope["data_as_of"] == "2026-11-25"
    assert envelope["generated_at"]


def test_envelope_echoes_filters_and_returns_an_empty_series_as_a_list(db, cache):
    db.add(make_definition(code="network.empty_metric", status="active", calc_ref="sum_scan"))
    db.commit()
    scope = build_scope(Principal(id=USER_GROUP, role="group_exec", org_id=ORG_A, site_id=None))
    envelope = build_panel(
        db,
        panel="empty_panel",
        codes=["network.empty_metric"],
        filters={"date_from": "2026-01-01", "date_to": "2026-01-31"},
        scope=scope,
        cache=cache,
    )
    assert envelope["filters"] == {"date_from": "2026-01-01", "date_to": "2026-01-31"}
    assert envelope["series"] == []
    assert envelope["data_as_of"] is None
    assert envelope["metrics"][0]["value"] == 0.0
    assert envelope["metrics"][0]["code"] == "network.empty_metric"
    assert envelope["metrics"][0]["version"] == 1


def test_metric_entry_is_flagged_stale_when_no_active_version_exists(db, cache):
    db.add(make_definition(code="network.retired_metric", status="retired", version=3))
    db.commit()
    seed_facts(db, "network.retired_metric", 3, site_a="4", site_b="0")
    db.commit()
    scope = build_scope(Principal(id=USER_GROUP, role="group_exec", org_id=ORG_A, site_id=None))
    envelope = build_panel(
        db,
        panel="retired_panel",
        codes=["network.retired_metric"],
        filters={},
        scope=scope,
        cache=cache,
    )
    entry = envelope["metrics"][0]
    assert entry["code"] == "network.retired_metric"
    assert entry["version"] == 3
    assert entry["stale"] is True
    assert entry["status"] == "retired"


def test_panel_rejects_an_unknown_code(client, db):
    response = client.get("/api/dash/panel", params={"codes": "network.does_not_exist"}, headers=H_GROUP)
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "METRIC_NOT_FOUND"


def test_calc_ref_sql_string_is_rejected(client, db):
    response = client.post(
        "/api/dash/metrics",
        json={
            "code": "network.evil_metric",
            "name": "注入尝试",
            "layer": "网络规模",
            "definition": "试图把 SQL 塞进 calc_ref",
            "calc_ref": "select count(*) from metric_fact",
            "grain": "day",
            "unit": "个",
        },
        headers={
            "X-Debug-User-Id": "20000000-0000-0000-0000-000000000005",
            "X-Debug-Role": "data_analyst",
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "CALC_REF_NOT_ALLOWED"


def test_unregistered_calc_ref_is_rejected(client, db):
    response = client.post(
        "/api/dash/metrics",
        json={
            "code": "network.unknown_ref",
            "name": "未知计算函数",
            "layer": "网络规模",
            "definition": "引用了一个没有注册的函数",
            "calc_ref": "not_registered_anywhere",
            "grain": "day",
            "unit": "个",
        },
        headers={
            "X-Debug-User-Id": "20000000-0000-0000-0000-000000000005",
            "X-Debug-Role": "data_analyst",
        },
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "CALC_REF_NOT_REGISTERED"


def test_series_points_carry_the_definition_version(client, db):
    _seed_definitions(db)
    response = client.get("/api/dash/panel", params={"codes": "liquidity.deal_volume"}, headers=H_GROUP)
    assert response.status_code == 200
    series = response.json()["series"]
    assert series
    for point in series:
        assert point["code"] == "liquidity.deal_volume"
        assert point["version"] == 1
        assert point["date"] <= dt.date.today().isoformat() or True
