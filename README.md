# 会员空间平台 · 指标口径库（metric_definition）与面板接口公共层

【S3-DASH-001】的交付工程：把指标口径做成**可版本化的资产**，并给管理驾驶舱提供统一的
面板接口公共层（`metric(code)` + 统一信封 + `require_dash_scope` + 10 分钟缓存）。

- 技术栈：Python 3.11 / FastAPI / SQLAlchemy 2.0 / Alembic / PostgreSQL 16 / Redis（测试用 fakeredis）
- 业务表统一列：`id(UUID) / org_id / site_id / created_at / created_by / updated_at / deleted_at`
- 金额一律以「分」存整数；配置与密钥只从环境变量读取
- 全部示例数据均为虚构（星澜科技 / 云栖生物 / 恒泰智造 为编造的会员企业名）
- 交付物不含任何客户名称

---

## 一、三条核心不变式（都由数据库兜底）

| 不变式 | 落地位置 | 对应验收 |
| --- | --- | --- |
| 一个 `code` 最多一个 `status='active'` 版本 | `CREATE UNIQUE INDEX uq_metric_definition_code_active ON metric_definition (code) WHERE status = 'active'` | AC2 |
| 同一 `code` 的 `version` 不重复 | `UNIQUE (code, version)` | AC2 的并发兜底 |
| 已生效口径不可原地改，改动即新版本 | `app/services/metric_registry.py`：`update_code` 遇 `active`/`retired` 走 `INSERT version=max+1, status=draft` | AC1 |

绕过接口直接写 SQL 也会被数据库拒绝——`tests/test_single_active.py::test_database_rejects_a_second_active_row_written_with_raw_sql`
就是这条断言。

## 二、目录结构

```
app/
  config.py               # 全部配置来自环境变量（pydantic-settings）
  db.py                   # engine / session / FastAPI 依赖
  main.py                 # create_app()、DomainError -> JSON 错误信封
  models/base.py          # Base + 业务表统一列 BusinessMixin
  models/metric.py        # MetricDefinition / MetricFact / MetricAuditLog
  schemas/metric.py       # 请求体
  deps/identity.py        # S2-IAM 的桩：Principal + 角色常量
  deps/dash_scope.py      # require_dash_scope
  api/dash_metrics.py     # 口径管理五个接口
  api/dash_panel.py       # 面板公共层接口
  services/metric_registry.py  # 版本化、发布、下线、审计
  services/calc_registry.py    # calc_ref 白名单（唯一允许出现的「计算」）
  services/dash_envelope.py    # 统一信封 + metric(code)
  services/cache.py            # dash:{code}:{version}:{filters_hash} 键
  services/audit.py            # S2-AUDIT 的桩：可注入 sink
  services/errors.py           # 领域错误 -> HTTP 状态码
migrations/versions/0001_metric_definition.py   # 含 downgrade
scripts/seed_demo.py          # 造虚构演示数据并打印一个信封
tests/                        # 五组验收 + 接口/权限
docs/                         # 设计说明、检查日志
```

## 三、依赖与运行环境

**依赖什么**：Python 3.11+、PostgreSQL 16、Redis（生产）；测试额外要 pytest / fakeredis / httpx。

**不需要什么**：不需要 S2-IAM 与 S2-AUDIT 实体服务（本单用接口桩，见第五节），不需要任何
API Key、不需要外网、不需要前端。

```bash
# 1) 依赖安装（真实执行过，见 docs/checks/pip-install.log 末行）
python -m pip install -r requirements-dev.txt

# 2) 起一个本地 PostgreSQL 16（本机实测端口 55432，避免与已有实例冲突）
initdb -D _pgdata -U postgres -A trust -E UTF8 --locale=C
pg_ctl -D _pgdata -o "-p 55432 -c listen_addresses=127.0.0.1" -l _pg.log start
createdb -h 127.0.0.1 -p 55432 -U postgres metric_dash

# 3) 迁移（幂等，可回滚）
export DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1:55432/metric_dash'
python -m alembic upgrade head        # 预期输出：Running upgrade  -> 0001_metric_definition
python -m alembic downgrade base      # 预期：三张表与部分唯一索引一并删除，EXIT=0
python -m alembic upgrade head

# 4) 测试（需要上面的 PostgreSQL；Redis 用 fakeredis，无需真装）
export DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1:55432/metric_dash_test'
python -m pytest -q                   # 预期：41 passed

# 5) 演示数据 + 打印一个信封
export DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1:55432/metric_dash'
python scripts/seed_demo.py           # 预期：5 行 metric: ... version= 1 value= ...

# 6) 起服务
python -m uvicorn app.main:app --host 127.0.0.1 --port 18046
# 打开 http://127.0.0.1:18046/docs 看 OpenAPI；GET /healthz 预期 {"status":"ok"}
```

