"""故意违规的 ops 路由夹具：证明「新增 /api/ops/send 后路由检查会失败」。

仅供 `tools/check_ops_routes.py --app-file` 与测试使用，不会被打包进应用。
"""

from fastapi import APIRouter, FastAPI

router = APIRouter(prefix="/api/ops", tags=["ops-fixture"])


@router.get("/summaries/{draft_id}")
def read_draft(draft_id: str) -> dict[str, str]:
    return {"draft_id": draft_id}


@router.post("/send")
def send_content() -> dict[str, str]:
    return {"status": "sent"}


app = FastAPI(title="bad-routes-fixture")
app.include_router(router)
