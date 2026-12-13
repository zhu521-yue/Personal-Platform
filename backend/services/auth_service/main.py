import logging
import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from backend.common.config import GATEWAY_SECRET, require_keys
from backend.setup_db import database_url
from .controller.accounts import router
from .controller.feishu import router as feishu_router
from .service.accounts import AccountError, AccountService
from .service.feishu import FeishuLogin


@asynccontextmanager
async def lifespan(app: FastAPI):
    require_keys()
    url = make_url(database_url()).set(drivername="postgresql+psycopg")
    engine = create_engine(url, pool_pre_ping=True, pool_timeout=4,
                           connect_args={"connect_timeout": 4}, hide_parameters=True)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT id FROM auth.users LIMIT 0"))
        app.state.accounts = AccountService(sessionmaker(engine))
        app.state.feishu = FeishuLogin(app.state.accounts)
        yield
    finally:
        engine.dispose()


app = FastAPI(lifespan=lifespan, redirect_slashes=False, openapi_url=None)
app.include_router(router)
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
