"""ops 路由检查：`/api/ops` 下的路径不得包含发送类动词。

约定（本工单范围）：ops 下所有 API 路径不得包含 `/send`、`/publish`、`/push`、
`/broadcast`。判定方式是按 `/`、`-`、`_`、`.` 把路径切成词后逐词比对，
所以 `/api/ops/send`、`/api/ops/summary/send-now`、`/api/ops/wechat-push`
都会命中，而 `/api/ops/resend`、`/api/ops/sender`、`/api/ops/pushpin`
这类只是「词里含子串」的路径不会被误杀。

只检查 ops 前缀：其它模块（例如通知中心）确实有发送语义的路由不在本单范围内，
避免把检查器做成全站禁词。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

OPS_PREFIX = "/api/ops"
FORBIDDEN_ROUTE_TOKENS: tuple[str, ...] = ("send", "publish", "push", "broadcast")
_SEGMENT_SPLIT = re.compile(r"[/\-_.]+")


@dataclass(frozen=True)
class RouteViolation:
    path: str
    token: str
    methods: tuple[str, ...]

    def describe(self) -> str:
        methods = ",".join(self.methods) or "*"
        return f"{self.path} [{methods}] 命中禁用动词 /{self.token}"


def _iter_routes(app: Any) -> Iterable[tuple[str, Any]]:
    """遍历路由表，返回 (完整路径, 路由对象)。

    兼容 FastAPI 0.141 的 `_IncludedRouter`（被 include 的路由挂在
    `original_router` 上）、`starlette.Mount`（路径需要拼接前缀）与普通
    `APIRoute`。用鸭子类型而不是 isinstance，避免跟框架版本绑定。
    """

    stack: list[tuple[Any, str]] = [(app, "")]
    seen: set[int] = set()
    while stack:
        current, prefix = stack.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))

        path = getattr(current, "path", None)
        methods = getattr(current, "methods", None)
        endpoint = getattr(current, "endpoint", None)
        is_endpoint = methods is not None or callable(endpoint)

        if is_endpoint and isinstance(path, str) and path:
            yield (prefix + path if not path.startswith(prefix) else path), current

        child_prefix = prefix
        if not is_endpoint and isinstance(path, str) and path:
            child_prefix = prefix + path  # Mount 之类的前缀容器

        sub_routes = getattr(current, "routes", None)
        if isinstance(sub_routes, (list, tuple)):
            stack.extend((route, child_prefix) for route in sub_routes)

        included = getattr(current, "original_router", None)
        if included is not None:
            stack.append((included, child_prefix))


def route_paths(app: Any, *, prefix: str = OPS_PREFIX) -> list[tuple[str, tuple[str, ...]]]:
    """列出 ops 前缀下的 (路径, 方法)。"""

    found: list[tuple[str, tuple[str, ...]]] = []
    for path, route in _iter_routes(app):
        if not path.startswith(prefix):
            continue
        methods = getattr(route, "methods", None)
        method_tuple = tuple(sorted(methods)) if methods else ()
        if method_tuple in (("HEAD",), ("OPTIONS",)):
            continue
        found.append((path, method_tuple))
    return sorted(set(found))


def path_tokens(path: str) -> tuple[str, ...]:
    """把路径按分隔符切成小写词，供精确比对禁用动词。"""

    return tuple(part for part in _SEGMENT_SPLIT.split(path.lower()) if part)


def find_forbidden_ops_routes(
    app: Any,
    *,
    prefix: str = OPS_PREFIX,
    tokens: tuple[str, ...] = FORBIDDEN_ROUTE_TOKENS,
) -> list[RouteViolation]:
    violations: list[RouteViolation] = []
    for path, methods in route_paths(app, prefix=prefix):
        words = path_tokens(path)
        for token in tokens:
            if token in words:
                violations.append(
                    RouteViolation(path=path, token=token, methods=methods)
                )
                break
    return violations
