"""运营辅助（ops）模块的应用装配。

本单只交付「无外发守卫」这一块，依赖其它工单的接口一律用接口桩：
  * 模型网关：`OPS_GATEWAY_BASE_URL`
  * 复核队列：`OPS_REVIEW_QUEUE_BASE_URL`
两者都通过白名单传输层访问，非白名单主机在出网前被拦截。
"""

from __future__ import annotations

from fastapi import FastAPI

from app.ops.router import router as ops_router


def create_app() -> FastAPI:
    app = FastAPI(
        title="会员空间平台 · 运营辅助（无外发守卫）",
        version="1.0.0",
        description=(
            "生成内容只进复核队列，由人工在各渠道自行发布；"
            "ops 包内禁止任何直连外发依赖。"
        ),
    )
    app.include_router(ops_router)

    @app.get("/healthz", tags=["ops"])
    def healthz() -> dict[str, str]:
        return {"status": "ok", "module": "ops"}

    return app


app = create_app()
