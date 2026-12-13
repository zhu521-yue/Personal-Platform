"""仅开放已实现的账号和工作台接口。服务地址、转发路径和身份头由网关控制。"""

import logging
import re
from collections import Counter, deque
from contextlib import asynccontextmanager
from http.cookiejar import CookieJar, DefaultCookiePolicy
from time import monotonic
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.common.config import (
    ACCESS_COOKIE,
    AUTH_ORIGIN,
    FRONTEND_ORIGIN,
    GATEWAY_SECRET,
    REFRESH_COOKIE,
    WORKSPACE_ORIGIN,
)
from backend.common.security import read_public_key, verify_access

logger = logging.getLogger("uvicorn.error")
MAX_BODY = 16 * 1024
TOKEN = re.compile(r"[A-Za-z0-9._~=-]{1,4096}")
PREFIX = "/api/auth"
ME = f"{PREFIX}/me"
FEED = "/api/workspace/feed"
CREDENTIAL_ROUTES = {f"{PREFIX}/login", f"{PREFIX}/register"}
FEISHU_LOGIN = f"{PREFIX}/feishu/login"
FEISHU_CALLBACK = f"{PREFIX}/feishu/callback"
FEISHU_AUTHORIZE = "https://accounts.feishu.cn/open-apis/authen/v1/authorize"
FEISHU_COOKIE = "myagent_feishu"
LOGIN_PAGE = FRONTEND_ORIGIN + "/"
ERROR_PAGES = {
    LOGIN_PAGE + "?auth_error=" + reason
    for reason in ("failed", "cancelled", "expired", "conflict", "disabled", "unavailable",
                   "forbidden", "verification")
}


class SourceLimit:
    """单个网关进程内的滑动窗口，来源取实际连接端点。"""

    def __init__(self):
        self.events: deque[tuple[float, str]] = deque()
        self.counts: Counter[str] = Counter()

    def allow(self, host: str) -> bool:
        now = monotonic()
        while self.events and self.events[0][0] <= now - 60:
            _, previous = self.events.popleft()
            self.counts[previous] -= 1
            if not self.counts[previous]:
                del self.counts[previous]
        if self.counts[host] >= 60:
            return False
        self.events.append((now, host))
        self.counts[host] += 1
        return True


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.public_key = read_public_key()
    app.state.limit = SourceLimit()
    app.state.feishu_limit = SourceLimit()
    # 共享连接池，但禁止客户端存储任何上游 Cookie，防止不同浏览器串号。
    jar = CookieJar(policy=DefaultCookiePolicy(allowed_domains=[]))
    async with httpx.AsyncClient(
        cookies=jar, trust_env=False, follow_redirects=False,
        timeout=httpx.Timeout(8.0, connect=2.0),
    ) as client:
        app.state.client = client
        yield


app = FastAPI(lifespan=lifespan, redirect_slashes=False, openapi_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


@app.middleware("http")
async def record_result(request: Request, call_next):
    started = monotonic()
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    template = getattr(request.scope.get("route"), "path", "<unmatched>")
    logger.info("%s %s %d %.1fms", request.method, template, response.status_code,
                (monotonic() - started) * 1000)
    return response


def trusted_origin(request: Request) -> bool:
    origins = request.headers.getlist("origin")
    if origins:
        return origins == [FRONTEND_ORIGIN]
    referers = request.headers.getlist("referer")
    if len(referers) != 1 or any(ord(c) <= 32 for c in referers[0]):
        return False
    try:
        url = urlsplit(referers[0])
    except ValueError:
        return False
    return f"{url.scheme}://{url.netloc}" == FRONTEND_ORIGIN


def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"code": code, "message": message}, status_code=status)


def unavailable() -> JSONResponse:
    return error(503, "SERVICE_UNAVAILABLE", "登录服务暂时不可用，请稍后重试。")


def copy_cookies(upstream: httpx.Response, response: Response) -> None:
    # 保留每条 Cookie 的路径和过期时间，不能合并带 Expires 的多个 Set-Cookie。
    for key, value in upstream.headers.raw:
        if key.lower() == b"set-cookie":
            response.raw_headers.append((b"set-cookie", value))


def redirect(location: str, status: int = 303) -> Response:
    return Response(status_code=status, headers={"Location": location, "Referrer-Policy": "no-referrer"})


