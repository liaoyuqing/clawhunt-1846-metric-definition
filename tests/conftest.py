"""Test harness.

The tests run against a real PostgreSQL 16 database: the two versioning
invariants are database constraints, so faking the database would prove nothing.
Redis is replaced by fakeredis (see README: production uses Redis).
"""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import fakeredis
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://postgres@127.0.0.1:55432/metric_dash_test")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/15")
os.environ.setdefault("AUTH_MODE", "stub")

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.db import get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import MetricDefinition, MetricFact  # noqa: E402
from app.services import audit  # noqa: E402
from app.services.cache import build_cache  # noqa: E402

TEST_DATABASE_URL = os.environ["DATABASE_URL"]
ORG_A = uuid.UUID("11111111-1111-1111-1111-111111111111")
SITE_A = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
SITE_B = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")

USER_GROUP = uuid.UUID("20000000-0000-0000-0000-000000000001")
USER_MANAGER_A = uuid.UUID("20000000-0000-0000-0000-000000000002")
USER_SUPERVISOR_A = uuid.UUID("20000000-0000-0000-0000-000000000003")
USER_SPECIALIST = uuid.UUID("20000000-0000-0000-0000-000000000004")
USER_ANALYST = uuid.UUID("20000000-0000-0000-0000-000000000005")


def run_alembic(database_url: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "DATABASE_URL": database_url}
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture(scope="session")
def engine():
    admin_url = TEST_DATABASE_URL.rsplit("/", 1)[0] + "/postgres"
    db_name = TEST_DATABASE_URL.rsplit("/", 1)[1]
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        exists = connection.scalar(text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": db_name})
        if not exists:
            connection.execute(text(f'CREATE DATABASE "{db_name}"'))
    admin.dispose()

    drop = create_engine(TEST_DATABASE_URL)
    with drop.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    drop.dispose()

    result = run_alembic(TEST_DATABASE_URL, "upgrade", "head")
    assert result.returncode == 0, result.stderr

    eng = create_engine(TEST_DATABASE_URL, future=True)
    yield eng
    eng.dispose()


@pytest.fixture()
def db(engine) -> Iterator[Session]:
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    session = factory()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        with engine.begin() as connection:
            connection.execute(text("TRUNCATE metric_definition, metric_fact, metric_audit_log CASCADE"))


@pytest.fixture()
def redis_client():
    client = fakeredis.FakeRedis(decode_responses=True)
    yield client
    client.flushall()


@pytest.fixture()
def recording_audit():
    records: list[dict] = []

    class Recorder:
        def record(self, session, *, actor_id, actor_role, action, code, version, detail) -> None:
            records.append(
                {
                    "actor_id": actor_id,
                    "actor_role": actor_role,
                    "action": action,
                    "code": code,
                    "version": version,
                    "detail": detail,
                }
            )

    audit.set_audit_sink(Recorder())
    yield records
    audit.set_audit_sink(None)


@pytest.fixture()
def cache(redis_client):
    return build_cache(redis_client, ttl_seconds=600)


@pytest.fixture()
def client(engine, redis_client):
    app = create_app()
    app.state.dash_cache = build_cache(redis_client, ttl_seconds=600)

    def override_db():
        factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as test_client:
        yield test_client


def headers(role: str, user_id: uuid.UUID, site_id: uuid.UUID | None = None) -> dict[str, str]:
    result = {
        "X-Debug-User-Id": str(user_id),
        "X-Debug-Role": role,
        "X-Debug-Org-Id": str(ORG_A),
    }
    if site_id is not None:
        result["X-Debug-Site-Id"] = str(site_id)
    return result


H_GROUP = headers("group_exec", USER_GROUP)
GROUP_SCOPE = {"kind": "group", "org_id": str(ORG_A), "site_id": None}
SITE_A_SCOPE = {"kind": "site", "org_id": str(ORG_A), "site_id": str(SITE_A)}
H_MANAGER_A = headers("site_manager", USER_MANAGER_A, SITE_A)
H_SUPERVISOR_A = headers("ops_supervisor", USER_SUPERVISOR_A, SITE_A)
H_SPECIALIST = headers("ops_specialist", USER_SPECIALIST)
H_ANALYST = headers("data_analyst", USER_ANALYST)


def make_definition(
    *,
    code: str = "network.active_companies",
    version: int = 1,
    status: str = "draft",
    definition: str = "统计期内有有效会员合同的企业数量，排除测试账号与软删除数据。",
    calc_ref: str = "count_sites",
    change_note: str = "initial definition",
) -> MetricDefinition:
    return MetricDefinition(
        org_id=ORG_A,
        site_id=None,
        code=code,
        name="活跃会员企业数",
        layer="网络规模",
        definition=definition,
        numerator="有有效会员合同的企业数",
        denominator="",
        filters={"exclude_test_accounts": True, "exclude_deleted": True},
        grain="day",
        dimensions=["site", "industry"],
        unit="个",
        calc_ref=calc_ref,
        owner_role="data_analyst",
        version=version,
        status=status,
        change_note=change_note,
    )


def seed_facts(session: Session, code: str, version: int, *, site_a: str, site_b: str) -> None:
    import datetime as dt

    for as_of, a_value, b_value in (
        (dt.date(2026, 11, 24), site_a, site_b),
        (dt.date(2026, 11, 25), site_a, site_b),
    ):
        for site_id, raw in ((SITE_A, a_value), (SITE_B, b_value)):
            session.add(
                MetricFact(
                    org_id=ORG_A,
                    site_id=site_id,
                    code=code,
                    metric_version=version,
                    as_of=as_of,
                    value=Decimal(raw),
                    dimensions={"site": str(site_id)},
                )
            )
    session.flush()
