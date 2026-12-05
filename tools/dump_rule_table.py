#!/usr/bin/env python3
"""导出禁依赖规则表（`docs/rule-table.md` 由本脚本生成，避免文档与代码漂移）。

用法：
    python tools/dump_rule_table.py > docs/rule-table.md
    python tools/dump_rule_table.py --check      # CI 用：文档与规则表不一致则 exit 1
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.no_send_rules import (  # noqa: E402
    DIRECT_HTTP_MODULES,
    FORBIDDEN_DEPENDENCIES,
    OPS_HTTP_CLIENT_ALLOWED_FILES,
)

DOC_PATH = ROOT / "docs" / "rule-table.md"

CATEGORY_LABEL = {
    "email": "邮件",
    "sms": "短信",
    "im": "即时通讯/推送",
    "social": "公众号/社交平台",
    "transport": "直连 HTTP",
}


def as_markdown() -> str:
    lines = [
        "# 禁依赖规则表（代码单一事实源：`app/core/no_send_rules.py`）",
        "",
        f"共 {len(FORBIDDEN_DEPENDENCIES)} 个禁止模块，按渠道分 {len(CATEGORY_LABEL) - 1} 类。"
        "本文件由 `tools/dump_rule_table.py` 生成，CI 可用 `--check` 校验未漂移。",
        "",
        "| # | 模块（前缀匹配） | 类别 | 渠道 | 禁止原因 |",
        "| ---: | --- | --- | --- | --- |",
    ]
    for index, dep in enumerate(FORBIDDEN_DEPENDENCIES, start=1):
        lines.append(
            f"| {index} | `{dep.module}` | {dep.category} | {CATEGORY_LABEL[dep.category]} | {dep.reason} |"
        )
    lines += [
        "",
        "## 直连 HTTP 模块（只在两个客户端文件内允许）",
        "",
        "| 模块 | 说明 |",
        "| --- | --- |",
    ]
    for module in DIRECT_HTTP_MODULES:
        lines.append(f"| `{module}` | 必须经白名单传输层，不得在业务模块直接使用 |")
    lines += [
        "",
        "## 允许使用 httpx/requests 的文件",
        "",
        "| 文件 | 允许原因 |",
        "| --- | --- |",
    ]
    for filename, reason in sorted(OPS_HTTP_CLIENT_ALLOWED_FILES.items()):
        lines.append(f"| `{filename}` | {reason} |")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    rendered = as_markdown()
    if "--write" in argv:
        DOC_PATH.parent.mkdir(parents=True, exist_ok=True)
        DOC_PATH.write_text(rendered, encoding="utf-8", newline="\n")
        print(f"wrote {DOC_PATH.relative_to(ROOT)}")
    if "--check" in argv:
        if not DOC_PATH.exists():
            print(f"FAIL 缺少 {DOC_PATH.relative_to(ROOT)}", file=sys.stderr)
            return 1
        if DOC_PATH.read_text(encoding="utf-8") != rendered:
            print("FAIL docs/rule-table.md 与规则表不一致，请重新生成", file=sys.stderr)
            return 1
        print("✅ docs/rule-table.md 与规则表一致")
        return 0
    sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
