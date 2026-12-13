"""从项目根运行 python -m unittest discover -s backend/tests -v。

使用本机项目的 Compose PostgreSQL、临时数据库、临时签名密钥和独立的服务端口。
"""
import hashlib
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

import httpx
import jwt
import psycopg

from backend import setup_db
from backend.common.config import ACCESS_COOKIE, REFRESH_COOKIE, ROOT

ORIGIN = "http://localhost:3000"
PASSWORD = "  test 密码  "


def stop_process(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


class AccountTests(unittest.TestCase):
    @classmethod
    def start_service(cls, module, **settings):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", module + ":app", "--host", "127.0.0.1",
             "--port", str(port), "--no-access-log", "--no-proxy-headers", "--log-level", "warning"],
            cwd=ROOT,
            env={**os.environ, "MYAGENT_PRIVATE_DIR": str(cls.keys),
                 "MYAGENT_FRONTEND_ORIGIN": ORIGIN, "MYAGENT_ACCESS_SECONDS": "300",
                 **settings},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        cls.addClassCleanup(stop_process, process)
        deadline = time.monotonic() + 25
        with httpx.Client(trust_env=False, timeout=1) as client:
            while time.monotonic() < deadline and process.poll() is None:
                try:
                    if client.get(origin + "/health").status_code == 200:
                        return origin
                except httpx.TransportError:
                    pass
                time.sleep(0.1)
        raise RuntimeError(f"{module} 未能在测试端口启动，请检查依赖和配置。")

    @classmethod
    def setUpClass(cls):
        key_dir = tempfile.TemporaryDirectory(prefix="myagent_test_")
        cls.addClassCleanup(key_dir.cleanup)
        cls.keys = Path(key_dir.name)
        with patch.object(setup_db, "PRIVATE_DIR", cls.keys):
            setup_db.init_keys()

        name = "myagent_test_" + uuid4().hex
        cls.url = setup_db.local_database_url(name)
        compose = ["docker", "compose", "-f", "docker/compose.yaml", "exec", "-T", "postgres"]
        subprocess.run([*compose, "createdb", "-U", "postgres", "-O", "myagent", name],
                       cwd=ROOT, check=True)
        # 仅建库成功后登记清理。清理按后进先出执行，两个服务会先于测试库关闭。
        cls.addClassCleanup(subprocess.run, [*compose, "dropdb", "-U", "postgres", name],
                            cwd=ROOT, check=True)
        setup_db.init_schema(cls.url)
        cls.auth = cls.start_service("backend.services.auth_service.main",
                                     MYAGENT_DATABASE_URL=cls.url)
        cls.gateway = cls.start_service("backend.gateway.main", MYAGENT_AUTH_ORIGIN=cls.auth)

    def browser(self):
        client = httpx.Client(base_url=self.gateway + "/api/auth/", timeout=10,
                              trust_env=False, headers={"Origin": ORIGIN})
        self.addCleanup(client.close)
        return client

    def setUp(self):
        self.client = self.browser()
        self.account = {"username": "demo_" + uuid4().hex[:12], "password": PASSWORD}

    def register(self):
        response = self.client.post("register", json=self.account)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(set(response.json()), {"user"})
        self.assertEqual(set(response.json()["user"]), {"id", "nickname", "login_type", "login_name"})
        self.assertEqual(response.json()["user"]["login_type"], "local")
        self.assertEqual(response.json()["user"]["login_name"], self.account["username"].strip().lower())
        self.assertIn("no-store", response.headers["cache-control"])
        cookies = response.headers.get_list("set-cookie")
        self.assertEqual(len(cookies), 2)
        for cookie in cookies:
            self.assertTrue("httponly" in cookie.lower() and "samesite=lax" in cookie.lower())
        self.assertEqual({c.name: c.path for c in self.client.cookies.jar},
                         {ACCESS_COOKIE: "/api", REFRESH_COOKIE: "/api/auth"})
        return response.json()["user"]

    def test_registration_and_login(self):
        self.account["username"] = "  Demo_01 "
        user = self.register()
        self.assertEqual(self.client.get("me").json(), {"user": user})
        refresh = self.client.cookies[REFRESH_COOKIE]
        with psycopg.connect(self.url) as conn:
            username, password_hash, digest = conn.execute(
                """SELECT p.username, p.password_hash, r.token_hash
                   FROM auth.user_passwords p
                   JOIN auth.user_sessions s USING (user_id)
                   JOIN auth.refresh_tokens r ON r.session_id=s.id
                   WHERE p.user_id=%s""", (user["id"],)
            ).fetchone()
        self.assertEqual(username, "demo_01")
        self.assertTrue(password_hash.startswith("$argon2id$"))
        self.assertTrue(digest == hashlib.sha256(refresh.encode()).hexdigest())
        other = self.browser()
        self.assertEqual(other.get("me").status_code, 401)
        wrong = other.post("login", json={"username": username, "password": PASSWORD.strip()})
        absent = other.post("login", json={"username": "does_not_exist", "password": PASSWORD})
        self.assertEqual((wrong.status_code, absent.status_code), (401, 401))
        self.assertEqual(wrong.json(), absent.json())
        self.assertFalse(other.cookies)
        self.assertEqual(other.post("login", json={**self.account, "username": username}).status_code, 200)
        self.assertEqual(other.get("me").json(), {"user": user})

    def test_account_boundaries(self):
        for username, password in [("abc", PASSWORD), ("x" * 33, PASSWORD),
                                   ("a b c", PASSWORD), ("test", "x" * 7), ("test", "x" * 129)]:
            with self.subTest(username=username, length=len(password)):
                res = self.client.post("register", json={"username": username, "password": password})
                self.assertEqual(res.status_code, 422)
                self.assertFalse(password in res.text)
        for size, length in [(4, 8), (32, 128)]:
            self.account = {"username": "x" * size, "password": "身" * length}
            self.register()

    def test_concurrent_duplicate_registration(self):
        def register(name):
            with httpx.Client(base_url=self.gateway, trust_env=False, timeout=10) as client:
                return client.post("/api/auth/register", headers={"Origin": ORIGIN},
                                   json={"username": name, "password": PASSWORD}).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(register, ["Race_01", "  race_01  "]), [201, 409])
        with psycopg.connect(self.url) as conn:
            orphans = conn.execute(
                """SELECT count(*) FROM auth.users u
                   LEFT JOIN auth.user_passwords p ON p.user_id=u.id WHERE p.user_id IS NULL"""
            ).fetchone()[0]
        self.assertEqual(orphans, 0)

    def test_logout_is_idempotent_and_isolated(self):
        self.register()
        other = self.browser()
        self.assertEqual(other.post("login", json=self.account).status_code, 200)
        saved = self.browser()
        saved.cookies.update(self.client.cookies)
        self.assertEqual(self.client.post("logout").status_code, 204)
        self.assertFalse(self.client.cookies)
        self.assertEqual(self.client.post("logout").status_code, 204)
        self.assertEqual(saved.get("me").status_code, 401)
        self.assertEqual(saved.post("refresh").status_code, 401)
        self.assertEqual(other.get("me").status_code, 200)

    def test_logout_without_refresh_cookie(self):
        self.register()
        saved = self.browser()
        saved.cookies.update(self.client.cookies)
        del self.client.cookies[REFRESH_COOKIE]
        self.assertEqual(self.client.post("logout").status_code, 204)
        self.assertFalse(self.client.cookies)
        self.assertEqual(saved.get("me").status_code, 401)
        self.assertEqual(saved.post("refresh").status_code, 401)

    def test_concurrent_refresh_uses_token_once(self):
        self.register()
        other = self.browser()
        other.cookies.update(self.client.cookies)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda c: c.post("refresh").status_code, [self.client, other]))
        self.assertCountEqual(results, [204, 401])
        # 第二次消费同一凭证意味着重放，必须撤销整个设备会话。
        self.assertEqual(self.client.get("me").status_code, 401)
        self.assertEqual(other.get("me").status_code, 401)

    def test_refresh_rotation_and_replay_revocation(self):
        self.register()
        old = self.browser()
        old.cookies.update(self.client.cookies)
        self.assertEqual(self.client.post("refresh").status_code, 204)
        for key in (ACCESS_COOKIE, REFRESH_COOKIE):
            self.assertTrue(self.client.cookies[key] != old.cookies[key])
        self.assertEqual(self.client.get("me").status_code, 200)
        self.assertEqual(old.post("refresh").status_code, 401)
        self.assertEqual(self.client.get("me").status_code, 401)
        self.assertEqual(self.client.post("refresh").status_code, 401)

    def test_access_token_validation(self):
        self.register()
        token = self.client.cookies[ACCESS_COOKIE]
        claims = jwt.decode(token, (self.keys / "public.pem").read_bytes(), algorithms=["RS256"],
                            audience="myagent-api", issuer="myagent-auth")
        prefix, signature = token.rsplit(".", 1)
        tampered = prefix + "." + ("B" if signature.startswith("A") else "A") + signature[1:]
        now = int(time.time())
        expired = jwt.encode({**claims, "iat": now - 301, "exp": now - 1},
                             (self.keys / "private.pem").read_bytes(),
                             algorithm="RS256", headers={"typ": "at+jwt"})
        for invalid in (tampered, expired):
            self.assertEqual(self.client.get("me", headers={
                "Cookie": f"{ACCESS_COOKIE}={invalid}",
            }).status_code, 401)
        del self.client.cookies[ACCESS_COOKIE]
        self.assertEqual(self.client.post("refresh").status_code, 204)
        self.assertEqual(self.client.get("me").status_code, 200)

    def test_disabled_user(self):
        user = self.register()
        with psycopg.connect(self.url) as conn:
            conn.execute("UPDATE auth.users SET status='disabled' WHERE id=%s", (user["id"],))
        self.assertEqual(self.client.get("me").status_code, 403)
        self.assertIn(self.client.post("refresh").status_code, (401, 403))
        self.assertEqual(self.client.post("login", json=self.account).status_code, 403)

    def test_failed_logins_share_normalized_limit(self):
        self.register()
        other = self.browser()
        name = self.account["username"]
        for username in [name, " " + name.upper() + " "] * 5:
            result = other.post("login", json={"username": username, "password": "wrong"})
            self.assertEqual(result.status_code, 401)
        self.assertEqual(other.post("login", json=self.account).status_code, 429)
        self.assertFalse(other.cookies)
        self.assertEqual(self.client.get("me").status_code, 200)

    def test_gateway_and_request_format(self):
        direct = self.client.post(self.auth + "/api/auth/register", json=self.account)
        self.assertEqual(direct.status_code, 403)
        self.assertEqual(direct.json()["code"], "GATEWAY_REQUIRED")
        self.assertEqual(self.client.post("login", data=self.account).status_code, 415)
        headers = {"Content-Type": "application/json"}
        bad = self.client.post("login", headers=headers, content=b'{"password":"incomplete"')
        self.assertEqual(bad.status_code, 422)
        self.assertNotIn("incomplete", bad.text)
        large = self.client.post("login", headers=headers, content=b" " * 16385)
        self.assertEqual(large.status_code, 413)
        self.assertFalse(self.client.cookies)

    def test_browser_origin_and_preflight(self):
        preflight = self.client.options("login", headers={
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        })
        self.assertIn(preflight.status_code, (200, 204))
        self.assertEqual(preflight.headers["access-control-allow-origin"], ORIGIN)
        self.assertEqual(preflight.headers["access-control-allow-credentials"], "true")
        del self.client.headers["Origin"]
        for headers in [{}, {"Origin": "null"}, {"Origin": "http://localhost:3100", "Referer": ORIGIN}]:
            self.assertEqual(self.client.post("register", json=self.account, headers=headers).status_code, 403)
        self.client.headers["Referer"] = ORIGIN + "/"
        self.register()
