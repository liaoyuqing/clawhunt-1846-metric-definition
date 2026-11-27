"""Seed a demo database and print one panel envelope.

Run after the migration:

    python scripts/seed_demo.py

Everything here is fictional: 星澜科技 / 云栖生物 / 恒泰智造 are made-up member
companies, the sites are made-up clubs, and every number is synthetic.
"""
from __future__ import annotations

import datetime as dt
import os
import sys
import uuid
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import delete  # noqa: E402

from app.db import get_session_factory, reset_engine  # noqa: E402
from app.deps.dash_scope import build_scope  # noqa: E402
from app.deps.identity import Principal  # noqa: E402
from app.models import MetricDefinition, MetricFact  # noqa: E402
from app.services.cache import build_cache  # noqa: E402
from app.services.dash_envelope import build_panel  # noqa: E402

ORG_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
SITE_A = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
SITE_B = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
ANALYST = uuid.UUID("20000000-0000-0000-0000-000000000005")
GROUP_USER = uuid.UUID("20000000-0000-0000-0000-000000000001")

DEFINITIONS = [
    {
        "code": "network.active_companies",
        "name": "活跃会员企业数",
        "layer": "网络规模",
        "definition": "统计期内有有效会员合同的企业数量，排除测试账号与软删除数据。",
        "numerator": "有有效会员合同的企业数",
        "denominator": "",
        "grain": "day",
        "dimensions": ["site", "industry"],
        "unit": "个",
        "calc_ref": "count_sites",
    },
    {
        "code": "network.new_members",
        "name": "新增会员企业数",
        "layer": "网络规模",
        "definition": "统计期内首次签约的会员企业数量，以签约日期归集。",
        "numerator": "首次签约企业数",
        "denominator": "",
        "grain": "day",
        "dimensions": ["site", "industry"],
        "unit": "个",
        "calc_ref": "sum_scan",
    },
    {
        "code": "liquidity.deal_volume",
        "name": "资源对接成交额",
        "layer": "流动性",
        "definition": "统计期内经平台撮合达成的资源对接成交金额，单位为分。",
        "numerator": "撮合成交金额",
        "denominator": "",
        "grain": "month",
        "dimensions": ["site", "industry"],
        "unit": "分",
        "calc_ref": "sum_scan",
    },
    {
        "code": "retention.renewal_rate",
        "name": "会员续约率",
        "layer": "留存与扩展",
        "definition": "统计期内到期会员企业中完成续约的比例。",
        "numerator": "续约企业数",
        "denominator": "到期企业数",
        "grain": "月",
        "dimensions": ["site"],
        "unit": "%",
        "calc_ref": "avg_site_value",
    },
    {
        "code": "org.efficiency_index",
        "name": "组织效率指数",
        "layer": "组织效率",
        "definition": "会员企业人均完成的资源对接次数，按自然月汇总。",
        "numerator": "有效资源对接次数",
        "denominator": "会员企业数",
        "grain": "月",
        "dimensions": ["site", "industry"],
        "unit": "分",
        "calc_ref": "avg_site_value",
    },
]

# Fictional member companies, used only as dimension values in the demo facts.
DEMO_COMPANIES = ["星澜科技", "云栖生物", "恒泰智造"]


def _memory_cache():
    import fakeredis

    return fakeredis.FakeRedis(decode_responses=True)


def seed() -> None:
    session = get_session_factory()()
    try:
        session.execute(delete(MetricFact))
        session.execute(delete(MetricDefinition))
        session.commit()

        for item in DEFINITIONS:
            session.add(
                MetricDefinition(
                    org_id=ORG_ID,
                    code=item["code"],
                    name=item["name"],
                    layer=item["layer"],
                    definition=item["definition"],
                    numerator=item["numerator"],
                    denominator=item["denominator"],
                    filters={"exclude_test_accounts": True, "exclude_deleted": True},
                    grain=item["grain"],
                    dimensions=item["dimensions"],
                    unit=item["unit"],
                    calc_ref=item["calc_ref"],
                    owner_role="data_analyst",
                    version=1,
                    status="active",
                    change_note="v1 首版口径",
                    created_by=ANALYST,
                )
            )
        session.commit()

        start = dt.date(2026, 11, 20)
        for day in range(5):
            as_of = start + dt.timedelta(days=day)
            for site_id, base in ((SITE_A, 12), (SITE_B, 9)):
                for offset, item in enumerate(DEFINITIONS):
                    session.add(
                        MetricFact(
                            org_id=ORG_ID,
                            site_id=site_id,
                            code=item["code"],
                            metric_version=1,
                            as_of=as_of,
                            value=Decimal(base + day + offset),
                            dimensions={
                                "site": str(site_id),
                                "sample_company": DEMO_COMPANIES[offset % 3],
                            },
                        )
                    )
        session.commit()

        cache = build_cache(_memory_cache())
        scope = build_scope(
            Principal(id=GROUP_USER, role="group_exec", org_id=ORG_ID, site_id=None)
        )
        envelope = build_panel(
            session,
            panel="network_overview",
            codes=[item["code"] for item in DEFINITIONS],
            filters={},
            scope=scope,
            cache=cache,
        )
        print("panel:", envelope["panel"])
        print("data_as_of:", envelope["data_as_of"])
        for entry in envelope["metrics"]:
            print(
                "metric:",
                entry["code"],
                "version=",
                entry["version"],
                "value=",
                entry["value"],
                "unit=",
                entry["unit"],
            )
        print("series_points:", len(envelope["series"]))
        print("cache_keys:", len(cache.keys()))
    finally:
        session.close()
        reset_engine()


if __name__ == "__main__":
    os.environ.setdefault(
        "DATABASE_URL", "postgresql+psycopg://postgres@127.0.0.1:55432/metric_dash"
    )
    seed()
