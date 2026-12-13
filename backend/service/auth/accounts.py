from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Lock
from time import monotonic

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from backend.common.config import SESSION_SECONDS
from backend.common.security import read_public_key, verify_access
from backend.mapper.auth import accounts as mapper
from backend.mapper.auth import feishu
from backend.mapper.auth.database import session_factory
from backend.model.auth.account import Device, FeishuIdentity, Login, Registration, User

from .credentials import Passwords, Signer, Tokens, digest


class AccountError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message


def unauthenticated() -> AccountError:
    return AccountError(401, "UNAUTHENTICATED", "登录已失效，请重新登录。")


def disabled() -> AccountError:
    return AccountError(403, "ACCOUNT_DISABLED", "账号已停用，请联系管理员。")


def profile(user: User, login_type: str, login_name: str | None) -> dict:
    return {"user": {
        "id": user.id, "nickname": user.nickname,
        "login_type": login_type, "login_name": login_name or user.nickname,
    }}


@dataclass(frozen=True)
class LoginResult:
    profile: dict
    tokens: Tokens


class LoginLimit:
    """单进程按规范化账号计数，验证前占位，成功后清除。"""

    def __init__(self):
        self._lock = Lock()
        self._attempts: dict[str, list[float]] = {}

    def check(self, username: str) -> None:
        with self._lock:
            now = monotonic()
            for name in list(self._attempts):
                if self._attempts[name][-1] <= now - 60:
                    del self._attempts[name]
            recent = [t for t in self._attempts.get(username, []) if t > now - 60]
            if len(recent) >= 10:
                raise AccountError(429, "TOO_MANY_REQUESTS", "尝试过于频繁，请稍后重试。")
            self._attempts[username] = recent + [now]

    def reset(self, username: str) -> None:
        with self._lock:
            self._attempts.pop(username, None)


class AccountService:
    def __init__(self, sessions: sessionmaker):
        self.sessions = sessions
        self.public_key = read_public_key()
        self.signer = Signer()
        self.passwords = Passwords()
        self.limit = LoginLimit()

    @classmethod
    @contextmanager
    def open(cls):
        with session_factory() as sessions:
            yield cls(sessions)

    def _issue(self, db: Session, device: Device, now: datetime) -> Tokens:
        tokens = self.signer.issue(device, now)
        mapper.save_refresh(db, device, digest(tokens.refresh))
        return tokens

    def _start(self, db: Session, user: User, login_type: str, login_name: str) -> LoginResult:
        if user.status != "active":
            raise disabled()
        now = datetime.now(UTC)
        user.last_login_at = user.updated_at = now
        device = mapper.new_device(db, user.id, now + timedelta(seconds=SESSION_SECONDS),
                                   login_type, None if login_type == "local" else login_name)
        return LoginResult(profile(user, login_type, login_name), self._issue(db, device, now))

    def register(self, data: Registration) -> LoginResult:
        encoded = self.passwords.encode(data.password.get_secret_value())
        try:
            with self.sessions.begin() as db:
                user = mapper.create_account(db, data.username, encoded)
                return self._start(db, user, "local", data.username)
        except IntegrityError as exc:
            if exc.orig.diag.constraint_name == "uq_local_username":
                raise AccountError(409, "USERNAME_TAKEN", "该账号已注册。") from None
            raise

    def login(self, data: Login) -> LoginResult:
        self.limit.check(data.username)
        # 哈希校验在数据库连接归还后执行，避免慢操作占用连接和行锁。
        with self.sessions() as db:
            record = mapper.credentials(db, data.username)
        if not self.passwords.valid(record.password_hash if record else None,
                                    data.password.get_secret_value()):
            raise AccountError(401, "INVALID_CREDENTIALS", "账号或密码错误。")
        with self.sessions.begin() as db:
            user = mapper.account(db, record.user_id, lock=True)
            if user is None:
                raise unauthenticated()
            result = self._start(db, user, "local", record.username)
        self.limit.reset(data.username)
        return result

    def login_feishu(self, app_id: str, identity: FeishuIdentity) -> LoginResult:
        with self.sessions.begin() as db:
            user = feishu.find_user(db, app_id, identity.open_id)
            if user is None:
                try:
                    with db.begin_nested():
                        user = feishu.create_user(db, app_id, identity)
                except IntegrityError as exc:
                    # 另一个浏览器刚完成首次注册，回滚本次建号后复用已绑定的用户。
                    if exc.orig.diag.constraint_name != "uq_provider_identity":
                        raise
                    user = feishu.find_user(db, app_id, identity.open_id)
                    if user is None:
                        raise
            return self._start(db, user, "feishu", identity.name)

    def current(self, access: str) -> dict:
        try:
            claims = verify_access(access, self.public_key)
        except ValueError:
            raise unauthenticated() from None
        with self.sessions() as db:
            current = mapper.session_user(db, int(claims["sub"]), int(claims["sid"]))
            if current is None:
                raise unauthenticated()
            user, login_type, login_name = current
            if user.status != "active":
                raise disabled()
            return profile(user, login_type, login_name)

    def refresh(self, raw: str) -> Tokens:
        if not raw:
            raise unauthenticated()
        with self.sessions.begin() as db:
            pair = mapper.lock_refresh(db, digest(raw))
            if not pair:
                raise unauthenticated()
            device, token = pair
            now = datetime.now(UTC)
            if device.revoked_at or int(device.expires_at.timestamp()) <= int(now.timestamp()):
                raise unauthenticated()
            if token.used_at or token.expires_at <= now:
                failure = unauthenticated()
            elif mapper.account(db, device.user_id).status != "active":
                failure = disabled()
            else:
                token.used_at = now
                return self._issue(db, device, now)
            # 先提交撤销再返回失败，否则重放旧凭证时撤销也会被回滚。
            device.revoked_at = now
        raise failure

    def logout(self, raw: str, access: str) -> None:
        with self.sessions.begin() as db:
            pair = mapper.lock_refresh(db, digest(raw)) if raw else None
            if pair:
                device = pair[0]
            else:
                try:
                    claims = verify_access(access, self.public_key)
                except ValueError:
                    return
                device = mapper.find_device(db, int(claims["sid"]), int(claims["sub"]))
            if device and not device.revoked_at:
                device.revoked_at = datetime.now(UTC)
