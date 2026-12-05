"""运营辅助（ops）路由：只生成、只入复核队列，没有任何发送端点。

路径里不出现 /send、/publish、/push、/broadcast —— 由
`tools/check_ops_routes.py` 与 `tests/test_route_guard.py` 双重把关。
"""

from __future__ import annotations

import os
from typing import Any, AsyncIterator

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.no_send_rules import (
    DIRECT_HTTP_MODULES,
    OPS_HTTP_CLIENT_ALLOWED_FILES,
    dependency_categories,
)
from app.core.outbound import ALLOW_PUBLIC_IP_ENV, env_flag, load_allowlist
from app.ops.review_queue_client import ReviewQueueClient
from app.ops.summaries import DraftStore, build_draft

router = APIRouter(prefix="/api/ops", tags=["ops"])
_store = DraftStore()


class MeetingNoteIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    notes: str = Field(min_length=1, max_length=20000)
    attendees: list[str] = Field(default_factory=list, max_length=50)
    org_id: str = Field(min_length=1, max_length=64)
    site_id: str = Field(min_length=1, max_length=64)
    created_by: str = Field(min_length=1, max_length=64)


class DraftOut(BaseModel):
    draft_id: str
    title: str
    content: str
    channels: list[str]
    status: str
    review_item_id: str
    org_id: str
    site_id: str
    created_at: str
    created_by: str
    action_items: list[str]


async def get_review_queue() -> AsyncIterator[ReviewQueueClient]:
    client = ReviewQueueClient()
    try:
        yield client
    finally:
        await client.aclose()


def get_store() -> DraftStore:
    return _store


@router.post("/summaries/draft", response_model=DraftOut)
async def create_summary_draft(
    payload: MeetingNoteIn,
    queue: ReviewQueueClient = Depends(get_review_queue),
    store: DraftStore = Depends(get_store),
) -> DraftOut:
    """生成运营摘要草稿并写入复核队列。返回状态固定为 pending_review。"""

    try:
        queued = await queue.enqueue(
            {
                "kind": "ops.summary",
                "title": payload.title,
                "org_id": payload.org_id,
                "site_id": payload.site_id,
                "created_by": payload.created_by,
                "notes": payload.notes,
                "channels": ["email", "sms", "wechat_mp", "im"],
            }
        )
    except Exception as exc:  # 队列不可用时宁可不生成，也不降级为直发
        raise HTTPException(
            status_code=503,
            detail=f"复核队列不可用，已拒绝生成：{exc.__class__.__name__}",
        ) from exc

    item_id = str(queued.get("item_id") or queued.get("id") or "")
    draft = build_draft(
        title=payload.title,
        notes=payload.notes,
        attendees=payload.attendees,
        review_item_id=item_id,
        org_id=payload.org_id,
        site_id=payload.site_id,
        created_by=payload.created_by,
    )
    store.put(draft)
    return DraftOut(**draft.to_api())


@router.get("/summaries/{draft_id}", response_model=DraftOut)
def get_summary_draft(
    draft_id: str,
    store: DraftStore = Depends(get_store),
) -> DraftOut:
    draft = store.get(draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="草稿不存在")
    return DraftOut(**draft.to_api())


@router.get("/review-queue")
async def list_review_queue(
    queue: ReviewQueueClient = Depends(get_review_queue),
) -> dict[str, Any]:
    """队列列表接口由后续工单提供；此处只返回对接点占位，不缓存内容。"""

    return {
        "items": [],
        "source": "review_queue",
        "endpoint": f"{queue.base_url or '<unconfigured>'}/v1/review-queue/items",
    }


@router.get("/guard/policy")
def guard_policy() -> dict[str, Any]:
    """给前端/审计看的当前守卫配置：白名单主机与禁用依赖类别。"""

    allowlist = load_allowlist()
    return {
        "allowlisted_hosts": allowlist.describe(),
        "deny_by_default": len(allowlist.hosts) == 0,
        "private_ip_required": not env_flag(os.environ, ALLOW_PUBLIC_IP_ENV),
        "forbidden_dependency_categories": {
            category: list(modules)
            for category, modules in dependency_categories().items()
        },
        "direct_http_modules": list(DIRECT_HTTP_MODULES),
        "http_client_files": sorted(OPS_HTTP_CLIENT_ALLOWED_FILES),
        "content_flow": "generate -> review queue -> human publishes in channel",
    }
