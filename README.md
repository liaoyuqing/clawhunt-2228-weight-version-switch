# Calibration Weight Version Switch

会员空间平台健康分权重版本的完整生命周期接口：从校准运行记录生成候选版本、影子运行、提交审批、审批生效，以及一键回滚。服务属于后台运营域，所有写操作带审计与站内通知。

- 服务前缀：`/api/admin/calibration/weight-versions`
- 技术栈：Python 3.11 / FastAPI / SQLAlchemy 2 / Alembic / PostgreSQL 16（测试与本地验证使用 SQLite 文件库）
- 数据：仅使用虚构数据（`org-demo`、`site-east`、`user-ops-01`、`user-mm-01`），不含任何真实客户信息

## 1. 目录结构

```text
app/
  main.py            应用工厂、/healthz
  config.py          CAL_ 前缀环境变量配置
  db.py              引擎、会话、Base
  models.py          calibration_run / weight_version / audit_log / notification / health_recalc_job / iam_mock_user
  schemas.py         请求与响应模型
  errors.py          Problem+JSON 错误封套
  clock.py           统一时钟接缝（测试可冻结时间）
  iam.py             S2-IAM 适配层（权限、身份、会员经理目录）
  audit.py           S2-AUDIT 适配层（同事务审计写入）
  notify.py          站内通知适配层
  deps.py            网关身份头解析与权限依赖
  api/weight_versions.py
  services/
    weights.py       权重约束校验
    state_machine.py 生命周期状态机
    version_service.py 业务编排（创建、影子、提交、审批、生效、回滚）
    recalc.py        当日健康分重算任务入队
alembic/             初始迁移（可 downgrade）
scripts/
  seed.py            幂等种子数据
  ac_evidence.py     AC1-AC4 端到端证据脚本
docs/checks/         真实运行证据
tests/               pytest 用例
```

## 2. 本地运行（SQLite）

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
export CAL_DATABASE_URL="sqlite+pysqlite:///./calibration.db"
alembic upgrade head
python scripts/seed.py
uvicorn app.main:app --port 8000
```

Windows PowerShell 下激活虚拟环境用 `.venv\Scripts\Activate.ps1`，设置变量用 `$env:CAL_DATABASE_URL = "sqlite+pysqlite:///./calibration.db"`。未设置时默认值即该 SQLite 文件。

## 3. 测试

```bash
python -m pytest -v --no-header
```

最近一次干净环境实测：**63 passed，31.52s**（见 `docs/checks/pytest.log`，69 行）。同样的 63 条用例在删库重来脚本里再跑一次为 **63 passed，19.92s**（见 `docs/checks/clean-run.log`，52 行）；两次都是同一个数据库结构、同一套装依赖，耗时差异来自机器负载，不影响用例数。

测试覆盖：AC1-AC4 各独立文件；权重约束边界；状态机单元测试；HTTP 契约（路由表、Problem+JSON、分页结构、鉴权）；Alembic 升降级。

## 4. PostgreSQL 16

服务端不需要改动代码，只把 `CAL_DATABASE_URL` 指向 PG16 即可，驱动为 psycopg 3。URL 不携带口令，口令由 libpq 标准环境变量 `PGPASSWORD` 提供（值从部署环境的密钥管理中注入，不写入仓库）：

```bash
export CAL_DATABASE_URL="postgresql+psycopg://calapp@pg16-calibration.internal:5432/calibration"
export PGPASSWORD="$(cat /run/secrets/calibration_db_password)"
alembic upgrade head
alembic current
python scripts/seed.py
python -m pytest -q
```

验证要点：

1. `alembic current` 输出 `0001_initial (head)`；
2. `select count(*) from alembic_version;` 为 1；
3. 业务表均带 `id / org_id / site_id / created_at / created_by / updated_at / deleted_at`；
4. `alembic downgrade base` 可回退，`alembic upgrade head` 可重建（迁移测试同样覆盖该路径）。

## 5. 接口

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| POST | `/` | calibration.version.write | 从已完成校准运行创建候选版本，权重可微调 |
| GET | `/` | calibration.version.read | 分页列表，可按 status 过滤 |
| GET | `/active` | calibration.version.read | 当前生效权重 |
| GET | `/audit-logs` | calibration.version.read | 审计流水，可按 version_id 过滤，默认新到旧 |
| GET | `/recalc-jobs` | calibration.version.read | 健康分重算任务 |
| GET | `/{id}` | calibration.version.read | 版本详情 |
| POST | `/{id}/start-shadow` | calibration.version.write | 进入影子运行 |
| POST | `/{id}/submit` | calibration.version.write | 提交审批：影子满 14 天且附对比报告，否则 409 |
| POST | `/{id}/approve` | calibration.version.approve | 审批通过，提交人本人 403 |
| POST | `/{id}/reject` | calibration.version.approve | 驳回并记录原因，提交人本人 403 |
| POST | `/{id}/activate` | calibration.version.write | 按 effective_at 生效，未来时间转为 scheduled |
| POST | `/{id}/rollback` | calibration.version.write | 回到上一个 retired 版本，生成新 active 记录 |
| GET | `/{id}/audit-logs` | calibration.version.read | 单版本审计流水 |
| GET | `/{id}/notifications` | calibration.version.read | 该版本触发的站内通知 |

权重约束：health 五项（activity / contribution / compliance / growth / collaboration）合计 100，每项 5..50；match 五项（resource / demand / industry / region / capability）合计 1，每项不超过 0.5。违反返回 422 `weights_invalid`，`context.violations` 给出字段级原因。

错误统一为 Problem+JSON：`type` 由 `urn:calibration:problem:` 前缀加上错误码拼成（例如 `weights_invalid` 对应 `urn:calibration:problem:weights_invalid`），并附 `title / status / code / detail`，必要时带 `context`。

## 6. 状态机

```text
candidate -> shadow -> submitted -> approved -> active -> retired
                          |-> rejected
