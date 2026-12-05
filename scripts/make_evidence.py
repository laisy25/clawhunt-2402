"""生成 evidence/ 下的实跑证据（UTF-8、LF）。

用法（仓库根目录）：python scripts/make_evidence.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"


def run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def write(name: str, text: str) -> None:
    path = EVIDENCE / name
    path.write_text(text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
    print(f"wrote {path.relative_to(ROOT)} ({len(text)} chars)")


def main() -> int:
    EVIDENCE.mkdir(exist_ok=True)

    tests = run(["-m", "pytest"])
    body = (tests.stdout or "") + (tests.stderr or "")
    write("tests.txt", body)
    tail = [line for line in body.splitlines() if " passed" in line]
    print("pytest 末行:", tail[-1] if tail else "<none>")

    static_pass = run(["tools/check_ops_no_send.py"])
    write(
        "static-check-pass.txt",
        f"$ python tools/check_ops_no_send.py\nexit={static_pass.returncode}\n\n"
        + (static_pass.stdout or "") + (static_pass.stderr or ""),
    )

    static_fail = run(["tools/check_ops_no_send.py", "--root", "tests/fixtures"])
    write(
        "static-check-fail-smtplib.txt",
        "$ python tools/check_ops_no_send.py --root tests/fixtures"
        "   # 等价于测试分支插入 import smtplib\nexit="
        + str(static_fail.returncode)
        + "\n\n"
        + (static_fail.stdout or "") + (static_fail.stderr or ""),
    )

    routes_pass = run(["tools/check_ops_routes.py"])
    write(
        "route-check-pass.txt",
        f"$ python tools/check_ops_routes.py\nexit={routes_pass.returncode}\n\n"
        + (routes_pass.stdout or "") + (routes_pass.stderr or ""),
    )

    routes_fail = run(
        ["tools/check_ops_routes.py", "--app-file", "tests/fixtures/bad_routes_app.py:app"]
    )
    write(
        "route-check-fail.txt",
        "$ python tools/check_ops_routes.py --app-file tests/fixtures/bad_routes_app.py:app"
        f"\nexit={routes_fail.returncode}\n\n"
        + (routes_fail.stdout or "") + (routes_fail.stderr or ""),
    )

    tree_lines = ["# 仓库结构（不含 .git / __pycache__ / .pytest_cache）"]
    for path in sorted(ROOT.rglob("*")):
        if any(part in {".git", "__pycache__", ".pytest_cache", "var"} for part in path.parts):
            continue
        if path.is_dir():
            continue
        tree_lines.append(f"{path.relative_to(ROOT).as_posix()}  ({path.stat().st_size} B)")
    write("tree.txt", "\n".join(tree_lines) + "\n")

    demo = run(["scripts/demo_outbound_block.py"])
    write(
        "demo-blocked.txt",
        f"$ python scripts/demo_outbound_block.py\nexit={demo.returncode}\n\n"
        + (demo.stdout or "") + (demo.stderr or ""),
    )

    ok = (
        tests.returncode == 0
        and static_pass.returncode == 0
        and routes_pass.returncode == 0
        and demo.returncode == 0
    )
    print("evidence 生成完成" if ok else "⚠ 有步骤未通过")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
