"""AC4: ops specialist gets 403; a site manager only sees their own site."""

from __future__ import annotations

import pytest
from app.deps.dash_scope import build_scope
from app.deps.identity import Principal
from app.services.errors import ScopeForbidden

from conftest import (
    H_GROUP,
    H_MANAGER_A,
    H_SPECIALIST,
    H_SUPERVISOR_A,
    ORG_A,
    SITE_A,
    SITE_B,
    USER_MANAGER_A,
    make_definition,
    seed_facts,
)

CODE = "network.active_companies"


def _seed(db) -> None:
    db.add(make_definition(code=CODE, status="active", version=1, calc_ref="sum_scan"))
    db.commit()
    seed_facts(db, CODE, 1, site_a="7", site_b="11")
    db.commit()


def test_ops_specialist_is_forbidden(client, db):
    _seed(db)
    response = client.get("/api/dash/panel", params={"codes": CODE}, headers=H_SPECIALIST)
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "DASH_SCOPE_FORBIDDEN"


def test_unauthenticated_caller_gets_401_before_the_scope_check(client, db):
    _seed(db)
    response = client.get("/api/dash/panel", params={"codes": CODE})
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "NOT_AUTHENTICATED"


def test_site_manager_only_receives_their_own_site_totals(client, db):
    _seed(db)
    manager = client.get("/api/dash/panel", params={"codes": CODE}, headers=H_MANAGER_A)
    group = client.get("/api/dash/panel", params={"codes": CODE}, headers=H_GROUP)
    assert manager.status_code == 200
    assert group.status_code == 200

    manager_value = manager.json()["metrics"][0]["value"]
    group_value = group.json()["metrics"][0]["value"]
    assert manager_value == 14.0  # 7 + 7 from site A only
    assert group_value == 36.0  # (7 + 11) * 2 days across both sites
    assert manager.json()["scope"]["kind"] == "site"
    assert manager.json()["scope"]["site_id"] == str(SITE_A)
    assert group.json()["scope"]["kind"] == "group"

    for point in manager.json()["series"]:
        assert point["value"] == 7.0


def test_site_manager_cannot_widen_scope_with_a_query_parameter(client, db):
    _seed(db)
    response = client.get(
        "/api/dash/panel", params={"codes": CODE, "site_id": str(SITE_B)}, headers=H_MANAGER_A
    )
    assert response.status_code == 200
    body = response.json()
    assert body["scope"]["site_id"] == str(SITE_A)
    assert body["requested_site_id"] == str(SITE_B)
    assert body["metrics"][0]["value"] == 14.0


def test_ops_supervisor_has_the_same_site_scope_as_the_manager(client, db):
    _seed(db)
    response = client.get("/api/dash/panel", params={"codes": CODE}, headers=H_SUPERVISOR_A)
    assert response.status_code == 200
    assert response.json()["metrics"][0]["value"] == 14.0


def test_group_executive_sees_both_sites(db):
    _seed(db)
    scope = build_scope(Principal(id=USER_MANAGER_A, role="group_exec", org_id=ORG_A, site_id=None))
    assert scope.kind == "group"
    assert "site_id" not in scope.as_filter()


def test_site_role_without_a_site_is_rejected():
    with pytest.raises(ScopeForbidden):
        build_scope(Principal(id=USER_MANAGER_A, role="site_manager", org_id=ORG_A, site_id=None))


def test_data_analyst_has_no_dashboard_scope():
    with pytest.raises(ScopeForbidden):
        build_scope(Principal(id=USER_MANAGER_A, role="data_analyst", org_id=ORG_A, site_id=SITE_A))
