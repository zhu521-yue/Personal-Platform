"""模拟飞书 HTTPS 响应，校验令牌交换与身份解析。"""
import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx

from backend.services.auth_service.service import feishu


class FeishuClientTests(unittest.TestCase):
    def setUp(self):
        self.client = feishu.FeishuClient(
            "cli_testonly", "test-secret", "http://localhost:8000/api/auth/feishu/callback"
        )

    def exchange(self, *responses):
        self.requests = []
        pending = iter(responses)

        def handler(request):
            self.requests.append(request)
            response = next(pending)
            if isinstance(response, Exception):
                raise response
            return response

        transport = httpx.MockTransport(handler)
        with patch.object(feishu.httpx, "Client", return_value=httpx.Client(transport=transport)):
            return self.client.exchange("trial_code", "a" * 43)

    def test_token_and_user_info(self):
        result = self.exchange(
            httpx.Response(200, json={"code": 0, "access_token": "sample-token"}),
            httpx.Response(200, json={"code": 0, "data": {
                "open_id": "ou_demo", "tenant_key": "test_tenant", "name": " 飞书测试 ",
            }}),
        )
        self.assertEqual(result, feishu.FeishuIdentity("ou_demo", "飞书测试", "test_tenant"))
        token, info = self.requests
        self.assertEqual((token.method, str(token.url)),
                         ("POST", "https://open.feishu.cn/open-apis/authen/v2/oauth/token"))
        self.assertEqual(token.headers["content-type"], "application/json; charset=utf-8")
        self.assertEqual(json.loads(token.content), {
            "client_id": "cli_testonly", "client_secret": "test-secret",
            "redirect_uri": self.client.redirect_uri, "code_verifier": "a" * 43,
            "grant_type": "authorization_code", "code": "trial_code",
        })
        self.assertEqual((info.method, str(info.url)), ("GET", feishu.USER_INFO))
        self.assertEqual(info.headers["Authorization"], "Bearer sample-token")

    def test_pkce_against_rfc7636_appendix_b(self):
        verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
        url = self.client.authorization_url("test-state", verifier)
        query = parse_qs(urlsplit(url).query)
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["code_challenge"], ["E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"])
        self.assertNotIn(verifier, url)

    def test_pkce_failure_is_not_retried_or_logged_with_secrets(self):
        with self.assertLogs("uvicorn.error", level="INFO") as logs:
            with self.assertRaisesRegex(feishu.AuthorizationError, "^verification$"):
                self.exchange(httpx.Response(400, json={
                    "code": 20049, "error_description": "private-information",
                }))
        self.assertEqual(len(self.requests), 1)
        recorded = "\n".join(logs.output)
        self.assertIn("token HTTP=400 code=20049", recorded)
        for value in ("private-information", "trial_code", self.client.secret, "a" * 43):
            self.assertNotIn(value, recorded)

    def test_no_profile_query_after_failure(self):
        for response, expected in [
            (httpx.Response(400, json={"code": 20009}), "forbidden"),
            (httpx.Response(400, json={"code": 20010}), "forbidden"),
            (httpx.Response(400, json={"code": 20004}), "expired"),
            (httpx.Response(400, json={"code": 20002, "error": "private"}), "failed"),
            (httpx.Response(200, json={"code": 0}), "failed"),
            (httpx.Response(302, headers={"Location": "https://example.org/"}), "failed"),
            (httpx.Response(503), "unavailable"),
            (httpx.ReadTimeout("network"), "unavailable"),
        ]:
            with self.subTest(reason=expected):
                with self.assertRaises(feishu.AuthorizationError) as failure:
                    self.exchange(response)
                self.assertEqual(str(failure.exception), expected)
                self.assertEqual(len(self.requests), 1)

    def test_missing_identity_rejected(self):
        for data in [None, {}, {"name": "existing"}, {"open_id": " "}, {"open_id": 123}]:
            with self.assertRaises(feishu.AuthorizationError):
                self.exchange(
                    httpx.Response(200, json={"code": 0, "access_token": "sample-token"}),
                    httpx.Response(200, json={"code": 0, "data": data}),
                )
