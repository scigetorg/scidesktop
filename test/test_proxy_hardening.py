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


def _handler(method="GET", headers=None, *, token_authenticated=False, origin_ok=True, host=None, protocol="https"):
    req = types.SimpleNamespace(method=method, headers=headers or {})
    if host is not None:
        req.host = host
        req.protocol = protocol
    return types.SimpleNamespace(
        request=req,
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

    def test_cookie_post_enforces_same_host_even_when_check_origin_permissive(self):
        fn = proxy_hardening.make_request_headers(strip_cookies=True, label="VS Code")
        # Simulate c.ServerApp.allow_origin = "*" (check_origin returns True).
        _FakeCallContext.set(
            _FakeCallContext.JUPYTER_HANDLER,
            _handler(
                "POST",
                headers={"Origin": "https://evil.example"},
                origin_ok=True,
                host="hub.example",
                protocol="https",
            ),
        )
        with self.assertRaises(_FakeHTTPError) as ctx:
            fn()
        self.assertEqual(ctx.exception.status_code, 403)

        # Default port normalization (:443 == https host) and IPv6 host match.
        _FakeCallContext.set(
            _FakeCallContext.JUPYTER_HANDLER,
            _handler(
                "POST",
                headers={"Origin": "https://hub.example:443"},
                origin_ok=True,
                host="hub.example",
                protocol="https",
            ),
        )
        self.assertEqual(fn()["Cookie"], "")

        _FakeCallContext.set(
            _FakeCallContext.JUPYTER_HANDLER,
            _handler(
                "POST",
                headers={"Origin": "http://[::1]:8888"},
                origin_ok=True,
                host="[::1]:8888",
                protocol="http",
            ),
        )
        self.assertEqual(fn()["Cookie"], "")

        # Malformed Origin must fail closed with 403, not ValueError (500),
        # even when Jupyter's default check_origin() would raise ValueError.
        malformed_handler = _handler(
            "POST",
            headers={"Origin": "http://[::1"},
            origin_ok=True,
            host="hub.example",
            protocol="https",
        )
        malformed_handler.check_origin = lambda: (_ for _ in ()).throw(ValueError("Invalid IPv6 URL"))
        _FakeCallContext.set(_FakeCallContext.JUPYTER_HANDLER, malformed_handler)
        with self.assertRaises(_FakeHTTPError) as ctx:
            fn()
        self.assertEqual(ctx.exception.status_code, 403)

    def test_allow_cookies_filters_request_and_response_cookies(self):
        req_fn = proxy_hardening.make_request_headers(
            {"Connection": "keep-alive"},
            strip_cookies=False,
            allow_cookies=("_token",),
            label="Airflow",
        )
        _FakeCallContext.set(
            _FakeCallContext.JUPYTER_HANDLER,
            _handler(
                "GET",
                headers={"Cookie": "jupyterhub-user-alice=secret; _xsrf=abc; _token=af123"},
            ),
        )
        hdrs = req_fn()
        self.assertEqual(hdrs["Cookie"], "_token=af123")
        self.assertEqual(hdrs["X-XSRFToken"], "")
        self.assertEqual(hdrs["Connection"], "keep-alive")

        class _MultiHeaders:
            def __init__(self, items):
                self._items = list(items)

            def __contains__(self, key):
                return any(k.lower() == key.lower() for k, _ in self._items)

            def __delitem__(self, key):
                self._items = [(k, v) for k, v in self._items if k.lower() != key.lower()]

            def get_list(self, key):
                return [v for k, v in self._items if k.lower() == key.lower()]

            def add(self, key, val):
                self._items.append((key, val))

        rewrite = proxy_hardening.make_rewrite_response(
            strip_set_cookie=False,
            allow_cookies=("_token",),
        )
        multi = _MultiHeaders([
            ("Access-Control-Allow-Origin", "*"),
            ("Set-Cookie", "_token=fresh; Path=/airflow; HttpOnly"),
            ("Set-Cookie", "jupyterhub-user-alice=hijack; Path=/"),
        ])
        rewrite(types.SimpleNamespace(headers=multi))
        self.assertNotIn("Access-Control-Allow-Origin", multi)
        self.assertEqual(multi.get_list("Set-Cookie"), ["_token=fresh; Path=/airflow; HttpOnly"])


if __name__ == "__main__":
    unittest.main()