环境变量（`.env.example` 有同样一份）：

| 变量 | 含义 | 默认 |
| --- | --- | --- |
| `DATABASE_URL` | PostgreSQL 连接串 | 本地 55432 的 metric_dash |
| `REDIS_URL` | 生产 Redis；连不上时自动退回进程内 fakeredis 并打印告警 | redis://127.0.0.1:6379/0 |
| `DASH_CACHE_TTL_SECONDS` | 面板结果缓存时长 | 600（10 分钟） |
| `AUTH_MODE` | 身份来源；`stub` 表示用网关注入的调试头 | stub |

## 四、接口一览

| 方法 | 路径 | 说明 | 权限 |
| --- | --- | --- | --- |
| GET | `/api/dash/metrics` | 口径列表（默认每 code 取最新版；`all_versions=true` 看全部；可按 `status`/`code_prefix` 过滤） | 登录即可 |
| GET | `/api/dash/metrics/{code}?version=` | 口径详情，含全部版本与当前 active 版本号 | 登录即可 |
| POST | `/api/dash/metrics` | 建草稿：新 code 建 v1；已有 code 建 `max(version)+1`（`change_note` 必填） | 登录即可 |
| PATCH | `/api/dash/metrics/{code}` | 改口径：草稿原地改；`active`/`retired` 生成新版本 | 登录即可 |
| POST | `/api/dash/metrics/{code}/publish` | 发布（先下线旧 active 再激活目标，同一事务） | `data_analyst` / `group_exec` / `platform_admin`，其余 403 |
| POST | `/api/dash/metrics/{code}/retire` | 下线 | 同上 |
| GET | `/api/dash/panel` | 面板公共层，返回统一信封 | `require_dash_scope` |

统一信封：

```json
{
  "panel": "network_overview",
  "filters": {"date_from": "2026-11-20"},
  "data_as_of": "2026-11-24",
  "metrics": [{"code": "network.active_companies", "version": 1, "value": 2.0, "unit": "个"}],
  "series": [{"code": "network.active_companies", "version": 1, "date": "2026-11-20", "value": 1.0}],
  "generated_at": "2026-11-27T03:10:00.000000+00:00"
}
```

## 五、依赖工单的对接点（本单用桩）

| 依赖 | 本单的桩 | 生产怎么替换 |
| --- | --- | --- |
| **S2-IAM**（身份/角色/数据范围） | `app/deps/identity.py::current_principal` 读 `X-Debug-User-Id / X-Debug-Role / X-Debug-Org-Id / X-Debug-Site-Id` | 把该函数换成校验 S2-IAM 的 JWT 或调用 `GET /api/iam/me`；下游只认 `Principal`，无需改动 |
| **S2-AUDIT**（审计日志） | `app/services/audit.py::DatabaseAuditSink` 写本地 `metric_audit_log` 表；测试注入记录型桩 | 实现同一个 `AuditSink.record(...)` 协议并在启动时 `set_audit_sink(...)`，业务代码不变 |
| **指标事实数据** | `metric_fact` 表 + `scripts/seed_demo.py` 造的虚构数据 | 由数据同步工单写入；公共层只按 `(code, metric_version, site_id, as_of)` 读 |

本单范围之外（不含）：具体指标的业务计算实现（只提供 `calc_ref` 注册与三个示例函数）、
前端图表、数据同步作业。

## 六、新增一个指标的完整步骤

以「网络质量」层新增 `network.reply_rate`（资源对接 24 小时响应率，%）为例：

