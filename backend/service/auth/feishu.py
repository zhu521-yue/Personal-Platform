"""飞书网页授权。第三方令牌仅在换取用户身份的这次调用中使用。"""
import base64
import hashlib
import logging
import re
import secrets
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlsplit

import httpx
from dotenv import dotenv_values

from backend.common.config import PRIVATE_DIR
from backend.mapper.auth import feishu as mapper
from backend.model.auth.account import FeishuIdentity

from .accounts import AccountService, LoginResult
from .credentials import digest

AUTHORIZE = "https://accounts.feishu.cn/open-apis/authen/v1/authorize"
# 当前网页授权流程配合 v3 会返回 20049，参见 larksuite/oapi-sdk-go#230。
# 固定使用支持 S256 的 v2 JSON 接口，不重试授权码，不移除 PKCE 校验。
TOKEN = "https://open.feishu.cn/open-apis/authen/v2/oauth/token"
USER_INFO = "https://open.feishu.cn/open-apis/authen/v1/user_info"
ATTEMPT_TTL = 300
RANDOM_VALUE = re.compile(r"[A-Za-z0-9_-]{43}")
logger = logging.getLogger("uvicorn.error")


class AuthorizationError(Exception):
    """只给浏览器返回本站定义的错误码。"""


def checked_response(response: httpx.Response, stage: str) -> dict:
    try:
        payload = response.json()
    except ValueError:
        payload = None
    code = payload.get("code") if isinstance(payload, dict) else None
    # 只输出诊断所需的固定阶段和数字，避免把响应正文中的令牌或身份带入日志。
    logger.info("Feishu %s HTTP=%d code=%s", stage, response.status_code,
                code if type(code) is int else "missing")
    if response.status_code >= 500 or response.status_code == 429:
        raise AuthorizationError("unavailable")
    if not isinstance(payload, dict):
        raise AuthorizationError("failed")
    if code in (20008, 20009, 20010, 20021, 20022, 20023, 20066, 20068):
        raise AuthorizationError("forbidden")
    if code in (20003, 20004, 20005, 20065):
        raise AuthorizationError("expired")
    if code in (20048, 20069):
        raise AuthorizationError("unavailable")
    if code == 20049:
        raise AuthorizationError("verification")
    if response.status_code != 200 or type(code) is not int or code != 0:
        raise AuthorizationError("failed")
    return payload


def parse_identity(data: dict) -> FeishuIdentity:
    if not isinstance(data, dict):
        raise AuthorizationError("failed")
    open_id = data.get("open_id")
    if not isinstance(open_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,256}", open_id):
        raise AuthorizationError("failed")
    name = data.get("name")
    name = name.strip()[:100] if isinstance(name, str) else ""
    tenant, union = data.get("tenant_key"), data.get("union_id")
    for value in (tenant, union):
        if value is not None and (not isinstance(value, str) or len(value) > 256 or "\0" in value):
            raise AuthorizationError("failed")
    return FeishuIdentity(open_id, name.replace("\0", "") or "飞书用户", tenant, union)


@dataclass(frozen=True)
class FeishuClient:
    app_id: str
    secret: str = field(repr=False)
    redirect_uri: str

    @classmethod
    def from_config(cls) -> "FeishuClient | None":
        try:
            config = dotenv_values(PRIVATE_DIR / "feishu.env", encoding="utf-8-sig", interpolate=False)
            app_id = config.get("FEISHU_APP_ID") or ""
            secret = config.get("FEISHU_APP_SECRET") or ""
            uri = config.get("FEISHU_REDIRECT_URI") or ""
            parsed = urlsplit(uri)
            if (not re.fullmatch(r"cli_[A-Za-z0-9_-]{1,128}", app_id)
                    or not secret.strip() or not parsed.hostname or parsed.username is not None
                    or parsed.query or parsed.fragment or parsed.path != "/api/auth/feishu/callback"
                    or (parsed.scheme != "https" and
                        uri != "http://localhost:8000/api/auth/feishu/callback")):
                return None
            return cls(app_id, secret, uri)
        except (OSError, ValueError):
            # 飞书配置缺失或格式异常不影响已有账号登录。
            return None

    def authorization_url(self, state: str, verifier: str) -> str:
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        return AUTHORIZE + "?" + urlencode({
            "client_id": self.app_id, "redirect_uri": self.redirect_uri,
            "response_type": "code", "state": state, "prompt": "consent",
            "code_challenge": challenge.rstrip(b"=").decode("ascii"),
            "code_challenge_method": "S256",
        })

    def exchange(self, code: str, verifier: str) -> FeishuIdentity:
        # 固定飞书官方端点，禁止重定向和自动重试。服务端不持久化飞书访问凭证。
        stage = "token"
        try:
            with httpx.Client(trust_env=False, follow_redirects=False,
                              timeout=httpx.Timeout(5, connect=3)) as client:
                payload = checked_response(client.post(TOKEN, json={
                    "grant_type": "authorization_code",
                    "client_id": self.app_id, "client_secret": self.secret,
                    "code": code, "redirect_uri": self.redirect_uri, "code_verifier": verifier,
                }, headers={"Content-Type": "application/json; charset=utf-8"}), stage)
                token = payload.get("access_token")
                if not isinstance(token, str) or not re.fullmatch(r"[!-~]+", token):
                    logger.warning("Feishu token response missing a usable access token")
                    raise AuthorizationError("failed")
                stage = "user_info"
                profile = checked_response(client.get(USER_INFO, headers={
                    "Authorization": "Bearer " + token,
                }), stage)
                stage = "identity"
                return parse_identity(profile.get("data"))
        except AuthorizationError as exc:
            logger.warning("Feishu %s rejected (%s)", stage, str(exc))
            raise
        except httpx.HTTPError as exc:
            logger.warning("Feishu %s network failure: %s", stage, type(exc).__name__)
            raise AuthorizationError("unavailable") from None
        except ValueError:
            logger.warning("Feishu %s invalid response", stage)
            raise AuthorizationError("failed") from None


class FeishuLogin:
    def __init__(self, accounts: AccountService):
        self.accounts = accounts
        self.client = FeishuClient.from_config()

    def begin(self) -> tuple[str, str]:
        if not self.client:
            raise AuthorizationError("unavailable")
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with self.accounts.sessions.begin() as db:
            mapper.save_attempt(db, self.client.app_id, digest(state), digest(verifier), ATTEMPT_TTL)
        return self.client.authorization_url(state, verifier), verifier

    def finish(self, state: str, verifier: str, code: str, error: str) -> LoginResult:
        if not self.client:
            raise AuthorizationError("unavailable")
        if not RANDOM_VALUE.fullmatch(state) or not RANDOM_VALUE.fullmatch(verifier):
            raise AuthorizationError("expired")
        # 原子消费且先提交，授权取消或调用飞书超时也不能再次使用同一授权流程。
        with self.accounts.sessions.begin() as db:
            if not mapper.consume_attempt(db, self.client.app_id, digest(state), digest(verifier)):
                raise AuthorizationError("expired")
        if error == "access_denied" and not code:
            raise AuthorizationError("cancelled")
        if error or not re.fullmatch(r"[A-Za-z0-9_-]{1,2048}", code):
            logger.warning("Feishu callback did not contain a usable code")
            raise AuthorizationError("failed")
        identity = self.client.exchange(code, verifier)
        return self.accounts.login_feishu(self.client.app_id, identity)
