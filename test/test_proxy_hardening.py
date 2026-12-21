#!/usr/bin/env python3
"""Unit tests for components/startup/rootfs/opt/scidesktop/proxy_hardening.py."""

import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "components/startup/rootfs/opt/scidesktop"))

import proxy_hardening  # noqa: E402


class _FakeHTTPError(Exception):
    def __init__(self, status_code, log_message=""):
        super().__init__(f"HTTP {status_code}: {log_message}")
        self.status_code = status_code
        self.log_message = log_message


class _FakeCallContext:
    JUPYTER_HANDLER = "JUPYTER_HANDLER"
    _value = None

    @classmethod
    def get(cls, key):
        return cls._value if key == cls.JUPYTER_HANDLER else None

    @classmethod
    def set(cls, key, value):
        if key == cls.JUPYTER_HANDLER:
            cls._value = value


def _handler(method="GET", headers=None, *, token_authenticated=False, origin_ok=True):
    return types.SimpleNamespace(
        request=types.SimpleNamespace(method=method, headers=headers or {}),
        token_authenticated=token_authenticated,
        check_origin=lambda: origin_ok,
    )


class ProxyHardeningTests(unittest.TestCase):
    def setUp(self):
        self.fake_modules = {
            "tornado": types.ModuleType("tornado"),
            "tornado.web": types.SimpleNamespace(HTTPError=_FakeHTTPError),
            "jupyter_server": types.ModuleType("jupyter_server"),
            "jupyter_server.base": types.ModuleType("jupyter_server.base"),
            "jupyter_server.base.call_context": types.SimpleNamespace(CallContext=_FakeCallContext),
        }
        self._patcher = patch.dict(sys.modules, self.fake_modules)
        self._patcher.start()

    def tearDown(self):
        _FakeCallContext.set(_FakeCallContext.JUPYTER_HANDLER, None)
        self._patcher.stop()

    def test_safe_methods_allowed_and_strip_cookies(self):
        fn = proxy_hardening.make_request_headers(
            {"Authorization": "Bearer secret"},
            strip_cookies=True,
            label="Test",
        )
        for method in ("GET", "HEAD", "OPTIONS"):
            _FakeCallContext.set(_FakeCallContext.JUPYTER_HANDLER, _handler(method, origin_ok=False))
            hdrs = fn()
            self.assertEqual(hdrs["Authorization"], "Bearer secret")
            self.assertEqual(hdrs["Cookie"], "")
            self.assertEqual(hdrs["X-XSRFToken"], "")

    def test_cookie_post_without_origin_rejected(self):
        fn = proxy_hardening.make_request_headers(strip_cookies=True, label="Test")
        _FakeCallContext.set(_FakeCallContext.JUPYTER_HANDLER, _handler("POST", headers={}, origin_ok=True))
        with self.assertRaises(_FakeHTTPError) as ctx:
            fn()
        self.assertEqual(ctx.exception.status_code, 403)

    def test_cookie_post_cross_origin_rejected(self):
        fn = proxy_hardening.make_request_headers(strip_cookies=False, label="Airflow")
        _FakeCallContext.set(
            _FakeCallContext.JUPYTER_HANDLER,
            _handler("POST", headers={"Origin": "https://evil.example"}, origin_ok=False),
        )
        with self.assertRaises(_FakeHTTPError) as ctx:
            fn()
        self.assertEqual(ctx.exception.status_code, 403)

    def test_cookie_post_same_origin_allowed(self):
        fn = proxy_hardening.make_request_headers(strip_cookies=False, label="Airflow")
        _FakeCallContext.set(
            _FakeCallContext.JUPYTER_HANDLER,
            _handler("POST", headers={"Origin": "https://hub.example"}, origin_ok=True),
        )
        hdrs = fn()
        self.assertNotIn("Cookie", hdrs)
        self.assertEqual(hdrs["X-XSRFToken"], "")

    def test_token_authenticated_post_allowed_without_origin(self):
        fn = proxy_hardening.make_request_headers(strip_cookies=True, label="MLflow")
        _FakeCallContext.set(
            _FakeCallContext.JUPYTER_HANDLER,
            _handler("POST", headers={}, token_authenticated=True, origin_ok=False),
        )
        hdrs = fn()
        self.assertEqual(hdrs["Cookie"], "")
        self.assertEqual(hdrs["X-XSRFToken"], "")

    def test_missing_handler_fails_closed(self):
        fn = proxy_hardening.make_request_headers(label="Test")
        _FakeCallContext.set(_FakeCallContext.JUPYTER_HANDLER, None)
        with self.assertRaises(RuntimeError):
            fn()

    def test_rewrite_response_strips_headers(self):
        strip_both = proxy_hardening.make_rewrite_response(strip_set_cookie=True)
        resp = types.SimpleNamespace(headers={
            "Access-Control-Allow-Origin": "*",
            "Set-Cookie": "sid=abc",
            "Content-Type": "text/html",
        })
        strip_both(resp)
        self.assertNotIn("Access-Control-Allow-Origin", resp.headers)
        self.assertNotIn("Set-Cookie", resp.headers)
        self.assertEqual(resp.headers["Content-Type"], "text/html")

        keep_cookie = proxy_hardening.make_rewrite_response(strip_set_cookie=False)
        resp2 = types.SimpleNamespace(headers={
            "Access-Control-Allow-Origin": "*",
            "Set-Cookie": "_token=xyz",
        })
        keep_cookie(resp2)
        self.assertNotIn("Access-Control-Allow-Origin", resp2.headers)
        self.assertEqual(resp2.headers["Set-Cookie"], "_token=xyz")


if __name__ == "__main__":
    unittest.main()
