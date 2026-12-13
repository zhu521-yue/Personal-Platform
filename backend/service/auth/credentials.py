import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime
from threading import BoundedSemaphore

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import VerifyMismatchError
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from backend.common.config import ACCESS_SECONDS, PRIVATE_DIR
from backend.common.security import ALGORITHM, AUDIENCE, ISSUER
from backend.model.auth.account import Device


class Passwords:
    """限制并发哈希的内存消耗；账号不存在时仍执行一次等价验证。"""

    def __init__(self):
        self.hasher = PasswordHasher(type=Type.ID, time_cost=3, memory_cost=65536, parallelism=2)
        self.limit = BoundedSemaphore(4)
        self.dummy = self.encode(secrets.token_urlsafe())

    def encode(self, password: str) -> str:
        with self.limit:
            return self.hasher.hash(password)

    def valid(self, encoded: str | None, password: str) -> bool:
        with self.limit:
            try:
                return self.hasher.verify(encoded or self.dummy, password) and encoded is not None
            except VerifyMismatchError:
                return False


def digest(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True, repr=False)
class Tokens:
    access: str
    refresh: str
    access_age: int
    refresh_age: int


class Signer:
    def __init__(self):
        self.key = load_pem_private_key((PRIVATE_DIR / "private.pem").read_bytes(), password=None)

    def issue(self, device: Device, now: datetime) -> Tokens:
        issued = int(now.timestamp())
        expires = int(device.expires_at.timestamp())
        access_exp = min(issued + ACCESS_SECONDS, expires)
        token = jwt.encode(
            {
                "iss": ISSUER, "aud": AUDIENCE, "sub": str(device.user_id),
                "sid": str(device.id), "iat": issued, "exp": access_exp,
                "jti": secrets.token_urlsafe(16),
            },
            self.key, algorithm=ALGORITHM, headers={"typ": "at+jwt"},
        )
        return Tokens(token, secrets.token_urlsafe(32), access_exp - issued, expires - issued)
