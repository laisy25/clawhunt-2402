#!/usr/bin/env python3
"""ops 包「无外发」静态检查（CI 用）。

用 AST 扫描 `app/ops` 下所有 .py：
  1. 禁止 import 邮件 / 短信 / 即时通讯 / 公众号与社交平台 SDK；
  2. 除网关客户端与复核队列客户端外，禁止直接使用
     httpx / requests / aiohttp / urllib3 / http.client / urllib.request；
     只放行 `gateway_client.py` 与 `review_queue_client.py` 两个确切文件名；
  3. 禁止用 `__import__("smtplib")`、`importlib.import_module("twilio")`
     这类动态导入绕过第 1 条，也禁止 `exec("import smtplib")`。

命中任一规则即 exit 1，并在 stdout 打出 `文件:行:列` 与规则说明，CI 日志可直接定位。

用法：
    python tools/check_ops_no_send.py                # 检查 app/ops
    python tools/check_ops_no_send.py --root path    # 检查指定目录（测试夹具用）
    python tools/check_ops_no_send.py --json         # 机器可读
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

# 直接以脚本方式运行（CI、测试子进程）时也能 import 到 app 包
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.no_send_rules import (  # noqa: E402
    FORBIDDEN_DEPENDENCIES,
    OPS_HTTP_CLIENT_ALLOWED_FILES,
    ForbiddenDependency,
    match_dependency,
    match_direct_http,
)

DEFAULT_OPS_ROOT = ROOT / "app" / "ops"
DYNAMIC_IMPORT_FUNCS = {"__import__", "import_module", "importlib"}


@dataclass
class Violation:
    path: str
    line: int
    column: int
    kind: str          # import / from-import / dynamic-import / direct-http / exec-string / parse-error
    module: str
    category: str
    reason: str

    def describe(self) -> str:
        return (
            f"{self.path}:{self.line}:{self.column}  {self.kind} {self.module}"
            f"  [{self.category}]  {self.reason}"
        )


@dataclass
class ScanResult:
    root: str
    files: list[str] = field(default_factory=list)
    violations: list[Violation] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.violations

    def to_json(self) -> dict:
        return {
            "root": self.root,
            "files": self.files,
            "violations": [asdict(v) for v in self.violations],
            "ok": self.ok,
        }


def _is_allowed_client_file(relative_path: Path) -> bool:
    return relative_path.name in OPS_HTTP_CLIENT_ALLOWED_FILES


def _violation_for_dependency(
    *,
    path: str,
    line: int,
    column: int,
    kind: str,
    module: str,
    dep: ForbiddenDependency,
) -> Violation:
    return Violation(
        path=path,
        line=line,
        column=column,
        kind=kind,
        module=module,
        category=dep.category,
        reason=f"{dep.label}：{dep.reason}",
    )


def _iter_import_targets(node: ast.AST) -> list[tuple[str, int, int, str]]:
    """返回 (候选模块名, 行, 列, import 形态)。"""

    targets: list[tuple[str, int, int, str]] = []
    if isinstance(node, ast.Import):
        for alias in node.names:
            targets.append((alias.name, alias.lineno, alias.col_offset, "import"))
    elif isinstance(node, ast.ImportFrom):
        module = node.module or ""
        if node.level:  # 相对导入只在包内，不可能是第三方 SDK
            return targets
        targets.append((module, node.lineno, node.col_offset, "from-import"))
        for alias in node.names:
            if alias.name == "*":
                continue
            targets.append((f"{module}.{alias.name}", alias.lineno, alias.col_offset, "from-import"))
    return targets


def _call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        parts: list[str] = []
        current: ast.AST = func
        while isinstance(current, ast.Attribute):
            parts.append(current.attr)
            current = current.value
        if isinstance(current, ast.Name):
            parts.append(current.id)
        return ".".join(reversed(parts))
    return ""


def _constant_strings(node: ast.AST) -> list[str]:
    values: list[str] = []
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and isinstance(child.value, str):
            values.append(child.value)
    return values


def scan_module_text(source: str, *, display_path: str, relative_path: Path) -> list[Violation]:
    try:
        tree = ast.parse(source, filename=display_path)
    except SyntaxError as exc:
        return [
            Violation(
                path=display_path,
                line=exc.lineno or 0,
                column=exc.offset or 0,
                kind="parse-error",
                module="<source>",
                category="syntax",
                reason=f"无法解析，静态检查无法证明安全：{exc.msg}",
            )
        ]

    violations: list[Violation] = []
    http_allowed_here = _is_allowed_client_file(relative_path)

    for node in ast.walk(tree):
        for module, line, column, shape in _iter_import_targets(node):
            if not module:
                continue
            dep = match_dependency(module)
            if dep is not None:
                violations.append(
                    _violation_for_dependency(
                        path=display_path,
                        line=line,
                        column=column,
                        kind=shape,
                        module=module,
                        dep=dep,
                    )
                )
                continue
            http_module = match_direct_http(module)
            if http_module is not None and not http_allowed_here:
                allowed = "、".join(sorted(OPS_HTTP_CLIENT_ALLOWED_FILES))
                violations.append(
                    Violation(
                        path=display_path,
                        line=line,
                        column=column,
                        kind="direct-http",
                        module=module,
                        category="transport",
                        reason=(
                            f"ops 包内只有网关客户端与复核队列客户端可以直接使用 "
                            f"{http_module}（允许文件：{allowed}），其它模块必须走白名单传输层"
                        ),
                    )
                )

        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node)
        tail = name.rsplit(".", 1)[-1]
        strings = _constant_strings(node)
        if tail in {"import_module", "__import__"}:
            for text in strings:
                dep = match_dependency(text) or match_dependency(text.split(":")[0])
                if dep is not None:
                    violations.append(
                        _violation_for_dependency(
                            path=display_path,
                            line=node.lineno,
                            column=node.col_offset,
                            kind="dynamic-import",
                            module=text,
                            dep=dep,
                        )
                    )
                http_module = match_direct_http(text)
                if http_module is not None and not http_allowed_here:
                    violations.append(
                        Violation(
                            path=display_path,
                            line=node.lineno,
                            column=node.col_offset,
                            kind="dynamic-import",
                            module=text,
                            category="transport",
                            reason=f"动态导入 {http_module} 绕过白名单传输层",
                        )
                    )
        elif tail == "exec":
            for text in strings:
                stripped = text.strip()
                for dep in FORBIDDEN_DEPENDENCIES:
                    root = dep.module.split(".")[0]
                    if f"import {root}" in stripped or f"from {root} " in stripped:
                        violations.append(
                            _violation_for_dependency(
                                path=display_path,
                                line=node.lineno,
                                column=node.col_offset,
                                kind="exec-string",
                                module=dep.module,
                                dep=dep,
                            )
                        )
                        break
    return violations


def scan_tree(root: Path) -> ScanResult:
    root = Path(root).resolve()
    if not root.exists():
        raise FileNotFoundError(f"目录不存在：{root}")
    result = ScanResult(root=str(root))
    if root.is_file():
        files = [root]
    else:
        files = sorted(p for p in root.rglob("*.py") if p.is_file())
    for file_path in files:
        try:
            relative = file_path.relative_to(root)
        except ValueError:
            relative = Path(file_path.name)
        display = relative.as_posix() if root.is_dir() else file_path.name
        result.files.append(display)
        source = file_path.read_text(encoding="utf-8")
        result.violations.extend(
            scan_module_text(source, display_path=display, relative_path=relative)
        )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ops 包无外发静态检查")
    parser.add_argument("--root", default=str(DEFAULT_OPS_ROOT), help="要扫描的目录或文件")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)

    try:
        result = scan_tree(Path(args.root))
    except FileNotFoundError as exc:
        print(f"FAIL {exc}（ops 包不存在，检查无法执行）", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result.to_json(), ensure_ascii=False, indent=2))
        return 0 if result.ok else 1

    print("ops 发信守卫 · 静态检查")
    print(f"  扫描目录: {result.root}")
    print(f"  文件数: {len(result.files)}")
    print(f"  禁止依赖: {len(FORBIDDEN_DEPENDENCIES)} 个（邮件/短信/IM/公众号·社交）")
    print()
    for violation in result.violations:
        print(f"FAIL {violation.describe()}")
    if result.ok:
        print(f"✅ 未发现外发依赖：{len(result.files)} 个文件全部通过")
        return 0
    print()
    print(f"违规 {len(result.violations)} 处 · CI 失败（exit 1）")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