@app.get(FEISHU_LOGIN)
@app.get(FEISHU_CALLBACK)
async def feishu_proxy(request: Request) -> Response:
    path = request.scope["route"].path
    headers = {"X-Gateway-Secret": GATEWAY_SECRET}
    params = {}
    if path == FEISHU_LOGIN:
        host = request.client.host if request.client else "unknown"
        if not request.app.state.feishu_limit.allow(host):
            return redirect(LOGIN_PAGE + "?auth_error=unavailable")
    else:
        # 只传授权流程所需的单值参数及浏览器绑定凭证，目标地址由服务端决定。
        if len(request.scope["query_string"]) > 8192:
            return redirect(LOGIN_PAGE + "?auth_error=failed")
        for name, limit in (("state", 512), ("code", 2048), ("error", 128)):
            values = request.query_params.getlist(name)
            if not values:
                continue
            if len(values) != 1 or len(values[0]) > limit:
                return redirect(LOGIN_PAGE + "?auth_error=failed")
            params[name] = values[0]
        if "code" in params and "error" in params:
            return redirect(LOGIN_PAGE + "?auth_error=failed")
        binding = request.cookies.get(FEISHU_COOKIE, "")
        if TOKEN.fullmatch(binding):
            headers["Cookie"] = f"{FEISHU_COOKIE}={binding}"

    outgoing = httpx.Request("GET", AUTH_ORIGIN + path, headers=headers, params=params)
    if path == FEISHU_CALLBACK:
        # 认证服务还要换取令牌并查询飞书身份，仅放宽本次回调的读取时限。
        outgoing.extensions["timeout"] = httpx.Timeout(8.0, connect=2.0, read=25.0).as_dict()
    try:
        upstream = await request.app.state.client.send(outgoing)
    except httpx.HTTPError:
        return redirect(LOGIN_PAGE + "?auth_error=unavailable")

    # 只有发起请求能跳到飞书，回调只回本站。禁止传回上游正文、任意跳转或原始报错。
    location = upstream.headers.get("location", "")
    if upstream.status_code == 302 and path == FEISHU_LOGIN:
        allowed = (location.startswith(FEISHU_AUTHORIZE + "?") and "#" not in location
                   and location.isascii() and location.isprintable())
    elif upstream.status_code == 303:
        allowed = location in ERROR_PAGES or (path == FEISHU_CALLBACK and location == LOGIN_PAGE)
    else:
        allowed = False
    if not allowed:
        return redirect(LOGIN_PAGE + "?auth_error=failed")
    response = redirect(location, upstream.status_code)
    copy_cookies(upstream, response)
    return response


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post(f"{PREFIX}/login")
@app.post(f"{PREFIX}/register")
@app.post(f"{PREFIX}/refresh")
@app.post(f"{PREFIX}/logout")
@app.get(ME)
async def auth_proxy(request: Request) -> Response:
    return await forward_auth(request, request.scope["route"].path)


async def forward_auth(request: Request, path: str) -> Response:
    if request.method == "POST" and not trusted_origin(request):
        return error(403, "ORIGIN_DENIED", "请求来源未获允许。")

    # 仅按接口需要传递本站 Cookie，不转发浏览器提供的身份头或查询字符串。
    headers = {"X-Gateway-Secret": GATEWAY_SECRET}
    expected_user_id = None
    if path in CREDENTIAL_ROUTES:
        host = request.client.host if request.client else "unknown"
        if not request.app.state.limit.allow(host):
            return error(429, "TOO_MANY_REQUESTS", "尝试过于频繁，请稍后重试。")
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            return error(415, "INVALID_INPUT", "请使用 JSON 格式提交。")
        headers["Content-Type"] = "application/json"
    else:
        access = request.cookies.get(ACCESS_COOKIE, "")
        refresh = request.cookies.get(REFRESH_COOKIE, "")
        if path == ME:
            try:
                expected_user_id = int(verify_access(access, request.app.state.public_key)["sub"])
            except ValueError:
                return error(401, "UNAUTHENTICATED", "请重新登录。")
        cookies = []
        if path != f"{PREFIX}/refresh" and TOKEN.fullmatch(access):
            cookies.append(f"{ACCESS_COOKIE}={access}")
        if path != ME and TOKEN.fullmatch(refresh):
            cookies.append(f"{REFRESH_COOKIE}={refresh}")
        if cookies:
            headers["Cookie"] = "; ".join(cookies)

    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY:
            return error(413, "PAYLOAD_TOO_LARGE", "请求内容过大。")
        body.extend(chunk)

    # 显式构造独立的 Request，不合并客户端的 Cookie 或重放浏览器原始请求头。
    outgoing = httpx.Request(
        request.method, AUTH_ORIGIN + path, headers=headers,
        content=bytes(body) if path in CREDENTIAL_ROUTES else None,
    )
    try:
        upstream = await request.app.state.client.send(outgoing)
    except httpx.HTTPError:
        return unavailable()
    if upstream.status_code >= 500 or upstream.is_redirect:
        return unavailable()
    if expected_user_id is not None and upstream.status_code == 200:
        # 认证服务还要确认会话未撤销、账号未停用，且返回的是本次 JWT 对应的用户。
        try:
            user_id = upstream.json()["user"]["id"]
        except (ValueError, KeyError, TypeError):
            return unavailable()
        if type(user_id) is not int or user_id != expected_user_id:
            return unavailable()
    response = Response(content=upstream.content, status_code=upstream.status_code)
    copy_cookies(upstream, response)
    for key, value in upstream.headers.raw:
        if key.lower() in (b"content-type", b"retry-after"):
            response.raw_headers.append((key.lower(), value))
    return response


@app.get(FEED)
async def workspace_feed(request: Request) -> Response:
    identity = await forward_auth(request, ME)
    if identity.status_code != 200:
        if identity.status_code in (401, 403, 413):
            return identity
        return unavailable()

    # 领域动态对所有已登录用户相同。工作台服务只需要内部凭证。
    outgoing = httpx.Request("GET", WORKSPACE_ORIGIN + FEED,
                             headers={"X-Gateway-Secret": GATEWAY_SECRET})
    try:
        upstream = await request.app.state.client.send(outgoing)
        if upstream.status_code == 200 and isinstance(upstream.json(), dict):
            return Response(content=upstream.content, media_type="application/json")
    except (httpx.HTTPError, ValueError):
        pass
    return error(503, "SERVICE_UNAVAILABLE", "领域动态暂时不可用，请稍后重试。")
