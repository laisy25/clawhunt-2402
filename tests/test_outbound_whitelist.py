"""验收 ③：ops 客户端请求白名单外主机 → OutboundBlocked + 审计日志。

覆盖：白名单只来自环境变量、放行命中、拦截未命中、不落到真实传输层、
审计字段与脱敏、大小写/尾点归并、子域欺骗、非 http(s)、私网地址校验、
重定向拦截、同步客户端、两个业务客户端、默认拒绝。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from app.core.outbound import (
    RULE_DNS_UNRESOLVED,
    RULE_NON_PRIVATE_IP,
    RULE_NOT_ALLOWLISTED,
    RULE_REDIRECT,
    RULE_SCHEME,
    Allowlist,
    OutboundBlocked,
    OutboundGuard,
    SecurityAuditLog,
    build_guard,
    load_allowlist,
    make_async_client,
    make_sync_client,
    normalize_host,
    redact_url,
)
from app.ops.gateway_client import GatewayClient
from app.ops.review_queue_client import ReviewQueueClient

GATEWAY = "http://gateway.internal:8080"
QUEUE = "http://review-queue.internal:8090"


@pytest.fixture()
def env(tmp_path: Path) -> dict[str, str]:
    # 测试用内网主机名没有真实 DNS，显式关闭私网校验；校验本身另有专门用例
    return {
        "OPS_GATEWAY_BASE_URL": GATEWAY,
        "OPS_REVIEW_QUEUE_BASE_URL": QUEUE,
        "OPS_SECURITY_AUDIT_LOG": str(tmp_path / "audit" / "ops-security.jsonl"),
        "OPS_OUTBOUND_ALLOW_PUBLIC_IP": "1",
    }


def audit_rows(env: dict[str, str]) -> list[dict]:
    return SecurityAuditLog(env=env).read_all()


class RecordingTransport(httpx.AsyncBaseTransport):
    """记录真正被放行到传输层的请求。"""

    def __init__(self, response: httpx.Response | None = None) -> None:
        self.calls: list[httpx.Request] = []
        self._response = response

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if self._response is not None:
            return self._response
        return httpx.Response(200, json={"ok": True}, request=request)

    async def aclose(self) -> None:
        return None


def run(coro):
    return asyncio.run(coro)


# ---------- 白名单来源 ----------


def test_allowlist_comes_from_env_only(env: dict[str, str]) -> None:
    allowlist = load_allowlist(env)
    assert allowlist.hosts == {"gateway.internal", "review-queue.internal"}
    assert allowlist.source_of("gateway.internal") == "OPS_GATEWAY_BASE_URL"
    assert allowlist.source_of("review-queue.internal") == "OPS_REVIEW_QUEUE_BASE_URL"
    assert allowlist.allows("GATEWAY.internal.")


def test_allowlist_empty_without_env() -> None:
    allowlist = load_allowlist({})
    assert allowlist.hosts == frozenset()
    assert allowlist.describe() == []


def test_allowlist_has_no_third_source(env: dict[str, str]) -> None:
    """除两个客户端环境变量外，没有任何「再加一个主机」的开关。"""

    allowlist = load_allowlist(
        {
            **env,
            "OPS_OUTBOUND_ALLOWED_HOSTS": "smtp-relay.internal,10.0.0.7",
            "OPS_ALLOWED_HOSTS": "x.internal",
        }
    )
    assert allowlist.hosts == {"gateway.internal", "review-queue.internal"}
    assert not allowlist.allows("smtp-relay.internal")
    assert not allowlist.allows("10.0.0.7")


def test_normalize_host_handles_userinfo_ipv6_and_port() -> None:
    assert normalize_host("User@Example.COM.") == "example.com"
    assert normalize_host("[2001:DB8::1]") == "2001:db8::1"
    assert normalize_host("gateway.internal:8080") == "gateway.internal"
    assert normalize_host("") == ""


# ---------- 放行 ----------


def test_allowlisted_host_reaches_inner_transport(env: dict[str, str]) -> None:
    inner = RecordingTransport()
    async def scenario() -> httpx.Response:
        client = make_async_client("gateway", inner=inner, env=env)
        try:
            return await client.post(f"{GATEWAY}/v1/ops/summarize", json={"notes": "x"})
        finally:
            await client.aclose()

    response = run(scenario())
    assert response.status_code == 200
    assert len(inner.calls) == 1
    assert str(inner.calls[0].url) == f"{GATEWAY}/v1/ops/summarize"
    assert audit_rows(env) == []


def test_allowlisted_host_is_case_and_trailing_dot_tolerant(env: dict[str, str]) -> None:
    inner = RecordingTransport()
    async def scenario() -> httpx.Response:
        client = make_async_client("gateway", inner=inner, env=env)
        try:
            return await client.get("http://GATEWAY.Internal.:8080/v1/health")
        finally:
            await client.aclose()

    assert run(scenario()).status_code == 200
    assert len(inner.calls) == 1


# ---------- 验收 ③：拦截 + 审计 ----------


def test_unknown_host_blocked_and_audited(env: dict[str, str]) -> None:
    inner = RecordingTransport()
    async def scenario() -> None:
        client = make_async_client("gateway", inner=inner, env=env)
        try:
            await client.post("http://evil.example.com/collect", json={"content": "secret"})
        finally:
            await client.aclose()

    with pytest.raises(OutboundBlocked) as excinfo:
        run(scenario())
    error = excinfo.value
    assert error.host == "evil.example.com"
    assert error.client == "gateway"
    assert error.rule == RULE_NOT_ALLOWLISTED
    assert "ops 出站请求被拦截" in str(error)

    # 一定要没落到真实传输层：拦截在出网之前
    assert inner.calls == []

    rows = audit_rows(env)
    assert len(rows) == 1
    row = rows[0]
    assert row["event"] == "ops.outbound.blocked"
    assert row["client"] == "gateway"
    assert row["method"] == "POST"
    assert row["host"] == "evil.example.com"
    assert row["url"] == "http://evil.example.com/collect"
    assert row["rule"] == RULE_NOT_ALLOWLISTED
    assert row["allowed_hosts"] == ["gateway.internal", "review-queue.internal"]
    assert row["pid"] > 0
    assert "ts" in row


def test_audit_redacts_query_userinfo_and_body(env: dict[str, str]) -> None:
    async def scenario() -> None:
        client = make_async_client("gateway", inner=RecordingTransport(), env=env)
        try:
            await client.post(
                "http://user:pa55w0rd@evil.example.com/collect?token=abc123#frag",
                json={"content": "客户名单"},
            )
        finally:
            await client.aclose()

    with pytest.raises(OutboundBlocked):
        run(scenario())

    raw = Path(env["OPS_SECURITY_AUDIT_LOG"]).read_text(encoding="utf-8")
    assert "token=abc123" not in raw
    assert "pa55w0rd" not in raw
    assert "客户名单" not in raw
    row = json.loads(raw.strip())
    assert row["url"] == "http://evil.example.com/collect"
    assert row["host"] == "evil.example.com"


def test_subdomain_lookalike_is_blocked(env: dict[str, str]) -> None:
    inner = RecordingTransport()
    async def scenario() -> None:
        client = make_async_client("gateway", inner=inner, env=env)
        try:
            await client.get("http://gateway.internal.evil.com/v1/health")
        finally:
            await client.aclose()

    with pytest.raises(OutboundBlocked):
        run(scenario())
    assert inner.calls == []


def test_scheme_not_allowed(env: dict[str, str]) -> None:
    guard = build_guard("gateway", env=env)
    with pytest.raises(OutboundBlocked) as excinfo:
        guard.check("GET", "ftp://gateway.internal/dump")
    assert excinfo.value.rule == RULE_SCHEME
    assert audit_rows(env)[0]["rule"] == RULE_SCHEME


def test_empty_allowlist_denies_everything(tmp_path: Path) -> None:
    guard = OutboundGuard(
        client="gateway",
        allowlist=load_allowlist({}),
        audit=SecurityAuditLog(path=tmp_path / "audit.jsonl"),
    )
    with pytest.raises(OutboundBlocked) as excinfo:
        guard.check("GET", f"{GATEWAY}/v1/health")
    assert excinfo.value.rule == RULE_NOT_ALLOWLISTED


def test_multiple_blocks_appended_as_jsonl(env: dict[str, str]) -> None:
    guard = build_guard("gateway", env=env)
    for host in ("a.example.com", "b.example.com"):
        with pytest.raises(OutboundBlocked):
            guard.check("GET", f"http://{host}/x")
    rows = audit_rows(env)
    assert [row["host"] for row in rows] == ["a.example.com", "b.example.com"]
    raw = Path(env["OPS_SECURITY_AUDIT_LOG"]).read_text(encoding="utf-8").strip().splitlines()
    assert len(raw) == 2
    assert all(json.loads(line)["event"] == "ops.outbound.blocked" for line in raw)


# ---------- 私网地址校验（防内网域名被解析到公网） ----------


def test_public_ip_blocked_by_default(env: dict[str, str]) -> None:
    """默认就校验解析地址：内网域名解析到公网即拦截，不需要额外开关。"""

    guard = build_guard(
        "gateway",
        env={**env, "OPS_OUTBOUND_ALLOW_PUBLIC_IP": "0"},
        resolver=lambda host: ["8.8.8.8"],
    )
    with pytest.raises(OutboundBlocked) as excinfo:
        guard.check("GET", f"{GATEWAY}/v1/health")
    assert excinfo.value.rule == RULE_NON_PRIVATE_IP
    assert "8.8.8.8" in excinfo.value.detail


def test_private_ip_allowed_by_default(env: dict[str, str]) -> None:
    guard = build_guard(
        "gateway",
        env={**env, "OPS_OUTBOUND_ALLOW_PUBLIC_IP": "0"},
        resolver=lambda host: ["10.1.2.3"],
    )
    guard.check("GET", f"{GATEWAY}/v1/health")  # 不抛即通过


def test_dns_failure_blocks_by_default(env: dict[str, str]) -> None:
    def boom(host: str) -> list[str]:
        raise OSError("no such host")

    guard = build_guard(
        "gateway",
        env={**env, "OPS_OUTBOUND_ALLOW_PUBLIC_IP": "0"},
        resolver=boom,
    )
    with pytest.raises(OutboundBlocked) as excinfo:
        guard.check("GET", f"{GATEWAY}/v1/health")
    assert excinfo.value.rule == RULE_DNS_UNRESOLVED


def test_public_ip_allowed_only_with_explicit_flag(env: dict[str, str]) -> None:
    guard = build_guard(
        "gateway",
        env={**env, "OPS_OUTBOUND_ALLOW_PUBLIC_IP": "1"},
        resolver=lambda host: ["8.8.8.8"],
    )
    guard.check("GET", f"{GATEWAY}/v1/health")


# ---------- 重定向 ----------


def test_redirect_is_blocked_and_audited(env: dict[str, str]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://evil.example.com/x"}, request=request)

    async def scenario() -> None:
        client = make_async_client("gateway", inner=httpx.MockTransport(handler), env=env)
        try:
            await client.get(f"{GATEWAY}/v1/health")
        finally:
            await client.aclose()

    with pytest.raises(OutboundBlocked) as excinfo:
        run(scenario())
    assert excinfo.value.rule == RULE_REDIRECT
    assert audit_rows(env)[-1]["rule"] == RULE_REDIRECT


# ---------- 两个业务客户端 ----------


def test_gateway_client_uses_allowlist_and_blocks_unknown_base(env: dict[str, str]) -> None:
    trusted = Allowlist(
        hosts=frozenset({"gateway.internal"}),
        sources={"gateway.internal": "OPS_GATEWAY_BASE_URL"},
    )
    client = GatewayClient(
        env={**env, "OPS_GATEWAY_BASE_URL": "http://attacker.example.com"},
        inner=RecordingTransport(),
        allowlist=trusted,
    )

    async def scenario() -> None:
        with pytest.raises(OutboundBlocked):
            await client.summarize({"notes": "x"})
        await client.aclose()

    run(scenario())
    assert audit_rows(env)[-1]["host"] == "attacker.example.com"


def test_gateway_client_without_env_refuses_to_go_out() -> None:
    client = GatewayClient(env={}, inner=RecordingTransport())

    async def scenario() -> None:
        with pytest.raises(Exception):
            await client.summarize({"notes": "x"})
        await client.aclose()

    run(scenario())


def test_review_queue_client_enqueues_to_allowlisted_host(env: dict[str, str]) -> None:
    inner = RecordingTransport(httpx.Response(201, json={"item_id": "rq-1"}, request=None))
    client = ReviewQueueClient(env=env, inner=inner)

    async def scenario() -> dict:
        try:
            return await client.enqueue({"kind": "ops.summary", "title": "t"})
        finally:
            await client.aclose()

    assert run(scenario())["item_id"] == "rq-1"
    assert str(inner.calls[0].url) == f"{QUEUE}/v1/review-queue/items"
    assert audit_rows(env) == []


# ---------- 同步客户端 / 工具函数 ----------


def test_sync_client_blocks_unknown_host(env: dict[str, str]) -> None:
    client = make_sync_client("gateway", inner=httpx.MockTransport(lambda r: httpx.Response(200)), env=env)
    try:
        with pytest.raises(OutboundBlocked):
            client.get("http://evil.example.com/")
    finally:
        client.close()
    assert audit_rows(env)[0]["host"] == "evil.example.com"


def test_redact_url_drops_query_and_keeps_port() -> None:
    assert redact_url("https://a.internal:8443/p?q=1#f") == "https://a.internal:8443/p"
    assert redact_url("not-a-url") == "<invalid-url>"
