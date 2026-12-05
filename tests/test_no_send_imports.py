"""验收 ①：ops 包内 import smtplib → 静态检查失败（CI 失败）。

覆盖：真实 ops 包干净、smtplib 违规、短信/IM/公众号 SDK、动态导入、
exec 字符串、非客户端文件直连 httpx/requests、语法错误、JSON 输出。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "tools" / "check_ops_no_send.py"
FIXTURES = ROOT / "tests" / "fixtures"


def run_checker(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECKER), *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def write_module(directory: Path, name: str, source: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(source, encoding="utf-8")
    return path


# ---------- 交付的 ops 包必须干净 ----------


def test_ops_package_passes_static_check() -> None:
    proc = run_checker("--root", str(ROOT / "app" / "ops"))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "✅ 未发现外发依赖" in proc.stdout
    assert "CI 失败" not in proc.stdout


def test_ops_package_scans_gateway_and_review_queue_clients() -> None:
    """两个允许的客户端文件必须在扫描范围内，而不是被整体跳过。"""

    proc = run_checker("--json", "--root", str(ROOT / "app" / "ops"))
    payload = json.loads(proc.stdout)
    assert payload["ok"] is True
    assert "gateway_client.py" in payload["files"]
    assert "review_queue_client.py" in payload["files"]


# ---------- 验收 ①：smtplib ----------


def test_import_smtplib_fails_ci_with_file_and_line() -> None:
    proc = run_checker("--root", str(FIXTURES))
    assert proc.returncode == 1
    assert proc.stdout.count("import smtplib") >= 1
    assert re.search(r"FAIL bad_import_app\.py:\d+:\d+\s+import smtplib\s+\[email\]", proc.stdout)
    assert "SMTP 发信" in proc.stdout
    assert "违规" in proc.stdout and "CI 失败（exit 1）" in proc.stdout


def test_import_smtplib_failure_mentions_review_queue() -> None:
    """失败信息要告诉人「内容只能进复核队列」，否则改的人只知道禁，不知道往哪走。"""

    proc = run_checker("--root", str(FIXTURES))
    assert "复核队列" in proc.stdout


def test_from_smtplib_import_detected(tmp_path: Path) -> None:
    write_module(tmp_path, "mailer.py", "from smtplib import SMTP\n")
    proc = run_checker("--root", str(tmp_path))
    assert proc.returncode == 1
    assert "from-import smtplib" in proc.stdout


def test_aiosmtplib_variant_detected(tmp_path: Path) -> None:
    write_module(tmp_path, "mailer_async.py", "import aiosmtplib\n")
    proc = run_checker("--root", str(tmp_path))
    assert proc.returncode == 1
    assert "aiosmtplib" in proc.stdout


# ---------- 短信 / IM / 公众号 · 社交平台 SDK ----------


@pytest.mark.parametrize(
    ("module", "category"),
    [
        ("twilio", "sms"),
        ("alibabacloud_dysmsapi", "sms"),
        ("qcloudsms_py", "sms"),
        ("jpush", "im"),
        ("dingtalk", "im"),
        ("lark_oapi", "im"),
        ("wechatpy", "social"),
        ("werobot", "social"),
        ("sendgrid", "email"),
    ],
)
def test_forbidden_channel_sdks_each_fail(tmp_path: Path, module: str, category: str) -> None:
    write_module(tmp_path, "channel.py", f"import {module}\n")
    proc = run_checker("--root", str(tmp_path))
    assert proc.returncode == 1, f"{module} 应被拦截"
    assert f"import {module}" in proc.stdout
    assert f"[{category}]" in proc.stdout


def test_similar_but_legit_module_not_flagged(tmp_path: Path) -> None:
    """`smtp_config`、`mailer_settings` 这类名字不能被误杀。"""

    write_module(
        tmp_path,
        "settings.py",
        "from app.core import outbound\n"
        "import smtp_config_stub\n",
    )
    proc = run_checker("--root", str(tmp_path))
    assert proc.returncode == 0, proc.stdout


# ---------- 绕过写法 ----------


def test_dynamic_import_of_smtplib_detected(tmp_path: Path) -> None:
    write_module(tmp_path, "sneaky.py", 'mod = __import__("smtplib")\n')
    proc = run_checker("--root", str(tmp_path))
    assert proc.returncode == 1
    assert "dynamic-import smtplib" in proc.stdout


def test_importlib_import_module_detected(tmp_path: Path) -> None:
    write_module(
        tmp_path,
        "sneaky2.py",
        "import importlib\nmod = importlib.import_module('twilio.rest')\n",
    )
    proc = run_checker("--root", str(tmp_path))
    assert proc.returncode == 1
    assert "dynamic-import twilio.rest" in proc.stdout


def test_exec_string_import_detected(tmp_path: Path) -> None:
    write_module(tmp_path, "sneaky3.py", 'exec("import smtplib")\n')
    proc = run_checker("--root", str(tmp_path))
    assert proc.returncode == 1
    assert "exec-string smtplib" in proc.stdout


# ---------- 直接 HTTP：只允许两个客户端文件 ----------


@pytest.mark.parametrize("module", ["httpx", "requests", "aiohttp", "urllib3"])
def test_direct_http_in_business_module_fails(tmp_path: Path, module: str) -> None:
    write_module(tmp_path, "summary_job.py", f"import {module}\n")
    proc = run_checker("--root", str(tmp_path))
    assert proc.returncode == 1
    assert "direct-http" in proc.stdout
    assert "白名单传输层" in proc.stdout


def test_from_httpx_import_in_business_module_fails(tmp_path: Path) -> None:
    write_module(tmp_path, "summary_job.py", "from httpx import Client\n")
    proc = run_checker("--root", str(tmp_path))
    assert proc.returncode == 1
    assert "direct-http httpx" in proc.stdout


def test_http_client_in_gateway_client_is_allowed(tmp_path: Path) -> None:
    write_module(tmp_path, "gateway_client.py", "import httpx\n")
    write_module(tmp_path, "review_queue_client.py", "import httpx\n")
    proc = run_checker("--root", str(tmp_path))
    assert proc.returncode == 0, proc.stdout


def test_http_client_in_other_client_like_name_still_fails(tmp_path: Path) -> None:
    """只放行两个确切文件名，`gateway_client_v2.py` 不算。"""

    write_module(tmp_path, "gateway_client_v2.py", "import httpx\n")
    proc = run_checker("--root", str(tmp_path))
    assert proc.returncode == 1


def test_http_client_whitelist_is_exactly_two_files() -> None:
    from app.core.no_send_rules import OPS_HTTP_CLIENT_ALLOWED_FILES

    assert set(OPS_HTTP_CLIENT_ALLOWED_FILES) == {"gateway_client.py", "review_queue_client.py"}


def test_transport_file_is_not_an_extra_exception(tmp_path: Path) -> None:
    """没有「传输层文件」这个第三个例外；ops 包内任何其它文件用 httpx 都失败。"""

    write_module(tmp_path, "transport.py", "import httpx\n")
    proc = run_checker("--root", str(tmp_path))
    assert proc.returncode == 1
    assert "direct-http httpx" in proc.stdout


def test_relative_imports_are_not_flagged(tmp_path: Path) -> None:
    write_module(
        tmp_path,
        "worker.py",
        "from . import gateway_client\nfrom .summaries import build_draft\n",
    )
    proc = run_checker("--root", str(tmp_path))
    assert proc.returncode == 0, proc.stdout


# ---------- 兜底 ----------


def test_syntax_error_fails_closed(tmp_path: Path) -> None:
    write_module(tmp_path, "broken.py", "def oops(:\n    pass\n")
    proc = run_checker("--root", str(tmp_path))
    assert proc.returncode == 1
    assert "parse-error" in proc.stdout


def test_missing_ops_package_returns_2(tmp_path: Path) -> None:
    proc = run_checker("--root", str(tmp_path / "does-not-exist"))
    assert proc.returncode == 2
    assert "ops 包不存在" in proc.stderr


def test_json_output_contract() -> None:
    proc = run_checker("--json", "--root", str(FIXTURES))
    payload = json.loads(proc.stdout)
    assert payload["ok"] is False
    kinds = {v["kind"] for v in payload["violations"]}
    assert {"import"} <= kinds
    modules = {v["module"] for v in payload["violations"]}
    assert "smtplib" in modules
    assert "requests" in modules
    first = payload["violations"][0]
    assert set(first) == {"path", "line", "column", "kind", "module", "category", "reason"}
    assert proc.returncode == 1
