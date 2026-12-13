"""Local bootstrap. The gateway never imports database configuration or signing keys."""
import os
import secrets
from pathlib import Path
from urllib.parse import quote

import psycopg
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from dotenv import dotenv_values

from backend.common.config import PRIVATE_DIR, ROOT


def local_database_url(name: str = "myagent") -> str:
    password = os.getenv("MYAGENT_PG_PASSWORD") or dotenv_values(
        ROOT / "docker" / ".env", interpolate=False
    ).get("MYAGENT_PG_PASSWORD")
    if not password:
        raise RuntimeError("Set MYAGENT_PG_PASSWORD or configure docker/.env.")
    return f"postgresql://myagent:{quote(password, safe='')}@127.0.0.1:5432/{quote(name, safe='')}"


def database_url() -> str:
    return os.getenv("MYAGENT_DATABASE_URL") or local_database_url()


def init_schema(url: str) -> None:
    with psycopg.connect(url, connect_timeout=5) as conn:
        for script in ("001_accounts.sql", "002_feishu.sql", "003_session_provider_name.sql"):
            conn.execute((ROOT / "backend/sql/auth" / script).read_text(encoding="utf-8"))


def _write_once(path: Path, data: bytes) -> None:
    with path.open("xb") as f:
        if os.name != "nt":
            path.chmod(0o600)
        f.write(data)


def init_keys() -> None:
    PRIVATE_DIR.mkdir(mode=0o700, exist_ok=True)
    private = PRIVATE_DIR / "private.pem"
    public = PRIVATE_DIR / "public.pem"
    gateway = PRIVATE_DIR / "gateway.key"
    if not private.exists():
        if public.exists():
            raise RuntimeError("Restore the matching private key before starting.")
        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        _write_once(private, key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ))
    key = serialization.load_pem_private_key(private.read_bytes(), password=None)
    expected = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    if not public.exists():
        _write_once(public, expected)
    elif public.read_bytes() != expected:
        raise RuntimeError("JWT key pair does not match.")
    if not gateway.exists():
        _write_once(gateway, secrets.token_urlsafe(48).encode("ascii"))


def main() -> None:
    init_keys()
    init_schema(database_url())
    print("Local signing keys and PostgreSQL auth schema ready.")


if __name__ == "__main__":
    main()
