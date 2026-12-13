from datetime import datetime

from sqlalchemy import case, select, text
from sqlalchemy.orm import Session

from backend.model.auth.account import Device, Password, RefreshToken, User


def create_account(db: Session, name: str, encoded: str) -> User:
    user = User(nickname=name)
    db.add(user)
    db.flush()
    db.add(Password(user_id=user.id, username=name, password_hash=encoded))
    db.flush()
    return user


def credentials(db: Session, name: str) -> Password | None:
    return db.scalar(select(Password).where(Password.username == name))


def account(db: Session, user_id: int, *, lock: bool = False) -> User:
    return db.get(User, user_id, with_for_update=lock)


def new_device(db: Session, user_id: int, expires: datetime, login_type: str,
               provider_name: str | None) -> Device:
    device = Device(user_id=user_id, expires_at=expires, login_type=login_type,
                    provider_name=provider_name)
    db.add(device)
    db.flush()
    return device


def save_refresh(db: Session, device: Device, digest: str) -> None:
    # 更新旧记录后再插入，遵守每台设备只有一个未消费凭证的部分唯一索引。
    db.flush()
    db.add(RefreshToken(session_id=device.id, token_hash=digest, expires_at=device.expires_at))


def lock_refresh(db: Session, digest: str) -> tuple[Device, RefreshToken] | None:
    # 同一会话的续期与退出按会话行串行化。拿到锁后重新读凭证，看到并发事务的消费结果。
    session_id = db.scalar(text("""
        SELECT s.id FROM auth.user_sessions s
        JOIN auth.refresh_tokens r ON r.session_id = s.id
        WHERE r.token_hash = :digest FOR UPDATE OF s
    """), {"digest": digest})
    if session_id is None:
        return None
    token = db.scalar(select(RefreshToken).where(
        RefreshToken.token_hash == digest
    ).with_for_update())
    return db.get(Device, session_id), token


def session_user(db: Session, user_id: int, session_id: int) -> tuple[User, str, str | None] | None:
    # 同一个用户可以通过不同渠道登录。显示名由当前会话决定，不按注册来源猜测。
    login_name = case((Device.login_type == "local", Password.username), else_=Device.provider_name)
    query = select(User, Device.login_type, login_name).join(
        Device, Device.user_id == User.id
    ).outerjoin(Password, Password.user_id == User.id).where(
        Device.id == session_id, User.id == user_id, Device.revoked_at.is_(None),
        Device.expires_at > text("now()"),
    )
    return db.execute(query).tuples().one_or_none()


def find_device(db: Session, session_id: int, user_id: int) -> Device | None:
    return db.scalar(select(Device).where(
        Device.id == session_id, Device.user_id == user_id,
    ).with_for_update())