approved -> scheduled -> active      （effective_at 在未来时走这条支路）
rollback: active -> retired，同时新建一条 active 记录，rollback_of 指向被回滚版本
```

非法流转返回 409 `invalid_transition`，并在 `context.allowed` 列出当前状态可去的目标。未来时间的生效通过 `apply_due_activations` 推进，调度器每分钟调用一次即可，HTTP 层不额外暴露内部端点。

## 7. 验收标准对应

| AC | 要求 | 用例 | 关键断言 |
| --- | --- | --- | --- |
| AC1 | 影子未满 14 天 submit 返回 409 | `tests/test_ac1_shadow_window.py` | `status_code == 409`，`code == "shadow_window_not_met"`，`days_elapsed == 13.0` |
| AC2 | 提交人审批自己提交的版本返回 403 | `tests/test_ac2_self_approval.py` | `status_code == 403`，`code == "self_approval_forbidden"`，换人审批通过 |
| AC3 | 回滚后生效权重为上一版本，且当日重算被触发 | `tests/test_ac3_rollback_active.py` | `get_active_weights` 返回版本 1 的权重，`health_recalc_job.reason == "weight_version.rollback"` |
| AC4 | 生效与回滚各写一条审计日志 | `tests/test_ac4_audit_log.py` | 两类 action 各出现 1 次，`source == "s2-audit-mock"` |

## 8. 证据清单（docs/checks）

| 文件 | 行数 | 内容 |
| --- | --- | --- |
| `pytest.log` | 69 | 干净 venv 全量 pytest，63 passed，31.52s |
| `clean-run.log` | 52 | 建 venv、装依赖、删库、迁移、种子幂等、降级重建、再跑测试（63 passed，19.92s） |
| `migration.log` | 27 | alembic heads / upgrade / current / downgrade / upgrade |
| `selfcheck-output.log` | 11 | `python docs/checks/selfcheck.py` 的确定性离线自检输出：13 天/14 天两处 submit、自审 403、scheduled 与 apply_due_activations 推进、rollback 后权重与审计、重算任务副作用，末行 all deterministic checks passed |
| `ac-evidence.log` | 21 | AC1-AC4 端到端请求与响应 |

`ac-evidence.log` 由 `python scripts/ac_evidence.py` 生成，逐条打印状态码与关键字段，末尾输出 `RESULT: all acceptance checks passed (AC1, AC2, AC3, AC4)`，退出码 0。

## 9. 对接点

| 依赖 | 现状 | 替换位置 |
| --- | --- | --- |
| S2-IAM | 网关可信头 X-Actor-Id / X-Org-Id / X-Site-Id / X-Actor-Roles / X-Actor-Permissions 描述调用者；会员经理目录读本地 `iam_mock_user` 表 | `app/iam.py` 的 `principal_from_headers` 与 `member_managers` 两个函数 |
| S2-AUDIT | 审计条目与业务变更写在同一个数据库事务里，`audit_log` 行同时充当发件箱 | `app/audit.py` 的 `record` 函数，改为调用审计服务后保持相同 payload |
| 站内通知 | 写 `notification` 表，channel 固定 `inbox`，状态 `queued` | `app/notify.py` 的 `notify_member_managers` |
| 健康分重算 | 只入队 `health_recalc_job`，不实现打分 | `app/services/recalc.py` 的 `trigger_daily_recalc` |

权限字符串沿用平台约定：`calibration.version.read` / `calibration.version.write` / `calibration.version.approve`。

## 10. 配置

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `CAL_DATABASE_URL` | `sqlite+pysqlite:///./calibration.db` | 数据库连接串 |
| `CAL_APP_ENV` | `dev` | 运行环境标记 |
| `CAL_SHADOW_DAYS_REQUIRED` | `14` | 影子运行最短天数 |
| `CAL_AUDIT_SINK` | `s2-audit-mock` | 审计落地标识 |
| `CAL_NOTIFICATION_CHANNEL` | `inbox` | 通知渠道 |
| `CAL_DEFAULT_PAGE_SIZE` / `CAL_MAX_PAGE_SIZE` | `20` / `100` | 分页 |

## 11. 边界与说明

- 打分引擎不在本单范围：生效与回滚只负责把当日重算任务入队，`health_recalc_job` 供下游消费。
- 回滚不修改历史记录：被回滚版本置 retired，上一版本权重复制到一条新的 active 记录，`rollback_of` 保留链路。
- 审计与通知随业务事务提交，事务回滚不会留下孤立记录。
- 软删除字段已建好，本单接口不提供删除入口，避免误删历史版本。
