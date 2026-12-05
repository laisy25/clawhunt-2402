# 威胁模型：ops 模块「技术上无法外发」

| # | 绕过面 | 攻击/误用写法 | 拦截层 | 对应用例 |
|---|---|---|---|---|
| 1 | 直接 SMTP | `import smtplib` | AST 静态检查 | `test_import_smtplib_fails_ci_with_file_and_line` |
| 2 | 邮件/短信/IM/公众号 SDK | `import twilio`、`wechatpy`、`jpush` | AST 静态检查（31 个模块） | `test_forbidden_channel_sdks_each_fail` |
| 3 | 动态导入 | `__import__("smtplib")`、`importlib.import_module("twilio.rest")` | AST 调用点 + 常量字符串 | `test_dynamic_import_of_smtplib_detected` |
| 4 | 字符串执行 | `exec("import smtplib")` | AST exec 常量扫描 | `test_exec_string_import_detected` |
| 5 | 业务代码直连 HTTP | `import requests` 在 `summaries.py` | 文件级白名单（只放行两个客户端） | `test_direct_http_in_business_module_fails` |
| 6 | 发送类 API | `POST /api/ops/send` | 路由检查（含 include 前缀与 Mount） | `test_added_send_route_fails_unit_test` |
| 7 | 运行时换主机 | 用环境变量外的 URL 请求外网 | 白名单传输层（默认拒绝） | `test_unknown_host_blocked_and_audited` |
| 8 | lookalike 域名 | `gateway.internal.evil.com` | 精确主机匹配 | `test_subdomain_lookalike_is_blocked` |
| 9 | 大小写/尾点绕过 | `GATEWAY.Internal.` | 主机规范化 | `test_allowlisted_host_is_case_and_trailing_dot_tolerant` |
| 10 | 重定向跳板 | 白名单主机 302 到外网 | `follow_redirects=False` + `redirect_not_allowed` | `test_redirect_is_blocked_and_audited` |
| 11 | DNS 劫持 | 内网域名解析到公网 IP | 默认开启的私网校验 | `test_public_ip_blocked_by_default` |
| 12 | 非 http 方案 | `ftp://gateway.internal` | 方案白名单 | `test_scheme_not_allowed` |
| 13 | 恶意文件名 | `gateway_client_v2.py`、`transport.py` 里放 httpx | 只放行两个确切文件名 | `test_http_client_in_other_client_like_name_still_fails`、`test_transport_file_is_not_an_extra_exception` |
| 14 | 语法无法解析 | 动态拼源码 | 解析失败即失败（fail-closed） | `test_syntax_error_fails_closed` |
| 15 | 漏扫目录 | 把 ops 移到别处 | `--root` 不存在直接 exit 2 | `test_missing_ops_package_returns_2` |

## 残留风险（需要流程兜住，不在本单技术范围）

1. **运行时 Python 反射**：`getattr(__builtins__, "imp" + "ort")` 这类刻意混淆可以绕过 AST。
   CI 检查的是「正常开发不会写、写了就过不了」的形态；真正恶意代码需要代码评审。
2. **依赖树间接引入**：第三方包内部可能有发信能力，本单通过依赖白名单（仅
   fastapi/httpx/pydantic/pytest）与 CI 里不做 `pip install .[all]` 来控制。
3. **白名单主机的服务端行为**：网关/复核队列自身若提供「转发到外部」的接口，
   属于下游工单的责任；本单保证 ops 侧只调用这两个主机。
4. **审计日志完整性**：本地追加写 + fsync 防丢，但未做哈希链/远端同步；
   生产建议把 `var/audit` 挂到只追加的日志卷或定期转 OSS WORM。
