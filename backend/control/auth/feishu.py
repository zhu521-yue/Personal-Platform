from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse

from backend.common.config import FRONTEND_ORIGIN
from backend.service.auth.accounts import AccountError
from backend.service.auth.feishu import ATTEMPT_TTL, AuthorizationError

from .accounts import cookie_options, write_tokens

PREFIX = "/api/auth/feishu"
COOKIE = "myagent_feishu"
router = APIRouter(prefix=PREFIX)


def landing(error: str = "") -> RedirectResponse:
    target = FRONTEND_ORIGIN + "/"
    if error:
        target += "?auth_error=" + error
    return RedirectResponse(target, status_code=303)


@router.get("/login")
def login(request: Request) -> Response:
    try:
        url, verifier = request.app.state.feishu.begin()
    except AuthorizationError as exc:
        return landing(str(exc))
    response = RedirectResponse(url, status_code=302)
    response.set_cookie(COOKIE, verifier, path=PREFIX, max_age=ATTEMPT_TTL, **cookie_options)
    return response


@router.get("/callback")
def callback(request: Request, state: str = "", code: str = "", error: str = "") -> Response:
    try:
        result = request.app.state.feishu.finish(state, request.cookies.get(COOKIE, ""), code, error)
    except AuthorizationError as exc:
        if str(exc) == "expired":
            # 旧标签页的过期回调不能清除另一个标签页刚发起的授权。
            return landing("expired")
        response = landing(str(exc))
    except AccountError as exc:
        response = landing("disabled" if exc.code == "ACCOUNT_DISABLED" else "failed")
    else:
        response = write_tokens(landing(), result.tokens)
    response.delete_cookie(COOKIE, path=PREFIX, **cookie_options)
    return response
