import logging
import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from backend.common.config import GATEWAY_SECRET, require_keys
from backend.service.auth.accounts import AccountError, AccountService
from backend.service.auth.feishu import FeishuLogin

from .accounts import router as accounts_router
from .feishu import router as feishu_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    require_keys()
    with AccountService.open() as accounts:
        app.state.accounts = accounts
        app.state.feishu = FeishuLogin(accounts)
        yield


app = FastAPI(lifespan=lifespan, redirect_slashes=False, openapi_url=None)
app.include_router(accounts_router)
app.include_router(feishu_router)


def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"code": code, "message": message}, status_code=status)


@app.middleware("http")
async def gateway_only(request: Request, call_next):
    supplied = request.headers.get("X-Gateway-Secret", "").encode("utf-8")
    if request.url.path != "/health" and not secrets.compare_digest(supplied, GATEWAY_SECRET.encode()):
        return error(403, "GATEWAY_REQUIRED", "请通过网关访问。")
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(AccountError)
async def account_error(_: Request, exc: AccountError):
    return error(exc.status, exc.code, exc.message)


@app.exception_handler(RequestValidationError)
async def invalid_input(_: Request, exc: RequestValidationError):
    # 默认错误详情可能包含用户提交的密码。
    return error(422, "INVALID_INPUT", "请检查账号和密码格式。")


@app.exception_handler(SQLAlchemyError)
async def storage_error(_: Request, exc: SQLAlchemyError):
    logging.getLogger("uvicorn.error").error("Storage failure: %s", type(exc).__name__)
    return error(503, "SERVICE_UNAVAILABLE", "登录服务暂时不可用。")


@app.get("/health")
def health():
    return {"status": "ok"}
