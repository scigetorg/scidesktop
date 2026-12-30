#!/usr/bin/env python3
"""Checkout unit tests for components/t3-code scigent.ai presentation and proxy invariants."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import types
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent
T3_LIB = REPO / "components" / "t3-code" / "rootfs" / "opt" / "t3-code" / "lib"
T3_CONFIG = (
    REPO
    / "components"
    / "t3-code"
    / "rootfs"
    / "etc"
    / "scidesktop"
    / "jupyter_server_config.d"
    / "t3-code.py"
)
T3_DOCKERFILE = REPO / "components" / "t3-code" / "Dockerfile"

sys.path.insert(0, str(T3_LIB))
import t3_code_proxy as proxy  # noqa: E402


SAMPLE_SHELL = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <link rel="icon" href="/favicon.ico" sizes="48x48" />
    <link rel="apple-touch-icon" href="/apple-touch-icon.png" />
    <link rel="manifest" href="/manifest.webmanifest" />
    <title>T3 Code (Beta)</title>
    <script type="module" crossorigin src="/assets/index-abc123.js"></script>
    <link rel="modulepreload" crossorigin href="/assets/preload-helper-def456.js">
  </head>
  <body>
    <div id="root">
      <div id="boot-shell">
        <div id="boot-shell-card" aria-label="T3 Code splash screen">
          <img id="boot-shell-logo" src="/apple-touch-icon.png" alt="T3 Code" />
        </div>
      </div>
    </div>
  </body>
</html>
""".encode("utf-8")

