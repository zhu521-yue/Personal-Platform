import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRIVATE_DIR = Path(os.getenv("MYAGENT_PRIVATE_DIR", ROOT / ".local"))
FRONTEND_ORIGIN = os.getenv("MYAGENT_FRONTEND_ORIGIN", "http://localhost:3000").rstrip("/")
AUTH_ORIGIN = os.getenv("MYAGENT_AUTH_ORIGIN", "http://127.0.0.1:8001").rstrip("/")
WORKSPACE_ORIGIN = os.getenv("MYAGENT_WORKSPACE_ORIGIN", "http://127.0.0.1:8009").rstrip("/")
ACCESS_COOKIE = "myagent_at"
REFRESH_COOKIE = "myagent_rt"
SECURE_COOKIE = FRONTEND_ORIGIN.startswith("https://")
ACCESS_SECONDS = int(os.getenv("MYAGENT_ACCESS_SECONDS", "300"))
SESSION_SECONDS = 7 * 86400

if not 1 <= ACCESS_SECONDS <= 300:
    raise ValueError("MYAGENT_ACCESS_SECONDS must be in [1, 300]")

secret_file = PRIVATE_DIR / "gateway.key"
GATEWAY_SECRET = secret_file.read_text(encoding="ascii").strip() if secret_file.exists() else ""


def require_keys() -> None:
    if len(GATEWAY_SECRET) < 32:
        raise RuntimeError("Missing gateway key. Run python -m backend.setup_db first.")
