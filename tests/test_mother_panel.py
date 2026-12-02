# Developer: Yusuf Al-Hamzi (email not supplied)
import io
import json
import unittest

from core.mother_panel import APP_ID, MotherPanelClient, MotherPanelConfig, MotherPanelError


class FakeHeaders(dict):
    def get(self, key, default=None):
        return super().get(key, default)


class FakeResponse:
    def __init__(self, body, content_type="application/json"):
        self.headers = FakeHeaders({"Content-Type": content_type})
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.body


class FakeOpener:
    def __init__(self, response=None):
        self.response = response or FakeResponse(b'{"ok":true}')
        self.request = None
        self.timeout = None

    def open(self, request, timeout):
        self.request, self.timeout = request, timeout
        return self.response


class MotherPanelClientTests(unittest.TestCase):
    def setUp(self):
        self.opener = FakeOpener()
        self.client = MotherPanelClient(MotherPanelConfig("https://mother.example.test", 3),
                                        app_token_provider=lambda: "x-test",
                                        opener=self.opener)

    def test_request_is_json_scoped_and_has_unique_request_id(self):
        result = self.client.request("auth_login", method="POST", payload={"email": "u@example.test"})
        request = self.opener.request
        self.assertIn("/api/v1/auth/login?app_id=14", request.full_url)
        self.assertEqual(request.get_header("X-app-token"), "x-test")
        self.assertTrue(request.get_header("X-request-id"))
        self.assertEqual(json.loads(request.data.decode("utf-8"))["app_id"], APP_ID)
        self.assertEqual(request.get_header("Content-type"), "application/json; charset=utf-8")
        self.assertEqual(result["ok"], True)
        self.assertEqual(self.opener.timeout, 3)

    def test_mismatched_app_id_and_unlisted_routes_are_rejected(self):
        with self.assertRaisesRegex(MotherPanelError, "app_id"):
            self.client.request("status", query={"app_id": 99})
        with self.assertRaisesRegex(MotherPanelError, "allowlist"):
            self.client.request("../../admin")
        self.assertIsNone(self.opener.request)

    def test_control_requires_admin_session_header_and_allowlisted_op(self):
        self.client.control("users", session_token="s-test")
        self.assertIn("op=users", self.opener.request.full_url)
        self.assertEqual(self.opener.request.get_header("X-session-token"), "s-test")
        with self.assertRaisesRegex(MotherPanelError, "session token"):
            self.client.control("users", session_token="")
        with self.assertRaisesRegex(MotherPanelError, "Unsupported control"):
            self.client.control("github_token", session_token="not-used")
        with self.assertRaisesRegex(MotherPanelError, "Unsupported control"):
            self.client.control("drop_database", session_token="not-used")

    def test_rejects_html_responses_and_http_configuration(self):
        self.client._opener = FakeOpener(FakeResponse(b"<html>no</html>", "text/html"))
        with self.assertRaisesRegex(MotherPanelError, "not JSON"):
            self.client.request("status")
        no_tls = MotherPanelClient(MotherPanelConfig("http://insecure.example"), lambda: "token", FakeOpener())
        with self.assertRaisesRegex(MotherPanelError, "HTTPS"):
            no_tls.request("status")

    def test_no_request_when_parent_token_provider_is_absent(self):
        client = MotherPanelClient(MotherPanelConfig("https://mother.example.test"), None, self.opener)
        self.assertFalse(client.configured)
        with self.assertRaisesRegex(MotherPanelError, "provider"):
            client.request("status")
        self.assertIsNone(self.opener.request)


if __name__ == "__main__":
    unittest.main()

# End developer signature: Yusuf Al-Hamzi (email not supplied)