SAMPLE_MANIFEST = json.dumps({
    "id": "/",
    "name": "T3 Code",
    "short_name": "T3 Code",
    "start_url": "/",
    "scope": "/",
    "display": "standalone",
    "background_color": "#161616",
    "theme_color": "#161616",
    "icons": [
        {"src": "/favicon-32x32.png", "sizes": "32x32", "type": "image/png"},
        {"src": "/icon-192x192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
    ],
}).encode("utf-8")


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


class ScigentPresentationTests(unittest.TestCase):
    def test_brand_svg_is_valid_self_contained_vector(self):
        raw = proxy.ICON.read_text(encoding="utf-8")
        root = ET.fromstring(raw)
        self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")
        self.assertEqual(root.attrib.get("viewBox"), "0 0 24 24")
        self.assertEqual(root.attrib.get("width"), "24")
        self.assertEqual(root.attrib.get("height"), "24")
        self.assertNotIn("jp-icon3", raw)
        self.assertNotIn("<script", raw.lower())
        self.assertNotIn("javascript:", raw.lower())
        self.assertNotIn("http://www.w3.org/1999/xlink", raw)
        # Visual badge elements give consistent contrast in light and dark themes.
        tags = [child.tag.rsplit("}", 1)[-1] for child in root]
        self.assertIn("rect", tags)
        self.assertIn("path", tags)

    def test_launcher_entry_metadata_and_config_wiring(self):
        saved = proxy._reservation
        try:
            entry = proxy.server_entry()
        finally:
            if proxy._reservation is not saved:
                for held in proxy._reservation:
                    held.close()
                proxy._reservation = saved
        self.assertEqual(proxy.ROUTE, "t3-code")
        self.assertFalse(entry["new_browser_tab"])
        self.assertIs(entry["rewrite_response"], proxy.rewrite_response)
        self.assertIs(entry["request_headers_override"], proxy.request_headers)
        launcher = entry["launcher_entry"]
        self.assertTrue(launcher["enabled"])
        self.assertEqual(launcher["title"], "scigent.ai")
        self.assertEqual(launcher["category"], "Scidesktop")
        self.assertEqual(launcher["icon_path"], str(proxy.ICON))

        config_src = T3_CONFIG.read_text(encoding="utf-8")
        self.assertIn("c.ServerProxy.servers.update(", config_src)
        self.assertNotIn("c.ServerProxy.servers =", config_src)

    def test_upstream_license_and_attribution_preserved_in_dockerfile(self):
        dockerfile = T3_DOCKERFILE.read_text(encoding="utf-8")
        self.assertIn("/opt/t3-code/app/LICENSE", dockerfile)
        self.assertIn('grep -q "MIT License" /opt/t3-code/app/LICENSE', dockerfile)
        self.assertNotIn("third-party-licenses.json", dockerfile)

    def test_rewrite_client_brands_shell_and_keeps_all_urls_under_prefix(self):
        for prefix in ("/t3-code/", "/user/alice/t3-code/", "/hub/user/bob/scigent/"):
            rewritten = proxy.rewrite_client(
                SAMPLE_SHELL, "text/html; charset=utf-8", "/", prefix
            ).decode("utf-8")
            self.assertIn("<title>scigent.ai</title>", rewritten)
            self.assertNotIn("T3 Code (Beta)", rewritten)
            self.assertIn(
                f'<link rel="icon" type="image/svg+xml" href="{prefix}scigent.svg" />',
                rewritten,
            )
            self.assertNotIn("favicon.ico", rewritten)
            self.assertNotIn("apple-touch-icon", rewritten)
            self.assertIn('aria-label="scigent.ai splash screen"', rewritten)
            self.assertIn(
                f'<img id="boot-shell-logo" src="{prefix}scigent.svg" alt="scigent.ai" />',
                rewritten,
            )
            self.assertIn('crossorigin="use-credentials"', rewritten)
            self.assertIn(f"const prefix = {json.dumps(prefix)}", rewritten)
            self.assertIn("window.__t3CodeFormatTitle", rewritten)
            local = re.findall(r'(?:src|href)="(/(?!/)[^"]*)"', rewritten)
            self.assertTrue(local)
            self.assertTrue(
                all(url.startswith(prefix) for url in local),
                f"unprefixed URLs for {prefix}: {local}",
            )

    def test_rewrite_client_leaves_user_html_previews_untouched(self):
        preview = b"<html><head><title>User Report</title></head><body>hi</body></html>"
        for path in ("/api/files/report.html", "/report.html"):
            self.assertIs(
                proxy.rewrite_client(preview, "text/html", path, "/user/alice/t3-code/"),
                preview,
            )

    def test_rewrite_client_brands_web_manifest_for_prefix(self):
        prefix = "/user/alice/t3-code/"
        rewritten = proxy.rewrite_client(
            SAMPLE_MANIFEST, "application/manifest+json", "/manifest.webmanifest", prefix
        )
        manifest = json.loads(rewritten.decode("utf-8"))
        self.assertEqual(manifest["name"], "scigent.ai")
        self.assertEqual(manifest["short_name"], "scigent.ai")
        self.assertEqual(manifest["id"], prefix)
        self.assertEqual(manifest["start_url"], prefix)
        self.assertEqual(manifest["scope"], prefix)
        self.assertEqual(
            manifest["icons"],
            [{
                "src": f"{prefix}scigent.svg",
                "sizes": "any",
                "type": "image/svg+xml",
                "purpose": "any",
            }],
        )
        bad = b"not-json"
        self.assertIs(
            proxy.rewrite_client(bad, "application/manifest+json", "/manifest.webmanifest", prefix),
            bad,
        )

    def test_rewrite_response_serves_tab_icon_and_preserves_security_headers(self):
        icon_bytes = proxy.ICON.read_bytes()
        for upstream_code in (200, 404, 503):
            resp = types.SimpleNamespace(
                code=upstream_code,
                reason="Upstream",
                body=b"<html>fallback</html>",
                headers={
                    "Content-Type": "text/html",
                    "Access-Control-Allow-Origin": "https://evil.example",
                    "Set-Cookie": "t3_session=secret",
                    "ETag": '"stale"',
                    "Last-Modified": "Mon, 01 Jan 2026 00:00:00 GMT",
                },
            )
            proxy.rewrite_response(resp, "/scigent.svg?v=1", types.SimpleNamespace(method="GET"))
            self.assertEqual(resp.code, 200)
            self.assertEqual(resp.body, icon_bytes)
            self.assertEqual(resp.headers["Content-Type"], "image/svg+xml; charset=utf-8")
            self.assertEqual(resp.headers["Content-Security-Policy"], "default-src 'none'; sandbox")
            self.assertEqual(resp.headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(resp.headers["X-Frame-Options"], "SAMEORIGIN")
            self.assertEqual(resp.headers["Cache-Control"], "no-cache")
            self.assertNotIn("Access-Control-Allow-Origin", resp.headers)
            self.assertNotIn("Set-Cookie", resp.headers)
            self.assertNotIn("ETag", resp.headers)
            self.assertNotIn("Last-Modified", resp.headers)

        head_resp = types.SimpleNamespace(code=404, reason="Not Found", body=b"", headers={})
        proxy.rewrite_response(head_resp, "/scigent.svg", types.SimpleNamespace(method="HEAD"))
        self.assertEqual(head_resp.code, 200)
        self.assertEqual(head_resp.body, b"")

        post_resp = types.SimpleNamespace(code=405, reason="Method Not Allowed", body=b"no", headers={})
        proxy.rewrite_response(post_resp, "/scigent.svg", types.SimpleNamespace(method="POST"))
        self.assertEqual(post_resp.code, 405)
        self.assertEqual(post_resp.body, b"no")

    def test_starting_page_503_branding_and_csp_invariants(self):
        prefix = "/user/alice/t3-code/"
        with patch.object(proxy, "_prefix", return_value=prefix):
            page_resp = types.SimpleNamespace(
                code=503,
                body=b"booting",
                headers={
                    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
                    "X-Frame-Options": "DENY",
                    "Set-Cookie": "t3=bad",
                },
            )
            proxy.rewrite_response(page_resp, "/")
            self.assertIn(b"<title>scigent.ai</title>", page_resp.body)
            self.assertIn(b'href="/user/alice/server-proxy/icon/t3-code"', page_resp.body)
            self.assertIn(b"T3 Code is starting.", page_resp.body)
            self.assertEqual(
                page_resp.headers["Content-Security-Policy"],
                "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; frame-ancestors 'self'",
            )
            self.assertEqual(page_resp.headers["X-Frame-Options"], "SAMEORIGIN")
            self.assertNotIn("Set-Cookie", page_resp.headers)

            api_resp = types.SimpleNamespace(
                code=503,
                body=b'{"error":"starting"}',
                headers={"X-Frame-Options": "DENY"},
            )
            proxy.rewrite_response(api_resp, "/api/auth/session")
            self.assertEqual(api_resp.body, b'{"error":"starting"}')
            self.assertEqual(api_resp.headers["X-Frame-Options"], "DENY")

    def test_app_shell_framing_csp_and_origin_guard_intact(self):
        prefix = "/user/alice/t3-code/"
        with patch.object(proxy, "_prefix", return_value=prefix):
            resp = types.SimpleNamespace(
                code=200,
                body=SAMPLE_SHELL,
                headers={
                    "Content-Type": "text/html; charset=utf-8",
                    "Content-Security-Policy": "frame-ancestors 'none'",
                    "X-Frame-Options": "DENY",
                    "Access-Control-Allow-Origin": "*",
                    "Set-Cookie": "t3=secret",
                },
            )
            proxy.rewrite_response(resp, "/")
            self.assertEqual(resp.headers["Content-Security-Policy"], "frame-ancestors 'self'")
            self.assertEqual(resp.headers["X-Frame-Options"], "SAMEORIGIN")
            self.assertEqual(resp.headers["Cache-Control"], "no-cache")
            self.assertNotIn("Access-Control-Allow-Origin", resp.headers)
            self.assertNotIn("Set-Cookie", resp.headers)

        fake_modules = {
            "tornado": types.ModuleType("tornado"),
            "tornado.web": types.SimpleNamespace(HTTPError=_FakeHTTPError),
            "jupyter_server": types.ModuleType("jupyter_server"),
            "jupyter_server.base": types.ModuleType("jupyter_server.base"),
            "jupyter_server.base.call_context": types.SimpleNamespace(CallContext=_FakeCallContext),
        }
        with patch.dict(sys.modules, fake_modules):
            bad_handler = types.SimpleNamespace(
                request=types.SimpleNamespace(method="POST", headers={"Origin": "https://evil.example"}),
                token_authenticated=False,
                check_origin=lambda: False,
            )
            _FakeCallContext.set(_FakeCallContext.JUPYTER_HANDLER, bad_handler)
            try:
                with self.assertRaises(_FakeHTTPError) as ctx:
                    proxy.request_headers()
                self.assertEqual(ctx.exception.status_code, 403)
            finally:
                _FakeCallContext.set(_FakeCallContext.JUPYTER_HANDLER, None)

    @unittest.skipUnless(shutil.which("node"), "node is required to execute t3_code_adapter.js")
    def test_adapter_js_normalizes_titles_and_preserves_routing(self):
        adapter_src = (
            proxy.ADAPTER.read_text(encoding="utf-8")
            .replace("__T3_CODE_PREFIX__", json.dumps("/user/alice/t3-code/"))
            .replace("__T3_CODE_CONNECT__", json.dumps("/user/alice/t3-connect/"))
        )
        harness = r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');

let rawTitle = 'T3 Code (Beta)';
class Document {}
Object.defineProperty(Document.prototype, 'title', {
  configurable: true,
  enumerable: true,
  get() { return rawTitle; },
  set(v) { rawTitle = String(v); },
});
const listeners = {};
const document = Object.create(Document.prototype);
document.body = {};
document.querySelectorAll = () => [];
document.addEventListener = (type, fn) => { (listeners[type] ||= []).push(fn); };

class FakeWebSocket {
  constructor(url, protocols) { this.url = url; this.protocols = protocols; }
}
const seenFetch = [];
const windowObj = {
  location: new URL('https://hub.example.org/user/alice/t3-code/'),
  fetch: async (url, init) => { seenFetch.push(url); return { ok: true }; },
  WebSocket: FakeWebSocket,
  frameElement: { sandbox: { contains: v => v === 'allow-popups' } },
  parent: { tag: 'parent' },
};
const ctx = vm.createContext({
  window: windowObj,
  document,
  Document,
  location: windowObj.location,
  URL,
  Request,
  MutationObserver: class { observe() {} },
});
vm.runInContext(process.argv[1], ctx);

// Title formatting cases.
const fmt = windowObj.__t3CodeFormatTitle;
assert.equal(fmt(''), 'scigent.ai');
assert.equal(fmt('T3 Code'), 'scigent.ai');
assert.equal(fmt('T3 Code (Beta)'), 'scigent.ai');
assert.equal(fmt('T3 Code (Nightly)'), 'scigent.ai');
assert.equal(fmt('Working: T3 Code (Beta)'), 'Working: scigent.ai');
assert.equal(fmt('scidesktop / Fix bug - T3 Code (Beta)'), 'scidesktop / Fix bug - scigent.ai');
assert.equal(fmt('scidesktop / Fix T3 Code proxy - T3 Code (Beta)'), 'scidesktop / Fix T3 Code proxy - scigent.ai');
assert.equal(fmt('scigent.ai'), 'scigent.ai');

// Intercepted document.title setter and DOMContentLoaded normalization.
for (const fn of listeners.DOMContentLoaded || []) fn();
assert.equal(document.title, 'scigent.ai');
document.title = 'project / thread - T3 Code (Beta)';
assert.equal(document.title, 'project / thread - scigent.ai');
document.title = 'T3 Code (Beta)';
assert.equal(document.title, 'scigent.ai');

// Base-path URL routing and WebSocket prefixing stay intact.
assert.equal(
  windowObj.__t3CodeTarget('/api/auth/session').url,
  'https://hub.example.org/user/alice/t3-code/api/auth/session'
);
assert.equal(
  windowObj.__t3CodeTarget('wss://hub.example.org/ws?wsTicket=abc').url,
  'wss://hub.example.org/user/alice/t3-code/ws?wsTicket=abc'
);
assert.equal(
  windowObj.__t3CodeTarget('https://remote.example.org/api/status').url,
  'https://remote.example.org/api/status'
);
const ws = new windowObj.WebSocket('wss://hub.example.org/ws');
assert.equal(ws.url, 'wss://hub.example.org/user/alice/t3-code/ws');

// OAuth popup host policy stays intact.
assert.equal(windowObj.__t3CodePopupHost('https://accounts.google.com/o/oauth2/v2/auth?x=1'), windowObj.parent);
assert.equal(windowObj.__t3CodePopupHost('https://evil.example.org/o/oauth2/v2/auth'), windowObj);
"""
        result = subprocess.run(
            ["node", "-e", harness, adapter_src],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)


if __name__ == "__main__":
    unittest.main()
