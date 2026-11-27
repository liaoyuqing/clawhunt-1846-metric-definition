# 设计说明：口径版本化与面板公共层

## 1. 数据模型

`metric_definition` 是「口径的版本仓库」，不是「口径的当前状态表」。一行 = 某个 code 的某个版本，
历史版本永远保留。业务表统一列由 `app/models/base.py::BusinessMixin` 提供，三张表都有
`id / org_id / site_id / created_at / created_by / updated_at / deleted_at`。

关键字段与取值域：

| 字段 | 取值域 | 说明 |
| --- | --- | --- |
| `code` | `^[a-z][a-z0-9_]*\.[a-z0-9_.]+$`，如 `network.active_companies` | 指标的业务主键（跨版本不变） |
| `version` | 整数 ≥ 1，同 code 内递增 | 与 code 组成 `UNIQUE (code, version)` |
| `status` | `draft` / `active` / `retired` | `active` 由部分唯一索引约束为每 code 至多一条 |
| `layer` | 网络规模 / 网络质量 / 流动性 / 成交与履约 / 留存与扩展 / 组织效率 / Agent / 财务 / 运营执行 | 九值，写入时校验 |
| `grain` | day / week / month / quarter | 需求原文写「日/周/月/季」，存英文枚举便于计算 |
| `unit` | 个 / % / 天 / 分 | 需求原文四值 |
| `calc_ref` | 已注册函数名（`sum_scan` / `count_sites` / `avg_site_value` …） | 白名单，禁止 SQL |
| `filters` | JSONB，如 `{"exclude_test_accounts": true, "exclude_deleted": true}` | 口径自带的过滤约定 |
| `change_note` | 非空文本 | 已有 code 生成新版本时必填 |

`metric_fact` 存按日的事实观测，键 `(code, metric_version, site_id, as_of)`：事实与产生它的
口径版本绑定，因此「换版本换数字」在数据层就可验证。`metric_audit_log` 是默认审计桩的落点。

## 2. 版本化语义

```
create_draft(code 不存在)   -> INSERT version=1, status=draft
create_draft(code 已存在)   -> INSERT version=max(version)+1, status=draft   （change_note 必填）
update_code(最新是 draft)   -> 原地改该 draft，不升版本
update_code(最新是 active)  -> 不碰旧行，INSERT 新 draft（version+1）
update_code(最新是 retired) -> 同上
publish(code, version)      -> 事务内：旧 active -> retired；目标 -> active
retire(code, version)       -> 目标 -> retired
```

发布用两条 `UPDATE` 而不是 ORM 改属性，是为了让「先 Retire 再 Activate」在**同一条语句序**里
完成，避免部分唯一索引在同一事务中看到两行 active。若并发发布，`UNIQUE(code, version)` 与
`uq_..._active` 会给出 `IntegrityError`，服务层转成 `ACTIVE_VERSION_CONFLICT`。

## 3. 面板公共层

`metric(code, version=None)`：取指定版本，否则取 active，否则取最新（`stale=true`）；返回前校验
`calc_ref` 仍在注册表里（防止删函数后静默算错）。

信封固定六键：`panel / filters / data_as_of / metrics / series / generated_at`，其中 `metrics[*]`
必有 `code` 与 `version`，`series[*]` 也带 `code` 与 `version`。

缓存键 `dash:{code}:{version}:{filters_hash}`，`filters_hash` 同时哈希筛选条件与调用者数据范围
（`scope`）——否则会所 A 与集团的口径结果会互相污染。TTL 600 秒。

`require_dash_scope` 给出三种结果：集团管理层/平台管理员 → `group`；会所负责人/运营主管 →
`site:{id}`；其余角色（含运营专员）→ 403 `DASH_SCOPE_FORBIDDEN`。未认证先 401。查询范围由
`scope.as_filter()` 强制注入，URL 上的 `site_id` 只对集团角色生效，site 角色传了也只会被回显。

## 4. 依赖桩

- S2-IAM：`app/deps/identity.py` 只产出 `Principal(id, role, org_id, site_id)`；换真实 IAM 只改
  这一个函数。
- S2-AUDIT：`AuditSink` 协议 + 数据库默认实现；测试注入记录型桩，断言 `metric.created` /
  `metric.published` / `metric.retired` / `metric.version_forked` 等动作均被记录。
