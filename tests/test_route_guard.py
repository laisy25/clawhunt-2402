"""验收 ②：新增 /api/ops/send 路由 → 路由检查失败（单元测试 + CLI）。

覆盖：真实应用无禁用动词、动态新增 /send 被拦、publish/push/broadcast、
router 前缀携带禁用词、非 ops 前缀不误杀、CLI 夹具失败与 JSON 契约。
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import APIRouter, FastAPI

from app.core.route_guard import find_forbidden_ops_routes, route_paths
from app.main import app as real_app

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "tools" / "check_ops_routes.py"
BAD_FIXTURE = ROOT / "tests" / "fixtures" / "bad_routes_app.py"


def build_app(extra_paths: list[tuple[str, str]]) -> FastAPI:
    app = FastAPI()
    router = APIRouter(prefix="/api/ops")
    for method, path in extra_paths:
        router.add_api_route(path, lambda: {"ok": True}, methods=[method])
    app.include_router(router)
    return app


def run_checker(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECKER), *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


# ---------- 交付的应用必须干净 ----------


def test_real_app_has_no_forbidden_ops_routes() -> None:
    assert find_forbidden_ops_routes(real_app) == []
    paths = [path for path, _ in route_paths(real_app)]
    assert "/api/ops/summaries/draft" in paths
    assert all(
        token not in path.lower()
        for path in paths
        for token in ("send", "publish", "push", "broadcast")
    )


def test_cli_passes_on_real_app() -> None:
    proc = run_checker()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "✅ ops 路由全部不含发送类动词" in proc.stdout


# ---------- 验收 ②：新增 /send ----------


def test_added_send_route_fails_unit_test() -> None:
    app = build_app([("POST", "/send")])
    violations = find_forbidden_ops_routes(app)
    assert len(violations) == 1
    violation = violations[0]
    assert violation.path == "/api/ops/send"
    assert violation.token == "send"
    assert violation.methods == ("POST",)
    assert "/send" in violation.describe()


def test_fixture_app_cli_fails_with_actionable_output() -> None:
    proc = run_checker("--app-file", f"{BAD_FIXTURE}:app")
    assert proc.returncode == 1
    assert "FAIL /api/ops/send [POST]" in proc.stdout
    assert "命中禁用动词 /send" in proc.stdout
    assert "CI 失败（exit 1）" in proc.stdout


@pytest.mark.parametrize(
    ("path", "token"),
    [
        ("/publish", "publish"),
        ("/push", "push"),
        ("/broadcast", "broadcast"),
        ("/summary/send-now", "send"),
        ("/wechat-push", "push"),
    ],
)
def test_all_forbidden_tokens_detected(path: str, token: str) -> None:
    app = build_app([("POST", path)])
    violations = find_forbidden_ops_routes(app)
    assert [v.token for v in violations] == [token]
    assert violations[0].path == f"/api/ops{path}"


@pytest.mark.parametrize("path", ["/resend", "/sender", "/pushpin", "/broadcasts", "/publishable"])
def test_substring_only_paths_are_not_flagged(path: str) -> None:
    """只含子串的路径不误杀：按分隔符切词后精确比对禁用动词。"""

    app = build_app([("POST", path)])
    assert find_forbidden_ops_routes(app) == []


def test_token_in_router_prefix_detected() -> None:
    app = FastAPI()
    router = APIRouter(prefix="/api/ops/push")
    router.add_api_route("/items", lambda: {"ok": True}, methods=["POST"])
    app.include_router(router)
    violations = find_forbidden_ops_routes(app)
    assert [v.path for v in violations] == ["/api/ops/push/items"]


def test_non_ops_prefix_is_not_policed() -> None:
    """通知中心这类确实有发送语义的路由不在本单范围，避免全站禁词。"""

    app = build_app([("POST", "/summaries/draft")])
    other = APIRouter(prefix="/api/notify")
    other.add_api_route("/send", lambda: {"ok": True}, methods=["POST"])
    app.include_router(other)
    assert find_forbidden_ops_routes(app) == []


def test_case_insensitive_match() -> None:
    app = build_app([("POST", "/Send")])
    violations = find_forbidden_ops_routes(app)
    assert [v.token for v in violations] == ["send"]


def test_json_output_contract() -> None:
    proc = run_checker("--json", "--app-file", f"{BAD_FIXTURE}:app")
    payload = json.loads(proc.stdout)
    assert payload["ok"] is False
    assert payload["prefix"] == "/api/ops"
    assert set(payload["forbidden_tokens"]) == {"send", "publish", "push", "broadcast"}
    assert {"path": "/api/ops/send", "token": "send", "methods": ["POST"]} in payload["violations"]
    assert "/api/ops/summaries/{draft_id}" in [r["path"] for r in payload["checked_routes"]]
    assert proc.returncode == 1


def test_bad_app_spec_fails_closed() -> None:
    proc = run_checker("--app", "tests.fixtures.does_not_exist:app")
    assert proc.returncode == 2
    assert "应用加载失败" in proc.stderr