1. **写一个计算函数**（必须注册在服务端，`calc_ref` 里不许出现 SQL）：
   ```python
   # app/services/calc_registry.py 末尾，加入 CALC_REGISTRY 字典
   def _ratio_of_totals(session, code, version, scope, filters) -> CalcResult:
       rows = session.scalars(_fact_filter(session, code, version, scope, filters)).all()
       if not rows:
           return CalcResult(value=Decimal("0"), sample_size=0)
       total = sum((row.value for row in rows), Decimal("0"))
       return CalcResult(value=(total / Decimal(len(rows))).quantize(Decimal("0.0001")),
                         sample_size=len(rows))

   CALC_REGISTRY["ratio_of_totals"] = _ratio_of_totals
   ```
   重启后 `assert_registry_healthy()` 会校验注册表；名字不合规（含 SQL 关键字）会在写入
   口径时被 `CALC_REF_NOT_ALLOWED` 拒掉。

2. **建草稿**（`change_note` 对新 code 可省，对已有 code 必填）：
   ```bash
   curl -s -X POST http://127.0.0.1:18046/api/dash/metrics \
     -H 'Content-Type: application/json' \
     -H 'X-Debug-User-Id: 20000000-0000-0000-0000-000000000005' \
     -H 'X-Debug-Role: data_analyst' \
     -d '{"code":"network.reply_rate","name":"资源对接响应率","layer":"网络质量",
          "definition":"统计期内 24 小时内首次响应的对接请求占比，排除测试账号。",
          "numerator":"24 小时内首次响应的请求数","denominator":"对接请求总数",
          "filters":{"exclude_test_accounts":true},"grain":"day","dimensions":["site"],
          "unit":"%","calc_ref":"ratio_of_totals","owner_role":"data_analyst"}'
   # 预期：201，created_version=1，status=draft
   ```

3. **发布**（只有数据分析岗或管理层可以；发布会先把旧 active 置为 retired）：
   ```bash
   curl -s -X POST http://127.0.0.1:18046/api/dash/metrics/network.reply_rate/publish \
     -H 'Content-Type: application/json' -H 'X-Debug-Role: data_analyst' \
     -H 'X-Debug-User-Id: 20000000-0000-0000-0000-000000000005' -d '{"version":1}'
   # 预期：200，active_version=1；审计表新增 metric.created + metric.published 两条
   ```

4. **加进面板**：只要把 code 放进 `GET /api/dash/panel?codes=...` 即可，无需改公共层代码；
   信封会自动带上 `code` 与 `version`，缓存键自动带上版本号（`dash:network.reply_rate:1:...`）。

5. **日后改口径**：走 `PATCH /api/dash/metrics/network.reply_rate`（`change_note` 必填），
   得到 v2 草稿；旧 v1 行一个字段都不会动；`publish` v2 后 v1 自动 retired，旧缓存键不再被读。

## 七、测试怎么跑、都覆盖了什么

```bash
export DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1:55432/metric_dash_test'
python -m pytest -q
python -m ruff check app tests migrations
python -m ruff format --check app tests migrations
python -m mypy app
```

| 测试文件 | 覆盖的验收 |
| --- | --- |
| `tests/test_versioning.py` | AC1：改 active/retired 生成新版本、旧行逐字段不变、草稿原地改、`change_note` 必填 |
| `tests/test_single_active.py` | AC2：发布替换、裸 SQL 写第二个 active 抛 IntegrityError、唯一 (code,version)、发布权限 |
| `tests/test_envelope.py` | AC3：信封六键、每个 metric 带 code/version、series 带版本、calc_ref 拒 SQL |
| `tests/test_scope.py` | AC4：运营专员 403、未登录 401、会所负责人只取本会所、伪造 site_id 无效 |
| `tests/test_cache_version.py` | AC5：键含版本、发布后不命中旧键、过滤器变更新键、过期重算、retired 不复用 active 缓存 |
| `tests/test_metrics_api.py` | 五个管理接口、审计留痕、权限、版本查询与 404 |

## 八、已知边界

- 指标 `value` 以 `float` 出现在信封里（JSON 无 Decimal）；内部计算始终是 `Decimal`。
- 没有 active 版本时，`metric(code)` 取最新版本并在信封里标 `stale: true`，不报 500。
- 缓存清理由 TTL（10 分钟）负责；发布新版本**不主动删旧键**——旧键按设计永不被再读，
  `tests/test_cache_version.py` 同时断言「旧键还在」与「不再被读」。
