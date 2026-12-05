#!/usr/bin/env python3
"""ops 路由检查（CI 用）：`/api/ops` 下不得出现发送类动词。

默认检查 `app.main:app`；`--app`/`--app-file` 可指向别的应用（测试夹具用它
证明「新增 /api/ops/send 路由后检查会失败」）。

用法：
    python tools/check_ops_routes.py
    python tools/check_ops_routes.py --app-file tests/fixtures/bad_routes_app.py:app --json
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.route_guard import (  # noqa: E402
    FORBIDDEN_ROUTE_TOKENS,
    OPS_PREFIX,
    find_forbidden_ops_routes,
    route_paths,
)


def load_app(spec: str):
    """加载 `module:attr` 或 `path/to/file.py:attr`。"""

    target, sep, maybe_attr = spec.rpartition(":")
    if not sep or not maybe_attr.isidentifier():
        # Windows 盘符（C:\...）也会被 ":" 命中，这里只在冒号后是合法标识符时才当属性名
        target, attr = spec, "app"
    else:
        attr = maybe_attr
    if target.endswith(".py"):
        path = Path(target)
        if not path.is_absolute():
            path = (ROOT / path).resolve()
        module_name = f"_route_guard_fixture_{abs(hash(str(path)))}"
        module_spec = importlib.util.spec_from_file_location(module_name, path)
        if module_spec is None or module_spec.loader is None:
            raise ImportError(f"无法加载 {path}")
        module = importlib.util.module_from_spec(module_spec)
        sys.modules[module_name] = module
        module_spec.loader.exec_module(module)
    else:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        module = importlib.import_module(target)
    try:
        return getattr(module, attr)
    except AttributeError as exc:
        raise ImportError(f"{spec} 里没有 {attr}") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ops 路由检查")
    parser.add_argument("--app", default="app.main:app", help="应用导入路径 module:attr")
    parser.add_argument("--app-file", default=None, help="从 .py 文件加载应用，path:attr")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)

    try:
        app = load_app(args.app_file or args.app)
    except Exception as exc:  # 导入失败也必须让 CI 失败
        print(f"FAIL 应用加载失败：{exc.__class__.__name__}: {exc}", file=sys.stderr)
        return 2

    violations = find_forbidden_ops_routes(app)
    paths = route_paths(app)

    if args.json:
        payload = {
            "prefix": OPS_PREFIX,
            "forbidden_tokens": list(FORBIDDEN_ROUTE_TOKENS),
            "checked_routes": [
                {"path": path, "methods": list(methods)} for path, methods in paths
            ],
            "violations": [
                {"path": v.path, "token": v.token, "methods": list(v.methods)}
                for v in violations
            ],
            "ok": not violations,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if not violations else 1

    print("ops 发信守卫 · 路由检查")
    print(f"  前缀: {OPS_PREFIX}")
    print(f"  禁用动词: {'、'.join('/' + t for t in FORBIDDEN_ROUTE_TOKENS)}")
    print(f"  受检路由: {len(paths)} 条")
    for path, methods in paths:
        print(f"    OK   {path} [{'|'.join(methods) or '*'}]")
    if not violations:
        print(f"✅ ops 路由全部不含发送类动词（{len(paths)} 条）")
        return 0
    print()
    for violation in violations:
        print(f"FAIL {violation.describe()}")
    print()
    print(f"违规 {len(violations)} 条 · CI 失败（exit 1）")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
