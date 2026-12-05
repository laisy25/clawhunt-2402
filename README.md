# 运营辅助「无外发守卫」（S5-OPS-007）

会员空间平台运营辅助模块（方案、文案、会后总结）的技术性外发禁令：**ops 包在技术上无法直接对外发送内容**——静态检查在 CI 阶段拦住发信/短信/IM/公众号 SDK，路由检查拦住发送类 API，运行时白名单传输层拦住任何出站请求，生成内容只能进入复核队列，由人工在各渠道自行发布。

本仓库只交付本工单范围，依赖其它工单的接口一律用接口桩（见「对接点」）。

## 快速开始

```bash
python -m pip install -r requirements.txt
python tools/check_ops_no_send.py      # ① 静态检查：ops 包无外发依赖
python tools/check_ops_routes.py       # ② 路由检查：/api/ops 无发送动词
python -m pytest                       # ③ 单元测试（83 passed）
```

一键复跑三条（Linux/macOS 与 Windows 均可用）：

```bash
python tools/check_ops_no_send.py && python tools/check_ops_routes.py && python -m pytest
```

起服务（可选，接口本身不发送任何东西）：

```bash
export OPS_GATEWAY_BASE_URL=http://gateway.internal:8080
export OPS_REVIEW_QUEUE_BASE_URL=http://review-queue.internal:8090
export OPS_SECURITY_AUDIT_LOG=var/audit/ops-security.jsonl
uvicorn app.main:app --port 8000
```

## 目录

```
app/core/no_send_rules.py      禁依赖规则表（31 个模块、5 类渠道）+ 前缀匹配
app/core/outbound.py           白名单传输层：Allowlist / OutboundGuard / OutboundBlocked / 审计日志
app/core/route_guard.py        路由检查核心：/api/ops 路径不得含 send/publish/push/broadcast
app/ops/router.py              ops 接口：只生成、只入复核队列
app/ops/gateway_client.py      唯一允许出站的模型网关客户端（httpx 在此文件内被允许）
app/ops/review_queue_client.py 唯一允许出站的复核队列客户端
app/ops/summaries.py           摘要模板、待办抽取、草稿状态
tools/check_ops_no_send.py     CI 静态检查（AST）
tools/check_ops_routes.py      CI 路由检查
tools/dump_rule_table.py       导出 docs/rule-table.md（--check 防文档漂移）
tests/                         83 个用例，含故意违规夹具
evidence/                      每次实跑的输出与 CI 运行记录
docs/threat-model.md           15 类绕过面与残留风险
docs/rule-table.md             31 个禁止模块的完整快照
```

## 三条验收怎么复现

### ① 测试分支 import smtplib → CI 检查失败

等价最小复现（`tests/fixtures/bad_import_app.py` 就是「测试分支里加的那一行」）：

```bash
python tools/check_ops_no_send.py --root tests/fixtures; echo "exit=$?"
# FAIL bad_import_app.py:7:7  import smtplib  [email]  SMTP 发信：ops 不得直接投递邮件…
# 违规 2 处 · CI 失败（exit 1）
```

真实流水线里，`demo/ci-fail-smtplib` 分支只加了一个 `import smtplib`，GitHub Actions
的 `静态检查 · ops 包无外发依赖` 步骤随即失败：

- 通过（main）：https://github.com/laisy25/clawhunt-2402/actions/runs/47537599998
- 失败（demo 分支）：https://github.com/laisy25/clawhunt-2402/actions/runs/47536796967

日志摘录见 `evidence/ci-failure-log.txt`，运行对照见 `evidence/github-actions.md`。

### ② 新增 `/api/ops/send` → 路由检查失败

```bash
python -m pytest tests/test_route_guard.py::test_added_send_route_fails_unit_test
# 1 passed：构造 /api/ops/send 后 find_forbidden_ops_routes 返回 1 条违规

python tools/check_ops_routes.py --app-file tests/fixtures/bad_routes_app.py:app; echo "exit=$?"
# FAIL /api/ops/send [POST] 命中禁用动词 /send → exit=1
```

检查器兼容 FastAPI 0.141 的 `_IncludedRouter`（被 include 的路由挂在
`original_router` 上）与 `starlette.Mount` 前缀拼接，不是只看顶层路由表。

检查器按 `/`、`-`、`_`、`.` 把路径切成词后逐词比对禁用动词：`/api/ops/send`、
`/api/ops/wechat-push`、`/api/ops/summary/send-now` 命中，`/api/ops/resend`
这类只是含子串的路径不误杀。只查 ops 前缀。

