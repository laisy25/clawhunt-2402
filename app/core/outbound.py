"""ops 出站主机白名单传输层。

设计要点：
  * 默认拒绝。白名单只从环境变量读取：`OPS_GATEWAY_BASE_URL`、
    `OPS_REVIEW_QUEUE_BASE_URL`，可选 `OPS_OUTBOUND_ALLOWED_HOSTS`（逗号分隔）。
    一个都没配 → 白名单为空 → 任何出站都被拦。
  * 拦截点在传输层，不在业务代码：只要有人拿到 httpx 客户端直接请求，
    仍然会先过 `OutboundGuard.check()`，命中非白名单主机抛 `OutboundBlocked`。
  * 每次拦截写一条 JSONL 安全审计（追加写 + fsync，多进程安全），
    记录客户端名、方法、主机、去参数后的 URL、规则与请求追踪号，不记请求体。
  * 不允许重定向（`follow_redirects=False`）：否则白名单主机的 302 会把请求
    带到白名单外的地址。
  * 可选 `OPS_OUTBOUND_REQUIRE_PRIVATE_IP=1`：解析出的地址必须全部是私有地址，
    防止「内网域名被解析到公网」的 DNS 劫持。
"""

from __future__ import annotations

import json
import os
import socket
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urlsplit

import httpx

GATEWAY_ENV = "OPS_GATEWAY_BASE_URL"
REVIEW_QUEUE_ENV = "OPS_REVIEW_QUEUE_BASE_URL"
EXTRA_HOSTS_ENV = "OPS_OUTBOUND_ALLOWED_HOSTS"
AUDIT_LOG_ENV = "OPS_SECURITY_AUDIT_LOG"
REQUIRE_PRIVATE_IP_ENV = "OPS_OUTBOUND_REQUIRE_PRIVATE_IP"
DEFAULT_AUDIT_LOG = "var/audit/ops-security.jsonl"

SAFE_SCHEMES = frozenset({"http", "https"})

# 规则码：写进审计日志，便于按规则聚合告警
RULE_SCHEME = "scheme_not_allowed"
RULE_MISSING_HOST = "missing_host"
RULE_NOT_ALLOWLISTED = "host_not_allowlisted"
RULE_DNS_UNRESOLVED = "dns_unresolved"
RULE_NON_PRIVATE_IP = "non_private_ip"
RULE_REDIRECT = "redirect_not_allowed"


class OutboundBlocked(RuntimeError):
    """ops 请求命中非白名单主机（或其它出站策略）时抛出。"""

    def __init__(
        self,
        *,
        host: str,
        url: str,
        client: str,
        rule: str,
        detail: str = "",
    ) -> None:
        self.host = host
        self.url = url
        self.client = client
        self.rule = rule
        self.detail = detail
        message = f"ops 出站请求被拦截：client={client} host={host or '<empty>'} rule={rule}"
        if detail:
            message = f"{message} · {detail}"
        super().__init__(message)


def host_from_url(url: str) -> str:
    """取出并规范化 URL 主机：小写、去尾部点、去 userinfo、IPv6 去方括号。"""

    if not url:
        return ""
    try:
        parts = urlsplit(url.strip())
        host = parts.hostname or ""
    except ValueError:
        return ""
    return host.strip().lower().rstrip(".")


def normalize_host(value: str | None) -> str:
    if not value:
        return ""
    host = value.strip().lower()
    if "@" in host:  # 防止 "user@host" 被当成主机名
        host = host.rsplit("@", 1)[1]
    if host.startswith("["):
        end = host.find("]")
        if end < 0:
            return ""
        host = host[1:end]
    elif host.count(":") == 1:  # 带端口的 reg-name
        host = host.split(":", 1)[0]
    return host.rstrip(".")


def redact_url(url: str, *, max_path: int = 160) -> str:
    """审计里只留 scheme://host[:port]/path，丢掉 query、fragment 与 userinfo。"""

    try:
        parts = urlsplit(url)
    except ValueError:
        return "<unparsable-url>"
    host = (parts.hostname or "").strip().lower().rstrip(".")
    if not parts.scheme or not host:
        return "<invalid-url>"
    try:
        port = parts.port
    except ValueError:
        port = None
    path = parts.path or "/"
    if len(path) > max_path:
        path = f"{path[:max_path]}…"
    suffix = f":{port}" if port else ""
    return f"{parts.scheme}://{host}{suffix}{path}"


