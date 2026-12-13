"""用独立数据库和本机网关验证飞书登录。测试客户端不跟随外部跳转。"""
import base64
import hashlib
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import psycopg

from backend.tests import test_auth

APP_ID = "cli_fakefortests123"
SECRET = "fake" * 8
CALLBACK = "http://localhost:8000/api/auth/feishu/callback"
COOKIE = "myagent_feishu"


# 仅在本测试启动的认证服务子进程内替换向飞书换取身份的网络操作。
if os.environ.get("MYAGENT_TEST_FEISHU") == "1":
    from backend.services.auth_service.main import app
    from backend.services.auth_service.service.feishu import FeishuClient, FeishuIdentity

    def fake_exchange(self, code, verifier):
        subject, challenge = code.split("-", 1)
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        if base64.urlsafe_b64encode(digest).rstrip(b"=").decode() != challenge:
            raise ValueError("PKCE challenge mismatch")
        return FeishuIdentity(open_id="ou_" + subject, name=subject,
                              tenant_key="test_tenant", union_id=None)

    patch.object(FeishuClient, "exchange", fake_exchange).start()


class FeishuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 复用临时数据库、密钥、端口及清理逻辑，不让测试发现器重复运行账号测试。
        class Services(test_auth.AccountTests):
            addClassCleanup = cls.addClassCleanup

            @classmethod
            def start_service(cls, module, **settings):
                if module == "backend.services.auth_service.main":
                    (cls.keys / "feishu.env").write_text(
                        f"FEISHU_APP_ID={APP_ID}\nFEISHU_APP_SECRET={SECRET}\n"
                        f"FEISHU_REDIRECT_URI={CALLBACK}\n", encoding="utf-8",
                    )
                    module = "backend.tests.test_feishu"
                    settings["MYAGENT_TEST_FEISHU"] = "1"
                return super().start_service(module, **settings)

        Services.setUpClass()
        cls.gateway, cls.url = Services.gateway, Services.url

    browser = test_auth.AccountTests.browser

    def setUp(self):
        self.client = self.browser()
        self.subject = "desk_" + uuid4().hex[:12]

    def begin(self, client):
        response = client.get("feishu/login")
        self.assertEqual(response.status_code, 302)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertEqual(response.headers["referrer-policy"], "no-referrer")
        redirect = response.headers["location"]
        self.assertNotIn(SECRET, redirect)
        self.assertNotIn(client.cookies[COOKIE], redirect)
        self.assertIn("httponly", response.headers["set-cookie"].lower())
        target = urlsplit(redirect)
        self.assertEqual((target.scheme, target.netloc, target.path),
                         ("https", "accounts.feishu.cn", "/open-apis/authen/v1/authorize"))
        query = parse_qs(target.query)
        self.assertEqual(query["client_id"], [APP_ID])
        self.assertEqual(query["redirect_uri"], [CALLBACK])
        self.assertEqual(query["response_type"], ["code"])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        # 模拟平台将本次 S256 挑战绑定到授权码，换取身份时验证。
        return {"state": query["state"][0],
                "code": self.subject + "-" + query["code_challenge"][0]}

    def callback(self, client, params, error=None):
        response = client.get("feishu/callback", params=params)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["referrer-policy"], "no-referrer")
        suffix = "?auth_error=" + error if error else ""
        self.assertEqual(response.headers["location"], test_auth.ORIGIN + "/" + suffix)
        if error:
            self.assertNotIn(test_auth.ACCESS_COOKIE, client.cookies)
            self.assertNotIn(test_auth.REFRESH_COOKIE, client.cookies)

    def login(self, client):
        self.callback(client, self.begin(client))
        self.assertNotIn(COOKIE, client.cookies)
        self.assertIn(test_auth.ACCESS_COOKIE, client.cookies)
        self.assertIn(test_auth.REFRESH_COOKIE, client.cookies)
        response = client.get("me")
        self.assertEqual(response.status_code, 200)
        return response.json()["user"]

    def test_reuses_identity_without_merging_local_account(self):
        local = self.browser().post("register", json={
            "username": self.subject, "password": test_auth.PASSWORD,
        })
        self.assertEqual(local.status_code, 201)
        user = self.login(self.client)
        self.assertNotEqual(user["id"], local.json()["user"]["id"])
        self.assertEqual(self.client.post("refresh").status_code, 204)
        self.assertEqual(self.client.post("logout").status_code, 204)
        self.assertEqual(self.client.get("me").status_code, 401)
        self.assertEqual(self.login(self.client)["id"], user["id"])
        with psycopg.connect(self.url) as conn:
            rows = conn.execute(
                """SELECT i.user_id, u.register_source, p.user_id
                   FROM auth.user_identities i JOIN auth.users u ON i.user_id=u.id
                   LEFT JOIN auth.user_passwords p ON i.user_id=p.user_id
                   WHERE i.provider='feishu' AND i.app_id=%s AND i.open_id=%s""",
                (APP_ID, "ou_" + self.subject),
            ).fetchall()
        self.assertEqual(rows, [(user["id"], "feishu", None)])

    def test_login_name_follows_session_not_nickname(self):
        # 在临时库中将两个身份关联到同一用户，验证两种登录不会互相覆盖。
        local = self.browser()
        username = "local_" + uuid4().hex[:12]
        credentials = {"username": username, "password": test_auth.PASSWORD}
        uid = local.post("register", json=credentials).json()["user"]["id"]
        with psycopg.connect(self.url) as conn:
            conn.execute("UPDATE auth.users SET nickname='本站昵称' WHERE id=%s", (uid,))
            conn.execute("""INSERT INTO auth.user_identities (user_id, provider, app_id, open_id)
                            VALUES (%s, 'feishu', %s, %s)""", (uid, APP_ID, "ou_" + self.subject))
        expected = {"id": uid, "nickname": "本站昵称", "login_type": "local", "login_name": username}
        self.assertEqual(local.post("logout").status_code, 204)
        self.assertEqual(local.post("login", json=credentials).json()["user"], expected)
        external = {**expected, "login_type": "feishu", "login_name": self.subject}
        self.assertEqual(self.login(self.client), external)
        for client, user in [(self.client, external), (local, expected)]:
            self.assertEqual(client.post("refresh").status_code, 204)
            self.assertEqual(client.get("me").json()["user"], user)

    def test_existing_feishu_session_uses_nickname_until_next_login(self):
        user = self.login(self.client)
        with psycopg.connect(self.url) as conn:
            conn.execute("UPDATE auth.users SET nickname='原昵称' WHERE id=%s", (user["id"],))
            conn.execute("UPDATE auth.user_sessions SET provider_name=NULL WHERE user_id=%s",
                         (user["id"],))
        self.assertEqual(self.client.get("me").json()["user"]["login_name"], "原昵称")
        fresh = self.login(self.browser())
        self.assertEqual(fresh["login_name"], self.subject)
        self.assertEqual(fresh["nickname"], "原昵称")

    def test_state_is_browser_bound_and_single_use(self):
        params = self.begin(self.client)
        other = self.browser()
        self.begin(other)
        self.callback(other, params, "expired")
        replay = self.browser()
        replay.cookies.update(self.client.cookies)
        self.callback(self.client, params)
        self.assertEqual(self.client.get("me").status_code, 200)
        self.callback(replay, params, "expired")

    def test_cancel_consumes_attempt(self):
        params = self.begin(self.client)
        replay = self.browser()
        replay.cookies.update(self.client.cookies)
        self.callback(self.client, {"state": params["state"], "error": "access_denied"},
                      "cancelled")
        self.assertNotIn(COOKIE, self.client.cookies)
        self.callback(replay, params, "expired")

    def test_expired_attempt_is_rejected(self):
        params = self.begin(self.client)
        state_hash = hashlib.sha256(params["state"].encode()).hexdigest()
        with psycopg.connect(self.url) as conn:
            cursor = conn.execute(
                "UPDATE auth.oauth_attempts SET expires_at=now() WHERE state_hash=%s",
                (state_hash,),
            )
            self.assertEqual(cursor.rowcount, 1)
        self.callback(self.client, params, "expired")

    def test_disabled_identity_cannot_sign_in_again(self):
        user = self.login(self.client)
        with psycopg.connect(self.url) as conn:
            conn.execute("UPDATE auth.users SET status='disabled' WHERE id=%s", (user["id"],))
        self.assertEqual(self.client.get("me").status_code, 403)
        other = self.browser()
        self.callback(other, self.begin(other), "disabled")

    def test_concurrent_first_login(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(self.login, [self.client, self.browser()])
        self.assertEqual(first["id"], second["id"])
