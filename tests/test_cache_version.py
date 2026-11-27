"""AC5: after a definition version changes, the old cache entry is never hit again."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from types import SimpleNamespace

from app.models import MetricFact
from app.services import metric_registry
from app.services.cache import cache_key

from conftest import GROUP_SCOPE, H_GROUP, ORG_A, SITE_A, make_definition, seed_facts

ACTOR = SimpleNamespace(
    id=uuid.UUID("20000000-0000-0000-0000-000000000005"),
    role="data_analyst",
    org_id=ORG_A,
)

CODE = "liquidity.deal_volume"


def _first_panel(client):
    response = client.get("/api/dash/panel", params={"codes": CODE}, headers=H_GROUP)
    assert response.status_code == 200, response.text
    return response.json()


def _more_facts(db, version: int) -> None:
    db.add(
        MetricFact(
            org_id=ORG_A,
            site_id=SITE_A,
            code=CODE,
            metric_version=version,
            as_of=dt.date(2026, 11, 26),
            value=Decimal("100"),
            dimensions={"site": str(SITE_A)},
        )
    )
    db.commit()


def test_cache_key_contains_the_definition_version(db):
    assert cache_key(CODE, 1, {}).startswith(f"dash:{CODE}:1:")
    assert cache_key(CODE, 1, {}) != cache_key(CODE, 2, {})
    assert cache_key(CODE, 1, {}) != cache_key(CODE, 1, {"date_from": "2026-11-01"})
    site_a = {"org_id": str(ORG_A), "site_id": str(SITE_A)}
    site_b = {"org_id": str(ORG_A), "site_id": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"}
    assert cache_key(CODE, 1, {}, site_a) != cache_key(CODE, 1, {}, site_b)
    assert cache_key(CODE, 2, {}) == ("dash:" + CODE + ":2:" + cache_key(CODE, 2, {}).split(":")[-1])


def test_old_version_cache_is_not_hit_after_publish(client, db):
    db.add(make_definition(code=CODE, status="active", version=1, calc_ref="sum_scan"))
    db.commit()
    seed_facts(db, CODE, 1, site_a="3", site_b="3")
    db.commit()

    first = _first_panel(client)
    assert first["metrics"][0]["version"] == 1
    assert first["metrics"][0]["value"] == 12.0

    cache = client.app.state.dash_cache
    old_key = cache_key(CODE, 1, {}, GROUP_SCOPE)
    assert old_key in cache.keys()
    old_payload = cache.raw(old_key)
    assert old_payload["metric"]["version"] == 1
    assert old_payload["metric"]["value"] == 12.0

    # New version with a different fact set: v2 only counts the new day.
    db.add(
        make_definition(
            code=CODE, status="draft", version=2, calc_ref="sum_scan", change_note="只统计 11-26 之后的数据"
        )
    )
    db.commit()
    metric_registry.publish(db, CODE, 2, ACTOR)
    _more_facts(db, 2)

    cache.reads.clear()
    second = _first_panel(client)
    assert second["metrics"][0]["version"] == 2
    assert second["metrics"][0]["value"] == 100.0
    assert second["generated_at"] >= first["generated_at"]

    new_key = cache_key(CODE, 2, {}, GROUP_SCOPE)
    assert cache.reads and cache.reads[-1] == new_key
    assert old_key not in cache.reads, "the panel must not read the v1 key after a publish"
    # The old entry still exists with the old value: the panel stopped *reading*
    # it, it was not overwritten.
    assert cache.raw(old_key)["metric"]["value"] == 12.0


def test_filter_change_creates_a_second_cache_entry_with_the_same_version(client, db):
    db.add(make_definition(code=CODE, status="active", version=1, calc_ref="sum_scan"))
    db.commit()
    seed_facts(db, CODE, 1, site_a="3", site_b="3")
    db.commit()

    plain = _first_panel(client)
    filtered = client.get(
        "/api/dash/panel",
        params={"codes": CODE, "date_from": "2026-11-25"},
        headers=H_GROUP,
    )
    assert filtered.status_code == 200
    plain_key = cache_key(CODE, 1, {}, GROUP_SCOPE)
    filtered_key = cache_key(CODE, 1, {"date_from": "2026-11-25"}, GROUP_SCOPE)
    assert plain_key != filtered_key
    keys = client.app.state.dash_cache.keys()
    assert plain_key in keys and filtered_key in keys
    assert plain["metrics"][0]["value"] == 12.0
    assert filtered.json()["metrics"][0]["value"] == 6.0


def test_expired_cache_entry_is_recomputed(client, db):
    db.add(make_definition(code=CODE, status="active", version=1, calc_ref="sum_scan"))
    db.commit()
    seed_facts(db, CODE, 1, site_a="3", site_b="3")
    db.commit()

    first = _first_panel(client)
    client.app.state.dash_cache.client.flushall()
    second = _first_panel(client)
    assert first["metrics"][0]["value"] == second["metrics"][0]["value"]
    assert second["generated_at"] != first["generated_at"]


def test_retired_definition_does_not_reuse_the_active_cache(client, db):
    db.add(make_definition(code=CODE, status="active", version=1, calc_ref="sum_scan"))
    db.commit()
    seed_facts(db, CODE, 1, site_a="3", site_b="3")
    db.commit()
    first = _first_panel(client)
    assert first["metrics"][0]["stale"] is False

    metric_registry.retire(db, CODE, 1, ACTOR)
    cache = client.app.state.dash_cache
    cache.reads.clear()
    second = _first_panel(client)
    assert second["metrics"][0]["stale"] is True
    assert second["metrics"][0]["version"] == 1
    assert cache.reads[-1] == cache_key(CODE, 1, {}, GROUP_SCOPE)