### ③ 白名单外主机 → OutboundBlocked + 审计日志

```bash
python -m pytest tests/test_outbound_whitelist.py -k blocked -v
```

关键断言：抛 `OutboundBlocked(host=..., client=..., rule="host_not_allowlisted")`；
内层传输层一次都没被调用（拦截发生在出网之前）；审计 JSONL 含
`event/client/method/host/url/rule/allowed_hosts/pid/ts`。

## 出站白名单说明

| 环境变量 | 作用 | 缺省行为 |
|---|---|---|
| `OPS_GATEWAY_BASE_URL` | 模型网关内部地址，其主机进入白名单 | 不配 → 白名单少一个主机 |
| `OPS_REVIEW_QUEUE_BASE_URL` | 复核队列内部地址，其主机进入白名单 | 不配 → 白名单少一个主机 |
| `OPS_SECURITY_AUDIT_LOG` | 审计 JSONL 路径 | `var/audit/ops-security.jsonl` |
| `OPS_OUTBOUND_ALLOW_PUBLIC_IP` | `1` 时关闭私网校验（灰度环境用） | 不设 = 默认开启私网校验 |

白名单严格等于上面两个客户端主机，没有第三个「再加一个主机」的开关。白名单主机必须解析到私有地址，
解析失败或解析到公网一律按 `dns_unresolved` / `non_private_ip` 拦下；只有显式
`OPS_OUTBOUND_ALLOW_PUBLIC_IP=1` 才关闭该校验。

一个都不配 → 白名单为空 → **任何出站请求都被拦**（默认拒绝）。主机匹配是精确匹配：
`gateway.internal.evil.com` 不会因为包含 `gateway.internal` 而放行。
匹配前统一小写、去尾部点、去 userinfo；`ftp://` 之类非 http(s) 方案直接拒绝；
`follow_redirects=False`，白名单主机的 302 也会被拦成 `redirect_not_allowed`。

审计日志只记 `scheme://host[:port]/path`：查询串、fragment、userinfo 与请求体一律不落盘。

## CI 配置

`.github/workflows/ops-no-send.yml` 四步串行：静态检查 → 路由检查 → `python -m pytest`
→ 规则表文档漂移校验（`tools/dump_rule_table.py --check`）。
任一失败即流水线失败；没有任何 `continue-on-error` 或 `--exit-zero` 的口子。

## 对接点（依赖其它工单，先用桩）

| 依赖 | 位置 | 桩/约定 |
|---|---|---|
| 模型网关 `/v1/ops/summarize` | `app/ops/gateway_client.py` | 只读环境变量的 base URL；未配置抛 `GatewayNotConfigured` |
| 复核队列 `/v1/review-queue/items` | `app/ops/review_queue_client.py` | `POST` 入队返回 `item_id`；队列不可用时接口返回 503，不降级为直发 |
| 队列列表 | `GET /api/ops/review-queue` | 占位，返回空列表与对接地址，后续工单替换 |
| 组织/站点/操作人 | 请求体 `org_id`/`site_id`/`created_by` | 由网关鉴权上下文注入，本单只透传 |

## 安全边界（本单不做）

- 不实现人工复核界面与发布动作（后续工单）。
- 不做邮件/短信/公众号的具体投递；本单的目标恰恰是让这些能力在 ops 包内不可达。
- 不引入任何向境外发送数据的第三方 SDK（依赖清单只有 fastapi/httpx/pydantic/pytest）。
- 数据只用虚构测试数据，仓库内不含客户名称与真实个人信息。

## 修改边界（交付后 7 天）

- 免费同步：规则表增删模块、白名单环境变量调整、路由禁用动词调整；累计不超过 4 工时。
- 超出 4 小时的部分：新增渠道 SDK 每 5 个 0.2 人日，新增出站客户端文件每 2 个 0.3 人日，按同单价结算。
- 不含人工复核界面、发布动作与真正的邮件/短信/公众号投递（后续工单）；本单目标正是让这些能力在 ops 包内不可达。

## 证据

`evidence/tests.txt`（pytest 末行）、`evidence/static-check-*.txt`、
`evidence/route-check-*.txt`、`evidence/ci-failure-log.txt`、`evidence/github-actions.md`
（流水线运行链接）、`evidence/tree.txt`。
