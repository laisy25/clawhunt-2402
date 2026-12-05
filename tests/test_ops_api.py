"""ops 接口行为：生成内容只进复核队列，接口层面不存在任何发送动作。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.route_guard import find_forbidden_ops_routes
from app.main import create_app
from app.ops.router import get_review_queue, get_store
from app.ops.summaries import DraftStore, extract_action_items

PAYLOAD = {
    "title": "会员空间 11 月运营例会",
    "notes": "本周走访 3 家会员企业。待办：下周三前给 A 企业出资源对接清单，由张伟负责。"
             "需要确认小程序会员端改版排期。",
    "attendees": ["张伟", "李娜"],
    "org_id": "org-test-0001",
    "site_id": "site-test-0001",
    "created_by": "user-test-0001",
}


class FakeReviewQueue:
    base_url = "http://review-queue.internal:8090"

    def __init__(self) -> None:
        self.enqueued: list[dict[str, Any]] = []

    async def enqueue(self, item: dict[str, Any]) -> dict[str, Any]:
        self.enqueued.append(item)
        return {"item_id": "rq-1", "status": "pending"}

    async def aclose(self) -> None:
        return None


class BrokenReviewQueue(FakeReviewQueue):
    async def enqueue(self, item: dict[str, Any]) -> dict[str, Any]:
        raise ConnectionError("review queue down")


@pytest.fixture()
def queue() -> FakeReviewQueue:
    return FakeReviewQueue()


@pytest.fixture()
def store() -> DraftStore:
    return DraftStore()


@pytest.fixture()
def client(
    queue: FakeReviewQueue, store: DraftStore, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> TestClient:
    monkeypatch.setenv("OPS_GATEWAY_BASE_URL", "http://gateway.internal:8080")
    monkeypatch.setenv("OPS_REVIEW_QUEUE_BASE_URL", "http://review-queue.internal:8090")
    monkeypatch.setenv("OPS_SECURITY_AUDIT_LOG", str(tmp_path / "audit" / "ops-security.jsonl"))
    app = create_app()
    app.dependency_overrides[get_review_queue] = lambda: queue
    app.dependency_overrides[get_store] = lambda: store
    return TestClient(app)


def test_draft_endpoint_only_enqueues(client: TestClient, queue: FakeReviewQueue) -> None:
    response = client.post("/api/ops/summaries/draft", json=PAYLOAD)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "pending_review"
    assert body["review_item_id"] == "rq-1"
    assert body["channels"] == ["email", "sms", "wechat_mp", "im"]
    assert "复核队列" in body["content"]
    assert body["org_id"] == PAYLOAD["org_id"]
    assert body["site_id"] == PAYLOAD["site_id"]
    # 只入队一次，且入队内容不带任何「立即发送」字段
    assert len(queue.enqueued) == 1
    assert set(queue.enqueued[0]) >= {"kind", "title", "org_id", "site_id", "channels"}
    assert not any(key in queue.enqueued[0] for key in ("send", "to", "recipients", "webhook"))


def test_draft_endpoint_never_touches_network(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """走接口不会产生任何出站尝试：审计日志文件都不该被创建。"""

    response = client.post("/api/ops/summaries/draft", json=PAYLOAD)
    assert response.status_code == 200
    audit_path = tmp_path / "audit" / "ops-security.jsonl"
    assert not audit_path.exists()


def test_draft_returns_503_when_queue_unavailable(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    app = create_app()
    app.dependency_overrides[get_review_queue] = lambda: BrokenReviewQueue()
    app.dependency_overrides[get_store] = lambda: DraftStore()
    monkeypatch.setenv("OPS_SECURITY_AUDIT_LOG", str(tmp_path / "audit.jsonl"))
    with TestClient(app) as test_client:
        response = test_client.post("/api/ops/summaries/draft", json=PAYLOAD)
    assert response.status_code == 503
    assert "复核队列不可用" in response.json()["detail"]


def test_draft_validation_rejects_empty_notes(client: TestClient) -> None:
    response = client.post("/api/ops/summaries/draft", json={**PAYLOAD, "notes": ""})
    assert response.status_code == 422


def test_get_draft_by_id(client: TestClient) -> None:
    created = client.post("/api/ops/summaries/draft", json=PAYLOAD).json()
    fetched = client.get(f"/api/ops/summaries/{created['draft_id']}")
    assert fetched.status_code == 200
    assert fetched.json()["draft_id"] == created["draft_id"]


def test_get_unknown_draft_returns_404(client: TestClient) -> None:
    assert client.get("/api/ops/summaries/not-exist").status_code == 404


def test_guard_policy_lists_allowlist_and_categories(client: TestClient) -> None:
    body = client.get("/api/ops/guard/policy").json()
    hosts = {row["host"] for row in body["allowlisted_hosts"]}
    assert hosts == {"gateway.internal", "review-queue.internal"}
    assert body["deny_by_default"] is False
    assert "email" in body["forbidden_dependency_categories"]
    assert "httpx" in body["direct_http_modules"]
    assert {"gateway_client.py", "review_queue_client.py"} <= set(body["http_client_files"])
    assert "human publishes" in body["content_flow"]


def test_review_queue_endpoint_is_read_only_placeholder(client: TestClient) -> None:
    body = client.get("/api/ops/review-queue").json()
    assert body["items"] == []
    assert body["source"] == "review_queue"


def test_app_has_no_send_style_routes() -> None:
    app = create_app()
    assert find_forbidden_ops_routes(app) == []


def test_action_item_extraction() -> None:
    items = extract_action_items(PAYLOAD["notes"])
    assert any("张伟" in item for item in items)
    assert len(items) <= 8
