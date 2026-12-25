#!/usr/bin/env python3
"""Checkout unit tests for components/jupyter-env/patches/jupyterlmod_single_server_proxy.py.

test/browser-check.mjs checks the real extension in a built image.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
PATCHER_PATH = ROOT / "components/jupyter-env/patches/jupyterlmod_single_server_proxy.py"

spec = importlib.util.spec_from_file_location("jupyterlmod_single_server_proxy", PATCHER_PATH)
patcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patcher)

# The end of jupyterlmod's setup_proxy_commands, with its minified names.
UPSTREAM = (
    "async function setup(e,t,p,u,y,L){let n,s=[];"
    + patcher.PINS + patcher.MODULE_MAP
    + "let i=new L(s);return p.default.activate(e,i,t),n}"
)

DRIVER = """
const PINS = "module/launcher-pins", MAP = "module/launcher-module-map";
const replies = {
  [PINS]: { launcher_pins: ["RStudio"] },
  [MAP]: { launcher_module_map: { rstudio: ["r"] } },
};
console.log = () => {};
const run = async ({ native = true, broken, how }) => {
  let activated = 0, pins;
  const id = "@jupyterhub/jupyter-server-proxy:add-launcher-entries";
  const app = { hasPlugin: (x) => native && x === id };
  const lost = () => Promise.reject(new TypeError("Failed to fetch"));
  globalThis.fetch = async (url) => {
    const fault = url === broken ? how : undefined;
    if (fault === "request") return lost();
    return { ok: fault !== "status", json: fault === "body" ? lost : async () => replies[url] };
  };
  try {
    const map = await setup(
      app, {}, { default: { id, activate: () => { activated += 1; } } },
      { PageConfig: { getBaseUrl: () => "" } }, {}, function (s) { pins = s; },
    );
    return { activated, pins, map };
  } catch (e) {
    return String(e);
  }
};
(async () => {
  const out = { native: await run({}), alone: await run({ native: false }) };
  for (const [name, broken] of [["pins", PINS], ["map", MAP]])
    for (const how of ["status", "request", "body"]) out[`${name} ${how}`] = await run({ broken, how });
  process.stdout.write(JSON.stringify(out));
})();
"""
LOADED = {"pins": ["rstudio"], "map": {"rstudio": ["r"]}}


class JupyterlmodPatchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.prefix = Path(tmp.name)
        self.extension = self.prefix / patcher.EXTENSION
        self.static = self.extension / "static"
        self.static.mkdir(parents=True)

        chunk_sha = hashlib.sha256(UPSTREAM.encode()).hexdigest()
        entry = json.dumps({"path": chunk_sha[:20], "v": chunk_sha[:20]})
        entry_sha = hashlib.sha256(entry.encode()).hexdigest()
        self.chunk = self.static / f"980.{chunk_sha[:20]}.js"
        self.entry = self.static / f"remoteEntry.{entry_sha[:20]}.js"
        self.chunk.write_text(UPSTREAM, encoding="utf-8")
        self.entry.write_text(entry, encoding="utf-8")
        self.package = self.extension / "package.json"
        self.package.write_text(
            json.dumps({"jupyterlab": {"_build": {"load": f"static/{self.entry.name}"}}}),
            encoding="utf-8",
        )
        for name, value in (("CHUNK_SHA256", chunk_sha), ("ENTRY_SHA256", entry_sha)):
            patched = patch.object(patcher, name, value)
            patched.start()
            self.addCleanup(patched.stop)

    def run_main(self):
        with patch("sys.argv", ["patch", str(self.prefix)]):
            return patcher.main()

    def files(self):
        return {p.name: p.read_bytes() for p in self.extension.rglob("*") if p.is_file()}

    def loaded_chunk(self):
        """The chunk a browser reaches from package.json, and the URLs on the way."""
        load = json.loads(self.package.read_text(encoding="utf-8"))["jupyterlab"]["_build"]["load"]
        entry = json.loads((self.extension / load).read_text(encoding="utf-8"))
        self.assertEqual(entry["path"], entry["v"])
        chunk = self.static / f"980.{entry['path']}.js"
        return chunk.read_text(encoding="utf-8"), {load, chunk.name}

    def start(self, chunk):
        out = subprocess.run(
            ["node", "-e", chunk + DRIVER], check=True, capture_output=True, text=True,
        )
        return json.loads(out.stdout)

    def test_bundled_copy_activates_only_without_the_native_plugin(self):
        before, old_urls = self.loaded_chunk()
        self.assertEqual(self.start(before)["native"], {"activated": 1, **LOADED})
        self.assertEqual(self.run_main(), 0)
        after, new_urls = self.loaded_chunk()
        result = self.start(after)
        self.assertEqual(result["native"], {"activated": 0, **LOADED})
        self.assertEqual(result["alone"], {"activated": 1, **LOADED})
        # A browser that cached the old files must not reuse them.
        self.assertFalse(old_urls & new_urls)
        self.assertEqual(len(self.files()), 3)

    def test_a_lost_request_is_handled_like_an_http_error(self):
        before = self.start(self.loaded_chunk()[0])
        self.assertEqual(self.run_main(), 0)
        after = self.start(self.loaded_chunk()[0])
        for name, default in (("pins", []), ("map", {})):
            for how in ("request", "body"):
                with self.subTest(f"{name} {how}"):
                    self.assertEqual(before[f"{name} {how}"], "TypeError: Failed to fetch")
                    self.assertEqual(after[f"{name} {how}"], {"activated": 0, **LOADED, name: default})
                    self.assertEqual(after[f"{name} {how}"], after[f"{name} status"])

    def test_changed_files_fail_and_are_left_alone(self):
        for path in (self.chunk, self.entry, self.package):
            with self.subTest(path.name):
                original = path.read_bytes()
                path.write_bytes(b"{}")
                before = self.files()
                self.assertEqual(self.run_main(), 1)
                self.assertEqual(self.files(), before)
                path.write_bytes(original)

    def test_missing_file_fails(self):
        self.entry.unlink()
        before = self.files()
        self.assertEqual(self.run_main(), 1)
        self.assertEqual(self.files(), before)


if __name__ == "__main__":
    unittest.main()
