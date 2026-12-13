from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from backend.common.config import ACCESS_COOKIE, REFRESH_COOKIE, SECURE_COOKIE
from backend.model.auth.account import Login, Registration
from backend.service.auth.accounts import LoginResult
from backend.service.auth.credentials import Tokens

router = APIRouter(prefix="/api/auth")
cookie_options = {"httponly": True, "secure": SECURE_COOKIE, "samesite": "lax"}


def write_tokens(response: Response, tokens: Tokens) -> Response:
    response.set_cookie(ACCESS_COOKIE, tokens.access, path="/api",
                        max_age=tokens.access_age, **cookie_options)
    response.set_cookie(REFRESH_COOKIE, tokens.refresh, path="/api/auth",
                        max_age=tokens.refresh_age, **cookie_options)
    return response


def signed_in(result: LoginResult, status: int) -> Response:
    return write_tokens(JSONResponse(result.profile, status_code=status), result.tokens)


@router.post("/register", status_code=201)
def register(request: Request, data: Registration):
    return signed_in(request.app.state.accounts.register(data), 201)


@router.post("/login")
def login(request: Request, data: Login):
    return signed_in(request.app.state.accounts.login(data), 200)


@router.get("/me")
def me(request: Request):
    return request.app.state.accounts.current(request.cookies.get(ACCESS_COOKIE, ""))


@router.post("/refresh", status_code=204)
def refresh(request: Request):
    tokens = request.app.state.accounts.refresh(request.cookies.get(REFRESH_COOKIE, ""))
    return write_tokens(Response(status_code=204), tokens)


@router.post("/logout", status_code=204)
def logout(request: Request):
    request.app.state.accounts.logout(
        request.cookies.get(REFRESH_COOKIE, ""), request.cookies.get(ACCESS_COOKIE, "")
    )
    response = Response(status_code=204)
    response.delete_cookie(ACCESS_COOKIE, path="/api", **cookie_options)
    response.delete_cookie(REFRESH_COOKIE, path="/api/auth", **cookie_options)
    return response
