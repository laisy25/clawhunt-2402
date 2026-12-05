"""复核队列客户端 —— ops 包内两条允许出站的通道之一。

生成内容只允许「入队」，由人工在各渠道（邮件、短信、公众号、IM）自行发布。
本客户端不提供任何发送/群发方法，也不接受外部传入的主机。
"""

from __future__ import annotations

import os
from typing import Any, Mapping

import httpx

from app.core.outbound import REVIEW_QUEUE_ENV, Allowlist, OutboundBlocked, make_async_client


class ReviewQueueNotConfigured(RuntimeError):
    pass


class ReviewQueueClient:
    def __init__(
        self,
        *,
        env: Mapping[str, str] | None = None,
        inner: httpx.AsyncBaseTransport | None = None,
        timeout: float = 5.0,
        allowlist: Allowlist | None = None,
    ) -> None:
        self._env = dict(os.environ if env is None else env)
        self.base_url = (self._env.get(REVIEW_QUEUE_ENV) or "").rstrip("/")
        self._client = make_async_client(
            "review_queue",
            inner=inner,
            env=self._env,
            timeout=timeout,
            allowlist=allowlist,
        )

    async def __aenter__(self) -> "ReviewQueueClient":
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    def _url(self, path: str) -> str:
        if not self.base_url:
            raise ReviewQueueNotConfigured(
                f"{REVIEW_QUEUE_ENV} 未配置：内容无处复核时宁可不生成，也不外发"
            )
        return f"{self.base_url}/{path.lstrip('/')}"

    async def enqueue(self, item: Mapping[str, Any]) -> dict[str, Any]:
        """把生成内容放进复核队列，返回队列条目。"""

        response = await self._client.post(
            self._url("/v1/review-queue/items"), json=dict(item)
        )
        response.raise_for_status()
        return response.json()

    async def get_item(self, item_id: str) -> dict[str, Any]:
        response = await self._client.get(self._url(f"/v1/review-queue/items/{item_id}"))
        response.raise_for_status()
        return response.json()


__all__ = ["ReviewQueueClient", "ReviewQueueNotConfigured", "OutboundBlocked"]
