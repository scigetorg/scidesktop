#!/usr/bin/env python3
"""Checkout unit tests for components/launcher-links domain Webapps mapping and connectivity probing."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "components" / "launcher-links"))

from scidesktop_launcher_links.links import (  # noqa: E402
    ALLOWED_ICONS,
    _ConnectivityCache,
    _probe_url_once,
    collect_links,
)
import xml.etree.ElementTree as ET


class _StubHandler(BaseHTTPRequestHandler):
    status_code = 200
    extra_headers: dict[str, str] = {}

    def do_HEAD(self):
        self.send_response(self.status_code)
        for k, v in self.extra_headers.items():
            self.send_header(k, v)
        self.end_headers()

    def log_message(self, format, *args):
        pass


def _start_server(status_code: int, extra_headers: dict[str, str] | None = None):
    class Handler(_StubHandler):
        pass

    Handler.status_code = status_code
    Handler.extra_headers = dict(extra_headers or {})
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_port}/"


class TestWebapps(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.config = self.directory / "domain-webapps.json"
        self.domain = {"url": "https://example.org/apps/", "caption": "Open the domain catalogue"}
        self.config.write_text(json.dumps(self.domain))
        self.env = {"SCIDESKTOP_FLAVOUR": "exampledesktop"}

    def test_only_the_domain_default_depends_on_connectivity(self):
        docs = {"id": "docs", "title": "Docs", "url": "https://example.org/docs"}
        env = {**self.env, "SCIDESKTOP_LAUNCHER_LINKS": json.dumps([docs])}
        probe = Mock(return_value=True)
        online = collect_links(env, links_dir=self.directory, connectivity_check=probe)
        probe.assert_called_once_with(self.domain["url"])
        tile, = [item for item in online if item["id"] == "webapps"]
        self.assertEqual((tile["url"], tile["caption"], tile["rank"]),
                         (self.domain["url"], self.domain["caption"], 15))

        probe.return_value = False
        offline = collect_links(env, links_dir=self.directory, connectivity_check=probe)
        self.assertEqual([(item["id"], item["url"]) for item in offline], [("docs", docs["url"])])
        self.assertEqual(offline, [item for item in online if item["id"] != "webapps"])

    def test_missing_or_invalid_domain_default_falls_back_to_hub(self):
        self.config.unlink()
        for config in (None, "{", "[]", '{"caption":"Example","url":"javascript:alert(1)"}'):
            with self.subTest(config=config):
                if config is not None:
                    self.config.write_text(config)
                probe = Mock(return_value=True)
                links = collect_links(self.env, links_dir=self.directory, connectivity_check=probe)
                probe.assert_called_once_with("https://webapps.sciget.org/")
                self.assertEqual([link["url"] for link in links], ["https://webapps.sciget.org/"])

    def test_unset_flavour_keeps_operator_links_without_probing_a_default(self):
        docs = {"title": "Docs", "url": "https://example.org/docs"}
        links = collect_links(
            environ={"SCIDESKTOP_LAUNCHER_LINKS": json.dumps([docs])},
            links_dir=self.directory,
            connectivity_check=self.fail,
        )
        self.assertEqual([(link["title"], link["url"]) for link in links], [("Docs", docs["url"])])

    def test_disabled_or_invalid_override_never_probes_the_default(self):
        for value in (
            "0", "false", "FALSE", "no", "No", "off", "none", "  off  ",
            "javascript:alert(1)", "https://user:pass@example.org/", "ftp://example.org/", "not-a-url",
        ):
            with self.subTest(value=value):
                links = collect_links(
                    {**self.env, "SCIDESKTOP_WEBAPPS_URL": value},
                    links_dir=self.directory,
                    connectivity_check=self.fail,
                )
                self.assertEqual(links, [])

    def test_explicit_webapps_dropin_takes_precedence_over_url_and_default(self):
        env = {**self.env, "SCIDESKTOP_WEBAPPS_URL": "https://mirror.example.org/apps/"}
        links = collect_links(env, links_dir=self.directory, connectivity_check=self.fail)
        self.assertEqual([(link["id"], link["url"]) for link in links], [("webapps", env["SCIDESKTOP_WEBAPPS_URL"])])

        custom = {"id": "webapps", "title": "Custom Webapps", "url": "https://custom.example.org/apps/"}
        (self.directory / "webapps.json").write_text(json.dumps(custom))
        links = collect_links(env, links_dir=self.directory, connectivity_check=self.fail)
        self.assertEqual([(link["title"], link["url"]) for link in links], [(custom["title"], custom["url"])])


class TestConnectivityProbe(unittest.TestCase):
    def test_probe_http_status_handling(self):
        for status, expected, headers in [
            (200, True, None),
            (302, True, {"Location": "https://other.invalid/"}),
            (405, True, None),
            (500, False, None),
            (404, False, None),
        ]:
            server, url = _start_server(status, headers)
            try:
                self.assertEqual(
                    _probe_url_once(url, timeout=2.0, env={}),
                    expected,
                    f"status={status}",
                )
            finally:
                server.shutdown()
                server.server_close()

    def test_probe_closed_port_returns_false(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            self.assertFalse(_probe_url_once(f"http://127.0.0.1:{port}/", timeout=1.0, env={}))

    def test_cache_single_flight_and_ttl(self):
        now = [100.0]
        calls = [0]
        gate = threading.Event()
        result = [True]

        def fake_probe(url, timeout, env):
            calls[0] += 1
            gate.wait(timeout=2.0)
            return result[0]

        cache = _ConnectivityCache(
            probe_fn=fake_probe,
            online_ttl=300.0,
            offline_ttl=60.0,
            clock=lambda: now[0],
        )

        # Warm starts the probe in the background; 5 concurrent readers share it.
        cache.warm("https://omopapps.sciget.org/", timeout=2.0, env={})
        outputs: list[bool] = []
        threads = [
            threading.Thread(
                target=lambda: outputs.append(
                    cache.is_reachable("https://omopapps.sciget.org/", timeout=2.0, env={})
                )
            )
            for _ in range(5)
        ]
        for t in threads:
            t.start()
        time.sleep(0.05)
        gate.set()
        for t in threads:
            t.join(timeout=2.0)

        self.assertEqual(calls[0], 1)
        self.assertEqual(outputs, [True] * 5)

        # Within online TTL -> cached without re-probing.
        now[0] += 299.0
        self.assertTrue(cache.is_reachable("https://omopapps.sciget.org/", timeout=2.0, env={}))
        self.assertEqual(calls[0], 1)

        # Each expiry serves the previous result while a single probe refreshes it.
        for reachable, ttl in [(False, 60), (True, 300)]:
            result[0] = reachable
            now[0] += 2
            gate.clear()
            before = calls[0]
            try:
                for _ in range(2):
                    self.assertEqual(
                        cache.is_reachable("https://omopapps.sciget.org/", timeout=0.5, env={}),
                        not reachable,
                    )
                refresh, = cache._inflight.values()
            finally:
                gate.set()
            self.assertTrue(refresh.wait(timeout=2))
            now[0] += ttl - 1
            self.assertEqual(cache.is_reachable("https://omopapps.sciget.org/", env={}), reachable)
            self.assertEqual(calls[0], before + 1)

    def test_expired_offline_result_does_not_wait_for_refresh(self):
        gate = threading.Event()
        now = 0
        cache = _ConnectivityCache(probe_fn=lambda *_: now > 0 and gate.wait(3), clock=lambda: now)
        try:
            self.assertFalse(cache.is_reachable("https://example.org/"))
            now += 61
            started = time.monotonic()
            self.assertFalse(cache.is_reachable("https://example.org/", timeout=1))
            self.assertLess(time.monotonic() - started, 0.5)
        finally:
            gate.set()

    def test_cache_hard_timeout_on_blocking_probe(self):
        unblock = threading.Event()

        def stuck_probe(url, timeout, env):
            unblock.wait(timeout=5.0)
            return True

        cache = _ConnectivityCache(probe_fn=stuck_probe)
        started = time.monotonic()
        try:
            self.assertFalse(cache.is_reachable("https://omopapps.sciget.org/", timeout=0.15, env={}))
            self.assertFalse(cache.is_reachable("https://omopapps.sciget.org/", timeout=2.0, env={}))
            elapsed = time.monotonic() - started
            self.assertLess(elapsed, 1.0)
        finally:
            unblock.set()

    def test_cache_separates_proxy_environments(self):
        seen_envs = []

        def fake_probe(url, timeout, env):
            seen_envs.append(env.get("HTTPS_PROXY"))
            return bool(env.get("HTTPS_PROXY"))

        cache = _ConnectivityCache(probe_fn=fake_probe)
        self.assertFalse(cache.is_reachable("https://omopapps.sciget.org/", timeout=1.0, env={}))
        self.assertTrue(
            cache.is_reachable(
                "https://omopapps.sciget.org/",
                timeout=1.0,
                env={"HTTPS_PROXY": "http://proxy.internal:3128"},
            )
        )
        self.assertEqual(seen_envs, [None, "http://proxy.internal:3128"])


class TestServiceTileIconsAndLayout(unittest.TestCase):
    INDEX_JS = REPO / "components/launcher-links/labextension/lib/index.js"
    OMOP_DROPIN_DIR = REPO / "components/omop-runtime/rootfs/etc/scidesktop/launcher-links.d"
    OPENMETADATA_DROPIN_DIR = REPO / "components/openmetadata-link/rootfs/etc/scidesktop/launcher-links.d"
    WEBKNOSSOS_DROPIN_DIR = REPO / "components/microscopy-env/rootfs/etc/scidesktop/launcher-links.d"

    def _parse_js_icon_svgs(self) -> dict[str, str]:
        src = self.INDEX_JS.read_text(encoding="utf-8")
        consts = dict(re.findall(r"const\s+([A-Z0-9_]+_SVG)\s*=\s*`([^`]+)`", src))
        m = re.search(r"const\s+ICON_SVGS\s*=\s*\{([^}]+)\};", src)
        self.assertIsNotNone(m, "ICON_SVGS map missing from index.js")
        mapping: dict[str, str] = {}
        for key, var in re.findall(r"([a-z0-9_-]+)\s*:\s*([A-Z0-9_]+_SVG)", m.group(1)):
            self.assertIn(var, consts, f"missing SVG constant {var} for icon {key}")
            mapping[key] = consts[var]
        return mapping

    def test_allowed_icons_match_js_svgs_and_are_distinct_valid_svg(self):
        svgs = self._parse_js_icon_svgs()
        self.assertEqual(set(svgs.keys()), ALLOWED_ICONS)
        self.assertEqual(len(set(svgs.values())), len(svgs), "every built-in icon must have distinct SVG artwork")
        for name, svg in svgs.items():
            root = ET.fromstring(svg)
            self.assertTrue(root.tag.endswith("svg"), name)
            self.assertEqual(root.attrib.get("viewBox"), "0 0 24 24", name)
            self.assertNotIn("<script", svg.lower(), name)
            self.assertNotIn("id=", svg, f"{name}: avoid DOM id collisions across repeated inline SVGs")

    def test_omop_service_tiles_use_their_own_url_and_icon(self):
        cases = [
            ("ATLAS", "atlas", "compass", ""),
            ("ARES", "ares", "metrics", "   "),
            ("DATA2EVIDENCE", "data2evidence", "pipeline", "javascript:alert(1)"),
            ("HECATE", "hecate", "search", "ftp://hecate.example.org"),
            ("SHINY", "ohdsi-shiny", "dashboard", "https://user:secret@shiny.example.org"),
        ]
        env = {f"SCIDESKTOP_{key}_URL": f"https://example.org/{key}" for key, *_ in cases}
        for key, omitted, _, bad_url in cases:
            with self.subTest(service=omitted):
                links = collect_links(
                    environ={**env, f"SCIDESKTOP_{key}_URL": bad_url},
                    links_dir=self.OMOP_DROPIN_DIR,
                )
                self.assertEqual(
                    [(item["id"], item["url"], item["icon"]) for item in links],
                    [(name, env[f"SCIDESKTOP_{k}_URL"], icon)
                     for k, name, icon, _ in cases if name != omitted],
                )

    def test_microscopy_services_can_be_enabled_independently(self):
        with tempfile.TemporaryDirectory() as tmp:
            for directory in (self.OPENMETADATA_DROPIN_DIR, self.WEBKNOSSOS_DROPIN_DIR):
                for dropin in directory.glob("*.json"):
                    (Path(tmp) / dropin.name).write_bytes(dropin.read_bytes())

            metadata = "https://openmetadata.example.org"
            knossos = "https://webknossos.example.org/jh-auth/login"
            for env, expected in [
                ({"SCIDESKTOP_WEBKNOSSOS_URL": knossos},
                 ("webknossos", "WEBKNOSSOS", "webknossos", knossos)),
                ({"SCIDESKTOP_OPENMETADATA_URL": metadata, "SCIDESKTOP_WEBKNOSSOS_URL": "data:text/html,bad"},
                 ("openmetadata", "OpenMetadata", "openmetadata", metadata)),
            ]:
                with self.subTest(service=expected[0]):
                    links = collect_links(environ=env, links_dir=tmp)
                    self.assertEqual(
                        [(item["id"], item["title"], item["icon"], item["url"]) for item in links],
                        [expected],
                    )


if __name__ == "__main__":
    unittest.main()
