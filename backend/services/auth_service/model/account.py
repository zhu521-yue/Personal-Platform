import re
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, ConfigDict, SecretStr, field_validator
from sqlalchemy import BigInteger, DateTime, Identity, MetaData, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    username: str
    password: SecretStr

    @field_validator("username")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        name = value.strip()
        if not re.fullmatch(r"[a-zA-Z0-9_]{4,32}", name):
            raise ValueError("Invalid username")
        return name.lower()

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: SecretStr) -> SecretStr:
        password = value.get_secret_value()
        if not password:
            raise ValueError("Missing password")
        password.encode("utf-8", "strict")
        return value


class Registration(Login):
    @field_validator("password")
    @classmethod
    def check_length(cls, value: SecretStr) -> SecretStr:
        if not 8 <= len(value.get_secret_value()) <= 128:
            raise ValueError("Invalid password length")
        return value


@dataclass(frozen=True)
class FeishuIdentity:
    open_id: str
    name: str
    tenant_key: str | None = None
    union_id: str | None = None


class Base(DeclarativeBase):
    metadata = MetaData(schema="auth")


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    nickname: Mapped[str]
    register_source: Mapped[str] = mapped_column(server_default=text("'local'"))
    status: Mapped[str] = mapped_column(server_default=text("'active'"))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class Password(Base):
    __tablename__ = "user_passwords"
    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    username: Mapped[str]
    password_hash: Mapped[str]


class Device(Base):
    __tablename__ = "user_sessions"
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    login_type: Mapped[str] = mapped_column(server_default=text("'local'"))
    provider_name: Mapped[str | None]
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    session_id: Mapped[int] = mapped_column(BigInteger)
    token_hash: Mapped[str]
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
