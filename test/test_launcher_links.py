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

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "components" / "launcher-links"))

from scidesktop_launcher_links.links import (  # noqa: E402
    DEFAULT_WEBAPPS,
    _ConnectivityCache,
    _probe_url_once,
    collect_links,
)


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


def _domain_links_dir(flavour):
    dockerfile = (REPO / "images" / flavour / "Dockerfile").read_text()
    owners = []
    for component in re.findall(r"^COPY --link --from=(\S+)", dockerfile, re.MULTILINE):
        directory = REPO / "components" / component / "rootfs/etc/scidesktop/launcher-links.d"
        if (directory / "domain-webapps.json").is_file():
            owners.append(directory)
    if not owners:
        return None
    directory, = owners
    return directory


class TestWebappsDefaults(unittest.TestCase):
    def test_expected_domain_catalogue_urls(self):
        expected = {
            "omopdesktop": "https://omopapps.sciget.org/",
            "neurodesktop": "https://webapps.neurodesk.org/",
            "microdesktop": "https://microscopyapps.sciget.org/",
            "datadesktop": "https://datascienceapps.sciget.org/",
            "dermdesktop": "https://dermatologyapps.sciget.org/",
            "genomicsdesktop": "https://genomicsapps.sciget.org/",
            "preclinicaldesktop": "https://preclinicalapps.sciget.org/",
        }
        flavours = {p.parent.name for p in (REPO / "images").glob("*/Dockerfile")}
        self.assertGreaterEqual(len(flavours), 10)
        self.assertTrue(expected.keys() <= flavours)
        for flavour in sorted(flavours):
            url = expected.get(flavour, "https://webapps.sciget.org/")
            directory = _domain_links_dir(flavour)
            env = {"SCIDESKTOP_FLAVOUR": flavour}
            online = collect_links(env, links_dir=directory, connectivity_check=lambda _: True)
            offline = collect_links(env, links_dir=directory, connectivity_check=lambda _: False)
            self.assertEqual(offline, [link for link in online if link["id"] != "webapps"])
            links = [link for link in online if link["id"] == "webapps"]
            self.assertEqual(len(links), 1, (flavour, links))
            item = links[0]
            self.assertEqual(item["id"], "webapps")
            self.assertEqual(item["title"], "Webapps")
            self.assertEqual(item["category"], "Scidesktop")
            self.assertEqual(item["icon"], "webapps")
            self.assertTrue(item["caption"].endswith(" Webapps in a new browser tab"))
            self.assertEqual(item["rank"], 15)
            self.assertEqual(item["url"], url)

    def test_invalid_domain_default_falls_back_to_hub(self):
        with tempfile.TemporaryDirectory() as tmp:
            for bad in ("{", '[]', '{"caption":"Example","url":"javascript:alert(1)"}'):
                (Path(tmp) / "domain-webapps.json").write_text(bad)
                probed = []
                links = collect_links(
                    {"SCIDESKTOP_FLAVOUR": "example"},
                    links_dir=tmp,
                    connectivity_check=lambda url: probed.append(url) or True,
                )
                self.assertEqual(probed, [DEFAULT_WEBAPPS[0]])
                self.assertEqual([link["url"] for link in links], probed)

    def test_unknown_future_flavour_falls_back_to_hub(self):
        links = collect_links(
            environ={"SCIDESKTOP_FLAVOUR": "futuredesktop"},
            links_dir=None,
            connectivity_check=lambda _u: True,
        )
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["url"], DEFAULT_WEBAPPS[0])

    def test_unset_flavour_emits_no_default_webapps(self):
        probed = []
        links = collect_links(
            environ={},
            links_dir=None,
            connectivity_check=lambda u: probed.append(u) or True,
        )
        self.assertEqual(links, [])
        self.assertEqual(probed, [])


class TestWebappsVisibilityAndOverrides(unittest.TestCase):
    def test_hidden_when_offline(self):
        probed = []
        links = collect_links(
            environ={"SCIDESKTOP_FLAVOUR": "omopdesktop"},
            links_dir=_domain_links_dir("omopdesktop"),
            connectivity_check=lambda u: (probed.append(u), False)[1],
        )
        self.assertEqual(links, [])
        self.assertEqual(probed, ["https://omopapps.sciget.org/"])

    def test_disable_env_values_skip_probe(self):
        for token in ("0", "false", "FALSE", "no", "No", "off", "none", "  off  "):
            probed = []
            links = collect_links(
                environ={
                    "SCIDESKTOP_FLAVOUR": "omopdesktop",
                    "SCIDESKTOP_WEBAPPS_URL": token,
                },
                links_dir=_domain_links_dir("omopdesktop"),
                connectivity_check=lambda u: (probed.append(u), True)[1],
            )
            self.assertEqual(links, [], token)
            self.assertEqual(probed, [], token)

    def test_explicit_url_override_shown_without_connectivity_gate(self):
        probed = []
        links = collect_links(
            environ={
                "SCIDESKTOP_FLAVOUR": "omopdesktop",
                "SCIDESKTOP_WEBAPPS_URL": "https://mirror.internal/omopapps/",
            },
            links_dir=_domain_links_dir("omopdesktop"),
            connectivity_check=lambda u: (probed.append(u), False)[1],
        )
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["id"], "webapps")
        self.assertEqual(links[0]["url"], "https://mirror.internal/omopapps/")
        self.assertEqual(probed, [])

    def test_invalid_override_fails_closed(self):
        for bad in (
            "javascript:alert(1)",
            "https://user:pass@omopapps.sciget.org/",
            "ftp://omopapps.sciget.org/",
            "not-a-url",
        ):
            probed = []
            links = collect_links(
                environ={
                    "SCIDESKTOP_FLAVOUR": "omopdesktop",
                    "SCIDESKTOP_WEBAPPS_URL": bad,
                },
                links_dir=_domain_links_dir("omopdesktop"),
                connectivity_check=lambda u: (probed.append(u), True)[1],
            )
            self.assertEqual(links, [], bad)
            self.assertEqual(probed, [], bad)

    def test_dropin_webapps_id_takes_precedence(self):
        probed = []
        with tempfile.TemporaryDirectory() as tmp:
            dropin = Path(tmp)
            (dropin / "webapps.json").write_text(
                json.dumps(
                    {
                        "id": "webapps",
                        "title": "Custom Webapps",
                        "url": "https://custom.example.org/apps/",
                        "icon": "webapps",
                    }
                ),
                encoding="utf-8",
            )
            links = collect_links(
                environ={"SCIDESKTOP_FLAVOUR": "omopdesktop"},
                links_dir=dropin,
                connectivity_check=lambda u: (probed.append(u), True)[1],
            )
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["title"], "Custom Webapps")
        self.assertEqual(links[0]["url"], "https://custom.example.org/apps/")
        self.assertEqual(probed, [])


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


if __name__ == "__main__":
    unittest.main()
