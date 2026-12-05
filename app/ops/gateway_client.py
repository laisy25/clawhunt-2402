"""模型网关客户端 —— ops 包内两条允许出站的通道之一。

约束（本文件是全仓少数允许 import httpx 的地方）：
  * base URL 只从 `OPS_GATEWAY_BASE_URL` 读取，不拼任何用户输入的主机；
  * 所有请求都走 `app.core.outbound` 的白名单传输层，非白名单主机在出网前
    抛 `OutboundBlocked` 并写安全审计；
  * 网关只负责「生成/摘要」这类能力，不承载任何投递动作。
"""

from __future__ import annotations

import os
from typing import Any, Mapping

import httpx

from app.core.outbound import GATEWAY_ENV, Allowlist, OutboundBlocked, make_async_client


class GatewayNotConfigured(RuntimeError):
    """环境变量没配时给出可执行的提示，而不是静默直连。"""


class GatewayClient:
    def __init__(
        self,
        *,
        env: Mapping[str, str] | None = None,
        inner: httpx.AsyncBaseTransport | None = None,
        timeout: float = 5.0,
        allowlist: Allowlist | None = None,
    ) -> None:
        self._env = dict(os.environ if env is None else env)
        self.base_url = (self._env.get(GATEWAY_ENV) or "").rstrip("/")
        self._client = make_async_client(
            "gateway",
            inner=inner,
            env=self._env,
            timeout=timeout,
            allowlist=allowlist,
        )

    async def __aenter__(self) -> "GatewayClient":
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    @property
    def transport_guard(self):  # pragma: no cover - 调试用
        return self._client._transport.guard  # type: ignore[attr-defined]

    def _url(self, path: str) -> str:
        if not self.base_url:
            raise GatewayNotConfigured(
                f"{GATEWAY_ENV} 未配置：ops 不直连任何外部模型，缺配置即拒绝出站"
            )
        return f"{self.base_url}/{path.lstrip('/')}"

    async def summarize(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """调用网关的摘要能力（仅生成，不投递）。"""

        response = await self._client.post(self._url("/v1/ops/summarize"), json=dict(payload))
        response.raise_for_status()
        return response.json()

    async def health(self) -> dict[str, Any]:
        response = await self._client.get(self._url("/v1/health"))
        response.raise_for_status()
        return response.json()


__all__ = ["GatewayClient", "GatewayNotConfigured", "OutboundBlocked"]
