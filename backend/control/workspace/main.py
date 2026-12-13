"""工作台首页只接收来自网关的读取请求。"""
import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI

from backend.common.config import require_keys
from backend.service.workspace.feed import Feed

from .feed import router as feed_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    require_keys()
    app.state.feed = Feed()
    worker = asyncio.create_task(app.state.feed.run())
    try:
        yield
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker


app = FastAPI(lifespan=lifespan, redirect_slashes=False, openapi_url=None)
app.include_router(feed_router)


@app.get("/health")
async def health():
    return {"status": "ok"}
