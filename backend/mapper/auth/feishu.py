from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.model.auth.account import FeishuIdentity, User


def save_attempt(db: Session, app_id: str, state_hash: str, browser_hash: str, ttl: int) -> None:
    db.execute(text("DELETE FROM auth.oauth_attempts WHERE expires_at <= now()"))
    db.execute(text("""
        INSERT INTO auth.oauth_attempts (state_hash, provider, app_id, browser_hash, expires_at)
        VALUES (:state, 'feishu', :app, :browser, now() + make_interval(secs => :ttl))
    """), {"app": app_id, "state": state_hash, "browser": browser_hash, "ttl": ttl})


def consume_attempt(db: Session, app_id: str, state_hash: str, browser_hash: str) -> bool:
    return db.scalar(text("""
        DELETE FROM auth.oauth_attempts
        WHERE state_hash = :state AND browser_hash = :browser AND provider = 'feishu'
          AND app_id = :app AND expires_at > now()
        RETURNING true
    """), {"app": app_id, "state": state_hash, "browser": browser_hash}) is True


def find_user(db: Session, app_id: str, open_id: str) -> User | None:
    user_id = db.scalar(text("""
        SELECT user_id FROM auth.user_identities
        WHERE provider = 'feishu' AND app_id = :app AND open_id = :openid
        FOR UPDATE
    """), {"app": app_id, "openid": open_id})
    if user_id is None:
        return None
    return db.get(User, user_id, with_for_update=True)


def create_user(db: Session, app_id: str, identity: FeishuIdentity) -> User:
    user = User(nickname=identity.name, register_source="feishu")
    db.add(user)
    db.flush()
    db.execute(text("""
        INSERT INTO auth.user_identities (user_id, provider, app_id, open_id, tenant_key, union_id)
        VALUES (:uid, 'feishu', :app, :openid, :tenant, :unionid)
    """), {"uid": user.id, "app": app_id, "openid": identity.open_id,
           "tenant": identity.tenant_key, "unionid": identity.union_id})
    return user
