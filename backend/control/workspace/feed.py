"""已登录用户的工作台领域动态接口。"""
import secrets

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from backend.common.config import GATEWAY_SECRET

router = APIRouter(prefix="/api/workspace")


@router.get("/feed")
async def feed(request: Request):
    supplied = request.headers.get("X-Gateway-Secret", "").encode("utf-8")
    if not GATEWAY_SECRET or not secrets.compare_digest(supplied, GATEWAY_SECRET.encode()):
        return JSONResponse({"code": "GATEWAY_REQUIRED", "message": "请通过网关访问。"}, status_code=403)
    return JSONResponse(request.app.state.feed.response(), headers={"Cache-Control": "no-store"})
