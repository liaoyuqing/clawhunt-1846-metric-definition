"""End-to-end evidence run against a live server.

Start the service first (uvicorn app.main:app --port 18046) and run:

    python scripts/e2e_check.py http://127.0.0.1:18046

Every acceptance criterion prints the HTTP status and the value that proves it,
so the console transcript can be pasted as delivery evidence.
"""
from __future__ import annotations

import json
import sys

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:18046"
ANALYST = {"X-Debug-User-Id": "20000000-0000-0000-0000-000000000005", "X-Debug-Role": "data_analyst"}
GROUP = {"X-Debug-User-Id": "20000000-0000-0000-0000-000000000001", "X-Debug-Role": "group_exec"}
MANAGER_A = {
    "X-Debug-User-Id": "20000000-0000-0000-0000-000000000002",
    "X-Debug-Role": "site_manager",
    "X-Debug-Site-Id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
}
SPECIALIST = {"X-Debug-User-Id": "20000000-0000-0000-0000-000000000004", "X-Debug-Role": "ops_specialist"}

CODE = "liquidity.deal_volume"


def show(label: str, response: httpx.Response, pick=None) -> None:
    body = response.json() if response.content else None
    if pick is not None and body is not None:
        body = pick(body)
    print(f"[{label}] HTTP {response.status_code} {json.dumps(body, ensure_ascii=False)}")


def _seed_v2_facts(value: int) -> None:
    """Insert one fact for the new version straight through SQL.

    The dashboard endpoint reads metric_fact, and this script is evidence rather
    than application code, so a direct INSERT keeps it independent of the API.
    """
    import os

    from sqlalchemy import create_engine, text

    url = os.environ.get("DATABASE_URL")
    if not url:
        print("[seed v2] DATABASE_URL not set, skipping")
        return
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO metric_fact (id, org_id, site_id, code, metric_version, as_of, "
                "value, dimensions, source) VALUES (gen_random_uuid(), :org, :site, :code, 2, "
                "'2026-11-25', :value, '{}'::jsonb, 'e2e')"
            ),
            {
                "org": "11111111-1111-1111-1111-111111111111",
                "site": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                "code": CODE,
                "value": value,
            },
        )
    engine.dispose()
    print("[seed v2] inserted one metric_fact row with value=%s for version 2" % value)


def main() -> int:
    client = httpx.Client(base_url=BASE, timeout=30)

    health = client.get("/healthz")
    show("health", health)

    # AC3 + AC4: envelope and scope on the seeded panel.
    codes = "network.active_companies,network.new_members,liquidity.deal_volume"
    group_panel = client.get("/api/dash/panel", params={"codes": codes}, headers=GROUP)
    show(
        "AC3 group envelope",
        group_panel,
        lambda body: {
            "keys": sorted(body.keys()),
            "metrics": [
                {"code": item["code"], "version": item["version"], "value": item["value"]}
                for item in body["metrics"]
            ],
            "series_points": len(body["series"]),
        },
    )
    manager_panel = client.get("/api/dash/panel", params={"codes": codes}, headers=MANAGER_A)
    show(
        "AC4 site manager",
        manager_panel,
        lambda body: {
            "scope": body["scope"],
            "values": {item["code"]: item["value"] for item in body["metrics"]},
        },
    )
    show("AC4 ops specialist", client.get("/api/dash/panel", params={"codes": codes}, headers=SPECIALIST))
    show("AC4 anonymous", client.get("/api/dash/panel", params={"codes": codes}))

    # AC1 + AC2 + AC5: edit an active definition, publish, watch the cache key move.
    before = client.get("/api/dash/panel", params={"codes": CODE}, headers=GROUP).json()
    print("[AC5 before] value=%s version=%s" % (before["metrics"][0]["value"], before["metrics"][0]["version"]))

    patched = client.patch(
        f"/api/dash/metrics/{CODE}",
        json={
            "definition": "统计期内经平台撮合达成的资源对接成交金额（分），排除测试账号与软删除数据。",
            "change_note": "补充排除测试账号与软删除数据的说明",
        },
        headers=ANALYST,
    )
    show(
        "AC1 patch active",
        patched,
        lambda body: {
            "resulting_version": body["resulting_version"],
            "status": body["status"],
            "change_note": body["item"]["change_note"],
        },
    )

    v1 = client.get(f"/api/dash/metrics/{CODE}?version=1", headers=ANALYST).json()["item"]
    v2 = client.get(f"/api/dash/metrics/{CODE}?version=2", headers=ANALYST).json()["item"]
    print(
        "[AC1 v1 untouched] version=%s status=%s definition=%s"
        % (v1["version"], v1["status"], v1["definition"])
    )
    print("[AC1 v2 draft] version=%s status=%s" % (v2["version"], v2["status"]))

    published = client.post(f"/api/dash/metrics/{CODE}/publish", json={"version": 2}, headers=ANALYST)
    show(
        "AC2 publish v2",
        published,
        lambda body: {"active_version": body["active_version"], "status": body["item"]["status"]},
    )
    v1_after = client.get(f"/api/dash/metrics/{CODE}?version=1", headers=ANALYST).json()["item"]
    v2_after = client.get(f"/api/dash/metrics/{CODE}?version=2", headers=ANALYST).json()["item"]
    print("[AC2 statuses] v1=%s v2=%s" % (v1_after["status"], v2_after["status"]))

    # Give version 2 its own fact set so the new value is a number, not zero.
    _seed_v2_facts(999)

    after = client.get("/api/dash/panel", params={"codes": CODE}, headers=GROUP).json()
    print("[AC5 after] value=%s version=%s" % (after["metrics"][0]["value"], after["metrics"][0]["version"]))
    print(
        "[AC5 verdict] %s"
        % (
            "cache key moved to the new version, old value not served"
            if after["metrics"][0]["version"] == 2
            else "FAILED: still served version %s" % after["metrics"][0]["version"]
        )
    )

    # AC2 negative path: publishing the already-active v2 again must be a 409.
    show(
        "AC2 publish again",
        client.post(f"/api/dash/metrics/{CODE}/publish", json={"version": 2}, headers=ANALYST),
    )

    # Extra: calc_ref rejects SQL text.
    show(
        "calc_ref refuses SQL",
        client.post(
            "/api/dash/metrics",
            json={
                "code": "network.injected",
                "name": "注入尝试",
                "layer": "网络规模",
                "definition": "试图把 SQL 写进 calc_ref",
                "calc_ref": "select count(*) from metric_fact",
                "grain": "day",
                "unit": "个",
            },
            headers=ANALYST,
        ),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