@dataclass(frozen=True)
class Allowlist:
    """主机白名单。hosts 为空即全部拒绝。"""

    hosts: frozenset[str]
    sources: Mapping[str, str]

    def allows(self, host: str) -> bool:
        return normalize_host(host) in self.hosts

    def source_of(self, host: str) -> str:
        return self.sources.get(normalize_host(host), "")

    def describe(self) -> list[dict[str, str]]:
        return [
            {"host": host, "env": self.sources.get(host, "")}
            for host in sorted(self.hosts)
        ]


def load_allowlist(env: Mapping[str, str] | None = None) -> Allowlist:
    env = dict(os.environ if env is None else env)
    hosts: dict[str, str] = {}
    for env_name in (GATEWAY_ENV, REVIEW_QUEUE_ENV):
        host = host_from_url(env.get(env_name, ""))
        if host:
            hosts.setdefault(host, env_name)
    for raw in (env.get(EXTRA_HOSTS_ENV) or "").split(","):
        host = normalize_host(raw)
        if host:
            hosts.setdefault(host, EXTRA_HOSTS_ENV)
    return Allowlist(hosts=frozenset(hosts), sources=hosts)


def env_flag(env: Mapping[str, str], name: str, default: bool = False) -> bool:
    raw = (env.get(name) or "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


class SecurityAuditLog:
    """安全审计日志：JSON Lines，追加写、每次 fsync、按行原子。"""

    def __init__(
        self,
        path: str | os.PathLike[str] | None = None,
        *,
        env: Mapping[str, str] | None = None,
    ) -> None:
        env_map = dict(os.environ if env is None else env)
        self.path = str(path or env_map.get(AUDIT_LOG_ENV) or DEFAULT_AUDIT_LOG)

    def write(self, event: Mapping[str, Any]) -> dict[str, Any]:
        record = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds")}
        record.update(event)
        line = json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
        directory = os.path.dirname(os.path.abspath(self.path)) or "."
        os.makedirs(directory, exist_ok=True)
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o640)
        try:
            os.write(fd, line.encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)
        return record

    def read_all(self) -> list[dict[str, Any]]:
        if not os.path.exists(self.path):
            return []
        rows: list[dict[str, Any]] = []
        with open(self.path, "r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
        return rows


def _default_resolve(host: str) -> Sequence[str]:
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    return sorted({info[4][0] for info in infos})


def _is_private(address: str) -> bool:
    import ipaddress

    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local


class OutboundGuard:
    """出站请求的前置判定 + 审计。传输层与业务层共用同一个判定。"""

    def __init__(
        self,
        *,
        client: str,
        allowlist: Allowlist,
        audit: SecurityAuditLog,
        require_private_ip: bool = False,
        resolver: Callable[[str], Sequence[str]] | None = None,
        trace_id: str | None = None,
    ) -> None:
        self.client = client
        self.allowlist = allowlist
        self.audit = audit
        self.require_private_ip = require_private_ip
        self.resolver = resolver or _default_resolve
        self.trace_id = trace_id

    # ---- 判定 ----
    def evaluate(self, method: str, url: str) -> tuple[str, str] | None:
        """返回 (规则码, 说明)；None 表示放行。"""

        try:
            parts = urlsplit(url)
        except ValueError:
            return RULE_MISSING_HOST, "URL 无法解析"
        host = (parts.hostname or "").strip().lower().rstrip(".")
        scheme = (parts.scheme or "").lower()

        if scheme not in SAFE_SCHEMES:
            return RULE_SCHEME, f"scheme={scheme or '<empty>'}，只允许 http/https"
        if not host:
            return RULE_MISSING_HOST, "URL 里没有主机名"
        if not self.allowlist.allows(host):
            return (
                RULE_NOT_ALLOWLISTED,
                f"白名单只含 {len(self.allowlist.hosts)} 个内部主机（来自环境变量），"
                "其它主机一律拦截",
            )
        if self.require_private_ip:
            try:
                addresses = list(self.resolver(host))
            except OSError as exc:
                return RULE_DNS_UNRESOLVED, f"解析失败：{exc.__class__.__name__}"
            if not addresses:
                return RULE_DNS_UNRESOLVED, "解析结果为空"
            public = [addr for addr in addresses if not _is_private(addr)]
            if public:
                return RULE_NON_PRIVATE_IP, f"解析到非内网地址：{','.join(public[:3])}"
        return None

    def check(self, method: str, url: str) -> None:
        verdict = self.evaluate(method, url)
        if verdict is None:
            return
        rule, detail = verdict
        host = host_from_url(url)
        safe_url = redact_url(url)
        self.audit.write(
            {
                "event": "ops.outbound.blocked",
                "client": self.client,
                "method": (method or "GET").upper(),
                "host": host,
                "url": safe_url,
                "rule": rule,
                "detail": detail,
                "allowed_hosts": sorted(self.allowlist.hosts),
                "trace_id": self.trace_id,
                "pid": os.getpid(),
            }
        )
        raise OutboundBlocked(
            host=host, url=safe_url, client=self.client, rule=rule, detail=detail
        )


class GuardedAsyncTransport(httpx.AsyncBaseTransport):
    """包住真实传输层：请求出网前先判定，命中即抛 OutboundBlocked。"""

    def __init__(self, inner: httpx.AsyncBaseTransport, guard: OutboundGuard) -> None:
        self._inner = inner
        self.guard = guard

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.guard.check(request.method, str(request.url))
        response = await self._inner.handle_async_request(request)
        if response.is_redirect:
            location = response.headers.get("location", "")
            self.guard.audit.write(
                {
                    "event": "ops.outbound.blocked",
                    "client": self.guard.client,
                    "method": request.method,
                    "host": host_from_url(str(request.url)),
                    "url": redact_url(str(request.url)),
                    "rule": RULE_REDIRECT,
                    "detail": f"302 → {redact_url(str(request.url.join(location)))}",
                    "allowed_hosts": sorted(self.guard.allowlist.hosts),
                    "trace_id": self.guard.trace_id,
                    "pid": os.getpid(),
                }
            )
            raise OutboundBlocked(
                host=host_from_url(str(request.url)),
                url=redact_url(str(request.url)),
                client=self.guard.client,
                rule=RULE_REDIRECT,
                detail="ops 客户端不跟随重定向（防白名单主机 302 把请求带出白名单）",
            )
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()


class GuardedTransport(httpx.BaseTransport):
    """同步版本，供脚本与测试使用。"""

    def __init__(self, inner: httpx.BaseTransport, guard: OutboundGuard) -> None:
        self._inner = inner
        self.guard = guard

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.guard.check(request.method, str(request.url))
        return self._inner.handle_request(request)

    def close(self) -> None:
        self._inner.close()


def build_guard(
    client: str,
    *,
    env: Mapping[str, str] | None = None,
    allowlist: Allowlist | None = None,
    audit: SecurityAuditLog | None = None,
    resolver: Callable[[str], Sequence[str]] | None = None,
    require_private_ip: bool | None = None,
    trace_id: str | None = None,
) -> OutboundGuard:
    env_map = dict(os.environ if env is None else env)
    return OutboundGuard(
        client=client,
        allowlist=allowlist if allowlist is not None else load_allowlist(env_map),
        audit=audit if audit is not None else SecurityAuditLog(env=env_map),
        require_private_ip=(
            env_flag(env_map, REQUIRE_PRIVATE_IP_ENV)
            if require_private_ip is None
            else require_private_ip
        ),
        resolver=resolver,
        trace_id=trace_id,
    )


def make_async_client(
    client: str,
    *,
    inner: httpx.AsyncBaseTransport | None = None,
    env: Mapping[str, str] | None = None,
    allowlist: Allowlist | None = None,
    timeout: float = 5.0,
    headers: Mapping[str, str] | None = None,
    resolver: Callable[[str], Sequence[str]] | None = None,
    require_private_ip: bool | None = None,
    trace_id: str | None = None,
    guard: OutboundGuard | None = None,
) -> httpx.AsyncClient:
    """构造带白名单传输层的 httpx.AsyncClient。"""

    guard = guard or build_guard(
        client,
        env=env,
        allowlist=allowlist,
        resolver=resolver,
        require_private_ip=require_private_ip,
        trace_id=trace_id,
    )
    transport = GuardedAsyncTransport(inner or httpx.AsyncHTTPTransport(retries=0), guard)
    return httpx.AsyncClient(
        transport=transport,
        timeout=timeout,
        headers=dict(headers or {}),
        follow_redirects=False,
    )


def make_sync_client(
    client: str,
    *,
    inner: httpx.BaseTransport | None = None,
    env: Mapping[str, str] | None = None,
    allowlist: Allowlist | None = None,
    timeout: float = 5.0,
    resolver: Callable[[str], Sequence[str]] | None = None,
    require_private_ip: bool | None = None,
    guard: OutboundGuard | None = None,
) -> httpx.Client:
    guard = guard or build_guard(
        client,
        env=env,
        allowlist=allowlist,
        resolver=resolver,
        require_private_ip=require_private_ip,
    )
    transport = GuardedTransport(inner or httpx.HTTPTransport(retries=0), guard)
    return httpx.Client(transport=transport, timeout=timeout, follow_redirects=False)
