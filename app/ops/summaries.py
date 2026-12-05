"""生成内容的组装与落库（纯函数 + 内存桩，不触网）。

只做两件事：
  1. 把会议纪要整理成结构化摘要（模板 + 片段抽取），供网关润色；
  2. 把草稿登记到复核队列前的本地状态表，保留 org_id / site_id 等业务字段。
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable

MAX_CONTENT_CHARS = 8000

# 生成内容允许进入的渠道，仅用于标注「需人工发布」，不会自动发送
REVIEW_CHANNELS: tuple[str, ...] = ("email", "sms", "wechat_mp", "im")

_SENTENCE_SPLIT = re.compile(r"[。！？!?；;\n]+")


def build_summary_prompt(notes: str, *, title: str, attendees: Iterable[str]) -> str:
    people = "、".join(list(attendees)[:20]) or "（未记录）"
    return (
        "你是商务会员空间的运营助理。请把下面的会议纪要整理成中文运营摘要，"
        "保留待办事项与责任人，不要编造数字。\n"
        f"会议主题：{title}\n参会人：{people}\n纪要：\n{notes.strip()}"
    )


def extract_action_items(notes: str, *, limit: int = 8) -> list[str]:
    """抽取带待办特征的句子，作为摘要的「下一步」段落。"""

    markers = ("待办", "跟进", "下周", "需要", "负责", "截止", "TODO", "安排")
    items: list[str] = []
    for sentence in _SENTENCE_SPLIT.split(notes):
        line = sentence.strip()
        if not line:
            continue
        if any(marker in line for marker in markers):
            items.append(line[:120])
        if len(items) >= limit:
            break
    return items


@dataclass
class Draft:
    draft_id: str
    title: str
    content: str
    channels: tuple[str, ...]
    status: str
    review_item_id: str
    org_id: str
    site_id: str
    created_at: str
    created_by: str
    action_items: list[str] = field(default_factory=list)

    def to_api(self) -> dict[str, Any]:
        return {
            "draft_id": self.draft_id,
            "title": self.title,
            "content": self.content,
            "channels": list(self.channels),
            "status": self.status,
            "review_item_id": self.review_item_id,
            "org_id": self.org_id,
            "site_id": self.site_id,
            "created_at": self.created_at,
            "created_by": self.created_by,
            "action_items": list(self.action_items),
        }


class DraftStore:
    """本单内的内存桩。真实实现接 CRM/内容中台时替换这一层即可。"""

    def __init__(self) -> None:
        self._items: dict[str, Draft] = {}

    def put(self, draft: Draft) -> Draft:
        self._items[draft.draft_id] = draft
        return draft

    def get(self, draft_id: str) -> Draft | None:
        return self._items.get(draft_id)

    def all(self) -> list[Draft]:
        return sorted(self._items.values(), key=lambda d: d.created_at, reverse=True)


def build_draft(
    *,
    title: str,
    notes: str,
    attendees: Iterable[str],
    review_item_id: str,
    org_id: str,
    site_id: str,
    created_by: str,
) -> Draft:
    action_items = extract_action_items(notes)
    summary_lines = [
        f"# {title}",
        "",
        "## 结论",
        _first_paragraph(notes),
        "",
        "## 待办",
    ]
    if action_items:
        summary_lines.extend(f"- {item}" for item in action_items)
    else:
        summary_lines.append("- 无")
    summary_lines.extend(
        [
            "",
            "## 复核提示",
            "本文由运营辅助生成，仅进入复核队列；发布动作由人工在各渠道完成。",
        ]
    )
    content = "\n".join(summary_lines)[:MAX_CONTENT_CHARS]
    return Draft(
        draft_id=str(uuid.uuid4()),
        title=title,
        content=content,
        channels=REVIEW_CHANNELS,
        status="pending_review",
        review_item_id=review_item_id,
        org_id=org_id,
        site_id=site_id,
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        created_by=created_by,
        action_items=action_items,
    )


def _first_paragraph(notes: str) -> str:
    for sentence in _SENTENCE_SPLIT.split(notes):
        line = sentence.strip()
        if len(line) >= 8:
            return line[:280]
    return notes.strip()[:280]
